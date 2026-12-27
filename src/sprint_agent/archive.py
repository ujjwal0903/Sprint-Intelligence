"""Private run storage and offline report catalogue."""
from datetime import datetime, timezone
from html import escape, unescape
import json
import os
from pathlib import Path
import re
from urllib.parse import quote
from uuid import uuid4


def new_run(root: Path) -> Path:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
    folder = root / "data/private/runs" / (stamp + "-" + uuid4().hex[:8])
    folder.mkdir(parents=True, exist_ok=False)
    return folder


def save(path, value):
    with path.open("x", encoding="utf-8") as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2, allow_nan=False)


def catalogue(root: Path) -> Path:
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
    for label, folder in groups:
        cards = []
        for path in sorted(folder.rglob("*.html"), reverse=True):
            parts = path.relative_to(folder).parts
            if (path == index or not path.resolve().is_relative_to(folder.resolve())
                    or (folder == private and parts[0] == "runs")
                    or (folder == out and parts[0].startswith("test-"))):
                continue
            with path.open(encoding="utf-8", errors="replace") as stream:
                title = re.search(r"<title>(.*?)</title>", stream.read(4096), re.I | re.S)
            name = unescape(title[1]).split(" — ")[-1] if title else path.stem
            href = quote(Path(os.path.relpath(path, out)).as_posix())
            detail = escape(" / ".join(parts))
            if folder == private / "runs" and re.fullmatch(r"\d{8}T\d{6}\.\d{6}Z-[a-f0-9]{8}", parts[0]):
                stamp = datetime.strptime(parts[0][:15], "%Y%m%dT%H%M%S")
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
            match = re.fullmatch(r"(active|closed|future)-(\d+)\.html", path.name)
            if match and folder == private / "runs" and (path.parent / "evidence.json").is_file():
                state, sid = match.groups()
                if sid in seen:
                    target = previous
                seen.add(sid)
                detail = f"{state.title()} · Sprint ID {sid}<br>" + detail.split("<br>")[0]
            target.append(f'<a href="{href}"><small>{detail}</small><strong>{escape(name)}</strong>'
                          '<span>Open report &#8599;</span></a>')
        if cards:
            count += len(cards)
            sections.append(f'<section><h2>{label} · {len(cards)}</h2><div>{"".join(cards)}</div></section>')
    if previous:
        sections.append(f'<section><details><summary>Older sprint versions ({len(previous)})</summary>'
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
</style><header><article><b>SPRINT INTELLIGENCE &nbsp; / &nbsp; LOCAL ARCHIVE</b>
<h1>Report library</h1>""" + str(count) + """ reports · Run timestamps in UTC</article></header>
<main><input type="search" aria-label="Filter reports" placeholder="Search by sprint, run date or filename">
<p hidden>No matching reports</p>""" + "".join(sections) + """
</main><script>
document.querySelector('input').oninput=function(){
 const q=this.value.toLowerCase().trim();
 document.querySelectorAll('a').forEach(a=>a.hidden=!a.textContent.toLowerCase().includes(q));
 document.querySelectorAll('section').forEach(s=>s.hidden=!s.querySelector('a:not([hidden])'));
 document.querySelectorAll('details').forEach(d=>d.open=!!q);
 document.querySelector('p').hidden=!!document.querySelector('a:not([hidden])');
};
</script></html>"""
    tmp = out / (uuid4().hex + ".tmp")
    tmp.write_text(page, encoding="utf-8")
    tmp.replace(index)
    return index
