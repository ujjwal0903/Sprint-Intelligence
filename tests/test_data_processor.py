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


def test_deduplication_keeps_latest_valid_update_and_first_invalid_timestamp():
    invalid_timestamp = make_issue(updated_date="not-a-date", status="To Do")
    valid_timestamp = make_issue(updated_date="2026-09-04", status="Done")

    issues, warnings = process_issues([invalid_timestamp, valid_timestamp])

    assert len(issues) == 1
    assert issues[0]["status"] == "Done"
    assert any("invalid updated_date" in warning for warning in warnings)
    assert any("latest valid updated_date" in warning for warning in warnings)


def test_same_issue_in_different_sprints_is_retained_as_separate_snapshots():
    first_sprint = make_issue(sprint_id=1401, sprint_name="Orbit Sprint 14")
    second_sprint = make_issue(sprint_id=1402, sprint_name="Orbit Sprint 15")

    issues, warnings = process_issues([first_sprint, second_sprint])

    assert len(issues) == 2
    assert {issue["sprint_id"] for issue in issues} == {1401, 1402}
    assert any("multiple sprint snapshots" in warning for warning in warnings)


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


def test_malformed_sprint_identity_is_discarded_with_warning():
    invalid_records = [
        make_issue(key="ORB-6", sprint_id=None),
        make_issue(key="ORB-7", sprint_id=True),
        make_issue(key="ORB-8", sprint_name="  "),
    ]

    issues, warnings = process_issues(invalid_records)

    assert issues == []
    assert sum("sprint_id must be" in warning or "sprint_name must be" in warning for warning in warnings) == 3


def test_oversized_numeric_sprint_id_is_warned_and_discarded():
    invalid_ids = ("9" * 5000, 10**5000)

    issues, warnings = process_issues(
        [
            make_issue(key=f"ORB-{index}", sprint_id=sprint_id)
            for index, sprint_id in enumerate(invalid_ids, start=1)
        ]
    )

    assert issues == []
    assert len(warnings) == 2
    assert all("sprint_id must be a positive integer" in warning for warning in warnings)
    assert all("discarded" in warning for warning in warnings)


def test_invalid_dates_are_cleared_and_reported_without_dropping_issue():
    invalid_date = make_issue(key="ORB-9", created_date="yesterday")

    issues, warnings = process_issues([invalid_date])

    assert len(issues) == 1
    assert issues[0]["created_date"] is None
    assert any("invalid created_date" in warning for warning in warnings)


def test_load_issues_reads_json_and_returns_warnings(tmp_path):
    fixture = tmp_path / "issues.json"
    fixture.write_text(json.dumps([make_issue(status="open")]), encoding="utf-8")

    issues, warnings = load_issues(fixture)

    assert issues[0]["status"] == "To Do"
    assert warnings == []


def test_deduplicate_issues_keeps_first_when_timestamps_are_both_invalid():
    first = make_issue(updated_date=None, summary="first")
    second = make_issue(updated_date="invalid", summary="second")

    issues, warnings = process_issues([first, second])

    assert len(issues) == 1
    assert issues[0]["summary"] == "first"
    assert any("first record wins" in warning for warning in warnings)
