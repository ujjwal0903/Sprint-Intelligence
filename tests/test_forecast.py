from datetime import datetime, timedelta, timezone
import json

import pytest

from sprint_agent.cli import main
from sprint_agent.forecast import forecast, write_forecast


def history(values=(1, 2, 3, 4, 5, 6)):
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    rows = []
    for i, count in enumerate(values):
        end = start + timedelta(days=14)
        rows.append(dict(name=f"Sprint {i}", start=start.isoformat(), end=end.isoformat(),
                         duration=336, delivery_coverage="verified", points_supported=True, delivered=count, points=2*count, delivered_estimated=count))
        start = end
    return rows


def test_minimum_window_and_small_sample_limit():
    rows = history()
    assert not forecast(rows[:5])["models"]
    model = forecast(rows)["models"]["issues"][0]
    assert model["samples"] == 6
    assert model["limits"] == {"50": 4, "70": 2, "85": 1, "95": 1}
    assert (model["low"], model["high"]) == (1, 6)


@pytest.mark.parametrize("change", [
    {"duration": 1}, {"duration": 800}, {"duration": 144},
    {"name": "[SI-TEST] Sprint 1"}, {"start": "2026-01-01T00:00:00+00:00"},
])
def test_withhold_noncomparable(change):
    rows = history()
    rows[-1].update(change)
    result = forecast(rows)
    assert result["reasons"] and not result["ready"] and not result["models"]


def test_latest_twelve_and_preserve_zero_delivery():
    rows = history(range(13))
    rows[0]["name"] = "[SI-TEST]"
    assert len(forecast(reversed(rows))["history"]) == 12
    result = forecast(history([0, 0, 1, 2, 3, 4]))
    assert result["models"]["issues"][0]["limits"]["85"] == 0
    assert not forecast(history([0]*8))["ready"]


def test_points_require_complete_estimates():
    rows = history()
    rows[-1]["delivered_estimated"] -= 1
    result = forecast(rows)
    assert set(result["models"]) == {"issues"} and result["points_notice"]
    rows[-1]["delivered_estimated"] += 1
    rows[-1]["points"] = 0
    assert forecast(rows)["models"]["points"][0]["counts"][0] == (0, 1)


def test_reproducible_paths_and_thresholds():
    model = forecast(history())
    assert model == forecast(history())
    for series in model["models"].values():
        assert len(series) == 6
        for result in series:
            counts = result["counts"]
            assert sum(n for _, n in counts) == result["samples"]
            for threshold, limit in result["limits"].items():
                goal = int(threshold) * result["samples"] / 100
                assert sum(n for x, n in counts if x >= limit) >= goal
                assert sum(n for x, n in counts if x > limit) < goal
        assert series[-1]["samples"] == 10000


def test_constant_throughput_and_fractional_points():
    rows = history([4]*8)
    for row in rows:
        row["points"] = 0.3
    models = forecast(rows)["models"]
    assert models["issues"][-1]["counts"] == [(24, 10000)]
    assert models["points"][-1]["counts"] == [(1.8, 10000)]


def test_unsafe_input_and_withholding(tmp_path):
    rows = history()[:2]
    rows[0]["name"] = "<script>unsafe()</script>"
    report = write_forecast(tmp_path, "Example", rows, rows[-1]["end"])
    html = report.read_text(encoding="utf-8")
    assert "Forecast withheld" in html and rows[0]["name"] not in html
    assert 'id="goal"' not in html and "const models=" not in html
    with pytest.raises(FileExistsError):
        write_forecast(tmp_path, "Example", rows, rows[-1]["end"])


def test_forecast_demo_kept_separate(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert main(["--forecast-demo"]) == 0
    report, = (tmp_path / "data/private/runs").glob("*/forecast.html")
    data = json.loads(report.with_suffix(".json").read_bytes())
    assert data["ready"] and data["demo"] and len(data["history"]) == 10
    assert "Synthetic example" in report.read_text(encoding="utf-8")
    assert "Planner available" in (tmp_path / "output/index.html").read_text(encoding="utf-8")
