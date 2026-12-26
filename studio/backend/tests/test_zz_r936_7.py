# SPDX-License-Identifier: AGPL-3.0-only
import base64, gzip, json, os, re, zlib
import pytest
import _launch_plan_harness as H
I, N, KINDS, ENV = 7, 8, "S,K,B,H,HB".split(","), json.loads('''{}''')
CTX = re.compile(r"(^| )(-c|--ctx-size|--cache-type-[kv]|-ct[kv])( |$)")


@pytest.mark.timeout(2400)
def test_sweep(tmp_path, record_property):
    models = str(tmp_path / "models"); H.materialize(models)
    def go(cells, profs, tag):
        r = H.run_plans([(cells, ENV, {"LAUNCH_PLAN_RELEASE": "1"})], models, str(tmp_path / tag), 4, profs or None, timeout = 2300)[0]
        return {k: {f: v.get(f) for f in ("argv", "env_added", "spec_fallback_reason", "error", "warning")} | {"s": H.summary(v, models)} for k, v in r.items()}
    cells = [c for c in H.cells() if zlib.crc32(c["id"].encode()) % N == I and not {"ctx", "kv"} & set(H.PROFILES[c["profile"]])
             and not CTX.search(" ".join(H.PROFILES[c["profile"]].get("extra_args") or []))]
    (tmp_path / "A").mkdir(); (tmp_path / "X").mkdir()
    A = go(cells, None, "A"); profs, todo, back = {}, [], {}
    for c in cells:
        r = A[c["id"]]
        if not r["argv"]: continue
        ctx = int(H.flag(r["argv"], "-c", "--ctx-size") or 0); kv = H.flag(r["argv"], "--cache-type-k", "-ctk") or "f16"
        for kind in KINDS:
            o = {}
            if kind in ("S", "B") and ctx: o["ctx"] = ctx
            if kind in ("H", "HB") and ctx: o["ctx"] = max(256, ctx // 2 // 256 * 256)
            if kind == "Q" and ctx: o["ctx"] = max(256, ctx * 3 // 4 // 256 * 256)
            if kind in ("K", "B", "HB"): o["kv"] = kv
            if not o: continue
            n = "%s@%s" % (c["profile"], "_".join(f"{k}{v}" for k, v in o.items())); profs[n] = {**H.PROFILES[c["profile"]], **o}
            d = dict(c, profile = n, id = c["id"] + "@" + kind); todo.append(d); back[d["id"]] = (c["id"], kind)
    R = {k: {"A": v} for k, v in A.items()}
    for k, v in go(todo, profs, "X").items(): i, kind = back[k]; R[i][kind] = v
    record_property("r936", base64.b64encode(gzip.compress(json.dumps(R).encode())).decode())
