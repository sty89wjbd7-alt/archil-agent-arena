#!/usr/bin/env python3
"""Archil Agent Arena — match 3: Kiro CLI contestant (claude-opus-5.5), fully in-sandbox.

- Official kiro-cli installed inside an Archil sandbox (no OpenCode, no plugin).
- Auth: KIRO_API_KEY env var injected as sandbox env (headless API-key auth).
  The key is supplied to this process via the KIRO_API_KEY environment
  variable (fetched from the PC's pk-env kiro env file by the launcher);
  it is never printed, logged, or written to disk/repo.
- The agent runs in /mnt/arena/submissions/claude-haiku-5-5-kiro on the
  shared agent-arena disk, brief delivered as BRIEF.md (same text as match 1).
- Cost accounting: kiro_api.py usage snapshots immediately before/after the
  run (single-line solo run, so the credits delta is this match's cost),
  plus sandbox create/destroy timestamps for Archil rate conversion.
"""
import json
import os
import subprocess
import sys
import time
import traceback

os.environ["no_proxy"] = "localhost,127.0.0.1"
os.environ["NO_PROXY"] = "localhost,127.0.0.1"

HERE = os.path.dirname(os.path.abspath(__file__))
SLUG = "claude-opus-5-5-kiro"
# Verbatim model_id from the sandbox-side kiro-cli catalog (`chat --list-models`).
# NOTE: the native CLI catalog uses the DOT form "claude-opus-5.5"; the hyphen
# form "claude-opus-5-5" was the OpenCode plugin registry's id (different layer).
MODEL = "claude-opus-5.5"
# Effort: arena discipline is the highest thinking tier the CLI supports.
# Determined at runtime from `kiro-cli chat --help` (see main()); this is the
# fallback if the help text cannot be parsed.
EFFORT = "high"
WALL_LIMIT = 1800  # 30-minute fuse (match 3 brief)
RECORDS = os.path.join(HERE, "records", "match3")
RESULTS = os.path.join(HERE, "results")
os.makedirs(RECORDS, exist_ok=True)
os.makedirs(RESULTS, exist_ok=True)


def load_env_file(path):
    with open(path) as f:
        for line in f:
            line = line.strip()
            if "=" in line and not line.startswith("#"):
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())


load_env_file(os.path.expanduser("~/.archil/credentials.local"))

KIRO_KEY = os.environ.get("KIRO_API_KEY", "").strip()
if not KIRO_KEY:
    raise SystemExit("KIRO_API_KEY environment variable is not set (launcher must supply it)")

import archil  # noqa: E402
from archil import SandboxMountSpec  # noqa: E402

archil.configure(api_key=os.environ["ARCHIL_API_KEY"], region=os.environ.get("ARCHIL_REGION", "aws-us-east-1"))

LOG = []


def log(msg):
    line = f"[{time.strftime('%H:%M:%S')}] {msg}"
    print(line, flush=True)
    LOG.append(line)


def sb_exec(sb, command, timeout=300):
    res = sb.exec(command, timeout_seconds=timeout)
    out = (res.stdout or "") + (("\n[stderr]\n" + res.stderr) if res.stderr else "")
    return res.exit_code, out


def usage_snapshot(tag):
    """Run kiro_api.py usage, save raw + parsed pool summary. Returns parsed dict."""
    ts = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    helper = os.environ.get("KIRO_USAGE_HELPER", "")
    if not helper:
        raise RuntimeError("KIRO_USAGE_HELPER is not set (path to a `usage` helper that prints the account usage JSON)")
    proc = subprocess.run(
        [sys.executable, helper, "usage"],
        capture_output=True, text=True, timeout=300,
    )
    raw_path = os.path.join(RECORDS, f"usage-{tag}.json")
    with open(raw_path, "w", encoding="utf-8") as f:
        f.write(proc.stdout)
    snap = {"tag": tag, "taken_at": ts, "pools": [], "total_current_usage": None}
    try:
        payload = json.loads(proc.stdout)["payload"]
        total = 0.0
        for bd in payload.get("usageBreakdownList", []):
            name = bd.get("displayName") or bd.get("type") or "main"
            cur = bd.get("currentUsage")
            if isinstance(cur, (int, float)):
                total += cur
                snap["pools"].append({"pool": name, "kind": "main", "currentUsage": cur,
                                      "usageLimit": bd.get("usageLimit")})
            for b in bd.get("bonuses", []) or []:
                bc = b.get("currentUsage")
                if isinstance(bc, (int, float)):
                    total += bc
                    snap["pools"].append({"pool": b.get("displayName") or b.get("bonusCode"),
                                          "kind": "bonus", "currentUsage": bc,
                                          "usageLimit": b.get("usageLimit")})
        snap["total_current_usage"] = round(total, 4)
    except Exception as e:
        snap["parse_error"] = f"{type(e).__name__}: {e}"
    with open(os.path.join(RECORDS, f"usage-{tag}-parsed.json"), "w", encoding="utf-8") as f:
        json.dump(snap, f, ensure_ascii=False, indent=2)
    log(f"usage snapshot {tag}: total_current_usage={snap['total_current_usage']} pools={len(snap['pools'])}")
    return snap


