# Sprint Intelligence

[![CI](https://github.com/ujjwal0903/Sprint-Intelligence/actions/workflows/ci.yml/badge.svg)](https://github.com/ujjwal0903/Sprint-Intelligence/actions/workflows/ci.yml)

Sprint Intelligence turns authorized Jira sprint issue data into deterministic metrics and a self-contained HTML report. It is designed as a personal project: use synthetic fixtures or a personal Jira workspace only.

## Problem and goals

Sprint reports often mix incomplete issue data, changing sprint membership, and subjective interpretation. This project separates retrieval from analysis: Jira MCP supplies data, Python validates and calculates metrics, and Jinja2 renders the report. The LLM may orchestrate or summarize, but it is not the source of numerical results.

## Architecture

```mermaid
flowchart LR
    A[Copilot Sprint Reporter] -->|authorized read-only queries| B[Atlassian Jira MCP]
    B -->|canonical JSON export| C[Python CLI and adapter]
    D[Synthetic JSON fixture] --> C
    C --> E[Validation and normalization]
    E --> F[Deterministic metrics]
    F --> G[Evidence-based insights]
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
  metrics.py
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

`config/teams.example.json` is a synthetic example for the `ORB` and `NOVA` sample projects. Copy it to a local config file and update project keys and completion statuses for your personal workspace:

```powershell
Copy-Item config\teams.example.json config\teams.json
```

Pass the custom file with `--config config/teams.json`. Each team entry must have a unique `project_key`, a `board_type` (`scrum` or `kanban`), and a non-empty `completed_statuses` list. The CLI fails if the selected project is not configured; it does not silently assume a completion status.

## Canonical issue data

Input is a top-level JSON array. Each issue record uses these fields:

- Required: `key`, `project_key`, `summary`, `issue_type`, `status`, `sprint_id`, `sprint_name`.
- Optional: `priority`, `assignee`, `story_points`, `created_date`, `updated_date`, `resolution_date`, `labels`, and carryover-origin fields.
- Dates, when supplied, must be ISO date or datetime strings. Story points must be finite, non-negative numbers.

Missing or invalid data-quality-relevant optional values are normalized and reported as warnings. Invalid or absent sprint identity prevents an issue from entering sprint metrics. Issues are deduplicated within the same sprint by `(issue key, sprint ID)`: the latest valid `updated_date` wins; the first record wins timestamp ties or when both timestamps are invalid. The same issue in different sprint snapshots is retained.

Unknown statuses are preserved and warned about. Configured completion statuses drive completed-issue metrics. Missing or invalid story points do not contribute to point totals; the report labels those totals as known estimates and shows coverage.

## Sample workflow

The fixture contains synthetic issues from two fictional projects and multiple sprint snapshots. Select both the project and sprint when the input is ambiguous:

```powershell
python main.py --source sample --project ORB --sprint 1403
python main.py --source sample --project NOVA --sprint "Nova Sprint 10"
```

The report defaults to `output/sprint-report.html`. Override the location with `--output`. Sample sprint IDs are `1401`–`1403` for ORB and `801`–`803` for NOVA.

## Portfolio demo

Explore and compare three fictional sprint snapshots for each of two teams. The demo provides completion metrics, explicit carryover examples, and links to six standalone reports generated by the same Python reporting engine. No Jira credentials or paid AI credits are needed.

Build and open the demo locally after installing the project:

```powershell
python scripts/build_demo.py --output dist
```

Open `dist/index.html` in a browser. The demo always reads the bundled synthetic fixture and example team configuration; it never accepts live Jira exports.

GitHub Actions runs pytest and checks the demo build on Python 3.10 and 3.12 for PRs and pushes to `master`. Download the `sprint-intelligence-demo` artifact from a successful CI run. To host it on GitHub Pages, configure **Settings → Pages → Source → GitHub Actions**, then run **Deploy demo to GitHub Pages**. The workflow builds only synthetic data and deploys from `master`.

## Jira MCP workflow

1. Select the configured project and sprint; ask if either is ambiguous.
2. Use only Jira MCP read/search operations available in the active VS Code session, within the user's permissions. Page through results until the tool indicates completion.
3. Normalize retrieved issue fields to the canonical contract above and save the complete issue array as JSON. Do not silently truncate or merge unrelated sprint records.
4. Configure the project in a copy of the example teams file.
5. Run the same Python pipeline:

```powershell
python main.py --source jira --jira-data mcp-export.json --project YOUR_PROJECT --sprint YOUR_SPRINT --config config/teams.json
```

The adapter accepts `--jira-data -` to read a canonical JSON array from stdin. It does not interpret arbitrary Jira API/MCP response envelopes or fetch additional pages. Retrieval and canonical mapping remain the Copilot agent's responsibility.

Reporting is read-only. Do not create, edit, transition, comment on, or delete Jira issues. Never put credentials or tokens in source files or exports.

## Metrics and limitations

Metrics are calculated in `metrics.py` from only the selected sprint's normalized issue records. Completion is completed issues divided by total issues; configured statuses define completion. Story-point totals sum valid estimates only, with coverage counts provided separately. Blockers use the normalized `Blocked` status. Carryover requires an explicit origin field or a `carryover` label.

Jira's current issue fields may not provide complete historical sprint membership. This report uses only the supplied snapshots and does not claim complete sprint-change history, prior commitments, or historical trends. Missing fields are called out rather than inferred.

## HTML report

The report is standalone HTML with inline CSS and no backend or external services. It includes sprint metadata, KPI cards, status distribution, assignee workload, blockers, carryover, executive summary, and data-quality warnings. Jinja2 autoescaping is enabled. Review generated reports before sharing or committing them because live Jira data may be sensitive.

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
- Add historical changelog ingestion only when complete history is available and testable.
