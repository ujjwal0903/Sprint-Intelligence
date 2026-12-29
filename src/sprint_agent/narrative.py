"""Evidence-backed leadership decisions; optional AI chooses IDs, never facts."""
from hashlib import sha256
import json


def fingerprint(facts):
    return sha256(json.dumps(facts, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                            allow_nan=False).encode("utf-8")).hexdigest()


def build_narrative(facts, plan=None):
    if facts.get("schema_version") != 1:
        raise ValueError("Unsupported analysis facts version")
    by_name = {f["name"]: f for f in facts["metric_facts"]}
    candidates = []

    def evidence(*keys):
        return [by_name[k] for k in keys if k in by_name]

    def val(key):
        fact = by_name.get(key, {})
        return fact.get("value") if fact.get("availability") != "unavailable" else None

    def candidate(id_, title, observation, action, keys, priority=1):
        refs = evidence(*keys)
        if len(refs) != len(keys) or any(r["value"] is None or r["availability"] == "unavailable" for r in refs):
            return
        candidates.append(dict(id=id_, title=title, observation=observation, action=action, priority=priority,
                               evidence_refs=list(keys), evidence_state="limited" if any(
                                   r["availability"] == "limited" for r in refs) else "supported"))

    n = val("snapshot.total_issue_count")
    blocked = val("snapshot.blocked_issue_count")
    if blocked:
        candidate("blockers", "Unblock delivery", f"{blocked} of {n} supplied issues are blocked.",
                  "Ask owners to identify dependencies and agree the next unblock step.",
                  ("snapshot.blocked_issue_count", "snapshot.total_issue_count"), 0)
    unassigned = val("snapshot.unassigned_issue_count")
    if unassigned:
        candidate("ownership", "Clarify ownership", f"{unassigned} supplied issue(s) have no assignee.",
                  "Review ownership with the team; do not treat assignment count as individual performance.",
                  ("snapshot.unassigned_issue_count",), 2)
    if facts["scope"]["board_type"] == "scrum":
        planned, delivered = val("history.planned_issues"), val("history.planned_delivered")
        if planned and delivered is not None and delivered < planned:
            candidate("commitment", "Review commitment",
                      f"{delivered} of {planned} starting issues were delivered in the supplied history.",
                      "Discuss carryover, dependencies and planning assumptions. No causal attribution is established.",
                      ("history.planned_issues", "history.planned_delivered"), 1)
        added, removed = val("history.added_events"), val("history.removed_events")
        if added or removed:
            if added is not None and removed is not None:
                candidate("scope", "Review scope changes",
                          f"Supplied history records {added} addition(s) and {removed} removal(s).",
                          "Review which scope changes were agreed and whether future planning needs adjustment.",
                          ("history.added_events", "history.removed_events"), 1)
        missing = val("snapshot.issues_missing_story_points")
        if missing:
            candidate("estimates", "Improve estimate coverage", f"{missing} supplied issues lack valid estimates.",
                      "Discuss estimation coverage before interpreting point totals; compare issue counts separately.",
                      ("snapshot.issues_missing_story_points",), 2)
    else:
        wip = val("history.historical_wip")
        snapshot_wip = val("snapshot.wip_count")
        if wip is not None and snapshot_wip is not None and wip != snapshot_wip:
            candidate("wip_cutoff", "Reconcile WIP observation dates",
                      f"Historical WIP at period cutoff is {wip}; supplied snapshot WIP is {snapshot_wip}.",
                      "Use the timestamp appropriate to the decision; do not infer a trend from different capture bases.",
                      ("history.historical_wip", "snapshot.wip_count"), 1)
        cycle = val("history.p85_cycle_days")
        if cycle is not None:
            denom = by_name["history.p85_cycle_days"]["denominator"]
            candidate("cycle", "Review flow variability",
                      f"Observed P85 cycle time is {cycle:.2f} days across {denom} usable cycle observations.",
                      "Inspect aging work and bottlenecks before setting a service expectation; P85 is not a promise.",
                      ("history.p85_cycle_days",), 1)
        unmapped = val("snapshot.unclassified_count")
        if unmapped:
            candidate("unmapped", "Verify flow mapping", f"{unmapped} supplied issues have unmapped statuses.",
                      "Confirm backlog, WIP and Done mappings before using flow totals.",
                      ("snapshot.unclassified_count",), 0)
    candidates.sort(key=lambda x: (x["priority"], x["id"]))
    digest = fingerprint(facts)
    chosen = [c["id"] for c in candidates[:3]]
    mode = "deterministic"
    if plan is not None:
        if (not isinstance(plan, dict) or set(plan) != {"schema_version", "facts_fingerprint", "selected_ids"}
                or type(plan["schema_version"]) is not int or plan["schema_version"] != 1
                or plan["facts_fingerprint"] != digest):
            raise ValueError("Narrative plan must match the exact versioned facts fingerprint")
        ids = plan["selected_ids"]
        if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
            raise ValueError("Narrative plan selected_ids must be an array of candidate IDs")
        if len(ids) > 3 or len(set(ids)) != len(ids) or not set(ids) <= {c["id"] for c in candidates}:
            raise ValueError("Narrative plan contains unknown, duplicate or too many candidate IDs")
        if candidates and not ids:
            raise ValueError("Narrative plan must select at least one available candidate")
        chosen, mode = ids, "external_selection"
    history_facts = [f for f in by_name.values() if f["basis"] == "historical_cutoff"]
    warnings = []
    if any(f["availability"] != "supported" for f in history_facts):
        warnings.append("Some historical evidence is limited or unavailable. Treat historical statements as supplied observations unless their scope is verified.")
    if facts["warnings"]:
        warnings.append(f"{len(facts['warnings'])} data-quality notes apply to this report. Review them before making delivery commitments.")
    # Selection cannot alter text, numerical values, scope or mandatory caveats.
    return dict(schema_version=1, facts_fingerprint=digest, mode=mode, candidates=candidates,
                selected=[next(c for c in candidates if c["id"] == id_) for id_ in chosen],
                mandatory_caveats=warnings)
