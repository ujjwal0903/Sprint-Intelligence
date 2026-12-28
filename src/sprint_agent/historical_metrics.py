"""Deterministic calculations from validated lifecycle events, not snapshots."""
from collections import defaultdict
from copy import deepcopy
from datetime import date, datetime, time, timedelta, timezone
from math import ceil
from statistics import median
from typing import Any

from .common_metrics import status_keys
from .data_processor import status_key
from .workflow import history_aliases
from .history import HistoryUnavailable, ProjectHistory, SprintWindow, State, is_done


def _member(state: State | None, sprint_id: str) -> bool:
    return state is not None and sprint_id in state.sprint_ids


def _known_points(states: list[State]) -> tuple[int | float, int]:
    values = [s.points for s in states if s.points is not None]
    return sum(values), len(values)


def _sprint_row(history: ProjectHistory, window: SprintWindow, done: set[str], *, normalize_aliases: bool = True) -> dict[str, Any]:
    cutoff = window.end if window.closed else history.as_of
    if cutoff < window.start:
        raise HistoryUnavailable("Selected sprint has not begun in the supplied history.")
    initial, final, delivered, planned_delivered = [], [], [], 0
    planned_keys, delivered_keys, unfinished_keys = [], [], []
    added = removed = estimate_changes = 0
    initial_done = 0
    deltas: dict[datetime, list[int]] = defaultdict(lambda: [0, 0])
    for issue in history.issues:
        before = issue.at(window.start)
        is_planned = _member(before, window.id)
        if is_planned:
            planned_keys.append(issue.key)
            initial.append(before)
            initial_done += is_done(before, done, aliases=normalize_aliases)
        previous = before
        last_done = None
        finished_in_sprint = False
        # Start-state is inclusive; collect changes strictly after sprint start.
        prev_status = None
        for at, state in issue.entries:
            if at > cutoff:
                break
            now_done = is_done(state, done, aliases=normalize_aliases)
            if now_done and not is_done(prev_status, done, aliases=normalize_aliases):
                last_done = at
                finished_in_sprint = _member(state, window.id)
            prev_status = state
            if at <= window.start:
                continue
            was_in, now_in = _member(previous, window.id), _member(state, window.id)
            if now_in and not was_in:
                added += 1
            if was_in and not now_in:
                removed += 1
            if was_in and now_in and previous.points != state.points:
                estimate_changes += 1
            deltas[at][0] += int(now_in) - int(was_in)
            deltas[at][1] += int(now_in and now_done) - int(was_in and is_done(previous, done, aliases=normalize_aliases))
            previous = state
        after = issue.at(cutoff)
        if _member(after, window.id):
            final.append(after)
            if not is_done(after, done, aliases=normalize_aliases):
                unfinished_keys.append(issue.key)
            # Exclude items already Done before this sprint unless re-completed within it.
            if is_done(after, done, aliases=normalize_aliases) and finished_in_sprint and last_done and window.start < last_done <= cutoff:
                delivered.append(after)
                delivered_keys.append(issue.key)
                planned_delivered += int(is_planned)

    scope, completed = len(initial), initial_done
    timeline = [{"at": window.start.isoformat(), "scope": scope, "done": completed}]
    for at, (scope_delta, done_delta) in sorted(deltas.items()):
        if not (scope_delta or done_delta):
            continue
        scope += scope_delta
        completed += done_delta
        timeline.append({"at": at.isoformat(), "scope": scope, "done": completed})
    if timeline[-1]["at"] != cutoff.isoformat():
        timeline.append({"at": cutoff.isoformat(), "scope": scope, "done": completed})
    planned_points, planned_estimated = _known_points(initial)
    delivered_points, delivered_estimated = _known_points(delivered)
    return {
        "id": window.id, "name": window.name,
        "closed": window.closed,
        "cutoff": cutoff.isoformat(),
        "planned_issues": len(initial), "final_scope": len(final),
        "planned_keys": planned_keys, "delivered_keys": delivered_keys, "unfinished_keys": unfinished_keys,
        "final_estimated": _known_points(final)[1],
        "delivered_issues": len(delivered), "planned_delivered": planned_delivered,
        "planned_known_points": planned_points, "planned_estimated": planned_estimated,
        "delivered_known_points": delivered_points, "delivered_estimated": delivered_estimated,
        "added_events": added, "removed_events": removed, "estimate_changes": estimate_changes,
        "timeline": timeline,
    }


class SprintFacts:
    """Capture-local cache, with defensive copies for distinct report views."""
    def __init__(self, history, completed_statuses, *, normalize_aliases=None):
        self.history = history
        self.aliases = history_aliases(history, normalize_aliases)
        self.done = status_keys(completed_statuses, normalize_aliases=self.aliases)
        self._rows = {}

    def row(self, window):
        if window not in self.history.sprints:
            raise ValueError("Sprint window does not belong to the facts capture")
        if window not in self._rows:
            self._rows[window] = _sprint_row(self.history, window, self.done,
                                            normalize_aliases=self.aliases)
        return deepcopy(self._rows[window])


