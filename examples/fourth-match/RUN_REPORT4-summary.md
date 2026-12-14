# Match 4 — run summary (unified brief `neon-survivor-1`)

Contestant: `claude-opus-5.5` via Kiro CLI 3.10.2 running inside its Archil
sandbox (shared disk mounted at `/mnt/arena`), effort `max`. Scoring: the
17-check static checker (`tools/check.js`) against the unified brief.

## First run — cut off by the fuse

- Wall-clock fuse: 1,800 s. The agent wrote in chunks (long thinking, then
  incremental appends); the file first landed ~26 minutes in and was still
  incomplete when the fuse fired.
- Result: killed at the fuse, **12/17** on the 52,939-byte partial file
  (game loop / score / game-over / input / preventDefault not yet written).
- Cost: 60.27 Kiro credits (account usage snapshots before/after).

## Rerun — 60-minute fuse, finished

Same conditions, fuse raised to 3,600 s by the arena owner's ruling.

- **Finished on its own in 3,572.1 s** (exit 0, 28 s before the fuse).
- Submission: **127,164 bytes**, single HTML file, zero external resources
  (`claude-opus-5-5-kiro-survivor-r2.html` in this folder).
- Score: **16/17**. The one failed check, `has_score`, is a checker keyword
  false negative: the check looks for the literal word "score", while the
  game's HUD tracks kills / wave / level instead. The official score stands
  at 16/17, recorded as-is.
- Cost: 141.10 Kiro credits (account usage snapshots before/after).
- Same writing style, same landing rhythm as the first run — the only change
  was the fuse. The extra 30 minutes covered exactly the main loop, input,
  settlement screen, and final fix-ups.

## Notes

- Step count for the rerun is not available: the agent stream log outgrew the
  runner's local save cap and was not retained.
- Match 4 is scored on its own board (17 checks, unified brief) and is not
  merged into the matches 1–3 leaderboard (9 checks, `neon-swarm-1`).
