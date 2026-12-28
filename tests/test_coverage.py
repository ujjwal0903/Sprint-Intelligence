"""Independent inventory regression tests for both forecast entry points."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json

import pytest

from sprint_agent.board import import_board, normalize
from sprint_agent.cli import main
from sprint_agent.comparison import comparison_rows
from sprint_agent.coverage import page_receipts
from sprint_agent.forecast import forecast
from sprint_agent.history import load_history
from test_archive import evidence, page


def offsets(n):
    return [dict(mode="offset", start_at=0, total=n, count=n, is_last=True)]


def manifest(data):
    keys = [i["key"] for i in data["issues"]["issues"]]
    start = data["sprints"]["values"][0]["startDate"]
    return dict(schema_version=1, project_key="SCRUM",
                scope=dict(site=data["site"], board_id=1, query="project = SCRUM"),
                capture_started_at=data["as_of"], capture_finished_at=data["as_of"],
                inventory=dict(keys=keys, source="independent scoped interval inventory",
                               independent=True, stable=True, interval_membership_complete=True,
                               **{"from": start, "through": data["as_of"]}, pages=offsets(len(keys))),
                pages=dict(issues=offsets(len(keys)), sprints=offsets(len(data["sprints"]["values"])),
                           changelogs={k: offsets(len(data["changelogs"][k]["values"])) for k in keys}),
                fields={k: ["status", "sprint_ids", "story_points"] for k in keys})


def six_sprints():
    data = evidence()
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    sprints, issues, logs = [], [], {}
    for i in range(6):
        end = start + timedelta(days=14)
        sprint_id = 100 + i
        sprints.append(dict(id=sprint_id, name=f"Sprint {i+1}", state="closed", originBoardId=1,
                            startDate=start.isoformat(), completeDate=end.isoformat()))
        for j in range(2):
            issue = deepcopy(data["issues"]["issues"][0])
            key = f"SCRUM-{2*i+j+1}"
            issue["key"] = key
            fields = issue["fields"]
            fields["created"] = (start-timedelta(days=1)).isoformat()
            fields["customFields"]["Sprint"]["value"] = [dict(id=sprint_id, boardId=1)]
            fields["status"]["name"] = "Done"
            logs[key] = page([dict(id=f"log-{key}", created=(start+timedelta(days=5)).isoformat(),
                               items=[dict(field="status", fieldId="status", fromString="To Do", toString="Done")])])
            issues.append(issue)
        start = end
    data.update(as_of=(start+timedelta(days=1)).isoformat(), sprints=page(sprints),
                issues=dict(isLast=True, issues=issues), changelogs=logs)
    data["capture_manifest"] = manifest(data)
    return data


def inputs(tmp_path, data):
    teams, rows, history = normalize(data)
    path = tmp_path / "history.json"
    path.write_text(json.dumps(history))
    return load_history(path, "SCRUM", "scrum")


def test_paired_omission_and_legacy_replay(tmp_path):
    data = six_sprints()
    verified = inputs(tmp_path, data)
    rows = comparison_rows(verified, ["Done"])
    assert verified.coverage.state == "verified"
    assert forecast(rows)["models"]["issues"][0]["limits"]["85"] == 2
    omitted = data["issues"]["issues"].pop()["key"]
    del data["changelogs"][omitted]
    missing = inputs(tmp_path, data)
    rows = comparison_rows(missing, ["Done"])
    assert rows[-1]["delivered"] == 1
    assert missing.coverage.state == "missing"
    assert any(omitted in r for r in missing.coverage.reasons)
    assert not forecast(rows)["ready"]
    data.pop("capture_manifest")
    legacy = inputs(tmp_path, data)
    assert legacy.coverage.state == "unverified"
    assert not forecast(comparison_rows(legacy, ["Done"]))["ready"]


def test_raw_import_and_direct_comparison_share_gate(tmp_path, monkeypatch):
    data = six_sprints()
    for version in (data, {k: v for k, v in data.items() if k != "capture_manifest"}):
        source = tmp_path / "capture.json"
        source.write_text(json.dumps(version))
        folder = import_board(source, tmp_path, False)
        result = json.loads((folder / "forecast.json").read_text())
        assert result["ready"] == ("capture_manifest" in version)
        monkeypatch.chdir(tmp_path)
        previous = set((tmp_path / "data/private/runs").iterdir())
        assert main(["--compare", "--source", "jira", "--project", "SCRUM",
                    "--config", str(folder / "teams.json"), "--history-data", str(folder / "history.json"),
                    "--no-charts"]) == 0
        direct, = set((tmp_path / "data/private/runs").iterdir()) - previous
        assert json.loads((direct / "forecast.json").read_text())["ready"] == result["ready"]


@pytest.mark.parametrize("receipts,expected", [
    ([dict(mode="offset", start_at=0, total=3, count=1, is_last=False),
      dict(mode="offset", start_at=2, total=3, count=2, is_last=True)], False),
    ([dict(mode="offset", start_at=0, total=3, count=1, is_last=False),
      dict(mode="offset", start_at=1, total=4, count=2, is_last=True)], False),
    ([dict(mode="token", token=None, next_token="a", count=1, is_last=False),
      dict(mode="token", token="a", next_token="a", count=1, is_last=False),
      dict(mode="token", token="a", next_token=None, count=1, is_last=True)], False),
    ([dict(mode="token", token=None, next_token="a", count=1, is_last=False),
      dict(mode="token", token="a", next_token=None, count=2, is_last=True)], True),
])
def test_page_receipts(receipts, expected):
    assert page_receipts(receipts, 3) is expected


def test_absent_membership_distinct_from_observed_empty(tmp_path):
    data = six_sprints()
    issue = data["issues"]["issues"][0]
    issue["fields"]["customFields"]["Sprint"]["value"] = []
    assert inputs(tmp_path, data).coverage.state == "verified"
    del issue["fields"]["customFields"]["Sprint"]
    h = inputs(tmp_path, data)
    assert h.coverage.state == "missing"
    assert len(h.issues) == 11
    assert any(issue["key"] in r for r in h.coverage.reasons)
    assert not forecast(comparison_rows(h, ["Done"]))["ready"]


@pytest.mark.parametrize("change", ["permissions", "interval", "unstable", "missing_field", "no_receipts"])
def test_explicit_limitations_withhold_forecast(tmp_path, change):
    data = six_sprints()
    m = data["capture_manifest"]
    if change == "permissions":
        m["inventory"]["exclusions"] = ["An item was inaccessible"]
    elif change == "interval":
        m["inventory"]["from"] = data["sprints"]["values"][1]["startDate"]
    elif change == "unstable":
        m["inventory"]["stable"] = False
    elif change == "missing_field":
        m["fields"]["SCRUM-1"] = ["status", "story_points"]
    else:
        m["pages"]["issues"] = []
    h = inputs(tmp_path, data)
    assert not forecast(comparison_rows(h, ["Done"]))["ready"]


def test_missing_estimate_does_not_block_issue_forecast(tmp_path):
    data = six_sprints()
    data["capture_manifest"]["fields"]["SCRUM-1"].remove("story_points")
    result = forecast(comparison_rows(inputs(tmp_path, data), ["Done"]))
    assert result["ready"] and set(result["models"]) == {"issues"}


def test_zero_delivery_period_is_retained(tmp_path):
    data = six_sprints()
    for issue in data["issues"]["issues"][-2:]:
        issue["fields"]["status"]["name"] = "To Do"
        log = data["changelogs"][issue["key"]]
        log.update(page([]))
        data["capture_manifest"]["pages"]["changelogs"][issue["key"]] = offsets(0)
    result = forecast(comparison_rows(inputs(tmp_path, data), ["Done"]))
    assert result["ready"] and result["history"][-1]["delivered"] == 0
    assert result["models"]["issues"][0]["limits"]["85"] == 0


def test_foreign_manifest_cannot_expand_allowed_scope():
    data = six_sprints()
    data["capture_manifest"]["scope"]["board_id"] = 2
    with pytest.raises(ValueError, match="board identity"):
        normalize(data)

def test_raw_missing_estimate_retains_issue_forecast(tmp_path):
    data = six_sprints()
    issue = data["issues"]["issues"][0]
    del issue["fields"]["customFields"]["Estimate"]
    # We know the change occurred, but cannot reconcile the missing current
    # estimate. Membership and status still support issue throughput.
    log = data["changelogs"][issue["key"]]
    log["values"][0]["items"].append(dict(field="Estimate", fieldId="pts", fromString="0", toString="5"))
    result = forecast(comparison_rows(inputs(tmp_path, data), ["Done"]))
    assert result["ready"] and set(result["models"]) == {"issues"}


def test_verified_active_health_preserved(tmp_path):
    data = evidence()
    sprint = data["sprints"]["values"][0]
    sprint.update(state="active", endDate=sprint.pop("completeDate"))
    data["as_of"] = "2026-01-03T12:00:00Z"
    data["changelogs"]["SCRUM-42"] = page([])
    data["issues"]["issues"][0]["fields"]["status"]["name"] = "Blocked"
    data["capture_manifest"] = manifest(data)
    path = tmp_path / "active.json"
    path.write_text(json.dumps(data))
    folder = import_board(path, tmp_path, False)
    health = json.loads((folder / "health-10.json").read_text())
    assert health["level"] == "risk"


def test_narrow_raw_query_not_allowed_to_claim_full_board():
    data = six_sprints()
    data["capture_manifest"]["scope"]["query"] += " AND status = Done"
    with pytest.raises(ValueError, match="authorized full project scope"):
        normalize(data)
