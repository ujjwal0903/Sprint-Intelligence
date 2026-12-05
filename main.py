"""Command-line entry point for Jira Sprint Intelligence reports."""

import argparse
import json
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, TextIO

PROJECT_ROOT = Path(__file__).resolve().parent
SOURCE_ROOT = PROJECT_ROOT / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from sprint_agent.data_processor import process_issues
from sprint_agent.jira_client import load_mcp_issue_export
from sprint_agent.metrics import calculate_sprint_metrics
from sprint_agent.report_generator import generate_report


DEFAULT_CONFIG_PATH = PROJECT_ROOT / "config" / "teams.example.json"
DEFAULT_SAMPLE_PATH = PROJECT_ROOT / "data" / "sample" / "issues.json"
DEFAULT_OUTPUT_PATH = PROJECT_ROOT / "output" / "sprint-report.html"


@dataclass(frozen=True)
class ReportRun:
    """Summary of a completed report generation."""

    project_key: str
    sprint_name: str
    issue_count: int
    completed_issue_count: int
    completion_percentage: int | float
    output_path: Path
    warnings: tuple[str, ...]


def load_team_config(path: str | Path) -> list[dict[str, Any]]:
    """Load and validate team configuration from a JSON file."""
    with Path(path).open(encoding="utf-8") as file:
        config = json.load(file)

    if not isinstance(config, Mapping) or not isinstance(config.get("teams"), list):
        raise ValueError("Team config must be a JSON object with a 'teams' array")

    teams = config["teams"]
    for index, team in enumerate(teams, start=1):
        if not isinstance(team, Mapping):
            raise ValueError(f"Team config entry {index} must be a JSON object")
        if not isinstance(team.get("name"), str) or not team["name"].strip():
            raise ValueError(f"Team config entry {index} requires a non-empty name")
        if (
            not isinstance(team.get("project_key"), str)
            or not team["project_key"].strip()
        ):
            raise ValueError(
                f"Team config entry {index} requires a non-empty project_key"
            )
        statuses = team.get("completed_statuses")
        if not isinstance(statuses, list) or not all(
            isinstance(status, str) and status.strip() for status in statuses
        ):
            raise ValueError(
                f"Team config entry {index} requires completed_statuses as a list "
                "of non-empty strings"
            )

    return [dict(team) for team in teams]


def _record_project(record: Any) -> str | None:
    if not isinstance(record, Mapping):
        return None
    project_key = record.get("project_key")
    return project_key.strip() if isinstance(project_key, str) and project_key.strip() else None


def _select_project(
    records: Sequence[Any],
    requested_project: str | None,
) -> tuple[str, list[Any], list[str]]:
    available_projects = sorted(
        {
            project_key
            for record in records
            if (project_key := _record_project(record)) is not None
        },
        key=str.casefold,
    )
    warnings = []

    if requested_project:
        project_key = requested_project.strip()
        if not project_key:
            raise ValueError("--project cannot be empty")
        matching_project = next(
            (
                project
                for project in available_projects
                if project.casefold() == project_key.casefold()
            ),
            None,
        )
        if matching_project is None:
            raise ValueError(
                f"Project '{project_key}' was not found in the issue data. "
                f"Available projects: {', '.join(available_projects) or 'none'}"
            )
        project_key = matching_project
    elif len(available_projects) == 1:
        project_key = available_projects[0]
    else:
        raise ValueError(
            "Specify --project because the issue data contains multiple projects "
            f"or none: {', '.join(available_projects) or 'none'}"
        )

    project_records = [
        record
        for record in records
        if _record_project(record) is not None
        and _record_project(record).casefold() == project_key.casefold()
    ]
    unattributed_count = sum(_record_project(record) is None for record in records)
    if unattributed_count:
        warnings.append(
            f"{unattributed_count} record(s) without a project_key could not be "
            "assigned to the selected project"
        )
    return project_key, project_records, warnings


def _sprint_identity(record: Any) -> tuple[str, str] | None:
    if not isinstance(record, Mapping):
        return None
    sprint_id = record.get("sprint_id")
    sprint_name = record.get("sprint_name")
    if sprint_id is None or not isinstance(sprint_name, str) or not sprint_name.strip():
        return None
    return str(sprint_id), sprint_name.strip()


