"""Render self-contained HTML sprint reports from issue and metric data."""

import math
from collections import defaultdict
from collections.abc import Collection, Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, select_autoescape

from .common_metrics import status_keys
from .data_processor import status_key
from .kanban_metrics import generate_kanban_insights
from .insights import generate_insights
from .resource_paths import get_resource_root


_SOURCE_ROOT = Path(__file__).resolve().parents[2]
_RESOURCE_ROOT = get_resource_root(__file__, _SOURCE_ROOT)
_TEMPLATE_DIR = _RESOURCE_ROOT / "templates"
_DEFAULT_OUTPUT_PATH = Path.cwd() / "output" / "sprint-report.html"
_STATUS_COLORS = {
    "blocked": "#d45353",
    "done": "#2d8a70",
    "in progress": "#4b72c2",
    "to do": "#929bad",
}


def _valid_story_points(issue: Mapping[str, Any]) -> int | float | None:
    """Return a finite, non-negative estimate, or None for incomplete data."""
    value = issue.get("story_points")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        if not math.isfinite(value) or value < 0:
            return None
    except OverflowError:
        return None
    return value


def _is_carryover(issue: Mapping[str, Any]) -> bool:
    """Recognize carryover from either processor metadata or its label."""
    if issue.get("carried_over_from_sprint_id") is not None:
        return True
    labels = issue.get("labels")
    return (
        isinstance(labels, Sequence)
        and not isinstance(labels, (str, bytes))
        and any(
            isinstance(label, str) and label.strip().casefold() == "carryover"
            for label in labels
        )
    )


def _display_status(issue: Mapping[str, Any]) -> str:
    status = issue.get("status")
    if isinstance(status, str) and status.strip():
        return " ".join(status.split())
    return "Unknown"


def _metric_number(metrics: Mapping[str, Any], key: str) -> int | float | None:
    value = metrics.get(key)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        if math.isfinite(value):
            return value
    except OverflowError:
        return None
    return None


def _format_number(value: int | float | None) -> str:
    return f"{value:g}" if value is not None else "Unavailable"


def _issue_summary(issue: Mapping[str, Any]) -> dict[str, Any]:
    """Prepare safe display values for issue-level report sections."""
    source_sprint = issue.get("carried_over_from_sprint_name")
    return {
        "key": issue.get("key") or "No issue key",
        "summary": issue.get("summary") or "No summary provided",
        "status": _display_status(issue),
        "assignee": issue.get("assignee") or "Unassigned",
        "story_points": _valid_story_points(issue),
        "source_sprint": source_sprint or "Earlier sprint",
    }


