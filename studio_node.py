"""Runs ON the test machine: Studio's real installer (./studio) installs release TAG, with the archive download cut off, corrupted or killed. Usage: python studio_node.py TAG OLD_TAG OUT.json
The archive comes from a local HTTP server that holds the real file and breaks the connection on request; every other request goes to GitHub as usual.
The server can continue a file (Range, If-Range, ETag, as GitHub does) or refuse to ("old-" actions). Since #25780 the installer continues an interrupted download, also in the next start.
Old and new release can have the same build number (hotfixes), so the release tag in the install's marker file decides which one is there."""
import hashlib, http.server, json, os, platform, re, shutil, subprocess, sys, threading, time, urllib.request
ARCH = re.compile(r"/(app-|llama-b)[^/]*\.(zip|tar\.gz)$")
if sys.argv[1] == "--installer":  # child: the installer itself, archive requests sent to the local server
    port = sys.argv[2]; sys.argv = ["install_llama_prebuilt.py"] + sys.argv[3:]; sys.path.insert(0, os.path.abspath("studio")); import runpy, prebuilt_core as C
    real = C._URL_OPENER.open
    def opened(req, *a, **k):
        u = req.full_url if hasattr(req, "full_url") else req
        return urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{port}/?u={u}", headers={n: req.get_header(n) for n in ("Range", "If-range") if hasattr(req, "get_header") and req.get_header(n)}), timeout=k.get("timeout", 120)) if ARCH.search(u) else real(req, *a, **k)
    C._URL_OPENER.open = opened; runpy.run_path("studio/install_llama_prebuilt.py", run_name="__main__"); sys.exit(0)
TAG, OLD, OUT = sys.argv[1:4]; WIN = os.name == "nt"; W = os.path.abspath("studio_work"); shutil.rmtree(W, ignore_errors=True); os.makedirs(W); cache, plan, hits = {}, [], []
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        u = self.path.split("?u=", 1)[1]
        if u not in cache: p = f"{W}/a{len(cache)}"; subprocess.run(["curl", "-fsSL", "--retry", "6", "-o", p, u], check=True); cache[u] = open(p, "rb").read()
        d = cache[u]; act = plan[min(len(hits), len(plan) - 1)] if plan else "ok"; tag = '"%s"' % hashlib.sha256(d).hexdigest()[:32]; old = act.startswith("old-"); act = act.replace("old-", ""); m = re.match(r"bytes=(\d+)-$", self.headers.get("Range") or ""); at = int(m[1]) if m and not old and self.headers.get("If-Range", tag) == tag else 0; h = {"do": act, "file": u.rsplit("/", 1)[1], "asked_from": int(m[1]) if m else 0, "from": at, "of": len(d), "sent": 0}; hits.append(h)
        if at >= len(d): self.send_response(416); self.send_header("Content-Range", "bytes */%d" % len(d)); self.send_header("Content-Length", "0"); self.end_headers(); return
        self.send_response(206 if at else 200); self.send_header("Content-Length", str(len(d) - at)); at and self.send_header("Content-Range", "bytes %d-%d/%d" % (at, len(d) - 1, len(d))); old or [self.send_header(*x) for x in (("ETag", tag), ("Accept-Ranges", "bytes"))]; self.end_headers(); half = len(d) // 2; b = d[at:] if act in ("ok", "flip") else d[at:half]   # cut / hang: never more than the first half of the file
        if act == "flip": k = len(b) // 2; b = b[:k] + bytes([b[k] ^ 255]) + b[k + 1:]
        try:
            for k in range(0, len(b), 1 << 20): self.wfile.write(b[k:k + (1 << 20)]); h["sent"] += len(b[k:k + (1 << 20)])
            self.wfile.flush()
            if act == "hang": time.sleep(90)
            if act in ("cut", "hang"): self.connection.close()
        except OSError: pass
srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H); threading.Thread(target=srv.serve_forever, daemon=True).start(); PORT = str(srv.server_address[1])
def install(d, faults, tag="", kill=False):
    plan[:] = faults; hits.clear(); lp = f"{W}/log.txt"
    with open(lp, "w") as l:
        p = subprocess.Popen([sys.executable, os.path.abspath(__file__), "--installer", PORT, "--install-dir", d, "--llama-tag", "latest", "--published-repo", "unslothai/llama.cpp", *(["--published-release-tag", tag] if tag else [])], stdout=l, stderr=subprocess.STDOUT)
        if kill:
            t = time.time()
            while not hits and p.poll() is None and time.time() - t < 300: time.sleep(0.2)
            time.sleep(4); p.kill(); rc = "killed" if p.wait() is not None else "?"
        else: rc = p.wait(1500)
    return rc, open(lp, encoding="utf-8", errors="replace").read()
