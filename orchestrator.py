#!/usr/bin/env python3
"""Archil Agent Arena — orchestrator.

Runs a mini model-vs-model coding contest on Archil:
- one shared Archil disk holds briefs/, submissions/<slug>/, scores/
- each contestant model gets its own Archil sandbox with the disk mounted
- this local process drives the model tool-calling loop; tools execute
  inside the contestant's sandbox via the Archil SDK
- a static checker (tools/check.js) judges each submission in a sandbox

Secrets come only from the environment / ~/.archil/credentials.local.
Nothing secret is written to the disk, the repo, or the logs.
"""
import base64
import json
import os
import sys
import time
import traceback
import urllib.request
import urllib.error

# --- environment hygiene: this VM's no_proxy contains [::1], which crashes httpx
os.environ["no_proxy"] = "localhost,127.0.0.1"
os.environ["NO_PROXY"] = "localhost,127.0.0.1"

HERE = os.path.dirname(os.path.abspath(__file__))


def load_archil_credentials():
    path = os.path.expanduser("~/.archil/credentials.local")
    with open(path) as f:
        for line in f:
            line = line.strip()
            if "=" in line and not line.startswith("#"):
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())


load_archil_credentials()

import archil  # noqa: E402
from archil import SandboxMountSpec  # noqa: E402

archil.configure(api_key=os.environ["ARCHIL_API_KEY"], region=os.environ.get("ARCHIL_REGION", "aws-us-east-1"))

TELEAI_BASE = "https://api-maas.teleai.com.cn/v1"
MAX_STEPS = 15
FINALIZE_STEP = 12  # after this many steps, remind the model to land the file

# ---------------------------------------------------------------- transports

def teleai_chat(model, messages, tools):
    key = os.environ["TELEAI_API_KEY"]
    payload = {
        "model": model,
        "messages": messages,
        "tools": tools,
        "tool_choice": "auto",
        "max_tokens": 8192,
    }
    req = urllib.request.Request(
        TELEAI_BASE + "/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": "Bearer " + key,
            "User-Agent": "curl/8.5.0",
        },
    )
    with urllib.request.urlopen(req, timeout=900) as resp:
        return json.loads(resp.read().decode("utf-8"))


def opencode_chat(model, messages, tools):
    helper_dir = os.environ.get("OPENCODE_API_HELPER_DIR", "")
    if not helper_dir:
        raise RuntimeError("OPENCODE_API_HELPER_DIR is not set (directory containing opencode_api.py)")
    sys.path.insert(0, helper_dir)
    import opencode_api  # helper places the credential surrogate itself
    payload = {
        "model": model,
        "messages": messages,
        "tools": tools,
        "tool_choice": "auto",
        "max_tokens": 8192,
    }
    return opencode_api._request(opencode_api.GO_BASE + "/chat/completions", payload)


CONTESTANTS = [
    {"slug": "xing41-preview", "model": "xing4.1-preview", "transport": "teleai"},
    {"slug": "xing40-29b", "model": "xing4.0-29b-a4b", "transport": "teleai"},
    {"slug": "deepseek-v41-flash", "model": "deepseek-v4.1-flash", "transport": "opencode"},
]

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "write_file",
            "description": "Write text content to a file in your working directory (overwrites). Use this to create index.html.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Relative path, e.g. index.html"},
                    "content": {"type": "string", "description": "Full file content"},
                },
                "required": ["path", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Read a file from your working directory.",
            "parameters": {
                "type": "object",
                "properties": {"path": {"type": "string"}},
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_files",
            "description": "List files in your working directory.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_bash",
            "description": "Run a bash command in your working directory and get its output. Use for verifying your work (ls, wc, grep).",
            "parameters": {
                "type": "object",
                "properties": {"command": {"type": "string"}},
                "required": ["command"],
            },
        },
    },
]

