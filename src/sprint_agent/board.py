"""Convert scoped Jira MCP evidence into reproducible Scrum reports."""
import json
from pathlib import Path
import re

from .archive import new_run, save
from .history import timestamp
from .coverage import assess_manifest

SITE = "https://ujjwalsinghal0903.atlassian.net"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def page(data):
    values = data["values"]
    require(data["isLast"] is True and data["startAt"] == 0 and len(values) == data["total"],
            "Incomplete Jira pagination")
    return values


def ids(raw):
    return sorted(int(x) for x in raw.split(",")) if raw else []


def points(raw):
    if raw in ("", None):
        return None
    require(not isinstance(raw, bool) and 0 <= float(raw) < float("inf"), "Invalid estimate")
    return float(raw)


def replay(issue, log, sprints, estimate, as_of):
    key, fields = issue["key"], issue["fields"]
    created = timestamp(fields["created"])
    custom = fields["customFields"]
    sprint_field = custom["Sprint"]
    memberships = sprint_field["value"] or []
    require(all(s["boardId"] == 1 and s["id"] in sprints for s in memberships), "Foreign sprint")
    estimate_field = next((x for x in custom.values() if x.get("id") == estimate and "value" in x), None)
    current = dict(status=fields["status"]["name"],
                   story_points=points(estimate_field["value"]) if estimate_field else None,
                   sprint_ids=sorted(s["id"] for s in memberships))
    changes = []
    resolution = None
    entries = page(log)
    entry_ids = [e["id"] for e in entries if "id" in e]
    require(len(set(entry_ids)) == len(entry_ids), f"{key} duplicate changelog")
    for entry in sorted(entries, key=lambda h: timestamp(h["created"])):
        at = timestamp(entry["created"])
        require(created <= at <= as_of, f"{key} change outside export")
        for item in entry["items"]:
            field = item.get("fieldId")
            if field == "status":
                changes.append((at, "status", item["fromString"], item["toString"]))
            elif item["field"] == "Sprint" or (field and field == sprint_field.get("id")):
                before, after = ids(item.get("from")), ids(item.get("to"))
                require(set(before + after) <= sprints.keys(), "Unknown sprint in changelog")
                changes.append((at, "sprint_ids", before, after))
            elif field == estimate and estimate_field is not None:
                changes.append((at, "story_points", *(points(item.get(k, item.get(k+"String")))
                                                       for k in ("from", "to"))))
            elif field == "resolution":
                resolution = at.isoformat() if item.get("to") else None

    # Work backwards from the observed state, checking every edge of the chain.
    initial = current.copy()
    for _, name, before, after in reversed(changes):
        require(initial[name] == after, f"{key} inconsistent {name} history")
        initial[name] = before
    events = {}
    for at, name, before, after in changes:
        if before == after:
            continue
        if name == "sprint_ids":
            after = [i for i in after if sprints[i]["state"] != "closed"
                     or timestamp(sprints[i]["completeDate"]) >= at]
        if at == created:
            initial[name] = after
        else:
            events.setdefault(at, {"at": at.isoformat()})[name] = after
    history = dict(key=key, created_at=created.isoformat(), initial=initial, events=list(events.values()))
    snapshots = []
    for sid, sprint in sprints.items():
        cutoff = timestamp(sprint["completeDate"]) if sprint["state"] == "closed" else as_of
        if created > cutoff:
            continue
        state = initial.copy()
        for at, event in events.items():
            if at <= cutoff:
                state.update(event)
        if sid not in state["sprint_ids"]:
            continue
        updated = fields.get("updated")
        snapshots.append(dict(key=key, project_key="SCRUM", summary=fields["summary"],
            issue_type=fields["issuetype"]["name"], status=state["status"],
            story_points=state["story_points"], sprint_id=sid, sprint_name=sprint["name"],
            priority=(fields.get("priority") or {}).get("name"), labels=fields.get("labels", []),
            assignee=(fields.get("assignee") or {}).get("displayName"), created_date=created.isoformat(),
            updated_date=updated if updated and created <= timestamp(updated) <= cutoff else None,
            resolution_date=resolution if resolution and timestamp(resolution) <= cutoff else None))
    return history, snapshots


