"""Reproducible empirical capacity scenarios for completed Scrum iterations."""
from collections import Counter
from datetime import datetime, timedelta, timezone
from math import ceil
from pathlib import Path
from random import Random
from statistics import median

from jinja2 import Environment, FileSystemLoader, StrictUndefined

from .archive import staged_run, save
from .resource_paths import get_resource_root

MIN_HISTORY = 6
MAX_HISTORY = 12
TRIALS = 10_000
SEED = 5103
HORIZON = 6


def _simulate(values):
    """Use exact empirical counts at horizon one and paired cumulative draws thereafter."""
    rng = Random(SEED)
    totals = [0] * TRIALS
    results = []
    for horizon in range(1, HORIZON + 1):
        for i in range(TRIALS):
            totals[i] = round(totals[i] + rng.choice(values), 9)
        ordered = sorted(values if horizon == 1 else totals)
        n = len(ordered)
        # Largest observed target with at least the selected fraction reaching it.
        limits = {str(p): ordered[n - ceil(n * p / 100)] for p in (50, 70, 85, 95)}
        results.append(dict(sprints=horizon, samples=n, limits=limits,
                            low=ordered[ceil(n * .1)-1], high=ordered[ceil(n * .9)-1],
                            counts=sorted(Counter(ordered).items())))
    return results


def forecast(rows, *, synthetic=False):
    """Rows must come from comparison_rows, with actual end timestamps in UTC."""
    recent = sorted(rows, key=lambda r: datetime.fromisoformat(r["end"]))[-MAX_HISTORY:]
    reasons = []
    if len(recent) < MIN_HISTORY:
        reasons.append(f"Need at least {MIN_HISTORY} closed sprints. Found {len(recent)}.")
    uncertain = [r for r in recent if r.get("delivery_coverage") != "verified"]
    if uncertain and not synthetic:
        reasons.append("Historical delivery coverage is not verified for: " +
                       ", ".join(r["name"] for r in uncertain) + ".")
        reasons.extend(dict.fromkeys(reason for r in uncertain for reason in r.get("coverage_reasons", [])))
    durations = [r["duration"] / 24 for r in recent]
    if any(d < 5 or d > 31 for d in durations):
        reasons.append("Each sprint must last 5 to 31 calendar days.")
    if durations and any(abs(d - median(durations)) > median(durations) * .25 for d in durations):
        reasons.append("Sprint durations vary by more than 25% from the median.")
    if any(datetime.fromisoformat(a["end"]) > datetime.fromisoformat(b["start"])
           for a, b in zip(recent, recent[1:])):
        reasons.append("Overlapping sprints would mix concurrent delivery streams.")
    if any("[si-test]" in r["name"].casefold() for r in recent):
        reasons.append("The selected history contains SI-TEST sprints.")
    if recent and not any(r["delivered"] for r in recent):
        reasons.append("No delivered issues were observed.")
    result = dict(ready=not reasons, reasons=reasons, history=recent, models={},
                  seed=SEED, trials=TRIALS, minimum=MIN_HISTORY, maximum=MAX_HISTORY)
    if reasons:
        return result
    result["models"]["issues"] = _simulate([r["delivered"] for r in recent])
    if all(r["delivered_estimated"] == r["delivered"] and r["points"] is not None
           and (synthetic or r.get("points_supported") is True) for r in recent):
        if any(r["points"] > 0 for r in recent):
            result["models"]["points"] = _simulate([r["points"] for r in recent])
        else:
            result["points_notice"] = "No positive point totals were observed."
    else:
        result["points_notice"] = "Point forecasts require verified estimate evidence and estimates on every delivered issue."
    return result


def write_forecast(folder: Path, project, rows, as_of, *, demo=False, charts=True):
    data = dict(schema_version=1, definition_version=1, project=project, as_of=as_of, demo=demo, **forecast(rows, synthetic=demo))
    root = get_resource_root(__file__, Path(__file__).resolve().parents[2])
    env = Environment(loader=FileSystemLoader(root / "templates"), autoescape=True, undefined=StrictUndefined)
    html = env.get_template("forecast.html").render(
        data=data, comparison=(folder / "comparison.html").exists(), charts=charts)
    save(folder / "forecast.json", data)
    target = folder / "forecast.html"
    with target.open("x", encoding="utf-8") as stream:
        stream.write(html)
    return target


def forecast_demo(root, charts=True):
    """A standalone scenario that never enters project history or live metrics."""

    start = datetime(2026, 1, 5, tzinfo=timezone.utc)
    rows = []
    for i, (issues, points) in enumerate([(6, 18), (9, 25), (8, 21), (7, 19), (10, 28),
                                           (5, 14), (8, 23), (9, 24), (7, 20), (8, 22)], 1):
        end = start + timedelta(days=14)
        rows.append(dict(name=f"Demo sprint {i}", start=start.isoformat(), end=end.isoformat(),
                         duration=336, delivered=issues, points=points, delivered_estimated=issues))
        start = end
    with staged_run(root) as (folder, target):
        save(folder / "request.json", dict(source="sample", forecast_demo=True))
        result = write_forecast(folder, "Synthetic demo", rows, start.isoformat(), demo=True, charts=charts)
    return target / result.name
