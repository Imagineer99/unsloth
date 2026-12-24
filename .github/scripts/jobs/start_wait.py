#!/usr/bin/env python3
"""`unsloth start`: Model loaded -> return latency and `--version` probes, merge base vs this tree (#25721).

Real child process, real health endpoint, random load time; arms run round robin (base, head, base again).
Agent launches use stub agents; real codex / opencode / claude come from npm where it is available.

    python jobs/start_wait.py --out job.json [--base-ref SHA] [--runs 12]
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import statistics as st
import subprocess
import sys
import textwrap
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
WIN = os.name == "nt"
BASE_SHA = "cca1e5b08a29e591ab6d8969414a3762f3d2b7d1"

CHILD = r"""
import sys, time, http.server, threading, json
a = sys.argv; port = int(a[a.index("-p") + 1]); d1, d2 = json.loads(a[a.index("--model") + 1])
def out(s): sys.stdout.write(s); sys.stdout.flush()
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        b = b'{"status": "healthy"}' if "health" in self.path else b'{}'
        self.send_response(200); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def log_message(self, *x): out("GET %s\n" % self.path)
time.sleep(d1)
s = http.server.ThreadingHTTPServer(("127.0.0.1", port), H); threading.Thread(target = s.serve_forever, daemon = True).start()
out("UNSLOTH_START_PORT: %d\n" % port); out("UNSLOTH_START_API_KEY: sk-unsloth-abc\n")
time.sleep(d2); print("READY_AT", time.time(), flush = True); out("  Model loaded: m\n"); time.sleep(120)
"""

COMMON = r"""
import sys, os, json, time, random, re, socket, tempfile, pathlib, shutil, subprocess
tree, work, seed = sys.argv[1], pathlib.Path(sys.argv[2]), int(sys.argv[3])
work.mkdir(parents = True, exist_ok = True); home = work / "home"; home.mkdir(exist_ok = True)
os.environ.update(HOME = str(home), USERPROFILE = str(home), UNSLOTH_STUDIO_HOME = str(home / "studio"), NO_COLOR = "1")
for k in ("STUDIO_HOME", "UNSLOTH_STUDIO_URL"): os.environ.pop(k, None)
sys.path.insert(0, tree); os.chdir(tree)
from unsloth_cli.commands import start
import unsloth_cli.commands.studio as studio
assert pathlib.Path(start.__file__).resolve().is_relative_to(pathlib.Path(tree).resolve()), start.__file__
assert str(start._studio_auth_root()).startswith(str(home)), start._studio_auth_root()
"""

WAIT = (
    COMMON
    + r"""
tempfile.tempdir = str(work)
child = work / "child.py"; child.write_text(os.environ["CHILD_SRC"])
studio._managed_cli_argv = lambda *_: [sys.executable, "-S", str(child)]
echo = start.typer.echo; start.typer.echo = lambda *a, **k: None
rng = random.Random(seed); s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
spec = json.dumps([rng.uniform(.3, 2.3), rng.uniform(1, 5)])
c0 = time.process_time(); t0 = time.time()
base, srv = start._start_studio_server(f"http://127.0.0.1:{port}", spec, start.LoadOptions())
end = time.time(); cpu = time.process_time() - c0
log = (work / f"unsloth-start-server-{os.getpid()}.log").read_text()
ready = float(re.search(r"READY_AT ([\d.]+)", log).group(1))
start._shutdown_auto_served()
print("RESULT", json.dumps(dict(wait = end - ready, total = end - t0, cpu_pct = 100 * cpu / (end - t0), health = log.count("/api/health"))))
"""
)

SPAWN = (
    COMMON
    + r"""
