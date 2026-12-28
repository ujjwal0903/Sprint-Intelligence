"""Command-line entry point for Jira Sprint Intelligence reports."""

import argparse
import shutil
from tempfile import TemporaryDirectory
import json
import sys
import traceback
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any, TextIO

from sprint_agent.workflow import policy_for
from sprint_agent.common_metrics import status_keys
from sprint_agent.archive import catalogue, new_run, save
from sprint_agent.board import import_board
from sprint_agent.comparison import write_comparison
from sprint_agent.forecast import forecast_demo
from sprint_agent.data_processor import process_issues, sprint_identity
from sprint_agent.insights import generate_insights
from sprint_agent.jira_client import load_mcp_issue_export
from sprint_agent.metrics import calculate_sprint_metrics
from sprint_agent.history import HistoryUnavailable, check_snapshot_coverage, load_history
from sprint_agent.health import assess, lifecycle_evidence
from sprint_agent.historical_metrics import kanban_history, scrum_history
from sprint_agent.kanban_metrics import calculate_kanban_metrics, generate_kanban_insights
from sprint_agent.report_generator import generate_report
from sprint_agent.resource_paths import get_resource_root


_MODULE_ROOT = Path(__file__).resolve().parents[2]
PROJECT_ROOT = get_resource_root(__file__, _MODULE_ROOT)
DEFAULT_CONFIG_PATH = PROJECT_ROOT / "config" / "teams.example.json"
DEFAULT_SAMPLE_PATH = PROJECT_ROOT / "data" / "sample" / "issues.json"
DEFAULT_HISTORY_PATH = PROJECT_ROOT / "data" / "sample" / "history.json"
DEFAULT_OUTPUT_PATH = Path.cwd() / "output" / "sprint-report.html"


@dataclass(frozen=True)
class ReportRun:
    """Summary of a completed report generation."""

    project_key: str
    sprint_name: str | None
    issue_count: int
    completed_issue_count: int
    completion_percentage: int | float | None
    output_path: Path
    warnings: tuple[str, ...]
    board_type: str = "scrum"
    period_start: date | None = None
    period_end: date | None = None
    wip_count: int | None = None
    completed_in_period: int | None = None
    historical_metrics: dict[str, Any] | None = None
    health: dict[str, Any] | None = None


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
        def configured_status_list(field: str, default: list[str] | None = None) -> list[str]:
            values = team.get(field, default)
            if not isinstance(values, list) or not values or not all(
                isinstance(value, str) and value.strip() for value in values
            ):
                raise ValueError(f"Team config entry {index} requires {field} as a list of non-empty strings")
            return [value.strip() for value in values]

        normalized_team["blocked_statuses"] = configured_status_list("blocked_statuses", ["Blocked"])
        if "board_statuses" in team:
            normalized_team["board_statuses"] = configured_status_list("board_statuses")
        policy = policy_for(normalized_team)
        normalized_team["workflow_policy"] = policy.as_dict()
        aliases = policy.aliases
        done = status_keys(normalized_team["completed_statuses"], normalize_aliases=aliases)
        if done & status_keys(normalized_team["blocked_statuses"], normalize_aliases=aliases):
            raise ValueError(f"Team config entry {index}: completed and blocked statuses overlap")
        if normalized_team["board_type"] == "kanban":
            normalized_team["wip_statuses"] = configured_status_list("wip_statuses")
            normalized_team["backlog_statuses"] = configured_status_list("backlog_statuses", ["To Do"])
            wip = status_keys(normalized_team["wip_statuses"], normalize_aliases=False)
            backlog = status_keys(normalized_team["backlog_statuses"], normalize_aliases=False)
            if done & wip or done & backlog or wip & backlog:
                raise ValueError(f"Team config entry {index}: Kanban completed, WIP and backlog statuses overlap")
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


def parse_report_date(value: str | None, flag: str) -> date:
    if not value:
        raise ValueError(f"Kanban reports require {flag} YYYY-MM-DD")
    try:
        parsed = date.fromisoformat(value)
        if parsed.isoformat() != value:
            raise ValueError
        return parsed
    except ValueError as error:
        raise ValueError(f"{flag} must be a valid YYYY-MM-DD date") from error


