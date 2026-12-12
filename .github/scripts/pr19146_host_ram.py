"""Exercise the real pipeline entry point with a header-only model and a simulated ROCm target."""
import json
import os
from pathlib import Path
import struct
import sys
import tempfile
from unittest.mock import patch

import torch
from diffusers import ZImagePipeline

from core.inference import diffusion as diffusion
from core.inference import diffusion_cast_cache as cast_cache
from core.inference.diffusion_device import DiffusionDeviceTarget


class ConstructorReached(Exception):
    pass


def snapshot(root):
    transformer = root / "transformer"
    transformer.mkdir(parents=True)
    (root / "model_index.json").write_text(json.dumps({
        "_class_name": "ZImagePipeline",
        "transformer": ["diffusers", "ZImageTransformer2DModel"],
    }))
    (transformer / "config.json").write_text('{"_class_name":"ZImageTransformer2DModel"}')
    size = 23470 * 1024**2
    header = json.dumps({
        "weight": {"dtype": "F32", "shape": [size // 4], "data_offsets": [0, size]}
    }).encode()
    header += b" " * (-len(header) % 8)
    # Only metadata can be read. The sentinel stops both revisions before weight allocation.
    (transformer / "diffusion_pytorch_model.safetensors").write_bytes(struct.pack("<Q", len(header)) + header)


def observe(root, available, stale):
    model = root / "model"
    snapshot(model)
    cache = root / "cache"
    backend = diffusion.DiffusionBackend()
    target = DiffusionDeviceTarget(
        device="cuda", backend="rocm", vendor="amd", dtype=torch.bfloat16,
        supports_model_cpu_offload=True, supports_default_torch_compile=False,
        supports_pinned_transfer=False,
    )
    seeded = []
    candidates = diffusion._image_cast_candidates

    def seed_if_requested(*args, **kwargs):
        result = candidates(*args, **kwargs)
        if stale:
            candidate = next(c for c in result if c.component == "transformer")
            entry = cache / candidate.key
            entry.mkdir(parents=True, exist_ok=True)
            (entry / cast_cache._cache.MANIFEST_NAME).write_text("{}")
            seeded.append(candidate.key)
        return result

    settings = {
        cast_cache._cache.ENV_DIR: str(cache),
        cast_cache.CAST_CACHE_ENV: "1",
        "UNSLOTH_STUDIO_HOME": str(root / "home"),
    }
    with (
        patch.dict(os.environ, settings),
        patch.object(backend, "_resolve_device_target", return_value=target),
        patch.object(diffusion, "host_ram_mib", return_value=(max(15360, available), available)),
        patch.object(diffusion, "_image_cast_candidates", side_effect=seed_if_requested),
        patch.object(ZImagePipeline, "from_pretrained", side_effect=ConstructorReached) as constructor,
    ):
        try:
            backend.load_pipeline(
                str(model), family_override="z-image", model_kind="pipeline",
                local_files_only=True, memory_mode="auto", speed_mode="off",
                transformer_quant="none", text_encoder_quant="none",
            )
        except ConstructorReached:
            outcome = "constructor"
            assert constructor.call_count == 1
            assert "transformer" not in constructor.call_args.kwargs
            assert constructor.call_args.kwargs["torch_dtype"] == torch.bfloat16
        except RuntimeError as exc:
            if "Not enough system RAM" not in str(exc) or "float32" not in str(exc):
                raise
            outcome = "refusal"
            assert constructor.call_count == 0
        else:
            raise AssertionError("load unexpectedly completed on a header-only fixture")
        assert bool(seeded) == stale
        return outcome, constructor.call_count


def main(side):
    if side not in ("base", "head"):
        raise ValueError(side)
    failures = []
    for case, available, stale in (
        ("low-ram", 10719, False),
        ("enough-ram", 32000, False),
        ("stale-cache", 10719, True),
    ):
        with tempfile.TemporaryDirectory() as tmp:
            outcome, calls = observe(Path(tmp), available, stale)
        expected = "refusal" if side == "head" and available == 10719 else "constructor"
        print(f"{side} {case}: expected={expected}, observed={outcome}, constructor_calls={calls}", flush=True)
        if outcome != expected:
            failures.append(case)
    if failures:
        raise AssertionError(f"{side} failed cases: {', '.join(failures)}")


if __name__ == "__main__":
    main(sys.argv[1])
