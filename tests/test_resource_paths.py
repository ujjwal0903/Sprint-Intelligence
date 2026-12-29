"""Tests for package resource lookup across install layouts."""

from pathlib import Path

from sprint_agent import resource_paths


def _write_package_resources(root: Path) -> None:
    for relative_path in (
        Path("config") / "teams.example.json",
        Path("data") / "sample" / "issues.json",
        Path("templates") / "report.html",
        Path("templates") / "comparison.html",
        Path("templates") / "forecast.html",
        Path("templates") / "portfolio.html",
        Path("data") / "sample" / "history.json",
    ):
        resource = root / relative_path
        resource.parent.mkdir(parents=True, exist_ok=True)
        resource.write_text("{}", encoding="utf-8")


def test_finds_data_files_next_to_an_alternate_install_prefix(tmp_path, monkeypatch):
    install_prefix = tmp_path / "user-prefix"
    module_file = (
        install_prefix
        / "Lib"
        / "site-packages"
        / "sprint_agent"
        / "cli.py"
    )
    expected_root = install_prefix / "share" / "sprint-intelligence"
    _write_package_resources(expected_root)
    monkeypatch.setattr(resource_paths.sys, "prefix", str(tmp_path / "system-prefix"))

    result = resource_paths.get_resource_root(
        module_file,
        tmp_path / "not-the-source-tree",
    )

    assert result == expected_root


def test_prefers_source_tree_resources(tmp_path):
    source_root = tmp_path / "repository"
    source_root.mkdir()
    (source_root / "pyproject.toml").write_text("", encoding="utf-8")

    result = resource_paths.get_resource_root(
        source_root / "src" / "sprint_agent" / "cli.py",
        source_root,
    )

    assert result == source_root
