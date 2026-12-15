# SPDX-License-Identifier: AGPL-3.0-only
import asyncio
import os
import threading
from pathlib import Path
import sys

import pytest

side = os.environ["SIDE"]
backend_root = Path.cwd() / side / "studio/backend"
sys.path[:0] = [str(backend_root), str(backend_root / "tests")]
import test_sf_client_tools_passthrough as m


@pytest.mark.parametrize("opt", [True, False])
def test_disconnect(opt, monkeypatch):
    class Req(m._Request):
        headers = {"X-Unsloth-Events": "1"}
        if opt:
            headers["X-Unsloth-Resumable-Stream"] = "a" * 32

        async def is_disconnected(self):
            return True

    backend = m._ScriptedBackend(m._fixed("a", "ab", "abc"))
    m._install(monkeypatch, backend)

    async def run():
        resp = await m.openai_chat_completions(
            m._request(tools=[m.LOOKUP_TOOL], stream=True), request=Req(), current_subject="u"
        )
        return [c async for c in resp.body_iterator]

    chunks = asyncio.run(run())
    done = sum("[DONE]" in str(c) for c in chunks)
    print(side, "opt-in", opt, "resets", backend.reset_count, "DONE", done)
    survives = side == "head" and opt
    assert (backend.reset_count, done) == (int(not survives), int(survives))


@pytest.mark.parametrize("delay", [5, 31])
def test_stop_before_reservation(delay, monkeypatch):
    from routes import inference as route
    from types import SimpleNamespace

    key = "queued-cancel-id"
    sid = "b" * 32
    clock = SimpleNamespace(monotonic=lambda: 100)
    monkeypatch.setattr(route, "time", clock)
    route._cancel_by_cancel_id_or_stash(key)
    if side == "head":
        streams = route.resumable_streams
        monkeypatch.setattr(streams, "_STREAMS", {})
        owner = ("test", "u")
        assert not streams.cancel(sid, owner)
        assert streams.reserve(sid, owner)
    clock.monotonic = lambda: 100 + delay
    event = threading.Event()
    with route._TrackedCancel(event, key, track_run=False):
        stopped = event.is_set() or (side == "head" and streams.stopped(sid))
        print(side, "queued Stop", delay, "seconds, effective:", stopped)
        assert stopped, "Stop was forgotten before registration"


@pytest.mark.skipif(side != "head", reason="new registry")
def test_lookup_at_capacity(monkeypatch):
    from state import resumable_streams as s

    monkeypatch.setattr(s, "_STREAMS", {})
    owner = ("test", "u")
    for i in range(128):
        sid = str(i).zfill(16)
        assert s.reserve(sid, owner)
        s.release(sid)
    assert s.resume("0" * 16, owner, 0) is s.ENDED, "lookup evicted an unexpired reply"


@pytest.mark.skipif(side != "head", reason="new registry")
def test_replay_window(monkeypatch):
    from state import resumable_streams as s

    monkeypatch.setattr(s, "_STREAMS", {})
    sid, owner = "c" * 32, ("test", "u")
    assert s.reserve(sid, owner)
    stream = s._STREAMS[sid]
    for _ in range(8192):
        stream.append(b"x" * 1024)
    stream.append(b"y")
    print("retained", len(stream.data), "bytes")
    assert s.resume(sid, owner, 1024) is not None, "less than 8 MiB behind yet unrecoverable"
