import json
import os
from pathlib import Path
import plistlib
import socket
import sqlite3
import subprocess
import time
from urllib.request import Request, urlopen
from urllib.error import URLError

app = Path(os.environ["APP"])
plist = plistlib.loads((app / "Contents/Info.plist").read_bytes())
version = plist["CFBundleShortVersionString"]
assert "0.1.926" in version, version
exe = app / "Contents/MacOS" / plist["CFBundleExecutable"]
port = int(os.environ["UNSLOTH_DESKTOP_PORT"])
base = f"http://127.0.0.1:{port}"
root = Path.home() / ".unsloth/studio"
folder = Path.home() / "unsloth-20788-desktop"
folder.mkdir()
marker = folder / "before-quit.txt"
marker.write_text("issue 20788")
project_api = "/api/chat/projects"
project_path = project_api + "/issue20788"
token = ""

def api(path, body=None, method=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    req = Request(base + path, data=None if body is None else json.dumps(body).encode(), headers=headers, method=method)
    with urlopen(req, timeout=10) as response:
        return json.load(response)

def listening():
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=1):
            return True
    except OSError:
        return False

def launch():
    global token
    assert not listening(), "Backend port is still occupied"
    proc = subprocess.Popen([str(exe)], cwd=os.environ["RUNNER_TEMP"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    deadline = time.monotonic() + 240
    while time.monotonic() < deadline:
        assert proc.poll() is None, "Desktop exited before becoming ready"
        try:
            secret = (root / "auth/.desktop_secret").read_text().strip()
            token = api("/api/auth/desktop-login", {"secret": secret})["access_token"]
            break
        except (FileNotFoundError, URLError, TimeoutError):
            time.sleep(3)
    else:
        log = root / "tauri.log"
        if log.exists():
            for line in log.read_text(errors="replace").splitlines():
                if "desktop_preflight completed disposition=" in line:
                    print(line)
        raise RuntimeError("Desktop did not reach authenticated readiness on the configured port")
    pid = subprocess.check_output(["lsof", "-nP", "-t", f"-iTCP:{port}", "-sTCP:LISTEN"], text=True).splitlines()[0]
    print(f"Desktop {version} started: shell PID {proc.pid}, backend PID {pid}")
    return proc, pid

def quit_app(proc):
    # Ask AppKit to terminate normally (the path used by the Dock's Quit).
    subprocess.run(["osascript", "-l", "JavaScript", "-e", "ObjC.import('AppKit'); $.NSRunningApplication.runningApplicationWithProcessIdentifier(" + str(proc.pid) + ").terminate"], check=True, timeout=30)
    proc.wait(timeout=90)
    for _ in range(30):
        if not listening():
            print("Desktop exited and its backend port closed")
            return
        time.sleep(1)
    raise RuntimeError("Desktop exited but its backend still holds the port")

def inspect(phase):
    project = api(project_path)
    listing = api(project_path + "/files")
    item = next(p for p in api(project_api)["projects"] if p["id"] == "issue20788")
    st = folder.lstat()
    with sqlite3.connect((root / "studio.db").as_uri() + "?mode=ro", uri=True) as connection:
        stored, = connection.execute("SELECT working_folder_identity FROM chat_projects WHERE id='issue20788'").fetchone()
    marker_seen = any(e["name"] == marker.name for e in listing["entries"])
    print(f"{phase}: status={project['workingFolderStatus']} list={item['workingFolderStatus']} saved={stored} live={st.st_dev}:{st.st_ino} chosen={listing['chosen']} marker_in_tool_root={marker_seen}")
    assert project["workingFolder"] == str(folder)
    assert item["workingFolderStatus"] == project["workingFolderStatus"]
    assert marker.read_text() == "issue 20788"
    assert project["workingFolderStatus"] == "ok" and listing["chosen"] and marker_seen, f"Unexpected folder status or tool root during {phase}"

first, pid1 = launch()
api(project_api, dict(id="issue20788", name="Issue 20788", createdAt=1, updatedAt=1))
api(project_path + "/working-folder", {"serverPath": str(folder)}, "PUT")
inspect("before quit")
quit_app(first)
token = ""
second, pid2 = launch()
assert pid2 != pid1, "Backend PID must change"
inspect("after relaunch")
quit_app(second)
