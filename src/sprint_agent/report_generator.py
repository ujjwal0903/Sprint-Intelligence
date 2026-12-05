"""Render self-contained HTML sprint reports from issue and metric data."""

import math
from collections import defaultdict
from collections.abc import Collection, Mapping, Sequence
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, select_autoescape


_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_TEMPLATE_DIR = _PROJECT_ROOT / "templates"
_DEFAULT_OUTPUT_PATH = _PROJECT_ROOT / "output" / "sprint-report.html"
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


def _metric_number(metrics: Mapping[str, Any], key: str) -> int | float:
    value = metrics.get(key, 0)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0
    try:
        if math.isfinite(value):
            return value
    except OverflowError:
        pass
    return 0


def _format_number(value: int | float) -> str:
    return f"{value:g}"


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
) -> Path:
    """Render a local, self-contained HTML report and return its output path.

    The issue list should represent the sprint being reported. Statuses listed in
    ``completed_statuses`` are treated as completed in the team breakdown.
    """
    completed_status_set = {
        status.strip().casefold()
        for status in completed_statuses
        if isinstance(status, str) and status.strip()
    }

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
    sprint_title = (
        sprint_names[0]
        if len(sprint_names) == 1
        else f"{len(sprint_names)} sprints"
        if sprint_names
        else "Sprint report"
    )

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
            },
        )
        row["issue_count"] += 1
        if _display_status(issue).casefold() in completed_status_set:
            row["completed_count"] += 1
        points = _valid_story_points(issue)
        if points is not None:
            row["story_points"] += points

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
        if _display_status(issue).casefold() == "blocked"
    ]
    carryovers = [
        _issue_summary(issue) for issue in issues if _is_carryover(issue)
    ]

    total_points = _metric_number(metrics, "total_story_points")
    completed_points = _metric_number(metrics, "completed_story_points")
    completion_percentage = _metric_number(metrics, "completion_percentage")
    kpis = [
        {"label": "Issues", "value": str(_metric_number(metrics, "total_issue_count"))},
        {
            "label": "Completed",
            "value": (
                f"{_metric_number(metrics, 'completed_issue_count'):g} "
                f"of {_metric_number(metrics, 'total_issue_count'):g}"
            ),
        },
        {"label": "Completion", "value": f"{completion_percentage:g}%"},
        {"label": "Story points", "value": _format_number(total_points)},
        {"label": "Completed points", "value": _format_number(completed_points)},
        {
            "label": "Carryover",
            "value": str(_metric_number(metrics, "carryover_count")),
        },
    ]

    environment = Environment(
        loader=FileSystemLoader(str(_TEMPLATE_DIR)),
        autoescape=select_autoescape(("html", "xml")),
        trim_blocks=True,
        lstrip_blocks=True,
    )
    template = environment.get_template("report.html")
    html = template.render(
        sprint_title=sprint_title,
        sprint_names=sprint_names,
        project_keys=project_keys,
        kpis=kpis,
        status_distribution=status_distribution,
        team_rows=team_rows,
        blockers=blockers,
        carryovers=carryovers,
        data_quality_warnings=list(data_quality_warnings),
    )

    destination = Path(output_path) if output_path is not None else _DEFAULT_OUTPUT_PATH
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(html, encoding="utf-8")
    return destination
