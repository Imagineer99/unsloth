"""Disposable comparison. Run production install.sh through its venv stage only."""
import hashlib
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess as sp
import sys
import tempfile
import urllib.request

BASE = "8cdaafe6bd7fe9f1475683a2da23b3faacb373f2"
HEAD = "7f1908b4b3a034b50dde0c8b5d63759edd78dfb5"
assert platform.system() == "Darwin"
def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()
def executable(p, body):
    p.write_text("#!/bin/sh\n" + body)
    p.chmod(0o755)
def main(d):
    cfg = {}
    for label, rev in (("base", BASE), ("head", HEAD)):
        tree = d / label
        sp.run(["git", "init", "-q", str(tree)], check=True)
        sp.run(["git", "-C", tree, "fetch", "-q", "--depth=1", "https://github.com/unslothai/unsloth.git", rev], check=True)
        sp.run(["git", "-C", tree, "checkout", "-q", "--detach", "FETCH_HEAD"], check=True)
        assert sp.check_output(["git", "-C", tree, "rev-parse", "HEAD"], text=True).strip() == rev
        src = (tree / "install.sh").read_text()
        marker = "\n# Bump all three ceilings when the next minor is validated;"
        assert src.count(marker) == 1 and 'step "venv" "using environment"' in src.split(marker)[0][-220:]
        driver = tree / "probe-install.sh"
        driver.write_text(src.replace(marker, '\nprintf "%s\\n" "$(command -v uv)" > "$HOME/selected"\nexit 0\n' + marker, 1))
        sp.run(["/bin/sh", "-n", driver], check=True)
        home = d / (label + "-home")
        bin_ = home / "cargo bin"
        bin_.mkdir(parents=True)
        u = bin_ / "uv"
        executable(u, """printf '%s\\n' "$*" >> "$HOME/calls"
case "$1" in --version) echo 'uv 1.4.2';; --help) echo 'Usage: uv [OPTIONS] [NEW_VERSION]';; *) exit 2;; esac
""")
        # Make the production capability check select its macOS watchdog branch.
        executable(bin_ / "timeout", "exit 127\n")
        executable(bin_ / "curl", """printf '%s\\n' "$*" >> "$HOME/curl-calls"
for arg do case "$arg" in file://*) exec /usr/bin/curl "$@";; esac; done
exit 22
""")
        cfg[label] = tree, driver, home, bin_, sha(u)
    arch = {"arm64":"aarch64","x86_64":"x86_64"}[platform.machine()]
    match = re.search(r'uv-' + arch + r'-apple-darwin\.tar\.gz\)\s*echo "(packages/[^" ]+\.whl) ([0-9a-f]{64})"', src)
    assert match
    rel, digest = match.groups()
    wheel = d / "mirror" / rel
    wheel.parent.mkdir(parents=True)
    urllib.request.urlretrieve("https://files.pythonhosted.org/" + rel, wheel)
    assert sha(wheel) == digest
    print("macOS", platform.mac_ver()[0], arch, "wheel sha256", digest, flush=True)
    for stage in ("base", "head", "reuse"):
        label = "head" if stage == "reuse" else stage
        tree, driver, home, bin_, original = cfg[label]
        (home / "tmp").mkdir(exist_ok=True)
        curls = home / "curl-calls"
        previous = curls.read_text() if curls.exists() else ""
        path = os.pathsep.join(map(str, (bin_, Path(sys.executable).parent, "/usr/bin", "/bin", "/usr/sbin", "/sbin", "/opt/homebrew/bin", "/usr/local/bin")))
        env = dict(HOME=str(home), PATH=path, TMPDIR=str(home / "tmp"), UV_CACHE_DIR=str(home / "cache"), UV_OFFLINE="1", UV_PYTHON_DOWNLOADS="never", UNSLOTH_SKIP_AUTOSTART="1", UNSLOTH_UV_WHEEL_MIRROR=(d / ("unavailable" if stage == "reuse" else "mirror")).as_uri())
        r = sp.run(["/bin/sh", driver, "--local", "--no-torch", "--python", f"{sys.version_info.major}.{sys.version_info.minor}"], cwd=tree, env=env, text=True, stdout=sp.PIPE, stderr=sp.STDOUT, timeout=210)
        print(stage, BASE if label == "base" else HEAD, "exit", r.returncode, r.stdout[-4000:], flush=True)
        calls = (home / "calls").read_text().splitlines()
        private = home / ".unsloth/studio/uv/uv"
        venv = home / ".unsloth/studio/unsloth_studio"
        assert sha(bin_ / "uv") == original
        if stage == "base":
            assert r.returncode == 2 and any(x.startswith("venv ") for x in calls) and not (venv/"pyvenv.cfg").exists(), calls
        else:
            assert r.returncode == 0 and all(not x.startswith("venv ") for x in calls), calls
            assert (home / "selected").read_text().strip() == str(private) and (venv/"pyvenv.cfg").is_file()
            print(sp.check_output([private, "--version"], text=True).strip(), flush=True)
            sp.run([venv/"bin/python", "-c", "import sys; assert sys.prefix != sys.base_prefix; print(sys.version)"], check=True)
            if stage == "reuse":
                added = curls.read_text()[len(previous):]
                assert not any(x in added for x in ("uv-0.13.5", "/uv/0.13.5", "uv/releases/download", "/unavailable/")), added
        print("PASS", stage, "foreign sha256", original, "calls", calls, flush=True)
with tempfile.TemporaryDirectory(dir=os.environ["RUNNER_TEMP"]) as tmp:
    main(Path(tmp))
