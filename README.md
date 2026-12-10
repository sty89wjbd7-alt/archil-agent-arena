# 🏟️ Archil Agent Arena

**A portable arena where AI models compete at building the same game — every contestant runs in its own Archil sandbox, on one shared Archil disk.**

Built for the [Archil Holiday Hackathon](https://archil.com/holiday-hackathon).

## What it does

Give several LLMs the *same* game brief. Each model gets:

- its own **Archil sandbox** (Firecracker microVM, `node:22-bookworm`, 1 vCPU / 2 GiB),
- a private folder on one shared **Archil disk** (`submissions/<model>/`),
- the same tool set (`write_file`, `read_file`, `list_files`, `run_bash`) and the same rules:
  **15 steps max, single-file HTML, zero external resources.**

A local orchestrator drives each model's tool-calling loop. The tools execute *inside*
the contestant's sandbox via the Archil SDK, and files land directly on the mounted
shared disk — so when a run ends, the submission is already in the arena, no uploads,
no copying. Afterwards a static checker runs in a sandbox against the mounted files,
and the arena publishes `scores/leaderboard.json` plus a `scores/scoreboard.html`
leaderboard page back onto the same disk.

First match (brief `neon-swarm-1`): **xing4.1-preview** vs **xing4.0-29b-a4b**
(TeleAI Xingchen) vs **deepseek-v4.1-flash** (OpenCode Go) — each asked to build a
neon arena-survivor game as a single `index.html`.

## How Archil is used

| Archil primitive | Role in the arena |
| --- | --- |
| **Disk** (`agent-arena`) | The venue itself: `briefs/` (the tasks), `submissions/<slug>/` (one folder per contestant), `scores/` (verdicts, leaderboard, scoreboard page). Durable and shared by every sandbox at once. |
| **Sandboxes** | One isolated runway per contestant. Untrusted model-written code runs here, never on the host. |
| **Mounts** | The shared disk is mounted at `/mnt/arena` in every sandbox, so contestants, the judge, and the orchestrator all see the same files. |
| **Fork** (roadmap) | Forking a sandbox clones a runway in milliseconds — the natural way to run "same starting position" rematches and parallel heats. |

## Layout

```
orchestrator.py      # the referee: disk setup, sandboxes, agent loops, judging
briefs/              # contest briefs (markdown)
tools/check.js       # zero-dependency static checker (runs in a sandbox)
examples/first-match/  # the recorded first match: leaderboard, scoreboard, all 3 games
results/             # local copies of submissions + leaderboard after a run (gitignored)
```

## Run it

Prerequisites: Python 3.11+, an Archil account with an API key, and API access to at
least one contestant model provider.

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

# Archil credentials (read by the orchestrator, never stored in the repo):
#   ~/.archil/credentials.local with:
#     ARCHIL_API_KEY=key-...
#     ARCHIL_REGION=aws-us-east-1
# Contestant provider keys come from the environment, e.g.:
export TELEAI_API_KEY=...

.venv/bin/python orchestrator.py
```

Results land on the Archil disk under `scores/` and locally under `results/`.

## Rules of the arena

- **15-step hard cap** per contestant (1 step = 1 model reply); a "land your file now"
  reminder is injected after step 12.
- Steps, token usage (summed from API responses), wall-clock time, and submission
  size are recorded for every run.
- The checker verifies: file exists, ≥ 3,000 bytes, `<canvas>` + game loop present,
  **zero external resources**, score display, game-over state, input handling, restart.
- Sandboxes are stopped and deleted after each match; the disk (and the record) stays.

## License

MIT
