"""Runs ON the test machine: fetch llama.cpp prebuilt bundles, check them, start llama-server, ask, judge. Standard library only (Linux, macOS, Windows).
Usage: python -I smoke_node.py --spec spec.json --out result.json. spec: {tag, commit|null, model:{url,sha256}, software_vulkan, bundles:[{name,url|artifact,sha256,modes}]}"""
import argparse, glob, hashlib, json, os, platform, re, shutil, socket, struct, subprocess, sys, tarfile, time, urllib.error, urllib.request, zipfile
WIN, MAC = os.name == "nt", sys.platform == "darwin"
ap = argparse.ArgumentParser(); ap.add_argument("--spec", required=True); ap.add_argument("--out", required=True); ap.add_argument("--work", default="smoke_work"); a = ap.parse_args()
S = json.load(open(a.spec, encoding="utf-8")); W = os.path.abspath(a.work); os.makedirs(W, exist_ok=True); TAG = S["tag"]; BUILD = re.match(r"b(\d+)", TAG)[1]
R = {"machine": S.get("machine", ""), "host": platform.platform(), "arch": platform.machine(), "cpus": os.cpu_count(), "libc": "-".join(platform.libc_ver()), "bundles": {}}
def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        while b := f.read(1 << 22): h.update(b)
    return h.hexdigest()
def curl(url, p):   # the address of a held run's file is signed: it never goes into an error text, the logs are public
    r = subprocess.run(["curl", "-fsSL", "--retry", "20", "--retry-delay", "30", "--retry-max-time", "1200", "--retry-all-errors", "--connect-timeout", "30", "-o", p, url], stderr=subprocess.PIPE, text=True)
    if r.returncode: raise RuntimeError("download failed, curl code %d: %s" % (r.returncode, r.stderr.replace(url, "ADDRESS")[-300:]))
class NoRedir(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *x): return None
def artifact_url(api):  # the API answers 302 to a signed address; the token must not go along to it
    for i in range(6):
        try: urllib.request.build_opener(NoRedir).open(urllib.request.Request(api, headers={"Authorization": "Bearer " + os.environ["GH_TOKEN"], "Accept": "application/vnd.github+json", "User-Agent": "release-smoke"}), timeout=60)
        except urllib.error.HTTPError as e:
            if e.code in (301, 302, 307): return e.headers["Location"]
            if e.code in (401, 403, 404, 410) and i > 1: raise RuntimeError(f"artifact not readable: HTTP {e.code} {e.read()[:200]}")
        except OSError: pass
        time.sleep(5 * (i + 1))
    raise RuntimeError("artifact API gave no address")
# ---- libraries -------------------------------------------------------------------------------------------------------------------------------
def pe_imports(b):
    if b[:2] != b"MZ": return None, [], []
    o = struct.unpack_from("<I", b, 60)[0]; mach, ns = struct.unpack_from("<HH", b, o + 4); osz = struct.unpack_from("<H", b, o + 20)[0]; op = o + 24
    dd = op + (112 if struct.unpack_from("<H", b, op)[0] == 0x20B else 96); secs = [struct.unpack_from("<IIII", b, op + osz + 40 * i + 8) for i in range(ns)]
    off = lambda r: next(r - va + rp for vs, va, rs, rp in secs if va <= r < va + max(vs, rs)); out = [[], []]
    for k, (idx, step, nm) in enumerate(((1, 20, 12), (13, 32, 4))):
        r = struct.unpack_from("<I", b, dd + 8 * idx)[0]
        if not r: continue
        p = off(r)
        while n := struct.unpack_from("<I", b, p + nm)[0]: q = off(n); out[k].append(b[q:b.index(b"\0", q)].decode().lower()); p += step
    return mach, out[0], out[1]
