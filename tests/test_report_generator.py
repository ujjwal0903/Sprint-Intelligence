"""Tests for local HTML sprint report generation."""

from pathlib import Path

from sprint_agent.metrics import calculate_sprint_metrics
from sprint_agent.report_generator import generate_report


def test_generates_self_contained_report_with_sprint_sections(tmp_path: Path):
    issues = [
        {
            "key": "ORB-1",
            "project_key": "ORB",
            "summary": "<script>alert('x')</script>Fix dashboard filters",
            "status": "Done",
            "assignee": "alex.rivera",
            "story_points": 5,
            "sprint_name": "Orbit Sprint 16",
            "labels": [],
        },
        {
            "key": "ORB-2",
            "project_key": "ORB",
            "summary": "<script>alert('x')</script>Resolve webhook timeout",
            "status": "Blocked",
            "assignee": None,
            "story_points": 3,
            "sprint_name": "Orbit Sprint 16",
            "labels": ["carryover"],
            "carried_over_from_sprint_name": "Orbit Sprint 15",
        },
    ]
    metrics = calculate_sprint_metrics(issues)
    output_path = tmp_path / "report.html"

    result = generate_report(
        issues,
        metrics,
        data_quality_warnings=["ORB-2: story points need review"],
        output_path=output_path,
    )

    html = result.read_text(encoding="utf-8")
    assert result == output_path
    assert "Orbit Sprint 16" in html
    assert "Status distribution" in html
    assert "Team breakdown" in html
    assert "Blockers" in html
    assert "Carryover" in html
    assert "Data quality" in html
    assert "ORB-2: story points need review" in html
    assert "&lt;script&gt;" in html
    assert "<link" not in html
    assert "https://" not in html


def test_generates_empty_sprint_report(tmp_path: Path):
    output_path = tmp_path / "empty.html"

    result = generate_report(
        [],
        calculate_sprint_metrics([]),
        output_path=output_path,
    )

    html = result.read_text(encoding="utf-8")
    assert "No issues were supplied for this sprint." in html
    assert "No blocked issues reported." in html
    assert "No carryover issues reported." in html
    assert "No data-quality warnings." in html
