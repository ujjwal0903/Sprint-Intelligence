# Jira Sprint Intelligence Agent

## Project purpose

Build a reliable AI-assisted Jira sprint reporting system.

## Architecture

- The Copilot agent orchestrates the workflow.
- Jira MCP retrieves live Jira data.
- Python handles data processing and deterministic metrics.
- Jinja2 generates the HTML report.

## Engineering rules

- Never use company Jira data.
- Use only the personal Jira workspace or synthetic datasets.
- Do not create, update, or delete Jira issues during reporting.
- Do not hardcode Jira credentials.
- Keep Jira retrieval separate from metrics calculation.
- Use pagination wherever the available tool supports it.
- Deduplicate issues by issue key.
- Validate all input data.
- Do not invent missing sprint metrics.
- Explain when historical data is unavailable.
- Write unit tests for data-processing and metrics logic.
- Prefer small, reusable functions with type hints.
- Review generated code and commands before execution.

## Reporting rules

- Calculate numerical metrics using Python.
- Use the LLM only for interpretation and executive summaries.
- Clearly label data-quality warnings.
- Generate a self-contained HTML report.