from typer.testing import CliRunner
bin_, log, proj = work / "bin", work / "log", work / "proj"; bin_.mkdir(exist_ok = True); proj.mkdir(exist_ok = True)
V = dict(codex = "codex-cli 0.180.0", claude = "2.1.200 (Claude Code)", opencode = "1.18.2", pi = "0.90.0", node = "v22.20.0")
for n, v in V.items():
    if os.name == "nt":
        (bin_ / f"{n}.cmd").write_text(f'@echo off\r\nif "%~1"=="--version" (\r\n>>"{log}" echo {n}\r\necho {v}\r\n)\r\nexit /b 0\r\n')
    else:
        f = bin_ / n; f.write_text(f'#!/bin/sh\nif [ "$1" = "--version" ]; then echo "{n}" >> "{log}"; echo "{v}"; fi\nexit 0\n'); f.chmod(0o755)
for k in list(os.environ):
    if k.startswith(("CODEX", "CLAUDE", "OPENCODE", "XDG", "PI_")): del os.environ[k]
os.environ["PATH"] = str(bin_) + os.pathsep + (os.path.join(os.environ["SystemRoot"], "System32") if os.name == "nt" else "/usr/bin:/bin")
os.chdir(proj)
BASE = "http://127.0.0.1:8888"; ENTRY = {"id": "unsloth/M-GGUF", "context_length": 131072, "max_context_length": 131072, "loaded": True}
start.find_studio_server = lambda *a, **k: BASE
start._connect = lambda *a, **k: (BASE, "sk-unsloth-test", dict(ENTRY))
start._require_gguf_for_agent = lambda *a, **k: None
start._subagent_entry = lambda *a, **k: dict(ENTRY)
start._http_json = lambda *a, **k: {}
seen = {}
def capture(command, env, *a, **k):
    files = {}
    for v in env.values():
        if isinstance(v, str) and os.path.isabs(v) and os.path.isdir(v) and "unsloth" in v:
            for p in sorted(pathlib.Path(v).rglob("*")):
                if p.is_file() and p.stat().st_size < 1e6: files[p.name] = p.read_text(errors = "replace")
    seen["launch"] = json.dumps([command, env, files], sort_keys = True, default = str); return 0
start._launch = capture
CASES = [["codex"], ["codex", "--reasoning-effort", "high"], ["codex", "--lean", "--reasoning-effort", "high"], ["codex", "--as-subagent"], ["claude"], ["claude", "--as-subagent"], ["opencode"], ["opencode", "--yolo"], ["pi", "--temperature", "0.3"], ["codex", "--no-launch"], ["claude", "--no-launch"], ["opencode", "--no-launch", "--yolo", "run", "x"]]
out = {}
for c in CASES:
    log.write_text(""); seen.clear(); getattr(start, "_probed_versions", {}).clear()
    t = time.perf_counter(); r = CliRunner().invoke(start.start_app, c); t = time.perf_counter() - t
    text = r.output + seen.get("launch", "") + (repr(r.exception) if r.exception and not isinstance(r.exception, SystemExit) else "")
    for raw, name in ((str(work), "<W>"), (tree, "<TREE>")):
        forms = [raw]
        for _ in range(4): forms.append(json.dumps(forms[-1])[1:-1])
        for f in (*reversed(forms), pathlib.Path(raw).as_posix()): text = text.replace(f, name)
    text = re.sub(r"(unsloth-(?:start|codex|claude|opencode|pi)(?:-subagent)?-|u-)[\w.-]+|0x[0-9a-f]+|\b[0-9a-f]{12,}\b|\b\d{4,}\b", "<T>", text)
    out[" ".join(c)] = dict(spawns = len(log.read_text().split()), rc = r.exit_code, launched = bool(seen), s = round(t, 3), text = text)
print("RESULT", json.dumps(out))
"""
)

REAL = (
    COMMON
    + r"""
out = {}
for name, probe in (("codex", "_codex_executable_version"), ("opencode", "_opencode_version"), ("claude", "_claude_version")):
    exe = start._which_with_install_dirs(name)
    if not exe: out[name] = None; continue
    ts = []
    for _ in range(5):
        t = time.perf_counter(); v = getattr(start, probe)(*(() if name == "claude" else (exe,))); ts.append(round(time.perf_counter() - t, 4))
    out[name] = dict(exe = exe, version = v, seconds = ts)
