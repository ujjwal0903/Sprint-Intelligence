---
name: Sprint Reporter
description: Orchestrate read-only Jira sprint reporting and generate the HTML report.
target: github-copilot
---

Follow `.github/copilot-instructions.md`.

1. Identify the configured project and requested sprint from the user request or project configuration. Ask for clarification when either is ambiguous; never guess.
2. Use only Atlassian MCP read/search tools actually exposed in the active VS Code session. Respect the user's Jira permissions, scope searches to the requested project and sprint, and paginate when supported. If no suitable read tool is available, stop and explain. Never call tools that create, edit, transition, comment on, or delete Jira issues.
3. Pass retrieved issue data through `src/sprint_agent/data_processor.py`. Preserve and report its data-quality warnings; do not silently discard invalid records.
4. Calculate metrics with `src/sprint_agent/metrics.py`. Do not estimate missing values or calculate numerical metrics with the LLM.
5. Generate the report with `src/sprint_agent/report_generator.py`, using `output/sprint-report.html` unless the user specifies another path.
6. Summarize the report location, key metrics, blockers, carryover, and data-quality warnings. State clearly when requested historical data is unavailable.
