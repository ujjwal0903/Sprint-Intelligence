from copy import deepcopy
import json

import pytest

from sprint_agent.cli import main, run_report
from sprint_agent.narrative import build_narrative


def test_default_and_selected_citations_are_immutable(tmp_path):
    run = run_report(project="ORB", sprint="1403", output_path=tmp_path / "scrum.html", include_charts=False)
    narrative = run.narrative
    assert narrative["mode"] == "deterministic"
    assert narrative["selected"] and narrative["mandatory_caveats"]
    facts = {f["name"]: f for f in run.facts["metric_facts"]}
    for c in narrative["candidates"]:
        assert c["evidence_refs"] and all(facts[r]["value"] is not None for r in c["evidence_refs"])
    chosen = narrative["candidates"][-1]
    plan = dict(schema_version=1, facts_fingerprint=narrative["facts_fingerprint"], selected_ids=[chosen["id"]])
    result = build_narrative(run.facts, plan)
    assert result["selected"] == [chosen]
    assert result["mandatory_caveats"] == narrative["mandatory_caveats"]
    assert "Leadership decisions" in (tmp_path / "scrum.html").read_text()


@pytest.mark.parametrize("mutation", [
    lambda p: p.update(facts_fingerprint="stale"),
    lambda p: p.update(selected_ids=["invented"]),
    lambda p: p.update(selected_ids=p["selected_ids"] * 2),
    lambda p: p.update(selected_ids=[]),
    lambda p: p.update(prose="All work delivered!"),
])
def test_invalid_plan_cannot_invent_or_suppress_facts(tmp_path, mutation):
    run = run_report(project="ORB", sprint="1403", output_path=tmp_path / "scrum.html", include_charts=False)
    n = run.narrative
    plan = dict(schema_version=1, facts_fingerprint=n["facts_fingerprint"], selected_ids=[n["candidates"][0]["id"]])
    mutation(plan)
    with pytest.raises(ValueError):
        build_narrative(run.facts, plan)


def test_cli_selection_and_stale_plan_rejected_atomically(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    args = ["--project", "FLOW", "--from", "2026-12-01", "--to", "2026-12-14", "--no-charts"]
    assert main(args) == 0
    archive = tmp_path / "data/private/runs"
    first, = archive.iterdir()
    narrative = json.loads((first / "narrative.json").read_text())
    assert any(c["id"] == "wip_cutoff" and "5" in c["observation"] and "4" in c["observation"] for c in narrative["candidates"])
    plan = dict(schema_version=1, facts_fingerprint=narrative["facts_fingerprint"], selected_ids=["wip_cutoff"])
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(plan))
    assert main(args + ["--narrative-plan", str(path)]) == 0
    second, = set(archive.iterdir()) - {first}
    assert "Externally selected priorities" in (second / "report.html").read_text()
    assert json.loads((second / "narrative.json").read_text())["selected"][0]["id"] == "wip_cutoff"
    plan["facts_fingerprint"] = "changed"
    path.write_text(json.dumps(plan))
    assert main(args + ["--narrative-plan", str(path)]) == 2
    assert set(archive.iterdir()) == {first, second}
