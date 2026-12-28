"""Locate default resources installed alongside the Sprint Intelligence package."""

import sys
from pathlib import Path


_RESOURCE_FILES = (
    Path("config") / "teams.example.json",
    Path("data") / "sample" / "issues.json",
    Path("templates") / "report.html",
    Path("templates") / "comparison.html",
    Path("templates") / "forecast.html",
    Path("templates") / "portfolio.html",
    Path("data") / "sample" / "history.json",
)


def get_resource_root(module_file: str | Path, source_root: str | Path) -> Path:
    """Find source-tree or installed data-files resources for this package."""
    source_path = Path(source_root)
    if (source_path / "pyproject.toml").is_file():
        return source_path

    fallback = Path(sys.prefix) / "share" / "sprint-intelligence"
    module_path = Path(module_file).resolve()
    checked_bases = set()
    for base in (*module_path.parents, Path(sys.prefix)):
        if base in checked_bases:
            continue
        checked_bases.add(base)
        candidate = base / "share" / "sprint-intelligence"
        if all((candidate / resource).is_file() for resource in _RESOURCE_FILES):
            return candidate
    return fallback
