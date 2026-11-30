"""Exercise loopback-only LAN listener lifecycle in a pinned Unsloth checkout."""
import argparse
import asyncio
import json
from pathlib import Path
import socket
import sys
import threading
import time
from urllib.request import ProxyHandler, build_opener
from unittest.mock import patch

from fastapi import FastAPI

args = argparse.ArgumentParser()
args.add_argument("checkout", type=Path)
args.add_argument("side", choices=["base", "head"])
args.add_argument("case", choices=["available", "occupied", "bsd"])
params = args.parse_args()
sys.path.insert(0, str(params.checkout.resolve() / "studio/backend"))
import lan_access as listener
from utils import lan_access_settings as settings

first = "127.0.0.1"
second = "127.0.0.2"
http = build_opener(ProxyHandler({}))

def reachable(host, port):
    try:
        with http.open(f"http://{host}:{port}/health", timeout=1) as response:
            return response.status == 200
    except OSError:
        return False

if params.case == "bsd":
    # Run the repository's original Darwin-specific test body without importing
    # every unrelated settings and ML route just to collect the module.
    import ast
    import pytest
    path = params.checkout / "studio/backend/tests/test_lan_access_settings.py"
    module = ast.parse(path.read_text())
    test_name = "test_lan_bind_does_not_take_a_port_another_app_serves"
    test = next(node for node in module.body if getattr(node, "name", "") == test_name)
    test.decorator_list = []
    scope = {"pytest": pytest, "lan_access": listener}
    exec(compile(ast.Module(body=[test], type_ignores=[]), str(path), "exec"), scope)
    assert sys.platform == "darwin"
    with pytest.MonkeyPatch.context() as monkeypatch:
        scope[test_name](monkeypatch)
    print("PASS", test_name)
    sys.exit(0)

app = FastAPI()
loop = asyncio.new_event_loop()
worker = threading.Thread(target=loop.run_forever, daemon=True)
worker.start()
app.state.lan_access_ready = True
app.state.lan_access_frontend_served = True
app.state.lan_access_loop = loop

@app.get("/health")
def health():
    return {"ok": True}

discovered = [first]
def addresses(ip_version=4):
    return list(discovered) if ip_version == 4 else []

with socket.socket() as occupied:
    occupied.bind((second, 0))
    port = occupied.getsockname()[1]
    if params.case == "occupied":
        occupied.listen()
    else:
        occupied.close()

    with (
        patch.object(listener, "detect_lan_addresses", addresses),
        patch.object(listener, "detect_host_only_addresses", return_value=[]),
        patch.object(settings, "_read_lan_access_addresses", return_value=None),
        patch.object(settings, "_admin_password_ready", return_value=True),
        patch.object(settings, "get_lan_access_auto_start", return_value=False),
        patch.object(settings, "get_lan_access_port", return_value=port),
        patch.object(settings, "lan_access_port_candidates", return_value=(port,)),
    ):
        try:
            initial = settings.start_lan_access(app)
            assert initial["state"] == "online" and reachable(first, port)
            generations = [listener._server]
            discovered.append(second)
            until = time.monotonic() + 12
            while time.monotonic() < until:
                server = listener._server
                if server is not None and server is not generations[-1]:
                    generations.append(server)
                time.sleep(.05)
            assert reachable(first, port)
            bound = listener.lan_listener_status()["addresses"]
            late_works = reachable(second, port) if params.case == "available" else None
            stop = settings.stop_lan_access(app)
            time.sleep(5.5)
            stopped = stop["state"] == "off" and not reachable(first, port)
            print(json.dumps(dict(side=params.side, case=params.case, bound=bound,
                generations=len(generations), late_http=late_works, stays_off=stopped)), flush=True)
            assert stopped, "Normal Stop must keep the listener off."
            if params.case == "available":
                assert late_works == (params.side == "head")
            else:
                assert second not in bound
                assert len(generations) == 1, "Working LAN listener restarted while the secondary port remained occupied."
        finally:
            try:
                settings.stop_lan_access(app)
            finally:
                loop.call_soon_threadsafe(loop.stop)
                worker.join(timeout=3)
