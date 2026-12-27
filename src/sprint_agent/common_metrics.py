"""Metrics that are meaningful for both sprint and continuous-flow reports."""
from collections.abc import Collection, Mapping, Sequence
from typing import Any

from .data_processor import status_key


def status_keys(statuses: Collection[str], *, normalize_aliases: bool = True) -> set[str]:
    return {
        status_key(value, normalize_aliases=normalize_aliases)
        for value in statuses if isinstance(value, str) and value.strip()
    }


def calculate_common_metrics(
    issues: Sequence[Mapping[str, Any]],
    completed_statuses: Collection[str] = ("Done",),
    blocked_statuses: Collection[str] = ("Blocked",),
    *, normalize_aliases: bool = True,
) -> dict[str, int]:
    """Count the supplied, normalized snapshot without inferring history."""
    done = status_keys(completed_statuses, normalize_aliases=normalize_aliases)
    blocked = status_keys(blocked_statuses, normalize_aliases=normalize_aliases)
    return {
        "total_issue_count": len(issues),
        "completed_issue_count": sum(status_key(i.get("status"), normalize_aliases=normalize_aliases) in done for i in issues),
        "blocked_issue_count": sum(status_key(i.get("status"), normalize_aliases=normalize_aliases) in blocked for i in issues),
        "unassigned_issue_count": sum(
            i.get("assignee") is None
            or (isinstance(i.get("assignee"), str) and not i["assignee"].strip())
            for i in issues
        ),
    }
