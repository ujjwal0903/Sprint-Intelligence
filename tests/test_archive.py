import json
from pathlib import Path

import pytest

from sprint_agent.archive import catalogue
from sprint_agent.board import SITE, import_board, normalize
from sprint_agent.cli import main


def page(values):
    return dict(startAt=0, isLast=True, total=len(values), values=values)


def evidence():
    def column(name):
        return dict(name=name, statuses=[dict(name=name, category="done" if name == "Done" else "new")])
    board = dict(id=1, location=dict(key="SCRUM", name="Test"),
                 estimation=dict(field=dict(fieldId="pts")),
                 columnConfig=dict(columns=list(map(column, ["To Do", "In Review", "Blocked", "Done"]))))
    sprint = dict(id=10, name="Alpha", state="closed", originBoardId=1,
                  startDate="2026-01-02T00:00:00Z", completeDate="2026-01-03T00:00:00Z")
    issue = dict(key="SCRUM-42", fields=dict(project=dict(key="SCRUM"), summary="Example",
        status=dict(name="Done"), issuetype=dict(name="Task"), created="2026-01-01T00:00:00Z",
        customFields={"Sprint": dict(id="sp", value=[dict(id=10, boardId=1)]),
                      "Estimate": dict(id="pts", value=5)}))
    changes = [dict(created="2026-01-04T00:00:00Z", items=[
        dict(field="status", fieldId="status", fromString="In Review", toString="Done"),
        dict(field="Estimate", fieldId="pts", fromString="0", toString="5")])]
    return dict(site=SITE, as_of="2026-01-05T00:00:00Z", board=board, sprints=page([sprint]),
                issues=dict(isLast=True, issues=[issue]), changelogs={"SCRUM-42": page(changes)})


def test_close_and_repeat(tmp_path):
    source = tmp_path / "input.json"
    source.write_text(json.dumps(evidence()))
    first = import_board(source, tmp_path, False)
    before = {p: p.read_bytes() for p in first.iterdir()}
    second = import_board(source, tmp_path, False)
    assert first != second and all(p.read_bytes() == v for p, v in before.items())
    row, = json.loads((first / "issues.json").read_text())
    assert row["status"] == "In Review" and row["story_points"] == 0
    assert "unrecognized status" not in (first / "closed-10.html").read_text(encoding="utf-8")
    page = catalogue(tmp_path).read_text(encoding="utf-8")
    assert page.count("closed-10.html\"") == 2
    assert "Sprint reports · 1" in page and "Older report versions (2)" in page
    assert page.count("Forecast withheld") == 2
    assert "0 / 1</em> issues completed" in page and "0 known points" in page
    assert page.index(second.name) < page.index("<details>") < page.index(first.name)


def test_active_health_is_archived_and_linked(tmp_path):
    data = evidence()
    sprint = data["sprints"]["values"][0]
    sprint.update(state="active", endDate=sprint.pop("completeDate"))
    data["as_of"] = "2026-01-03T12:00:00Z"
    data["changelogs"]["SCRUM-42"] = page([])
    data["issues"]["issues"][0]["fields"]["status"]["name"] = "Blocked"
    path = tmp_path / "board.json"
    path.write_text(json.dumps(data))
    folder = import_board(path, tmp_path, False)
    health = json.loads((folder / "health-10.json").read_text(encoding="utf-8"))
    assert health["level"] == "neutral"
    html = (folder / "active-10.html").read_text(encoding="utf-8")
    assert "Board-wide delivery health withheld" in html and '<p class="keys">SCRUM-42</p>' in html
    assert "Insufficient data" in catalogue(tmp_path).read_text(encoding="utf-8")


@pytest.mark.parametrize("bad", ["site", "project", "board", "sprint", "history", "chain", "page"])
def test_invalid_evidence(bad):
    data = evidence()
    if bad == "site":
        data["site"] = "https://invalid.example"
    elif bad == "project":
        data["issues"]["issues"][0]["fields"]["project"]["key"] = "OTHER"
    elif bad == "board":
        data["board"]["id"] = 2
    elif bad == "sprint":
        data["sprints"]["values"][0]["originBoardId"] = 2
    elif bad == "history":
        data["changelogs"]["SCRUM-42"]["total"] = 2
    elif bad == "chain":
        data["changelogs"]["SCRUM-42"]["values"][0]["items"][0]["toString"] = "Blocked"
    else:
        data["issues"]["isLast"] = False
    with pytest.raises(ValueError):
        normalize(data)


def test_cli_preserves_copy_and_archives_inputs(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    output = Path("old.html")
    output.write_text("existing")
    for _ in range(2):
        assert main(["--project", "ORB", "--sprint", "1403", "--no-charts", "--output", str(output)]) == 0
    assert output.read_text() == "existing"
    assert len(list(Path("data/private/runs").glob("*/issues.json"))) == 2
    assert Path("output/index.html").read_text(encoding="utf-8").count('href="') == 2


def test_library_escapes_titles_and_preserves_unrelated_index(tmp_path):
    folder = tmp_path / "output"
    folder.mkdir()
    (folder / "old #1.html").write_text("<title>&lt;script&gt;</title>")
    index = catalogue(tmp_path)
    html = index.read_text(encoding="utf-8")
    assert "old%20%231.html" in html and "&lt;script&gt;" in html
    index.write_text("old")
    with pytest.raises(ValueError):
        catalogue(tmp_path)
    assert index.read_text() == "old"
