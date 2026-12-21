import ast
import json
import logging
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import mlx.core as mx

path = "studio/backend/core/inference/worker.py"
base = "e8b61803a9c253c664ce39a7f2335e97526f552d"
subprocess.run(
    ["git", "fetch", "--depth=1", "https://github.com/unslothai/unsloth.git", base], check = True
)
before = subprocess.check_output(["git", "show", f"{base}:{path}"], text = True)
results = {}
for arm, src in [("base", before), ("head", Path(path).read_text(encoding = "utf8"))]:
    cls = next(
        n for n in ast.parse(src).body if isinstance(n, ast.ClassDef) and n.name == "_MLXIdleWarmth"
    )
    clock = SimpleNamespace(monotonic = lambda: now)
    scope = dict(os = os, time = clock, logger = logging.getLogger())
    exec(compile(ast.Module(body = [cls], type_ignores = []), path, "exec"), scope)
    now = 0
    timer = scope["_MLXIdleWarmth"]()
    timer.active()
    ticks = []
    evaluate = mx.eval

    def record(x):
        evaluate(x)
        assert x.item() == 1
        ticks.append(now)

    with patch.object(mx, "eval", record):
        for now in (0.5, 59, 90, 300):
            timer.tick(True)
        now = 301
        timer.tick(False)
    print(arm, mx.default_device(), ticks, flush = True)
    results[arm] = ticks
assert results == {"base": [0.5, 59], "head": [0.5, 59, 90, 300]}
Path(sys.argv[-1]).write_text(json.dumps(dict(passed = True, ticks = results)), encoding = "utf8")
