"""g4stream.py : what a client gets when Gemma 4 opens and closes a channel without a name, public package, streamed and not"""
import json, os, re, subprocess, sys, time, urllib.request, urllib.error, tarfile, glob
from pathlib import Path
OUT = Path.cwd() / "out"; OUT.mkdir(exist_ok=True); W = Path("/content/g4s") if Path("/content").exists() else Path.cwd() / "g4s"; W.mkdir(exist_ok=True); T0 = time.time()
def log(*a): print("[%5.0f]" % (time.time() - T0), *a, flush=True)
TAG = sys.argv[1] if len(sys.argv) > 1 else "b13656-mix-852f67f"
subprocess.run([sys.executable, "-m", "pip", "install", "-q", "huggingface_hub[hf_xet]"], check=False)
from huggingface_hub import hf_hub_download, list_repo_files
R = "unsloth/gemma-4-E2B-it-GGUF"; fs = [f for f in list_repo_files(R) if f.endswith(".gguf") and "mmproj" not in f and "/" not in f]; log(fs)
f = next(x for q in ("UD-Q4_K_XL", "Q4_K_M", "Q4_0") for x in fs if q in x); M = hf_hub_download(R, f, local_dir=str(W)); log("model", f)
u = f"https://github.com/unslothai/llama.cpp/releases/download/{TAG}/app-{TAG}-linux-x64-cpu.tar.gz"; t = W / "app.tgz"; urllib.request.urlretrieve(u, t); D = W / "app"; D.mkdir(exist_ok=True); tarfile.open(t).extractall(D, filter="data")
if len(sys.argv) > 2 and sys.argv[2] == "fix":   # the same public source with the parser change, built here
    q = W / "src.tgz"; urllib.request.urlretrieve(f"https://github.com/unslothai/llama.cpp/releases/download/{TAG}/llama.cpp-source-{TAG}.tar.gz", q); X = W / "src"; X.mkdir(exist_ok=True); tarfile.open(q).extractall(X, filter="data")
    g = next(X.rglob("common/parsers/gemma4.cpp")); r = g.parents[2]; c = g.read_text()
    a = """        auto thought = (p.peek(channel_start) + consume_empty_channels + p.ref("thought")) | p.negate(channel_start);\n"""; assert c.count(a) == 1
    g.write_text(c.replace(a, """        auto unnamed_channel = p.gbnf(p.one_or_more(channel_start) + channel_end, "");\n        auto thought = unnamed_channel | (p.peek(channel_start) + consume_empty_channels + p.ref("thought")) | p.negate(channel_start);\n"""))
    def sh(c):
        z = subprocess.run(["bash", "-c", c], capture_output=True, text=True); (OUT / "build.log").open("a").write(z.stdout[-200000:] + z.stderr[-200000:])
        if z.returncode: log("BUILD FAILED", (z.stdout + z.stderr)[-3000:]); sys.exit(2)
    sh("command -v ninja || pip install -q ninja"); sh(f"cmake -S {r} -B {W}/b -G Ninja -DCMAKE_BUILD_TYPE=Release -DBUILD_SHARED_LIBS=ON -DLLAMA_BUILD_TESTS=OFF -DLLAMA_BUILD_EXAMPLES=OFF -DLLAMA_OPENSSL=OFF -DLLAMA_CURL=OFF -DLLAMA_BUILD_UI=OFF -DLLAMA_USE_PREBUILT_UI=OFF"); sh(f"cmake --build {W}/b -j{os.cpu_count()} --target llama-server"); D = W / "b"; log("built")
