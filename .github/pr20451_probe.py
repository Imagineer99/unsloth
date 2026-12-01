# SPDX-License-Identifier: AGPL-3.0-only
"""Run unchanged in separate interpreters against the two pinned revisions."""
from functools import partialmethod
import json
import os
import subprocess
import sys

import pytest
import loggers  # Load the production package before importing the shared test fixture.
import structlog

from test_gpu_init_crash_message import LlamaCppBackend, _run_cpu_fallback_load
from utils import rocm_pal_env

HEAD = os.environ["AB_SIDE"] == "head"
HEAP = 0xC0000374
KEYS = ("PAL_DISABLE_SDMA", "AMD_SERIALIZE_COPY")


@pytest.mark.parametrize("first,second", [(HEAP, HEAP), (HEAP, None), (0xC0000005, None)])
def test_startup(monkeypatch, tmp_path, first, second):
    monkeypatch.setenv("UNSLOTH_STUDIO_HOME", str(tmp_path / "home"))
    # The fixture supplies a synthetic process. Do not run machine-wide cleanup for it.
    monkeypatch.setattr(LlamaCppBackend, "__init__", partialmethod(LlamaCppBackend.__init__, manages_processes=False))
    monkeypatch.setattr(LlamaCppBackend, "_kill_process", lambda self, **kwargs: setattr(self, "_process", None))
    # The reusable fixture patches Popen globally. Windows also probes helper
    # executables. Only model-server launches may consume the scripted statuses.
    original_setattr = monkeypatch.setattr

    def patch_fixture(target, name, value):
        if target is subprocess and name == "Popen":
            fake_server = value

            def dispatch(cmd, *args, **kwargs):
                if str(cmd[0]).replace(chr(92), "/") == "/fake/llama-server":
                    return fake_server(cmd, *args, **kwargs)
                raise FileNotFoundError(str(cmd[0]))

            value = dispatch
        original_setattr(target, name, value)

    original_setattr(monkeypatch, "setattr", patch_fixture)
    sink = {}
    message = ""
    try:
        _, loaded, _, _ = _run_cpu_fallback_load(
            monkeypatch, tmp_path, returncodes=[first, second],
            first_output="common_init_: warming up the model with an empty run",
            vulkan=False, cpu_fallback_available=False, sink=sink,
        )
    except RuntimeError as exc:
        loaded, message = False, str(exc)
    modes = [cmd[cmd.index("--flash-attn") + 1] for cmd, _ in sink["launches"]]
    skip = HEAD and first == HEAP
    expected_modes = ["on"] if skip else ["on", "off"]
    assert modes == expected_modes
    assert bool(loaded) == (not skip and second is None)
    if not loaded:
        if HEAD:
            assert "STATUS_HEAP_CORRUPTION" in message and "0xC0000374" in message
        else:
            assert "GGUF file is valid" in message
    print(f"OBS {os.environ['AB_SIDE']} first={first:#x} second={second} flash={modes} loaded={bool(loaded)} diagnostic={message.splitlines()[0] if message else 'none'}")


@pytest.mark.parametrize("given", [(None,None), ("1","0"), ("0","3"), (None,""), ("1",None)])
def test_child_inheritance(monkeypatch, given):
    # Each case represents a fresh backend start.
    if hasattr(rocm_pal_env, "_STUDIO_DEFAULTED"):
        monkeypatch.setattr(rocm_pal_env, "_STUDIO_DEFAULTED", {})
    for key, value in zip(KEYS, given):
        monkeypatch.delenv(key, raising=False)
        if value is not None:
            monkeypatch.setenv(key, value)
    for apply in (rocm_pal_env.apply_windows_rocm_pal_defaults, rocm_pal_env.apply_windows_rocm_copy_serialize_default):
        apply(torch_version=lambda: "2.11.0+rocm7.14")
    parent = tuple(value if value is not None else default for value, default in zip(given, ("1","3")))
    env = LlamaCppBackend._llama_server_env_for_binary(sys.executable)
    read_env = "import json,os,sys; print(json.dumps([os.getenv(k) for k in sys.argv[1:]]))"
    observed = tuple(json.loads(subprocess.check_output([sys.executable, "-c", read_env, *KEYS], env=env, text=True)))
    assert tuple(os.environ[k] for k in KEYS) == parent
    assert observed == (given if HEAD else parent)
    print(f"OBS {os.environ['AB_SIDE']} supplied={given} parent={parent} child={observed}")
