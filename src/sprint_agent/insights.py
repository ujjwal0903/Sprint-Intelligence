"""Evidence-based executive summaries for Jira sprint reports."""

import math
from collections.abc import Collection, Mapping, Sequence
from typing import Any

from .common_metrics import status_keys
from .data_processor import status_key


InsightSummary = dict[str, str | list[str]]


def _number(metrics: Mapping[str, Any], key: str) -> int | float | None:
    value = metrics.get(key)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        if math.isfinite(value) and value >= 0:
            return value
    except OverflowError:
        return None
    return None


def _count(metrics: Mapping[str, Any], key: str) -> int | None:
    value = _number(metrics, key)
    if value is None:
        return None
    if isinstance(value, float) and not value.is_integer():
        return None
    return int(value)


def _issue_is_carryover(issue: Mapping[str, Any]) -> bool:
    if issue.get("carried_over_from_sprint_id") is not None:
        return True
    labels = issue.get("labels")
    return isinstance(labels, Sequence) and not isinstance(labels, (str, bytes)) and any(
        isinstance(label, str) and label.strip().casefold() == "carryover"
        for label in labels
    )


def _issue_label(issue: Mapping[str, Any]) -> str:
    key = issue.get("key")
    summary = issue.get("summary")
    if isinstance(key, str) and key.strip() and isinstance(summary, str) and summary.strip():
        return f"{key.strip()}: {summary.strip()}"
    if isinstance(key, str) and key.strip():
        return key.strip()
    if isinstance(summary, str) and summary.strip():
        return summary.strip()
    return "Issue details unavailable"