def generate_report(
    issues: Sequence[Mapping[str, Any]],
    metrics: Mapping[str, Any],
    data_quality_warnings: Sequence[str] = (),
    output_path: str | Path | None = None,
    completed_statuses: Collection[str] = ("Done",),
    project_key: str | None = None,
    sprint_name: str | None = None,
    sprint_id: str | None = None,
    executive_summary: Mapping[str, Any] | None = None,
    source_label: str = "supplied sprint issue data",
    board_type: str = "scrum",
    period_label: str | None = None,
    blocked_statuses: Collection[str] = ("Blocked",),
    historical: Mapping[str, Any] | None = None,
    history_notice: str | None = None,
    include_charts: bool = False,
    sprint_state: str | None = None,
    health: Mapping[str, Any] | None = None,
    normalize_aliases: bool | None = None,
    narrative: Mapping[str, Any] | None = None,
) -> Path:
    """Render a local, self-contained HTML report and return its output path.

    The issue list should represent the sprint being reported. Statuses listed in
    ``completed_statuses`` are treated as completed in the assignee workload.
    """
    if board_type not in {"scrum", "kanban"}:
        raise ValueError(f"Unsupported board type: {board_type}")
    kanban = board_type == "kanban"
    aliases = not kanban if normalize_aliases is None else normalize_aliases
    completed_status_set = status_keys(completed_statuses, normalize_aliases=aliases)
    blocked_status_set = status_keys(blocked_statuses, normalize_aliases=aliases)
    if executive_summary is None:
        executive_summary = (
            generate_kanban_insights(metrics) if kanban else generate_insights(
                metrics, data_quality_warnings=data_quality_warnings,
                issues=issues, blocked_statuses=blocked_statuses, normalize_aliases=aliases,
            )
        )

    sprint_names = sorted(
        {
            issue["sprint_name"].strip()
            for issue in issues
            if isinstance(issue.get("sprint_name"), str)
            and issue["sprint_name"].strip()
        },
        key=str.casefold,
    )
    project_keys = sorted(
        {
            issue["project_key"].strip()
            for issue in issues
            if isinstance(issue.get("project_key"), str)
            and issue["project_key"].strip()
        },
        key=str.casefold,
    )
    inferred_sprint_title = (
        sprint_names[0]
        if len(sprint_names) == 1
        else f"{len(sprint_names)} sprints"
        if sprint_names
        else "Sprint report"
    )
    sprint_title = "Kanban flow report" if kanban else sprint_name or inferred_sprint_title
    if project_key and project_key not in project_keys:
        project_keys = [project_key]

    status_counts: dict[str, int] = defaultdict(int)
    for issue in issues:
        status_counts[_display_status(issue)] += 1
    total_issues = len(issues)
    status_distribution = [
        {
            "name": status,
            "count": count,
            "percentage": round(count / total_issues * 100, 2) if total_issues else 0,
            "color": _STATUS_COLORS.get(status.casefold(), "#8a789e"),
        }
        for status, count in sorted(
            status_counts.items(), key=lambda item: (-item[1], item[0].casefold())
        )
    ]

    team: dict[str, dict[str, Any]] = {}
    for issue in issues:
        raw_assignee = issue.get("assignee")
        assignee = (
            raw_assignee.strip()
            if isinstance(raw_assignee, str) and raw_assignee.strip()
            else "Unassigned"
        )
        team_key = assignee.casefold()
        row = team.setdefault(
            team_key,
            {
                "assignee": assignee,
                "issue_count": 0,
                "completed_count": 0,
                "story_points": 0,
                "points_issue_count": 0,
            },
        )
        row["issue_count"] += 1
        if status_key(issue.get("status"), normalize_aliases=aliases) in completed_status_set:
            row["completed_count"] += 1
        points = _valid_story_points(issue)
        if points is not None:
            row["story_points"] += points
            row["points_issue_count"] += 1

    team_rows = sorted(team.values(), key=lambda row: row["assignee"].casefold())
    for row in team_rows:
        row["completion_percentage"] = (
            round(row["completed_count"] / row["issue_count"] * 100, 2)
            if row["issue_count"]
            else 0
        )

    blockers = [
        _issue_summary(issue)
        for issue in issues
        if status_key(issue.get("status"), normalize_aliases=aliases) in blocked_status_set
    ]
    carryovers = [] if kanban else [
        _issue_summary(issue) for issue in issues if _is_carryover(issue)
    ]

    total_points = _metric_number(metrics, "total_story_points")
    completed_points = _metric_number(metrics, "completed_story_points")
    completion_percentage = _metric_number(metrics, "completion_percentage")
    total_issue_count = _metric_number(metrics, "total_issue_count")
    completed_issue_count = _metric_number(metrics, "completed_issue_count")
    point_issue_count = _metric_number(metrics, "issues_with_story_points")
    missing_point_issue_count = _metric_number(metrics, "issues_missing_story_points")
    completed_point_issue_count = _metric_number(
        metrics, "completed_issues_with_story_points"
    )
    total_points_value = (
        _format_number(total_points)
        if point_issue_count is None
        or point_issue_count > 0
        or total_issue_count == 0
        else "Unavailable"
    )
    completed_points_value = (
        _format_number(completed_points)
        if completed_point_issue_count is None
        or completed_point_issue_count > 0
        or completed_issue_count == 0
        else "Unavailable"
    )
    kpis = [
        {"label": "Issues", "value": _format_number(total_issue_count)},
        {
            "label": "Completed",
            "value": (
                f"{_format_number(completed_issue_count)} "
                f"of {_format_number(total_issue_count)}"
            )
            if completed_issue_count is not None and total_issue_count is not None
            else "Unavailable",
        },
        {
            "label": "Issue completion",
            "value": (
                f"{completion_percentage:g}%"
                if completion_percentage is not None and total_issue_count
                else "Unavailable"
            ),
        },
        {"label": "Known story points", "value": total_points_value},
        {"label": "Known completed points", "value": completed_points_value},
        {
            "label": "Carryover",
            "value": _format_number(_metric_number(metrics, "carryover_count")),
        },
        {
            "label": "Blocked",
            "value": _format_number(_metric_number(metrics, "blocked_issue_count")),
        },
        {
            "label": "Unassigned",
            "value": _format_number(_metric_number(metrics, "unassigned_issue_count")),
        },
    ]
    if point_issue_count is not None and total_issue_count is not None:
        point_coverage = (
            f"Estimates present for {point_issue_count:g} of {total_issue_count:g} issues"
        )
    else:
        point_coverage = "Story-point coverage unavailable"
    if missing_point_issue_count:
        point_coverage += f"; {missing_point_issue_count:g} missing or invalid"

    if kanban:
        kpis = [
            {"label": "Snapshot issues", "value": _format_number(total_issue_count)},
            {"label": "Work in progress", "value": _format_number(_metric_number(metrics, "wip_count"))},
            {"label": "Backlog", "value": _format_number(_metric_number(metrics, "backlog_count"))},
            {"label": "Completed in snapshot", "value": _format_number(completed_issue_count)},
            {"label": "Known period completions", "value": _format_number(_metric_number(metrics, "completed_in_period"))},
            {"label": "Blocked", "value": _format_number(_metric_number(metrics, "blocked_issue_count"))},
            {"label": "Unassigned", "value": _format_number(_metric_number(metrics, "unassigned_issue_count"))},
            {"label": "Unmapped status", "value": _format_number(_metric_number(metrics, "unclassified_count"))},
        ]
        point_coverage = (
            f"Usable resolution dates for {_format_number(_metric_number(metrics, 'dated_completed_count'))} "
            f"of {_format_number(completed_issue_count)} currently completed issues. "
            "Known period completions are not full historical throughput; other KPIs describe the supplied snapshot."
        )

    metadata = [
        f"Project {project_key}" if project_key else None,
        f"Sprint ID {sprint_id}" if sprint_id and not kanban else None,
        f"Reporting period: {period_label}" if kanban and period_label else None,
        f"Generated {datetime.now().astimezone().strftime('%Y-%m-%d %H:%M %Z')}",
        f"Source: {source_label}",
    ]
    summary_labels = (
        ("sprint_progress", "Sprint progress"),
        ("major_blockers", "Major blockers"),
        ("carryover_observations", "Carryover observations"),
        ("potential_risks", "Potential risks"),
        ("recommended_follow_up_actions", "Recommended follow-up"),
    )
    if kanban:
        summary_labels = (
            ("flow_overview", "Flow overview"),
            ("potential_risks", "Potential risks"),
            ("recommended_follow_up_actions", "Recommended follow-up"),
        )
    executive_sections = []
    for key, label in summary_labels:
        content = (executive_summary or {}).get(key)
        if isinstance(content, str):
            items = [content]
        elif isinstance(content, Sequence) and not isinstance(content, (str, bytes)):
            items = [item for item in content if isinstance(item, str)]
        else:
            items = []
        if items:
            executive_sections.append({"title": label, "items": items})

    environment = Environment(
        loader=FileSystemLoader(str(_TEMPLATE_DIR)),
        autoescape=select_autoescape(("html", "xml")),
        trim_blocks=True,
        lstrip_blocks=True,
    )
    template = environment.get_template("report.html")
    chart_divs = []
    if include_charts:
        from .charts import kanban_figures, render_figures, scrum_figures, snapshot_figures
        figures = snapshot_figures(issues)
        if historical is not None:
            figures += kanban_figures(historical) if kanban else scrum_figures(historical)
        chart_divs = render_figures(figures)
    html = template.render(
        sprint_title=sprint_title,
        sprint_state=sprint_state,
        health=health,
        kanban=kanban,
        historical=historical,
        history_notice=history_notice, narrative=narrative,
        chart_divs=chart_divs,
        sprint_names=sprint_names,
        project_keys=project_keys,
        kpis=kpis,
        point_coverage=point_coverage,
        metadata=[value for value in metadata if value],
        status_distribution=status_distribution,
        team_rows=team_rows,
        blockers=blockers,
        carryovers=carryovers,
        data_quality_warnings=list(data_quality_warnings),
        executive_sections=executive_sections,
    )

    destination = Path(output_path) if output_path is not None else _DEFAULT_OUTPUT_PATH
    destination.parent.mkdir(parents=True, exist_ok=True)
    from uuid import uuid4
    target = destination
    while True:
        try:
            with target.open("x", encoding="utf-8") as stream:
                stream.write(html)
            return target
        except FileExistsError:
            target = destination.with_name(f"{destination.stem}-{uuid4().hex[:12]}{destination.suffix}")
