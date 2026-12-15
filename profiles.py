import json, os, sys, tempfile, runpy
from pathlib import Path
from contextlib import contextmanager

@contextmanager
def lock(path):
    import ctypes as c
    from ctypes import wintypes as w
    api = c.WinDLL("kernel32", use_last_error=True)
    create = api.CreateFileW
    create.restype = w.HANDLE
    create.argtypes = [w.LPCWSTR,w.DWORD,w.DWORD,w.LPVOID,w.DWORD,w.DWORD,w.HANDLE]
    handle = create(str(path), 0x80000000, 0, None, 3, 0, None)
    if handle == w.HANDLE(-1).value:
        raise c.WinError(c.get_last_error())
    try:
        try:
            path.read_bytes()
        except PermissionError:
            yield
        else:
            raise RuntimeError("Exclusive lock did not prevent reads")
    finally:
        api.CloseHandle(w.HANDLE(handle))

with tempfile.TemporaryDirectory(dir=Path.cwd()) as home:
    os.environ.update(HOME=home,USERPROFILE=home,LOCALAPPDATA=home,XDG_CONFIG_HOME=home)
    d = runpy.run_path("studio/backend/utils/claude_desktop.py")
    root = Path(home)
    if sys.platform == "darwin":
        root /= "Library/Application Support"
    assert d["root"]() == root / "Claude-3p"
    profile, meta, state = d["_paths"]()
    meta.parent.mkdir(parents=True)
    original = {"entries":[{"id":"work","name":"Work"}],"appliedId":"work"}
    meta.write_text(json.dumps(original))
    def connect():
        d["connect"]("http://127.0.0.1:8888", "fixture", "local")
        assert d["connected"]() and d["state"]()["previous"] == "work"
    connect()
    d["disconnect"]()
    assert json.loads(meta.read_text()) == original and not profile.exists() and not state.exists()
    print("PASS normal profile restoration",sys.platform,flush=True)
    if sys.platform == "win32":
        connect()
        with lock(meta):
            try:
                d["disconnect"]()
            except PermissionError:
                pass
        print("After unlock: selected Unsloth =",d["connected"](),"recovery record exists =",state.exists(),flush=True)
        assert not d["connected"]() or d["state"]().get("previous") == "work", "Lost recovery record under exclusive lock"
        d["disconnect"]()
        assert json.loads(meta.read_text()) == original