SYSTEM_PROMPT = """You are a contestant in a coding arena. You work inside a sandbox through tools.
Your working directory is your private submission folder on a shared disk.
Rules:
- Deliver ONE file: index.html in your working directory, complete and self-contained.
- No external resources of any kind (no CDN, fonts, images, or network fetches).
- You have at most 15 steps (one step = one reply from you). Write the full game early, then verify.
- When the game is complete and verified, reply with a short plain-text summary and no tool calls to finish.
"""

# ---------------------------------------------------------------- sandbox tools

def sb_exec(sandbox, command, timeout=180):
    res = sandbox.exec(command, timeout_seconds=timeout)
    out = (res.stdout or "") + (("\n[stderr]\n" + res.stderr) if res.stderr else "")
    return res.exit_code, out


def tool_write_file(sandbox, workdir, path, content):
    if path.startswith("/") or ".." in path.split("/"):
        return "error: path must be relative and stay inside the working directory"
    full = workdir.rstrip("/") + "/" + path
    b64 = base64.b64encode(content.encode("utf-8")).decode("ascii")
    directory = os.path.dirname(full)
    code, out = sb_exec(sandbox, f"mkdir -p {shell_quote(directory)} && : > {shell_quote(full)}")
    if code != 0:
        return f"error creating file: {out[-500:]}"
    chunk = 20000  # multiple of 4, safe for chunked base64 decode
    for i in range(0, len(b64), chunk):
        part = b64[i:i + chunk]
        code, out = sb_exec(
            sandbox,
            f"printf %s {shell_quote(part)} | base64 -d >> {shell_quote(full)}",
        )
        if code != 0:
            return f"error writing chunk at {i}: {out[-500:]}"
    code, out = sb_exec(sandbox, f"wc -c < {shell_quote(full)}")
    return f"wrote {path} ({out.strip()} bytes)"


def tool_read_file(sandbox, workdir, path):
    full = workdir.rstrip("/") + "/" + path
    code, out = sb_exec(sandbox, f"cat {shell_quote(full)}")
    if code != 0:
        return f"error: cannot read {path}: {out[-300:]}"
    if len(out) > 8000:
        out = out[:8000] + f"\n... [truncated, {len(out)} chars total]"
    return out


def tool_list_files(sandbox, workdir):
    code, out = sb_exec(sandbox, f"find {shell_quote(workdir)} -type f -exec ls -la {{}} \\; 2>/dev/null | head -50")
    return out if code == 0 else f"error: {out[-300:]}"


def tool_run_bash(sandbox, workdir, command):
    code, out = sb_exec(sandbox, f"cd {shell_quote(workdir)} && {command}", timeout=180)
    if len(out) > 4000:
        out = out[:4000] + "\n... [output truncated]"
    return f"exit={code}\n{out}"


def shell_quote(s):
    return "'" + s.replace("'", "'\\''") + "'"


def run_tool(sandbox, workdir, name, args):
    try:
        if name == "write_file":
            path = args.get("path") or args.get("filename") or ""
            if not path:
                return "error: write_file requires a 'path' argument (e.g. \"index.html\")"
            return tool_write_file(sandbox, workdir, path, args.get("content", ""))
        if name == "read_file":
            path = args.get("path") or args.get("filename") or ""
            if not path:
                return "error: read_file requires a 'path' argument"
            return tool_read_file(sandbox, workdir, path)
        if name == "list_files":
            return tool_list_files(sandbox, workdir)
        if name == "run_bash":
            return tool_run_bash(sandbox, workdir, args.get("command", ""))
        return f"error: unknown tool {name}"
    except Exception as e:  # tool failures go back to the model, not up
        return f"error: tool {name} failed: {type(e).__name__}: {str(e)[:300]}"


# ---------------------------------------------------------------- agent loop

def extract_html(text):
    if not text:
        return None
    t = text
    if "```" in t:
        parts = t.split("```")
        for p in parts:
            if "<html" in p.lower() or "<!doctype" in p.lower():
                p = p.strip()
                if p.lower().startswith("html"):
                    p = p[4:].strip()
                return p
    if "<html" in t.lower() or "<!doctype" in t.lower():
        return t
    return None


