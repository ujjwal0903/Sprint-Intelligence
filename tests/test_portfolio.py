from dataclasses import replace
from datetime import datetime, date, timezone
import json
from pathlib import Path

import pytest

from sprint_agent.cli import main, run_report, DEFAULT_CONFIG_PATH, DEFAULT_SAMPLE_PATH, DEFAULT_HISTORY_PATH
from sprint_agent.coverage import Coverage
from sprint_agent.history import IssueHistory, ProjectHistory, State
from sprint_agent.historical_metrics import kanban_cumulative_flow
from sprint_agent.charts import kanban_figures
from sprint_agent.portfolio import build_portfolio, read_manifest

ROOT = Path(__file__).resolve().parents[1]


def test_batch_cli_private_archive_and_links(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert main(["--batch-manifest", str(ROOT / "config/portfolio.example.json"), "--no-charts"]) == 0
    folder, = (tmp_path / "data/private/runs").iterdir()
    data = json.loads((folder / "portfolio.json").read_text())
    assert [r["type"] for r in data["rows"]] == ["scrum", "scrum", "kanban"]
    for row in data["rows"]:
        assert (folder / row["report"]).is_file()
        assert (folder / row["facts"]).is_file()
    assert data["rows"][1]["scope"]["cutoff"] is None
    flow = {m["name"]: m["value"] for m in data["rows"][2]["metrics"]}
    assert flow["snapshot.wip_count"] == 4 and flow["history.historical_wip"] == 5
    html = (folder / "portfolio.html").read_text()
    assert "No cross-team ranking" in html and "Unavailable" in html
    manifest = json.loads((folder / "run.json").read_text())
    assert len(manifest["facts"]) == 3 and len(manifest["reports"]) == 4
    assert manifest["input_fingerprints"]["input-flow-history.json"]
    assert "portfolio.html" in (tmp_path / "output/index.html").read_text()


def test_live_canonical_input_is_local_and_failure_atomic(tmp_path):
    path = tmp_path / "batch.json"
    reports = [
        dict(id="one", source="jira", project="ORB", sprint="1403", config=str(DEFAULT_CONFIG_PATH),
             jira_data=str(DEFAULT_SAMPLE_PATH), history_data=str(DEFAULT_HISTORY_PATH)),
        dict(id="two", source="jira", project="NOVA", sprint="803", config=str(DEFAULT_CONFIG_PATH), jira_data="missing.json"),
    ]
    path.write_text(json.dumps(dict(schema_version=1, reports=reports)))
    with pytest.raises(ValueError, match="Missing local"):
        build_portfolio(path, tmp_path, False)
    assert not list((tmp_path / "data/private/runs").iterdir())
    path.write_text(json.dumps(dict(schema_version=1, reports=reports[:1])))
    output = build_portfolio(path, tmp_path, False)
    assert "Jira" in output.read_text()
    assert (output.parent / "input-one-issues.json").is_file()


@pytest.mark.parametrize("mutation", [
    lambda s: s.update(id="../unsafe"),
    lambda s: s.update(sprint="1403", **{"from": "2026-12-01", "to": "2026-12-14"}),
    lambda s: s.update(jira_data="private.json"),
    lambda s: s.update(source="jira"),
    lambda s: s.update(no_history="yes"),
])
def test_batch_invalid_request_rejected(tmp_path, mutation):
    spec = dict(id="one", source="sample", project="ORB", sprint="1403")
    mutation(spec)
    path = tmp_path / "batch.json"
    path.write_text(json.dumps(dict(schema_version=1, reports=[spec])))
    with pytest.raises(ValueError):
        read_manifest(path)


def test_cumulative_flow_reopen_and_gate():
    t = lambda day: datetime(2026, 1, day, tzinfo=timezone.utc)
    h = ProjectHistory("FLOW", "kanban", t(4), (
        IssueHistory("FLOW-1", ((t(1), State("Ready")), (t(2), State("Done")), (t(3), State("In Progress")))),
        IssueHistory("FLOW-2", ((t(2), State("In Progress")),)),
    ), (), Coverage("verified", (), t(1), t(4), False, True))
    kwargs = dict(completed_statuses=["Done"], wip_statuses=["In Progress"], backlog_statuses=["Ready"])
    rows, reason = kanban_cumulative_flow(h, date(2026,1,1), date(2026,1,3), **kwargs)
    assert reason is None
    assert [(x["backlog"], x["wip"], x["done"]) for x in rows] == [(1,0,0),(0,1,1),(0,2,0)]
    figures = kanban_figures(dict(weekly=[], cycle_times=[], ages=[], daily_flow=rows))
    assert "Cumulative flow" in figures[-1].layout.title.text
    limited = replace(h, coverage=replace(h.coverage, board_membership_stable=False))
    assert not kanban_cumulative_flow(limited, date(2026,1,1), date(2026,1,3), **kwargs)[0]
    bad = replace(h, issues=(*h.issues, IssueHistory("FLOW-3", ((t(2), State("Unmapped")),))))
    assert "unmapped" in kanban_cumulative_flow(bad, date(2026,1,1), date(2026,1,3), **kwargs)[1]


def test_verified_kanban_cfd_rendered_by_detail_report(tmp_path):
    from test_coverage import offsets
    ids = ["FLOW-1", "FLOW-2"]
    stamp = "2026-01-04T00:00:00Z"
    manifest = dict(schema_version=1, project_key="FLOW",
                    scope=dict(site="https://example.atlassian.net", board_id=2, query="project = FLOW"),
                    capture_started_at=stamp, capture_finished_at=stamp,
                    inventory=dict(keys=ids, source="synthetic independent test inventory",
                                   independent=True, stable=True, interval_membership_complete=True,
                                   board_membership_stable=True,
                                   **{"from":"2026-01-01T00:00:00Z","through":stamp}, pages=offsets(2)),
                    pages=dict(issues=offsets(2), changelogs={k: offsets(1) for k in ids}),
                    fields={k:["status"] for k in ids})
    recs = [
        dict(key=ids[0], created_at="2026-01-01T00:00:00Z", initial=dict(status="Ready"),
             events=[dict(at="2026-01-02T00:00:00Z", status="Done")]),
        dict(key=ids[1], created_at="2026-01-01T00:00:00Z", initial=dict(status="Ready"),
             events=[dict(at="2026-01-02T00:00:00Z", status="In Progress")]),
    ]
    history = dict(schema_version=1, projects=[dict(project_key="FLOW", board_type="kanban", complete=True,
                 as_of=stamp, issues=recs, capture_manifest=manifest)])
    h = tmp_path / "history.json"; h.write_text(json.dumps(history))
    i = tmp_path / "issues.json"; i.write_text(json.dumps([
        dict(key=key, project_key="FLOW", summary="Synthetic", issue_type="Task", status=status)
        for key, status in zip(ids, ["Done", "In Progress"])]))
    output = tmp_path / "flow.html"
    result = run_report(source="jira", project="FLOW", from_date="2026-01-01", to_date="2026-01-03",
                        jira_data=i, history_data=h, output_path=output)
    assert result.historical_metrics["coverage"] == "verified"
    assert result.historical_metrics["daily_flow"][-1]["wip"] == 1
    assert "Cumulative flow" in output.read_text()
