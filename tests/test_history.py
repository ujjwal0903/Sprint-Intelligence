"""Deterministic lifecycle analytics and evidence/availability regression tests."""
from copy import deepcopy
from datetime import date
from html.parser import HTMLParser
import json

import pytest

from sprint_agent.cli import DEFAULT_HISTORY_PATH, DEFAULT_SAMPLE_PATH, run_report, main
from sprint_agent.history import HistoryUnavailable, check_snapshot_coverage, load_history
from sprint_agent.historical_metrics import kanban_history, scrum_history
from sprint_agent.charts import snapshot_figures, scrum_figures, kanban_figures, render_figures


def write_history(tmp_path, project):
    path = tmp_path / "history.json"
    path.write_text(json.dumps({"schema_version": 1, "projects": [project]}), encoding="utf-8")
    return path


def source_project(key):
    return next(p for p in json.loads(DEFAULT_HISTORY_PATH.read_text())["projects"] if p["project_key"] == key)


def flow(history, start=date(2026, 12, 1), end=date(2026, 12, 14)):
    return kanban_history(history, start, end, completed_statuses=["Done", "Released"],
                          wip_statuses=["In Progress", "Code Review", "Blocked"],
                          backlog_statuses=["Ready", "To Do"])


def test_scrum_commitment_scope_and_velocity():
    hist = load_history(DEFAULT_HISTORY_PATH, "ORB", "scrum")
    result = scrum_history(hist, "1403", ["Done"])
    row = result["selected"]
    assert (row["planned_issues"], row["final_scope"], row["delivered_issues"], row["planned_delivered"]) == (4, 4, 2, 1)
    assert (row["added_events"], row["removed_events"], row["estimate_changes"]) == (1, 1, 1)
    assert (row["planned_known_points"], row["delivered_known_points"]) == (13, 5)
    assert row["delivered_estimated"] == 1
    assert row["timeline"][0]["scope"] == 4 and row["timeline"][-1]["done"] == 2
    assert [(r["planned_known_points"], r["delivered_known_points"]) for r in result["velocity"]] == [(15, 7), (13, 16), (13, 5)]
    assert len(scrum_history(hist, "1402", ["Done"])["velocity"]) == 2  # no future velocity


def test_active_overdue_sprint_not_claimed_as_closed(tmp_path):
    project = source_project("ORB")
    project["sprints"][-1]["closed"] = False
    project["as_of"] = "2026-10-20T00:00:00Z"
    hist = load_history(write_history(tmp_path, project), "ORB", "scrum")
    result = scrum_history(hist, "1403", ["Done"])
    assert result["selected"]["closed"] is False
    assert result["selected"]["cutoff"] == "2026-10-20T00:00:00+00:00"
    assert len(result["velocity"]) == 2


def test_done_before_start_or_outside_scope_is_not_velocity(tmp_path):
    project = source_project("ORB")
    project["issues"].extend([
        {"key": "ORB-113", "created_at": "2026-10-01T00:00:00Z",
         "initial": {"status": "Done", "sprint_ids": [1403], "story_points": 2}, "events": []},
        {"key": "ORB-114", "created_at": "2026-10-04T00:00:00Z",
         "initial": {"status": "To Do", "sprint_ids": [], "story_points": 3},
         "events": [{"at": "2026-10-05T00:00:00Z", "status": "Done"},
                    {"at": "2026-10-06T00:00:00Z", "sprint_ids": [1403]}]},
    ])
    result = scrum_history(load_history(write_history(tmp_path, project), "ORB", "scrum"), "1403", ["Done"])
    assert result["selected"]["delivered_issues"] == 2
    assert result["selected"]["timeline"][-1]["done"] == 4  # currently Done in scope, distinct from delivered


def test_kanban_history_reconstructs_period_end_not_current_snapshot():
    history = load_history(DEFAULT_HISTORY_PATH, "FLOW", "kanban")
    result = flow(history)
    assert result["throughput"] == 4
    assert result["historical_wip"] == 5  # includes FLOW-309, finished only after cutoff
    assert result["unmapped_at_end"] == 1
    assert [row["count"] for row in result["weekly"]] == [2, 2]
    assert {r["key"] for r in result["cycle_times"]} == {"FLOW-305", "FLOW-306", "FLOW-307", "FLOW-310"}
    assert "FLOW-311" in {r["key"] for r in result["ages"]}  # reopened in period
    assert result["median_cycle_days"] == pytest.approx(5.8125, abs=.001)
    assert result["p85_cycle_days"] == 6
    assert result["missing_starts"] == 0


def test_kanban_reopened_after_cutoff_counts_and_no_start_is_missing(tmp_path):
    project = source_project("FLOW")
    project["issues"].extend([
        {"key": "FLOW-313", "created_at": "2026-12-01T01:00:00Z", "initial": {"status": "Ready"},
         "events": [{"at": "2026-12-02T00:00:00Z", "status": "Done"}]},
        {"key": "FLOW-314", "created_at": "2026-12-01T00:00:00Z", "initial": {"status": "In Progress"},
         "events": [{"at": "2026-12-02T00:00:00Z", "status": "Done"},
                    {"at": "2026-12-03T00:00:00Z", "status": "In Progress"},
                    {"at": "2026-12-05T00:00:00Z", "status": "Done"},
                    {"at": "2026-12-16T00:00:00Z", "status": "In Progress"}]},
    ])
    result = flow(load_history(write_history(tmp_path, project), "FLOW", "kanban"))
    assert result["throughput"] == 6 and result["missing_starts"] == 1
    assert [r for r in result["cycle_times"] if r["key"] == "FLOW-314"][0]["days"] == 4
    assert len(result["cycle_times"]) == 5