def run_contestant(contestant, sandbox, workdir, brief_text, log):
    slug = contestant["slug"]
    model = contestant["model"]
    chat = teleai_chat if contestant["transport"] == "teleai" else opencode_chat
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": brief_text},
    ]
    usage = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
    steps = 0
    started = time.time()
    finished = False
    finish_note = ""
    reminded = False
    consecutive_no_tool = 0

    while steps < MAX_STEPS:
        if steps == FINALIZE_STEP and not reminded:
            messages.append({
                "role": "user",
                "content": f"Reminder: you have used {FINALIZE_STEP} of {MAX_STEPS} steps. "
                           "Make sure index.html is complete and written to your working directory NOW, "
                           "then verify it briefly and finish.",
            })
            reminded = True
        try:
            resp = chat(model, messages, TOOLS)
        except Exception as e:
            log(f"[{slug}] API error on step {steps + 1}: {type(e).__name__}: {str(e)[:300]}")
            try:
                resp = chat(model, messages, TOOLS)
            except Exception as e2:
                finish_note = f"api_error: {type(e2).__name__}: {str(e2)[:300]}"
                log(f"[{slug}] API error again, aborting: {finish_note}")
                break
        steps += 1
        u = resp.get("usage") or {}
        for k in usage:
            usage[k] += int(u.get(k) or 0)
        choice = (resp.get("choices") or [{}])[0]
        msg = choice.get("message") or {}
        content = msg.get("content") or ""
        tool_calls = msg.get("tool_calls") or []

        assistant_msg = {"role": "assistant", "content": content}
        if tool_calls:
            assistant_msg["tool_calls"] = tool_calls
        messages.append(assistant_msg)

        if tool_calls:
            consecutive_no_tool = 0
            for tc in tool_calls:
                fn = (tc.get("function") or {})
                name = fn.get("name", "")
                raw_args = fn.get("arguments") or "{}"
                try:
                    args = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
                except Exception:
                    args = {}
                result = run_tool(sandbox, workdir, name, args)
                log(f"[{slug}] step {steps} tool {name} -> {result[:120]!r}")
                messages.append({
                    "role": "tool",
                    "tool_call_id": tc.get("id", ""),
                    "content": result,
                })
            continue

        # no tool calls this step
        consecutive_no_tool += 1
        html = extract_html(content)
        if html:
            result = tool_write_file(sandbox, workdir, "index.html", html)
            log(f"[{slug}] step {steps}: rescued full HTML from plain reply -> {result}")
            messages.append({
                "role": "user",
                "content": "Your HTML was saved as index.html. If anything is missing, fix it with the tools; otherwise reply with a plain summary to finish.",
            })
            consecutive_no_tool = 0
            continue
        code, _ = sb_exec(sandbox, f"test -s {shell_quote(workdir + '/index.html')} && echo yes || echo no")
        has_file = "yes" in _
        if has_file:
            finished = True
            finish_note = "model_declared_done"
            log(f"[{slug}] step {steps}: no tool calls, index.html exists -> done")
            break
        if consecutive_no_tool >= 2:
            finish_note = "no_progress_no_tool_calls"
            log(f"[{slug}] two consecutive replies with no tool calls and no file -> abort")
            break
        messages.append({
            "role": "user",
            "content": "You must use the tools. Write the complete game to index.html with write_file now.",
        })

    wall = round(time.time() - started, 1)
    code, out = sb_exec(sandbox, f"wc -c < {shell_quote(workdir + '/index.html')} 2>/dev/null || echo 0")
    try:
        nbytes = int(out.strip().splitlines()[-1])
    except Exception:
        nbytes = 0
    return {
        "slug": slug,
        "model": model,
        "transport": contestant["transport"],
        "steps": steps,
        "usage": usage,
        "wall_seconds": wall,
        "bytes": nbytes,
        "finished": finished or nbytes > 0,
        "finish_note": finish_note or ("step_limit" if steps >= MAX_STEPS else ""),
    }