def _select_sprint(
    records: Sequence[Any],
    requested_sprint: str | None,
) -> tuple[tuple[str, str], list[Any]]:
    sprint_identities = sorted(
        {identity for record in records if (identity := _sprint_identity(record))},
        key=lambda identity: (identity[1].casefold(), identity[0]),
    )
    if not sprint_identities:
        raise ValueError("No sprint ID and sprint name were found in the issue data")

    if requested_sprint:
        selector = requested_sprint.strip()
        matches = [
            identity
            for identity in sprint_identities
            if selector.casefold() in {identity[0].casefold(), identity[1].casefold()}
        ]
        if len(matches) != 1:
            if not matches:
                available = ", ".join(
                    f"{name} (ID {sprint_id})" for sprint_id, name in sprint_identities
                )
                raise ValueError(
                    f"Sprint '{selector}' was not found. Available sprints: {available}"
                )
            raise ValueError(
                f"Sprint selector '{selector}' is ambiguous; use an exact sprint ID"
            )
        selected = matches[0]
    elif len(sprint_identities) == 1:
        selected = sprint_identities[0]
    else:
        available = ", ".join(
            f"{name} (ID {sprint_id})" for sprint_id, name in sprint_identities
        )
        raise ValueError(
            "Specify --sprint because the selected project contains multiple "
            f"sprints: {available}"
        )

    selected_records = []
    for record in records:
        identity = _sprint_identity(record)
        if identity is None or identity[0] == selected[0]:
            selected_records.append(record)
    return selected, selected_records


def run_report(
    source: str = "sample",
    project: str | None = None,
    sprint: str | None = None,
    config_path: str | Path = DEFAULT_CONFIG_PATH,
    jira_data: str | Path | TextIO | None = None,
    output_path: str | Path = DEFAULT_OUTPUT_PATH,
) -> ReportRun:
    """Load, filter, normalize, measure, and render one sprint report."""
    if source == "sample":
        with DEFAULT_SAMPLE_PATH.open(encoding="utf-8") as file:
            records = json.load(file)
        if not isinstance(records, list):
            raise ValueError("Sample issue data must contain a top-level JSON array")
    elif source == "jira":
        if jira_data is None:
            raise ValueError(
                "Live mode requires --jira-data with a JSON export retrieved by "
                "the connected Atlassian MCP; use '-' to read from stdin"
            )
        records = load_mcp_issue_export(jira_data)
    else:
        raise ValueError(f"Unsupported source '{source}'")

    if not isinstance(records, list):
        raise ValueError("Issue data must contain a top-level JSON array")

    teams = load_team_config(config_path)
    project_key, project_records, warnings = _select_project(records, project)
    matching_teams = [
        team
        for team in teams
        if team["project_key"].casefold() == project_key.casefold()
    ]
    if len(matching_teams) > 1:
        raise ValueError(
            f"Multiple team configurations use project key '{project_key}'"
        )
    if matching_teams:
        completed_statuses = matching_teams[0]["completed_statuses"]
    else:
        completed_statuses = ["Done"]
        warnings.append(
            f"No team configuration found for project '{project_key}'; "
            "using completed status 'Done'"
        )

    (sprint_id, sprint_name), sprint_records = _select_sprint(
        project_records, sprint
    )
    selected_records = [
        record
        for record in sprint_records
        if _sprint_identity(record) is None
        or _sprint_identity(record)[0] == sprint_id
    ]
    issues, processing_warnings = process_issues(selected_records)
    warnings.extend(processing_warnings)

    metrics = calculate_sprint_metrics(issues, completed_statuses)
    destination = generate_report(
        issues,
        metrics,
        data_quality_warnings=warnings,
        output_path=output_path,
        completed_statuses=completed_statuses,
    )
    return ReportRun(
        project_key=project_key,
        sprint_name=sprint_name,
        issue_count=metrics["total_issue_count"],
        completed_issue_count=metrics["completed_issue_count"],
        completion_percentage=metrics["completion_percentage"],
        output_path=destination,
        warnings=tuple(warnings),
    )


def build_argument_parser() -> argparse.ArgumentParser:
    """Create the command-line argument parser."""
    parser = argparse.ArgumentParser(
        description="Generate a read-only Jira sprint intelligence report."
    )
    parser.add_argument(
        "--source",
        choices=("sample", "jira"),
        default="sample",
        help="Issue source (default: sample).",
    )
    parser.add_argument(
        "--project",
        help="Jira project key; inferred only when the data has one project.",
    )
    parser.add_argument(
        "--sprint",
        help="Sprint ID or exact sprint name; required when data has multiple sprints.",
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=DEFAULT_CONFIG_PATH,
        help="Team configuration JSON path.",
    )
    parser.add_argument(
        "--jira-data",
        help=(
            "For --source jira, path to canonical issue JSON retrieved by Atlassian "
            "MCP, or '-' to read the export from stdin."
        ),
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT_PATH,
        help="HTML report output path (default: output/sprint-report.html).",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the CLI and return a process exit code."""
    parser = build_argument_parser()
    args = parser.parse_args(argv)
    try:
        run = run_report(
            source=args.source,
            project=args.project,
            sprint=args.sprint,
            config_path=args.config,
            jira_data=args.jira_data,
            output_path=args.output,
        )
    except (OSError, ValueError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 2

    print(
        f"Report generated: {run.output_path}\n"
        f"Project: {run.project_key} | Sprint: {run.sprint_name}\n"
        f"Issues: {run.issue_count} | Completed: {run.completed_issue_count} "
        f"({run.completion_percentage:g}%) | Data-quality warnings: {len(run.warnings)}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
