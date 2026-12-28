"""Load, validate, and normalize canonical Jira issue records."""

import json
import math
from collections.abc import Collection, Mapping, Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


COMMON_REQUIRED_FIELDS = ("key", "project_key", "summary", "issue_type", "status")
REQUIRED_FIELDS = (*COMMON_REQUIRED_FIELDS, "sprint_id", "sprint_name")

_OPTIONAL_DEFAULTS: dict[str, Any] = {
    "priority": None,
    "assignee": None,
    "story_points": None,
    "created_date": None,
    "updated_date": None,
    "resolution_date": None,
    "labels": [],
}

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


def _valid_sprint_id(sprint_id: Any) -> bool:
    if isinstance(sprint_id, bool):
        return False
    if isinstance(sprint_id, int):
        if sprint_id <= 0:
            return False
        try:
            str(sprint_id)
        except ValueError:
            return False
        return True
    if isinstance(sprint_id, str):
        value = sprint_id.strip()
        if not value.isdigit():
            return False
        try:
            return int(value) > 0
        except ValueError:
            return False
    return False


def sprint_identity(issue: Any) -> tuple[str, str] | None:
    """Return a canonical sprint ID/name pair, or None for invalid identity."""
    if not isinstance(issue, Mapping):
        return None
    sprint_id = issue.get("sprint_id")
    sprint_name = issue.get("sprint_name")
    if (
        not _valid_sprint_id(sprint_id)
        or not isinstance(sprint_name, str)
        or not sprint_name.strip()
    ):
        return None
    try:
        canonical_id = (
            str(int(sprint_id)) if isinstance(sprint_id, str) else str(sprint_id)
        )
    except ValueError:
        return None
    return canonical_id, sprint_name.strip()


def parse_timestamp(value: Any) -> datetime | None:
    """Parse an ISO date/time as UTC for consistent duplicate comparisons."""
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        timestamp = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if timestamp.tzinfo is None:
        timestamp = timestamp.replace(tzinfo=timezone.utc)
    return timestamp.astimezone(timezone.utc)


def validate_issue(issue: Any, board_type: str = "scrum") -> list[str]:
    """Return structural errors for an issue; nullable optional fields are allowed."""
    if not isinstance(issue, Mapping):
        return ["record must be a JSON object"]

    errors = []
    required = REQUIRED_FIELDS if board_type == "scrum" else COMMON_REQUIRED_FIELDS
    missing_fields = [field for field in required if field not in issue]
    if missing_fields:
        errors.append(f"missing required fields: {', '.join(missing_fields)}")

    text_fields = (*COMMON_REQUIRED_FIELDS, "sprint_name") if board_type == "scrum" else COMMON_REQUIRED_FIELDS
    for field in text_fields:
        value = issue.get(field)
        if not isinstance(value, str) or not value.strip():
            errors.append(f"{field} must be a non-empty string")

    if board_type == "scrum" and not _valid_sprint_id(issue.get("sprint_id")):
        errors.append("sprint_id must be a positive integer or numeric string")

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
    """Return a finite, non-negative estimate, or None with a warning."""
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
        try:
            number = float(value)
        except OverflowError:
            return None, f"invalid story points value {value!r}; set to None"
    else:
        return None, f"invalid story points value {value!r}; set to None"

    if not math.isfinite(number) or number < 0:
        return None, f"invalid story points value {value!r}; set to None"
    if number.is_integer():
        return int(number), None
    return number, None


def status_key(status: Any, *, normalize_aliases: bool = True) -> str:
    """Canonical comparison key shared by metrics and configured workflows."""
    if normalize_aliases:
        return normalize_status(status)[0].casefold()
    return " ".join(status.split()).casefold() if isinstance(status, str) and status.strip() else "unknown"


