"""PR 25243. Run each side in a fresh interpreter, without loading a model."""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

REVS = {"before": "82edc654c8d4b95a85ae95fe947e2651cbd6446c",
        "after": "ec70c83dd968260949f9d5027275ddd9f3e32d75"}
if len(sys.argv) == 1:
    results = []
    for label in REVS:
        # Only the parent cleans up. The backend holds SQLite handles until process exit.
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as tmp:
            result = subprocess.run([sys.executable, "-B", __file__, label, tmp])
        print(label, "exit", result.returncode, "cleanup complete", flush=True)
        results.append(result.returncode)
    raise SystemExit(int(any(results)))

side = sys.argv[1]
repo = Path(side).resolve()
sha = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()
if sha != REVS[side]:
    raise SystemExit(f"Unexpected {side} commit {sha}")
print(f"{side}: {sha}", flush=True)
backend = repo / "studio/backend"
sys.path[:0] = [str(backend), str(backend / "tests")]
home = Path(sys.argv[2])
os.environ.update(HF_HUB_OFFLINE="1", HF_HOME=str(home / "hf"),
                  UNSLOTH_STUDIO_HOME=str(home / "state"), HF_HUB_DISABLE_TELEMETRY="1")
from test_detect_mmproj_file import _gguf_with_general as write
from core.inference.llama_cpp import _companion_snapshot_sibling, _mmproj_picker
from core.inference.model_capabilities import unloaded_gguf_capabilities
from utils.models import model_config as mc
if not Path(mc.__file__).resolve().is_relative_to(backend):
    raise SystemExit("Wrong Unsloth import")
errors = []
for kind in ("copy", "link"):
    if kind == "link":
        try:
            (home / "check").symlink_to(Path(__file__).resolve())
        except OSError as e:
            if os.name != "nt" or getattr(e, "winerror", None) != 1314:
                raise
            print("Windows lacks symlink privilege. Copy checks ran.")
            continue
    for case in ("sibling", "near", "missing", "partial", "width"):
        root = home / kind / case / "models--org--V-GGUF"
        snap = root / "snapshots/abc"
        def add(name, fields):
            path = snap / name
            if kind == "copy":
                return write(path, fields)
            blob = write(root / "blobs" / (("a" if fields["general.type"] == "model" else "b") * 64), fields)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.symlink_to(os.path.relpath(blob, path.parent))
            return path
        weight = add("vendor/Q4_K_M/Qwen3-VL-8B-Q4_K_M.gguf", {
            "general.architecture":"qwen3vl", "general.type":"model",
            "general.name":"Qwen3-VL-8B", "qwen3vl.embedding_length":4096})
        projector = None
        if case != "missing":
            folder = {"near":"vendor/Q4_K_M", "width":"2B"}.get(case, "other")
            suffix = "-00001-of-00002" if case == "partial" else ""
            projector = add(f"{folder}/mmproj-F16{suffix}.gguf", {
                "general.architecture":"clip", "general.type":"mmproj",
                "general.name":"Qwen3 VL" if case == "width" else "Qwen3 VL 8B",
                "clip.projector_type":"qwen3vl_merger",
                "clip.vision.projection_dim":2048 if case == "width" else 4096})
        first = _companion_snapshot_sibling(str(weight), _mmproj_picker("org/V-GGUF", str(weight)))
        opts = dict(gguf_variant="Q4_K_M", gguf_companion_roots=(str(snap),))
        probe = mc.is_vision_model(str(snap), require_image=True, **opts)
        cfg = mc.ModelConfig.from_identifier(str(snap), **opts)
        caps = unloaded_gguf_capabilities(str(weight), "org/V-GGUF",
                                          load_path=str(snap), companion_roots=(str(snap),))
        target = case == "near" or (case == "sibling" and side == "after")
        expected = str(projector.resolve()) if target else None
        actual = (probe, cfg.is_vision, caps["vision"], cfg.gguf_mmproj_file)
        valid = actual == (target, target, target, expected)
        if case in ("near", "sibling"):
            valid &= first is not None and Path(first).resolve() == projector.resolve()
        elif case in ("missing", "partial"):
            valid &= first is None
        print(side, kind, case, "PASS" if valid else "FAIL", "initial", bool(first),
              "probe/config/capability", actual[:3], "selected", bool(actual[3]), "expected", target)
        if not valid:
            errors.append(f"{kind}/{case}")
if errors:
    raise SystemExit(f"{side} failed: {', '.join(errors)}")
