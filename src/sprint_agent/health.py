"""Explainable Scrum signals. No wall clock, forecasts or external calls."""
from collections import defaultdict
from datetime import timedelta

from .common_metrics import status_keys
from .data_processor import status_key
from .workflow import policy_for
from .history import ProjectHistory, is_done


def lifecycle_evidence(history: ProjectHistory, row, issues, completed, *, normalize_aliases=True):
    """Only combine lifecycle and snapshot observations for the same membership and status."""
    window = next(w for w in history.sprints if w.id == row["id"])
    cutoff = window.end if window.closed else history.as_of
    states = {}
    reopened, repeated, ages = [], [], {}
    done = status_keys(completed, normalize_aliases=normalize_aliases)
    prior = [w for w in history.sprints if w.closed and w.end <= window.start
             and (history.coverage.state != "verified" or
                  history.coverage.for_window(w.start, w.end)[0] == "verified")]
    for issue in history.issues:
        final = issue.at(cutoff)
        if final is None or window.id not in final.sprint_ids:
            continue
        key = issue.key
        states[key] = status_key(final.status, normalize_aliases=normalize_aliases)
        if states[key] in done:
            continue
        unfinished = 0
        for previous in prior:
            state = issue.at(previous.end)
            if state and previous.id in state.sprint_ids and not is_done(state, done, aliases=normalize_aliases):
                unfinished += 1
        if unfinished >= 2:
            repeated.append(key)

        # Count only the current uninterrupted spell in this sprint and status.
        since = window.start
        before = issue.at(window.start)
        was_reopened = False
        for at, after in issue.entries:
            if at > cutoff:
                break
            if at <= window.start:
                continue
            if window.id in after.sprint_ids:
                if before is None or window.id not in before.sprint_ids or status_key(before.status, normalize_aliases=normalize_aliases) != status_key(after.status, normalize_aliases=normalize_aliases):
                    since = at
                if (before and window.id in before.sprint_ids and is_done(before, done, aliases=normalize_aliases)
                        and not is_done(after, done, aliases=normalize_aliases)):
                    was_reopened = True
            before = after
        if was_reopened:
            reopened.append(key)
        ages[key] = (cutoff - since) // timedelta(hours=1)

    if states != {i["key"]: status_key(i["status"], normalize_aliases=normalize_aliases) for i in issues}:
        return None
    return dict(closed=window.closed, cutoff=cutoff.isoformat(), end=window.end.isoformat(),
                elapsed=None if window.closed else 100 * (cutoff-window.start) / (window.end-window.start),
                overdue=not window.closed and cutoff > window.end,
                planned=row["planned_issues"], added=row["added_events"], removed=row["removed_events"],
                ages=ages, reopened=reopened, repeated=repeated)


