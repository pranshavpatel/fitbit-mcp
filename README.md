# Oomph

[![tests](https://github.com/pranshavpatel/oomph/actions/workflows/tests.yml/badge.svg)](https://github.com/pranshavpatel/oomph/actions/workflows/tests.yml)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue)
[![License](https://img.shields.io/github/license/pranshavpatel/oomph)](LICENSE)

**Get your daily oomph.** Your Fitbit / Google Health data on your own machine: a WHOOP-style
dashboard with recovery, strain, sleep, muscle freshness, a lift log, habit tracking and an AI coach,
plus a read-only MCP server so Claude can work with your data.

<sub>Formerly `fitbit-mcp` and `fitdash`. Existing setups keep working: see [Upgrading](#upgrading-from-fitbit-mcp).</sub>

![The full Oomph dashboard](docs/demo/dashboard.svg)

<sub>All screenshots are generated from synthetic data by [`docs/demo/make_demos.py`](docs/demo/make_demos.py).</sub>

## Highlights

- **An MCP server evaluated like a production one.** A real model drives the real stdio server
  through 40 synthetic workflows: connect, import, page through results, summarize, export, and a
  consented delete. Deterministic graders check the answer, the tool trace, the database and the
  exported file. The eval traced 3 unapproved deletions in 120 trials to the server's own error
  message. After the fix there are **0 critical failures**, and Haiku gets **116/120** right (107
  before), Sonnet **120/120**. It also caught a 46,000-token page that Claude Code would have
  truncated. [Results and method](docs/mcp-eval.md)
- **An LLM coach with its own eval.** 42 scenarios (red recovery, high load, a flagged knee…) and
  17 checks for grounding, safety and specificity. A prompt rewrite took held-out replies passing
  every check from **42–47 % to 83–89 %**, mean of 3 trials. It also showed Haiku matching Opus at
  **1/24 of the cost**, so Haiku is the default. [Write-up](docs/coach-eval.md)
- **Scores checked against WHOOP.** On WHOOP's own inputs, Oomph's Recovery lands **within 8.2
  points out of sample** (14.6 for guessing the average). [Method and limits](docs/validation.md)
- **Read-only and local by design.** `.readonly` OAuth scopes, GET-only remote calls,
  parameterized SQL, redacted logs, all data in `~/.oomph`. 720+ tests on synthetic data;
  CI on macOS and Ubuntu with ruff and mypy.

```mermaid
flowchart LR
    G[Google Health / Fitbit API] -- OAuth, read-only --> M[MCP server<br/>importer · jobs · sync]
    T[Google Takeout] --> M
    M --> DB[(SQLite<br/>~/.oomph)]
    DB --> C[Claude via MCP tools<br/>query · summarize · export]
    DB --> F[oomph<br/>scores · charts · lift log]
    F --> CO[LLM coach<br/>insights · workout review]
    CO -. graded by .-> E[coach eval<br/>scenarios · checks]
    C -. graded by .-> ME[MCP eval<br/>40 workflows · trace and state checks]
    F --> P[phone app over Tailscale]
```

## What's in here

| Part | What it does |
| --- | --- |
| **[Oomph MCP server](docs/mcp-server.md)** | Connects your Google Health (or legacy Fitbit) account read-only, imports your full history into a local SQLite database, keeps it synced, and gives Claude 13 tools to query, summarize and export it. Also imports Google Takeout. |
| **[`oomph`](docs/oomph.md)** | A terminal dashboard on top of that database: Recovery %, Strain 0–21 and Sleep score rings, sleep stages and timing, HRV / resting HR trends, workouts and HR zones, training load, muscle freshness, lifting volume and progress, habits, body weight and more. |
| **[Phone app, coach & brief](docs/automation.md)** | A WHOOP-style phone app (view everything, log habits and lifts) served from your computer over Tailscale; a Claude-written coach note in the morning, after workouts and in the evening; and a 9 a.m. notification. |
| **[Claude Code skills](.claude/skills)** | `/stats` (sync, show the dashboard, coach) and `daily-health-brief`, so you can just ask Claude "show me my stats" or "I did bench 3x8 at 60". |

## A quick look

| Today: rings, verdict, coach note, key numbers | Muscle freshness from your actual sets |
| --- | --- |
| ![Today box](docs/demo/today.svg) | ![Muscle freshness](docs/demo/freshness.svg) |
| **Lifting: sets per muscle vs 10–20 / week, 1RM progress** | **What drives *your* recovery** |
| ![Lifting](docs/demo/lifting.svg) | ![Insights](docs/demo/insights.svg) |
| **Journal & habits, linked to next-morning recovery** | **Sleep score, stages and 14 nights of timing** |
| ![Journal](docs/demo/journal.svg) | ![Sleep](docs/demo/sleep.svg) |

**`oomph insights --workout`: Claude reviews your latest session, lift by lift** (a real reply to the
synthetic pull day, kept in [`docs/demo/workout_reply.json`](docs/demo/workout_reply.json))

![Workout review](docs/demo/workout.svg)

### Deep dives

Ask for one section and you get an extended view: 8 weeks of history and extra charts, such as
stages night by night, bed & wake statistics, a recovery calendar, recovery vs yesterday's strain,
an hour-by-day activity heatmap, 6 weeks of lifting volume and when each muscle will be ready.

| `oomph --section sleep` | `oomph --section lifting` |
| --- | --- |
| ![Sleep, extended](docs/demo/sleep_extended.svg) | ![Lifting, extended](docs/demo/lifting_extended.svg) |

### The phone app

A WHOOP-style web app served by your own computer and opened over Tailscale. It shows everything
the dashboard does, and you can tap to log habits and lifts.

| Today | Sleep | Training | Log | Trends |
| --- | --- | --- | --- | --- |
| <img src="docs/demo/app_today.png" width="150"> | <img src="docs/demo/app_sleep.png" width="150"> | <img src="docs/demo/app_train.png" width="150"> | <img src="docs/demo/app_log.png" width="150"> | <img src="docs/demo/app_trends.png" width="150"> |

## Quick start

You need macOS or Linux, [uv](https://docs.astral.sh/uv/) and data access through **one** of: an
approved Google Health API project (or the `ghealth` CLI), a working legacy Fitbit app, or a
Google Takeout export. [Which one can I use?](docs/mcp-server.md#1-which-route-can-you-use)

```sh
git clone https://github.com/pranshavpatel/oomph.git && cd oomph
uv sync                              # the MCP server's environment
sh bin/install-oomph.sh              # puts `oomph` in ~/.local/bin
claude                               # approve the "oomph" server when asked
```

Then, in Claude Code:

1. "Connect my Google Health account", then "Import all my history". Claude reports success only
   once the import job has actually finished.
2. "Show me my stats", or run `oomph` in any terminal. It syncs first if the data is over 30 min old.

Want to see it without an account? `uv run --script docs/demo/make_demos.py` builds a synthetic
data home and renders every view.

The step-by-step version, with settings and troubleshooting, is in
**[docs/getting-started.md](docs/getting-started.md)**.

## Everyday use

```sh
oomph                                    # everything: Today box, then every area in its own box
oomph --section sleep                    # one area, extended: 8 weeks + extra charts (recovery, lifting, …)
oomph --period week                      # this week vs last
oomph lift bench 3x8@60 row 4x10@50      # log sets (kg; 25lb for pounds; no @ = bodyweight)
oomph journal +mobility -junk-food note "slept well"
oomph priorities set "ship the report" "pull day" "call mom"   # today's top 3; the coach checks in
oomph insights                           # actionable insights on today and the past week
oomph insights --workout                 # review your latest workout: each lift vs last time, next targets
oomph coach run                          # a Claude-written note if one is due
oomph brief --install                    # a notification every morning
oomph web --install                      # the phone app, running in the background
```

Full reference: [docs/oomph.md](docs/oomph.md).

## How the numbers work

Recovery, Strain and Sleep score use WHOOP-like scales, calibrated on **your** history. They are
not WHOOP's proprietary algorithm. Every formula is plain Python in
[`scores.py`](.claude/skills/stats/scripts/scores.py) and documented in
[docs/scores.md](docs/scores.md). In short:

- **Recovery 0–100 %**: overnight HRV (45 %), resting HR while asleep (30 %) and sleep score (25 %)
  as z-scores against your previous 28 days, through a logistic curve.
- **Strain 0–21**: Banister TRIMP on heart-rate reserve from whole-day heart rate (Active Zone
  Minutes as a fallback), on a log scale.
- **Sleep score**: hours vs need (50 %), efficiency (20 %), consistency (15 %), sleep stress (15 %).
- **Muscle freshness**: a fatigue model with per-muscle half-lives, fed by your logged sets.
- **Insights**: next-morning recovery with vs without each habit (Welch's t). Correlation, not proof.

**How well does it match WHOOP?** Checked on one WHOOP user's export (25 scored days) by feeding
WHOOP's own inputs into Oomph's formula: out of sample, Oomph's Recovery is within 8.2 points of
WHOOP's on average (14.6 for always guessing the average), agrees on green / yellow / red 73 % of the
time and ranks days with r 0.94. A small sample, so read it as a sanity check. Method, limits and a script to re-run it: [docs/validation.md](docs/validation.md).

**How is the AI evaluated?** Two separate evals. The [MCP eval](docs/mcp-eval.md) measures an
assistant using the server's tools end to end. The [coach eval](docs/coach-eval.md) measures the
dashboard's own insights and workout reviews. Both use synthetic data, frozen graders and repeated
trials, and both report their limits.

## Design principles

- **Local first.** Data lives in `~/.oomph`. The server only ever makes read-only (GET and
  read-only query) calls to Google/Fitbit, with `.readonly` scopes.
- **Honest numbers.** Missing days are gaps, not zeros. A score with no inputs shows "—", never a
  guess. Low-wear days don't count as rest days.
- **No free-form SQL.** Every query is parameterized, and the tools expose fixed operations only.
- **Not medical advice.** These are estimates for training and habits. Talk to a clinician about
  anything that worries you.

## Project layout

```text
src/oomph/               the MCP server (OAuth, importer, jobs, store, queries, summaries, Takeout)
tests/                   server tests (synthetic fakes of the Google/Fitbit APIs)
.claude/skills/stats/    the dashboard: scripts/ (dashboard, scores, data, charts, coach, …) and tests/
.claude/skills/stats/evals/  the coach eval: scenarios, graders, prompt versions and saved results
evals/mcp/               the MCP tool-use eval: cases, harness, graders and saved runs
.claude/skills/daily-health-brief/   a lighter one-screen brief
docs/                    guides, plus demo/ (screenshots and the script that makes them)
bin/install-oomph.sh     installs the `oomph` command
.claude/skills/stats/app/  the phone app (HTML/CSS/JS, no build step)
```

More in [docs/architecture.md](docs/architecture.md), including how to add a metric or a section.

## Contributing

Issues and pull requests are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md). Both test suites
run offline on synthetic data:

```sh
uv run pytest                                                                         # server: 172 tests
uv run --no-project --with rich --with pytest pytest .claude/skills/stats/tests       # dashboard: 566 tests
```

## Upgrading from fitbit-mcp

The project was renamed from `fitbit-mcp` (with the `fitdash` dashboard) to Oomph. Nothing is moved
or deleted:

- Your data folder `~/.fitbit-mcp` keeps being used in place until `~/.oomph` has a database of its
  own, so an empty or partly set-up `~/.oomph` never hides your data. To switch for good while
  `~/.oomph` doesn't exist yet, stop the background agents and run `mv ~/.fitbit-mcp ~/.oomph`
  (if it does exist, move its files into `~/.fitbit-mcp` first, then remove it and move).
- `FITBIT_MCP_*` and `FITDASH_*` environment variables still work; the `OOMPH_*` name wins when
  both are set.
- `sh bin/install-oomph.sh` installs `oomph` and keeps `fitdash` as an alias. The `fitbit-mcp`
  server command still works too.
- Re-run `oomph web --install`, `oomph coach --install` or `oomph brief --install` once to replace
  the old `com.fitdash.*` background agents with `com.oomph.*` ones.
- The MCP server is now called `oomph` in `.mcp.json`, so Claude's tools are `mcp__oomph__*`.

## License

[MIT](LICENSE). Fitbit and Google Health are trademarks of Google. WHOOP is a trademark of WHOOP,
Inc. This project isn't affiliated with any of them.
