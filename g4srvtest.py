"""g4srvtest.py : the new server test for a Gemma 4 reply that opens and closes a channel without a name: public source, red before the parser repair, green with it, plus the neighbouring tool call tests"""
import os, subprocess, sys, tarfile, time, urllib.request, json
from pathlib import Path
OUT = Path.cwd() / "out"; OUT.mkdir(exist_ok=True); W = Path("/content/g4t") if Path("/content").exists() else Path.cwd() / "g4t"; W.mkdir(exist_ok=True); T0 = time.time(); TAG = "b13656-mix-852f67f"
def log(*a): print("[%5.0f]" % (time.time() - T0), *a, flush=True)
def sh(c, lf, check=True, **e):
    z = subprocess.run(["bash", "-o", "pipefail", "-c", c], capture_output=True, text=True, errors="replace", env=dict(os.environ, **e)); (OUT / lf).open("a").write((z.stdout + z.stderr)[-900000:])
    if check and z.returncode: log("FAILED", c[:120], (z.stdout + z.stderr)[-3000:]); sys.exit(2)
    return z
SNIP = r'''

@pytest.mark.parametrize("tools", [None, [TEST_TOOL]])
def test_gemma4_unnamed_channel(tools: list[dict] | None, tmp_path):
    # Gemma 4 can open a thinking channel and close it without a name, the answer behind it must not get lost.
    # The template writes the two tokens here, so the reply starts with them whatever the model does
    global server
    template = Path("../../../models/templates/google-gemma-4-31B-it.jinja").read_text(encoding="utf-8")
    template += "{%- if add_generation_prompt -%}{{- '<|channel><channel|>' -}}{%- endif -%}\n"
    path_template = tmp_path / "gemma4-unnamed-channel.jinja"
    path_template.write_text(template, encoding="utf-8")
    server.jinja = True
    server.chat_template_file = str(path_template)
    server.start()

    data = {
        "max_tokens": 32,
        "temperature": 0.0,
        "messages": [{"role": "user", "content": "say hello world"}],
        "chat_template_kwargs": {"enable_thinking": True},
        **({"tools": tools} if tools else {}),
    }
    res = server.make_request("POST", "/v1/chat/completions", data=data)
    assert res.status_code == 200, res.body
    message = res.body["choices"][0]["message"]
    assert message["content"]
    assert not message.get("reasoning_content")

    # the stream sends the same text, and not only at the end
    chunks = list(server.make_stream_request("POST", "/v1/chat/completions", data={**data, "stream": True}))
    assert not [c for c in chunks if "error" in c]
    parts = [c["choices"][0]["delta"].get("content") for c in chunks if c.get("choices")]
    parts = [p for p in parts if p]
    assert len(parts) > 1
    assert "".join(parts) == message["content"]
'''
q = W / "src.tgz"; urllib.request.urlretrieve(f"https://github.com/unslothai/llama.cpp/releases/download/{TAG}/llama.cpp-source-{TAG}.tar.gz", q); X = W / "src"; X.mkdir(exist_ok=True); tarfile.open(q).extractall(X, filter="data")
g = next(X.rglob("common/parsers/gemma4.cpp")); r = g.parents[2]; t = r / "tools/server/tests/unit/test_tool_call.py"; assert t.exists(), "no server tests in the source package"
s = t.read_text(); a = "\n\n@pytest.mark.slow\n"; i = s.index(a); t.write_text(s[:i] + SNIP.rstrip("\n") + "\n" + s[i:])
sh("command -v ninja || pip install -q ninja", "build.log"); sh(f"pip install -q -r {r}/tools/server/tests/requirements.txt", "pip.log")
sh(f"cmake -S {r} -B {r}/build -G Ninja -DCMAKE_BUILD_TYPE=Release -DLLAMA_BUILD_TESTS=OFF -DLLAMA_BUILD_EXAMPLES=OFF -DLLAMA_OPENSSL=ON -DLLAMA_BUILD_UI=OFF -DLLAMA_USE_PREBUILT_UI=OFF", "build.log")
def build(k): sh(f"cmake --build {r}/build -j{os.cpu_count()} --target llama-server", "build.log"); log("built", k)
def test(k, expr):
    z = sh(f"cd {r}/tools/server/tests && LLAMA_SERVER_BIN_PATH={r}/build/bin/llama-server python -m pytest -q -x --maxfail=20 unit/test_tool_call.py -k '{expr}' -m 'not slow'", f"{k}.log", check=False); l = [x for x in z.stdout.splitlines() if x.startswith(("FAILED", "ERROR", "E  ")) or " passed" in x or " failed" in x][-12:]; log(k, "rc", z.returncode, *("\n   " + x[:220] for x in l)); return z.returncode
build("before"); b = test("before", "unnamed_channel")
c = g.read_text(); o = """        auto thought = (p.peek(channel_start) + consume_empty_channels + p.ref("thought")) | p.negate(channel_start);\n"""; assert c.count(o) == 1
g.write_text(c.replace(o, """        auto unnamed_channel = p.gbnf(p.one_or_more(channel_start) + channel_end, "");\n        auto thought = unnamed_channel | (p.peek(channel_start) + consume_empty_channels + p.ref("thought")) | p.negate(channel_start);\n"""))
build("after"); a1 = test("after", "unnamed_channel"); a2 = test("after_neighbours", "fast or unnamed_channel")
log("VERDICT", "PASS" if b == 1 and a1 == 0 and a2 == 0 else "LOOK", b, a1, a2); sys.exit(0 if b == 1 and a1 == 0 and a2 == 0 else 1)