SUMMARIZER = r"""
import fs from 'node:fs';
const path = process.argv[1];
const lines = fs.readFileSync(path, 'utf8').split('\n').filter(Boolean);
const tally = {};
let toolCalls = 0, toolUpdates = 0, msgChunks = 0, thoughtChunks = 0;
const usageEvents = [];
for (const ln of lines) {
  let j; try { j = JSON.parse(ln); } catch { continue; }
  const kind = (j.params && j.params.update && j.params.update.sessionUpdate) || j.type || j.method || 'unknown';
  tally[kind] = (tally[kind] || 0) + 1;
  if (kind === 'tool_call') toolCalls++;
  if (kind === 'tool_call_update') toolUpdates++;
  if (kind === 'agent_message_chunk') msgChunks++;
  if (kind === 'agent_thought_chunk') thoughtChunks++;
  const s = ln;
  if (s.includes('"usage"') || s.includes('usage_update') || s.includes('"used"')) {
    try { usageEvents.push(j); } catch {}
  }
}
console.log(JSON.stringify({lines: lines.length, tally, toolCalls, toolUpdates, msgChunks, thoughtChunks,
  usageEvents: usageEvents.slice(-5)}, null, 1));
"""


def main():
    global EFFORT
    state = {"slug": SLUG, "model": MODEL, "agent_mode": "in-sandbox-kiro",
             "transport": "kiro-cli"}
    # shared disk
    disk = None
    for d in archil.list_disks():
        if getattr(d, "name", None) == "agent-arena":
            disk = d
            break
    if disk is None:
        raise SystemExit("agent-arena disk not found")
    log(f"disk agent-arena id={disk.id}")
    with open(os.path.join(HERE, "briefs", "neon-survivor-1.md"), encoding="utf-8") as f:
        brief_text = f.read()

    sb = None
    created_at = None
    destroyed_at = None
    try:
        log("creating sandbox ...")
        t0 = time.time()
        sb = archil.create_sandbox(
            name="arena-kiro-cli-opus",
            base_image="node:22-bookworm",
            vcpu_count=1,
            mem_size_mib=2048,
            mounts=[SandboxMountSpec(disk=disk.id, path="/mnt/arena")],
            env={"KIRO_API_KEY": KIRO_KEY},
            max_ttl_seconds=3600,
            wait=True,
        )
        created_at = time.strftime("%Y-%m-%dT%H:%M:%S%z")
        state["sandbox_id"] = sb.id
        state["sandbox_created_at"] = created_at
        log(f"sandbox ready id={sb.id} after {round(time.time()-t0,1)}s")

        code, out = sb_exec(sb, 'test -n "$KIRO_API_KEY" && echo KEY_ENV_SET || echo KEY_ENV_MISSING; '
                                'command -v curl wget tar; node --version; ls /mnt/arena', timeout=180)
        log(f"prep check exit={code}: {out.strip()[:300]!r}")
        if "KEY_ENV_MISSING" in out:
            raise SystemExit("KIRO_API_KEY env did not reach the sandbox")

        # install kiro-cli (official install script)
        log("installing kiro-cli ...")
        t0 = time.time()
        code, out = sb_exec(sb, "curl -fsSL https://cli.kiro.dev/install | bash 2>&1 | tail -5; "
                                'export PATH="$HOME/.local/bin:$PATH"; command -v kiro-cli; kiro-cli --version',
                            timeout=900)
        log(f"install exit={code} in {round(time.time()-t0,1)}s: {out.strip()[-400:]!r}")
        if code != 0 or "kiro-cli" not in out:
            state["stage_failed"] = "install"
            state["install_output_tail"] = out[-1500:]
            return state

        # auth check (non-generative)
        code, out = sb_exec(sb, 'export PATH="$HOME/.local/bin:$PATH"; kiro-cli whoami 2>&1 | head -20', timeout=300)
        state["whoami_output"] = out.strip()[:800]
        log(f"whoami exit={code}: {out.strip()[:300]!r}")

        # model catalog (API-key account, sandbox egress)
        code, out = sb_exec(sb, 'export PATH="$HOME/.local/bin:$PATH"; kiro-cli chat --list-models -f json 2>/dev/null | head -c 20000',
                            timeout=300)
        state["list_models_raw"] = out.strip()[:20000]
        with open(os.path.join(RECORDS, "list-models.json"), "w", encoding="utf-8") as f:
            f.write(out)
        log(f"list-models exit={code}, model present: {MODEL in out}")
        if MODEL not in out:
            state["stage_failed"] = "model_not_in_catalog"
            return state

        # ---- effort selection: highest tier the CLI advertises for --effort
        code, out = sb_exec(sb, 'export PATH="$HOME/.local/bin:$PATH"; kiro-cli chat --help 2>&1 | head -100',
                            timeout=300)
        state["effort_help_excerpt"] = out.strip()[:1500]
        import re as _re
        idx = out.lower().find("effort")
        seg = out.lower()[idx:idx + 400] if idx >= 0 else ""
        for cand in ("max", "xhigh", "high"):
            if _re.search(r"(?<![a-z])" + cand + r"(?![a-z])", seg):
                EFFORT = cand
                break
        state["effort"] = EFFORT
        log(f"effort selected: {EFFORT} (help segment: {seg[:160]!r})")

        # workdir + brief
        workdir = f"/mnt/arena/submissions/{SLUG}"
        code, out = sb_exec(sb, f"mkdir -p {workdir} && cp /mnt/arena/briefs/neon-survivor-1.md {workdir}/BRIEF.md && ls -la {workdir}",
                            timeout=120)
        log(f"workdir prep exit={code}: {out.strip()[:200]!r}")

        # ---- cost snapshot BEFORE (immediately before the generative run)
        before = usage_snapshot("before")
        state["usage_before_total"] = before["total_current_usage"]

        # ---- launch the run as a managed sandbox process, poll with a 20-min fuse
        # (shell-backgrounded jobs do not survive exec-session teardown in Archil
        # sandboxes; sb.processes is the supported long-run primitive.)
        prompt = ("Read the file BRIEF.md in the current working directory and follow it exactly. "
                  "Build the complete game and write the finished game to index.html in the current working directory. "
                  "Write the full file early, then verify it exists and check its size, fix anything broken, "
                  "and finish with a short summary.")
        run_cmd = (
            'export PATH="$HOME/.local/bin:$PATH"; '
            f"kiro-cli chat --no-interactive --trust-all-tools --trust-workspace "
            f"--model {MODEL} --effort {EFFORT} --output-format stream-json "
            f'"{prompt}" > /root/kiro-out.jsonl 2> /root/kiro-err.log; '
            "echo $? > /root/kiro-exit.txt"
        )
        proc = sb.processes.start(run_cmd, cwd=workdir, timeout_seconds=WALL_LIMIT + 600)
        state["process_id"] = getattr(proc, "id", None)
        log(f"run launched as managed process id={state['process_id']}")
        run_started = time.time()
        state["run_started_at"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
        timed_out = False
        while True:
            time.sleep(30)
            elapsed = time.time() - run_started
            try:
                status = proc.status
            except Exception as e:
                status = f"status_error: {e}"
            code, out = sb_exec(sb, f"wc -c < /root/kiro-out.jsonl 2>/dev/null || echo 0; "
                                    f"wc -c < {workdir}/index.html 2>/dev/null || echo nofile", timeout=120)
            log(f"poll {int(elapsed)}s: status={status!r} sizes={out.strip()[:120]!r}")
            s = str(status).lower()
            if any(k in s for k in ("finish", "complete", "exit", "stopped", "done", "fail", "kill", "error")) and "running" not in s:
                break
            if elapsed > WALL_LIMIT:
                timed_out = True
                log(f"wall-clock fuse hit ({WALL_LIMIT}s) — killing process")
                try:
                    proc.kill()
                except Exception as e:
                    log(f"proc.kill failed: {e}")
                sb_exec(sb, "pkill -9 -f kiro-cli; true", timeout=120)
                break
        try:
            res = proc.wait()
            state["process_exit_code"] = getattr(res, "exit_code", None)
            state["process_exit_reason"] = str(getattr(res, "exit_reason", ""))[:200]
        except Exception as e:
            log(f"proc.wait note: {e}")
        wall = round(time.time() - run_started, 1)
        state["wall_seconds"] = wall
        state["timed_out"] = timed_out
        state["run_finished_at"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
        log(f"run ended: wall={wall}s timed_out={timed_out}")

        # ---- cost snapshot AFTER (immediately after the run)
        after = usage_snapshot("after")
        state["usage_after_total"] = after["total_current_usage"]
        if before["total_current_usage"] is not None and after["total_current_usage"] is not None:
            state["kiro_credits_delta"] = round(after["total_current_usage"] - before["total_current_usage"], 4)
        log(f"kiro credits delta: {state.get('kiro_credits_delta')}")

        # exit code + stream summary
        code, out = sb_exec(sb, "cat /root/kiro-exit.txt 2>/dev/null; echo ---ERRTAIL---; tail -c 2000 /root/kiro-err.log 2>/dev/null", timeout=120)
        state["kiro_exit_output"] = out.strip()[:2400]
        log(f"kiro exit/err: {out.strip()[:300]!r}")
        with open("/tmp/summarize.mjs", "w") as f:
            f.write(SUMMARIZER)
        import base64
        b64 = base64.b64encode(SUMMARIZER.encode()).decode()
        code, out = sb_exec(sb, f"printf %s {b64} | base64 -d > /root/summarize.mjs && node /root/summarize.mjs /root/kiro-out.jsonl",
                            timeout=300)
        state["stream_summary_raw"] = out.strip()[:6000]
        log(f"stream summary: {out.strip()[:500]!r}")
        try:
            ssum = json.loads(out[out.index('{'):])
            state["stream_summary"] = ssum
        except Exception:
            pass
        # keep a local copy of the raw stream if it is not huge
        code, out = sb_exec(sb, "wc -c < /root/kiro-out.jsonl", timeout=60)
        try:
            nbytes_stream = int(out.strip().splitlines()[-1])
        except Exception:
            nbytes_stream = -1
        state["stream_bytes"] = nbytes_stream
        if 0 < nbytes_stream <= 6_000_000:
            code, out = sb_exec(sb, "gzip -c /root/kiro-out.jsonl | base64 -w0", timeout=600)
            try:
                import gzip
                raw = gzip.decompress(base64.b64decode(out.strip()))
                with open(os.path.join(RECORDS, "kiro-out.jsonl"), "wb") as f:
                    f.write(raw)
                log(f"stream saved locally: {len(raw)} bytes")
            except Exception as e:
                log(f"stream fetch failed: {e}")

        # submission size
        code, out = sb_exec(sb, f"wc -c < {workdir}/index.html 2>/dev/null || echo 0", timeout=60)
        try:
            state["bytes"] = int(out.strip().splitlines()[-1])
        except Exception:
            state["bytes"] = 0
        log(f"submission bytes: {state['bytes']}")

        # judging, same checker as match 1
        code, out = sb_exec(sb, f"node /mnt/arena/tools/check.js {workdir}/index.html", timeout=180)
        verdict = None
        for line in reversed(out.strip().splitlines()):
            try:
                verdict = json.loads(line)
                break
            except Exception:
                continue
        if verdict is None:
            verdict = {"exists": False, "bytes": state["bytes"], "checks": {}, "passed": 0, "total": 9,
                       "judge_error": f"exit={code} out={out[-300:]}"}
        state["score"] = verdict
        log(f"score: {verdict.get('passed')}/{verdict.get('total')}")

        # per-contestant score file on disk
        disk.put_object(f"scores/{SLUG}.json", json.dumps({
            "contestant": {k: state.get(k) for k in ("slug", "model", "agent_mode", "transport", "wall_seconds", "bytes", "timed_out")},
            "score": verdict,
        }, ensure_ascii=False, indent=2))

        # download submission
        try:
            data = disk.get_object(f"submissions/{SLUG}/index.html")
            with open(os.path.join(RESULTS, f"{SLUG}.html"), "wb") as f:
                f.write(data)
            state["bytes"] = len(data)
            log(f"submission downloaded: {len(data)} bytes")
        except Exception as e:
            log(f"submission download failed: {e}")
        return state
    finally:
        if sb is not None:
            try:
                sb.stop()
                log("sandbox stopped")
            except Exception as e:
                log(f"sandbox stop failed: {e}")
            try:
                sb.delete()
                log("sandbox deleted")
            except Exception as e:
                log(f"sandbox delete failed: {e}")
            destroyed_at = time.strftime("%Y-%m-%dT%H:%M:%S%z")
            state["sandbox_destroyed_at"] = destroyed_at


if __name__ == "__main__":
    result = {}
    try:
        result = main()
    except Exception:
        traceback.print_exc()
        result = {"fatal": traceback.format_exc()}
    with open(os.path.join(RECORDS, "run3_state.json"), "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    with open(os.path.join(RECORDS, "run3.log"), "w", encoding="utf-8") as f:
        f.write("\n".join(LOG))
    print("STATE_SAVED")
