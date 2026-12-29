"""Private run storage and offline report catalogue."""
from datetime import datetime, timezone
from contextlib import contextmanager
from hashlib import sha256
import shutil
from html import escape, unescape
import json
import os
from pathlib import Path
import re
from urllib.parse import quote
from uuid import uuid4
from functools import lru_cache

from .workflow import policy_for


def _board_preview(folder, sid, state, read):
    """Use the archived snapshot for this sprint, including its close-time status."""
    try:
        rows = [r for r in read(folder / "issues.json") if str(r["sprint_id"]) == sid]
        if not rows:
            return ""
        team = read(folder / "teams.json")["teams"][0]
        policy = policy_for(team)
        done = policy.keys(team["completed_statuses"])
        estimates = [float(r["story_points"]) for r in rows if r.get("story_points") is not None]
        planning = state == "future"
        n = len(rows)
        value = len(estimates) if planning else sum(policy.key(r["status"]) in done for r in rows)
        label = "estimated" if planning else "completed"
        points = (f"{sum(estimates):g} known points · {n-len(estimates)} unestimated"
                  if estimates else "No story point estimates")
        return (f'<span class="metric"><em>{value} / {n}</em> issues {label}</span>'
                f'<progress aria-label="Issues {label}" value="{value}" max="{n}"></progress>'
                f'<small>{points}</small>')
    except (OSError, ValueError, KeyError, IndexError, TypeError):
        return ""


def new_run(root: Path) -> Path:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
    folder = root / "data/private/runs" / (stamp + "-" + uuid4().hex[:8])
    folder.mkdir(parents=True, exist_ok=False)
    return folder



def _run_manifest(folder):
    """Inventory a fully rendered private run before atomic publication."""
    reports, inputs, facts, artifacts = [], {}, [], {}
    for path in sorted(folder.iterdir()):
        if path.is_symlink() or not path.is_file():
            raise ValueError("Run contains an unexpected path")
        digest = sha256(path.read_bytes()).hexdigest()
        if path.suffix == ".html":
            with path.open(encoding="utf-8", errors="strict") as stream:
                title = re.search(r"<title>(.*?)</title>", stream.read(4096), re.I | re.S)
            if title is None:
                raise ValueError(f"Missing report title: {path.name}")
            reports.append(dict(path=path.name, title=unescape(title[1]), sha256=digest))
        elif path.name.startswith("facts") and path.suffix == ".json":
            value = json.loads(path.read_text(encoding="utf-8"))
            if value.get("schema_version") != 1 or not isinstance(value.get("metric_facts"), list):
                raise ValueError("Invalid analysis facts")
            associated = "report.html" if path.name == "facts.json" else path.stem.removeprefix("facts-") + ".html"
            if not (folder / associated).is_file():
                raise ValueError("Analysis facts have no associated report")
            facts.append(dict(path=path.name, report=associated, scope=value["scope"], sha256=digest))
        elif path.name in {"issues.json", "teams.json", "history.json", "evidence.json", "request.json", "batch.json", "narrative-plan.json"} or path.name.startswith("input-"):
            inputs[path.name] = digest
        elif path.suffix == ".json":
            artifacts[path.name] = digest
    if not reports:
        raise ValueError("No report was rendered")
    # JSON reports and facts are public-facing within this private archive only.
    return dict(schema_version=1, analysis_definition_version=1, reports=reports,
                facts=facts, input_fingerprints=inputs, artifact_fingerprints=artifacts)


@contextmanager
def staged_run(root: Path):
    """Write outside catalogue discovery; publish by same-filesystem rename."""
    private = root / "data/private"
    runs = private / "runs"
    staging = private / ".staging"
    runs.mkdir(parents=True, exist_ok=True)
    staging.mkdir(exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ") + "-" + uuid4().hex[:8]
    stage, target = staging / stamp, runs / stamp
    stage.mkdir()
    try:
        yield stage, target
        save(stage / "run.json", _run_manifest(stage))
        if target.exists():
            raise ValueError("Run already exists")
        stage.rename(target)
    finally:
        if stage.exists():
            shutil.rmtree(stage)

def save(path, value):
    with path.open("x", encoding="utf-8") as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2, allow_nan=False)


