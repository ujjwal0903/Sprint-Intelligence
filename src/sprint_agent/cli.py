"""Command-line entry point for Jira Sprint Intelligence reports."""

import argparse
import json
import sys
import traceback
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, TextIO

from sprint_agent.data_processor import process_issues, sprint_identity
from sprint_agent.insights import generate_insights
from sprint_agent.jira_client import load_mcp_issue_export
from sprint_agent.metrics import calculate_sprint_metrics
from sprint_agent.report_generator import generate_report
from sprint_agent.resource_paths import get_resource_root


_MODULE_ROOT = Path(__file__).resolve().parents[2]
PROJECT_ROOT = get_resource_root(__file__, _MODULE_ROOT)
DEFAULT_CONFIG_PATH = PROJECT_ROOT / "config" / "teams.example.json"
DEFAULT_SAMPLE_PATH = PROJECT_ROOT / "data" / "sample" / "issues.json"
DEFAULT_OUTPUT_PATH = Path.cwd() / "output" / "sprint-report.html"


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
    try:
        with Path(path).open(encoding="utf-8") as file:
            config = json.load(file)
    except json.JSONDecodeError as error:
        raise ValueError(
            f"Invalid team configuration JSON: {error.msg} "
            f"(line {error.lineno}, column {error.colno})"
        ) from error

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
        board_type = team.get("board_type")
        if not isinstance(board_type, str) or board_type.casefold() not in {
            "scrum",
            "kanban",
        }:
            raise ValueError(
                f"Team config entry {index} board_type must be 'scrum' or 'kanban'"
            )
        statuses = team.get("completed_statuses")
        if not isinstance(statuses, list) or not statuses or not all(
            isinstance(status, str) and status.strip() for status in statuses
        ):
            raise ValueError(
                f"Team config entry {index} requires completed_statuses as a list "
                "of non-empty strings"
            )

    normalized_teams = []
    for team in teams:
        normalized_team = dict(team)
        normalized_team["name"] = team["name"].strip()
        normalized_team["project_key"] = team["project_key"].strip()
        normalized_team["board_type"] = team["board_type"].casefold()
        normalized_team["completed_statuses"] = [
            status.strip() for status in team["completed_statuses"]
        ]
        normalized_teams.append(normalized_team)
    return normalized_teams


def _record_project(record: Any) -> str | None:
    if not isinstance(record, Mapping):
        return None
    project_key = record.get("project_key")
    if isinstance(project_key, str) and project_key.strip():
        return project_key.strip()
    return None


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
        if matching_project is None and available_projects:
            raise ValueError(
                f"Project '{project_key}' was not found in the issue data. "
                f"Available projects: {', '.join(available_projects) or 'none'}"
            )
        if matching_project:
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
    return sprint_identity(record)


def _select_sprint(
    records: Sequence[Any],
    requested_sprint: str | None,
) -> tuple[tuple[str | None, str], list[Any], list[str]]:
    warnings = []
    sprint_names_by_id: dict[str, set[str]] = {}
    valid_identities = []
    for record_number, record in enumerate(records, start=1):
        identity = _sprint_identity(record)
        if identity is None:
            issue_key = record.get("key") if isinstance(record, Mapping) else None
            context = f" ({issue_key})" if issue_key else ""
            warnings.append(
                f"record {record_number}{context}: missing or malformed sprint "
                "identity; excluded from sprint metrics"
            )
            continue
        sprint_names_by_id.setdefault(identity[0], set()).add(identity[1])
        valid_identities.append(identity)

    ambiguous_ids = {
        sprint_id
        for sprint_id, names in sprint_names_by_id.items()
        if len(names) > 1
    }
    for sprint_id in sorted(ambiguous_ids):
        names = ", ".join(sorted(sprint_names_by_id[sprint_id], key=str.casefold))
        warnings.append(
            f"sprint ID {sprint_id} has conflicting names ({names}); all records "
            "for this sprint ID were excluded"
        )

    sprint_identities = sorted(
        {identity for identity in valid_identities if identity[0] not in ambiguous_ids},
        key=lambda identity: (identity[1].casefold(), identity[0]),
    )
    if not sprint_identities:
        if not records and requested_sprint:
            selector = requested_sprint.strip()
            if selector:
                return (None, selector), [], warnings
        diagnostic = f" Exclusions: {'; '.join(warnings)}" if warnings else ""
        raise ValueError(
            "No valid sprint ID and sprint name were found in the issue data."
            f"{diagnostic}"
        )

    if requested_sprint:
        selector = requested_sprint.strip()
        ambiguous_match = next(
            (
                sprint_id
                for sprint_id in ambiguous_ids
                if sprint_id.casefold() == selector.casefold()
            ),
            None,
        )
        if ambiguous_match:
            conflicting_names = ", ".join(
                sorted(
                    sprint_names_by_id[ambiguous_match],
                    key=str.casefold,
                )
            )
            raise ValueError(
                f"Sprint ID '{selector}' has conflicting names: {conflicting_names}"
            )
        matching_ids = [
            identity
            for identity in sprint_identities
            if selector.casefold() == identity[0].casefold()
        ]
        matches = matching_ids or [
            identity
            for identity in sprint_identities
            if selector.casefold() == identity[1].casefold()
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

    selected_records = [
        record for record in records if _sprint_identity(record) == selected
    ]
    return selected, selected_records, warnings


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
        try:
            with DEFAULT_SAMPLE_PATH.open(encoding="utf-8") as file:
                records = json.load(file)
        except json.JSONDecodeError as error:
            raise ValueError(
                f"Invalid sample issue JSON: {error.msg} "
                f"(line {error.lineno}, column {error.colno})"
            ) from error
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
    if not matching_teams:
        raise ValueError(
            f"No team configuration found for project '{project_key}' in "
            f"{config_path}; add the project and its completed statuses"
        )
    completed_statuses = matching_teams[0]["completed_statuses"]

    (sprint_id, sprint_name), sprint_records, sprint_warnings = _select_sprint(
        project_records, sprint
    )
    warnings.extend(sprint_warnings)
    issues, processing_warnings = process_issues(sprint_records)
    warnings.extend(processing_warnings)
    warnings.append(
        "Historical sprint membership is limited to the supplied issue snapshots; "
        "complete Jira sprint-change history was not retrieved."
    )
    if not issues:
        warnings.append("No valid issues were retrieved for the selected sprint.")

    metrics = calculate_sprint_metrics(issues, completed_statuses)
    executive_summary = generate_insights(metrics, warnings, issues)
    destination = generate_report(
        issues,
        metrics,
        data_quality_warnings=warnings,
        output_path=output_path,
        completed_statuses=completed_statuses,
        project_key=project_key,
        sprint_name=sprint_name,
        sprint_id=sprint_id,
        executive_summary=executive_summary,
        source_label=(
            "synthetic sample snapshots"
            if source == "sample"
            else "canonical Jira MCP export"
        ),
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
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Show a traceback when an expected input or configuration error occurs.",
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
        if args.verbose:
            traceback.print_exc()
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