HOST_LIBS = {"cuda": r"(lib)?(cudart|cublas|cublasLt|cuda|nvcuda)(64)?(_\d+)?(\.dll|\.so[.\d]*)$", "vulkan": r"(vulkan-1\.dll|libvulkan\.so\.1)$"}  # left to the machine on purpose: CUDA runtime + driver, Vulkan loader
def libs(d, name):
    """Libraries that neither the bundle nor this system has: {lib: [files that need it]}; the ones left to the machine on purpose go to `host`."""
    miss, arch, n = {}, set(), 0
    files = [f for f in glob.glob(d + "/**/*", recursive=True) if os.path.isfile(f) and not os.path.islink(f)]
    if WIN:
        have = {os.path.basename(f).lower() for f in files}; sysd = os.path.join(os.environ["SystemRoot"], "System32")
        for f in files:
            if f.lower().endswith((".dll", ".exe")):
                n += 1; m, hard, _ = pe_imports(open(f, "rb").read()); arch.add({0x8664: "x64", 0xAA64: "arm64"}.get(m, hex(m or 0)))
                for l in hard:
                    if l not in have and not l.startswith(("api-ms-", "ext-ms-")) and not os.path.exists(os.path.join(sysd, l)): miss.setdefault(l, []).append(os.path.basename(f))
    elif MAC:
        have = {os.path.basename(f) for f in glob.glob(d + "/**/*", recursive=True)}
        for f in files:
            if open(f, "rb").read(4) != b"\xcf\xfa\xed\xfe": continue
            n += 1; arch.add(subprocess.run(["lipo", "-archs", f], capture_output=True, text=True).stdout.strip())
            for l in subprocess.run(["otool", "-L", f], capture_output=True, text=True).stdout.splitlines()[1:]:
                l = l.split(" (")[0].strip()
                if l.startswith("@rpath/"):
                    if os.path.basename(l) not in have: miss.setdefault(l, []).append(os.path.basename(f))
                elif not l.startswith(("/usr/lib/", "/System/")): miss.setdefault(l, []).append(os.path.basename(f))  # a path of the build machine
    else:
        for f in files:
            with open(f, "rb") as h: e = h.read(20)
            if e[:4] != b"\x7fELF" or not (os.access(f, os.X_OK) or ".so" in f): continue
            n += 1; arch.add({62: "x64", 183: "arm64", 224: "amdgpu"}.get(struct.unpack_from("<H", e, 18)[0], "?"))
            if e[18] == 224: continue
            r = subprocess.run(["ldd", f], capture_output=True, text=True)
            for l in re.findall(r"(\S+) => not found|(version `[^']+' not found)", r.stdout + r.stderr): miss.setdefault(l[0] or l[1], []).append(os.path.basename(f))
    kind = next((k for k in HOST_LIBS if k in name), None); host = {k: v for k, v in miss.items() if kind and re.search(HOST_LIBS[kind], k, re.I)}
    return {"files": n, "arch": sorted(arch), "missing": {k: v[:4] for k, v in miss.items() if k not in host}, "from_machine": sorted(host)}
# ---- questions -------------------------------------------------------------------------------------------------------------------------------
QA = [("What is the capital of France? Answer in one word.", r"\bParis\b"), ("What is 17 + 25? Answer with the number only.", r"\b42\b"), ("Which planet do humans live on? Answer in one word.", r"\bEarth\b")]
TOOL = {"type": "function", "function": {"name": "get_weather", "description": "Get the current weather of a city", "parameters": {"type": "object", "properties": {"city": {"type": "string"}}, "required": ["city"]}}}
def post(port, body, stream=False):
    b = json.dumps({"temperature": 0, "seed": 1, "max_tokens": 128, "chat_template_kwargs": {"enable_thinking": False}, **body}).encode()
    r = urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{port}/v1/chat/completions", b, {"Content-Type": "application/json"}), timeout=900)
    return r if stream else json.load(r)
def ask(port, o):
    o["answers"], o["tok_s"], good = [], [], 0
    for q, want in QA:
        j = post(port, {"messages": [{"role": "user", "content": q}]}); t = j["choices"][0]["message"].get("content") or ""; o["answers"].append(t[:120]); good += bool(re.search(want, t))
        o["tok_s"].append(round(j.get("timings", {}).get("predicted_per_second", 0), 1))
    o["right"] = f"{good}/{len(QA)}"
    m = post(port, {"messages": [{"role": "user", "content": "What is the weather in Paris right now? Use the tool."}], "tools": [TOOL]})["choices"][0]
    try: c = m["message"]["tool_calls"][0]["function"]; o["tool"] = c["name"] == "get_weather" and "paris" in json.loads(c["arguments"])["city"].lower() and m["finish_reason"] == "tool_calls"
    except Exception: o["tool"] = False
    if not o["tool"]: o["tool_reply"] = json.dumps(m)[:600]
    text, n, done, fin = "", 0, False, None
    for l in post(port, {"messages": [{"role": "user", "content": "What is the capital of Italy? Answer in one short sentence."}], "stream": True}, True):
        l = l.decode("utf-8").strip()
        if l == "data: [DONE]": done = True; break
        if l.startswith("data: "):
            for ch in json.loads(l[6:]).get("choices", []): t = ch["delta"].get("content") or ""; text += t; n += bool(t); fin = ch.get("finish_reason") or fin
    o["stream"] = done and n >= 2 and fin == "stop" and "Rome" in text
    if not o["stream"]: o["stream_reply"] = [text[:200], n, done, fin]
    return good == len(QA) and o["tool"] and o["stream"]
