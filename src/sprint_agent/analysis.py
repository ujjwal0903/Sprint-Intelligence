"""Pure analysis boundary; no I/O, templates, clock, or Jira calls."""
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone

from .history import HistoryUnavailable, check_snapshot_coverage
from .historical_metrics import scrum_history, kanban_history, kanban_cumulative_flow
from .health import assess, lifecycle_evidence
from .metrics import calculate_sprint_metrics
from .kanban_metrics import calculate_kanban_metrics, generate_kanban_insights
from .insights import generate_insights
from .workflow import policy_for

def historical_metrics(history, team: dict, issues: list[dict],
                        warnings: list[str], *, sprint_id: str | None = None,
                        start: date | None = None, end: date | None = None, facts=None, notice=None) -> tuple[dict | None, str | None]:
    if history is None:
        return None, notice or "No lifecycle export supplied. Historical metrics are unavailable; snapshot charts remain available."
    try:
        check_snapshot_coverage(history, issues)
        if team["board_type"] == "scrum":
            metrics = scrum_history(history, sprint_id, team["completed_statuses"], normalize_aliases=policy_for(team).aliases, facts=facts)
            window = next(w for w in history.sprints if w.id == sprint_id)
            state, reasons = history.coverage.for_window(window.start,
                         window.end if window.closed else history.as_of)
            metrics["coverage"] = state
            metrics["coverage_reasons"] = list(reasons)
            metrics["points_evidence_complete"] = history.coverage.points_complete
            windows = {w.id: w for w in history.sprints}
            for row in metrics["velocity"]:
                w = windows[row["id"]]
                row["delivery_coverage"], _ = history.coverage.for_window(w.start, w.end)
            metrics["health_evidence"] = lifecycle_evidence(
                history, metrics["selected"], issues, team["completed_statuses"], normalize_aliases=policy_for(team).aliases)
            if state != "verified":
                warnings.append("Historical figures describe supplied issue histories, not verified board totals: "
                                + " ".join(reasons))
        else:
            if end == date.max:
                raise HistoryUnavailable("The UTC cutoff of this reporting period cannot be represented.")
            metrics = kanban_history(history, start, end, completed_statuses=team["completed_statuses"],
                wip_statuses=team["wip_statuses"], backlog_statuses=team["backlog_statuses"])
            state, reasons = history.coverage.for_window(
                datetime.combine(start, time.min, timezone.utc),
                datetime.combine(end + timedelta(days=1), time.min, timezone.utc))
            metrics["coverage"] = state
            metrics["coverage_reasons"] = list(reasons)
            metrics["daily_flow"], metrics["daily_flow_notice"] = kanban_cumulative_flow(
                history, start, end, completed_statuses=team["completed_statuses"],
                wip_statuses=team["wip_statuses"], backlog_statuses=team["backlog_statuses"])
            if state != "verified":
                warnings.append("Historical flow figures describe supplied issue histories, not verified board totals: "
                                + " ".join(reasons))
        metrics["export_as_of"] = history.as_of.isoformat()
        return metrics, None
    except HistoryUnavailable as error:
        warnings.append(str(error))
        return None, str(error)


@dataclass(frozen=True)
class Analysis:
    metrics: dict
    historical: dict | None
    history_notice: str | None
    health: dict | None
    summary: dict
    warnings: tuple[str, ...]
    facts: dict


def metric_fact(name, value, *, basis, unit="issues", state="supported", denominator=None, reason=None, refs=()):
    """Versioned scalar with explicit scope and zero/unknown distinction."""
    if value is None or denominator == 0 and unit == "percent":
        value, state = None, "unavailable"
        reason = reason or "No usable observation or denominator."
    return dict(name=name, definition_version=1, value=value, unit=unit, basis=basis,
                availability=state, denominator=denominator, reason=reason, evidence_refs=list(refs))


