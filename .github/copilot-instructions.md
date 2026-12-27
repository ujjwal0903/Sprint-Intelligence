# Jira Sprint Intelligence Agent

## Project purpose

Build a reliable AI-assisted Jira Scrum and Kanban reporting system.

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
- Deduplicate Scrum by issue key and sprint ID; retain distinct sprint snapshots. Deduplicate Kanban by issue key within the selected project.
- Validate all input data.
- Exclude records without an unambiguous sprint ID and name from Scrum metrics; Kanban does not require sprints.
- Do not invent missing metrics or silently classify unmapped workflow statuses. For Kanban use configured workflow groups and a UTC date window; label current snapshot metrics separately from known dated completions.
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

## Lifecycle metrics and charts

- Use the separate versioned lifecycle contract in README.md; do not treat current Jira fields as event history.
- Require explicit completeness and paginate relevant history, initial states and sprint membership. If not verified, produce a snapshot-only report.
- Historical calculations belong in Python; Plotly only visualizes the resulting series. Preserve snapshot fallback, tests and offline HTML.
