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
    for link in parser.links:
        report = (tmp_path / link).read_text(encoding="utf-8")
        assert "synthetic sample snapshots" in report
        assert "Data-quality" in report or "Data quality" in report