@pytest.mark.parametrize("mutation,match", [
    (lambda p: p.update(complete=False), "Exporter"),
    (lambda p: p["issues"].append(deepcopy(p["issues"][0])), "Duplicate history issue"),
    (lambda p: p["issues"][0]["events"].append({"at": "2026-12-01T00:00:00Z", "status": "Done"}), "strictly ordered"),
    (lambda p: p["issues"][0].update(created_at="2026-12-01T00:00:00"), "timezone"),
    (lambda p: p["issues"][0].update(key="OTHER-1"), "selected project"),
    (lambda p: p["issues"][0]["initial"].update(story_points=-1), "non-negative"),
])
def test_invalid_or_incomplete_history_rejected(tmp_path, mutation, match):
    project = source_project("FLOW")
    mutation(project)
    with pytest.raises(ValueError, match=match):
        load_history(write_history(tmp_path, project), "FLOW", "kanban")


def test_cutoff_and_snapshot_coverage_guardrails(tmp_path):
    project = source_project("FLOW")
    hist = load_history(write_history(tmp_path, project), "FLOW", "kanban")
    with pytest.raises(HistoryUnavailable, match="before the reporting period closes"):
        flow(hist, end=date(2026, 12, 22))
    with pytest.raises(HistoryUnavailable, match="lacks 1 supplied issue"):
        check_snapshot_coverage(hist, [{"key": "FLOW-999"}])


class ChartCount(HTMLParser):
    def __init__(self):
        super().__init__()
        self.count = 0
    def handle_starttag(self, tag, attrs):
        if tag == "div" and "plotly-graph-div" in dict(attrs).get("class", "").split():
            self.count += 1


def count_charts(html):
    parser = ChartCount()
    parser.feed(html)
    return parser.count


def test_chart_data_and_offline_bundle():
    issues = [{"status": "To Do", "assignee": "<script>danger</script>"},
              {"status": "Done", "assignee": "alex"}]
    figs = snapshot_figures(issues)
    assert len(figs) == 2
    assert sum(figs[0].data[0].x) == 2
    html = render_figures(figs)
    assert "<script>danger</script>" not in html[1]
    assert len(html[0]) > 100_000 and len(html[1]) < 100_000  # exactly one bundled JS copy
    assert not any('<script src="https://' in fragment for fragment in html)
    scrum = scrum_history(load_history(DEFAULT_HISTORY_PATH, "ORB", "scrum"), "1403", ["Done"])
    sf = scrum_figures(scrum)
    assert list(sf[0].data[1].y) == [7,16,5]
    assert list(sf[1].data[0].y)[-1] == 4
    kf = kanban_figures(flow(load_history(DEFAULT_HISTORY_PATH, "FLOW", "kanban")))
    assert list(kf[0].data[0].y) == [2, 2]
    assert len(kf[1].data[0].y) == 4 and len(kf[2].data[0].y) == 5


def test_cli_history_charts_and_fallback(tmp_path):
    report = run_report(project="ORB", sprint="1403", output_path=tmp_path / "scrum.html")
    html = report.output_path.read_text(encoding="utf-8")
    assert report.historical_metrics["selected"]["added_events"] == 1
    assert "Closed sprint velocity" in html and "Committed issues at start" in html
    assert count_charts(html) == 4
    kanban = run_report(project="FLOW", from_date="2026-12-01", to_date="2026-12-14",
                        output_path=tmp_path / "flow.html")
    html = kanban.output_path.read_text(encoding="utf-8")
    assert kanban.wip_count == 4 and kanban.historical_metrics["historical_wip"] == 5
    assert "Historical throughput" in html and count_charts(html) == 5
    nova = run_report(project="NOVA", sprint="803", output_path=tmp_path / "nova.html")
    html = nova.output_path.read_text(encoding="utf-8")
    assert nova.historical_metrics is None and count_charts(html) == 2
    assert "No lifecycle history was supplied" in html
    lightweight = run_report(project="ORB", sprint="1403", include_charts=False,
                             use_history=False, output_path=tmp_path / "lightweight.html")
    html = lightweight.output_path.read_text(encoding="utf-8")
    assert lightweight.historical_metrics is None and count_charts(html) == 0


def test_incomplete_history_is_explicit_snapshot_fallback(tmp_path):
    project = source_project("ORB")
    project["issues"] = project["issues"][:-2]
    report = run_report(project="ORB", sprint="1403", include_charts=False,
                        history_data=write_history(tmp_path, project), output_path=tmp_path / "partial.html")
    assert report.historical_metrics is None
    assert "historical metrics withheld" in report.output_path.read_text()
    assert main(["--project", "ORB", "--sprint", "1403", "--no-history",
                 "--history-data", str(DEFAULT_HISTORY_PATH)]) == 2

def test_canonical_jira_history_export_path_with_synthetic_records(tmp_path):
    records = [i for i in json.loads(DEFAULT_SAMPLE_PATH.read_text()) if i["project_key"] == "FLOW"]
    data = tmp_path / "mcp-export.json"
    data.write_text(json.dumps(records), encoding="utf-8")
    result = run_report(source="jira", project="FLOW", from_date="2026-12-01", to_date="2026-12-14",
                        jira_data=data, history_data=DEFAULT_HISTORY_PATH, include_charts=False,
                        output_path=tmp_path / "report.html")
    assert result.historical_metrics["throughput"] == 4
    assert result.completed_in_period == 3
    assert "canonical Jira MCP export" in result.output_path.read_text()


def test_closed_sprint_requires_actual_close_inside_export(tmp_path):
    project = source_project("ORB")
    project["sprints"][-1]["end"] = "2026-10-18T00:00:00Z"
    with pytest.raises(ValueError, match="closed requires actual end"):
        load_history(write_history(tmp_path, project), "ORB", "scrum")
