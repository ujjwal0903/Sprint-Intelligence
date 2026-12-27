"""Snapshot-based Kanban metrics without treating a date window as a sprint."""
from collections.abc import Collection, Mapping, Sequence
from datetime import date
from typing import Any

from .common_metrics import calculate_common_metrics, status_keys
from .data_processor import parse_timestamp, status_key


def calculate_kanban_metrics(
    issues: Sequence[Mapping[str, Any]],
    start_date: date,
    end_date: date,
    *,
    completed_statuses: Collection[str],
    wip_statuses: Collection[str],
    backlog_statuses: Collection[str] = ("To Do",),
    blocked_statuses: Collection[str] = ("Blocked",),
) -> tuple[dict[str, int], list[str]]:
    """Count current WIP and dated resolutions in an inclusive UTC date window.

    A resolution date on a currently completed issue is a snapshot-based proxy,
    not proof of complete historical throughput. Reopened items, missing/invalid
    dates, and chronology conflicts must not be silently counted.
    """
    if start_date > end_date:
        raise ValueError("Start date must be on or before end date")
    done, wip, backlog = (status_keys(group, normalize_aliases=False)
                          for group in (completed_statuses, wip_statuses, backlog_statuses))
    if not done or not wip or done & wip or done & backlog or wip & backlog:
        raise ValueError("Kanban completed, WIP and backlog status groups must be disjoint")
    metrics = calculate_common_metrics(issues, completed_statuses, blocked_statuses, normalize_aliases=False)
    warnings = []
    completed_in_period = dated_completed = 0
    for issue in issues:
        status = status_key(issue.get("status"), normalize_aliases=False)
        resolved = parse_timestamp(issue.get("resolution_date"))
        created = parse_timestamp(issue.get("created_date"))
        updated = parse_timestamp(issue.get("updated_date"))
        key = issue.get("key", "Unknown issue")
        if status not in done:
            if resolved:
                warnings.append(f"{key}: resolution date on non-completed item ignored (possibly reopened)")
            continue
        if not resolved or (created and resolved < created) or (updated and resolved > updated):
            warnings.append(f"{key}: missing or inconsistent resolution date; excluded from period completions")
            continue
        dated_completed += 1
        if start_date <= resolved.date() <= end_date:
            completed_in_period += 1
    unclassified = [i for i in issues if status_key(i.get("status"), normalize_aliases=False) not in done | wip | backlog]
    warnings.extend(
        f"{i.get('key', 'Unknown issue')}: workflow status '{i.get('status')}' is not mapped to backlog, WIP or completed"
        for i in unclassified
    )
    metrics.update(
        wip_count=sum(status_key(i.get("status"), normalize_aliases=False) in wip for i in issues),
        backlog_count=sum(status_key(i.get("status"), normalize_aliases=False) in backlog for i in issues),
        unclassified_count=len(unclassified),
        completed_in_period=completed_in_period,
        dated_completed_count=dated_completed,
    )
    return metrics, warnings


def generate_kanban_insights(metrics: Mapping[str, int]) -> dict[str, list[str]]:
    """Explain the snapshot and identify follow-up work without sprint language."""
    wip, blocked, unmapped = metrics["wip_count"], metrics["blocked_issue_count"], metrics["unclassified_count"]
    missing_dates = metrics["completed_issue_count"] - metrics["dated_completed_count"]
    risks, actions = [], []
    if blocked:
        risks.append(f"{blocked} blocked issue(s) in the supplied board snapshot.")
        actions.append("Review blockers with the team.")
    if unmapped:
        risks.append(f"{unmapped} issue(s) have an unmapped workflow status; WIP coverage is incomplete.")
        actions.append("Verify the board's workflow mapping.")
    if missing_dates:
        risks.append(f"{missing_dates} completed issue(s) lack a usable resolution date.")
        actions.append("Validate resolution-date coverage before interpreting period completions.")
    if metrics["unassigned_issue_count"]:
        risks.append(f"{metrics['unassigned_issue_count']} unassigned issue(s).")
        actions.append("Review ownership of unassigned work.")
    return {
        "flow_overview": [f"{wip} started-but-unfinished item(s) in the supplied snapshot.",
                          f"{metrics['completed_in_period']} currently completed item(s) have a usable resolution date in the selected period."],
        "potential_risks": risks or ["No specific risks indicated by the supplied snapshot."],
        "recommended_follow_up_actions": actions or ["Review the snapshot with the team."],
    }
