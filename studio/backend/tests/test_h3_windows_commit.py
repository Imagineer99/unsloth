# SPDX-License-Identifier: AGPL-3.0-only
# Copyright 2026-present the Unsloth AI Inc. team. All rights reserved. See /studio/LICENSE.AGPL-3.0

"""MiniMax-H3 INT8 under Windows: a mapped weight file must not count against RAM + page file a second time."""

import gc
import os
import subprocess
import sys
import types

import pytest

sys.path.insert(0, os.path.dirname(__file__))

torch = pytest.importorskip("torch")
pytest.importorskip("transformers")
save_file = pytest.importorskip("safetensors.torch").save_file

import core.inference.prequant_safetensors as ps  # noqa: E402
import core.inference.video as v  # noqa: E402
from test_h3_te_file_stream import _image, _text, load, release  # noqa: E402,F401

WINDOWS = sys.platform == "win32"
MIB = 1 << 20


@pytest.fixture
def windows(monkeypatch):
    monkeypatch.delenv(ps.WINDOWS_READONLY_MAP_ENV, raising = False)
    monkeypatch.setattr(ps, "sys", types.SimpleNamespace(platform = "win32"))


@pytest.fixture
def checkpoint(tmp_path):
    path = str(tmp_path / "denoiser.safetensors")
    # An odd int8 row in front leaves the next tensor misaligned for its dtype.
    save_file(
        {
            "a": torch.arange(-3, 4, dtype = torch.int8),
            "b": torch.arange(12, dtype = torch.float32).reshape(3, 4),
            "c": torch.ones(5, dtype = torch.bfloat16),
        },
        path,
        metadata = {"note": "kept"},
    )
    return path


def _private_mib():
    import psutil
    info = psutil.Process().memory_info()
    return getattr(info, "private", info.rss) / MIB


@pytest.mark.skipif(not WINDOWS, reason = "only Windows counts a private view of a file")
def test_the_weights_of_a_load_take_no_commit(tmp_path):
    path = str(tmp_path / "big.safetensors")
    save_file({"w": torch.ones(256 * MIB, dtype = torch.int8)}, path)
    gc.collect()
    before = _private_mib()
    _, private = ps._mapped_tensors(path)
    as_private = _private_mib() - before
    del private
    gc.collect()
    before = _private_mib()
    with v._h3_hosted_denoiser_maps("int8"):
        _, mapped = ps._mapped_tensors(path)
    as_mapped = _private_mib() - before
    assert int(mapped["w"].sum(dtype = torch.int64)) == 256 * MIB
    assert as_private > 200
    assert as_mapped < 32


def test_the_denoiser_reader_maps_read_only_with_the_same_values(windows, checkpoint):
    import safetensors.torch as st

    opened = []
    real = torch.UntypedStorage.from_file
    with pytest.MonkeyPatch.context() as m:
        m.setattr(
            torch.UntypedStorage, "from_file", lambda *a, **k: opened.append(a) or real(*a, **k)
        )
        with v._h3_hosted_denoiser_maps("int8"):
            assert ps.maps_read_only()
            metadata, tensors = ps._mapped_tensors(checkpoint)
        assert opened == []
        assert not ps.maps_read_only()
        ps._mapped_tensors(checkpoint)
        assert len(opened) == 1
    assert metadata == {"note": "kept"}
    for name, value in st.load_file(checkpoint).items():
        assert tensors[name].dtype == value.dtype
        assert torch.equal(tensors[name], value)


def test_the_text_encoder_reads_the_same_from_a_read_only_map(load, monkeypatch):
    usual = load()
    want = _text(usual, [1, 2, 3]), _image(usual)
    monkeypatch.setattr(ps, "sys", types.SimpleNamespace(platform = "win32"))
    made = []
    real = ps._map_file
    monkeypatch.setattr(ps, "_map_file", lambda *a: made.append(ps.maps_read_only()) or real(*a))
    encoder = load()
    assert made == [True]
    assert torch.equal(_text(encoder, [1, 2, 3]), want[0])
    assert torch.equal(_image(encoder), want[1])


def test_a_write_into_a_read_only_weight_ends_the_process(checkpoint):
    """Why only loads that never write may ask for it."""
    code = (
        "import sys, types; sys.path.insert(0, sys.argv[1])\n"
        "import core.inference.prequant_safetensors as ps\n"
        "ps.sys = types.SimpleNamespace(platform = 'win32')\n"
        "with ps.weights_only_read(): t = ps._mapped_tensors(sys.argv[2])[1]\n"
        "print('read', float(t['c'].sum()), flush = True)\n"
        "t['a'].add_(1)\n"
        "print('written', flush = True)\n"
    )
    backend = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    done = subprocess.run(
        [sys.executable, "-c", code, backend, checkpoint], capture_output = True, text = True
    )
    assert "read 5.0" in done.stdout, done.stderr[-2000:]
    assert done.returncode != 0 and "written" not in done.stdout


@pytest.mark.parametrize("case", ["linux", "switch", "fp8"])
def test_everything_else_maps_as_before(monkeypatch, windows, case):
    if case == "linux":
        monkeypatch.setattr(ps, "sys", types.SimpleNamespace(platform = "linux"))
    if case == "switch":
        monkeypatch.setenv(ps.WINDOWS_READONLY_MAP_ENV, "0")
    with v._h3_hosted_denoiser_maps("fp8" if case == "fp8" else "int8"):
        assert not ps.maps_read_only()
