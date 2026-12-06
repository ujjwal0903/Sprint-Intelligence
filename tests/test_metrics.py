"""Tests for deterministic sprint metrics."""

import json

from sprint_agent.metrics import calculate_sprint_metrics


def test_calculates_all_metrics_and_supports_custom_completed_statuses():
    issues = [
        {
            "status": "Done",
            "story_points": 5,
            "assignee": "alex.rivera",
            "labels": [],
        },
        {
            "status": "Done",
            "story_points": None,
            "assignee": None,
            "labels": ["carryover"],
        },
        {
            "status": "In Progress",
            "story_points": 3,
            "assignee": None,
            "carried_over_from_sprint_id": 1401,
        },
        {
            "status": "Blocked",
            "story_points": 2,
            "assignee": "sam.chen",
        },
        {
            "status": "Awaiting QA",
            "story_points": 4,
            "assignee": "taylor.morgan",
        },
    ]

    metrics = calculate_sprint_metrics(issues, completed_statuses={"Done", "Awaiting QA"})

    assert metrics == {
        "total_issue_count": 5,
        "completed_issue_count": 3,
        "completion_percentage": 60.0,
        "total_story_points": 14,
        "completed_story_points": 9,
        "issues_with_story_points": 4,
        "issues_missing_story_points": 1,
        "completed_issues_with_story_points": 2,
        "completed_issues_missing_story_points": 1,
        "carryover_count": 2,
        "blocked_issue_count": 1,
        "unassigned_issue_count": 2,
    }
    json.dumps(metrics, allow_nan=False)


def test_empty_sprint_returns_zero_metrics():
    assert calculate_sprint_metrics([]) == {
        "total_issue_count": 0,
        "completed_issue_count": 0,
        "completion_percentage": 0.0,
        "total_story_points": 0,
        "completed_story_points": 0,
        "issues_with_story_points": 0,
        "issues_missing_story_points": 0,
        "completed_issues_with_story_points": 0,
        "completed_issues_missing_story_points": 0,
        "carryover_count": 0,
        "blocked_issue_count": 0,
        "unassigned_issue_count": 0,
    }


def test_incomplete_or_invalid_issue_data_is_counted_safely():
    issues = [
        {"status": "done"},
        {"status": "To Do", "story_points": None, "assignee": "  "},
        {"status": "Done", "story_points": "invalid", "assignee": "casey.ng"},
        {"status": "Blocked", "story_points": float("nan")},
    ]

    metrics = calculate_sprint_metrics(issues)

    assert metrics == {
        "total_issue_count": 4,
        "completed_issue_count": 2,
        "completion_percentage": 50.0,
        "total_story_points": 0,
        "completed_story_points": 0,
        "issues_with_story_points": 0,
        "issues_missing_story_points": 4,
        "completed_issues_with_story_points": 0,
        "completed_issues_missing_story_points": 2,
        "carryover_count": 0,
        "blocked_issue_count": 1,
        "unassigned_issue_count": 3,
    }


def test_configured_completed_alias_matches_normalized_status():
    metrics = calculate_sprint_metrics(
        [{"status": "Done", "story_points": 2}],
        completed_statuses=["Closed"],
    )

    assert metrics["completed_issue_count"] == 1
    assert metrics["completed_story_points"] == 2
