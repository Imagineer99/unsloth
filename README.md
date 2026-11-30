# PR #20398 cross-entropy A/B

Three equal FP32 logits reproduce the reported fix. With logit scaling enabled, the chunked loss matches FP64 while its gradients still differ. A separate confident-label test passes on base and narrowly exceeds its tolerance on the PR.

Measured locally on the same RTX 5070 Ti under Ubuntu on WSL2, using PyTorch `2.11.0+cu130`, Triton `3.6.0`, and the default kernel fusion settings. AMD runtime validation is pending.

| FP32 probe | Base | PR head | Expected |
| --- | ---: | ---: | ---: |
| Loss for 3 equal logits at `2**24`, scaling off | 0.693147 | **1.098612** | 1.098612 |
| Loss for 65,537 equal logits at `2**24 + 2`, scale `1.3` | 12.000007 | **11.090370** | 11.090370 |
| Sum of gradients for the same scaled row | −0.346172 | **1.068739** | 0, absolute tolerance `2e-6` |
| Existing confident-label test, 65,537 classes and margin 80 | Pass | **Fail** | Relative tolerance `1e-5` |

The gradient sum measures how the loss changes when the same constant is added to every logit. Its correct value is zero. The confident-label discrepancy is much smaller. Its relative error is `1.02537e-5` and its absolute error is `1.85e-40`.

[Raw base measurements](base.json) · [Raw head measurements](head.json) · [Exact probe](probe.py) · [Upstream comparison](https://github.com/unslothai/unsloth/compare/3b0355776a14315a9e21262c14b72c09d77822e2...8a0772ad3e9120ec9d7a5c4c1789a592bac7824b)

## Reproduce

Save `probe.py` outside the two checkouts. From each pinned checkout, run its command in the same CUDA-enabled Unsloth environment with pytest installed. The base command exits zero when it reproduces the original unscaled loss discrepancy. The head command exits one if any head assertion fails. Each writes its measurements before exiting.

```bash
# From base 3b0355776a14315a9e21262c14b72c09d77822e2
python /path/to/probe.py --side base --sha 3b0355776a14315a9e21262c14b72c09d77822e2 --backend cuda --output base-result.json

# From PR head 8a0772ad3e9120ec9d7a5c4c1789a592bac7824b
python /path/to/probe.py --side head --sha 8a0772ad3e9120ec9d7a5c4c1789a592bac7824b --backend cuda --output head-result.json
```
