"""Repeatable, private multi-board batch reports from explicit local exports."""
import json
from pathlib import Path
import re
import shutil

from jinja2 import Environment, FileSystemLoader, StrictUndefined

from .archive import staged_run, save
from .resource_paths import get_resource_root


def read_manifest(path):
    data = json.loads(path.read_text(encoding="utf-8"))
    if (not isinstance(data, dict) or set(data) != {"schema_version", "reports"}
            or type(data["schema_version"]) is not int or data["schema_version"] != 1
            or not isinstance(data["reports"], list) or not 1 <= len(data["reports"]) <= 20):
        raise ValueError("Expected batch schema_version 1 and 1–20 explicit reports")
    seen = set()
    scopes = set()
    allowed = {"id", "source", "project", "sprint", "from", "to", "config", "jira_data", "history_data", "no_history"}
    for spec in data["reports"]:
        if not isinstance(spec, dict) or set(spec) - allowed:
            raise ValueError("Unknown batch report fields")
        id_ = spec.get("id")
        if not isinstance(id_, str) or not re.fullmatch(r"[a-z][a-z0-9_-]{0,31}", id_) or id_ in seen:
            raise ValueError("Batch report IDs must be unique safe names")
        seen.add(id_)
        if spec.get("source") not in {"sample", "jira"} or not isinstance(spec.get("project"), str) or not spec["project"].strip():
            raise ValueError("Batch report requires explicit source and project")
        sprint, start, end = (spec.get(k) for k in ("sprint", "from", "to"))
        if not ((isinstance(sprint, str) and sprint.strip() and start is None and end is None)
                or (sprint is None and isinstance(start, str) and isinstance(end, str))):
            raise ValueError("Select exactly one sprint or Kanban date window")
        scope = (spec["source"], spec["project"].casefold(), sprint, start, end)
        if scope in scopes:
            raise ValueError("Duplicate batch reporting scope")
        scopes.add(scope)
        if "no_history" in spec and type(spec["no_history"]) is not bool:
            raise ValueError("no_history must be boolean")
        if spec.get("no_history") and spec.get("history_data"):
            raise ValueError("no_history conflicts with history_data")
        if spec["source"] == "jira":
            for field in ("config", "jira_data"):
                if not isinstance(spec.get(field), str) or not spec[field] or spec[field] == "-":
                    raise ValueError("Jira batch reports require explicit local config and issue export files")
            if spec.get("history_data") is not None and not isinstance(spec["history_data"], str):
                raise ValueError("history_data must be a local path")
        elif set(spec) & {"config", "jira_data", "history_data"}:
            raise ValueError("Sample batches use bundled synthetic inputs only")
    return data


def _view(run, id_):
    f = run.facts
    metric = {x["name"]: x for x in f["metric_facts"]}
    scope = f["scope"]
    fields = ("snapshot.total_issue_count", "snapshot.completed_issue_count", "snapshot.blocked_issue_count")
    if run.board_type == "scrum":
        fields += ("history.planned_issues", "history.planned_delivered", "history.delivered_issues", "history.added_events")
    else:
        fields += ("snapshot.wip_count", "history.historical_wip", "history.throughput", "history.p85_cycle_days")
    return dict(id=id_, project=run.project_key, type=run.board_type, name=run.sprint_name,
                scope=scope, report=f"{id_}.html", facts=f"facts-{id_}.json", metrics=[metric[k] for k in fields],
                decisions=run.narrative["selected"], caveats=run.narrative["mandatory_caveats"])


def build_portfolio(manifest_path, root, charts=True):
    from .cli import run_report, DEFAULT_CONFIG_PATH, DEFAULT_SAMPLE_PATH, DEFAULT_HISTORY_PATH

    manifest_path = Path(manifest_path).resolve()
    data = read_manifest(manifest_path)
    parent = manifest_path.parent
    with staged_run(root) as (folder, target):
        save(folder / "batch.json", data)
        views = []
        actual_scopes = set()
        for spec in data["reports"]:
            id_ = spec["id"]
            def preserve(kind, path):
                if path is None:
                    return None
                source = Path(path)
                if not source.is_absolute():
                    source = parent / source
                if not source.is_file():
                    raise ValueError(f"Missing local {kind} input for {id_}")
                dest = folder / f"input-{id_}-{kind}.json"
                shutil.copyfile(source, dest)
                return dest

            sample = spec["source"] == "sample"
            config = preserve("teams", DEFAULT_CONFIG_PATH if sample else spec["config"])
            issues = preserve("issues", DEFAULT_SAMPLE_PATH if sample else spec["jira_data"])
            history = preserve("history", None if spec.get("no_history") else
                               DEFAULT_HISTORY_PATH if sample else spec.get("history_data"))
            run = run_report(source=spec["source"], project=spec["project"], sprint=spec.get("sprint"),
                             from_date=spec.get("from"), to_date=spec.get("to"), config_path=config,
                             jira_data=None if sample else issues, history_data=history,
                             use_history=not spec.get("no_history", False), include_charts=charts,
                             output_path=folder / f"{id_}.html")
            scope = run.facts["scope"]
            actual = (scope["source"], scope["project"].casefold(), scope["sprint_id"], scope["start"], scope["end"])
            if actual in actual_scopes:
                raise ValueError("Duplicate resolved reporting scope")
            actual_scopes.add(actual)
            save(folder / f"facts-{id_}.json", run.facts)
            save(folder / f"narrative-{id_}.json", run.narrative)
            views.append(_view(run, id_))
        # Source and time basis remain explicit. Never rank or aggregate teams.
        view = dict(schema_version=1, rows=views)
        save(folder / "portfolio.json", view)
        template_root = get_resource_root(__file__, Path(__file__).resolve().parents[2])
        env = Environment(loader=FileSystemLoader(template_root / "templates"), autoescape=True, undefined=StrictUndefined)
        with (folder / "portfolio.html").open("x", encoding="utf-8") as fp:
            fp.write(env.get_template("portfolio.html").render(data=view))
    return target / "portfolio.html"
