"""Run from a pinned Unsloth checkout, using the runner's installed GPU stack."""

import argparse
import json
import math
import subprocess
import sys
from pathlib import Path

import torch


def equal_logits(ce, vocab, offset, scale):
    logits = torch.full((1, vocab), float(offset), device="cuda", requires_grad=True)
    label = torch.zeros(1, dtype=torch.long, device="cuda")
    actual = ce.Fast_CrossEntropyLoss.apply(logits, label, 0.0, scale)
    actual.backward()
    reference = logits.detach().double().requires_grad_()
    expected = torch.nn.functional.cross_entropy(reference * (scale or 1.0), label)
    expected.backward()
    grad_sum = logits.grad.double().sum().item()
    return {
        "loss": actual.item(),
        "reference": expected.item(),
        "loss_pass": math.isclose(actual.item(), expected.item(), rel_tol=3e-5),
        "grad_sum": grad_sum,
        "gradient_pass": torch.allclose(logits.grad.double(), reference.grad, rtol=3e-5, atol=0)
        and abs(grad_sum) <= 2e-6,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--backend", choices=("rocm", "cuda"), required=True)
    parser.add_argument("--side", choices=("base", "head"), required=True)
    parser.add_argument("--sha", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    sha = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    if sha != args.sha:
        parser.exit(2, f"Unexpected revision {sha}\n")
    if not torch.cuda.is_available():
        parser.exit(2, "No GPU available\n")
    if args.backend == "rocm" and not torch.version.hip:
        parser.exit(2, "A real ROCm GPU is required\n")
    if args.backend == "cuda" and not torch.version.cuda:
        parser.exit(2, "A real CUDA GPU is required\n")

    checkout = Path.cwd()
    sys.path[:0] = [str(checkout), str(checkout / "tests"), str(checkout / "tests/_shared")]
    from unsloth.kernels import cross_entropy_loss as ce
    import triton
    import test_cross_entropy_confident_labels as confidence

    if Path(ce.__file__).resolve() != checkout / "unsloth/kernels/cross_entropy_loss.py":
        parser.exit(2, "Loaded the kernel from outside the pinned checkout\n")
    unscaled = equal_logits(ce, 3, 2**24, 0.0)
    scaled = equal_logits(ce, 65537, 2**24 + 2, 1.3)
    confidence_error = None
    try:
        confidence.test_confident_label_keeps_loss_and_gradient(vocab_size=65537, margin=80.)
    except AssertionError as error:
        confidence_error = str(error)

    result = {
        "sha": sha, "backend": args.backend, "gpu": torch.cuda.get_device_name(),
        "torch": str(torch.__version__), "triton": triton.__version__, "hip": torch.version.hip,
        "unscaled": unscaled, "scaled_chunked": scaled, "confidence_pass": confidence_error is None,
        "confidence_error": confidence_error,
    }
    encoded = json.dumps(result, indent=2)
    args.output.write_text(encoded + "\n")
    print(encoded, flush=True)
    if args.side == "base":
        # Only an actual numerical loss discrepancy is negative proof.
        return int(unscaled["loss_pass"] or not math.isfinite(unscaled["loss"]))
    return int(not (unscaled["loss_pass"] and unscaled["gradient_pass"] and
                    scaled["loss_pass"] and scaled["gradient_pass"] and confidence_error is None))


if __name__ == "__main__":
    sys.exit(main())
