"""Tests for local HTML sprint report generation."""

import re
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
    assert "Executive summary" in html
    assert "Status distribution" in html
    assert "Assignee workload" in html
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
    assert re.search(
        r'<p class="kpi-label">Known story points</p>\s*'
        r'<p class="kpi-value">0</p>',
        html,
    )
    assert re.search(
        r'<p class="kpi-label">Known completed points</p>\s*'
        r'<p class="kpi-value">0</p>',
        html,
    )


def test_missing_estimates_render_as_unavailable_but_zero_estimates_as_zero(
    tmp_path: Path,
):
    issue_without_estimate = {
        "key": "ORB-1",
        "status": "Done",
        "assignee": "alex.rivera",
        "story_points": None,
        "labels": [],
    }
    missing_output = tmp_path / "missing-estimates.html"
    generate_report(
        [issue_without_estimate],
        calculate_sprint_metrics([issue_without_estimate]),
        output_path=missing_output,
    )
    missing_html = missing_output.read_text(encoding="utf-8")

    for label in ("Known story points", "Known completed points"):
        assert re.search(
            rf'<p class="kpi-label">{re.escape(label)}</p>\s*'
            r'<p class="kpi-value">Unavailable</p>',
            missing_html,
        )
    assert "Estimates present for 0 of 1 issues; 1 missing or invalid" in missing_html

    issue_with_zero_estimate = {**issue_without_estimate, "story_points": 0}
    zero_output = tmp_path / "zero-estimate.html"
    generate_report(
        [issue_with_zero_estimate],
        calculate_sprint_metrics([issue_with_zero_estimate]),
        output_path=zero_output,
    )
    zero_html = zero_output.read_text(encoding="utf-8")

    for label in ("Known story points", "Known completed points"):
        assert re.search(
            rf'<p class="kpi-label">{re.escape(label)}</p>\s*'
            r'<p class="kpi-value">0</p>',
            zero_html,
        )


def test_missing_metric_values_render_as_unavailable_not_zero(tmp_path: Path):
    output_path = tmp_path / "incomplete.html"

    generate_report(
        [{"status": "Done", "assignee": None, "labels": []}],
        {},
        output_path=output_path,
    )

    html = output_path.read_text(encoding="utf-8")
    assert "Unavailable" in html
    assert (
        '<p class="kpi-label">Issue completion</p>\n'
        '          <p class="kpi-value">Unavailable</p>'
    ) in html
