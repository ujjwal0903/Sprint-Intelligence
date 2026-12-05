"""Deterministic sprint metrics for normalized Jira issues."""

import math
from collections.abc import Collection, Mapping, Sequence
from typing import Any


def _story_points(issue: Mapping[str, Any]) -> int | float:
    """Return a valid estimate, treating missing or malformed values as zero."""
    value = issue.get("story_points")
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
        or value < 0
    ):
        return 0
    return value


def _is_carryover(issue: Mapping[str, Any]) -> bool:
    """Return whether an issue carries an explicit origin or carryover label."""
    if issue.get("carried_over_from_sprint_id") is not None:
        return True

    labels = issue.get("labels")
    return isinstance(labels, Sequence) and any(
        isinstance(label, str) and label.strip().casefold() == "carryover"
        for label in labels
    )


def calculate_sprint_metrics(
    issues: Sequence[Mapping[str, Any]],
    completed_statuses: Collection[str] = ("Done",),
) -> dict[str, int | float]:
    """Calculate metrics for one sprint's normalized issues.

    Missing or invalid story point values do not contribute to point totals.
    Completion percentage is rounded to two decimal places and is zero for an
    empty issue list.
    """
    completed_status_set = {
        status.strip().casefold()
        for status in completed_statuses
        if isinstance(status, str) and status.strip()
    }

    completed_issues = [
        issue
        for issue in issues
        if isinstance(issue.get("status"), str)
        and issue["status"].strip().casefold() in completed_status_set
    ]
    total_issue_count = len(issues)
    completed_issue_count = len(completed_issues)

    return {
        "total_issue_count": total_issue_count,
        "completed_issue_count": completed_issue_count,
        "completion_percentage": (
            round(completed_issue_count / total_issue_count * 100, 2)
            if total_issue_count
            else 0.0
        ),
        "total_story_points": sum(_story_points(issue) for issue in issues),
        "completed_story_points": sum(
            _story_points(issue) for issue in completed_issues
        ),
        "carryover_count": sum(_is_carryover(issue) for issue in issues),
        "blocked_issue_count": sum(
            isinstance(issue.get("status"), str)
            and issue["status"].strip().casefold() == "blocked"
            for issue in issues
        ),
        "unassigned_issue_count": sum(
            issue.get("assignee") is None
            or (
                isinstance(issue.get("assignee"), str)
                and not issue["assignee"].strip()
            )
            for issue in issues
        ),
    }