def free_port():
    with socket.socket() as s: s.bind(("127.0.0.1", 0)); return s.getsockname()[1]
def launch(exe, model, mode, tag):
    """One start of the server. mode = {id, ngl, env, want}: `want` = pattern a model buffer name must match (the device provably used), or null."""
    o = {"started": False}; port = free_port(); lp = f"{W}/{tag}.{mode['id']}.log"; env = dict(os.environ, **mode.get("env", {}))
    try: o["devices"] = subprocess.run([exe, "--list-devices"], env=env, capture_output=True, text=True, timeout=180, encoding="utf-8", errors="replace").stdout.strip()[-500:]
    except subprocess.TimeoutExpired: o["devices"] = "TIMEOUT"
    with open(lp, "w") as log:
        s = subprocess.Popen([exe, "-m", model, "--host", "127.0.0.1", "--port", str(port), "-c", "4096", "-np", "1", "--jinja", "-lv", "4", "-ngl", str(mode["ngl"])], env=env, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
        t0 = time.time(); ok = False
        try:
            while time.time() - t0 < 600 and s.poll() is None:
                try: o["started"] = urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=5).status == 200
                except Exception: time.sleep(0.5)
                if o["started"]: break
            o["start_s"] = round(time.time() - t0, 1)
            if o["started"]: ok = ask(port, o)
        except Exception as x: o["error"] = repr(x)[:400]
        o["alive_at_end"] = s.poll() is None
        if not o["alive_at_end"]: o["exit"] = s.returncode
        else:
            s.terminate()
            try: s.wait(30)
            except subprocess.TimeoutExpired: s.kill(); s.wait(30); o["had_to_kill"] = True
    L = open(lp, encoding="utf-8", errors="replace").read(); o["buffers"] = sorted(set(re.findall(r"(\S+) +model buffer size", L))); o["backends"] = sorted(set(re.findall(r"loaded (\S+) backend", L)))
    o["used"] = bool(mode.get("want")) and any(re.search(mode["want"], b) for b in o["buffers"])
    o["ok"] = bool(ok and o["alive_at_end"] and (o["used"] or not mode.get("want")))
    if not o["ok"]: o["log_tail"] = L[-3000:]; o["log_load"] = [l[:200] for l in L.splitlines() if re.search(r"load_backend|vulkan|error|fail", l, re.I)][:15]
    return o
def bundle(b, model):
    n = b["name"]; r = {"ok": False}; ext = ".zip" if b["file"].endswith(".zip") else ".tar.gz"; d = f"{W}/b"; shutil.rmtree(d, ignore_errors=True); os.makedirs(d); p = f"{W}/pkg{ext}"
    t0 = time.time()
    if b.get("artifact"):  # an artifact is a zip around the bundle; GitHub's own digest of that zip is the only checksum before a release exists
        curl(artifact_url(b["artifact"]), f"{W}/art.zip"); r["sha256_ok"] = sha(f"{W}/art.zip") == b["sha256"]
        with zipfile.ZipFile(f"{W}/art.zip") as z:
            r["files_in_artifact"] = z.namelist(); z.extract(b["file"], W); os.replace(f"{W}/{b['file']}", p)
        os.remove(f"{W}/art.zip")
    else: curl(b["url"], p); r["sha256_ok"] = sha(p) == b["sha256"]
    r["mb"] = os.path.getsize(p) >> 20; r["download_s"] = round(time.time() - t0, 1)
    if ext == ".zip":
        with zipfile.ZipFile(p) as z: z.extractall(d)
    else:
        with tarfile.open(p) as z: z.extractall(d, filter="data")
    os.remove(p); exe = [x for x in glob.glob(d + "/**/llama-server" + (".exe" if WIN else ""), recursive=True) if os.path.isfile(x)][0]
    r["libs"] = libs(d, n); r["unpacked_mb"] = sum(os.path.getsize(f) for f in glob.glob(d + "/**/*", recursive=True) if os.path.isfile(f) and not os.path.islink(f)) >> 20
    v = subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=180, encoding="utf-8", errors="replace"); t = v.stdout + v.stderr; r["version"] = t.strip()[-300:]; c = re.search(r"commit (\w+)|\((\w{7,})\)", t); r["commit"] = c and (c[1] or c[2])
    r["version_ok"] = v.returncode == 0 and bool(re.search(rf"\b{BUILD}\b", t)) and "Unsloth" in t and (not S.get("commit") or bool(r["commit"]) and S["commit"].startswith(r["commit"]))
    if WIN:
        g = subprocess.run(["powershell", "-NoProfile", "-Command", f"(Get-ChildItem -Path '{os.path.dirname(exe)}' -Include *.exe,*.dll -Recurse | Get-AuthenticodeSignature | Group-Object Status | ForEach-Object {{ $_.Name + ':' + $_.Count }}) -join ' '"], capture_output=True, text=True); r["signatures"] = g.stdout.strip()
    r["modes"] = {}
    for m in b["modes"]:
        if m["id"].startswith("software") and not SOFT: r["modes"][m["id"]] = {"ok": None, "why": SOFTWHY}; continue
        r["modes"][m["id"]] = launch(exe, model, {**m, "env": {**m.get("env", {}), **(SOFT or {} if m["id"].startswith("software") else {})}}, n)
    r["ok"] = bool(r["sha256_ok"] and r["version_ok"] and not r["libs"]["missing"] and all(x["ok"] is not False for x in r["modes"].values())); shutil.rmtree(d, ignore_errors=True); return r