def assess(issues, team, evidence=None, sprint_state=None):
    """Classify active delivery only when the sprint window and snapshot agree."""
    workflow = policy_for(team)
    normalize_aliases = workflow.aliases
    done = workflow.keys(team["completed_statuses"])
    blocked = workflow.keys(team["blocked_statuses"])
    planning = sprint_state == "future"
    closed = bool(evidence and evidence["closed"])
    active = bool(evidence and not closed and not planning)
    remaining = [i for i in issues if status_key(i["status"], normalize_aliases=normalize_aliases) not in done]
    n = len(issues)
    finished = n - len(remaining)
    completion = 100 * finished / n if n else None
    missing = [i["key"] for i in issues if i.get("story_points") is None]
    flags = []

    def flag(title, detail, action, keys=(), urgent=False):
        flags.append(dict(title=title, detail=detail, action=action, keys=sorted(keys), urgent=urgent))

    facts = []
    if n:
        facts.append(("Estimate coverage", f"{n-len(missing)} of {n}"))
        if not planning:
            facts.append(("Issues done", f"{finished} of {n}"))
    if active:
        elapsed = evidence["elapsed"]
        facts.append(("Planned time elapsed", f"{elapsed:.1f}%"))
        if remaining and evidence["overdue"]:
            flag("Past planned end", f"{len(remaining)} open at the export cutoff.",
                 "Confirm the sprint status and decide what to carry forward.", urgent=True)
        elif remaining and elapsed - completion >= 20:
            flag("Delivery pace", f"{completion:.1f}% complete against {elapsed:.1f}% of planned time.",
                 "Review remaining scope against available time.", urgent=True)
    if evidence:
        planned = evidence["planned"]
        delta = n - planned
        facts.append(("Net scope", f"{delta/planned:+.1%}" if planned else f"+{n} from zero"))
        if planned and evidence["added"] / planned >= 0.2:
            flag("Scope churn", f"{evidence['added']} additions and {evidence['removed']} removals against "
                 f"{planned} starting issues. Counts include repeat events.",
                 "Check which additions displaced planned work.")
        elif not planned and n:
            flag("No starting scope", f"All {n} issues entered after the start.",
                 "Check when planning finished before interpreting commitment.")
        for field, title, action in [
            ("reopened", "Reopened work", "Confirm acceptance criteria and remaining fixes."),
            ("repeated", "Repeated carryover", "Split persistent work or address dependencies.")]:
            keys = evidence[field]
            if keys:
                detail = ("Reopened in scope and still unfinished." if field == "reopened"
                          else "Unfinished at two or more earlier sprint closes and still open.")
                flag(title, detail, action, keys)

    blocked_keys = [i["key"] for i in remaining if status_key(i["status"], normalize_aliases=normalize_aliases) in blocked]
    if blocked_keys:
        flag("Blocked work", f"{len(blocked_keys)} unresolved blockers.",
             "Identify a dependency owner and next unblock step.", blocked_keys)
    if evidence:
        for statuses, title, action in [
            (blocked, "Blocked for at least 48 hours", "Escalate the dependency."),
            ({"in review", "code review", "review"}, "Review waiting at least 48 hours", "Assign a reviewer.")]:
            keys = [i["key"] for i in remaining if status_key(i["status"], normalize_aliases=normalize_aliases) in statuses
                    and evidence["ages"][i["key"]] >= 48]
            if keys:
                flag(title, "Continuous time in this status and sprint.", action, keys, urgent=True)
    if not closed:
        unowned = [i["key"] for i in remaining if not i.get("assignee")
                   and (i.get("priority") or "").casefold() in {"high", "highest", "critical", "blocker"}]
        if unowned:
            flag("Priority work without an owner", "High-priority issues lack an assignee in the snapshot.",
                 "Confirm ownership before allocating more work.", unowned)
        owners = defaultdict(list)
        for issue in remaining:
            if issue.get("assignee"):
                owners[issue["assignee"]].append(issue["key"])
        for owner, keys in owners.items():
            if len(remaining) >= 4 and len(keys) > len(remaining)/2:
                flag("Concentrated workload", f"{owner} owns {len(keys)} of {len(remaining)} open issues.",
                     "Check availability. Issue counts do not measure effort.", keys)
    if missing:
        flag("Missing estimates", f"{len(missing)} issues excluded from known point totals.",
             "Review estimate coverage before using point totals.", missing)

    flags.sort(key=lambda f: not f["urgent"])
    level, label = "neutral", "Insufficient data"
    if n and planning:
        label = "Planning review"
    elif n and closed:
        label = "Closed · retrospective"
    elif n and active:
        if any(f["urgent"] for f in flags):
            level, label = "risk", "At risk"
        elif flags:
            level, label = "watch", "Needs attention"
        else:
            level, label = "clear", "No flags detected"
    note = "Snapshot only. Timing and delivery health require matching sprint history."
    if planning:
        note = "Planning snapshot. Delivery has not started."
    elif evidence:
        note = ("Observations at close" if closed else "Active sprint at export") + " · " + evidence["cutoff"]
    return dict(label=label, level=level, facts=facts, flags=flags, note=note)
