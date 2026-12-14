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

## Match 2 — the agent moves into the sandbox (Kiro CLI)

The second match runs the same brief in a different mode: instead of a local
orchestrator driving tool calls, the contestant's agent lives **entirely inside
its Archil sandbox**.

- The official **Kiro CLI 3.10.1** is installed in the sandbox
  (`curl -fsSL https://cli.kiro.dev/install | bash`) and authenticated headlessly
  with an API key injected as a sandbox environment variable (`KIRO_API_KEY`) —
  no browser login, no stored credentials on disk.
- The shared disk is mounted at `/mnt/arena`; the agent works in
  `submissions/claude-haiku-5-5-kiro/` with its own built-in tools and writes
  `index.html` directly onto the disk.
- Model: `claude-haiku-5.5` — the id **verbatim from the sandbox-side CLI
  catalog** (`kiro-cli chat --list-models`). Note the catalog uses the dot form
  (`claude-haiku-5.5`); the hyphen form (`claude-haiku-5-5`) belongs to a
  different channel's registry. Copy ids from the catalog, never from memory.
- Effort `high`. kiro-cli has no step-cap knob, so the run is bounded by a
  20-minute wall-clock fuse and its steps are counted afterwards from the
  ACP stream log: **4 model turns (3 tool calls)** — read the brief, write the
  whole game in one file write, verify, summarize.
- The run executes as a managed sandbox process (`sandbox.processes`), which is
  the Archil primitive that survives across exec calls — shell-backgrounded
  jobs do not.
- Result: **9/9 checks, 21,749 bytes, 180.6 s wall clock.** Kiro meters cost in
  credits, not tokens: account usage snapshots taken immediately before and
  after this solo run differ by **0.27 credits** (the run's own metering
  metadata says 0.2642 credits).

See `run_kiro.py` for the runner and `examples/second-match/` for the record.

## Match 3 — opus, same channel, top of the board

The third match repeats the match-2 mode with the flagship: Kiro CLI in-sandbox,
model `claude-opus-5.5`, effort `max` (the highest of the CLI's five tiers).

- Result: **9/9 checks, 65,769 bytes, 1,160 s wall clock, 10 steps** (9 tool
  calls + summary turn, counted from the ACP stream log). Three contestants now
  sit at 9/9; opus takes #1 on the submission-size tiebreak.
- Cost: **33.34 credits** (account usage snapshots taken immediately before and
  after the run; the run's own metering metadata agrees).
- Run shape: ~14 minutes of max-effort thinking before the first file write,
  then two fix-and-retest rounds — including a self-built Node headless test
  harness (fake canvas/audio) that no earlier contestant wrote.
- Why it matters: on a different channel (an OpenCode plugin route), opus-5.5
  had twice died mid-stream on long max-effort turns. On the official CLI
  channel it sustained a 1,119-second single thinking turn and finished
  cleanly — the truncation was a channel problem, not a model problem.

See `run_kiro3.py` for the runner and `examples/third-match/` for the record.

## One brief, two arenas

Matches 1–3 ran on `briefs/neon-swarm-1.md`, a simplified brief written for
this arena. From match 4 on, the arena uses **the same brief as the PC arena's
Q1** — `briefs/neon-survivor-1.md` （霓虹弹幕幸存者： dash with i-frames, XP
gems with magnet pickup, three-choice upgrade cards, ≥3 enemy types,
procedural Web Audio SFX, strict no-external-resources red lines) — so results
are comparable across the two arenas and submissions can be listed side by
side. The checker (`tools/check.js`) grew from 9 to 17 checks to cover the
unified brief's statically verifiable requirements; matches 1–3 keep their
original 9-check records.

## Match 4 — the unified brief, and what a fuse does

Match 4 is the first run on the unified brief `neon-survivor-1`, scored by the
17-check checker, same in-sandbox Kiro CLI mode: `claude-opus-5.5`, effort
`max`.

- **First run:** bounded by a 1,800 s wall-clock fuse. Opus wrote in chunks
  after long thinking; the file first landed ~26 minutes in and was still
  incomplete when the fuse fired — killed mid-write at **12/17** on a
  52,939-byte partial file (60.27 credits).
- **Rerun:** same conditions, fuse raised to 3,600 s. It **finished on its
  own in 3,572.1 s** — 28 s before the fuse — with a complete
  **127,164-byte** single-file game scoring **16/17** (141.10 credits). The
  one failed check, `has_score`, is a checker keyword false negative: the
  HUD tracks kills/wave/level and never uses the literal word "score". The
  official score stands at 16/17, recorded as-is.
- Same writing style, same landing rhythm — the only variable changed was
  the fuse. The extra 30 minutes covered exactly the main loop, input,
  settlement screen, and final fix-ups: on a brief this size, the fuse *is*
  the result.

See `examples/fourth-match/` for the finished game and the run summary.
Match 4 keeps its own 17-check board; it is not merged into the matches 1–3
leaderboard.

## How Archil is used

| Archil primitive | Role in the arena |
| --- | --- |
| **Disk** (`agent-arena`) | The venue itself: `briefs/` (the tasks), `submissions/<slug>/` (one folder per contestant), `scores/` (verdicts, leaderboard, scoreboard page). Durable and shared by every sandbox at once. |
| **Sandboxes** | One isolated runway per contestant. Untrusted model-written code runs here, never on the host. |
| **Mounts** | The shared disk is mounted at `/mnt/arena` in every sandbox, so contestants, the judge, and the orchestrator all see the same files. |
| **Sandbox processes** | Match 2's in-sandbox agent runs as a managed sandbox process: start it, poll its status, kill it if it overruns — a long-lived agent under full referee control. |
| **Sandbox env** | Per-sandbox environment variables carry the contestant's API key into the sandbox — credentials never touch the shared disk or the repo. |
| **Fork** (roadmap) | Forking a sandbox clones a runway in milliseconds — the natural way to run "same starting position" rematches and parallel heats. |

## Layout

```
orchestrator.py      # match 1 referee: disk setup, sandboxes, agent loops, judging
run_kiro.py          # match 2 runner: installs Kiro CLI in a sandbox and runs it in-sandbox
run_kiro3.py         # match 3 runner: same in-sandbox mode, claude-opus-5.5 at max effort
briefs/              # contest briefs (markdown)
tools/check.js       # zero-dependency static checker (runs in a sandbox)
examples/first-match/  # the recorded first match: leaderboard, scoreboard, all 3 games
examples/second-match/ # the recorded second match: combined leaderboard, scoreboard, the Kiro game
examples/third-match/  # the recorded third match: combined leaderboard, scoreboard, the opus game
examples/fourth-match/ # match 4 (unified brief, 17 checks): opus survivor game + run summary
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
  reminder is injected after step 12. In-sandbox contestants (match 2) run under a
  20-minute wall-clock fuse instead, with steps counted from the agent's stream log.
- Steps, token usage (summed from API responses), wall-clock time, and submission
  size are recorded for every run.
- The checker verifies: file exists, ≥ 3,000 bytes, `<canvas>` + game loop present,
  **zero external resources**, score display, game-over state, input handling, restart.
- Sandboxes are stopped and deleted after each match; the disk (and the record) stays.

## License

MIT
