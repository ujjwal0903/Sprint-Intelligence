"""Read-only adapter for issue data retrieved through Atlassian Jira MCP."""

import json
import sys
from pathlib import Path
from typing import Any, TextIO


def load_mcp_issue_export(source: str | Path | TextIO) -> list[Any]:
    """Load canonical issue records exported by an Atlassian MCP retrieval.

    Use a JSON file path for normal CLI runs or ``-`` to read JSON from stdin.
    The export must be a top-level array of issue dictionaries using the
    project's canonical field names so it can enter the same processor as sample
    data. This adapter performs no Jira writes and does not hold credentials.
    """
    try:
        if hasattr(source, "read"):
            records = json.load(source)
        elif str(source) == "-":
            records = json.load(sys.stdin)
        else:
            with Path(source).open(encoding="utf-8") as file:
                records = json.load(file)
    except json.JSONDecodeError as error:
        raise ValueError(
            f"Invalid JSON in Jira MCP issue export: {error.msg} "
            f"(line {error.lineno}, column {error.colno})"
        ) from error

    if not isinstance(records, list):
        raise ValueError("Jira MCP issue export must contain a top-level JSON array")
    return records
