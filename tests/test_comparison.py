import json
from dataclasses import replace
from datetime import timedelta
from pathlib import Path

import pytest

from sprint_agent.cli import DEFAULT_HISTORY_PATH, main
from sprint_agent.comparison import comparison_rows, write_comparison
from sprint_agent.history import IssueHistory, State, load_history


def orbit():
    return load_history(DEFAULT_HISTORY_PATH, "ORB", "scrum")


def test_trends_use_closed_windows_in_close_order():
    h = orbit()
    active = replace(h.sprints[-1], closed=False, id="999")
    rows = comparison_rows(replace(h, sprints=(active, *reversed(h.sprints))), ["Done"])
    assert [r["points"] for r in rows] == [7, 16, 5]
    assert [r["carry"] for r in rows] == [None, 1, 1]
    assert rows[-1]["added"] == rows[-1]["removed"] == 1
    assert rows[-1]["growth"] == 0
    assert rows[-1]["commitment"] == 25
    assert rows[-1]["done_rate"] == 50
    assert rows[-1]["point_coverage"] == 50


def test_missing_estimates_zero_and_work_done_before_start():
    h = orbit()
    w = h.sprints[0]
    def state(status, points):
        return State(status, points, frozenset([w.id]))
    def row(points):
        issues = (IssueHistory("ORB-1", ((w.start, state("Done", 8)),)),
                  IssueHistory("ORB-2", ((w.start, state("Open", points)), (w.end, state("Done", points)))))
        return comparison_rows(replace(h, issues=issues), ["Done"])[0]
    assert row(None)["points"] is None and row(0)["points"] == 0
    assert row(None)["done_rate"] == 100 and row(None)["commitment"] == 50
    assert row(0)["delivered_keys"] == ["ORB-2"]


def test_no_commitment_and_overlapping_baseline():
    h = orbit()
    a, b, c = h.sprints
    overlapping = replace(b, end=c.start + timedelta(hours=1))
    rows = comparison_rows(replace(h, issues=(), sprints=(a, overlapping, c)), ["Done"])
    assert rows[-1]["prior"] == a.name
    assert all(r["growth"] is None and r["coverage"] is None for r in rows)


def test_unsafe_names_and_single_sprint(tmp_path):
    h = orbit()
    bad = replace(h.sprints[0], name="</script><script>alert(0)</script>")
    assert write_comparison(tmp_path, replace(h, sprints=(bad,)), ["Done"]) is None
    assert not list(tmp_path.iterdir())
    file = write_comparison(tmp_path, replace(h, sprints=(bad, *h.sprints[1:])), ["Done"])
    html = file.read_text(encoding="utf-8")
    assert bad.name not in html and 'id="swap"' in html
    assert 'src="http' not in html
    with pytest.raises(FileExistsError):
        write_comparison(tmp_path, h, ["Done"])


def test_offline_cli_and_repeated_comparisons(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert main(["--compare", "--source", "jira", "--project", "ORB"]) == 2
    assert main(["--compare", "--project", "FLOW"]) == 2
    for _ in range(2):
        assert main(["--compare", "--project", "ORB", "--no-charts"]) == 0
    runs = list(Path("data/private/runs").glob("*/comparison.html"))
    assert len(runs) == 2
    assert 'id="bars"' not in runs[0].read_text(encoding="utf-8")
    assert len(json.loads(runs[0].with_suffix(".json").read_bytes())["rows"]) == 3
    page = Path("output/index.html").read_text(encoding="utf-8")
    assert "Trends and comparisons" in page and "Older report versions (2)" in page
    assert page.count("Forecast withheld") == 2