def _historical_metrics(path: str | Path | None, team: dict, issues: list[dict],
                        warnings: list[str], *, sprint_id: str | None = None,
                        start: date | None = None, end: date | None = None) -> tuple[dict | None, str | None]:
    if path is None:
        return None, "No lifecycle export supplied. Historical metrics are unavailable; snapshot charts remain available."
    try:
        history = load_history(path, team["project_key"], team["board_type"])
        check_snapshot_coverage(history, issues)
        if team["board_type"] == "scrum":
            metrics = scrum_history(history, sprint_id, team["completed_statuses"], normalize_aliases=policy_for(team).aliases)
            window = next(w for w in history.sprints if w.id == sprint_id)
            state, reasons = history.coverage.for_window(window.start,
                         window.end if window.closed else history.as_of)
            metrics["coverage"] = state
            metrics["coverage_reasons"] = list(reasons)
            metrics["points_evidence_complete"] = history.coverage.points_complete
            windows = {w.id: w for w in history.sprints}
            for row in metrics["velocity"]:
                w = windows[row["id"]]
                row["delivery_coverage"], _ = history.coverage.for_window(w.start, w.end)
            metrics["health_evidence"] = lifecycle_evidence(
                history, metrics["selected"], issues, team["completed_statuses"], normalize_aliases=policy_for(team).aliases)
            if state != "verified":
                warnings.append("Historical figures describe supplied issue histories, not verified board totals: "
                                + " ".join(reasons))
        else:
            if end == date.max:
                raise HistoryUnavailable("The UTC cutoff of this reporting period cannot be represented.")
            metrics = kanban_history(history, start, end, completed_statuses=team["completed_statuses"],
                wip_statuses=team["wip_statuses"], backlog_statuses=team["backlog_statuses"])
            state, reasons = history.coverage.for_window(
                datetime.combine(start, time.min, timezone.utc),
                datetime.combine(end + timedelta(days=1), time.min, timezone.utc))
            metrics["coverage"] = state
            metrics["coverage_reasons"] = list(reasons)
            if state != "verified":
                warnings.append("Historical flow figures describe supplied issue histories, not verified board totals: "
                                + " ".join(reasons))
        metrics["export_as_of"] = history.as_of.isoformat()
        return metrics, None
    except HistoryUnavailable as error:
        warnings.append(str(error))
        return None, str(error)


