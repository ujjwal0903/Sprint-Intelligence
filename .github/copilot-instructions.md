# Jira Sprint Intelligence Agent

## Project purpose

Build a reliable AI-assisted Jira sprint reporting system.

## Architecture

- The Copilot agent orchestrates the workflow.
- Jira MCP retrieves permission-scoped Jira data; Python does not invoke MCP.
- MCP results are mapped to the canonical issue JSON contract in `README.md`.
- Python handles data processing and deterministic metrics.
- Jinja2 generates the HTML report.

## Engineering rules

- Never use company Jira data.
- Use only the personal Jira workspace or synthetic datasets.
- Do not create, update, or delete Jira issues during reporting.
- Do not hardcode Jira credentials.
- Keep Jira retrieval separate from metrics calculation.
- Use pagination wherever the available tool supports it.
- Do not silently truncate results; confirm the final page or report retrieval as incomplete.
- Deduplicate by issue key within each sprint (issue key and sprint ID); retain the same issue when it appears in different sprint snapshots.
- Validate all input data.
- Exclude records without an unambiguous sprint ID and name from sprint metrics; report why.
- Do not invent missing sprint metrics.
- Explain when historical data is unavailable.
- A current issue sprint field or export is not proof of complete historical sprint membership.
- Label assignee breakdowns as assignee workload, not team analytics.
- Write unit tests for data-processing and metrics logic.
- Prefer small, reusable functions with type hints.
- Review generated code and commands before execution.

## Reporting rules

- Calculate numerical metrics using Python.
- Use the LLM only for interpretation and executive summaries.
- Clearly label data-quality warnings.
- Generate a self-contained HTML report.
