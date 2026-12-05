"""Read-only adapter for issue data retrieved through Atlassian Jira MCP."""

import json
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any, TextIO


def load_mcp_issue_export(source: str | Path | TextIO) -> list[Any]:
    """Load canonical issue records exported by an Atlassian MCP retrieval.

    Use a JSON file path for normal CLI runs or ``-`` to read JSON from stdin.
    The export must be a top-level array of issue dictionaries using the
    project's canonical field names so it can enter the same processor as sample
    data. This adapter performs no Jira writes and does not hold credentials.
    """
    if hasattr(source, "read"):
        records = json.load(source)
    elif str(source) == "-":
        records = json.load(sys.stdin)
    else:
        with Path(source).open(encoding="utf-8") as file:
            records = json.load(file)

    if not isinstance(records, list):
        raise ValueError("Jira MCP issue export must contain a top-level JSON array")
    if any(not isinstance(record, Mapping) for record in records):
        raise ValueError("Jira MCP issue export entries must be JSON objects")
    return records
