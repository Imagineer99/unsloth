import os, sys, types
from pathlib import Path
from studio.backend.tests.test_api_key_expiry import storage, isolated_auth_db, seed_user

head = os.environ["SIDE"] == "head"
if head:
    # Import the real route without loading unrelated training routes.
    routes = types.ModuleType("routes")
    routes.__path__ = [str(Path.cwd() / "studio/backend/routes")]
    sys.modules["routes"] = routes
    from routes import claude_desktop as route
    from unsloth_cli.tests.test_start_app import studio, claude_desktop, CliRunner, start

def db(path, name):
    storage.DB_PATH = path
    storage._api_key_pbkdf2_salt_cache = None
    storage._reset_api_key_hash_cache()
    seed_user()
    return storage.create_api_key(username=storage.DEFAULT_ADMIN_USERNAME, name=name, access="inference")

def test_other_installation(isolated_auth_db, tmp_path, monkeypatch):
    first, a = db(tmp_path/"a.db", "Claude Desktop")
    if head:
        monkeypatch.setattr(route.desktop, "root", lambda: tmp_path/"Claude-3p")
        route.desktop.connect("http://127.0.0.1:8888", first, "local", key_id=a["id"],
                              username=storage.DEFAULT_ADMIN_USERNAME, studio={"pid":9999999})
        monkeypatch.setattr(route.desktop, "quit_app", lambda *args: True)
    second, b = db(tmp_path/"b.db", "Independent")
    assert a["id"] == b["id"] and storage.validate_api_key(second)
    if head:
        route.recover()
    else:
        assert not Path("studio/backend/routes/claude_desktop.py").exists()
    valid = bool(storage.validate_api_key(second))
    print("Independent key valid after recovery phase:", valid)
    assert valid, "Recovery disabled another installation's key"

if head:
    def test_failed_quit(isolated_auth_db, tmp_path, monkeypatch):
        key, row = db(tmp_path/"a.db", "Claude Desktop")
        monkeypatch.setattr(route.desktop, "root", lambda: tmp_path/"Claude-3p")
        route.desktop.connect("http://127.0.0.1:8888",key,"local",key_id=row["id"],owner={"pid":9999999})
        monkeypatch.setattr(route.desktop, "quit_app", lambda *args: False)
        assert storage.validate_api_key(key)
        route.recover()
        valid = bool(storage.validate_api_key(key))
        assert not valid, "Dead session key still accepted after failed quit"

    def test_no_tty(studio,claude_desktop,monkeypatch):
        calls = []
        monkeypatch.setattr(start._claude_desktop, "pids", lambda: [123])
        monkeypatch.setattr(start._claude_desktop, "quit_app", lambda: calls.append("quit") or True)
        result = CliRunner().invoke(start.start_app,["claude","--app"],input="n\n")
        assert studio["minted"] == 1
        assert not calls, "Quit invoked without confirmation"

    def test_launch_error(studio,claude_desktop,monkeypatch):
        attempted = []
        def fail():
            attempted.append(True)
            raise FileNotFoundError("simulated launch failure")
        monkeypatch.setattr(start._claude_desktop, "open_app", fail)
        result = CliRunner().invoke(start.start_app,["claude","--app"])
        assert attempted and not start._claude_desktop.connected()
        assert any(c[0]=="DELETE" for c in studio["calls"])
        assert result.exit_code != 0, "CLI returned success after failed launch"
