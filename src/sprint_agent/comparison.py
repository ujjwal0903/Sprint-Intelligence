"""Closed-sprint comparisons from a single validated history export."""
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined

from .archive import save
from .forecast import write_forecast
from .common_metrics import status_keys
from .historical_metrics import SprintFacts
from .history import ProjectHistory
from .workflow import history_aliases
from .resource_paths import get_resource_root


def percent(num, denom):
    return 100 * num / denom if denom else None


def comparison_rows(history: ProjectHistory, completed_statuses, *, normalize_aliases=None, facts=None):
    if history.board_type != "scrum":
        raise ValueError("Sprint comparisons require Scrum history")
    windows = sorted((s for s in history.sprints if s.closed), key=lambda s: (s.end, int(s.id)))
    normalize_aliases = history_aliases(history, normalize_aliases)
    facts = facts or SprintFacts(history, completed_statuses, normalize_aliases=normalize_aliases)
    if facts.history != history or facts.aliases != normalize_aliases or facts.done != status_keys(completed_statuses, normalize_aliases=normalize_aliases):
        raise ValueError("Sprint facts scope or workflow policy mismatch")
    rows = []
    for window in windows:
        r = facts.row(window)
        prior = next((row for row in reversed(rows) if row["end"] <= window.start), None)
        carry = (sorted(set(prior["unfinished_keys"]).intersection(r["planned_keys"]))
                 if prior else None)
        planned, scope = r["planned_issues"], r["final_scope"]
        delivered = r["delivered_issues"]
        coverage, coverage_reasons = history.coverage.for_window(window.start, window.end)
        rows.append(dict(
            id=window.id, name=window.name, start=window.start, end=window.end,
            delivery_coverage=coverage, coverage_reasons=list(coverage_reasons),
            points_supported=coverage == "verified" and history.coverage.points_complete,
            duration=(window.end-window.start).total_seconds()/3600,
            planned=planned, scope=scope, delivered=delivered,
            planned_done=r["planned_delivered"], commitment=percent(r["planned_delivered"], planned),
            done_rate=percent(scope-len(r["unfinished_keys"]), scope),
            planned_points=r["planned_known_points"] if r["planned_estimated"] or not planned else None,
            points=r["delivered_known_points"] if r["delivered_estimated"] or not delivered else None,
            point_coverage=percent(r["delivered_estimated"], delivered),
            coverage=percent(r["final_estimated"], scope),
            added=r["added_events"], removed=r["removed_events"], scope_change=scope-planned,
            growth=percent(scope-planned, planned), changes=r["estimate_changes"],
            carry=len(carry) if carry is not None else None, prior=prior["name"] if prior else None,
            carry_keys=carry, delivered_keys=sorted(r["delivered_keys"]),
            unfinished_keys=sorted(r["unfinished_keys"]), unfinished=len(r["unfinished_keys"]),
            planned_estimated=r["planned_estimated"], delivered_estimated=r["delivered_estimated"],
            final_estimated=r["final_estimated"],
        ))
    return [{**row, "start": row["start"].isoformat(), "end": row["end"].isoformat()} for row in rows]


def write_comparison(folder: Path, history: ProjectHistory, completed_statuses, charts=True, *, board=False, normalize_aliases=None, facts=None):
    rows = comparison_rows(history, completed_statuses, normalize_aliases=normalize_aliases, facts=facts)
    if len(rows) < 2:
        if board:
            write_forecast(folder, history.project_key, rows, history.as_of.isoformat(), charts=charts)
        return None
    for row in rows:
        report = folder / f"closed-{row['id']}.html"
        row["report"] = report.name if report.is_file() else None
    data = dict(schema_version=1, definition_version=1, project=history.project_key, as_of=history.as_of.isoformat(), rows=rows,
                limited=any(row["delivery_coverage"] != "verified" for row in rows))
    root = get_resource_root(__file__, Path(__file__).resolve().parents[2])
    env = Environment(loader=FileSystemLoader(root / "templates"), autoescape=True, undefined=StrictUndefined)
    html = env.get_template("comparison.html").render(data=data, charts=charts)
    save(folder / "comparison.json", data)
    target = folder / "comparison.html"
    with target.open("x", encoding="utf-8") as stream:
        stream.write(html)
    write_forecast(folder, history.project_key, rows, history.as_of.isoformat(), charts=charts)
    return target
