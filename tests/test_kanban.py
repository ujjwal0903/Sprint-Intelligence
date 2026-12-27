"""Board-aware regression tests using only synthetic fixtures."""
import json
from datetime import date

import pytest

from sprint_agent.cli import load_team_config, main, run_report
from sprint_agent.data_processor import process_issues
from sprint_agent.kanban_metrics import calculate_kanban_metrics

START, END = date(2026, 12, 1), date(2026, 12, 14)
WORKFLOW = {
    "completed_statuses": ["Released"],
    "wip_statuses": ["Implementing", "Review", "Waiting"],
    "backlog_statuses": ["Ready"],
    "blocked_statuses": ["Waiting"],
}


def issue(key="TEST-1", status="Implementing", **overrides):
    result = {
        "key": key, "project_key": "TEST", "summary": "A synthetic card",
        "issue_type": "Task", "status": status, "priority": "High",
        "assignee": "alex", "created_date": "2026-11-20",
        "updated_date": "2026-12-20", "resolution_date": None, "labels": [],
    }
    result.update(overrides)
    return result


def config(tmp_path, **overrides):
    team = {"name": "Test", "project_key": "TEST", "board_type": "kanban", **WORKFLOW, **overrides}
    path = tmp_path / "teams.json"
    path.write_text(json.dumps({"teams": [team]}), encoding="utf-8")
    return path


def test_sample_kanban_cli_and_report(tmp_path):
    destination = tmp_path / "flow.html"
    run = run_report(source="sample", project="FLOW", from_date="2026-12-01",
                     to_date="2026-12-14", output_path=destination)
    assert run.board_type == "kanban"
    assert run.sprint_name is None and run.completion_percentage is None
    assert run.issue_count == 12 and run.completed_issue_count == 6
    assert run.wip_count == 4 and run.completed_in_period == 3
    assert any("FLOW-310" in warning and "resolution" in warning for warning in run.warnings)
    assert any("FLOW-311" in warning and "non-completed" in warning for warning in run.warnings)
    assert any("FLOW-312" in warning and "not mapped" in warning for warning in run.warnings)
    html = destination.read_text(encoding="utf-8")
    assert "Kanban flow report" in html and "2026-12-01 to 2026-12-14" in html
    assert "Known period completions" in html and "Work in progress" in html
    assert "Usable resolution dates for 5 of 6" in html
    assert "Carryover" not in html and "Known story points" not in html
    assert "Issue completion" not in html and "No issues were supplied for this sprint" not in html
    assert "synthetic sample snapshots" in html


def test_kanban_deduplicates_by_issue_and_ignores_sprint_and_estimates():
    old = issue(updated_date="2026-12-02", sprint_id=100, sprint_name="Earlier sprint")
    new = issue(status="Released", updated_date="2026-12-12", resolution_date="2026-12-12")
    normalized, warnings = process_issues([old, new], board_type="kanban",
                                          configured_statuses=["Implementing", "Released"])
    assert len(normalized) == 1 and normalized[0]["status"] == "Released"
    assert "sprint_id" not in normalized[0]
    assert any("duplicate issue key" in warning for warning in warnings)
    assert not any("story points" in warning or "unrecognized status" in warning for warning in warnings)
    scrum, _ = process_issues([new])
    assert scrum == []  # The very same non-sprint record is invalid for Scrum.


def test_kanban_snapshot_and_period_have_different_meanings():
    records = [
        issue("TEST-1", "Ready"),
        issue("TEST-2", "Review"),
        issue("TEST-3", "Waiting"),
        issue("TEST-4", "Released", resolution_date="2026-12-01T00:00:00Z"),
        issue("TEST-5", "Released", resolution_date="2026-12-15T05:29:59+05:30"),
        issue("TEST-6", "Released", resolution_date="2026-12-15T05:30:00+05:30"),
        issue("TEST-7", "Released", resolution_date=None),
        issue("TEST-8", "Implementing", resolution_date="2026-12-06"),  # reopened
        issue("TEST-9", "Released", resolution_date="2026-11-01"),      # before creation
        issue("TEST-10", "External Review"),
    ]
    metrics, warnings = calculate_kanban_metrics(records, START, END, **WORKFLOW)
    assert metrics == {
        "total_issue_count": 10, "completed_issue_count": 5,
        "blocked_issue_count": 1, "unassigned_issue_count": 0,
        "wip_count": 3, "backlog_count": 1, "unclassified_count": 1,
        "completed_in_period": 2, "dated_completed_count": 3,
    }
    assert any("TEST-8" in warning and "non-completed" in warning for warning in warnings)
    assert any("TEST-9" in warning and "inconsistent" in warning for warning in warnings)
    assert any("TEST-10" in warning and "not mapped" in warning for warning in warnings)


