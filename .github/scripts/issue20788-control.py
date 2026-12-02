import os
from pathlib import Path
import sys

from storage import studio_db as db

folder = Path.home() / "unsloth-20788-control"
phase = sys.argv[1]
if phase == "select":
    folder.mkdir()
    st = folder.stat()
    db.upsert_chat_project(dict(id="p1", name="Control", createdAt=1, updatedAt=1),
                           working_folder=(str(folder), (st.st_dev, st.st_ino)))
elif phase == "replace":
    folder.rename(folder.with_name(folder.name + "-original"))
    folder.mkdir()
elif phase == "reselect":
    st = folder.stat()
    db.set_chat_project_working_folder("p1", str(folder), (st.st_dev, st.st_ino))
project = db.get_chat_project("p1")
st = folder.lstat()
status = db.project_working_folder_status(project)
selected = db.available_project_working_folder(project)
print(f"{phase} pid={os.getpid()} saved={project['workingFolderIdentity']} live={st.st_dev}:{st.st_ino} status={status} selected={selected}")
assert status == ("replaced" if phase == "replace" else "ok")
assert selected == (None if phase == "replace" else str(folder))