def build_facts(issues, team, source, sprint_id, start, end, metrics, history, notice, health, warnings):
    snapshot_keys = sorted(i["key"] for i in issues)
    facts = []
    for name, value in sorted(metrics.items()):
        if not isinstance(value, (int, float)) or isinstance(value, bool):
            continue
        denominator = metrics.get("total_issue_count")
        unit = "percent" if "percentage" in name else "points" if "story_points" in name and "issues" not in name else "issues"
        basis = "snapshot"
        state = "supported"
        reason = None
        if name == "completed_in_period":
            basis, state, reason = "resolution_date_proxy", "limited", "Not transition-based historical throughput."
        if unit == "points":
            estimate_count = metrics.get("completed_issues_with_story_points" if name.startswith("completed") else "issues_with_story_points")
            denominator = metrics.get("completed_issue_count" if name.startswith("completed") else "total_issue_count")
            if estimate_count is not None and estimate_count < denominator:
                state, reason = "limited", f"Known estimates for {estimate_count} of {denominator} supplied issues."
                if not estimate_count:
                    value = None
        facts.append(metric_fact("snapshot." + name, value, basis=basis, unit=unit, state=state,
                                 denominator=denominator, reason=reason, refs=["snapshot.issue_keys"]))
    if team["board_type"] == "scrum":
        h = history["selected"] if history else {}
        specs = {"planned_issues": "issues", "final_scope": "issues", "delivered_issues": "issues",
                 "planned_delivered": "issues", "added_events": "events", "removed_events": "events",
                 "planned_known_points": "points", "delivered_known_points": "points", "estimate_changes": "events"}
    else:
        h = history or {}
        specs = {"throughput": "issues", "historical_wip": "issues", "median_cycle_days": "days", "p85_cycle_days": "days",
                 "missing_starts": "issues", "unmapped_at_end": "issues"}
    for name, unit in specs.items():
        value = h.get(name)
        state = "supported" if history and history.get("coverage") == "verified" else "limited"
        reason = None if state == "supported" else " ".join(history.get("coverage_reasons", [])) if history else notice
        denom = len(h.get("cycle_times", [])) if name.endswith("cycle_days") else None
        if unit == "points" and history:
            cnt = h["planned_estimated" if name.startswith("planned") else "delivered_estimated"]
            denom = h["planned_issues" if name.startswith("planned") else "delivered_issues"]
            if cnt < denom or not history.get("points_evidence_complete"):
                state, reason = "limited", f"Known point estimates: {cnt} of {denom}; full estimate evidence may be incomplete."
                if not cnt and denom:
                    value = None
        facts.append(metric_fact("history." + name, value, basis="historical_cutoff", unit=unit, state=state,
                                 denominator=denom, reason=reason, refs=["history"] if history else []))
    return dict(schema_version=1, definition_version=1,
                scope=dict(project=team["project_key"], board_type=team["board_type"], source=source,
                           sprint_id=sprint_id,
                           start=start.isoformat() if start else history.get("selected", {}).get("timeline", [{}])[0].get("at") if history else None,
                           end=end.isoformat() if end else history.get("selected", {}).get("cutoff") if history else None,
                           cutoff=(history.get("selected", {}).get("cutoff") or history.get("cutoff")) if history else None,
                           capture_as_of=history.get("export_as_of") if history else None,
                           workflow_policy=policy_for(team).as_dict(), mapping_basis=team.get("workflow_mapping_basis", "configured")),
                snapshot=dict(issue_keys=snapshot_keys, metrics=metrics), history=history,
                metric_facts=facts, health=health, warnings=list(warnings))


def analyze(issues, team, source, *, sprint_id=None, start=None, end=None, history=None,
            history_notice=None, warnings=(), sprint_state=None, period_facts=None):
    """Evaluate one scope and cutoff once; all published views use these results."""
    warnings = list(warnings)
    aliases = policy_for(team).aliases
    done, blocked = team["completed_statuses"], team["blocked_statuses"]
    kanban = team["board_type"] == "kanban"
    if kanban:
        metrics, extra = calculate_kanban_metrics(issues, start, end, completed_statuses=done,
                  wip_statuses=team["wip_statuses"], backlog_statuses=team["backlog_statuses"], blocked_statuses=blocked)
        warnings.extend(extra)
        warnings.append("Status, workload and WIP describe the supplied snapshot irrespective of the date window; period completions use current completed status and a usable resolution date, not complete transition history.")
        if not issues:
            warnings.append("No valid issues were supplied for the selected board.")
    else:
        metrics = calculate_sprint_metrics(issues, done, blocked, normalize_aliases=aliases)
    historical, notice = historical_metrics(history, team, issues, warnings, sprint_id=sprint_id,
             start=start, end=end, facts=period_facts, notice=history_notice)
    if history_notice and history_notice not in warnings:
        warnings.append(history_notice)
    health = None
    if kanban:
        summary = generate_kanban_insights(metrics)
    else:
        if historical is None:
            warnings.append("Historical sprint membership is limited to the supplied issue snapshots; complete Jira sprint-change history was not retrieved.")
        if not issues:
            warnings.append("No valid issues were retrieved for the selected sprint.")
        evidence = historical and historical["health_evidence"]
        if historical and source == "jira" and historical["coverage"] != "verified":
            evidence = None
        health = assess(issues, team, evidence, sprint_state)
        if historical and source == "jira" and historical["coverage"] != "verified":
            health["note"] = "Board-wide delivery health withheld: historical issue population is not verified."
        elif historical and historical["health_evidence"] is None:
            health["note"] = "Snapshot membership or status differs from history. Delivery health withheld."
        summary = generate_insights(metrics, warnings, issues, blocked, normalize_aliases=aliases)
    facts = build_facts(issues, team, source, sprint_id, start, end, metrics, historical, notice, health, warnings)
    return Analysis(metrics, historical, notice, health, summary, tuple(warnings), facts)
