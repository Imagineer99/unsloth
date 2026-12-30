import sys, subprocess, os, time, shutil, importlib.util
from pathlib import Path
root = Path.cwd()
assert sys.platform=="win32"
def load(path):
    spec=importlib.util.spec_from_file_location("desktop",path)
    mod=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod
def wait(f):
    for i in range(120):
        if f.exists() and f.stat().st_size: return f.read_text()
        time.sleep(.1)
    raise AssertionError(f.name)
def test(side, mode):
    d=load(root/(side+".py"))
    loc=root/("scratch & "+side+" "+mode)
    loc.mkdir()
    alias=loc/"Microsoft/WindowsApps/Claude_pzs8sxrjxfjjc/claude-desktop.exe"
    app=loc/"Microsoft/WindowsApps/Claude_Probe/app/Claude.exe"
    old=loc/"AnthropicClaude/Update.exe"
    for f in ([alias,app,old] if mode=="legacy" else [alias,app]):
        f.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(root/"LauncherProbe.exe",f)
    os.environ.update(LOCALAPPDATA=str(loc),PROBE_ROOT=str(loc),PROBE_MODE=mode)
    assert not d.pids(), "Need an isolated runner without an active desktop app"
    assert str(old if mode=="legacy" else alias) in d._windows_app()
    if mode=="existing":
        subprocess.Popen([str(app)])
        wait(loc/"started")
    if mode=="unknown":
        def fail(timeout): raise OSError("probe unavailable")
        d.pids=fail
    before=time.monotonic()
    error=""
    try:
        try: d.open_app(131072)
        except OSError as exc: error=str(exc)
        elapsed=time.monotonic()-before
        if mode!="legacy": assert wait(loc/"alias")==mode
        if mode in ("cold","existing","transient","legacy"):
            pid,window,args=wait(loc/"started").split("|")
            if mode!="existing": assert window=="131072"
            if mode=="legacy": assert args=="--processStart claude.exe" and not (loc/"alias").exists()
            if mode=="transient": wait(loc/"done")
            if mode in ("cold","existing"): assert int(pid) in d.pids()
        else: assert not (loc/"started").exists()
        print(side,mode,round(elapsed,2),error or "success",flush=True)
        if side=="after" and mode in ("rejected","transient"):
            assert "confirm" in error
            assert 19 <= elapsed < 35
        elif side=="after" and mode=="unknown": assert error=="probe unavailable"
        else: assert not error
        if side=="after" and mode=="cold": assert elapsed>=7.5
        if side=="after" and mode=="existing": assert elapsed<12
    finally:
        (loc/"stop").touch()
        if (loc/"started").exists(): wait(loc/"done")
if __name__=="__main__":
    for mode in ["rejected","transient","cold","existing","unknown","legacy"]:
        for side in ["before","after"]:
            test(side,mode)
    print("PASS: native Windows A/B, all 12 cases")