def engine(d):
    """(engine files present, version text, tag in the marker, leftovers beside the install)"""
    f = [os.path.join(r, x) for r, _, xs in os.walk(d) for x in xs]; ex = [x for x in f if os.path.basename(x) in ("llama-server", "llama-server.exe")]; v = tag = None
    if ex: v = subprocess.run([sorted(ex, key=len)[0] if not WIN else ex[0], "--version"], capture_output=True, text=True, timeout=120); v = (re.search(r"build \d+, commit \w+|version: [^\n]*", v.stdout + v.stderr) or [f"rc {v.returncode}"])[0]
    m = os.path.join(d, "UNSLOTH_PREBUILT_INFO.json")
    if os.path.exists(m): j = json.load(open(m, encoding="utf-8")); tag = j.get("release_tag") or j.get("published_release_tag") or j.get("tag"); asset = j.get("asset") or j.get("asset_name"); tag = [tag, asset]
    b = os.path.basename(d); par = os.path.dirname(d); left = sorted(x for x in os.listdir(par) if b in x and x != b); st = os.path.join(par, ".staging"); left += [".staging/" + x for x in os.listdir(st)] if os.path.isdir(st) else []
    return bool(ex), v, tag, left
R = {"host": platform.platform(), "arch": platform.machine(), "cases": {}}
def case(n, d, faults, good, tag="", kill=False):
    t = time.time()
    try:
        rc, log = install(d, faults, tag, kill); e = engine(d); ok = bool(good(rc, e, log)); r = {"ok": ok, "rc": rc, "requests": [[x["do"], x["asked_from"], x["from"], x["sent"]] for x in hits], "file": [hits[0]["file"], hits[0]["of"]] if hits else None, "engine": e[0], "version": e[1], "marker": e[2], "leftovers": e[3], "s": round(time.time() - t), "log": [l[:220] for l in log.splitlines() if re.search(r"retry|resum|from the beginning|wrong checksum|mismatch|verified|failed|closed|fallback|kept|keeping|active", l, re.I)][-9:]}
        if not ok: r["log_tail"] = log[-3000:]
    except Exception as x: r = {"ok": False, "error": repr(x)[:500]}
    R["cases"][n] = r; print("PASS" if r["ok"] else "FAIL", n, json.dumps(r)[:3500], flush=True); json.dump(R, open(OUT, "w"), indent=1)
is_tag = lambda e, t: bool(e[0] and e[1] and e[2] and e[2][0] == t); RES = "download_resumable" in open("studio/prebuilt_core.py", encoding="utf-8").read(); R["installer_can_resume"] = RES
new = lambda rc, e, l: rc == 0 and is_tag(e, TAG); nothing = lambda rc, e, l: rc != 0 and not e[0]; n = lambda: len(hits)
goes_on = lambda i=0: not RES or n() > i and hits[i]["from"] > 0 and hits[i]["from"] + hits[i]["sent"] == hits[i]["of"]   # request i went on inside the file and brought the rest, not more
case("cut once, then the rest", f"{W}/x1/llama.cpp", ["cut", "ok"], lambda rc, e, l: new(rc, e, l) and n() == 2 and goes_on(1))
case("cut every time", f"{W}/x2/llama.cpp", ["cut"], lambda rc, e, l: nothing(rc, e, l) and n() >= 2)
case("next start after it goes on", f"{W}/x2/llama.cpp", ["ok"], lambda rc, e, l: new(rc, e, l) and n() == 1 and goes_on())
case("cut once, server cannot continue", f"{W}/x7/llama.cpp", ["old-cut", "old-ok"], lambda rc, e, l: new(rc, e, l) and hits[-1]["sent"] == hits[-1]["of"])
case("wrong byte once, then good", f"{W}/x3/llama.cpp", ["flip", "ok"], lambda rc, e, l: new(rc, e, l) and "mismatch" in l)
case("wrong byte in the continued part", f"{W}/x8/llama.cpp", ["cut", "flip", "ok"], lambda rc, e, l: new(rc, e, l) and n() == 3 and hits[2]["from"] == 0)
case("wrong byte every time", f"{W}/x4/llama.cpp", ["flip"], lambda rc, e, l: nothing(rc, e, l) and "mismatch" in l)
case("installer killed in the download", f"{W}/x5/llama.cpp", ["hang"], lambda rc, e, l: not e[0], kill=True)
case("next start after the kill goes on", f"{W}/x5/llama.cpp", ["ok"], lambda rc, e, l: new(rc, e, l) and goes_on())
case("older release installed", f"{W}/x6/llama.cpp", ["ok"], lambda rc, e, l: rc == 0 and is_tag(e, OLD), OLD)
case("update cut every time: old engine stays", f"{W}/x6/llama.cpp", ["cut"], lambda rc, e, l: is_tag(e, OLD) and n() >= 2, TAG)
case("update, good", f"{W}/x6/llama.cpp", ["ok"], lambda rc, e, l: new(rc, e, l) and goes_on(), TAG)
bad = [n for n, r in R["cases"].items() if not r["ok"]]; print("RESULT", f"FAIL {bad}" if bad else "PASS"); sys.exit(bool(bad))