S = next(p for p in D.rglob("llama-server") if p.is_file()); env = dict(os.environ, LD_LIBRARY_PATH=str(S.parent)); log(subprocess.run([str(S), "--version"], env=env, capture_output=True, text=True).stderr[-300:])
P = 18080
def call(path, body=None, stream=False, timeout=300):
    r = urllib.request.Request(f"http://127.0.0.1:{P}{path}", data=None if body is None else json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(r, timeout=timeout) as x: return x.status, x.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e: return e.code, e.read().decode("utf-8", "replace")
    except Exception as e: return -1, repr(e)
def start(extra, name):
    lf = open(OUT / f"server_{name}.log", "w"); p = subprocess.Popen([str(S), "-m", M, "--port", str(P), "-c", "4096", "-np", "1", "--jinja", *extra], env=env, stdout=lf, stderr=subprocess.STDOUT)
    for _ in range(300):
        time.sleep(1)
        if p.poll() is not None: log("server ended", p.returncode, open(OUT / f"server_{name}.log").read()[-1500:]); sys.exit(2)
        if call("/health")[0] == 200: return p
    sys.exit(3)
def read(st, raw, stream):
    d = {"http": st}
    if not stream:
        try: j = json.loads(raw)
        except Exception: return dict(d, raw=raw[:300])
        if "error" in j: d["error"] = j["error"].get("message")
        else: c = j["choices"][0]; d.update(content=c["message"].get("content"), reasoning=c["message"].get("reasoning_content"), tools=bool(c["message"].get("tool_calls")), finish=c["finish_reason"])
        return d
    c = r = ""; d.update(finish=None, done=False, events=0)
    for l in raw.splitlines():
        if not l.startswith(("data:", "error:")): continue
        x = l.split(":", 1)[1].strip(); d["events"] += 1
        if x == "[DONE]": d["done"] = True; continue
        j = json.loads(x)
        if "error" in j: d["error"] = j["error"].get("message") if isinstance(j["error"], dict) else j["error"]; continue
        for h in j.get("choices", []): c += h["delta"].get("content") or ""; r += h["delta"].get("reasoning_content") or ""; d["finish"] = h.get("finish_reason") or d["finish"]
    return dict(d, content=c, reasoning=r)
res = {}
p = start([], "own")
tid = lambda s: json.loads(call("/tokenize", {"content": s, "parse_special": True, "add_special": False})[1])["tokens"]
cs, ce = tid("<|channel>"), tid("<channel|>"); log("ids", cs, ce); assert len(cs) == len(ce) == 1
CS, CE = f"<[{cs[0]}]>", f"<[{ce[0]}]>"; A = '"Hello, this is the whole answer."'
G = {"plain": f"root ::= {A}", "cut_after_2": f"root ::= {CS} {CE} {A}", "nothing_behind": f"root ::= {CS} {CE}", "text_behind": f"root ::= {CS} {CE} {A}", "named_then_text": f'root ::= {CS} "thought\\n" {CE} {A}', "text_then_unnamed_end": f"root ::= {A} {CS} {CE}"}
for k, g in G.items():
    for think in (False, True):
        for stream in (False, True):
            b = {"messages": [{"role": "user", "content": "Say hello."}], "grammar": g, "temperature": 0, "stream": stream, "max_tokens": 2 if k == "cut_after_2" else 40, "chat_template_kwargs": {"enable_thinking": think}}
            st, raw = call("/v1/chat/completions", b); n = f"{k} | thinking {'on' if think else 'off'} | {'stream' if stream else 'one reply'}"; res[n] = read(st, raw, stream); (OUT / (re.sub(r"\W+", "_", n) + ".txt")).write_text(raw[:20000]); log(n, json.dumps(res[n], ensure_ascii=False))
tpl = json.loads(call("/props")[1])["chat_template"]; p.terminate(); p.wait()
# the reply starts with the two tokens through the template, then the model writes by itself, also with tools (Studio)
i = tpl.rfind("<|turn>model\\n"); log("template ends with", tpl[-700:]); (OUT / "template.jinja").write_text(tpl)
T2 = tpl + "\n{%- if add_generation_prompt -%}{{- '<|channel><channel|>' -}}{%- endif -%}\n"; (W / "t2.jinja").write_text(T2)
p = start(["--chat-template-file", str(W / "t2.jinja")], "tpl")
tools = [{"type": "function", "function": {"name": "web_search", "description": "Search the web", "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}}}]
for q, qn in (("Write one sentence about the sea.", "plain question"), ("Search the web for the weather in Paris today.", "question for the tool")):
    for tl in (False, True):
        for stream in (False, True):
            b = {"messages": [{"role": "user", "content": q}], "temperature": 0, "stream": stream, "max_tokens": 80, "chat_template_kwargs": {"enable_thinking": False}, **({"tools": tools} if tl else {})}
            st, raw = call("/v1/chat/completions", b); n = f"model writes on, {qn} | {'tools' if tl else 'no tools'} | {'stream' if stream else 'one reply'}"; res[n] = read(st, raw, stream); (OUT / (re.sub(r"\W+", "_", n) + ".txt")).write_text(raw[:20000]); log(n, json.dumps(res[n], ensure_ascii=False)[:600])
st, raw = call("/apply-template", {"messages": [{"role": "user", "content": "x"}]}); log("prompt", raw[-200:])
p.terminate(); p.wait(); (OUT / "summary.json").write_text(json.dumps(res, indent=1, ensure_ascii=False)); log("DONE", len(res))
