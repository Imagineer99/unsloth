# torch on MPS / CPU beside unsloth: tiny model forward, generate, backward, safetensors save + load
import json, sys, tempfile, unsloth, torch, transformers
print("IS_MLX", unsloth._IS_MLX, "torch", torch.__version__, "mps", torch.backends.mps.is_available(), flush=True)
from transformers import AutoModelForCausalLM, AutoTokenizer
n = "trl-internal-testing/tiny-Qwen3ForCausalLM"; out = {}
tok = AutoTokenizer.from_pretrained(n)
for dev in ["cpu"] + (["mps"] if torch.backends.mps.is_available() else []):
    for dt in (torch.float32, torch.float16):
        m = AutoModelForCausalLM.from_pretrained(n, dtype=dt).to(dev)
        x = tok("Hello world, this is a test", return_tensors="pt").to(dev)
        g = m.generate(**x, max_new_tokens=16, do_sample=False)[0].tolist()
        l = m(**x, labels=x["input_ids"]).loss; l.backward()
        gn = sum(p.grad.float().norm().item() ** 2 for p in m.parameters() if p.grad is not None) ** .5
        d = tempfile.mkdtemp(); m.save_pretrained(d); m2 = AutoModelForCausalLM.from_pretrained(d, dtype=dt).to(dev)
        same = all(torch.equal(a, b) for a, b in zip(m.state_dict().values(), m2.state_dict().values()))
        out[f"{dev}-{dt}"] = dict(ids=g[-16:], loss=round(l.item(), 4), grad=round(gn, 4), reload_same=same)
        print(f"MPS {dev} {dt}", out[f"{dev}-{dt}"], flush=True)
        assert same and l.isfinite()
json.dump(out, open(sys.argv[1], "w"))
