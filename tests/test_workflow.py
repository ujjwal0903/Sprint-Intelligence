from datetime import datetime, timedelta
import json

import pytest

from sprint_agent.archive import catalogue
from sprint_agent.board import import_board, normalize
from sprint_agent.comparison import comparison_rows
from sprint_agent.history import load_history
from sprint_agent.metrics import calculate_sprint_metrics
from sprint_agent.workflow import policy_for
from test_coverage import six_sprints


def test_explicit_resolved_is_not_done_across_views(tmp_path):
    data = six_sprints()
    data["board"]["columnConfig"]["columns"][1]["statuses"].append(
        dict(id="qa", name="Resolved", category="indeterminate"))
    issue = data["issues"]["issues"][-1]
    issue["fields"]["status"].update(name="Resolved", id="qa")
    transition = data["changelogs"][issue["key"]]["values"][0]["items"][0]
    transition.update(to="qa", toString="Old QA name")
    path = tmp_path / "capture.json"
    path.write_text(json.dumps(data))
    folder = import_board(path, tmp_path, False)
    history = load_history(folder / "history.json", "SCRUM", "scrum")
    rows = comparison_rows(history, ["Done"], normalize_aliases=False)
    assert rows[-1]["delivered"] == 1 and rows[-1]["done_rate"] == 50
    html = (folder / "closed-105.html").read_text()
    assert "1 of 2" in html and "Resolved" in html
    assert "1 / 2</em> issues completed" in catalogue(tmp_path).read_text()
    assert calculate_sprint_metrics([{"status": "Resolved"}])["completed_issue_count"] == 1
    assert calculate_sprint_metrics([{"status": "Resolved"}], normalize_aliases=False)["completed_issue_count"] == 0


def test_policy_and_renamed_blocked_column():
    data = six_sprints()
    data["board"]["columnConfig"]["columns"][2]["name"] = "Waiting"
    team, _, _ = normalize(data)
    assert team["teams"][0]["blocked_statuses"] == ["Blocked"]
    assert not policy_for(team["teams"][0]).aliases
    assert policy_for({"board_type": "scrum"}).aliases
    assert not policy_for({"board_type": "kanban"}).aliases


def test_ambiguous_same_timestamp_fails():
    data = six_sprints()
    event = data["changelogs"]["SCRUM-1"]["values"][0]
    event["items"].append(dict(field="status", fieldId="status", fromString="Done", toString="Done"))
    with pytest.raises(ValueError, match="ambiguous same-time"):
        normalize(data)


def test_independent_same_time_changes_and_post_close_reopen(tmp_path):
    data = six_sprints()
    issue = data["issues"]["issues"][0]
    issue["fields"]["status"]["name"] = "To Do"
    issue["fields"]["customFields"]["Estimate"]["value"] = 8
    log = data["changelogs"]["SCRUM-1"]
    log["values"][0]["items"].append(dict(field="Estimate", fieldId="pts", fromString="5", toString="8"))
    log["values"][0]["items"].append(dict(field="resolution", fieldId="resolution", to="fixed"))
    log["values"].append(dict(id="reopen", created=(datetime.fromisoformat(data["sprints"]["values"][1]["startDate"])+timedelta(hours=1)).isoformat(), items=[
        dict(field="status", fieldId="status", fromString="Done", toString="To Do"),
        dict(field="resolution", fieldId="resolution", to=None)]))
    log["total"] = 2
    data["capture_manifest"]["pages"]["changelogs"]["SCRUM-1"] = [dict(mode="offset", start_at=0, total=2, count=2, is_last=True)]
    _, rows, history = normalize(data)
    row = next(r for r in rows if r["key"] == "SCRUM-1")
    assert row["status"] == "Done" and row["story_points"] == 8 and row["resolution_date"]
    assert row["field_provenance"]["assignee"] == "capture_time"
    issue_history = history["projects"][0]["issues"][0]
    assert issue_history["events"][0]["status"] == "Done"
    assert issue_history["events"][0]["story_points"] == 8
    path = tmp_path / "history.json"
    path.write_text(json.dumps(history))
    result = load_history(path, "SCRUM", "scrum")
    assert comparison_rows(result, ["Done"], normalize_aliases=False)[0]["delivered"] == 2


def test_policy_cannot_be_silently_overridden(tmp_path):
    data = six_sprints()
    _, _, history = normalize(data)
    path = tmp_path / "history.json"
    path.write_text(json.dumps(history))
    h = load_history(path, "SCRUM", "scrum")
    assert comparison_rows(h, ["Done"])[0]["delivered"] == 2
    with pytest.raises(ValueError, match="policy disagrees"):
        comparison_rows(h, ["Done"], normalize_aliases=True)


def test_membership_removal_and_reentry_replayed(tmp_path):
    data = six_sprints()
    log = data["changelogs"]["SCRUM-1"]
    start = datetime.fromisoformat(data["sprints"]["values"][0]["startDate"])
    for i, before, after in [(1, "100", ""), (2, "", "100")]:
        log["values"].append(dict(id=f"move-{i}", created=(start+timedelta(days=i)).isoformat(),
             items=[dict(field="Sprint", fieldId="sp", **{"from": before, "to": after})]))
    log["total"] = 3
    data["capture_manifest"]["pages"]["changelogs"]["SCRUM-1"] = [dict(mode="offset", start_at=0, total=3, count=3, is_last=True)]
    _, snapshots, history = normalize(data)
    path = tmp_path / "history.json"
    path.write_text(json.dumps(history))
    h = load_history(path, "SCRUM", "scrum")
    first = comparison_rows(h, ["Done"])[0]
    assert first["added"] == first["removed"] == 1
    assert first["delivered"] == 2
    assert next(x for x in snapshots if x["key"] == "SCRUM-1")["status"] == "Done"
