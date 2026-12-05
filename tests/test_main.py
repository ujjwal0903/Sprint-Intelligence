"""Tests for the sprint report command-line workflow."""

import json

import pytest

from main import main, run_report


def make_issue(
    key,
    project_key="ORB",
    sprint_id=1403,
    sprint_name="Orbit Sprint 16",
    status="Done",
):
    return {
        "key": key,
        "project_key": project_key,
        "summary": f"Synthetic task {key}",
        "issue_type": "Story",
        "status": status,
        "priority": "Medium",
        "assignee": None,
        "story_points": None,
        "sprint_id": sprint_id,
        "sprint_name": sprint_name,
        "created_date": "2026-10-01",
        "updated_date": "2026-10-10",
        "resolution_date": "2026-10-10" if status == "Done" else None,
        "labels": [],
    }


def write_config(path, project_key="ORB", completed_statuses=None):
    path.write_text(
        json.dumps(
            {
                "teams": [
                    {
                        "name": "Synthetic Team",
                        "project_key": project_key,
                        "board_type": "scrum",
                        "completed_statuses": completed_statuses or ["Done"],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    return path


def test_sample_pipeline_filters_project_and_sprint(tmp_path):
    config = write_config(tmp_path / "teams.json")
    output = tmp_path / "report.html"
    result = run_report(
        source="sample",
        project="ORB",
        sprint="1403",
        config_path=config,
        output_path=output,
    )

    assert result.project_key == "ORB"
    assert result.sprint_name == "Orbit Sprint 16"
    assert result.issue_count == 4
    assert result.completed_issue_count == 2
    assert output.exists()


def test_mcp_export_uses_same_metrics_and_report_pipeline(tmp_path):
    config = write_config(
        tmp_path / "teams.json",
        project_key="SIL",
        completed_statuses=["Done", "Closed"],
    )
    issue_file = tmp_path / "mcp-issues.json"
    issue_file.write_text(
        json.dumps(
            [
                make_issue("SIL-1", project_key="SIL", status="Closed"),
                make_issue(
                    "OTHER-1",
                    project_key="OTHER",
                    sprint_id=2,
                    sprint_name="Other Sprint",
                ),
            ]
        ),
        encoding="utf-8",
    )
    output = tmp_path / "jira-report.html"

    result = run_report(
        source="jira",
        project="SIL",
        config_path=config,
        jira_data=issue_file,
        output_path=output,
    )

    assert result.issue_count == 1
    assert result.completed_issue_count == 1
    assert output.exists()


def test_requires_project_and_sprint_when_input_is_ambiguous(tmp_path):
    config = write_config(tmp_path / "teams.json")
    with pytest.raises(ValueError, match="Specify --project"):
        run_report(
            source="sample",
            config_path=config,
            output_path=tmp_path / "report.html",
        )

    with pytest.raises(ValueError, match="Specify --sprint"):
        run_report(
            source="sample",
            project="ORB",
            config_path=config,
            output_path=tmp_path / "report.html",
        )


def test_live_mode_requires_mcp_export(tmp_path, capsys):
    result = main(
        [
            "--source",
            "jira",
            "--project",
            "SIL",
            "--config",
            str(write_config(tmp_path / "teams.json", project_key="SIL")),
            "--output",
            str(tmp_path / "report.html"),
        ]
    )

    assert result == 2
    assert "--jira-data" in capsys.readouterr().err