def generate_insights(
    metrics: Mapping[str, Any],
    data_quality_warnings: Sequence[str] = (),
    issues: Sequence[Mapping[str, Any]] = (),
    blocked_statuses: Collection[str] = ("Blocked",), *, normalize_aliases: bool = True,
) -> InsightSummary:
    """Create a concise, deterministic summary using only supplied evidence.

    Issue records are optional, but are needed to identify blocker and carryover
    details. Missing metrics are described as unavailable rather than treated as
    zero. The returned dictionary contains only JSON-serializable strings/lists.
    """
    if not isinstance(metrics, Mapping):
        raise TypeError("metrics must be a mapping")
    if isinstance(data_quality_warnings, (str, bytes)) or not isinstance(
        data_quality_warnings, Sequence
    ):
        raise TypeError("data_quality_warnings must be a sequence of strings")
    if any(not isinstance(warning, str) for warning in data_quality_warnings):
        raise TypeError("each data-quality warning must be a string")
    if isinstance(issues, (str, bytes)) or not isinstance(issues, Sequence):
        raise TypeError("issues must be a sequence of issue mappings")
    if any(not isinstance(issue, Mapping) for issue in issues):
        raise TypeError("each issue must be a mapping")

    total_issues = _count(metrics, "total_issue_count")
    completed_issues = _count(metrics, "completed_issue_count")
    completion_percentage = _number(metrics, "completion_percentage")
    if completion_percentage is None and total_issues and completed_issues is not None:
        completion_percentage = round(completed_issues / total_issues * 100, 2)

    if total_issues == 0:
        sprint_progress = "No issues were supplied for this sprint."
    elif total_issues is not None and completed_issues is not None:
        if completion_percentage is None:
            sprint_progress = (
                f"{completed_issues} of {total_issues} issues are complete; "
                "completion percentage is unavailable."
            )
        else:
            sprint_progress = (
                f"{completed_issues} of {total_issues} issues are complete "
                f"({completion_percentage:g}%)."
            )
    else:
        sprint_progress = "Sprint progress is unavailable from the supplied metrics."

    blocked_count = _count(metrics, "blocked_issue_count")
    blocked_set = status_keys(blocked_statuses, normalize_aliases=normalize_aliases)
    blocked_issues = [issue for issue in issues if status_key(issue.get("status"), normalize_aliases=normalize_aliases) in blocked_set]
    effective_blocked_count = (
        max(blocked_count, len(blocked_issues))
        if blocked_count is not None
        else len(blocked_issues)
        if issues
        else None
    )
    if blocked_issues:
        major_blockers = [_issue_label(issue) for issue in blocked_issues]
        if blocked_count is not None and blocked_count > len(blocked_issues):
            major_blockers.append(
                f"{blocked_count - len(blocked_issues)} additional blocked "
                "issue detail(s) were not supplied."
            )
    elif blocked_count is None:
        major_blockers = ["Blocked issue details are unavailable."]
    elif blocked_count:
        major_blockers = [
            f"{blocked_count} blocked issue(s) recorded; issue details were not supplied."
        ]
    else:
        major_blockers = ["No blocked issues recorded."]

    carryover_count = _count(metrics, "carryover_count")
    carryover_issues = [issue for issue in issues if _issue_is_carryover(issue)]
    effective_carryover_count = (
        max(carryover_count, len(carryover_issues))
        if carryover_count is not None
        else len(carryover_issues)
        if issues
        else None
    )
    if carryover_issues:
        carryover_observations = [
            f"{len(carryover_issues)} carryover issue(s) identified in the issue data."
        ]
        carryover_observations.extend(
            _issue_label(issue) for issue in carryover_issues
        )
        if carryover_count is not None and carryover_count > len(carryover_issues):
            carryover_observations.append(
                f"{carryover_count - len(carryover_issues)} additional "
                "carryover issue detail(s) were not supplied."
            )
    elif carryover_count is None:
        carryover_observations = ["Carryover information is unavailable."]
    elif carryover_count:
        carryover_observations = [
            f"{carryover_count} carryover issue(s) recorded; issue details were not supplied."
        ]
    else:
        carryover_observations = ["No carryover issues recorded."]

    unassigned_count = _count(metrics, "unassigned_issue_count")
    observed_unassigned_count = sum(
        issue.get("assignee") is None
        or (
            isinstance(issue.get("assignee"), str)
            and not issue.get("assignee").strip()
        )
        for issue in issues
    )
    if unassigned_count is None and issues:
        unassigned_count = observed_unassigned_count
    incomplete_count = (
        max(total_issues - completed_issues, 0)
        if total_issues is not None and completed_issues is not None
        else None
    )
    potential_risks = []
    if effective_blocked_count:
        potential_risks.append(
            f"{effective_blocked_count} blocked issue(s) are indicated by the supplied data."
        )
    if (
        blocked_count is not None
        and issues
        and blocked_count != len(blocked_issues)
    ):
        potential_risks.append(
            "The blocked-issue metric differs from the issue records; verify the inputs."
        )
    if effective_carryover_count:
        potential_risks.append(
            f"{effective_carryover_count} carryover issue(s) are indicated by the supplied data."
        )
    if (
        carryover_count is not None
        and issues
        and carryover_count != len(carryover_issues)
    ):
        potential_risks.append(
            "The carryover metric differs from the issue records; verify the inputs."
        )
    if incomplete_count:
        potential_risks.append(f"{incomplete_count} issue(s) are not marked complete.")
    if unassigned_count:
        potential_risks.append(f"{unassigned_count} issue(s) are unassigned.")
    if data_quality_warnings:
        potential_risks.append(
            f"{len(data_quality_warnings)} data-quality warning(s) may affect "
            "interpretation of the report."
        )
    if not potential_risks:
        potential_risks.append("No risks are indicated by the supplied metrics or issues.")

    recommended_actions = []
    if effective_blocked_count:
        recommended_actions.append(
            "Review the blocked issues and confirm their next steps."
        )
    if effective_carryover_count:
        recommended_actions.append(
            "Review carryover issues and confirm their owners and planned follow-up."
        )
    if incomplete_count:
        recommended_actions.append(
            f"Review the {incomplete_count} issue(s) not marked complete."
        )
    if unassigned_count:
        recommended_actions.append(
            f"Assign owners to the {unassigned_count} unassigned issue(s)."
        )
    if data_quality_warnings:
        recommended_actions.append(
            "Review the data-quality warnings before relying on affected metrics."
        )
    if not recommended_actions:
        recommended_actions.append("No follow-up action is indicated by the supplied data.")

    return {
        "sprint_progress": sprint_progress,
        "major_blockers": major_blockers,
        "carryover_observations": carryover_observations,
        "potential_risks": potential_risks,
        "recommended_follow_up_actions": recommended_actions,
        "data_quality_warnings": list(data_quality_warnings),
    }