def test_custom_workflow_mcp_export_scopes_project_and_escapes_html(tmp_path):
    data = tmp_path / "issues.json"
    data.write_text(json.dumps([
        issue("TEST-1", "Waiting", summary="<script>invalid</script>"),
        issue("TEST-2", "Released", resolution_date="2026-12-10"),
        issue("TEST-3", "Ready"),
        issue("OTHER-1", "Waiting", project_key="OTHER"),
    ]), encoding="utf-8")
    dest = tmp_path / "report.html"
    result = run_report(source="jira", project="TEST", jira_data=data, config_path=config(tmp_path),
                        from_date="2026-12-01", to_date="2026-12-14", output_path=dest)
    assert result.issue_count == 3 and result.wip_count == 1 and result.completed_in_period == 1
    html = dest.read_text(encoding="utf-8")
    assert "&lt;script&gt;invalid&lt;/script&gt;" in html
    assert "OTHER-1" not in html
    assert "1 blocked" in html
    assert not any("unrecognized status" in warning for warning in result.warnings)


@pytest.mark.parametrize("kwargs,match", [
    ({"from_date":"2026-12-01"}, "--to"),
    ({"to_date":"2026-12-14"}, "--from"),
    ({"from_date":"2026-12-14","to_date":"2026-12-01"}, "on or before"),
    ({"from_date":"2026-02-30","to_date":"2026-12-01"}, "valid YYYY-MM-DD"),
    ({"from_date":"20261201","to_date":"2026-12-14"}, "valid YYYY-MM-DD"),
    ({"from_date":"2026-12-01","to_date":"2026-12-14","sprint":"1"}, "not --sprint"),
])
def test_invalid_kanban_scope_rejected(tmp_path, kwargs, match):
    with pytest.raises(ValueError, match=match):
        run_report(source="sample", project="FLOW", output_path=tmp_path / "invalid.html", **kwargs)


def test_scrum_rejects_date_range_and_preserves_original_scope(tmp_path):
    with pytest.raises(ValueError, match="Scrum reports use --sprint"):
        run_report(source="sample", project="ORB", sprint="1403",
                   from_date="2026-12-01", to_date="2026-12-14", output_path=tmp_path / "invalid.html")
    run = run_report(source="sample", project="ORB", sprint="1403", output_path=tmp_path / "scrum.html")
    assert run.board_type == "scrum" and run.issue_count == 4
    assert run.completed_issue_count == 2 and run.completion_percentage == 50.0
    assert "Carryover" in run.output_path.read_text(encoding="utf-8")


@pytest.mark.parametrize("override,match", [
    ({"wip_statuses":[]}, "wip_statuses"),
    ({"wip_statuses":["Released"]}, "overlap"),
    ({"backlog_statuses":["Implementing"]}, "overlap"),
    ({"blocked_statuses":["Released"]}, "overlap"),
    ({"completed_statuses":["Closed"], "wip_statuses":["closed"]}, "overlap"),
])
def test_workflow_config_rejects_ambiguous_statuses(tmp_path, override, match):
    with pytest.raises(ValueError, match=match):
        load_team_config(config(tmp_path, **override))


def test_empty_kanban_and_cli_error(tmp_path, capsys):
    data = tmp_path / "empty.json"
    data.write_text("[]", encoding="utf-8")
    r = run_report(source="jira", project="TEST", jira_data=data, config_path=config(tmp_path),
                   from_date="2026-12-01", to_date="2026-12-01", output_path=tmp_path / "empty.html")
    assert r.issue_count == r.wip_count == r.completed_in_period == 0
    assert any("No valid issues" in warning for warning in r.warnings)
    assert main(["--source", "sample", "--project", "FLOW"]) == 2
    assert "Kanban reports require --from" in capsys.readouterr().err


def test_scrum_custom_blockers_are_consistent(tmp_path):
    c = config(tmp_path, board_type="scrum")
    records = [issue("TEST-1", "Waiting", sprint_id=1, sprint_name="Sprint 1")]
    data = tmp_path / "issues.json"
    data.write_text(json.dumps(records), encoding="utf-8")
    run = run_report(source="jira", project="TEST", jira_data=data, config_path=c, sprint="1",
                     output_path=tmp_path / "scrum.html")
    html = run.output_path.read_text(encoding="utf-8")
    assert "1 blocked" in html and "TEST-1" in html
    assert not any("unrecognized status" in warning for warning in run.warnings)

def test_kanban_uses_explicit_board_statuses_not_scrum_aliases(tmp_path):
    """Resolved can be an active review column while Closed means done."""
    c = config(tmp_path, completed_statuses=["Closed"], wip_statuses=["Resolved"], blocked_statuses=["Waiting"])
    rows = [issue("TEST-1", "Resolved"), issue("TEST-2", "Closed", resolution_date="2026-12-10")]
    data = tmp_path / "issues.json"
    data.write_text(json.dumps(rows), encoding="utf-8")
    report = run_report(source="jira", project="TEST", jira_data=data, config_path=c,
                        from_date="2026-12-01", to_date="2026-12-14", output_path=tmp_path / "report.html")
    assert report.wip_count == 1 and report.completed_issue_count == 1 and report.completed_in_period == 1
    html = report.output_path.read_text(encoding="utf-8")
    assert "Resolved" in html and "Closed" in html
