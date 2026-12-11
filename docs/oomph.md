# Oomph reference

`oomph` draws your data from `~/.oomph/fitbit.sqlite3` (opened read-only) as a terminal
dashboard. A setup from before the rename keeps using `~/.fitbit-mcp` until `~/.oomph` has a
database of its own. In an interactive terminal it first syncs through the MCP server's own code if the last
sync is over 30 minutes old (`OOMPH_SYNC_MAX_AGE`).

Install it with `sh bin/install-oomph.sh`, or run it directly:
`uv run --script .claude/skills/stats/scripts/dashboard.py`.

## The dashboard

```sh
oomph                         # Today box, then every area in its own box
oomph --width 120 --no-color  # fixed width, plain text (for pasting)
oomph --date 2026-10-01       # a past day
oomph --days 42               # longer trend charts (14–90)
oomph --period week|month     # averages vs the previous week / month
oomph --json                  # the computed model: every number the boxes show
oomph --sync / --no-sync      # always / never sync first
```

From 140 columns, the boxes sit in two columns: recovery on the left, training on the right.
Below that it's one column, at most 100 wide.

### Sections (`--section NAME`)

On its own, a section shows its normal box plus an **extended view**: 8 weeks of history instead of 4, and
extra boxes you don't get in the full dashboard:

| Section | Extended view adds |
| --- | --- |
| `sleep` | Hours vs need and sleep score for every night, stages night by night, timing stats (average bed and wake time, spread, weekend vs weekday), sleep-debt balance over 28 nights, best and worst nights |
| `recovery` | A recovery calendar (weeks × days), recovery vs the previous day's strain as a scatter plot |
| `strain` | Activity by hour for 7 days (heatmap), HR zones per day for 14 days, weekly totals for 8 weeks |
| `workouts` | An 8-week workout calendar, totals per activity type |
| `freshness` | *Ready when*: when each muscle is back to 80 % |
| `lifting` | Hard sets per muscle for 6 weeks (heat table), 1RM progress chart per lift |
| `training` | Weekly totals and *Ready when* |
| `journal` | 30-day rate, current and best streak per habit |
| `insights` | Every morning as a dot, with vs without each habit |


| Section | Shows |
| --- | --- |
| `today` | Rings (Recovery, Strain, Sleep), the verdict, the coach note, your priorities, key numbers with 14-day trends, *Needs attention* and *Today's plan* (a checklist: bedtime, next lift, steps, strain) |
| `sleep` | Sleep score and its four parts, stage timeline, need and debt, 14 nights of bed & wake times, plus the sleep experiment |
| `recovery` | What moved today's Recovery, HRV and resting-HR trends, respiration, SpO₂, skin temperature, VO₂ max |
| `insights` | What drives *your* recovery: habits vs next-morning Recovery |
| `journal` | A day-score row, then a 14-day grid per habit where green means on track (did a habit to do, skipped one to avoid) and red off track; weekly totals per group; the latest note |
| `freshness` | Muscle cards with pixel icons, most recovered first (`--sort freshness`: least recovered first), each with when it's ready again |
| `lifting` | Hard sets per muscle vs 10–20/week, per-lift 1RM progress and PRs |
| `training` | Split queue as readiness bars, the training-load gauge (your zone drawn thick), running/impact minutes per week against your limit |
| `workouts` | A 7-day timeline of when you trained, textured by intensity; time by activity; key sessions, records and your HR zones |
| `strain` | Strain vs target, 28 days of strain colored in range / below / above each day's target, steps and activity by hour |
| `week` | This week vs last for 10 metrics: a % change bar from a shared center line, green better / amber worse |
| `body` | A lean-bulk pace gauge, weigh-ins against a lean-bulk corridor that starts from your weight 4 weeks ago |
| `logs` | Symptom/mood logs status |

![Training plan](demo/training.svg)

## Logging

### Lifts

```sh
oomph lift bench 3x8@60 row 4x10@50              # today
oomph lift yesterday squat 5x5@100 rdl 3x8@80     # or a YYYY-MM-DD date
oomph lift incline db press 1x12@40lb 2x10@45lb   # one group per weight; lb is converted
oomph lift pullups 3x8 dips 3x12                  # no @ = bodyweight
oomph lift                                        # show today's log
oomph lift undo                                   # remove today's last entry
```

