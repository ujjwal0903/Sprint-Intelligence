"""Validate a canonical, explicitly complete lifecycle-history export.

The exporter (e.g. the Jira MCP agent) owns retrieval and reconstruction of each
issue's initial state. This module never infers history from current fields.
"""
from dataclasses import dataclass, replace
from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any

from .data_processor import normalize_story_points, status_key
from .coverage import Coverage, assess_manifest
from .workflow import WorkflowPolicy, policy_for


class HistoryUnavailable(ValueError):
    """The supplied history does not support the requested metric scope."""


@dataclass(frozen=True)
class State:
    status: str
    points: int | float | None = None
    sprint_ids: frozenset[str] = frozenset()


@dataclass(frozen=True)
class IssueHistory:
    key: str
    entries: tuple[tuple[datetime, State], ...]

    def at(self, cutoff: datetime, *, inclusive: bool = True) -> State | None:
        result = None
        for timestamp, state in self.entries:
            if timestamp > cutoff or (timestamp == cutoff and not inclusive):
                break
            result = state
        return result


@dataclass(frozen=True)
class SprintWindow:
    id: str
    name: str
    start: datetime
    end: datetime
    closed: bool


@dataclass(frozen=True)
class ProjectHistory:
    project_key: str
    board_type: str
    as_of: datetime
    issues: tuple[IssueHistory, ...]
    sprints: tuple[SprintWindow, ...]
    coverage: Coverage = Coverage()
    workflow_policy: WorkflowPolicy | None = None


def timestamp(value: Any) -> datetime:
    """Lifecycle timestamps must be explicit, timezone-aware ISO datetimes."""
    if not isinstance(value, str) or "T" not in value:
        raise ValueError("History timestamps require ISO datetime and timezone")
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            raise ValueError
        return dt.astimezone(timezone.utc)
    except (ValueError, OverflowError) as error:
        raise ValueError("Invalid or timezone-ambiguous history timestamp") from error


def _sprint_id(value: Any) -> str:
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        raise ValueError("Invalid sprint ID in history")
    try:
        text = str(value).strip()
        if not text.isascii() or not text.isdigit() or int(text) < 1:
            raise ValueError
        return str(int(text))
    except ValueError as error:
        raise ValueError("Invalid sprint ID in history") from error


def _state(fields: dict, previous: State | None, board_type: str) -> State:
    status = fields.get("status", previous.status if previous else None)
    if not isinstance(status, str) or not status.strip():
        raise ValueError("Each initial state must supply a non-empty status")
    points = fields.get("story_points", previous.points if previous else None)
    if points is not None:
        if isinstance(points, bool) or not isinstance(points, (int, float)):
            raise ValueError("History story_points must be numeric or null")
        points, warning = normalize_story_points(points)
        if warning:
            raise ValueError("History story_points must be finite non-negative numbers or null")
    sprints = previous.sprint_ids if previous else frozenset()
    if board_type == "scrum":
        if previous is None and "sprint_ids" not in fields:
            raise ValueError("Scrum initial history state requires sprint_ids (possibly empty)")
        if "sprint_ids" in fields:
            values = fields["sprint_ids"]
            if not isinstance(values, list):
                raise ValueError("History sprint_ids must be an array")
            sprints = frozenset(_sprint_id(value) for value in values)
    return State(" ".join(status.split()), points, sprints)


def _issues(records: Any, board_type: str, as_of: datetime, project_key: str) -> tuple[IssueHistory, ...]:
    if not isinstance(records, list):
        raise ValueError("History issues must be an array")
    result, seen = [], set()
    allowed = {"status", "story_points", "sprint_ids"}
    for record in records:
        if not isinstance(record, dict):
            raise ValueError("History issue must be an object")
        key = record.get("key")
        if not isinstance(key, str) or not key.strip() or not key.upper().startswith(project_key.upper() + "-"):
            raise ValueError("History issue key must belong to the selected project")
        if key.casefold() in seen:
            raise ValueError(f"Duplicate history issue: {key}")
        seen.add(key.casefold())
        created = timestamp(record.get("created_at"))
        initial = record.get("initial")
        if created > as_of or not isinstance(initial, dict) or set(initial) - allowed:
            raise ValueError(f"{key}: invalid initial history state")
        state = _state(initial, None, board_type)
        entries = [(created, state)]
        events = record.get("events")
        if not isinstance(events, list):
            raise ValueError(f"{key}: events must be an array")
        for event in events:
            if not isinstance(event, dict) or set(event) - (allowed | {"at"}) or not set(event) & allowed:
                raise ValueError(f"{key}: invalid history event")
            at = timestamp(event.get("at"))
            if not entries[-1][0] < at <= as_of:
                raise ValueError(f"{key}: events must be strictly ordered after creation and before/as of export")
            state = _state(event, state, board_type)
            entries.append((at, state))
        result.append(IssueHistory(key, tuple(entries)))
    return tuple(result)