def normalize(data):
    board = data["board"]
    require(data["site"] == SITE and type(board["id"]) is int and board["id"] == 1
            and board["location"]["key"] == "SCRUM",
            "Only the authorized SCRUM board 1 is supported")
    as_of = timestamp(data["as_of"])
    columns = board["columnConfig"]["columns"]
    statuses = [s for c in columns for s in c["statuses"]]
    done = [s["name"] for s in columns[-1]["statuses"]]
    blocked = [s["name"] for c in columns if c["name"] == "Blocked" for s in c["statuses"]]
    require(done and blocked and all(s["category"] == "done" for s in columns[-1]["statuses"]),
            "Review changed Done or Blocked mapping")
    team = dict(project_key="SCRUM", name=board["location"]["name"], board_type="scrum",
                completed_statuses=done, blocked_statuses=blocked, board_statuses=[s["name"] for s in statuses])
    estimate = board["estimation"]["field"]["fieldId"]
    windows, sprints = [], {}
    for sprint in page(data["sprints"]):
        sid = sprint["id"]
        require(type(sid) is int and sid > 0 and sid not in sprints and sprint["originBoardId"] == 1
                and sprint["state"] in ("closed", "active", "future"), "Invalid board sprint")
        sprints[sid] = sprint
        if sprint["state"] != "future":
            closed = sprint["state"] == "closed"
            windows.append(dict(id=sid, name=sprint["name"], closed=closed, start=sprint["startDate"],
                                end=sprint["completeDate" if closed else "endDate"]))
    issues = data["issues"]["issues"]
    logs = data["changelogs"]
    require(data["issues"]["isLast"] is True and not data["issues"].get("nextPageToken")
            and len(logs) == len(issues)
            and set(logs) == {i["key"] for i in issues}, "Incomplete board or missing changelogs")
    histories, rows = [], []
    unknown_memberships, unknown_estimates = [], []
    require(len({i["key"] for i in issues}) == len(issues), "Duplicate board issue")
    for issue in issues:
        key = issue["key"]
        require(re.fullmatch("SCRUM-[0-9]+", key) and issue["fields"]["project"]["key"] == "SCRUM",
                "Foreign issue")
        page(logs[key])  # Even excluded issues must retain complete raw page evidence.
        custom = issue["fields"].get("customFields", {})
        sprint_field = custom.get("Sprint")
        if (not isinstance(sprint_field, dict) or "value" not in sprint_field
                or not isinstance(sprint_field.get("id"), str) or not sprint_field["id"]):
            # Absence is not evidence of an empty membership. Keep the raw issue
            # in evidence.json; do not manufacture canonical sprint snapshots.
            unknown_memberships.append(key)
            continue
        require(sprint_field["value"] is None or isinstance(sprint_field["value"], list),
                "Invalid Sprint field")
        if not any(x.get("id") == estimate and "value" in x for x in custom.values()):
            unknown_estimates.append(key)
        history, snapshots = replay(issue, logs[key], sprints, estimate, as_of)
        histories.append(history)
        previous = None
        for row in sorted(snapshots, key=lambda r: timestamp(
                sprints[r["sprint_id"]].get("completeDate") or data["as_of"])):
            if previous and previous["status"] not in done:
                row["carried_over_from_sprint_id"] = previous["sprint_id"]
            if sprints[row["sprint_id"]]["state"] == "closed":
                previous = row
            rows.append(row)
    manifest = data.get("capture_manifest")
    coverage = assess_manifest(manifest, "SCRUM", as_of, [i["key"] for i in issues],
                               len(sprints), unknown_memberships=unknown_memberships,
                               unknown_estimates=unknown_estimates, raw=data)
    project = dict(project_key="SCRUM", board_type="scrum", complete=True, as_of=data["as_of"],
                   sprints=windows, issues=histories, capture_manifest=manifest,
                   captured_sprint_count=len(sprints), unknown_memberships=unknown_memberships,
                   unknown_estimates=unknown_estimates,
                   capture_validation_issues=list(coverage.reasons))
    return {"teams": [team]}, rows, {"schema_version": 1, "projects": [project]}


def import_board(source: Path, root: Path, charts=True):
    from .cli import run_report
    from .comparison import write_comparison
    from .history import load_history

    raw = source.read_bytes()
    data = json.loads(raw)
    try:
        teams, rows, history = normalize(data)
    except (KeyError, IndexError, TypeError, AttributeError) as exc:
        raise ValueError(f"Malformed board evidence ({exc})") from exc
    folder = new_run(root)
    (folder / "evidence.json").write_bytes(raw)
    save(folder / "teams.json", teams)
    save(folder / "issues.json", rows)
    save(folder / "history.json", history)
    lifecycle = load_history(folder / "history.json", "SCRUM", "scrum")
    for sprint in data["sprints"]["values"]:
        sid = sprint["id"]
        if not any(row["sprint_id"] == sid for row in rows):
            continue
        future = sprint["state"] == "future"
        run = run_report(source="jira", project="SCRUM", sprint=str(sid), config_path=folder / "teams.json",
                         jira_data=folder / "issues.json", include_charts=charts, use_history=not future,
                         history_data=None if future else folder / "history.json",
                         sprint_state=sprint["state"], output_path=folder / f"{sprint['state']}-{sid}.html")
        if not future:
            require(run.historical_metrics and run.historical_metrics["selected"]["final_scope"] == run.issue_count,
                    "Snapshot and lifecycle scope disagree")
        save(folder / f"health-{sid}.json", run.health)
    write_comparison(folder, lifecycle, teams["teams"][0]["completed_statuses"], charts, board=True)
    return folder