def scrum_history(history: ProjectHistory, sprint_id: str | None, completed_statuses: list[str], *, normalize_aliases: bool | None = None, facts: SprintFacts | None = None) -> dict[str, Any]:
    selected = next((s for s in history.sprints if s.id == sprint_id), None)
    if selected is None:
        raise HistoryUnavailable("Sprint start/end metadata is missing; commitment and burnup are unavailable.")
    normalize_aliases = history_aliases(history, normalize_aliases)
    facts = facts or SprintFacts(history, completed_statuses, normalize_aliases=normalize_aliases)
    if facts.history != history or facts.aliases != normalize_aliases or facts.done != status_keys(completed_statuses, normalize_aliases=normalize_aliases):
        raise ValueError("Sprint facts scope or workflow policy mismatch")
    active = facts.row(selected)
    # Closed iterations only, up to the selected iteration; never leak later sprints.
    velocity = [facts.row(s) for s in history.sprints
                if s.closed and s.start <= selected.start and s.end <= (selected.end if selected.closed else history.as_of)]
    return {"type": "scrum", "selected": active, "velocity": velocity}


def _days(start: datetime, end: datetime) -> float:
    return (end - start).total_seconds() / 86400


def kanban_history(
    history: ProjectHistory, start: date, end: date, *,
    completed_statuses: list[str], wip_statuses: list[str], backlog_statuses: list[str],
) -> dict[str, Any]:
    first = datetime.combine(start, time.min, timezone.utc)
    cutoff = datetime.combine(end + timedelta(days=1), time.min, timezone.utc)
    if history.as_of < cutoff:
        raise HistoryUnavailable("Lifecycle export ends before the reporting period closes; historical flow metrics withheld.")
    done, wip, backlog = (status_keys(group, normalize_aliases=False)
                          for group in (completed_statuses, wip_statuses, backlog_statuses))
    week_counts: dict[date, int] = {}
    cursor = start
    while cursor <= end:
        week_counts[cursor] = 0
        cursor += timedelta(days=7)
    cycle_times, ages = [], []
    historical_wip = unmapped = missing_starts = throughput = 0
    for issue in history.issues:
        start_at = finish_at = None
        previous = None
        for at, state in issue.entries:
            if at >= cutoff:
                break
            status = status_key(state.status, normalize_aliases=False)
            if status in wip and start_at is None:
                start_at = at
            if status in done and not is_done(previous, done, aliases=False):
                finish_at = at
            previous = state
        if previous is None:
            continue
        status = status_key(previous.status, normalize_aliases=False)
        if status in wip:
            historical_wip += 1
            if start_at:
                ages.append({"key": issue.key, "days": _days(start_at, cutoff)})
        elif status not in done | backlog:
            unmapped += 1
        if status in done and finish_at and first <= finish_at < cutoff:
            throughput += 1
            bucket = start + timedelta(days=((finish_at.date() - start).days // 7) * 7)
            week_counts[bucket] += 1
            if start_at and start_at <= finish_at:
                cycle_times.append({"key": issue.key, "finished_at": finish_at.isoformat(),
                                    "days": _days(start_at, finish_at)})
            else:
                missing_starts += 1
    durations = sorted(item["days"] for item in cycle_times)
    return {
        "type": "kanban", "cutoff": cutoff.isoformat(),
        "throughput": throughput, "historical_wip": historical_wip,
        "unmapped_at_end": unmapped, "missing_starts": missing_starts,
        "median_cycle_days": median(durations) if durations else None,
        "p85_cycle_days": durations[ceil(.85 * len(durations)) - 1] if durations else None,
        "cycle_times": sorted(cycle_times, key=lambda row: row["finished_at"]),
        "ages": sorted(ages, key=lambda row: (-row["days"], row["key"])),
        "weekly": [{"start": k.isoformat(), "end": min(k + timedelta(days=6), end).isoformat(), "count": v}
                   for k, v in week_counts.items()],
    }


def kanban_cumulative_flow(history, start, end, *, completed_statuses, wip_statuses, backlog_statuses):
    """Day-end state counts, not cumulative delivered-event counts.

    Canonical Kanban histories do not model board membership transitions.
    Require independently established stable membership and verified scope.
    """
    first = datetime.combine(start, time.min, timezone.utc)
    cutoff = datetime.combine(end + timedelta(days=1), time.min, timezone.utc)
    coverage, _ = history.coverage.for_window(first, cutoff)
    if coverage != "verified" or not history.coverage.board_membership_stable:
        return [], "Cumulative flow withheld: verified interval population and stable board membership are required."
    if (end - start).days >= 366:
        return [], "Cumulative flow is limited to 366 daily observations."
    done, wip, backlog = (status_keys(group, normalize_aliases=False)
                          for group in (completed_statuses, wip_statuses, backlog_statuses))
    rows, cursor = [], start
    while cursor <= end:
        boundary = datetime.combine(cursor + timedelta(days=1), time.min, timezone.utc)
        counts = dict(backlog=0, wip=0, done=0)
        for issue in history.issues:
            state = issue.at(boundary, inclusive=False)
            if state is None:
                continue
            key = status_key(state.status, normalize_aliases=False)
            if key in done:
                counts["done"] += 1
            elif key in wip:
                counts["wip"] += 1
            elif key in backlog:
                counts["backlog"] += 1
            else:
                return [], "Cumulative flow withheld: an issue has an unmapped day-end workflow status."
        rows.append(dict(date=cursor.isoformat(), cutoff=boundary.isoformat(), **counts))
        cursor += timedelta(days=1)
    return rows, None
