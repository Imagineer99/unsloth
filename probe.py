import json, os, sys, tempfile
from pathlib import Path

side = sys.argv[1]
after = side == "head"
backend = Path(side, "studio/backend").resolve()
sys.path.insert(0, str(backend))
root = Path(tempfile.mkdtemp(dir=Path.cwd())).resolve()
home = root / "home"
home.mkdir()
os.environ.update(HOME=str(home), USERPROFILE=str(home), XDG_CACHE_HOME=str(home/"cache"))
os.chdir(backend)
import tests.test_studio_tool_loop as loop
from core.inference import tools
from state import tool_approvals as approvals

chat = root / "chat"
chat.mkdir()
tools._get_workdir = lambda *a, **kw: str(chat)
def respond(slot, key, *args, **kwargs):
    if answer != "away":
        assert approvals.resolve_tool_decision(key, answer)
    return approvals.wait_tool_decision(slot, key, timeout=2)
loop.loop_mod.wait_tool_decision = respond
approvals._is_unattended = lambda: answer == "away"
for answer in ("deny", "allow", "away", "local"):
    folder = root / answer
    folder.mkdir()
    for i in range(3):
        (folder / f"photo{i}.jpg").write_text("synthetic")
    code = f"""import os, shutil
def organize(folder):
    for name in os.listdir(folder):
        target = os.path.join(folder, '2020')
        os.makedirs(target, exist_ok=True)
        shutil.move(os.path.join(folder, name), target)
organize({str(folder)!r})"""
    if answer == "local":
        code = "def save(p):\n    open(p, 'w').write('ok')\nsave('local.txt')"
    fn = dict(name="python", arguments=json.dumps(dict(code=code)))
    tr = loop._shared_setup_1()
    tr.turns[0][0] = loop._sse(dict(tool_calls=[dict(index=0,id="c1",function=fn)]))
    lines = loop._run(tr, tools=[loop.PY], permission_mode="auto", confirm_calls=True, sandbox_level="low")
    asked = loop._events(lines, "tool_start")[0]["awaiting_confirmation"]
    moved = len(list((folder/"2020").glob("*.jpg")))
    print(side, answer, "asked", asked, "moved", moved, flush=True)
    assert asked == (after and answer != "local")
    assert moved == (0 if answer == "local" or after and answer != "allow" else 3), str(tr.requests[-1]["messages"][-1].get("content"))[:350]
    assert len(list(folder.glob("*.jpg"))) == 3 - moved
    if answer == "local":
        assert (chat/"local.txt").read_text() == "ok"

a, b = root/"first"/"a.txt", root/"second"/"b.txt"
for p in (a,b):
    p.parent.mkdir()
    p.write_text("synthetic")
read = f"from io import open as fopen\ndef read(p,modes,i):\n return fopen(p,modes[i]).read()\nprint(read({str(a)!r},['r','rb'],0))"
save = f"def save(files):\n alias=files\n alias.reverse()\n open(files[0],'w').write('ok')\nsave([{str(a)!r},{str(b)!r}])"
for label, source in (("read alias",read),("list alias",save)):
    reads,writes,dropped = tools._approved_host_grants("python",source)
    print(side,label,"reads",reads,"writes",writes,"dropped",dropped,flush=True)
    if after:
        ok = (str(a) in reads and not writes) if label == "read alias" else (bool(writes) and set(writes) <= {str(b),str(b.parent)})
        print(("PASS " if ok else "::warning::Incorrect or missing grant for ")+label)

