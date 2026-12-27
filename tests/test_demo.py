"""Integration checks for the offline portfolio demo."""
from html.parser import HTMLParser

from scripts.build_demo import build_demo


class LocalLinks(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            href = dict(attrs).get("href", "")
            if href.endswith(".html"):
                self.links.append(href)


def test_demo_generates_scrum_and_kanban_reports(tmp_path):
    index = build_demo(tmp_path)
    html = index.read_text(encoding="utf-8")
    parser = LocalLinks()
    parser.feed(html)
    expected = {f"{project}-{sprint}.html"
                for project, sprints in [("orb", (1401, 1402, 1403)), ("nova", (801, 802, 803))]
                for sprint in sprints}
    expected.add("flow-kanban.html")
    assert set(parser.links) == expected
    assert len(parser.links) == 7
    assert "ORB-103" in html and "ORB-107" in html
    assert "Kanban" in html and "Known period completions" in html
    assert "Awaiting External Review" in html
    assert html.count("75%</div>") == 4
    assert html.count("50%</div>") == 2
    assert "2026-10-03 00:00 to 2026-10-16 20:00" in html
    assert "2026-12-01 to 2026-12-14 inclusive" in html
    assert "Snapshot only &middot; no verified history" in html
    assert "1 of 4 committed items delivered" in html
    assert "Only 1 of 2 deliveries have estimates" in html
    assert "5 WIP at period end" in html and "<td>4</td>" in html
    assert "median 5.81 d / P85 6.00 d" in html
    assert "FLOW-302 (17.6 days)" in html
    assert html.count('class="plotly-graph-div"') == 2
    assert html.lower().count("plotly.js v") == 1
    assert "<script src=" not in html
    for link in parser.links:
        report = (tmp_path / link).read_text(encoding="utf-8")
        assert "synthetic sample snapshots" in report
        assert "Data-quality" in report or "Data quality" in report

        expected_charts = 5 if link.startswith("flow") else 4 if link.startswith("orb") else 2
        assert report.count('class="plotly-graph-div"') == expected_charts


def test_overview_uses_issue_counts_and_omits_empty_history():
    from sprint_agent.charts import overview_figures

    row = dict(name="Iteration", timeline=[{"at": "2026-01-01"}], cutoff="2026-01-07",
               planned_issues=3, delivered_issues=0, planned_known_points=15)
    figure, = overview_figures({"type": "scrum", "velocity": [row]})
    assert [list(trace.y) for trace in figure.data] == [[3], [0]]
    assert overview_figures({"type": "scrum", "velocity": []}) == []
    assert overview_figures({"type": "kanban", "ages": []}) == []
