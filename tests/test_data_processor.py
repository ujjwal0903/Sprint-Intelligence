"""Tests for Jira issue loading and normalization."""

import json

from sprint_agent.data_processor import load_issues, process_issues


def make_issue(**overrides):
    """Build a valid issue record with selected field overrides."""
    issue = {
        "key": "ORB-1",
        "project_key": "ORB",
        "summary": "Add a saved filter",
        "issue_type": "Story",
        "status": "To Do",
        "priority": "Medium",
        "assignee": "alex.rivera",
        "story_points": 3,
        "sprint_id": 1401,
        "sprint_name": "Orbit Sprint 14",
        "created_date": "2026-09-01",
        "updated_date": "2026-09-02",
        "resolution_date": None,
        "labels": ["dashboard"],
    }
    issue.update(overrides)
    return issue


def test_deduplicates_by_key_and_keeps_latest_update():
    earlier = make_issue(status="In Progress", updated_date="2026-09-02")
    later = make_issue(status="Done", updated_date="2026-09-04")

    issues, warnings = process_issues([earlier, later])

    assert len(issues) == 1
    assert issues[0]["status"] == "Done"
    assert any("duplicate issue key 'ORB-1'" in warning for warning in warnings)


def test_missing_and_invalid_story_points_are_retained_with_warnings():
    missing = make_issue(key="ORB-2", assignee=None)
    missing.pop("story_points")
    invalid = make_issue(key="ORB-3", story_points="not-estimated")
    negative = make_issue(key="ORB-4", story_points=-1)

    issues, warnings = process_issues([missing, invalid, negative])

    assert len(issues) == 3
    assert all(issue["story_points"] is None for issue in issues)
    assert issues[0]["assignee"] is None
    assert any(
        "ORB-2" in warning and "story points are missing" in warning
        for warning in warnings
    )
    assert any(
        "ORB-2" in warning and "unassigned" in warning for warning in warnings
    )
    assert any(
        "ORB-3" in warning and "invalid story points" in warning
        for warning in warnings
    )
    assert any(
        "ORB-4" in warning and "invalid story points" in warning
        for warning in warnings
    )


def test_unknown_status_is_preserved_and_warned():
    issue = make_issue(status="Awaiting External Review")

    issues, warnings = process_issues([issue])

    assert issues[0]["status"] == "Awaiting External Review"
    assert any("unrecognized status" in warning for warning in warnings)


def test_invalid_record_is_reported_instead_of_silently_discarded():
    invalid = make_issue(key="ORB-5")
    invalid.pop("summary")

    issues, warnings = process_issues([invalid])

    assert issues == []
    assert any(
        "ORB-5" in warning and "summary" in warning and "discarded" in warning
        for warning in warnings
    )


def test_load_issues_reads_json_and_returns_warnings(tmp_path):
    fixture = tmp_path / "issues.json"
    fixture.write_text(json.dumps([make_issue(status="open")]), encoding="utf-8")

    issues, warnings = load_issues(fixture)

    assert issues[0]["status"] == "To Do"
    assert warnings == []