def _normalize_issue(
    issue: Mapping[str, Any], board_type: str, configured_statuses: Collection[str], normalize_aliases: bool,
) -> tuple[dict[str, Any], list[str]]:
    normalized = dict(issue)
    warnings = []
    key = normalized["key"].strip()
    normalized["key"] = key

    for field, default in _OPTIONAL_DEFAULTS.items():
        if field not in normalized:
            normalized[field] = default.copy() if isinstance(default, list) else default
            if field in {"priority", "resolution_date", "labels"}:
                warnings.append(f"{key}: optional field '{field}' is missing")

    text_fields = ("project_key", "summary", "issue_type")
    if board_type == "scrum":
        text_fields += ("sprint_name",)
    for field in text_fields:
        normalized[field] = normalized[field].strip()

    if board_type == "scrum":
        sprint_id = normalized["sprint_id"]
        if isinstance(sprint_id, str):
            normalized["sprint_id"] = sprint_id.strip()
    else:
        # Kanban is a continuous board; sprint metadata is not a metric input.
        normalized.pop("sprint_id", None)
        normalized.pop("sprint_name", None)

    if normalize_aliases:
        status, status_warning = normalize_status(normalized["status"])
        if status_warning and status_key(status) not in configured_statuses:
            warnings.append(f"{key}: {status_warning}")
    else:
        status = " ".join(normalized["status"].split())
        if configured_statuses and status_key(status, normalize_aliases=False) not in configured_statuses:
            warnings.append(f"{key}: unmapped workflow status '{status}' preserved")
    normalized["status"] = status

    points, points_warning = normalize_story_points(normalized["story_points"])
    normalized["story_points"] = points
    if points_warning and board_type == "scrum":
        warnings.append(f"{key}: {points_warning}")

    priority = normalized["priority"]
    if priority is not None:
        if isinstance(priority, str) and priority.strip():
            normalized["priority"] = priority.strip()
        else:
            normalized["priority"] = None
            warnings.append(f"{key}: invalid priority; set to None")

    assignee = normalized["assignee"]
    if assignee is None or (isinstance(assignee, str) and not assignee.strip()):
        normalized["assignee"] = None
        warnings.append(f"{key}: issue is unassigned")
    elif isinstance(assignee, str):
        normalized["assignee"] = assignee.strip()
    else:
        normalized["assignee"] = None
        warnings.append(f"{key}: invalid assignee; set to None")

    labels = normalized["labels"]
    if not isinstance(labels, list):
        normalized["labels"] = []
        warnings.append(f"{key}: invalid labels; set to an empty list")
    else:
        valid_labels = [
            label.strip()
            for label in labels
            if isinstance(label, str) and label.strip()
        ]
        if len(valid_labels) != len(labels):
            warnings.append(f"{key}: non-string or empty labels were removed")
        normalized["labels"] = valid_labels

    parsed_dates: dict[str, datetime | None] = {}
    for field in ("created_date", "updated_date", "resolution_date"):
        value = normalized[field]
        if value is None:
            parsed_dates[field] = None
            if field != "resolution_date":
                warnings.append(f"{key}: {field} is missing")
            continue
        parsed = parse_timestamp(value)
        if parsed is None:
            normalized[field] = None
            warnings.append(f"{key}: invalid {field} value {value!r}; set to None")
        parsed_dates[field] = parsed

    created = parsed_dates["created_date"]
    updated = parsed_dates["updated_date"]
    resolved = parsed_dates["resolution_date"]
    if created and updated and created > updated:
        warnings.append(f"{key}: created_date is later than updated_date")
    if resolved and created and resolved < created:
        warnings.append(f"{key}: resolution_date is earlier than created_date")

    carried_from_id = normalized.get("carried_over_from_sprint_id")
    if carried_from_id is not None and not _valid_sprint_id(carried_from_id):
        normalized["carried_over_from_sprint_id"] = None
        warnings.append(f"{key}: invalid carried_over_from_sprint_id; set to None")
    carried_from_name = normalized.get("carried_over_from_sprint_name")
    if carried_from_name is not None and (
        not isinstance(carried_from_name, str) or not carried_from_name.strip()
    ):
        normalized["carried_over_from_sprint_name"] = None
        warnings.append(f"{key}: invalid carried_over_from_sprint_name; set to None")
    elif isinstance(carried_from_name, str):
        normalized["carried_over_from_sprint_name"] = carried_from_name.strip()

    return normalized, warnings