def run_report(
    source: str = "sample",
    project: str | None = None,
    sprint: str | None = None,
    config_path: str | Path = DEFAULT_CONFIG_PATH,
    jira_data: str | Path | TextIO | None = None,
    output_path: str | Path = DEFAULT_OUTPUT_PATH,
    from_date: str | None = None,
    to_date: str | None = None,
    history_data: str | Path | None = None,
    include_charts: bool = True,
    use_history: bool = True,
    sprint_state: str | None = None,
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
    team = matching_teams[0]
    if history_data is not None and not use_history:
        raise ValueError("--history-data cannot be combined with --no-history")
    history_path = (history_data if history_data is not None else DEFAULT_HISTORY_PATH if source == "sample" else None) if use_history else None
    aliases = policy_for(team).aliases
    completed_statuses = team["completed_statuses"]
    blocked_statuses = team["blocked_statuses"]
    source_label = "synthetic sample snapshots" if source == "sample" else "canonical Jira MCP export"
    if team.get("workflow_mapping_basis") == "capture_time":
        warnings.append("Workflow mapping reflects capture time; summary, priority, labels, assignee and issue type are capture-time attributes, not historical state.")

    if team["board_type"] == "kanban":
        if sprint is not None:
            raise ValueError("Kanban reports use --from and --to, not --sprint")
        start, end = parse_report_date(from_date, "--from"), parse_report_date(to_date, "--to")
        if start > end:
            raise ValueError("--from must be on or before --to")
        known_statuses = [*completed_statuses, *blocked_statuses, *team["wip_statuses"], *team["backlog_statuses"]]
        issues, processing_warnings = process_issues(
            project_records, board_type="kanban", configured_statuses=known_statuses,
        )
        warnings.extend(processing_warnings)
        metrics, metric_warnings = calculate_kanban_metrics(
            issues, start, end, completed_statuses=completed_statuses,
            wip_statuses=team["wip_statuses"], backlog_statuses=team["backlog_statuses"],
            blocked_statuses=blocked_statuses,
        )
        warnings.extend(metric_warnings)
        warnings.append(
            "Status, workload and WIP describe the supplied snapshot irrespective of the date window; "
            "period completions use current completed status and a usable resolution date, "
            "not complete transition history."
        )
        if not issues:
            warnings.append("No valid issues were supplied for the selected board.")
        historical, history_notice = _historical_metrics(history_path, team, issues, warnings, start=start, end=end)
        destination = generate_report(
            issues, metrics, data_quality_warnings=warnings, output_path=output_path,
            completed_statuses=completed_statuses, blocked_statuses=blocked_statuses,
            project_key=project_key, executive_summary=generate_kanban_insights(metrics),
            source_label=source_label, board_type="kanban",
            period_label=f"{start.isoformat()} to {end.isoformat()} (UTC, inclusive)",
            historical=historical, history_notice=history_notice, include_charts=include_charts,
        )
        return ReportRun(
            project_key=project_key, sprint_name=None,
            issue_count=metrics["total_issue_count"], completed_issue_count=metrics["completed_issue_count"],
            completion_percentage=None, output_path=destination, warnings=tuple(warnings),
            board_type="kanban", period_start=start, period_end=end,
            wip_count=metrics["wip_count"], completed_in_period=metrics["completed_in_period"],
            historical_metrics=historical,
        )

    if from_date is not None or to_date is not None:
        raise ValueError("Scrum reports use --sprint, not --from or --to")

    (sprint_id, sprint_name), sprint_records, sprint_warnings = _select_sprint(
        project_records, sprint
    )
    warnings.extend(sprint_warnings)
    issues, processing_warnings = process_issues(
        sprint_records, configured_statuses=[*completed_statuses, *blocked_statuses, *team.get("board_statuses", [])], normalize_aliases=aliases
    )
    warnings.extend(processing_warnings)
    historical, history_notice = _historical_metrics(history_path, team, issues, warnings, sprint_id=sprint_id)
    if historical is None:
        warnings.append(
            "Historical sprint membership is limited to the supplied issue snapshots; "
            "complete Jira sprint-change history was not retrieved."
        )
    if not issues:
        warnings.append("No valid issues were retrieved for the selected sprint.")

    metrics = calculate_sprint_metrics(issues, completed_statuses, blocked_statuses, normalize_aliases=aliases)
    health_evidence = historical and historical["health_evidence"]
    if historical and source == "jira" and historical["coverage"] != "verified":
        health_evidence = None
    health = assess(issues, team, health_evidence, sprint_state)
    if historical and source == "jira" and historical["coverage"] != "verified":
        health["note"] = "Board-wide delivery health withheld: historical issue population is not verified."
    elif historical and historical["health_evidence"] is None:
        health["note"] = "Snapshot membership or status differs from history. Delivery health withheld."
    executive_summary = generate_insights(metrics, warnings, issues, blocked_statuses, normalize_aliases=aliases)
    destination = generate_report(
        issues,
        metrics,
        data_quality_warnings=warnings,
        output_path=output_path,
        completed_statuses=completed_statuses,
        blocked_statuses=blocked_statuses,
        project_key=project_key,
        sprint_name=sprint_name,
        sprint_id=sprint_id,
        sprint_state=sprint_state,
        health=health, normalize_aliases=aliases,
        executive_summary=executive_summary,
        source_label=source_label,
        historical=historical, history_notice=history_notice, include_charts=include_charts,
    )
    return ReportRun(
        project_key=project_key,
        sprint_name=sprint_name,
        issue_count=metrics["total_issue_count"],
        completed_issue_count=metrics["completed_issue_count"],
        completion_percentage=metrics["completion_percentage"],
        output_path=destination,
        warnings=tuple(warnings),
        historical_metrics=historical,
        health=health,
    )


def build_argument_parser() -> argparse.ArgumentParser:
    """Create the command-line argument parser."""
    parser = argparse.ArgumentParser(
        description="Generate a read-only Jira Scrum or Kanban intelligence report."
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
        "--from", dest="from_date", help="Kanban reporting start date (YYYY-MM-DD, inclusive UTC)"
    )
    parser.add_argument(
        "--to", dest="to_date", help="Kanban reporting end date (YYYY-MM-DD, inclusive UTC)"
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
    parser.add_argument("--history-data", type=Path,
                        help="Canonical lifecycle JSON export (sample mode defaults to bundled synthetic history)")
    parser.add_argument("--no-history", action="store_true", help="Generate snapshot-only analytics")
    parser.add_argument("--no-charts", action="store_true", help="Generate a lightweight report without Plotly figures")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--forecast-demo", action="store_true", help="Try capacity planning with synthetic history")
    modes.add_argument("--compare", action="store_true", help="Compare closed Scrum sprints in a history export")
    modes.add_argument("--board-export", type=Path, help="Import authorized MCP board evidence and report every sprint")
    modes.add_argument("--library", action="store_true", help="Rebuild the local report library")
    parser.add_argument(
        "--output",
        type=Path,
        help="Optional extra HTML copy. Existing files are preserved.",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Show a traceback when an expected input or configuration error occurs.",
    )
    return parser


def archived_report(args, folder):
    config = folder / "teams.json"
    shutil.copyfile(args.config, config)
    issues = folder / "issues.json"
    if args.source == "jira":
        if args.jira_data is None:
            raise ValueError("--jira-data is required for Jira")
        if args.jira_data == "-":
            issues.write_text(sys.stdin.read(), encoding="utf-8")
        else:
            shutil.copyfile(args.jira_data, issues)
    else:
        shutil.copyfile(DEFAULT_SAMPLE_PATH, issues)
    history = args.history_data
    if not args.no_history and history is None and args.source == "sample":
        history = DEFAULT_HISTORY_PATH
    if history:
        shutil.copyfile(history, folder / "history.json")
        history = folder / "history.json"
    save(folder / "request.json", dict(source=args.source, project=args.project, sprint=args.sprint,
                                      start=args.from_date, end=args.to_date, charts=not args.no_charts))
    run = run_report(source=args.source, project=args.project, sprint=args.sprint, config_path=config,
                     jira_data=issues if args.source == "jira" else None, output_path=folder / "report.html",
                     from_date=args.from_date, to_date=args.to_date, history_data=history,
                     include_charts=not args.no_charts, use_history=not args.no_history)
    return run


def publish_copy(run, args):
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        try:
            with args.output.open("xb") as stream:
                stream.write(run.output_path.read_bytes())
        except FileExistsError:
            print(f"Preserved existing file {args.output}. New report is in the archive.")


def compare_history(args, root):
    if not args.project or args.no_history or args.sprint or args.from_date or args.to_date:
        raise ValueError("--compare requires --project and history covering multiple Scrum sprints")
    if args.source == "jira" and not args.history_data:
        raise ValueError("Jira comparisons require --history-data")
    if args.output or args.jira_data:
        raise ValueError("--compare uses --history-data and writes a new report in the archive")
    team = next((t for t in load_team_config(args.config)
                 if t["project_key"].casefold() == args.project.casefold()), None)
    if not team or team["board_type"] != "scrum":
        raise ValueError("Select a configured Scrum project")
    source = args.history_data or DEFAULT_HISTORY_PATH
    history = load_history(source, team["project_key"], "scrum")
    if sum(s.closed for s in history.sprints) < 2:
        raise ValueError("Comparison requires at least two closed sprints")
    folder = new_run(root)
    shutil.copyfile(source, folder / "history.json")
    shutil.copyfile(args.config, folder / "teams.json")
    save(folder / "request.json", dict(source=args.source, project=team["project_key"], comparison=True))
    return write_comparison(folder, history, team["completed_statuses"], not args.no_charts, normalize_aliases=policy_for(team).aliases)


def main(argv: Sequence[str] | None = None) -> int:
    """Run the CLI and return a process exit code."""
    parser = build_argument_parser()
    args = parser.parse_args(argv)
    if not (sys.argv[1:] if argv is None else argv):
        args.library = True
    try:
        root = Path.cwd()
        if args.forecast_demo:
            print(f"Synthetic planner: {forecast_demo(root, not args.no_charts)}")
        elif args.compare:
            print(f"Comparison: {compare_history(args, root)}")
        elif args.board_export:
            print(f"Board archive: {import_board(args.board_export, root, not args.no_charts)}")
        elif not args.library:
            private = root / "data/private"
            private.mkdir(parents=True, exist_ok=True)
            with TemporaryDirectory(dir=private) as temp:
                run = archived_report(args, Path(temp))
                folder = new_run(root)
                for path in Path(temp).iterdir():
                    path.rename(folder / path.name)
                run = replace(run, output_path=folder / run.output_path.name)
        print(f"Report library: {catalogue(root)}")
        if args.board_export or args.library or args.compare or args.forecast_demo:
            return 0
        publish_copy(run, args)
    except (OSError, ValueError) as error:
        print(f"Error: {error}", file=sys.stderr)
        if args.verbose:
            traceback.print_exc()
        return 2

    if run.board_type == "kanban":
        print(
            f"Report generated: {run.output_path}\n"
            f"Project: {run.project_key} | Kanban | {run.period_start} to {run.period_end} (UTC)\n"
            f"Snapshot issues: {run.issue_count} | WIP: {run.wip_count} | "
            f"Known completions in period: {run.completed_in_period} | "
            f"Data-quality warnings: {len(run.warnings)}"
        )
        return 0
    print(
        f"Report generated: {run.output_path}\n"
        f"Project: {run.project_key} | Sprint: {run.sprint_name}\n"
        f"Issues: {run.issue_count} | Completed: {run.completed_issue_count} "
        f"({run.completion_percentage:g}%) | Data-quality warnings: {len(run.warnings)}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
