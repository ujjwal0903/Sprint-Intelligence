# Sprint Intelligence

[![CI](https://github.com/ujjwal0903/Sprint-Intelligence/actions/workflows/ci.yml/badge.svg)](https://github.com/ujjwal0903/Sprint-Intelligence/actions/workflows/ci.yml)

Sprint Intelligence turns authorized Jira Scrum and Kanban issue snapshots into deterministic metrics and self-contained HTML reports. It is designed as a personal project: use synthetic fixtures or a personal Jira workspace only.

## Problem and goals

Agile reports often mix incomplete issue data, changing sprint membership, and subjective interpretation. This project separates retrieval from analysis: Jira MCP supplies data, Python validates and calculates metrics, and Jinja2 renders the report. The LLM may orchestrate or summarize, but it is not the source of numerical results.

## Architecture

```mermaid
flowchart LR
    A[Copilot Sprint Reporter] -->|authorized read-only queries| B[Atlassian Jira MCP]
    B -->|canonical JSON export| C[Python CLI and adapter]
    D[Synthetic JSON fixture] --> C
    C --> E[Validation and normalization]
    E --> F{Configured board type}
    F --> I[Scrum metrics]
    F --> J[Kanban metrics]
    I --> G[Evidence-based insights]
    J --> G
    G --> H[Jinja2 HTML report]
```

The Python adapter reads a canonical JSON export from a file or stdin. It does **not** connect to Jira or invoke MCP itself. The Copilot agent retrieves issues using the read-only Atlassian tools available in its session. Keep those responsibilities separate.

## Technology

- Python 3.10+
- Atlassian Jira MCP for live, permission-scoped retrieval
- Jinja2 for self-contained HTML
- pytest for tests

The current code does not use pandas, requests, or python-dotenv.

## Repository layout

```text
.github/
  agents/sprint-reporter.agent.md
  copilot-instructions.md
config/teams.example.json
data/sample/issues.json
src/sprint_agent/
  cli.py
  data_processor.py
  insights.py
  jira_client.py
  common_metrics.py
  metrics.py           # Scrum metrics
  kanban_metrics.py
  report_generator.py
  resource_paths.py
templates/report.html
tests/
main.py
pyproject.toml
requirements.txt
```

## Setup

From the repository root in PowerShell:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
```

If PowerShell blocks activation, run the venv interpreter directly:

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
```

No Jira credentials are needed for sample mode. The MCP connection and its authentication are managed by the VS Code/Atlassian integration, not this Python package.
After installation, run the packaged CLI with `sprint-intelligence`; `python main.py` remains available from the repository root.

## Configuration

`config/teams.example.json` is a synthetic example for Scrum projects `ORB` and `NOVA`, and Kanban project `FLOW`. Copy it to a local config file and update project keys and completion statuses for your personal workspace:

```powershell
Copy-Item config\teams.example.json config\teams.json
```

Pass the custom file with `--config config/teams.json`. Each team entry must have a unique `project_key`, a `board_type` (`scrum` or `kanban`), and a non-empty `completed_statuses` list. The CLI fails if the selected project is not configured; it does not silently assume a completion status. Phase 1 models one configured board per project key. Board retrieval must use the correct authorized board/filter; multiple boards per project and multi-project boards are outside this phase.

For Kanban, add `wip_statuses` (started but unfinished, including review/blocked columns where appropriate) and optional `backlog_statuses` (defaults to `["To Do"]`). Both board types accept `blocked_statuses` (defaults to `["Blocked"]`). The CLI validates that the backlog, WIP and completed sets do not overlap after case/whitespace normalization, and that completed and blocked sets do not overlap.

```json
{
  "name": "Flow Team",
  "project_key": "FLOW",
  "board_type": "kanban",
  "completed_statuses": ["Done", "Released"],
  "wip_statuses": ["In Progress", "Code Review", "Blocked"],
  "backlog_statuses": ["Ready", "To Do"],
  "blocked_statuses": ["Blocked"]
}
```

## Canonical issue data

Input is a top-level JSON array. Each issue record uses these fields:

- Required for both: `key`, `project_key`, `summary`, `issue_type`, `status`.
- Required only for Scrum: `sprint_id`, `sprint_name`. Kanban may omit them.
- Optional: `priority`, `assignee`, `story_points`, `created_date`, `updated_date`, `resolution_date`, `labels`, and carryover-origin fields.
- Dates, when supplied, must be ISO date or datetime strings. Story points must be finite, non-negative numbers.

Missing or invalid data-quality-relevant optional values are normalized and reported as warnings. Invalid or absent sprint identity prevents an issue from entering Scrum metrics only. Scrum deduplicates by `(issue key, sprint ID)` and preserves snapshots across sprints. Kanban deduplicates by issue key after selecting the configured project. In both cases the latest valid `updated_date` wins; the first record wins timestamp ties or when both timestamps are invalid.

Configured statuses are recognized case-insensitively. Scrum retains its existing status aliases (e.g. Closed → Done); Kanban preserves the board’s explicit status names, so Resolved and Closed can map to different workflow groups. Unknown or unmapped statuses are preserved and warned about. Kanban statuses outside the defined backlog/WIP/completed groups are counted separately, not guessed. Missing or invalid story points do not contribute to Scrum point totals; the report provides estimate coverage. Missing story points are not a Kanban data-quality issue.

## Sample workflow

The fixture contains synthetic issues for two Scrum projects (multiple sprint snapshots) and one Kanban project (a supplied board snapshot). Select the project and then the appropriate scope:

```powershell
python main.py --source sample --project ORB --sprint 1403
python main.py --source sample --project NOVA --sprint "Nova Sprint 10"
python main.py --source sample --project FLOW --from 2026-12-01 --to 2026-12-14 --output output/flow-report.html
```

Kanban uses inclusive UTC calendar dates (`YYYY-MM-DD`). Do not supply `--sprint` in Kanban mode, or date flags in Scrum mode. For the synthetic FLOW example expect **12 snapshot issues, 4 WIP, 3 known period completions, 1 blocker and 1 unmapped status**. A missing resolution date and a reopened issue are intentionally present to demonstrate data-quality warnings.

The report defaults to `output/sprint-report.html`. Override the location with `--output`. Sample sprint IDs are `1401`–`1403` for ORB and `801`–`803` for NOVA.

## Portfolio demo

Explore and compare three fictional sprint snapshots for each of two Scrum teams and one Kanban board report. The demo provides sprint completion metrics, explicit carryover examples and snapshot/period metrics, with seven standalone reports generated by the same Python reporting engine. No Jira credentials or paid AI credits are needed.

Build and open the demo locally after installing the project:

```powershell
python scripts/build_demo.py --output dist
```

Open `dist/index.html` in a browser. The demo always reads the bundled synthetic fixture and example team configuration; it never accepts live Jira exports.

GitHub Actions runs pytest and checks the demo build on Python 3.10 and 3.12 for PRs and pushes to `master`. Download the `sprint-intelligence-demo` artifact from a successful CI run. To host it on GitHub Pages, configure **Settings → Pages → Source → GitHub Actions**, then run **Deploy demo to GitHub Pages**. The workflow builds only synthetic data and deploys from `master`.

## Jira MCP workflow

1. Select the configured project, board type, and scope (Scrum sprint or Kanban date window). Ask if ambiguous.
2. Use only Jira MCP read/search operations available in the active VS Code session, within the user's permissions. Retrieve the requested board's issues using its authorized scope and page through results until complete. For Kanban include all relevant current open issues regardless of creation date and relevant completed issues with resolution timestamps. Do not call a created-date-filtered list "board WIP"; note any omitted records or incomplete pagination.
3. Normalize the retrieved fields to the canonical contract above and save the issue array as JSON. Preserve sprint identity for Scrum; Kanban does not require it.
4. Configure the project in a copy of the example teams file.
5. Run the same Python pipeline:

```powershell
# Scrum
python main.py --source jira --jira-data mcp-export.json --project YOUR_PROJECT --sprint YOUR_SPRINT --config config/teams.json
# Kanban
python main.py --source jira --jira-data mcp-export.json --project YOUR_PROJECT --from 2026-12-01 --to 2026-12-14 --config config/teams.json --output output/flow-report.html
```

The adapter accepts `--jira-data -` to read a canonical JSON array from stdin. It does not interpret arbitrary Jira API/MCP response envelopes or fetch additional pages. Retrieval and canonical mapping remain the Copilot agent's responsibility.

Reporting is read-only. Do not create, edit, transition, comment on, or delete Jira issues. Never put credentials or tokens in source files or exports.

## Metrics and limitations

Shared snapshot counts (total, completed, blocked, unassigned) live in `common_metrics.py`. Scrum metrics in `metrics.py` use only the selected sprint's normalized issue records. Completion is completed issues divided by total issues; configured statuses define completion. Story-point totals sum valid estimates only, with coverage counts provided separately. Blockers use the configured blocked statuses. Carryover requires an explicit origin field or a `carryover` label.

**Kanban (`kanban_metrics.py`):** WIP = the count of unique supplied issues whose current status maps to WIP. Backlog, completed, and unmapped statuses are distinct snapshot counts. Known period completions = currently completed issues with a usable resolution timestamp inside the chosen UTC date window. Resolution dates on reopened/non-completed work, missing dates, and inconsistent chronology are excluded and warned about. The report shows usable completion-date coverage. A zero known count is not evidence that there were zero historical completions. All status and workload counts describe the supplied snapshot, not the state as of the period end.

This first phase intentionally does not infer cycle time, historical throughput, velocity commitments, or cumulative flow from a current snapshot. Those require timestamped lifecycle events or captured snapshots.

Jira's current issue fields may not provide complete historical sprint membership. This report uses only the supplied snapshots and does not claim complete sprint-change history, prior commitments, or historical trends. Missing fields are called out rather than inferred.

## HTML report

The report is standalone HTML with inline CSS and no backend or external services. It includes board metadata, applicable KPI cards, status distribution, assignee workload, blockers, executive summary and data-quality warnings. Scrum also includes carryover and story-point coverage; Kanban replaces those with WIP, backlog and date-window completion evidence. Jinja2 autoescaping is enabled. Review generated reports before sharing or committing them because live Jira data may be sensitive.

## Tests

Run the full offline suite from the repository root:

```powershell
pytest
```

Tests use synthetic records and temporary output paths; they do not call Jira or require MCP access.

## Privacy

- Use only synthetic sample data or your personal Jira workspace.
- Respect Jira permissions and retrieve only the requested project/sprint.
- Never commit credentials, access tokens, confidential company data, or reports containing private Jira content.
- Inspect `git status` and review output/config files before staging changes.

## Future improvements

- Add a documented MCP-to-canonical field mapping for site-specific sprint and story-point fields.
- Capture sprint start/end dates and goals when the authorized source provides them.
- Phase 2: add a timestamped lifecycle event contract, verify Jira MCP history retrieval, and implement velocity/commitment, scope change, true flow analytics and Plotly charts only with adequate evidence.
- Keep the reporting workflow read-only. Create or modify issues only when separately authorized as personal test-data setup.