def _snapshot_key(issue: Mapping[str, Any]) -> tuple[str, str]:
    """Identify an issue snapshot by its key and sprint, not key alone."""
    identity = sprint_identity(issue)
    if identity is None:
        raise ValueError(f"Issue {issue['key']} has an invalid sprint identity")
    return str(issue["key"]).casefold(), identity[0]


def deduplicate_issues(
    issues: Sequence[dict[str, Any]], board_type: str = "scrum",
) -> tuple[list[dict[str, Any]], list[str]]:
    """Deduplicate by issue+sprint (Scrum) or by issue (Kanban).

    The first record wins when update timestamps are equal or both invalid.
    Records for the same issue in different sprints are distinct snapshots and
    are retained.
    """
    deduplicated: dict[tuple[str, str], dict[str, Any]] = {}
    warnings = []
    sprint_ids_by_key: dict[str, set[str]] = {}

    for issue in issues:
        issue_key = str(issue["key"]).casefold()
        snapshot_key = _snapshot_key(issue) if board_type == "scrum" else (issue_key, "")
        if board_type == "scrum":
            sprint_ids_by_key.setdefault(issue_key, set()).add(snapshot_key[1])
        existing = deduplicated.get(snapshot_key)
        if existing is None:
            deduplicated[snapshot_key] = issue
            continue

        current_timestamp = parse_timestamp(issue.get("updated_date"))
        existing_timestamp = parse_timestamp(existing.get("updated_date"))
        scope = f"in sprint '{issue['sprint_name']}'" if board_type == "scrum" else "in Kanban snapshot"
        warnings.append(
            f"duplicate issue key '{issue['key']}' {scope} found; kept the latest valid updated_date "
            "(first record wins ties or when both timestamps are invalid)"
        )
        if current_timestamp and (
            existing_timestamp is None or current_timestamp > existing_timestamp
        ):
            deduplicated[snapshot_key] = issue

    for issue_key, sprint_ids in sprint_ids_by_key.items():
        if len(sprint_ids) > 1:
            warnings.append(
                f"issue key '{issue_key}' appears in multiple sprint snapshots; "
                "each sprint record was retained"
            )

    return list(deduplicated.values()), warnings


def process_issues(
    records: Sequence[Any], board_type: str = "scrum",
    configured_statuses: Collection[str] = (), *, normalize_aliases: bool | None = None,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Validate and normalize records, returning retained issues and warnings."""
    if board_type not in {"scrum", "kanban"}:
        raise ValueError(f"Unsupported board type: {board_type}")
    aliases = board_type == "scrum" if normalize_aliases is None else normalize_aliases
    recognized_statuses = {status_key(status, normalize_aliases=aliases) for status in configured_statuses}
    normalized_issues = []
    warnings = []

    for record_number, record in enumerate(records, start=1):
        errors = validate_issue(record, board_type)
        if errors:
            issue_key = record.get("key") if isinstance(record, Mapping) else None
            context = f" ({issue_key})" if issue_key else ""
            warnings.append(
                f"record {record_number}{context}: {'; '.join(errors)}; discarded"
            )
            continue

        normalized_issue, issue_warnings = _normalize_issue(record, board_type, recognized_statuses, aliases)
        normalized_issues.append(normalized_issue)
        warnings.extend(
            f"record {record_number}: {warning}" for warning in issue_warnings
        )

    deduplicated_issues, duplicate_warnings = deduplicate_issues(normalized_issues, board_type)
    warnings.extend(duplicate_warnings)
    return deduplicated_issues, warnings


def load_issues(
    path: str | Path,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Load a top-level JSON array of canonical Jira issues and normalize it."""
    with Path(path).open(encoding="utf-8") as file:
        records = json.load(file)

    if not isinstance(records, list):
        raise ValueError("Jira issue JSON must contain a top-level array")

    return process_issues(records)
