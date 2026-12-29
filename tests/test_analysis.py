import json

import pytest

from sprint_agent import cli, historical_metrics
from sprint_agent.analysis import analyze
from sprint_agent.archive import catalogue
from sprint_agent.board import import_board, normalize
from sprint_agent.comparison import comparison_rows
from sprint_agent.history import load_history
from sprint_agent.historical_metrics import SprintFacts, scrum_history
from test_coverage import six_sprints


def test_pure_replay_and_zero_denominator():
    team = {"project_key": "X", "board_type": "scrum", "completed_statuses": ["Done"], "blocked_statuses": ["Blocked"]}
    a = analyze([], team, "jira", sprint_id="1")
    b = analyze([], team, "jira", sprint_id="1")
    assert a.facts == b.facts
    by_name = {x["name"]: x for x in a.facts["metric_facts"]}
    assert by_name["snapshot.total_issue_count"]["value"] == 0
    assert by_name["snapshot.completion_percentage"]["value"] is None
    assert by_name["snapshot.completion_percentage"]["availability"] == "unavailable"
    assert by_name["history.delivered_issues"]["value"] is None


def test_one_sprint_computation_shared_by_reports_and_comparison(tmp_path, monkeypatch):
    _, _, data = normalize(six_sprints())
    path = tmp_path / "history.json"
    path.write_text(json.dumps(data))
    h = load_history(path, "SCRUM", "scrum")
    calls = []
    original = historical_metrics._sprint_row
    def counted(history, window, done, **kwargs):
        calls.append(window.id)
        return original(history, window, done, **kwargs)
    monkeypatch.setattr(historical_metrics, "_sprint_row", counted)
    facts = SprintFacts(h, ["Done"])
    report = scrum_history(h, h.sprints[-1].id, ["Done"], facts=facts)
    comparison = comparison_rows(h, ["Done"], facts=facts)
    assert len(calls) == len(set(calls)) == 6
    assert report["selected"]["delivered_issues"] == comparison[-1]["delivered"]
    report["selected"]["delivered_issues"] = 99
    assert facts.row(h.sprints[-1])["delivered_issues"] == 2


def test_stage_failure_leaves_no_partial_run(tmp_path, monkeypatch):
    source = tmp_path / "capture.json"
    source.write_text(json.dumps(six_sprints()))
    existing = import_board(source, tmp_path, False)
    before = (existing / "run.json").read_bytes()
    original = cli.run_report
    calls = []
    def fail_second(*args, **kwargs):
        calls.append(1)
        if len(calls) == 2:
            raise ValueError("injected render failure")
        return original(*args, **kwargs)
    monkeypatch.setattr(cli, "run_report", fail_second)
    with pytest.raises(ValueError, match="injected"):
        import_board(source, tmp_path, False)
    assert list((tmp_path / "data/private/runs").iterdir()) == [existing]
    assert not list((tmp_path / "data/private/.staging").iterdir())
    assert (existing / "run.json").read_bytes() == before
    assert "closed-100.html" in catalogue(tmp_path).read_text()


def test_manifest_and_facts_deterministic(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    for _ in range(2):
        assert cli.main(["--project", "ORB", "--sprint", "1403", "--no-charts"]) == 0
    a, b = sorted((tmp_path / "data/private/runs").iterdir())
    assert (a / "facts.json").read_bytes() == (b / "facts.json").read_bytes()
    manifest = json.loads((a / "run.json").read_text())
    assert manifest["schema_version"] == 1
    assert manifest["reports"][0]["path"] == "report.html"
    assert manifest["facts"][0]["report"] == "report.html"
    assert manifest["input_fingerprints"]["history.json"]
    assert manifest["facts"][0]["scope"]["sprint_id"] == "1403"
    # New archive catalogue is manifest-driven; unindexed HTML is not exposed.
    (a / "unindexed.html").write_text("<title>Unindexed private file</title>")
    assert "Unindexed private file" not in catalogue(tmp_path).read_text()


def test_kanban_facts_disambiguate_snapshot_and_history(tmp_path):
    result = cli.run_report(project="FLOW", from_date="2026-12-01", to_date="2026-12-14",
                            output_path=tmp_path / "flow.html", include_charts=False)
    facts = {f["name"]: f for f in result.facts["metric_facts"]}
    assert facts["snapshot.wip_count"]["value"] == 4
    assert facts["history.historical_wip"]["value"] == 5
    assert facts["snapshot.completed_in_period"]["basis"] == "resolution_date_proxy"
    assert facts["history.throughput"]["value"] == 4
