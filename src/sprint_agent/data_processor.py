"""Load, validate, and normalize Jira issue records."""

import json
import math
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any


REQUIRED_FIELDS = (
    "key",
    "project_key",
    "summary",
    "issue_type",
    "status",
    "priority",
    "assignee",
    "sprint_id",
    "sprint_name",
    "created_date",
    "updated_date",
    "resolution_date",
    "labels",
)

_STATUS_ALIASES = {
    "backlog": "To Do",
    "blocked": "Blocked",
    "closed": "Done",
    "done": "Done",
    "in progress": "In Progress",
    "open": "To Do",
    "reopened": "To Do",
    "resolved": "Done",
    "selected for development": "To Do",
    "to do": "To Do",
    "work in progress": "In Progress",
}


def validate_issue(issue: Any) -> list[str]:
    """Return validation errors for an issue record; nullable values are allowed."""
    if not isinstance(issue, Mapping):
        return ["record must be a JSON object"]

    errors = []
    missing_fields = [field for field in REQUIRED_FIELDS if field not in issue]
    if missing_fields:
        errors.append(f"missing required fields: {', '.join(missing_fields)}")

    key = issue.get("key")
    if not isinstance(key, str) or not key.strip():
        errors.append("key must be a non-empty string")

    return errors


def normalize_status(status: Any) -> tuple[str, str | None]:
    """Map known Jira statuses to common categories and preserve unknown values."""
    if not isinstance(status, str) or not status.strip():
        return "Unknown", "status is missing or is not a string"

    cleaned_status = " ".join(status.split())
    normalized = _STATUS_ALIASES.get(cleaned_status.casefold())
    if normalized is not None:
        return normalized, None

    return cleaned_status, f"unrecognized status '{cleaned_status}' preserved"


def normalize_story_points(value: Any) -> tuple[int | float | None, str | None]:
    """Return a non-negative numeric estimate, or None with a warning."""
    if value is None:
        return None, "story points are missing"
    if isinstance(value, bool):
        return None, "story points must be a non-negative number"

    if isinstance(value, str):
        try:
            number = float(value.strip())
        except ValueError:
            return None, f"invalid story points value {value!r}; set to None"
    elif isinstance(value, (int, float)):
        number = float(value)
    else:
        return None, f"invalid story points value {value!r}; set to None"

    if not math.isfinite(number) or number < 0:
        return None, f"invalid story points value {value!r}; set to None"
    if number.is_integer():
        return int(number), None
    return number, None


def deduplicate_issues(
    issues: Sequence[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[str]]:
    """Deduplicate by issue key, retaining the record with the latest update date."""
    deduplicated: dict[str, dict[str, Any]] = {}
    warnings = []

    for issue in issues:
        key = issue["key"]
        existing = deduplicated.get(key)
        if existing is None:
            deduplicated[key] = issue
            continue

        warnings.append(
            f"duplicate issue key '{key}' found; kept the record with the latest "
            "updated_date (the later record wins when dates are equal)"
        )
        current_updated = issue.get("updated_date")
        existing_updated = existing.get("updated_date")
        if str(current_updated or "") >= str(existing_updated or ""):
            deduplicated[key] = issue

    return list(deduplicated.values()), warnings


def process_issues(
    records: Sequence[Any],
) -> tuple[list[dict[str, Any]], list[str]]:
    """Validate and normalize records, returning retained issues and quality warnings."""
    normalized_issues = []
    warnings = []

    for record_number, record in enumerate(records, start=1):
        errors = validate_issue(record)
        if errors:
            issue_key = record.get("key") if isinstance(record, Mapping) else None
            context = f" ({issue_key})" if issue_key else ""
            warnings.append(
                f"record {record_number}{context}: {'; '.join(errors)}; discarded"
            )
            continue

        issue = dict(record)
        issue_key = issue["key"]
        status, status_warning = normalize_status(issue["status"])
        issue["status"] = status
        if status_warning:
            warnings.append(f"record {record_number} ({issue_key}): {status_warning}")

        story_points, points_warning = normalize_story_points(
            issue.get("story_points")
        )
        issue["story_points"] = story_points
        if points_warning:
            warnings.append(f"record {record_number} ({issue_key}): {points_warning}")

        assignee = issue["assignee"]
        if assignee is None or (
            isinstance(assignee, str) and not assignee.strip()
        ):
            issue["assignee"] = None
            warnings.append(f"record {record_number} ({issue_key}): issue is unassigned")

        normalized_issues.append(issue)

    deduplicated_issues, duplicate_warnings = deduplicate_issues(normalized_issues)
    warnings.extend(duplicate_warnings)
    return deduplicated_issues, warnings


def load_issues(
    path: str | Path,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Load a JSON array of Jira issues and return normalized issues and warnings."""
    with Path(path).open(encoding="utf-8") as file:
        records = json.load(file)

    if not isinstance(records, list):
        raise ValueError("Jira issue JSON must contain a top-level array")

    return process_issues(records)