def catalogue(root: Path) -> Path:
    @lru_cache(maxsize=16)
    def read(path):
        return json.loads(path.read_text(encoding="utf-8"))

    root = root.resolve()
    out = root / "output"
    out.mkdir(exist_ok=True)
    index = out / "index.html"
    marker = "<!doctype html><!-- Sprint Intelligence library -->"
    if index.exists():
        with index.open(encoding="utf-8") as stream:
            if not stream.readline().startswith(marker):
                raise ValueError("Existing output/index.html is not a generated library")
    sections = []
    count = 0
    private = root / "data/private"
    groups = [("Sprint reports", private / "runs"), ("Earlier Jira reports", private),
              ("Previous outputs", out)]
    seen = set()
    previous = []
    comparisons = []
    projects = set()
    for label, folder in groups:
        cards = []
        for path in sorted(folder.rglob("*.html"), reverse=True):
            parts = path.relative_to(folder).parts
            if (path == index or not path.resolve().is_relative_to(folder.resolve())
                    or (folder == private and parts[0] in {"runs", ".staging"})
                    or (folder == out and parts[0].startswith("test-"))):
                continue
            title = None
            manifest = path.parent / "run.json"
            if folder == private / "runs" and manifest.is_file():
                try:
                    data = read(manifest)
                    if data["schema_version"] != 1:
                        continue
                    title = next((r["title"] for r in data["reports"] if r["path"] == path.name), None)
                    if title is None:
                        continue  # New runs expose only indexed reports.
                except (OSError, ValueError, TypeError, KeyError):
                    continue
            else:
                with path.open(encoding="utf-8", errors="replace") as stream:
                    match_title = re.search(r"<title>(.*?)</title>", stream.read(4096), re.I | re.S)
                title = unescape(match_title[1]) if match_title else None
            name = title.split(" — ")[-1] if title else path.stem
            href = quote(Path(os.path.relpath(path, out)).as_posix())
            detail = escape(" / ".join(parts))
            stamp = None
            if folder == private / "runs" and re.fullmatch(r"\d{8}T\d{6}\.\d{6}Z-[a-f0-9]{8}", parts[0]):
                try:
                    stamp = datetime.strptime(parts[0][:15], "%Y%m%dT%H%M%S")
                except ValueError:
                    pass
            if stamp:
                origin = "Jira" if (path.parent / "evidence.json").exists() else "Report"
                request = path.parent / "request.json"
                if request.is_file():
                    try:
                        source = json.loads(request.read_text(encoding="utf-8"))["source"]
                        origin = "Sample" if source == "sample" else "Jira"
                    except (ValueError, KeyError, TypeError):
                        pass  # A damaged manifest must not hide a readable report.
                detail = f"{origin} · {stamp:%Y-%m-%d %H:%M:%S} UTC<br>{escape(path.name)} · {parts[0][-8:]}"
            target = cards
            if path.name in {"comparison.html", "forecast.html", "portfolio.html"} and folder == private / "runs" and stamp:
                group = (origin, name)
                target = previous if group in projects else comparisons
                projects.add(group)
            preview = ""
            if path.name == "forecast.html":
                try:
                    model = read(path.with_suffix(".json"))
                    status = "Planner available" if model["ready"] else "Forecast withheld"
                    preview = f'<span>{status} · {len(model["history"])} sprints</span>'
                except (OSError, ValueError, KeyError, TypeError):
                    pass
            state = "other"
            match = re.fullmatch(r"(active|closed|future)-(\d+)\.html", path.name)
            if match and folder == private / "runs" and (path.parent / "evidence.json").is_file():
                state, sid = match.groups()
                if sid in seen:
                    target = previous
                seen.add(sid)
                badge = "Planning" if state == "future" else state.title()
                detail = f'<b>{badge}</b> &nbsp; Sprint ID {sid}'
                preview = _board_preview(path.parent, sid, state, read)
                if state == "active":
                    try:
                        health = read(path.parent / f"health-{sid}.json")
                        preview += f'<span class="rating">{escape(str(health["label"]))} · {len(health["flags"])} signals</span>'
                    except (OSError, ValueError, KeyError, TypeError):
                        pass  # Earlier archives predate health assessments.
                if stamp:
                    preview += f'<small>Run · {stamp:%d %b %Y, %H:%M:%S} UTC</small>'
            target.append(f'<a class="{state}" href="{href}">'
                          f'<small>{detail}</small><strong>{escape(name)}</strong>{preview}'
                          '<span class="open">Open report &#8599;</span></a>')
        if cards:
            count += len(cards)
            sections.append(f'<section><h2>{label} · {len(cards)}</h2><div>{"".join(cards)}</div></section>')
    if comparisons:
        sections.insert(0, f'<section><h2>Trends and comparisons · Capacity planning</h2><div>{"".join(comparisons)}</div></section>')
        count += len(comparisons)
    if previous:
        sections.append(f'<section><details><summary>Older report versions ({len(previous)})</summary>'
                        f'<div>{"".join(previous)}</div></details></section>')
    links = []
    if (root / "dist/index.html").is_file():
        links.append('<a href="../dist/index.html">Synthetic portfolio demo ↗</a>')
    for backup in sorted(private.glob("superseded-*.zip")):
        links.append(f'<a download href="../data/private/{quote(backup.name)}">'
                     f'Archived HTML · {escape(backup.name)}</a>')
    if links:
        sections.append(f'<section><h2>Other resources</h2><div>{"".join(links)}</div></section>')
    page = marker + """
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Sprint Intelligence | Report library</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f3f6fa;color:#112c43;font:16px system-ui}
header{background:#102c44;color:white}main,article{max-width:1170px;margin:auto;padding:32px 5%}
h1{font-size:clamp(30px,5vw,48px);margin:12px 0}h2{font-size:19px;margin:24px 0 14px}
b{color:#69e2cb;letter-spacing:2px;font-size:12px}input{font:inherit;padding:14px;border:1px solid #bacad4;
border-radius:9px;width:100%}div{display:grid;gap:16px;grid-template-columns:repeat(auto-fit,minmax(min(280px,100%),1fr))}
a{display:grid;gap:14px;background:white;padding:20px;border-radius:12px;border:1px solid #dae3ec;
text-decoration:none;color:inherit}a:hover,a:focus{border-color:#05786e;box-shadow:0 5px 18px #13425012}
small{color:#506980;overflow-wrap:anywhere;font:12px monospace}strong{font-size:19px}span{color:#00756c;font-weight:600}
[hidden]{display:none}
summary{cursor:pointer;padding:20px 0;font-weight:600}
header{background:radial-gradient(ellipse at 95% 0,#17545c,transparent 65%),#10253d}
main,article{max-width:1260px;padding:32px clamp(18px,4vw,56px)}
main{padding-top:22px}h1{letter-spacing:-.045em}
div{grid-template-columns:repeat(auto-fill,minmax(min(320px,100%),1fr))}
a{--accent:#087767;--tint:#ddf6ed;box-shadow:0 3px 8px #142f4406;align-content:start;transition:box-shadow .16s}
.active{--accent:#2257aa;--tint:#e7efff;order:-2}.closed{order:-1}
.future{--accent:#6742a0;--tint:#f0ebfc}
small{font:13px system-ui}small b{display:inline-block;border-radius:6px;background:var(--tint);
color:var(--accent);padding:4px 9px;text-transform:uppercase;font-size:11px;letter-spacing:.06em}
strong{letter-spacing:-.025em;overflow-wrap:anywhere;font-size:21px}
.metric{font-size:14px;color:#455f72;font-weight:400}
em{font:700 24px system-ui;color:#102c44;font-variant-numeric:tabular-nums}
progress{width:100%;height:8px;accent-color:var(--accent);border:0;border-radius:8px;overflow:hidden;background:#e8eef4}
progress::-webkit-progress-bar{background:#e8eef4}progress::-webkit-progress-value{background:var(--accent)}
.open{border-top:1px solid #e2eaf0;padding-top:14px;font-size:14px;color:var(--accent)}
.rating{font-size:14px;color:#284967}
section:last-child div:has(a[download]){grid-template-columns:repeat(auto-fit,minmax(min(300px,100%),1fr))}
</style><header><article><b>SPRINT INTELLIGENCE &nbsp; / &nbsp; LOCAL ARCHIVE</b>
<h1>Report library</h1>""" + str(count) + """ reports · Run timestamps in UTC</article></header>
<main><input type="search" aria-label="Filter reports" placeholder="Search by sprint, run date or filename">
<p hidden>No matching reports</p>""" + "".join(sections) + """
</main><script>
document.querySelector('input').oninput=function(){
 const q=this.value.toLowerCase().trim();
 document.querySelectorAll('a').forEach(a=>a.hidden=!(a.textContent+' '+a.getAttribute('href')).toLowerCase().includes(q));
 document.querySelectorAll('section').forEach(s=>s.hidden=!s.querySelector('a:not([hidden])'));
 document.querySelectorAll('details').forEach(d=>d.open=!!q);
 document.querySelector('p').hidden=!!document.querySelector('a:not([hidden])');
};
</script></html>"""
    tmp = out / (uuid4().hex + ".tmp")
    tmp.write_text(page, encoding="utf-8")
    tmp.replace(index)
    return index