def software_vulkan():
    """A software Vulkan driver (Mesa lavapipe): the environment that selects it, or None and the reason. Only for the 'software' modes, AFTER the bundle ran without one."""
    try:
        if WIN:
            if platform.machine().lower() not in ("amd64", "x86_64"): return None, "no software Vulkan driver for Windows ARM64"
            d = f"{W}/lvp"; os.makedirs(d, exist_ok=True); u = S["software_vulkan"]; curl(u["mesa"], f"{W}/m.7z"); curl(u["loader"], f"{W}/l.zip")
            subprocess.run(["7z", "x", "-y", f"-o{d}", f"{W}/m.7z"], check=True, stdout=subprocess.DEVNULL); subprocess.run(["7z", "x", "-y", f"-o{d}/loader", f"{W}/l.zip"], check=True, stdout=subprocess.DEVNULL)
            icd = [x for x in glob.glob(d + "/**/lvp_icd*.json", recursive=True) if "x64" in x][0]; dll = [x for x in glob.glob(d + "/loader/**/vulkan-1.dll", recursive=True) if "x64" in x][0]
            shutil.copy(dll, os.path.join(os.environ["SystemRoot"], "System32")); import winreg  # as a driver setup does it: loader in System32, driver in the registry (an elevated process ignores VK_DRIVER_FILES)
            with winreg.CreateKeyEx(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Khronos\Vulkan\Drivers", 0, winreg.KEY_ALL_ACCESS | winreg.KEY_WOW64_64KEY) as key: winreg.SetValueEx(key, os.path.normpath(icd), 0, winreg.REG_DWORD, 0)
            return {"GGML_VK_VISIBLE_DEVICES": "0"}, ""
        subprocess.run("sudo apt-get -qq update; sudo DEBIAN_FRONTEND=noninteractive apt-get -qq install -y libvulkan1 mesa-vulkan-drivers >/dev/null", shell=True, check=True)
        return {"VK_DRIVER_FILES": sorted(glob.glob("/usr/share/vulkan/icd.d/lvp_icd*.json"))[0], "VK_ICD_FILENAMES": sorted(glob.glob("/usr/share/vulkan/icd.d/lvp_icd*.json"))[0], "GGML_VK_VISIBLE_DEVICES": "0"}, ""
    except Exception as x: return None, "driver install failed: " + repr(x)[:300]
model = S["model"].get("path") or f"{W}/m.gguf"
if not S["model"].get("path"): curl(S["model"]["url"], model)
assert not S["model"].get("sha256") or sha(model) == S["model"]["sha256"], "model checksum"
SOFT, SOFTWHY = None, ""
for i, b in enumerate(S["bundles"]):
    soft = [m for m in b["modes"] if m["id"].startswith("software")]; hard = [m for m in b["modes"] if m not in soft]
    try:
        r = bundle({**b, "modes": hard}, model)
        if soft:  # second pass with the driver installed: the first pass must see the machine as it was
            if not SOFT: SOFT, SOFTWHY = software_vulkan()
            q = bundle({**b, "modes": soft}, model); r["modes"].update(q["modes"]); r["ok"] = r["ok"] and q["ok"]
    except Exception as x: r = {"ok": False, "error": repr(x)[:800]}
    R["bundles"][b["name"]] = r; json.dump(R, open(a.out, "w", encoding="utf-8"), indent=1); print(("PASS " if r["ok"] else "FAIL ") + b["name"], json.dumps(r)[:6000], flush=True)
bad = [n for n, r in R["bundles"].items() if not r["ok"]]; print("RESULT", f"FAIL {bad}" if bad else "PASS"); sys.exit(bool(bad))