print("RESULT", json.dumps(out))
"""
)

UPDATE = (
    COMMON
    + r"""
npm = shutil.which("npm"); prefix = os.environ["NPM_PREFIX"]
def install(v): subprocess.run([npm, "install", "-g", "--prefix", prefix, f"@openai/codex@{v}"], check = True, capture_output = True)
def exe(): return shutil.which("codex", path = prefix if os.name == "nt" else prefix + "/bin")
def stat(): s = os.stat(os.path.realpath(exe())); return [s.st_mtime_ns, s.st_size]
install("0.150.0"); a, sa = start._codex_executable_version(exe()), stat(); time.sleep(1.1)
install("latest"); b, sb = start._codex_executable_version(exe()), stat()
print("RESULT", json.dumps(dict(old = a, new = b, stat_old = sa, stat_new = sb, exe = exe())))
"""
)


def run(
    code,
    *args,
    env = None,
    timeout = 600,
):
    r = subprocess.run(
        [sys.executable, "-c", code, *map(str, args)],
        env = dict(os.environ, **(env or {})),
        capture_output = True,
        text = True,
        encoding = "utf-8",
        errors = "replace",
        timeout = timeout,
    )
    line = next((ln for ln in reversed(r.stdout.splitlines()) if ln.startswith("RESULT ")), None)
    if line is None:
        raise SystemExit(f"arm failed rc={r.returncode}\n{r.stdout[-3000:]}\n{r.stderr[-3000:]}")
    return json.loads(line[7:])


def row(vals):
    return dict(
        n = len(vals),
        median = round(st.median(vals), 3),
        mean = round(st.mean(vals), 3),
        min = round(min(vals), 3),
        max = round(max(vals), 3),
    )


def main():
    from _common import JobRecorder

    ap = argparse.ArgumentParser()
    ap.add_argument("--tiny", action = "store_true", help = "accepted for the staging leg; no effect")
    ap.add_argument("--out", default = "outputs/jobs/start_wait.json")
    ap.add_argument("--base-ref", default = BASE_SHA)
    ap.add_argument("--base-tree", default = "")
    ap.add_argument("--runs", type = int, default = 12)
    ap.add_argument("--no-npm", action = "store_true")
    a = ap.parse_args()
    a._job, a.model, a.backend, a.max_steps = "start_wait", "-", "cli", 0
    head = Path.cwd()
    tmp = Path(os.environ.get("RUNNER_TEMP") or (head / ".start_wait")).resolve() / "sw"
    tmp.mkdir(parents = True, exist_ok = True)
    with JobRecorder(a, backend_hint = "cli") as rec:
        rec.summary(os = platform.platform(), python = platform.python_version())
        base = Path(a.base_tree) if a.base_tree else tmp / "base"
        if not base.exists():
            git = ["git", "-C", str(head)]
            subprocess.run(
                [*git, "fetch", "--depth", "1", "https://github.com/unslothai/unsloth", a.base_ref],
                check = True,
            )
            subprocess.run([*git, "worktree", "add", "--detach", str(base), a.base_ref], check = True)
        F = "unsloth_cli/commands/start.py"
        rec.check("arms_differ", (base / F).read_bytes() != (head / F).read_bytes())
        subprocess.run(
            [sys.executable, "-m", "pip", "install", "-q", "typer", "pyyaml", "rich"], check = False
        )
        got = {k: [] for k in ("base", "head", "base_again")}
        for i in range(a.runs):
            for arm in got:
                got[arm].append(
                    run(
                        WAIT,
                        base if arm != "head" else head,
                        tmp / "w" / f"{arm}{i}",
                        i,
                        env = {"CHILD_SRC": textwrap.dedent(CHILD)},
                    )
                )
        res = {
            arm: dict(
                wait = row([r["wait"] for r in rs]),
                total = row([r["total"] for r in rs]),
                cpu_pct = round(st.mean(r["cpu_pct"] for r in rs), 2),
                health = sorted({r["health"] for r in rs}),
            )
            for arm, rs in got.items()
        }
        rec.summary(ready_wait = res)
        print(json.dumps(res, indent = 1), flush = True)
        rec.check(
            "head_waits_less",
            res["head"]["wait"]["median"] < 0.5 * res["base"]["wait"]["median"],
            res["head"]["wait"],
        )
        rec.check("base_shows_the_wait", res["base"]["wait"]["max"] > 1, res["base"]["wait"])
        rec.check("head_longest_under_1s", res["head"]["wait"]["max"] < 1, res["head"]["wait"])
        sp = {
            arm: run(SPAWN, t, tmp / "s", 0)
            for arm, t in (("base", base), ("head", head), ("base_again", base))
            if not shutil.rmtree(tmp / "s", ignore_errors = True)
        }
        table = {
            k: dict(
                base = v["spawns"],
                head = sp["head"][k]["spawns"],
                rc = v["rc"],
                launched = v["launched"],
                base_s = v["s"],
                head_s = sp["head"][k]["s"],
                same = v["text"] == sp["head"][k]["text"],
                aa_same = v["text"] == sp["base_again"][k]["text"],
            )
            for k, v in sp["base"].items()
        }
        rec.summary(launches = table)
        print(json.dumps(table, indent = 1), flush = True)
        for k, t in table.items():
            if not t["same"]:
                x, y = sp["base"][k]["text"], sp["head"][k]["text"]
                i = next((i for i, (p, q) in enumerate(zip(x, y)) if p != q), min(len(x), len(y)))
                print(
                    "DIFF",
                    k,
                    "\nBASE",
                    x[max(0, i - 120) : i + 160],
                    "\nHEAD",
                    y[max(0, i - 120) : i + 160],
                    flush = True,
                )
        rec.check(
            "launches_identical",
            all(t["same"] for t in table.values()),
            [k for k, t in table.items() if not t["same"]],
        )
        rec.check(
            "null_identical",
            all(t["aa_same"] for t in table.values()),
            [k for k, t in table.items() if not t["aa_same"]],
        )
        rec.check(
            "agents_launched",
            sum(t["launched"] for t in table.values()) >= 6,
            sum(t["launched"] for t in table.values()),
        )
        rec.check(
            "one_probe_per_launch",
            all(t["head"] <= 1 for k, t in table.items() if not k.startswith("pi")),
            {k: [t["base"], t["head"]] for k, t in table.items()},
        )
        if a.no_npm or not shutil.which("npm"):
            return
        prefix = tmp / "npm"
        prefix.mkdir(exist_ok = True)
        up = run(UPDATE, head, tmp / "u", 0, env = {"NPM_PREFIX": str(prefix)})
        rec.summary(npm_update = up)
        print(json.dumps(up), flush = True)
        rec.check("update_outside_unsloth_is_seen", up["new"] != up["old"], up)
        subprocess.run(
            [
                shutil.which("npm"),
                "install",
                "-g",
                "--prefix",
                str(prefix),
                "opencode-ai",
                "@anthropic-ai/claude-code",
            ],
            check = False,
        )
        path = {"PATH": str(prefix if WIN else prefix / "bin") + os.pathsep + os.environ["PATH"]}
        real = {
            arm: run(REAL, t, tmp / "r", 0, env = path) for arm, t in (("base", base), ("head", head))
        }
        rec.summary(real_probe = real)
        print(json.dumps(real, indent = 1), flush = True)
        rec.check(
            "real_versions_equal",
            all(
                (real["base"][k] or {}).get("version") == (real["head"][k] or {}).get("version")
                for k in real["base"]
            ),
            "",
        )


if __name__ == "__main__":
    main()
