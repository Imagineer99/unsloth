#!/usr/bin/env python3
"""`unsloth start codex` against a real Studio and a real small GGUF on CPU: "Model loaded" line -> agent process (#25721).

One Studio is installed from this tree; only start.py is swapped between runs (merge base / head, alternating).

    python jobs/start_real.py --out job.json [--base-ref SHA] [--runs 5]
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import re
import shutil
import socket
import statistics as st
import subprocess
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
WIN = os.name == "nt"
BASE_SHA = "cca1e5b08a29e591ab6d8969414a3762f3d2b7d1"
F = "unsloth_cli/commands/start.py"


def closed(port, wait = 40):
    end = time.time() + wait
    while time.time() < end:
        with socket.socket() as s:
            s.settimeout(1)
            if s.connect_ex(("127.0.0.1", port)):
                return True
        time.sleep(0.5)
    return False


def main():
    from _common import JobRecorder

    ap = argparse.ArgumentParser()
    ap.add_argument("--tiny", action = "store_true", help = "accepted for the staging leg; no effect")
    ap.add_argument("--out", default = "outputs/jobs/start_real.json")
    ap.add_argument("--base-ref", default = BASE_SHA)
    ap.add_argument("--gguf", default = "unsloth/gemma-3-270m-it-GGUF")
    ap.add_argument("--variant", default = "Q4_K_M")
    ap.add_argument("--runs", type = int, default = 5)
    a = ap.parse_args()
    a._job, a.model, a.backend, a.max_steps = "start_real", a.gguf, "cli", 0
    if not os.environ.get("GITHUB_ACTIONS"):
        raise SystemExit("start_real.py swaps start.py in the checkout: CI runners only")
    repo = Path.cwd()
    tmp = Path(os.environ["RUNNER_TEMP"]).resolve() / "sr"
    for d in ("home", "bin", "proj", "tmp"):
        (tmp / d).mkdir(parents = True, exist_ok = True)
    studio = tmp / "studio"
    with JobRecorder(a, backend_hint = "cli") as rec:
        rec.summary(os = platform.platform())
        subprocess.run(
            [
                "git",
                "fetch",
                "-q",
                "--depth",
                "1",
                "https://github.com/unslothai/unsloth",
                a.base_ref,
            ],
            check = True,
        )
        base = subprocess.run(
            ["git", "show", f"{a.base_ref}:{F}"], check = True, capture_output = True
        ).stdout
        head = (repo / F).read_bytes()
        rec.check("arms_differ", b"_StartLogWatch" in head and b"_StartLogWatch" not in base)
        env = dict(
            os.environ,
            UNSLOTH_STUDIO_HOME = str(studio),
            UNSLOTH_SKIP_AUTOSTART = "1",
            UNSLOTH_NONINTERACTIVE = "1",
            UV_NO_MODIFY_PATH = "1",
            NO_COLOR = "1",
            PYTHONIOENCODING = "utf-8",
        )
        t0 = time.time()
        cmd = (
            [
                "powershell",
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                "install.ps1",
                "--local",
                "--no-torch",
            ]
            if WIN
            else ["bash", "install.sh", "--local", "--no-torch"]
        )
        rc = subprocess.run(cmd, cwd = repo, env = env, timeout = 2700).returncode
        rec.summary(install_s = round(time.time() - t0))
        py = studio / "unsloth_studio" / ("Scripts/python.exe" if WIN else "bin/python")
        if not rec.check("studio_installed", rc == 0 and py.exists(), f"rc={rc} {py}"):
            return
        env.update(
            HOME = str(tmp / "home"),
            USERPROFILE = str(tmp / "home"),
            CODEX_HOME = str(tmp / "codex"),
            CUDA_VISIBLE_DEVICES = "",
            TMPDIR = str(tmp / "tmp"),
            TEMP = str(tmp / "tmp"),
            TMP = str(tmp / "tmp"),
            PATH = str(tmp / "bin") + os.pathsep + os.environ["PATH"],
        )
        for k in ("UNSLOTH_IS_PRESENT", "PYTHONPATH", "STUDIO_HOME"):
            env.pop(k, None)
        found = subprocess.run(
            [str(py), "-c", "import unsloth_cli.commands.start as s; print(s.__file__)"],
            cwd = tmp / "proj",
            env = env,
            capture_output = True,
            text = True,
        )
        target = Path((found.stdout.strip().splitlines() or ["missing"])[-1])
        if not rec.check("start_py_found", target.is_file(), f"{target} {found.stderr[-600:]}"):
            return
        calls, opened = tmp / "calls", tmp / "opened"
        note = tmp / "note.py"
        note.write_text(f"import time; open({str(opened)!r}, 'w').write(str(time.time()))\n")
        if WIN:
            (tmp / "bin" / "codex.cmd").write_text(
                f'@echo off\r\nif "%~1"=="--version" (\r\n>>"{calls}" echo v\r\necho codex-cli 0.180.0\r\nexit /b 0\r\n)\r\n"{sys.executable}" -I -S "{note}"\r\nexit /b 0\r\n'
            )
        else:
            stub = tmp / "bin" / "codex"
            stub.write_text(
                f'#!/bin/sh\nif [ "$1" = "--version" ]; then echo v >> "{calls}"; echo "codex-cli 0.180.0"; exit 0; fi\n"{sys.executable}" -I -S "{note}"\n'
            )
            stub.chmod(0o755)
        exe = studio / "unsloth_studio" / ("Scripts/unsloth.exe" if WIN else "bin/unsloth")
        cli = [str(exe)] if exe.exists() else [str(py), "-c", "from unsloth_cli import app; app()"]

        def once(arm, port):
            target.write_bytes({"base": base, "head": head}[arm])
            calls.write_text("")
            opened.unlink(missing_ok = True)
            for f in (tmp / "tmp").glob("unsloth-start-server-*"):
                f.unlink()
            e, seen, stop = (
                dict(env, UNSLOTH_STUDIO_URL = f"http://127.0.0.1:{port}"),
                {},
                threading.Event(),
            )

            def watch():
                while not stop.is_set():
                    for f in (tmp / "tmp").glob("unsloth-start-server-*.log"):
                        if b"Model loaded:" in f.read_bytes():
                            seen["at"] = time.time()
                            return
                    time.sleep(0.005)

            threading.Thread(target = watch, daemon = True).start()
            t0 = time.time()
            with open(tmp / "out.txt", "wb") as out:
                try:
                    rc = subprocess.run(
                        [*cli, "start", "codex", "--model", a.gguf, "--gguf-variant", a.variant],
                        cwd = tmp / "proj",
                        env = e,
                        stdin = subprocess.DEVNULL,
                        stdout = out,
                        stderr = subprocess.STDOUT,
                        timeout = 1200,
                    ).returncode
                except subprocess.TimeoutExpired:
                    rc = "timeout"
            stop.set()
            text = (tmp / "out.txt").read_text(encoding = "utf-8", errors = "replace")
            log = "\n".join(
                f.read_text(encoding = "utf-8", errors = "replace")
                for f in (tmp / "tmp").glob("unsloth-start-server-*.log")
            )
            r = dict(
                arm = arm,
                rc = rc,
                version_calls = len(calls.read_text().split()),
                total = round(time.time() - t0, 2),
            )
            if opened.exists() and "at" in seen:
                o = float(opened.read_text())
                r.update(wait = round(o - seen["at"], 3), to_agent = round(o - t0, 2))
            subprocess.run(
                [*cli, "studio", "stop"],
                env = e,
                stdin = subprocess.DEVNULL,
                stdout = subprocess.DEVNULL,
                stderr = subprocess.STDOUT,
                timeout = 180,
            )
            r["stopped"] = closed(port)
            rec.step(**r)
            print(json.dumps(r), flush = True)
            if "wait" not in r:
                print(
                    re.sub(
                        r"sk-unsloth-\S+",
                        "<key>",
                        text[-2500:] + "\n--- server log\n" + log[-3500:],
                    ),
                    flush = True,
                )
            return dict(r, text = text)

        port, rows = 18900, []
        try:
            warm = once("base", port)
            print(re.sub(r"sk-unsloth-\S+", "<key>", warm["text"][-2500:]), flush = True)
            if not rec.check("warmup_opened_the_agent", "wait" in warm, warm["rc"]):
                return
            for i in range(a.runs):
                for arm in ("base", "head") if i % 2 == 0 else ("head", "base"):
                    port += 1
                    rows.append(once(arm, port))
        finally:
            target.write_bytes(head)
        res = {}
        for arm in ("base", "head"):
            w = [r["wait"] for r in rows if r["arm"] == arm and "wait" in r]
            res[arm] = dict(
                wait = w,
                median = round(st.median(w), 3) if w else None,
                max = max(w, default = None),
                to_agent = [r.get("to_agent") for r in rows if r["arm"] == arm],
                version_calls = sorted({r["version_calls"] for r in rows if r["arm"] == arm}),
            )
        rec.summary(real = res)
        print("REAL", json.dumps(res), flush = True)
        norm = {re.sub(r"[\d.]+", "N", r["text"]) for r in rows}
        rec.check(
            "every_run_opened_the_agent",
            all("wait" in r and r["rc"] == 0 and r["stopped"] for r in rows),
            [r["rc"] for r in rows],
        )
        rec.check("same_terminal_output", len(norm) == 1, len(norm))
        if len(norm) > 1:
            for n in sorted(norm):
                print("OUTPUT", n[-1500:], flush = True)
        rec.check(
            "head_opens_sooner",
            res["head"]["median"] is not None
            and res["base"]["median"] is not None
            and res["head"]["median"] < res["base"]["median"],
            res,
        )
    shutil.rmtree(tmp / "home", ignore_errors = True)


if __name__ == "__main__":
    main()
