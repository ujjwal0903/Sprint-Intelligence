"""Assess scope evidence separately from the exporter's lifecycle assertion.

A verified manifest is a reconciliation of supplied evidence, not independent
authentication of Jira or proof of inaccessible records.
"""
from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class Coverage:
    state: str = "unverified"
    reasons: tuple[str, ...] = ("No independent historical inventory or page receipts supplied.",)
    start: datetime | None = None
    end: datetime | None = None
    points_complete: bool = False
    board_membership_stable: bool = False

    def for_window(self, start, end):
        if self.state != "verified":
            return self.state, self.reasons
        if not self.start <= start <= end <= self.end:
            return "unverified", ("Requested period falls outside verified historical inventory.",)
        return "verified", ()


def _require(ok, message):
    if not ok:
        raise ValueError(f"Invalid capture manifest: {message}")


def _keys(values, project):
    _require(isinstance(values, list), "keys must be an array")
    _require(all(isinstance(k, str) and k.startswith(project + "-") and
                 len(k) > len(project) + 1 for k in values), "foreign or invalid issue key")
    _require(len(set(values)) == len(values), "duplicate issue key")
    return set(values)


def page_receipts(receipts, expected_count=None):
    """Check original offset or linked-token traversal, not just merged totals."""
    if not receipts:
        return False
    _require(isinstance(receipts, list) and all(isinstance(p, dict) for p in receipts),
             "page receipts must be an array of objects")
    _require(all(p.get("mode") in ("offset", "token") for p in receipts), "unknown page mode")
    modes = {p["mode"] for p in receipts}
    _require(len(modes) == 1, "mixed page mode")
    count = 0
    seen_tokens = set()
    token = None
    total = receipts[0].get("total")
    for i, p in enumerate(receipts):
        n = p.get("count")
        _require(type(n) is int and n >= 0 and type(p.get("is_last")) is bool,
                 "page count and terminal flag required")
        last = i == len(receipts) - 1
        if p["is_last"] != last or (n == 0 and not last):
            return False
        if modes == {"offset"}:
            _require(type(p.get("start_at")) is int and type(p.get("total")) is int
                     and p["total"] >= 0, "offset and total required")
            if p["start_at"] != count or p["total"] != total:
                return False
        else:
            _require("token" in p and "next_token" in p, "token links required")
            current, following = p["token"], p["next_token"]
            _require(all(x is None or isinstance(x, str) and x for x in (current, following)),
                     "token fingerprints must be strings or null")
            if current != token or current in seen_tokens or (following is None) != last:
                return False
            seen_tokens.add(current)
            token = following
        count += n
    return (modes != {"offset"} or count == total) and (
        expected_count is None or count == expected_count)


def assess_manifest(manifest, project, as_of, issue_keys, sprint_count, *,
                    unknown_memberships=(), unknown_estimates=(), raw=None, board_type="scrum"):
    """Return coverage for a capture's visible scope, without expanding access."""
    # Lazy import avoids a circular dependency with the history dataclasses.
    from .history import timestamp

    _require(isinstance(unknown_memberships, (list, tuple)) and isinstance(unknown_estimates, (list, tuple)),
             "unknown fields must be key arrays")
    unknown = _keys(list(unknown_memberships), project)
    _keys(list(unknown_estimates), project)
    if manifest is None:
        reasons = ["No independent historical inventory or page receipts supplied."]
        if unknown:
            reasons.append(f"Sprint membership unavailable for {', '.join(sorted(unknown))}.")
        return Coverage("missing" if unknown else "unverified", tuple(reasons))
    _require(isinstance(manifest, dict) and type(manifest.get("schema_version")) is int
             and manifest["schema_version"] == 1, "expected schema_version 1")
    _require(manifest.get("project_key") == project, "project identity mismatch")
    _require(isinstance(manifest.get("scope"), dict), "scope required")
    scope = manifest["scope"]
    _require(isinstance(scope.get("site"), str) and scope["site"].startswith("https://")
             and type(scope.get("board_id")) is int and scope["board_id"] > 0
             and isinstance(scope.get("query"), str) and scope["query"].strip(),
             "site, board_id and query required")
    if raw is not None:
        board = raw["board"]
        _require("".join(scope["query"].casefold().split()) == "project=scrum",
                 "raw-board query must match the authorized full project scope")
        _require(scope["site"] == raw["site"] and scope["board_id"] == board["id"],
                 "board identity mismatch")
        if board.get("filter", {}).get("id") is not None:
            _require(str(scope.get("filter_id")) == str(board["filter"]["id"]), "filter identity mismatch")
    started = timestamp(manifest.get("capture_started_at"))
    finished = timestamp(manifest.get("capture_finished_at"))
    _require(started <= finished == as_of, "capture dates must end at export as_of")
    inv = manifest.get("inventory")
    receipts = manifest.get("pages")
    fields = manifest.get("fields")
    _require(isinstance(inv, dict) and isinstance(receipts, dict) and isinstance(fields, dict),
             "inventory, pages and fields objects required")
    expected = _keys(inv.get("keys"), project)
    actual = set(issue_keys)
    _keys(list(issue_keys), project)
    _require(set(fields) <= expected | actual, "foreign field coverage keys")
    begin, through = timestamp(inv.get("from")), timestamp(inv.get("through"))
    _require(begin <= through <= as_of, "invalid inventory interval")
    exclusions = inv.get("exclusions", [])
    _require(isinstance(exclusions, list) and all(isinstance(x, str) for x in exclusions),
             "exclusions must be an array of descriptions")
    reasons, missing = [], False
    if expected != actual:
        missing = True
        if expected - actual:
            reasons.append("Inventory keys missing from history: " + ", ".join(sorted(expected - actual)))
        if actual - expected:
            reasons.append("History keys absent from independent inventory: " + ", ".join(sorted(actual - expected)))
    if (inv.get("independent") is not True or not isinstance(inv.get("source"), str)
            or not inv["source"].strip() or not page_receipts(inv.get("pages"), len(expected))):
        reasons.append("Independent inventory was not established.")
    if inv.get("stable") is not True or inv.get("interval_membership_complete") is not True or exclusions:
        reasons.append("Historical population is unverified across the interval or has exclusions.")
    if (not page_receipts(receipts.get("issues"), len(actual)) or
            board_type == "scrum" and not page_receipts(receipts.get("sprints"), sprint_count)):
        reasons.append("Issue or sprint page receipts do not reconcile.")
    logs = receipts.get("changelogs")
    _require(isinstance(logs, dict) and set(logs) <= actual | expected, "invalid changelog receipts")
    if set(logs) != actual or any(not page_receipts(logs.get(k),
          raw["changelogs"][k]["total"] if raw is not None and k in raw["changelogs"] else None)
          for k in actual):
        reasons.append("Changelog page receipts do not reconcile.")
    for k, values in fields.items():
        _require(isinstance(values, list) and all(isinstance(v, str) for v in values),
                 f"invalid field evidence for {k}")
    required = {"status", "sprint_ids"} if board_type == "scrum" else {"status"}
    unknown |= {k for k in actual if not required <= set(fields.get(k, []))}
    if unknown:
        missing = True
        reasons.append("Status or sprint membership evidence unavailable: " + ", ".join(sorted(unknown)))
    points = not unknown_estimates and all("story_points" in fields.get(k, []) for k in actual)
    return Coverage("missing" if missing else "unverified" if reasons else "verified",
                    tuple(reasons), begin, through, points,
                    inv.get("board_membership_stable") is True)
