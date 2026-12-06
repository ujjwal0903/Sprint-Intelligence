"""Tests for evidence-based sprint insights."""

import json

from sprint_agent.insights import generate_insights


def test_summary_uses_supplied_metrics_issues_and_warnings_only():
    metrics = {
        "total_issue_count": 5,
        "completed_issue_count": 2,
        "completion_percentage": 40.0,
        "blocked_issue_count": 1,
        "carryover_count": 1,
        "unassigned_issue_count": 2,
    }
    issues = [
        {
            "key": "SIL-14",
            "summary": "Investigate export timeout",
            "status": "Blocked",
            "labels": [],
        },
        {
            "key": "SIL-12",
            "summary": "Persist export settings",
            "status": "In Progress",
            "labels": ["carryover"],
        },
    ]
    warnings = ["SIL-18: story points are missing"]

    summary = generate_insights(metrics, warnings, issues)

    assert summary["sprint_progress"] == "2 of 5 issues are complete (40%)."
    assert summary["major_blockers"] == ["SIL-14: Investigate export timeout"]
    assert summary["carryover_observations"] == [
        "1 carryover issue(s) identified in the issue data.",
        "SIL-12: Persist export settings",
    ]
    assert "3 issue(s) are not marked complete." in summary["potential_risks"]
    assert "1 blocked issue(s) are indicated by the supplied data." in summary["potential_risks"]
    assert any("unassigned" in action for action in summary["recommended_follow_up_actions"])
    assert summary["data_quality_warnings"] == warnings
    json.dumps(summary, allow_nan=False)


def test_missing_metrics_are_not_presented_as_zero():
    summary = generate_insights({}, ["Issue data was incomplete."])

    assert summary["sprint_progress"] == "Sprint progress is unavailable from the supplied metrics."
    assert summary["major_blockers"] == ["Blocked issue details are unavailable."]
    assert summary["carryover_observations"] == ["Carryover information is unavailable."]
    assert any("data-quality warning" in risk for risk in summary["potential_risks"])
    assert summary["recommended_follow_up_actions"] == [
        "Review the data-quality warnings before relying on affected metrics."
    ]


def test_empty_sprint_and_no_risks_are_reported_from_zero_metrics():
    summary = generate_insights(
        {
            "total_issue_count": 0,
            "completed_issue_count": 0,
            "blocked_issue_count": 0,
            "carryover_count": 0,
            "unassigned_issue_count": 0,
        }
    )

    assert summary["sprint_progress"] == "No issues were supplied for this sprint."
    assert summary["major_blockers"] == ["No blocked issues recorded."]
    assert summary["carryover_observations"] == ["No carryover issues recorded."]
    assert summary["potential_risks"] == [
        "No risks are indicated by the supplied metrics or issues."
    ]
    assert summary["recommended_follow_up_actions"] == [
        "No follow-up action is indicated by the supplied data."
    ]


def test_metrics_without_issue_details_do_not_invent_issue_names():
    summary = generate_insights(
        {
            "total_issue_count": 3,
            "completed_issue_count": 1,
            "blocked_issue_count": 2,
            "carryover_count": 1,
        }
    )

    assert summary["major_blockers"] == [
        "2 blocked issue(s) recorded; issue details were not supplied."
    ]
    assert summary["carryover_observations"] == [
        "1 carryover issue(s) recorded; issue details were not supplied."
    ]
