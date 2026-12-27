from datetime import datetime, timedelta, timezone

import pytest

from sprint_agent.health import assess, lifecycle_evidence
from sprint_agent.history import IssueHistory, ProjectHistory, SprintWindow, State

START = datetime(2026, 1, 10, tzinfo=timezone.utc)
TEAM = {"completed_statuses": ["Done"], "blocked_statuses": ["Waiting"]}


def item(key="A-1", status="To Do", **fields):
    return dict(key=key, status=status, story_points=0, **fields)


def evidence(items, hours=24, changes=(), closed=False, previous=()):
    window = SprintWindow("3", "Test", START, START + timedelta(days=10), closed)
    entries = ((START, State(items[0]["status"], 0, frozenset(["3"]))),)
    issue = IssueHistory("A-1", tuple(changes) or entries)
    history = ProjectHistory("A", "scrum", START + timedelta(hours=hours), (issue,), (*previous, window))
    row = dict(id="3", planned_issues=1, added_events=0, removed_events=0)
    return lifecycle_evidence(history, row, items, ["Done"])


@pytest.mark.parametrize("hours,expected", [(47, "clear"), (48, "risk"), (241, "risk")])
def test_active_elapsed(hours, expected):
    items = [item()]
    health = assess(items, TEAM, evidence(items, hours))
    assert health["level"] == expected
    if hours > 240:
        assert health["flags"][0]["title"] == "Past planned end"


def test_closed_and_future_never_forecast():
    items = [item()]
    assert assess(items, TEAM, evidence(items, 240, closed=True))["level"] == "neutral"
    assert assess(items, TEAM, sprint_state="future")["label"] == "Planning review"
    assert assess(items, TEAM)["label"] == "Insufficient data"
    assert assess([], TEAM)["level"] == "neutral"


@pytest.mark.parametrize("status", ["Waiting", "In Review"])
def test_continuous_age_resets_on_reentry_and_ignores_point_edits(status):
    items = [item(status=status)]
    changes = [(START + timedelta(hours=h), State(status, points, frozenset(ids)))
               for h, points, ids in [(0, 0, ["3"]), (2, 0, []), (8, 0, ["3"]), (28, 2, ["3"])]]
    for hours, expected in [(55, False), (56, True)]:
        ev = evidence(items, hours, changes)
        result = assess(items, TEAM, ev)
        assert any("48 hours" in f["title"] for f in result["flags"]) == expected


def test_reopened_and_repeated_at_prior_closes():
    prior = [SprintWindow(str(i), str(i), START - timedelta(days=6-i*2),
                          START - timedelta(days=5-i*2), True) for i in (1, 2)]
    changes = [(START + timedelta(days=d), State(status, 0, frozenset([sid])))
               for d, status, sid in [(-5, "To Do", "1"), (-1, "Waiting", "2"),
                                      (0, "Done", "3"), (1, "To Do", "3"), (2, "Done", "3")]]
    items = [item()]
    ev = evidence(items, 26, changes, previous=prior)
    assert ev["reopened"] == ev["repeated"] == ["A-1"]
    assert evidence(items, 50, changes, previous=prior) is None


def test_priority_and_ownership_flags_and_zero_points():
    items = [item(f"A-{i}", assignee="Ada") for i in range(3)]
    items.append(item("A-4", priority="Highest"))
    result = assess(items, TEAM)
    assert [f["keys"] for f in result["flags"]] == [["A-4"], ["A-0", "A-1", "A-2"]]
    assert result["facts"][0][1] == "4 of 4"


def test_churn_with_flat_scope_and_no_baseline():
    items = [item()]
    ev = evidence(items)
    ev.update(added=1, removed=1)
    result = assess(items, TEAM, ev)
    assert result["level"] == "watch"
    assert ("Net scope", "+0.0%") in result["facts"]
    ev.update(planned=0, removed=0)
    assert assess(items, TEAM, ev)["flags"][0]["title"] == "No starting scope"