def parse_issue_history(record, board_type, as_of, project_key):
    """Use the canonical timeline validator for one normalized raw issue."""
    return _issues([record], board_type, as_of, project_key)[0]


def load_history(path: str | Path, project_key: str, board_type: str) -> ProjectHistory:
    document = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(document, dict) or document.get("schema_version") != 1 or not isinstance(document.get("projects"), list):
        raise ValueError("Expected lifecycle history schema_version 1 and projects array")
    matches = [p for p in document["projects"] if isinstance(p, dict) and str(p.get("project_key", "")).casefold() == project_key.casefold()]
    if not matches:
        raise HistoryUnavailable(f"No lifecycle history was supplied for {project_key}.")
    if len(matches) != 1:
        raise ValueError(f"Duplicate project history: {project_key}")
    project = matches[0]
    if project.get("board_type") != board_type:
        raise ValueError(f"History board type disagrees with configured {board_type} board")
    if project.get("complete") is not True:
        raise HistoryUnavailable("Exporter did not confirm complete lifecycle and membership history.")
    as_of = timestamp(project.get("as_of"))
    issues = _issues(project.get("issues"), board_type, as_of, project_key)
    windows = []
    if board_type == "scrum":
        records = project.get("sprints")
        if not isinstance(records, list):
            raise ValueError("Scrum history requires sprint windows")
        seen = set()
        for sprint in records:
            if not isinstance(sprint, dict):
                raise ValueError("Sprint window must be an object")
            id_ = _sprint_id(sprint.get("id"))
            name = sprint.get("name")
            start, end = timestamp(sprint.get("start")), timestamp(sprint.get("end"))
            closed = sprint.get("closed")
            if (id_ in seen or not isinstance(name, str) or not name.strip() or start >= end
                    or not isinstance(closed, bool) or (closed and end > as_of)):
                raise ValueError("Invalid or duplicate sprint window; closed requires actual end within export")
            seen.add(id_)
            windows.append(SprintWindow(id_, name, start, end, closed))
    absent_estimates = [r["key"] for r in project["issues"] if "story_points" not in r["initial"]]
    unknown_estimates = project.get("unknown_estimates", [])
    if not isinstance(unknown_estimates, list) or not all(isinstance(k, str) for k in unknown_estimates):
        raise ValueError("Invalid unknown estimate keys")
    capture_count = project.get("captured_sprint_count", len(windows))
    if type(capture_count) is not int or capture_count < len(windows):
        raise ValueError("Invalid captured sprint count")
    coverage = assess_manifest(project.get("capture_manifest"), project_key, as_of,
                               [i.key for i in issues], capture_count,
                               unknown_memberships=project.get("unknown_memberships", []),
                               unknown_estimates=sorted(set(unknown_estimates + absent_estimates)),
                               board_type=board_type)
    capture_errors = project.get("capture_validation_issues", [])
    if not isinstance(capture_errors, list) or not all(isinstance(x, str) for x in capture_errors):
        raise ValueError("Invalid capture validation issues")
    if capture_errors:
        coverage = replace(coverage, state="missing" if coverage.state == "missing" else "unverified",
                           reasons=tuple(dict.fromkeys((*coverage.reasons, *capture_errors))))
    policy = policy_for({"board_type": board_type, "workflow_policy": project["workflow_policy"]}) if "workflow_policy" in project else None
    return ProjectHistory(project_key, board_type, as_of, issues,
                          tuple(sorted(windows, key=lambda s: (s.start, s.id))), coverage, policy)


def check_snapshot_coverage(history: ProjectHistory, issues: list[dict]) -> None:
    known = {issue.key.casefold() for issue in history.issues}
    missing = sorted({i["key"] for i in issues if i["key"].casefold() not in known})
    if missing:
        raise HistoryUnavailable(f"History lacks {len(missing)} supplied issue(s), e.g. {', '.join(missing[:3])}; historical metrics withheld.")


def is_done(state: State | None, done: set[str], *, aliases: bool) -> bool:
    return state is not None and status_key(state.status, normalize_aliases=aliases) in done
