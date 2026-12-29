"""Deterministic sprint metrics for normalized Jira issues."""

import math
from collections.abc import Collection, Mapping, Sequence
from typing import Any

from .common_metrics import calculate_common_metrics, status_keys
from .data_processor import status_key


def _story_points(issue: Mapping[str, Any]) -> int | float | None:
    """Return a valid estimate, or None when an estimate is unavailable."""
    value = issue.get("story_points")
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
    ):
        return None
    try:
        if not math.isfinite(value) or value < 0:
            return None
    except OverflowError:
        return None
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
    blocked_statuses: Collection[str] = ("Blocked",), *, normalize_aliases: bool = True,
) -> dict[str, int | float]:
    """Calculate metrics for one sprint's normalized issues.

    Point totals include only valid estimates, and the result includes coverage
    counts so those known totals are not mistaken for complete sprint estimates.
    Completion percentage is rounded to two decimal places and is zero for an
    empty issue list.
    """
    completed_status_set = status_keys(completed_statuses, normalize_aliases=normalize_aliases)
    common = calculate_common_metrics(issues, completed_statuses, blocked_statuses, normalize_aliases=normalize_aliases)
    completed_issues = [
        issue for issue in issues if status_key(issue.get("status"), normalize_aliases=normalize_aliases) in completed_status_set
    ]
    total_issue_count = common["total_issue_count"]
    completed_issue_count = common["completed_issue_count"]
    estimated_points = [_story_points(issue) for issue in issues]
    completed_estimated_points = [
        _story_points(issue) for issue in completed_issues
    ]
    known_points = [points for points in estimated_points if points is not None]
    known_completed_points = [
        points for points in completed_estimated_points if points is not None
    ]

    return {
        **common,
        "completion_percentage": (
            round(completed_issue_count / total_issue_count * 100, 2)
            if total_issue_count
            else 0.0
        ),
        "total_story_points": sum(known_points),
        "completed_story_points": sum(known_completed_points),
        "issues_with_story_points": len(known_points),
        "issues_missing_story_points": total_issue_count - len(known_points),
        "completed_issues_with_story_points": len(known_completed_points),
        "completed_issues_missing_story_points": (
            completed_issue_count - len(known_completed_points)
        ),
        "carryover_count": sum(_is_carryover(issue) for issue in issues),
    }
