"""Build a public, credential-free portfolio demo from the bundled sample fixture."""
import argparse
import json
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from sprint_agent.cli import DEFAULT_CONFIG_PATH, DEFAULT_SAMPLE_PATH, load_team_config, run_report
from sprint_agent.data_processor import process_issues, sprint_identity


ROOT = Path(__file__).resolve().parents[1]


def build_demo(output: Path) -> Path:
    """Generate the index and individual reports; never accept live Jira inputs."""
    output.mkdir(parents=True, exist_ok=True)
    records = json.loads(DEFAULT_SAMPLE_PATH.read_text(encoding="utf-8"))
    teams = load_team_config(DEFAULT_CONFIG_PATH)
    groups = []
    for team in teams:
        project = team["project_key"]
        project_records = [record for record in records if record["project_key"] == project]
        identities = {sprint_identity(record) for record in project_records}
        if None in identities:
            raise ValueError(f"Invalid sprint identity in sample project {project}")
        snapshots = []
        normalized, _ = process_issues(project_records)
        for sprint_id, _ in sorted(identities, key=lambda item: int(item[0])):
            filename = f"{project.lower()}-{sprint_id}.html"
            report = run_report(
                source="sample", project=project, sprint=sprint_id,
                config_path=DEFAULT_CONFIG_PATH, output_path=output / filename,
            )
            snapshots.append({"run": report, "id": sprint_id, "filename": filename})
        carried = []
        for issue in normalized:
            origin = issue.get("carried_over_from_sprint_id")
            if origin is None:
                continue
            previous = next(
                (record for record in normalized if record["key"] == issue["key"]
                 and str(record["sprint_id"]) == str(origin)), None
            )
            if previous is not None:
                carried.append({"key": issue["key"], "summary": issue["summary"],
                                "from_sprint": previous["sprint_name"], "before": previous["status"],
                                "to_sprint": issue["sprint_name"], "after": issue["status"]})
        groups.append({"name": team["name"], "project": project, "snapshots": snapshots, "carried": carried})

    env = Environment(
        loader=FileSystemLoader(str(ROOT / "demo")),
        autoescape=select_autoescape(("html",)),
        trim_blocks=True, lstrip_blocks=True,
    )
    index = output / "index.html"
    index.write_text(env.get_template("index.html").render(groups=groups), encoding="utf-8")
    return index


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "dist")
    args = parser.parse_args()
    print(f"Demo generated: {build_demo(args.output)}")
