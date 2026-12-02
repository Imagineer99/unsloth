import base64
import hashlib
import hmac
import json
import os
from pathlib import Path
import sys
import time

from fastapi import FastAPI
from fastapi.testclient import TestClient
from routes import chat_history
from utils import native_path_leases
from storage import studio_db
from core.inference import tools

phase = sys.argv[1]
root = Path(os.environ["UNSLOTH_STUDIO_HOME"]).parent
folder = root / "chosen"
secret = os.urandom(32)
def b64(value):
    return base64.urlsafe_b64encode(value).decode().rstrip("=")
os.environ[native_path_leases.LEASE_SECRET_ENV] = b64(secret)

def selection():
    now = int(time.time() * 1000)
    st = folder.stat()
    payload = dict(version=1, operation="link-documents", canonical_path=str(folder),
        path_kind="document-folder", path_type="directory", source_kind="dialog",
        token_id_hash=hashlib.sha256(b"test-picker").hexdigest(), issued_at_ms=now,
        expires_at_ms=now + 120000, nonce=os.urandom(16).hex(), display_label=folder.name,
        size_bytes=None, modified_ms=None, device_id=format(st.st_dev, "x"), file_id=format(st.st_ino,"x"))
    encoded = b64(json.dumps(payload).encode())
    return encoded + "." + b64(hmac.digest(secret, encoded.encode(), "sha256"))

app = FastAPI()
app.include_router(chat_history.router, prefix="/api/chat")
app.dependency_overrides[chat_history.get_current_subject] = lambda: "owner-test"
with TestClient(app) as api:
    if phase == "create":
        folder.mkdir(parents=True)
        response = api.post("/api/chat/projects",json=dict(id="p1",name="Repro",createdAt=1,updatedAt=1,nativePathLease=selection()))
        assert response.status_code == 200, response.text
    elif phase == "replace":
        folder.rename(root / "original-chosen")
        folder.mkdir()
    elif phase == "reselect":
        response = api.put("/api/chat/projects/p1/working-folder",json={"nativePathLease": selection()})
        assert response.status_code == 200, response.text
    response = api.get("/api/chat/projects/p1")
    assert response.status_code == 200, response.text
    project = response.json()
    listed = api.get("/api/chat/projects").json()["projects"][0]
    expected_status = "replaced" if phase == "replace" else "ok"
    expected_dir = Path(project["sandboxPath"]) if phase == "replace" else folder
    row = studio_db.get_chat_project("p1")
    st = folder.lstat()
    actual = Path(tools._get_workdir("project-p1"))
    print(f"{phase}: pid={os.getpid()} status={project['workingFolderStatus']}/{listed['workingFolderStatus']} saved={row['workingFolderIdentity']} live={st.st_dev}:{st.st_ino} cwd={actual}",flush=True)
    assert project["workingFolder"] == str(folder)
    assert project["workingFolderStatus"] == listed["workingFolderStatus"] == expected_status
    assert actual == expected_dir
    name = phase + ".txt"
    result = tools._python_exec(f"from pathlib import Path\nPath({name!r}).write_text('ok')\nprint('written')", session_id="project-p1")
    assert (expected_dir / name).read_text() == "ok", result
    if phase == "restart":
        assert (folder / "create.txt").read_text() == "ok"
    print(f"{phase}: tool write verified in {expected_dir.name}",flush=True)