# ---------------------------------------------------------------- judging

def scoreboard_html(leaderboard):
    rows = ""
    for i, e in enumerate(leaderboard["entries"], 1):
        sc = e.get("score") or {}
        rows += (
            f"<tr><td>{i}</td><td>{e['slug']}</td><td>{e['model']}</td>"
            f"<td>{sc.get('passed', 0)}/{sc.get('total', 0)}</td>"
            f"<td>{e['bytes']}</td><td>{e['steps']}</td>"
            f"<td>{e['usage']['total_tokens']}</td><td>{e['wall_seconds']}s</td></tr>\n"
        )
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<title>Archil Agent Arena — {leaderboard['brief']}</title>
<style>
body {{ background:#0b0e1a; color:#d7f9ff; font-family:ui-monospace,Menlo,Consolas,monospace; margin:2rem; }}
h1 {{ color:#39f5ff; text-shadow:0 0 12px #39f5ff; }}
table {{ border-collapse:collapse; width:100%; max-width:900px; }}
th,td {{ border:1px solid #1e3a4c; padding:.5rem .7rem; text-align:left; }}
th {{ color:#ff71ce; }}
tr:nth-child(even) {{ background:#101830; }}
p {{ color:#8fb8c9; }}
</style></head><body>
<h1>🏟️ Archil Agent Arena</h1>
<p>Brief: {leaderboard['brief']} · Generated: {leaderboard['generated_at']} · Venue: Archil disk + per-contestant sandboxes</p>
<table>
<tr><th>#</th><th>Contestant</th><th>Model</th><th>Checks</th><th>Bytes</th><th>Steps</th><th>Tokens</th><th>Wall time</th></tr>
{rows}</table>
</body></html>
"""


# ---------------------------------------------------------------- main

def main():
    log_lines = []

    def log(msg):
        line = f"[{time.strftime('%H:%M:%S')}] {msg}"
        print(line, flush=True)
        log_lines.append(line)

    brief_path = os.path.join(HERE, "briefs", "neon-survivor-1.md")
    with open(brief_path, encoding="utf-8") as f:
        brief_text = f.read()
    with open(os.path.join(HERE, "tools", "check.js"), encoding="utf-8") as f:
        checker_js = f.read()

    # shared disk: reuse by name if present
    disk = None
    for d in archil.list_disks():
        if getattr(d, "name", None) == "agent-arena":
            disk = d
            break
    if disk is None:
        disk = archil.create_disk(name="agent-arena").disk
    log(f"disk: name=agent-arena id={disk.id} status={disk.status}")
    try:
        disk.wait_until_ready()
    except Exception as e:
        log(f"wait_until_ready note: {e}")

    disk.put_object("briefs/neon-survivor-1.md", brief_text)
    disk.put_object("tools/check.js", checker_js)
    log("brief + checker uploaded to disk")

    results = []
    sandboxes = {}
    judge_sandbox = None
    try:
        for c in CONTESTANTS:
            slug = c["slug"]
            workdir = f"/mnt/arena/submissions/{slug}"
            sb_name = f"arena-{slug}"[:63]
            log(f"creating sandbox {sb_name} ...")
            sb = archil.create_sandbox(
                name=sb_name,
                base_image="node:22-bookworm",
                vcpu_count=1,
                mem_size_mib=2048,
                mounts=[SandboxMountSpec(disk=disk.id, path="/mnt/arena")],
                max_ttl_seconds=3600,
                wait=True,
            )
            sandboxes[slug] = sb
            if judge_sandbox is None:
                judge_sandbox = sb
            log(f"sandbox ready: id={sb.id} status={sb.status}")
            code, out = sb_exec(sb, f"mkdir -p {shell_quote(workdir)} && node --version && ls /mnt/arena")
            log(f"[{slug}] sandbox prep exit={code}: {out.strip()[:200]!r}")
            r = run_contestant(c, sb, workdir, brief_text, log)
            results.append(r)
            log(f"[{slug}] run done: {json.dumps(r, ensure_ascii=False)}")

        # judging inside a sandbox, reading from the mounted disk
        log("judging ...")
        for r in results:
            slug = r["slug"]
            path = f"/mnt/arena/submissions/{slug}/index.html"
            code, out = sb_exec(judge_sandbox, f"node /mnt/arena/tools/check.js {shell_quote(path)}", timeout=120)
            verdict = None
            for line in reversed(out.strip().splitlines()):
                try:
                    verdict = json.loads(line)
                    break
                except Exception:
                    continue
            if verdict is None:
                verdict = {"exists": False, "bytes": r["bytes"], "checks": {}, "passed": 0, "total": 0,
                           "judge_error": f"exit={code} out={out[-300:]}"}
            r["score"] = verdict
            disk.put_object(f"scores/{slug}.json", json.dumps({
                "contestant": {k: r[k] for k in ("slug", "model", "transport", "steps", "usage", "wall_seconds", "bytes", "finished", "finish_note")},
                "score": verdict,
            }, ensure_ascii=False, indent=2))
            log(f"[{slug}] score: {verdict.get('passed')}/{verdict.get('total')} checks, {verdict.get('bytes')} bytes")

        entries = sorted(results, key=lambda e: (-(e.get("score") or {}).get("passed", 0), -e["bytes"]))
        leaderboard = {
            "brief": "neon-survivor-1",
            "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "entries": [
                {k: e[k] for k in ("slug", "model", "transport", "steps", "usage", "wall_seconds", "bytes", "finished", "finish_note", "score")}
                for e in entries
            ],
        }
        disk.put_object("scores/leaderboard.json", json.dumps(leaderboard, ensure_ascii=False, indent=2))
        disk.put_object("scores/scoreboard.html", scoreboard_html(leaderboard))
        log("leaderboard + scoreboard written to disk")

        # local copies
        outdir = os.path.join(HERE, "results")
        os.makedirs(outdir, exist_ok=True)
        with open(os.path.join(outdir, "leaderboard.json"), "w", encoding="utf-8") as f:
            json.dump(leaderboard, f, ensure_ascii=False, indent=2)
        with open(os.path.join(outdir, "scoreboard.html"), "w", encoding="utf-8") as f:
            f.write(scoreboard_html(leaderboard))
        for r in results:
            slug = r["slug"]
            try:
                data = disk.get_object(f"submissions/{slug}/index.html")
                with open(os.path.join(outdir, f"{slug}.html"), "wb") as f:
                    f.write(data)
                log(f"[{slug}] submission downloaded ({len(data)} bytes)")
            except Exception as e:
                log(f"[{slug}] object download failed ({e}); trying sandbox cat fallback")
                try:
                    code, out = sb_exec(sandboxes[slug], f"base64 -w0 {shell_quote('/mnt/arena/submissions/' + slug + '/index.html')}", timeout=120)
                    data = base64.b64decode(out.strip())
                    with open(os.path.join(outdir, f"{slug}.html"), "wb") as f:
                        f.write(data)
                    log(f"[{slug}] submission recovered via sandbox ({len(data)} bytes)")
                except Exception as e2:
                    log(f"[{slug}] download fallback failed: {e2}")
    finally:
        for slug, sb in sandboxes.items():
            try:
                sb.stop()
                log(f"sandbox {slug} stopped")
            except Exception as e:
                log(f"sandbox {slug} stop failed: {e}")
            try:
                sb.delete()
                log(f"sandbox {slug} deleted")
            except Exception as e:
                log(f"sandbox {slug} delete failed: {e}")

    summary = {
        "disk": {"name": "agent-arena", "id": disk.id},
        "sandboxes": {slug: sb.id for slug, sb in sandboxes.items()},
        "results": results,
    }
    with open(os.path.join(HERE, "results", "run_summary.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    with open(os.path.join(HERE, "results", "run.log"), "w", encoding="utf-8") as f:
        f.write("\n".join(log_lines))
    log("ALL DONE")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        traceback.print_exc()
        sys.exit(1)