Exercise names are matched loosely: aliases (`ohp`, `rdl`, `pulldown`), plurals, and equipment
prefixes (`cable`, `machine`, `db`). Each exercise maps to primary and secondary muscles in
`scores.EXERCISES`. Add yours there.

### Split tags

If you don't log sets, tell Oomph what a Fitbit strength session trained:

```sh
oomph tag yesterday pull
```

Untagged lifts after `split_anchor` follow your split rotation and are marked "assumed".

### Journal & habits

```sh
oomph journal                                   # asks each habit (y / n / Enter to skip), then a note
oomph journal +mobility -junk-food note "hot room, slept badly"
oomph journal yesterday -alcohol                # before noon the default day is already yesterday
oomph journal show
oomph journal habits                            # the list and keys
```

`+` = did it, `-` = didn't, and the start of a key is enough. Define habits in `stats.json`
(`good: true` to do, `false` to avoid, `null` to just track).

### Food

```sh
oomph food add "southwest veggie wrap" 500 p=20 c=69 f=17 meal=lunch at=12:30
oomph food                         # today's entries and totals
oomph food undo                    # remove the last one
```

kcal comes first, then grams of protein (p), carbs (c) and fat (f), usually estimates. Body & nutrition shows
**Food today**: calories eaten vs burned (│ marks a lean-bulk day, burned + 250 kcal) and protein vs
1.6–2.2 g per kg of body weight. Claude can estimate and log a meal you describe.

### Priorities

```sh
oomph priorities                                 # set (morning) or review (evening)
oomph priorities set "…" "…" "…"                 # today's top 3
oomph priorities done 1 | some 2 | missed 3      # how each one went
```

`oomph` asks for them on its own in the morning and evening. See
[automation.md](automation.md#daily-priorities).

## Automation

| Command | What it does |
| --- | --- |
| `oomph insights` | Claude reads every stat and returns actionable insights in two boxes: **Today** and **Past 7 days**, each a finding with its numbers plus one action (`--last` reprints, `--dry-run` shows what is sent, `--json`). Falls back to rule-based insights without the `claude` CLI. Measured in [coach-eval.md](coach-eval.md) |
| `oomph insights --workout` | A detailed review of your most recent workout: every exercise against the last time you did it and your best (estimated 1RM, PRs, where reps dropped off), a weight × reps target for next time, and tips on weekly volume, freshness and recovery. Upbeat when the session went well, constructive when it didn't. Uses your logged sets plus the Fitbit session's HR and strain. `--last` reprints, `--dry-run` shows what is sent. Rule-based without the `claude` CLI |
| `oomph coach run` | Writes a Claude coach note if one is due (`--kind`, `--force`, `--dry-run`) |
| `oomph coach set <kind> "text"` / `show` | Save your own note / list today's |
| `oomph coach --install` | Check every 30 min for a due note (launchd) |
| `oomph brief [--print]` | Sync, then a macOS notification with today's call |
| `oomph brief --install [HH:MM]` | Run the brief every morning |
| `oomph app [--port 8787]` | Serve the phone app on 127.0.0.1 (view everything, log habits and lifts) |
| `oomph web --install` | Run the phone app in the background and keep the terminal-style page (`/terminal`) fresh |
| `oomph --html [PATH]` | Write the terminal-style dashboard as one HTML page |

All `--install` commands have `--uninstall`, and `brief` and `web` also have `--status`. Details:
[automation.md](automation.md).

## Environment variables

| Variable | Default | Meaning |
| --- | --- | --- |
| `OOMPH_HOME` | `~/.oomph` (an existing `~/.fitbit-mcp` until `~/.oomph` has a database) | Data home |
| `OOMPH_TZ` | your computer's zone | Display timezone (or `"timezone"` in stats.json) |
| `OOMPH_SYNC_MAX_AGE` | `30` | Minutes before an interactive run syncs |
| `NO_COLOR` | unset | Plain output |

The names from before the rename (`FITBIT_MCP_*`, `FITDASH_*`) still work; the `OOMPH_*` name wins
when both are set.

`oomph insights` and `oomph insights --workout` both use Claude Haiku, chosen by their evals in
[coach-eval.md](coach-eval.md). To use another model, set `"insights_model"` or `"workout_model"` in
`stats.json` (`"sonnet"`, `"opus"`, or `"default"` for the Claude CLI's default). The coach notes
aren't covered by an eval yet, so they use the Claude CLI's default model.
