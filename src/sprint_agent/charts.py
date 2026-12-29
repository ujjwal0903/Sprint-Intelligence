"""Interactive, offline Plotly visuals using only calculated or supplied data."""
from collections import Counter, defaultdict
from html import escape
from typing import Any

import plotly.graph_objects as go
from plotly.io import to_html


COLORS = ("#4b72c2", "#2d8a70", "#b97820", "#8b71b5", "#b84646", "#567683")


def _label(value: Any) -> str:
    # Plotly labels allow HTML formatting; treat Jira-provided text as plain data.
    return escape(str(value), quote=True)


def _layout(fig: go.Figure, title: str, x: str = "", y: str = "", height: int = 340) -> go.Figure:
    fig.update_layout(title=title, xaxis_title=x, yaxis_title=y, template="plotly_white",
                      height=height, margin=dict(l=45, r=25, t=65, b=55),
                      font=dict(family="Segoe UI, Arial, sans-serif", color="#192a42"),
                      legend=dict(orientation="h", y=-.23), colorway=list(COLORS),
                      hoverlabel=dict(bgcolor="white"))
    return fig


def snapshot_figures(issues: list[dict]) -> list[go.Figure]:
    if not issues:
        return []
    counts = Counter(i.get("status") or "Unknown" for i in issues)
    ordered = sorted(counts, key=lambda s: (counts[s], str(s).casefold()))
    status = _layout(go.Figure(go.Bar(y=[_label(s) for s in ordered], x=[counts[s] for s in ordered],
                                     orientation="h", marker_color=COLORS[0])),
                     "Snapshot status distribution", x="Issues", height=max(290, min(650, 140 + 32 * len(ordered))))
    assigned: dict[str, Counter] = defaultdict(Counter)
    for issue in issues:
        assigned[str(issue.get("assignee") or "Unassigned")][issue.get("status") or "Unknown"] += 1
    owners = sorted(assigned, key=lambda s: (sum(assigned[s].values()), s.casefold()))
    workload = go.Figure()
    for label in sorted(counts, key=lambda s: str(s).casefold()):
        workload.add_bar(name=_label(label), y=[_label(name) for name in owners],
                         x=[assigned[name][label] for name in owners], orientation="h")
    workload.update_layout(barmode="stack")
    _layout(workload, "Snapshot workload by assignee and status", x="Issues",
            height=max(340, min(900, 160 + 29 * len(owners))))
    return [status, workload]


def scrum_figures(history: dict) -> list[go.Figure]:
    rows = history["velocity"]
    result = []
    if rows:
        use_points = any(row["planned_estimated"] or row["delivered_estimated"] for row in rows)
        names = [_label(row["name"]) for row in rows]
        velocity = go.Figure()
        for prefix, label in (("planned", "Committed at start"), ("delivered", "Delivered by close")):
            if use_points:
                values = [r[f"{prefix}_known_points"] if r[f"{prefix}_estimated"] or not r[f"{prefix}_issues"] else None for r in rows]
                coverage = [f"{r[f'{prefix}_estimated']} / {r[f'{prefix}_issues']} estimated" for r in rows]
            else:
                values = [r[f"{prefix}_issues"] for r in rows]
                coverage = ["Issue count; no estimates available"] * len(rows)
            velocity.add_bar(name=label, x=names, y=values, customdata=coverage,
                             hovertemplate="%{x}<br>%{y}<br>%{customdata}<extra>%{fullData.name}</extra>")
        velocity.update_layout(barmode="group")
        result.append(_layout(velocity, "Closed sprint velocity — known story points" if use_points else
                              "Closed sprint delivery — issue count",
                              y="Known story points" if use_points else "Issues"))
    selected = history["selected"]
    burnup = go.Figure()
    timeline = selected["timeline"]
    for field, label in (("scope", "Total scope"), ("done", "Done within scope")):
        burnup.add_scatter(name=label, x=[r["at"] for r in timeline], y=[r[field] for r in timeline],
                           mode="lines+markers", line_shape="hv")
    result.append(_layout(burnup, "Selected sprint burnup — issue count", x="UTC date", y="Issues"))
    return result


def kanban_figures(history: dict) -> list[go.Figure]:
    weekly = history["weekly"]
    throughput = go.Figure(go.Bar(x=[r["start"] for r in weekly], y=[r["count"] for r in weekly],
                                  customdata=[r["end"] for r in weekly], marker_color=COLORS[1],
                                  hovertemplate="%{x} to %{customdata}<br>%{y} issues<extra></extra>"))
    results = [_layout(throughput, "Weekly throughput — historical completions", x="7-day bucket starts (UTC)", y="Issues")]
    cycles = history["cycle_times"]
    if cycles:
        scatter = go.Figure(go.Scatter(x=[r["finished_at"] for r in cycles], y=[r["days"] for r in cycles],
                                       text=[_label(r["key"]) for r in cycles], mode="markers",
                                       marker=dict(color=COLORS[0], size=10),
                                       hovertemplate="%{text}<br>%{x}<br>%{y:.2f} days<extra></extra>"))
        scatter.add_hline(y=history["median_cycle_days"], line_dash="dash", annotation_text="Median")
        results.append(_layout(scatter, "Cycle time by completion", x="Completion time (UTC)", y="Elapsed calendar days"))
    results.extend(age_figures(history["ages"]))
    if history.get("daily_flow"):
        flow = go.Figure()
        for field, label in (("done", "Done at day end"), ("wip", "WIP at day end"), ("backlog", "Backlog at day end")):
            flow.add_scatter(x=[r["date"] for r in history["daily_flow"]],
                             y=[r[field] for r in history["daily_flow"]],
                             name=label, mode="lines", line_shape="hv", stackgroup="flow")
        results.append(_layout(flow, "Cumulative flow — daily state counts (verified stable scope)",
                               x="UTC day", y="In-scope issues"))
    return results


def age_figures(ages: list[dict]) -> list[go.Figure]:
    results = []
    if ages:
        ordered = list(reversed(ages))
        age = go.Figure(go.Bar(y=[_label(r["key"]) for r in ordered], x=[r["days"] for r in ordered],
                               orientation="h", marker_color=COLORS[2], hovertemplate="%{y}<br>%{x:.2f} days<extra></extra>"))
        results.append(_layout(age, "Work item age — WIP at period end", x="Elapsed calendar days",
                               height=max(300, min(900, 140 + 30 * len(ordered)))))
    return results


def render_figures(figures: list[go.Figure]) -> list[str]:
    """Embed the Plotly JS bundle once per HTML report, with no CDN dependency."""
    return [to_html(fig, full_html=False, include_plotlyjs=(index == 0),
                    config={"responsive": True, "displaylogo": False},
                    default_width="100%")
            for index, fig in enumerate(figures)]

def overview_figures(history: dict) -> list[go.Figure]:
    """Show within-team evidence without putting teams on a shared axis."""
    if history["type"] == "kanban":
        return age_figures(history["ages"])
    rows = history["velocity"]
    if not rows:
        return []
    fig = go.Figure()
    for field, label in (("planned_issues", "Committed"), ("delivered_issues", "Delivered")):
        fig.add_bar(name=label, x=[_label(r["name"]) for r in rows], y=[r[field] for r in rows],
                    customdata=[[r["timeline"][0]["at"][:10], r["cutoff"][:10]] for r in rows],
                    hovertemplate="%{customdata[0]} to %{customdata[1]}<br>%{y} issues<extra>%{fullData.name}</extra>")
    fig.update_yaxes(dtick=1)
    return [_layout(fig, "Closed sprints", y="Issues")]
