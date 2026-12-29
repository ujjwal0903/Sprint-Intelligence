# Sprint Intelligence

[![CI](https://github.com/ujjwal0903/Sprint-Intelligence/actions/workflows/ci.yml/badge.svg)](https://github.com/ujjwal0903/Sprint-Intelligence/actions/workflows/ci.yml)

Sprint Intelligence turns authorized Jira Scrum and Kanban issue snapshots into deterministic metrics and self-contained HTML reports. It is designed as a personal project: use synthetic fixtures or a personal Jira workspace only.

[Open the synthetic demo](https://ujjwal0903.github.io/Sprint-Intelligence/) | [Build locally](#portfolio-demo)

## Phase 5C capacity planning

Board imports and successful `--compare` runs archive `forecast.html` and `forecast.json` alongside the inputs. Open **Capacity planning** from [the local report library](output/index.html) or a new comparison. To try the planner with ten synthetic two-week sprints, run `python main.py --forecast-demo`. The demo has its own archive and never supplements project data.

Choose issues or story points, a target, one to six full sprints and a planning threshold of 50%, 70%, 85% or 95%. The planning limit is the largest observed or simulated amount matched or exceeded at the chosen frequency. The earliest qualifying horizon estimates how many full sprints a target might take. Changing the unit resets the target. These scenarios estimate total throughput, not specific backlog items or remaining capacity in an active sprint.

### Eligibility and interpretation

- The planner reviews up to the latest twelve closed sprints in a single validated capture. Every selected sprint must have reconciled historical population evidence; a legacy `complete: true` declaration alone is not enough. It requires at least six, no overlap, durations of 5–31 calendar days within 25% of their median, no `[SI-TEST]` tags and at least one delivery. These are project defaults, not a statistical guarantee. Ineligible captures show the reasons and omit forecast distributions.
- Valid zero-delivery sprints remain in the sample. Point forecasting additionally requires estimates for every delivered issue and at least one positive point total. Missing estimates never become zeroes.
- One-sprint probabilities are empirical frequencies. Longer horizons use 10,000 cumulative Monte Carlo paths with seed 5103, independently drawing a historical total with replacement for each sprint. Each measure is evaluated separately. The downloadable JSON includes the inputs, frequencies, planning limits and 10th and 90th percentiles.
- The percentile band describes modeled outcomes. It is not a confidence interval for the team's true capacity. More simulations cannot compensate for a small or biased history. Check for changed staffing, holidays, estimation conventions and work mix. Observed or simulated 100% success does not guarantee delivery.

## Phase 5B trends and sprint comparison

Board imports automatically create a comparison when the capture contains at least two closed sprints. Open **Trends and comparisons** in [the local report library](output/index.html). Each comparison uses one capture, so repeating the same import never double-counts sprints. Prior versions remain under **Older report versions**.

Select two sprints, swap the baseline and comparison, and choose a metric and history range. The comparison defaults to the latest two actual closes. The chart shows all closed iterations or the latest three or six independently of the selected pair. Expand **Issue evidence** for delivered, unfinished and carried-in keys. Links to individual reports appear when they exist in the same run. JavaScript runs locally without a server. The adjacent JSON contains the complete comparison data.

To try the synthetic Orbit history or compare a previously exported canonical history, run one of these commands from the project root.

```powershell
python main.py --compare --project ORB
python main.py --compare --source jira --project SCRUM --config data/private/teams.json --history-data data/private/history.json
```

For the second command, substitute the paths to the matching teams and history files from a saved run. Use `--no-charts` for a table-only comparison. Each invocation saves a new private archive. The comparison requires validated complete Scrum history and excludes active and future sprints.

| Measure | Interpretation |
| --- | --- |
| Commitment met | Delivered starting issues divided by initial issue count |
| Final completion | All Done issues at close divided by final scope, including issues already Done at the start |
| Velocity | Known delivered points at actual close, with estimate coverage reported separately |
| Net scope growth | Final scope minus starting scope, divided by starting scope |
| Carry-in | Unfinished at the most recent non-overlapping prior close and in scope at the selected start |

Percentage changes between rates are in percentage points. Missing baselines and zero denominators display a dash. Missing estimates never become numerical zeros. Additions and removals count membership events. Treat short test sprints as examples rather than a basis for forecasting.

## Phase 5A sprint health

Open a Scrum report to see the assessment, its evidence and suggested actions. Board imports also store a `health-<sprint ID>.json` file alongside each new report. The library shows the active sprint rating. Historical reports remain unchanged.

Only an active sprint with a nonempty snapshot matching the historical membership and statuses at export gets a delivery rating. For live inputs, evidence must also cover the historical population; otherwise board-wide health is withheld and snapshot observations remain visible. Closed sprints show retrospective observations, future sprints show planning gaps and snapshots without matching history withhold the rating. The calculation uses the captured timestamp even when rerun later.

| Rating | Rule |
| --- | --- |
| At risk | Open work after the planned end, issue completion at least 20 percentage points behind elapsed time, or an open issue continuously blocked or in review for at least 48 hours in scope |
| Needs attention | Other flags, including additions of at least 20% of initial issue count, zero starting scope, open blockers, reopened work, repeated carryover, missing estimates or ownership concerns |
| No flags detected | No configured rule fired on the supplied evidence |

These are heuristic thresholds, not delivery probabilities. Durations use elapsed calendar hours. Review statuses are In Review, Code Review and Review. A status change or sprint re-entry resets the timer. Repeated carryover requires unfinished membership at two or more earlier closes. Reopened items must still be unfinished. Ownership flags use snapshot assignees and priority. A single owner holding over half of at least four open issues triggers review. Counts do not measure effort. A numerical zero is an estimate. Scope churn counts addition events even when removals offset them.

## Phase 4 local report library

Run `python main.py` from the repository root and open [the local main page](output/index.html). The search box filters by sprint, run date or file. This command rebuilds the catalogue without contacting Jira. Run it again after manually adding reports or rebuilding the demo.

Each CLI run saves its inputs and HTML in a unique timestamped directory under `data/private/runs/`. The library shows the newest board report per sprint ID and groups earlier runs under **Older report versions**. It also lists standalone HTML in `data/private/` and `output/`. An optional `--output` copy is created only when its destination is free. The synthetic demo has one link to `dist/index.html`. Compressed backups named `data/private/superseded-*.zip` appear under Other resources. Keep the folders together when backing up the catalogue. Git ignores the archive, so a clone cannot restore it.

### Import a board capture

```powershell
python main.py --board-export data/private/board-evidence.json
python main.py --library
```

Use a fresh input filename for each capture. The import replays an existing export offline. A fresh Jira read requires an MCP session with OAuth. The site allowlist and board checks are in `src/sprint_agent/board.py`. Keep tokens and OAuth files outside the capture.

Build a JSON object from the read-only MCP responses, using the contents of each response's `data` property.

| Property | Value |
| --- | --- |
| `site`, `as_of` | Approved HTTPS site origin and timezone-aware capture timestamp |
| `board` | `getJiraBoardConfig` for board 1. Verify SCRUM before reading issues. |
| `sprints` | `listJiraBoardSprints` including actual close dates and origin board IDs |
| `issues` | `getJiraBoardIssueData` with dataset `all` and JQL `project = SCRUM`. Enrich only returned keys via scoped JQL evidence. Preserve precise creation times, status, project, issue type, summary, customFields.Sprint and the board estimate field. |
| `changelogs` | Object keyed by each board issue key, containing its `listJiraIssueChangelogs` result with IDs, precise timestamps and field changes |

Follow every page, check continuity and merge only complete results. Retain the original total, first startAt, concatenated values and final isLast. For issue searches combine issues and discard consumed page tokens. The example test in `tests/test_archive.py` shows the shape. Missing or inconsistent histories should be investigated before importing. Pagination checks cannot recover deleted or invisible issues.

The importer renders each populated sprint, uses close-time status and estimates for closed sprints, and uses the export cutoff for active work. Future reports show planning snapshots only. Assignees, labels, summaries and priority reflect the export. Carryover is inferred from unfinished earlier sprint snapshots. A current status or estimate with no recorded changes is treated as unchanged. Unknown points remain missing. The archive retains the supplied evidence, including any personal details it contains.

## Phase 6A: historical coverage and forecast eligibility

A complete traversal of the supplied changelogs does **not** prove that every relevant issue was returned. An omitted issue and its omitted changelog can match perfectly while biasing throughput. The legacy lifecycle `complete: true` remains an exporter assertion about the supplied records, not a verified population. Reports still show those observations with a limited-scope warning; the forecast and overall live delivery health require stronger evidence.

An optional versioned `capture_manifest` in the raw board capture (also carried into the canonical history project) reconciles an **independently collected** historical scope against the fetched history. This minimal illustrative manifest uses one synthetic issue and a one-sprint window; insert actual scoped evidence from the MCP session instead of copying the values. It is not proof of live integration.

```json
{
  "schema_version": 1,
  "project_key": "SCRUM",
  "scope": {"site": "https://example.atlassian.net", "board_id": 1, "filter_id": "42", "query": "project = SCRUM"},
  "capture_started_at": "2026-01-16T09:00:00Z",
  "capture_finished_at": "2026-01-16T09:05:00Z",
  "inventory": {
    "source": "Independent interval membership inventory with added/removed issues",
    "independent": true, "stable": true, "interval_membership_complete": true,
    "from": "2026-01-01T09:00:00Z", "through": "2026-01-15T09:00:00Z",
    "keys": ["SCRUM-1"], "exclusions": [],
    "pages": [{"mode": "offset", "start_at": 0, "total": 1, "count": 1, "is_last": true}]
  },
  "pages": {
    "issues": [{"mode": "offset", "start_at": 0, "total": 1, "count": 1, "is_last": true}],
    "sprints": [{"mode": "offset", "start_at": 0, "total": 1, "count": 1, "is_last": true}],
    "changelogs": {
      "SCRUM-1": [{"mode": "offset", "start_at": 0, "total": 2, "count": 2, "is_last": true}]
    }
  },
  "fields": {"SCRUM-1": ["status", "sprint_ids", "story_points"]}
}
```

- Preserve actual page receipts as collected, in order. Offset pages must have contiguous start offsets, stable totals and one terminal page. Token pages use `mode: "token"`, `token` and `next_token` (null for first/last, respectively), `count`, and `is_last`. Store only non-secret continuation fingerprints, not raw tokens. Counts must reconcile to the flattened arrays where applicable. The raw adapter compares board and filter identity against the capture.
- `capture_finished_at` must equal the lifecycle `as_of`. The inventory bounds must cover each selected forecast sprint. The independent inventory must include all issues relevant during that interval, not just the final members. A current-only census, a reconstructed final list, or matching start/end sets alone cannot establish interval coverage. Record exclusions and uncertainty honestly. If the tool cannot establish the historical population, omit the manifest or set its evidence flags to false.
- `fields` describes verified field histories for each issue, not just fields present on the current record. Status and sprint membership are required for Scrum delivery; estimate evidence is separately required for point forecasts. Missing raw Sprint fields are explicitly recorded and excluded from reconstructed sprint rows, not interpreted as empty membership. A known empty membership and a known zero estimate are valid.
- `verified` means the supplied independent inventory, scope, pages and relevant field histories reconcile; it is limited to the caller-visible scope and cannot authenticate the collector's assertions. `missing` means a known key or required field is absent. `unverified` means coverage was not established (including a missing manifest, incomplete receipts or insufficient interval). No missing sprint is silently removed from the forecast sample; zero-delivery sprints with verified coverage remain. Legacy comparisons are labeled as supplied-record observations. The separate synthetic planner still works without Jira.
- Keep raw evidence and manifests private. Do not expand the board allowlist or publish private captures. Run `python -m pytest -q tests/test_coverage.py` for the synthetic paired-omission reproduction, receipt validation and both forecast entry points.

## Phase 6B: shared workflow and timeline

Every consumer uses the same configured workflow semantics. A raw Jira Scrum board (and any canonical configuration with `board_statuses`) defaults to explicit names, case/whitespace normalized but never mapped through generic Scrum aliases. The observed board statuses and, where available, stable status IDs are captured. For legacy Scrum fixtures without explicit mappings we retain the former aliases. Kanban always uses its explicit groups. A config may declare `workflow_policy: {"version": 1, "mode": "explicit"}` or `"legacy_aliases"` for Scrum. An archived history policy cannot silently be reinterpreted using another policy.

A status called Resolved in QA is not completed unless the configured Done group includes it. Archive preview, detail counts, historical delivery, health and comparison/forecast use the same rule. A renamed blocked column can still use the explicitly named Blocked status; when needed the raw capture may include `workflow_overrides.blocked_statuses` containing reviewed names present on the board. Unknown historical status mappings remain visible and withhold reliable board forecasts.

The board adapter checks the backward change chain, groups independent changes at the same instant and rejects ambiguous repeated edits to the same field. It derives historical snapshots via the canonical timeline reader; membership removal/re-entry and post-close reopening are time-bounded. Close includes events at the actual close timestamp. Observed status IDs resolve to captured names, but the historical workflow mapping is not asserted to be the same at all earlier times. Capture-time descriptive attributes are explicitly identified as such. No new Jira API access or dependencies.

## Phase 6C: shared facts and atomic publication

The CLI now loads and normalizes inputs before calling the pure analysis boundary in `analysis.py`. It returns the existing metrics and a versioned facts contract: scope/cutoff, workflow policy, supplied issue keys, scalar metric definitions, units, denominator, availability, reason and evidence references. Zero remains a real count; an empty ratio is unavailable. Snapshot resolution-date proxies and historical transition metrics remain distinct. New report runs retain `facts.json` (one per sprint for board imports), with no wall-clock generation timestamp. Identical inputs and policy yield identical facts. Comparison and forecast JSON are versioned separately; they consume the same capture-local `SprintFacts` rows as detail reports, avoiding repeated historical reconstruction.

The CLI stages private runs under `data/private/.staging` outside catalogue discovery. After all files are rendered and validated, `run.json` records the scope, relative report paths and input/artifact fingerprints before a same-filesystem directory rename into `runs`. Failed stages are cleaned up and never expose a partial run. New runs use their manifest for catalogue entries; earlier archives retain their existing legacy HTML discovery. Run timestamps and HTML generation timestamps are operational metadata, not facts. Keep all private evidence and fact files out of the public demo.

## Phase 7: evidence-backed leadership narratives

Every detail report now includes a small decision panel that separates measured observations from practical next actions. It uses the versioned facts contract and identifies the specific fact IDs supporting each recommendation. Scrum commitment, scope changes and estimates are distinct from Kanban WIP cutoff and cycle-time observations. No claim of root cause, individual productivity, or guaranteed delivery is generated. Limited historical evidence is labeled and mandatory caveats remain visible.

The application runs without any model, credentials, or new dependencies. An external LLM (such as the MCP reporting agent) may optionally choose the most relevant candidates, not invent prose or alter numbers. Generate a report first, then inspect the private `narrative.json` candidates and exact `facts_fingerprint`. Ask the model to return only this JSON, selecting up to three available IDs:

```json
{"schema_version": 1, "facts_fingerprint": "<copy exact fingerprint>", "selected_ids": ["blockers", "commitment"]}
```

Re-run the **same** detail request and exact inputs with `--narrative-plan <private-plan.json>`. For example, `python main.py --project ORB --sprint 1403 --narrative-plan data/private/plan.json`. The plan is rejected if its fingerprint differs, an ID is unknown/duplicated, it contains extra text/fields, or it attempts to suppress all available priorities. The report marks externally selected priorities. Numeric statements and actions are deterministic and the model never changes metrics, warnings or forecasts. No automatic model call, publishing or Jira write occurs.

## Phase 8: repeatable leadership portfolio and advanced flow

Run the complete review batch locally with a manifest of explicit reporting scopes:

```powershell
python main.py --batch-manifest config/portfolio.example.json
```

The example is synthetic and covers Orbit, Nova and Flow. For private canonical exports, keep a separate manifest in `data/private/`, with each item specifying `source: "jira"`, `id`, `project`, either `sprint` or inclusive UTC `from` and `to`, and local relative or absolute paths `config`, `jira_data` and optional `history_data`. For example:

```json
{"schema_version": 1, "reports": [
  {"id": "team-alpha", "source": "jira", "project": "ALPHA", "sprint": "42", "config": "teams.json", "jira_data": "alpha-issues.json", "history_data": "alpha-history.json"},
  {"id": "team-flow", "source": "jira", "project": "FLOW", "from": "2026-12-01", "to": "2026-12-14", "config": "teams.json", "jira_data": "flow-issues.json"}
]}
```

The app stages and fingerprints every input, renders the reports, individual facts and narratives, then publishes one private portfolio with links to evidence and decisions. Any broken input aborts the entire run without hiding older runs. Each row identifies board method, source, scope, capture and cutoff, data quality and separately scoped facts; the view intentionally makes no cross-team story-point sums, rankings or delivery totals. `--no-charts` makes routine batches lightweight. The CLI exits nonzero on failure. CI also builds and installs the wheel into a clean environment, then executes a detail and batch report outside the checkout.

For repeatable automation, use this single command in a local scheduler (Windows Task Scheduler or equivalent) with the working directory set to the repository and its Python environment. Capture fresh read-only MCP evidence separately; this tool does not fetch Jira, schedule external tasks, publish reports or overwrite prior runs. A rerun of old captures is a reproducible historical report, not a fresh status check. Keep private manifests and archives ignored by Git; Pages still uses bundled samples only.

Kanban cumulative flow is an evidence-gated daily-state chart. An independent manifest must verify the selected interval and explicitly attest `inventory.board_membership_stable: true` (all relevant issues remain in the same board scope during their lifetime within the interval). The existing canonical Kanban model does not represent board membership changes. If that cannot be established, or an unmapped day-end status occurs, the CFD is withheld rather than invented. The chart is daily backlog/WIP/Done at the UTC day-end cutoff, not cumulative delivery count: a reopen may reduce Done. Up to 366 daily observations are supported. Existing cycle-time and throughput rules are unchanged.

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
    K[Optional lifecycle JSON] --> L[Validate and replay transitions]
    L --> I
    L --> J
    G --> H[Jinja2 and Plotly HTML report]
    G -->|synthetic ReportRun results only| O[Executive overview]
    O -->|relative links| H
```

The Python adapter reads a canonical JSON export from a file or stdin. It does **not** connect to Jira or invoke MCP itself. The Copilot agent retrieves issues using the read-only Atlassian tools available in its session. Keep those responsibilities separate.

## Technology

- Python 3.10+
- Atlassian Jira MCP for live, permission-scoped retrieval
- Jinja2 for self-contained HTML
- Plotly for interactive offline charts (one embedded JS bundle per report)
- pytest for tests

The Python engine does not need pandas, requests, or python-dotenv; Plotly renders precomputed data.

## Repository layout

```text
.github/
  agents/sprint-reporter.agent.md
  copilot-instructions.md
config/teams.example.json
data/sample/issues.json
data/sample/history.json
src/sprint_agent/
  cli.py
  data_processor.py
  insights.py
  jira_client.py
  common_metrics.py
  metrics.py           # Scrum metrics
  kanban_metrics.py
  history.py           # validate and reconstruct lifecycle events
  historical_metrics.py # sprint/flow calculations from history
  charts.py            # presentation over calculated data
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
python main.py --source sample --project FLOW --from 2026-12-01 --to 2026-12-14 --output data/private/flow-report.html
```

Kanban uses inclusive UTC calendar dates (`YYYY-MM-DD`). Do not supply `--sprint` in Kanban mode, or date flags in Scrum mode. For the synthetic FLOW example expect **12 snapshot issues, 4 WIP, 3 known period completions, 1 blocker and 1 unmapped status**. A missing resolution date and a reopened issue are intentionally present to demonstrate data-quality warnings.

Reports appear in `output/index.html`. Sample sprint IDs are `1401`–`1403` for ORB and `801`–`803` for NOVA.

## Portfolio demo

The Phase 3 leadership view links to six Scrum reports and one Kanban report. Start with the coverage table, expand data quality notes, then use the team links to inspect individual reports. Two offline Plotly charts show Orbit delivery by sprint and Flow age at cutoff.

- **Scope**. The builder explicitly selects Orbit 1403 and Nova 803, plus Flow for December 1 through 14 UTC. Sprint IDs are selectors, never timestamps. Snapshot Done counts use each team's configured completion rules. There is no synchronized capture time, common reporting period or portfolio total.
- **Scrum**. The bars count issues. Delivery includes qualifying mid-sprint additions. Orbit delivered two issues, only one from its original four. The estimate warning appears when fewer items have estimates than deliveries. Compare velocity only within a team. Nova lacks lifecycle evidence, so its dates and historical results remain unavailable. Neither Scrum configuration defines WIP.
- **Kanban**. Flow has four current WIP items in the supplied snapshot and five at the historical cutoff. FLOW-309 finished after that cutoff. The overview flags unmapped statuses and identifies the oldest historical WIP item by elapsed days since first entering WIP. It uses the same ordered ages and cycle-time sample as the detail report.

Build and open the demo locally after installing the project:

```powershell
python scripts/build_demo.py --output dist
```

Open `dist/index.html` in a browser. The demo always reads bundled synthetic issue/history fixtures and example team configuration; it never accepts live Jira exports. Individual reports are larger because Plotly's JavaScript is embedded for offline viewing.

GitHub Actions runs pytest and checks the demo build on Python 3.10 and 3.12 for PRs and pushes to `master`. Download the `sprint-intelligence-demo` artifact from a successful CI run. To host it on GitHub Pages, configure **Settings → Pages → Source → GitHub Actions**, then run **Deploy demo to GitHub Pages**. The workflow builds only synthetic data and deploys from `master`.

## Connecting Codex to personal Jira

In Codex, connect the Atlassian plugin using a personal account and authorize only the personal test site. Alternatively register the HTTPS endpoint from [Atlassian's MCP setup guide](https://support.atlassian.com/atlassian-ai-gateway/docs/how-to-upgrade-from-atlassian-mcp-v1-to-atlassian-mcp-v2/) using [Codex MCP configuration](https://developers.openai.com/codex/mcp/).

```powershell
codex mcp add atlassian --url https://mcp.atlassian.com/v2/mcp
codex mcp login atlassian
codex mcp list
```

Start a fresh Codex session in VS Code and inspect its tools. A Copilot agent definition alone does not register a Codex server. Verify authentication with a single read-only JQL search restricted to the approved personal site and project (for example, `project = SCRUM ORDER BY key ASC`, limit 1). Stop if site isolation cannot be confirmed. A successful search proves only issue access.

The Phase 4 validation used a personal board capture. Check the approved scope and field configuration again for each fresh export.

1. Confirm board 1 belongs to the personal SCRUM project and its filter stays in scope. Read column mappings, estimation configuration and field metadata. Match the configured estimation field by ID, preserve zero and use null for unknown points. Never guess a custom field ID. Map issue key, project key, status name and verified sprint ID/name into the snapshot contract below. Omit personal identities.
2. Follow each operation's next token or start/total through board issues, sprint lists and per-issue changelogs. Check totals, duplicate IDs and gaps, including issues removed from sprints. Capture actual start and completion timestamps, not scheduled ends.
3. Starting at a consistent export cutoff, reverse complete changes newest first using prior values for status, sprint ID sets and estimates. Verify each after-value before undoing it. Record the resulting creation state as initial, then emit chronological after-values, grouping simultaneous fields. Replay forward and reconcile against the export. Unresolved order, missing creation evidence, partial pages or unknown membership invalidate completeness.
4. Reconcile selected issues against sprint boundaries or the Kanban period. Withhold board-wide claims when scope is uncertain. For partial evidence use the snapshot CLI without history. Keep exports under ignored `data/private/`. Never publish a live report.

## Jira MCP workflow

1. Select the configured project, board type, and scope (Scrum sprint or Kanban date window). Ask if ambiguous.
2. Use only Jira MCP read/search operations available in the active VS Code session, within the user's permissions. Retrieve the requested board's issues using its authorized scope and page through results until complete. For Kanban include all relevant current open issues regardless of creation date and relevant completed issues with resolution timestamps. Do not call a created-date-filtered list "board WIP"; note any omitted records or incomplete pagination.
3. Normalize the retrieved fields to the canonical contract above and save the issue array as JSON. Preserve sprint identity for Scrum; Kanban does not require it.
4. Configure the project in a copy of the example teams file.
5. Run the same Python pipeline:

```powershell
# Scrum
python main.py --source jira --jira-data data/private/mcp-export.json --project YOUR_PROJECT --sprint YOUR_SPRINT --config config/teams.json --output data/private/scrum-report.html
# Kanban
python main.py --source jira --jira-data data/private/mcp-export.json --project YOUR_PROJECT --from 2026-12-01 --to 2026-12-14 --config config/teams.json --output data/private/flow-report.html
```

The adapter accepts `--jira-data -` to read a canonical JSON array from stdin. It does not interpret arbitrary Jira API/MCP response envelopes or fetch additional pages. Retrieval and canonical mapping remain the Copilot agent's responsibility.

Reporting is read-only. Do not create, edit, transition, comment on, or delete Jira issues. Never put credentials or tokens in source files or exports.

## Phase 2 — evidence-based lifecycle analytics

Snapshot data alone cannot prove previous workflow states, commitments or cycle times. The CLI now accepts a separate, optional versioned lifecycle export. Sample mode automatically uses `data/sample/history.json`; live Jira mode must explicitly supply `--history-data`.

```powershell
# Orbit: three closed sprints, commitment, scope changes, interactive burnup
python main.py --source sample --project ORB --sprint 1403 --output output/orbit-history.html
# Flow: date-bounded throughput, historical WIP, cycle time and aging
python main.py --source sample --project FLOW --from 2026-12-01 --to 2026-12-14 --output output/flow-history.html
# Snapshot-only, compact HTML (neither history nor Plotly)
python main.py --source sample --project ORB --sprint 1403 --no-history --no-charts
# Authorized personal Jira, once an evidence-complete canonical history export exists
python main.py --source jira --project YOUR_PROJECT --sprint YOUR_SPRINT --config config/teams.json --jira-data data/private/mcp-export.json --history-data data/private/lifecycle-export.json --output data/private/scrum-report.html
```

For live Kanban, replace `--sprint` with `--from` and `--to`. The `--no-charts` flag independently disables Plotly while preserving metric tables. Missing project history, a false completeness assertion, insufficient date coverage, or a missing supplied issue key causes historical metrics to be withheld; malformed lifecycle data fails explicitly. Snapshot reporting stays available if history is absent or incomplete.

### Canonical lifecycle contract (schema version 1)

The exporter must provide the initial state at creation and every subsequent relevant change, sorted in strictly increasing UTC-convertible, timezone-aware ISO timestamps. Multiple changes at one timestamp must be combined into one atomic event. Each event supplies only changed fields; omitted fields retain their previous values. Story points are numbers or null. Scrum's `sprint_ids` are **effective membership at that instant**, not Jira's current field containing historical sprint IDs. Include issues removed from the sprint and issues completed before the selected period if they are part of the scoped history.

Illustrative synthetic structure:

```json
{
  "schema_version": 1,
  "projects": [{
    "project_key": "ORB", "board_type": "scrum", "complete": true,
    "as_of": "2026-10-17T09:00:00Z",
    "sprints": [{
      "id": 1403, "name": "Orbit Sprint 16", "closed": true,
      "start": "2026-10-03T00:00:00Z", "end": "2026-10-16T20:00:00Z"
    }],
    "issues": [{
      "key": "ORB-108", "created_at": "2026-09-29T09:00:00Z",
      "initial": {"status": "To Do", "story_points": 5, "sprint_ids": [1403]},
      "events": [
        {"at": "2026-10-05T09:00:00Z", "status": "In Progress"},
        {"at": "2026-10-13T09:00:00Z", "status": "Done"}
      ]
    }]
  }]
}
```

Set `complete: true` only when the requested board scope, initial states, relevant issue membership and changelog pagination are established. The engine can validate schema/ordering and check supplied snapshot keys, but cannot independently verify the exporter's completeness assertion. If the full history is not obtainable, set `complete: false` or omit the history file. Kanban does not require sprint windows or story points. Scrum windows require the actual start, explicit `closed` flag, actual close time for closed sprints, or planned end for active sprints (partial analytics are as of export, even if overdue).

### Formulas and charts

| Metric | Evidence and calculation |
|---|---|
| Scrum commitment | Issues in the sprint at its actual start, with known estimates at that time. |
| Scrum delivered / velocity | Issues in scope and Done at cutoff whose final Done entry occurred in scope during that sprint. Initial Done items and issues completed outside the sprint are excluded. Closed-sprint chart compares known committed and delivered points, showing coverage; falls back to issue counts if nobody is estimated. |
| Scope change | Count membership additions/removals and estimate changes while in scope. Repeated changes count as events. |
| Burnup | Event-based step chart of total member count and Done-within-scope count over time. Done can decrease on removal or reopening. This differs from delivered velocity. |
| Historical throughput | Count distinct work items Done just before the exclusive end boundary, whose final Done entry is inside the chosen date range. Reopen/recomplete counts at most once. Seven-day buckets start at the requested start date. |
| Cycle time | Elapsed calendar days from first configured WIP entry to final Done entry for completed items. Includes rework; missing WIP start is excluded, not zero. Show observed median and nearest-rank P85 with sample count. |
| Work item age | Elapsed calendar days from first WIP entry to period cutoff for items in a WIP status at that cutoff, including reopened work. |
| Historical WIP | Count items whose reconstructed status at cutoff is in configured WIP statuses. Unmapped statuses are shown separately. |

Scrum start/end boundary events are inclusive at start/close; delivery transitions must be strictly after start. Kanban UTC date windows include the full end date by evaluating state immediately before the next day at midnight. No historical metrics are inferred from the current snapshot's status or resolution date alone.

**Reproducible sample checks:** Orbit sprint 1403 has 4 committed, 2 delivered, 1 added, 1 removed, 1 estimate change; known committed points 13 and known delivered points 5 (1 of 2 delivered issues estimated). FLOW's December 1–14 window has 4 historical completions, 5 historical WIP, 5.81-day median cycle time and 6.00-day P85. Contrast with the Phase 1 snapshot's 3 dated completions and 4 current WIP. Nova has no lifecycle fixture; it legitimately renders only 2 snapshot charts.

Common visuals are status distribution and stacked workload. Evidence-available Scrum adds velocity and burnup; Kanban adds weekly throughput, cycle-time scatter and aging bars. Data tables remain available. Predictive models and cumulative flow are deliberately deferred; historical board configuration changes would need additional evidence.

### Jira MCP retrieval (read-only)

Discover the connected MCP's supported operations before use. Obtain the authorized board filter and scope, actual sprint start/close metadata for Scrum, and full relevant issue changelogs. Follow every page (including issue history pages), normalize timestamps and field identifiers, and reconstruct state from creation including removed/reopened items. For example, Atlassian Cloud documents issue changelog and bulk changelog operations: [Jira Cloud REST issue API](https://developer.atlassian.com/cloud/jira/platform/rest/v3/api-group-issues/). API availability does not imply the MCP exposes those operations. Do not guess sprint-field IDs, reconstruct missing transitions from latest values, or mark a partial export complete. A personal test board may be seeded separately with explicit authorization, but report generation never performs writes. Keep Jira exports local and do not commit private data.

## Metrics and limitations

Shared snapshot counts (total, completed, blocked, unassigned) live in `common_metrics.py`. Scrum metrics in `metrics.py` use only the selected sprint's normalized issue records. Completion is completed issues divided by total issues; configured statuses define completion. Story-point totals sum valid estimates only, with coverage counts provided separately. Blockers use the configured blocked statuses. Carryover requires an explicit origin field or a `carryover` label.

**Kanban (`kanban_metrics.py`):** WIP = the count of unique supplied issues whose current status maps to WIP. Backlog, completed, and unmapped statuses are distinct snapshot counts. Known period completions = currently completed issues with a usable resolution timestamp inside the chosen UTC date window. Resolution dates on reopened/non-completed work, missing dates, and inconsistent chronology are excluded and warned about. The report shows usable completion-date coverage. A zero known count is not evidence that there were zero historical completions. All status and workload counts describe the supplied snapshot, not the state as of the period end.

Snapshot metrics intentionally do not infer cycle time, historical throughput, velocity commitments or cumulative flow. The separate Phase 2 history section derives supported metrics only from the canonical lifecycle contract.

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
- Validate board configuration, estimation fields and paginated lifecycle retrieval against a personal Jira board.
- Keep the reporting workflow read-only. Create or modify issues only when separately authorized as personal test-data setup.
