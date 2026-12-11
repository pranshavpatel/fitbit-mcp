# Phone app, coach notes and morning brief

Optional background jobs. On macOS each is a per-user `launchd` agent in
`~/Library/LaunchAgents/com.oomph.*.plist`, installed and removed with one command, with logs in
the data folder (`~/.oomph/*.log`, or `~/.fitbit-mcp/*.log` while that older folder is the one in
use: see [Upgrading](../README.md#upgrading-from-fitbit-mcp)). On Linux, run the same commands from cron or a systemd timer.

## Coach notes

The Today box shows a **COACH** note under the verdict, written in the style of a WHOOP coach:

![Today box with a coach note](demo/today.svg)

```sh
oomph coach --install                         # check every 30 min for a due note
oomph coach run                               # write one now if due
oomph coach run --kind evening --force        # write one now regardless
oomph coach run --kind morning --dry-run      # print what would be sent and the reply; save nothing
oomph coach set note "Deload week."           # your own note
oomph coach show
```

**When a note is due**

| Note | When |
| --- | --- |
| morning | 05:00–12:00, once last night's sleep has synced (or from 10:30), once a day |
| midday | 13:00–16:00, once, if some of today's priorities are still open |
| activity | a workout of 10+ min that ended in the last 4 h, unless a later note already covered it |
| evening | from 21:00, or 90 min before tonight's asleep-by time if that's earlier, but not before 20:00. Until 04:00 it still counts as the previous day. |

**How it's written.** `coach.py` builds a summary of the numbers: Recovery and its drivers,
last night's sleep, strain vs target, today's and this week's workouts, the last 7 days of every
key metric, training load, lifting volume and progress, body weight and nutrition, the journal,
your personal recovery patterns, notes already written today, and `coaching/profile.md`. It sends
that to the `claude` CLI in print mode **with no tools, no MCP servers and no saved session**:

```sh
claude -p --tools "" --strict-mcp-config --no-session-persistence --system-prompt "<coach rules>"
```

Claude only returns text: at most ~75 words, leading with what matters, with 1–2 concrete actions.
It won't suggest running or jumping during an impact spike, and points you to a clinician for
anything worrying. The note goes to `coaching/notes.json`. If the CLI is missing or fails, the box
shows a rule-based note marked "auto".

The summary goes to Anthropic each time, like anything you ask Claude. Leave out sections in
`coach.context()` if you'd rather not share them.

## Daily priorities

```sh
oomph priorities                               # asks for today's top 3 (morning) or how they went (evening)
oomph priorities set "ship the report" "pull day" "call mom"
oomph priorities done 1 | some 2 | missed 3    # mark one
oomph priorities reflect "phone in the other room helped"
oomph priorities show [yesterday]
```

- **Morning:** the first time you run `oomph` in a terminal between 04:00 and 14:00 with no
  priorities set, it asks for up to three. Press Enter on the first one to skip, and it won't ask
  again that day.
- **Evening:** from 19:00 (until 04:00) it asks how each one went: *done*, *some progress* or *not
  today*, plus what helped or got in the way.
- **Turning it off:** `"priorities_prompt": false` in `stats.json`, or `OOMPH_NO_PROMPT=1`.
- **Where they show up:**
  - the Today box (● done · ◐ some · ✕ not today · ○ open) and the phone app's Today and Log tabs;
  - `--section journal`, which adds a 7-day record;
  - the 9 a.m. brief, which nudges you when none are set.
- **The coach uses them:**
  - The morning note says when to tackle the hardest one given your recovery.
  - A **midday check-in** (13:00–16:00, only if some are still open) picks the next one and suggests
    a time block.
  - The evening note asks how they went and turns anything missed into one small step for tomorrow.

Stored in `~/.oomph/priorities.json`.

## Morning brief

```sh
oomph brief --install          # daily, 30 min after wake_anchor (or "brief_time" in stats.json)
oomph brief --install 07:45
oomph brief                    # now: sync, write the morning coach note if due, notify
oomph brief --print            # print instead of notifying
oomph brief --status | --uninstall
```

The notification shows *Recovery · Sleep score · hours asleep* as the title. The body is the
morning coach note when there is one; otherwise it's the strain target, the next split day and
its freshness, tonight's asleep-by time, and muscles under 10 sets. A Mac that was asleep at the
scheduled time runs the brief when it wakes. macOS may ask you to allow notifications from Script
Editor the first time.

## Phone app

```sh
oomph web --install            # run the app on 127.0.0.1:8787 in the background (+ keep /terminal fresh)
oomph app                      # or run it in the foreground
oomph web --status | --uninstall
```

| Today | Sleep | Training | Log | Trends |
| --- | --- | --- | --- | --- |
| <img src="demo/app_today.png" width="150"> | <img src="demo/app_sleep.png" width="150"> | <img src="demo/app_train.png" width="150"> | <img src="demo/app_log.png" width="150"> | <img src="demo/app_trends.png" width="150"> |

- **Today**: Recovery, Strain and Sleep rings, the verdict, the coach note, HRV, resting HR,
  sleep and steps with 14-day trends, *Needs attention* and tonight's plan.
- **Sleep**: score and its four parts, stages, need and debt, 14 nights of bed & wake times, and
  the sleep experiment.
- **Training**: split queue, muscle freshness (least recovered first), hard sets per muscle vs
  10–20, 1RM progress, the last 7 days of workouts, training load and impact minutes.
- **Log**: journal habits as *Done / Missed* and *Avoided / Slipped* buttons (tap again to clear),
  a note, and a lift box that takes the same text as `oomph lift` (`bench 3x8@60 row 4x10@50`),
  with recent exercises as chips and an undo. Today or yesterday.
- **Trends**: this week vs last, 28 days of recovery, HRV and resting HR against your normal
  range, strain, sleep, what drives your recovery, and weight.

The **Sync** pill at the top starts a Google sync. The app also refreshes whenever you open it or
switch tabs after logging. The old terminal-style page is still at `/terminal`.

**How it works.** `appserver.py` is a small standard-library HTTP server. It serves the app (plain
HTML/CSS/JS in `.claude/skills/stats/app`, no build step and no external requests), the model as
JSON (`/api/model`, the same numbers as `oomph --json`), and a few write endpoints for the
journal and lift log. It listens on **127.0.0.1 only**. Writes require a JSON body and an
`X-Oomph` header, which another website open on your phone can't send without a CORS preflight
that the server never approves. A strict Content-Security-Policy blocks inline scripts. Only your
own logs in `~/.oomph` are ever written; the Fitbit database is opened read-only.

**Opening it on your phone** with [Tailscale](https://tailscale.com) (free for personal use):

1. Install Tailscale on the computer and the phone, signed in to the same account.
2. `tailscale serve --bg 8787`. The first time, it gives you a link to enable Serve on your tailnet.
3. Open `https://<computer-name>.<tailnet>.ts.net` in Safari and choose *Share → Add to Home
   Screen*. It opens full-screen like an app.

`tailscale serve` shares it with your own devices only. `tailscale funnel 8787` would make it
public, and that includes the logging endpoints, so anyone with the link could see your data and
write to your journal. Don't do that unless you add your own authentication in front of it.

The computer has to be awake for the app to load. On macOS, `sudo pmset -a womp 1` lets it wake
for network access.

## Removing everything

```sh
oomph coach --uninstall && oomph brief --uninstall && oomph web --uninstall
tailscale serve reset            # if you set it up
```

Your data in `~/.oomph` is left alone. Delete that folder to remove it.
