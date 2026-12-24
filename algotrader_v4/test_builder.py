"""
test_builder.py — tests of the automatic strategy builder (builder.py, builder_run.py, builder_forward.py,
stratlab/builder_*.py).

    cd algotrader_v4 && python test_builder.py      (also run from test_pipeline.py)

Everything runs in temporary directories on a small SYNTHETIC data set written in the builder data layer's layout
(stratlab.builder_server_panels.make_synthetic_tree): no lab scratch, no network, no real return is looked at.
"""
from __future__ import annotations

import gzip
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("PERFORMANCE_FILE", os.path.join(tempfile.mkdtemp(), "performance.json"))
_TMP = tempfile.mkdtemp(prefix="builder_test_")
import atexit  # noqa: E402
atexit.register(shutil.rmtree, _TMP, True)
os.environ["BUILDER_CACHE_DIR"] = os.path.join(_TMP, "cache")

import numpy as np  # noqa: E402

from config import settings  # noqa: E402
import builder as B  # noqa: E402
import builder_forward as BF  # noqa: E402
import forward_lab as FL  # noqa: E402
from stratlab import builder_engine as BE  # noqa: E402
from stratlab import builder_eval as EV  # noqa: E402
from stratlab import builder_grammar as G  # noqa: E402
from stratlab import builder_options as BO  # noqa: E402
from stratlab import builder_server_panels as SP  # noqa: E402
from stratlab import trials as TR  # noqa: E402

HERE = Path(__file__).resolve().parent
CHAIN = [v for v, _f, _s in B.RULES]                       # the pinned rule versions in order
CUR_V = CHAIN[-1]                                          # the current rule version
CUR_G = G.GRAMMAR_VERSION                                  # its grammar
CUR_TOTAL = 4 * sum(G.grammar_sizes(CUR_G).values())       # every sentence of the current grammar (4 market types)
CELLS = len(G.agents_of(CUR_G)) * len(G.MARKET_TYPES)   # cells of a current batch (24 from bg27: 6 agents)
BATCH = CELLS * G.PER_CELL                                # a current batch (480 from bg27)
_SYN: dict = {}
SEED1_N = 2552 + 16 + 400 + 2         # N after the sandbox batch 0001 (builder_seed_0001.json)
SEED_EVAL, SEED_FINALS = 6 * 400, 2 + 2 + 3 + 0 + 2 + 2   # the six sandbox batches 0001-0006 and their FINAL looks
SEED_N = 2552 + 16 + SEED_EVAL + SEED_FINALS   # = 4,979: N after every sandbox seed the server registry imports
RETEST = 455                          # builder/v3 dsr.lab_retest_trials: the lab's catalogue re-test at the Rs 10 lakh size
V3_N = SEED_N + RETEST                # = 5,434: N of a fresh registry under the current rule (builder/v3)
FIRST, SECOND, THIRD = "0007", "0008", "0009"  # the server's own batches start after the six seeded ones
SEED_KINDS = ["genesis"] + ["seed"] * 6 + ["promoted"]   # a fresh registry's first records
PROVEN_SEEDED = "bld0003_int_hig_02_0ea14e"


def syn_root() -> str:
    """One synthetic data tree for the whole module (4 stocks, 2021-01 .. 2026-11)."""
    if "root" not in _SYN:
        root = os.path.join(_TMP, "data")
        SP.make_synthetic_tree(root, start=20210104, end=20261109, n_stocks=4, seed=5)
        _SYN["root"] = root
    return _SYN["root"]


def syn_source():
    return SP.ServerSource(syn_root())


def engine():
    if "E" not in _SYN:
        E = BE.Engine(syn_source())
        E.cache_dir = os.path.join(_TMP, "cache")
        _SYN["E"] = E
    return _SYN["E"]


def new_builder(name: str) -> B.Builder:
    root = os.path.join(_TMP, name)
    shutil.rmtree(root, ignore_errors=True)
    return B.Builder(root)


# ══════════════════════════════════════════════════════════════════════════
# grammar
# ══════════════════════════════════════════════════════════════════════════
def test_grammar_size_and_batch_shape():
    sizes = G.grammar_sizes()
    assert set(sizes) == set(G.AGENTS) and all(v >= 300 for v in sizes.values()), sizes
    b = G.draw_batch("0001", set())
    assert len(b) == G.BATCH_SIZE == BATCH == 480
    cells = {}
    for c in b:
        cells[c.cell] = cells.get(c.cell, 0) + 1
    assert len(cells) == CELLS and set(cells.values()) == {20}
    assert len({c.key for c in b}) == BATCH


def test_grammar_determinism():
    a = G.draw_batch("0007", set())
    b = G.draw_batch("0007", set())
    assert [c.key for c in a] == [c.key for c in b]
    c = G.draw_batch("0008", set())
    assert [x.key for x in a] != [x.key for x in c]
    # each frozen rule pins its own grammar version (bg1 unchanged byte for byte next to bg2)
    assert G.grammar_sha256("bg1") == json.loads((HERE / "builder_rule.json").read_text())["grammar"]["sha256"]
    assert G.grammar_sha256("bg2") == json.loads((HERE / "builder_rule_v2.json").read_text())["grammar"]["sha256"]
    assert G.grammar_sha256("bg3") == json.loads((HERE / "builder_rule_v3.json").read_text())["grammar"]["sha256"]
    assert G.grammar_sha256() == G.grammar_sha256(CUR_G) and G.GRAMMAR_VERSION == CUR_G
    assert G.grammar_sha256(CUR_G) == json.loads(B.CURRENT_RULE_FILE.read_text())["grammar"]["sha256"]
    assert G.grammar_sha256("bg4") == json.loads((HERE / "builder_rule_v4.json").read_text())["grammar"]["sha256"]


def test_no_retest_across_batches():
    drawn = set()
    seen = []
    for bid in ("0001", "0002", "0003"):
        b = G.draw_batch(bid, drawn)
        keys = {c.key for c in b}
        assert not (keys & drawn), "a key of an earlier batch was drawn again"
        drawn |= keys
        seen.append(len(b))
    assert seen == [BATCH] * 3


def test_near_duplicate_rule():
    base = G.Candidate("swing", "RISING", "deliv_up", (("pp", 15.0), ("day", "up")), "next_open",
                       ("bracket_d", 0.03, 2.0, 20), "STOCKS", "cnc/fut")
    one = G.Candidate("swing", "RISING", "deliv_up", (("pp", 25.0), ("day", "up")), "next_open",
                      ("bracket_d", 0.03, 2.0, 20), "STOCKS", "cnc/fut")
    two = G.Candidate("swing", "RISING", "deliv_up", (("pp", 25.0), ("day", "up")), "next_open",
                      ("bracket_d", 0.05, 2.0, 20), "STOCKS", "cnc/fut")
    other_mt = G.Candidate("swing", "FALLING", "deliv_up", (("pp", 15.0), ("day", "up")), "next_open",
                           ("bracket_d", 0.03, 2.0, 20), "STOCKS", "cnc/fut")
    other_exit = G.Candidate("swing", "RISING", "deliv_up", (("pp", 15.0), ("day", "up")), "next_open",
                             ("hold", 5), "STOCKS", "cnc/fut")
    assert G.near_duplicate(base, one)                   # one field differs
    assert not G.near_duplicate(base, two)               # two fields differ
    assert not G.near_duplicate(base, other_mt)          # other market type
    assert not G.near_duplicate(base, other_exit)        # other exit kind
    b = G.draw_batch("0001", set())
    for i, x in enumerate(b):
        for y in b[i + 1:]:
            assert not G.near_duplicate(x, y), (x, y)


def test_plain_english_from_grammar():
    for c in G.draw_batch("0001", set())[::37]:
        t = G.describe(c)
        assert G.MT_TEXT[c.mtype] in t and len(t) > 60 and "{" not in t, t


# ══════════════════════════════════════════════════════════════════════════
# rule, splits, market types
# ══════════════════════════════════════════════════════════════════════════
def test_rule_frozen_and_pinned():
    r = B.load_rule(B.RULE_FILE)                                   # builder/v1 stays valid and pinned
    assert r["_sha256"] == B.RULE_SHA256 == hashlib.sha256((HERE / "builder_rule.json").read_bytes()).hexdigest()
    assert r["carry"]["K_per_cell"] == 3 and r["dsr"]["min"] == 0.95 and r["dsr"]["lab_trials_count"] == 2552
    assert r["splits"]["validation_months_before_end"] == 24 and r["splits"]["final_months_before_end"] == 12
    assert "FINAL look" in r["final"]["looks"] or "FINAL look ever" in r["final"]["looks"]
    tmp = Path(_TMP) / "rule_edit.json"
    tmp.write_text((HERE / "builder_rule.json").read_text().replace('"K_per_cell": 3', '"K_per_cell": 4'))
    try:
        B.load_rule(tmp)
        raise AssertionError("an edited rule must be refused")
    except B.RuleChanged:
        pass
    fr = BF.load_rule()
    assert fr["_sha256"] == BF.RULE_SHA256


def test_split_arithmetic():
    assert BE.months_back(20261109, 24) == 20241109
    assert BE.months_back(20261109, 12) == 20251109
    assert BE.months_back(20240229, 12) == 20230228
    assert BE.months_back(20250131, 1) == 20241231
    w = BE.windows(20261109, B.load_rule())
    assert w["discovery"] == (0, 20241109) and w["validation"] == (20241110, 20251109)
    assert w["final"] == (20251110, 20261109)
    h1, h2 = BE.halves_of([1, 2, 3, 4, 5, 6, 7], 2, 7)
    assert h1 == (2, 4) and h2 == (5, 7)


def test_market_types_definitions():
    T = 400
    up = 100 * np.exp(np.linspace(0, 0.5, T))
    vix = np.full(T, 15.0)
    m = BE.market_types(up, vix)
    assert (m[-100:] == 0).all()                                   # RISING
    m = BE.market_types(up[::-1].copy(), vix)
    assert (m[-100:] == 1).all()                                   # FALLING
    v2 = vix.copy()
    v2[-1] = 30.0
    m = BE.market_types(up, v2)
    assert m[-1] == 3 and m[-2] == 0                               # HIGH_VOL overrides on that day only
    assert (BE.market_types(up, vix)[:59] == -1).all()             # no SMA / slope yet


def test_market_types_point_in_time():
    rng = np.random.default_rng(3)
    c = 100 * np.exp(np.cumsum(rng.normal(0, 0.01, 900)))
    v = 15 * np.exp(np.cumsum(rng.normal(0, 0.05, 900)))
    full = BE.market_types(c, v)
    for t in rng.integers(60, 900, 40).tolist():
        cut = BE.market_types(c[:t + 1], v[:t + 1])
        assert cut[t] == full[t], t                                # nothing after t changes t's type
    E = engine()
    assert (E.regime_m[1:] == np.where(E.prev_d[1:] >= 0, E.regime_d[np.maximum(E.prev_d[1:], 0)], -1)).all()
    assert (E.dcal[E.prev_d[E.prev_d >= 0]] < E.mcal[E.prev_d >= 0]).all()    # minute uses the PREVIOUS session


# ══════════════════════════════════════════════════════════════════════════
# engine pieces
# ══════════════════════════════════════════════════════════════════════════
def test_walk_session_rules():
    tt = np.arange(555, 555 + 60)
    o = np.full(60, 100.0)
    h = np.full(60, 100.2)
    l_ = np.full(60, 99.8)
    c = np.full(60, 100.0)
    v = np.full(60, 1000.0)
    r = BE.walk_session(tt, o, h, l_, c, v, 1, (560, "time_min", 10), 20250102)
    assert r[0] == 100.0 and r[2] == "09:30" and r[3] == "time"
    h2, l2 = h.copy(), l_.copy()
    h2[8], l2[8] = 101.2, 99.4                                     # one bar touches both: the stop wins
    r = BE.walk_session(tt, o, h2, l2, c, v, 1, (560, "bracket", 0.005, 2.0), 20250102)
    assert r[3] == "stop" and abs(r[1] - 99.5) < 1e-9
    h3 = h.copy()
    h3[9] = 101.0                                                  # bare touch of the target: no fill
    r = BE.walk_session(tt, o, h3, l_, c, v, 1, (560, "bracket_min", 0.005, 2.0, 30), 20250102)
    assert r[3] == "time"
    h3[9] = 101.05
    r = BE.walk_session(tt, o, h3, l_, c, v, 1, (560, "bracket_min", 0.005, 2.0, 30), 20250102)
    assert r[3] == "target" and abs(r[1] - 101.0) < 1e-9
    c4 = c.copy()
    c4[10] = 99.0                                                  # close below VWAP: the long exits next open
    r = BE.walk_session(tt, o, h, l_, c4, v, 1, (560, "signal", "vwap"), 20250102)
    assert r[3] == "signal" and r[2] == "09:26"


def test_signals_and_jobs_synthetic():
    E = engine()
    b = G.draw_batch("syn", set(), per_cell=1)
    jobs = [BE.Job(f"j{k}", c, None, 0, 20241109) for k, c in enumerate(b)]
    res = BE.run_jobs(E, jobs)
    n = sum(len(res[j.key]["trades"]) for j in jobs)
    assert n > 50, n
    for j in jobs:
        for t in res[j.key]["trades"]:
            assert t[2] <= 20241109 and len(t) == 14
            sig = E.signals(j.cand)
    # market-type filter: every trigger is on a session of the candidate's type
    for c in b:
        sig = E.signals(c)
        reg = E.regime_m if c.grid in ("minute", "idx_minute", "prev_eod") else E.regime_d
        assert (reg[sig["t"]] == BE.MT_CODE[c.mtype]).all()


def test_options_zero_settle_is_missing():
    root = syn_root()
    p = os.path.join(root, "nse", "fo_parts", "optidx")
    f = sorted(os.listdir(p))[3]
    tabs = BO.build_tables([(os.path.join(root, "nse"), os.path.join(root, "nse", "bars"), 0, 20210131)])
    t = tabs["chains"]["NIFTY"]
    assert len(t["date"]) > 0 and np.isfinite(t["close"]).all()
    # a zero settle on an expiry day becomes NaN (nsedata then settles at the index close)
    tmp = os.path.join(_TMP, "nse_zero")
    shutil.rmtree(tmp, ignore_errors=True)
    shutil.copytree(os.path.join(root, "nse"), tmp, ignore=shutil.ignore_patterns("delivery.csv.gz"))
    exp_day = None
    for name in sorted(os.listdir(os.path.join(tmp, "fo_parts", "optidx"))):
        with gzip.open(os.path.join(tmp, "fo_parts", "optidx", name), "rt") as fh:
            lines = fh.read().splitlines()
        rows = [ln.split(",") for ln in lines[1:]]
        if any(r[0] == r[2] for r in rows):
            exp_day = int(name[:8])
            out = [lines[0]] + [",".join(r[:9] + ["0"] + r[10:]) if r[0] == r[2] else ",".join(r) for r in rows]
            with gzip.open(os.path.join(tmp, "fo_parts", "optidx", name), "wt") as fh:
                fh.write("\n".join(out) + "\n")
            break
    tabs = BO.build_tables([(tmp, os.path.join(tmp, "bars"), 0, exp_day)])
    t = tabs["chains"]["NIFTY"]
    m = (t["date"] == exp_day) & (t["expiry"] == exp_day)
    assert m.any() and np.isnan(t["settle"][m]).all()
    del f


# ══════════════════════════════════════════════════════════════════════════
# freeze before evaluate, the batch, N, promotion
# ══════════════════════════════════════════════════════════════════════════
def test_freeze_before_evaluate():
    b = new_builder("freeze")
    try:
        b.verify_frozen("0001")
        raise AssertionError("an unfrozen batch must be refused")
    except B.NotFrozen:
        pass
    snap = {"source": "test", "end": 20261109, "inputs": {"x": 1}}
    rec = b.freeze(snap, per_cell=1)
    assert rec["batch"] == FIRST and rec["n_candidates"] == CELLS
    kinds = [r["kind"] for r in b.registry.records()]
    assert kinds == SEED_KINDS + ["batch_frozen"]
    b.verify_frozen(FIRST, snap)
    try:
        b.verify_frozen(FIRST, {**snap, "end": 20261110})
        raise AssertionError("a changed data snapshot must be refused")
    except B.NotFrozen:
        pass
    p = b.candidates_path(FIRST)
    doc = json.loads(p.read_text())
    doc["candidates"][0]["text"] += " "
    p.write_text(json.dumps(doc))
    try:
        b.verify_frozen(FIRST, snap)
        raise AssertionError("an edited candidate file must be refused")
    except B.NotFrozen:
        pass
    assert b.freeze(snap, FIRST)["frozen_hash"] == rec["frozen_hash"]      # idempotent per id
    rec2 = b.freeze(snap, per_cell=1)
    assert rec2["batch"] == SECOND


def test_evaluation_process_refuses_unfrozen():
    root = os.path.join(_TMP, "refuse")
    shutil.rmtree(root, ignore_errors=True)
    os.makedirs(root)
    r = subprocess.run([sys.executable, "-m", "builder_run", "--root", root, "--batch", "0001", "--source",
                        "synthetic", "--data-root", syn_root(), "--mem-mb", "0"], cwd=str(HERE),
                       capture_output=True, text=True, timeout=600)
    assert r.returncode == 1
    err = open(os.path.join(root, "batches", "0001", "work", "error.txt")).read()
    assert "NotFrozen" in err, err[:300]


def _run_synthetic_batch(name: str, per_cell: int = 1):
    import builder_run
    b = new_builder(name)
    src = syn_source()
    rec = b.freeze(src.snapshot(), per_cell=per_cell)
    s = builder_run.evaluate(str(b.root), rec["batch"], "synthetic", syn_root(), jobs=1, log=lambda m: None)
    return b, rec, s


def test_batch_end_to_end_and_n_accounting():
    b, rec, s = _run_synthetic_batch("e2e")
    for k in ("candidates", "discovery_passers", "shuffle_passers", "validation_tested", "validation_passers",
              "final_confirmed", "proven", "n_disc", "n_proof", "cells", "rows", "planted", "windows"):
        assert k in s, k
    lab = V3_N
    assert rec["n_before"] == lab
    assert s["n_disc"] == lab + CELLS and s["n_proof"] == s["n_disc"] + s["final_looks"]
    for a in G.AGENTS:
        assert f"gate_{a}" in s["planted"]
    # a builder/v3 batch: every row carries its universe; the batch records what each universe resolved to
    assert s["rule_version"] == CUR_V and all(r["universe"] in G.UNIVERSES for r in s["rows"])
    assert s["universes"]["NIFTY100"]["n"] == 4 and s["universes"]["NIFTY200"]["added_complete"] == []
    assert sum(s["universes"]["counts"].values()) == CELLS
    out = b.ingest(rec["batch"], s)
    st = b.state()
    assert st["evaluated"] == SEED_EVAL + CELLS and st["n_used"] == s["n_proof"]
    assert b.n_base(st) == 2552 + RETEST + 16 + SEED_EVAL + CELLS + st["final_looks"]
    # resumable: a re-run returns the stored units (no recompute)
    work = b.batch_dir(rec["batch"]) / "work"
    m0 = {p.name: p.stat().st_mtime for p in work.glob("*.json")}
    import builder_run
    builder_run.evaluate(str(b.root), rec["batch"], "synthetic", syn_root(), jobs=1, log=lambda m: None)
    assert {p.name: p.stat().st_mtime for p in work.glob("*.json")} == m0
    del out


def test_n_never_shrinks_and_counts_final_looks():
    b = new_builder("ncount")
    snap = {"source": "test", "end": 20261109}
    r1 = b.freeze(snap, per_cell=1)
    b.open_final(r1["batch"], ["a", "b"])
    b.open_final(r1["batch"], ["a"])                           # the same look is not counted twice
    summ = {"candidates": CELLS, "discovery_passers": 0, "shuffle_passers": 0, "validation_tested": 2,
            "validation_passers": 2, "final_looks": 2, "final_confirmed": 0, "proven": [], "n_disc": 5000,
            "n_proof": SEED_N + 23, "v": 0.001, "best_discovery_dsr": {}, "planted": {}, "rows": [], "windows": {}}
    b.ingest(r1["batch"], summ)
    st = b.state()
    assert st["final_looks"] == SEED_FINALS + 2 and st["n_used"] == SEED_N + 23   # the seeds' looks + this batch's 2
    r2 = b.freeze(snap, per_cell=1)
    assert r2["n_before"] == V3_N + CELLS + 2
    b.ingest(r2["batch"], {**summ, "n_proof": 10})               # a smaller N can never lower N_used
    assert b.state()["n_used"] == SEED_N + 23
    assert B.api_status(b.root)["n_used"] >= SEED_N + 23


def test_dsr_wiring():
    st = {"n_days": 500, "sr_daily": 0.12, "skew_daily": -0.3, "kurt_daily": 5.0}
    a = BE.dsr_of(st, 2970, 0.0012)
    b = TR.dsr(0.12, 500, -0.3, 5.0, 2970, 0.0012)
    assert abs(a["dsr"] - b["dsr"]) < 1e-12
    assert BE.dsr_of(st, 30000, 0.0012)["dsr"] < a["dsr"]       # more trials -> harder
    # carry ranking uses N_disc = n_base + the batch's candidates
    E = engine()
    cands = [(f"c{k}", c) for k, c in enumerate(G.draw_batch("syn", set(), per_cell=1))]
    bt = EV.Batch(E, "t", cands, B.load_rule(), os.path.join(_TMP, "dsrwire"), 1000)
    disc = {cid: {"series": {"n_days": 400, "sr_daily": 0.01 * k, "skew_daily": 0.0, "kurt_daily": 3.0},
                  "judge": {"passed": k % 2 == 0}} for k, (cid, _c) in enumerate(cands)}
    sel = bt.select(disc)
    assert sel["n_disc"] == 1000 + len(cands)
    for cid in sel["carried"]:
        assert disc[cid]["judge"]["passed"]
    per = {}
    for cid in sel["carried"]:
        c = dict(cands)[cid]
        per[c.cell] = per.get(c.cell, 0) + 1
    assert max(per.values() or [0]) <= 3


def _fake_proven_summary(b, bid):
    doc = json.loads(b.candidates_path(bid).read_text())
    rows = []
    for k, r in enumerate(doc["candidates"]):
        c = r["cand"]
        rows.append({"id": r["id"], "agent": c["agent"], "mtype": c["mtype"], "block": c["block"], "key": r["key"],
                     "text": r["text"], "stage": "proven" if k == 0 else "discovery",
                     "discovery": {"trades": 10, "pf": 1, "net": 0, "h1": 0, "h2": 0, "why": [], "dsr": 0.97,
                                   "sr_daily": 0.1, "passed": k == 0, "shuffle_passed": False},
                     "validation": None, "final": None,
                     "proof": {"dsr": {"dsr": 0.97}, "gates": {}, "proven": True,
                               "reference_daily": [100.0, -50.0, 0.0, 80.0] * 30} if k == 0 else None})
    return {"candidates": len(rows), "discovery_passers": 1, "shuffle_passers": 0, "validation_tested": 1,
            "validation_passers": 1, "final_looks": 1, "final_confirmed": 1, "proven": [rows[0]["id"]],
            "n_disc": 3000, "n_proof": 3001, "v": 0.001, "best_discovery_dsr": {}, "planted": {}, "rows": rows,
            "windows": {"T": 20261109, "discovery": [0, 20241109], "validation": [20241110, 20251109],
                        "final": [20251110, 20261109]}}


def test_promotion_only_for_proven_and_forward_family():
    with patch.object(settings, "builder_enabled", True):
        b = new_builder("promo")
        rec = b.freeze({"source": "test", "end": 20261109}, per_cell=1)
        s = _fake_proven_summary(b, rec["batch"])
        out = b.ingest(rec["batch"], s)
    pid = s["proven"][0]
    gen = (b.root / "catalog" / "builder_gen.py").read_text()
    assert pid in gen and PROVEN_SEEDED in gen and gen.count('"id":') == 2 and "GENERATED" in gen   # + the seeded
    assert out["promoted"][0]["id"] == pid
    try:
        b.promote(rec["batch"], s["rows"][1]["id"], s)
        raise AssertionError("a non-proven candidate must never be promoted")
    except ValueError:
        pass
    fw = BF.BuilderForward(b.root / "forward")
    st = fw.state()
    assert list(st["strategies"]) == [pid] and fw.family_size(st) == 1
    assert st["strategies"][pid]["registered_on"] == 20261109
    ns = {}
    exec(compile(gen, "builder_gen.py", "exec"), ns)
    assert [x["id"] for x in ns["SPECS"]] == [PROVEN_SEEDED, pid]
    assert ns["RULE_SHA256"] == B.CURRENT_RULE_SHA256 == B.RULES[-1][2]


def test_forward_family_rule_and_v1_untouched():
    assert FL.RULE_SHA256 == hashlib.sha256((HERE / "forward_lab_rule.json").read_bytes()).hexdigest()
    assert FL.load_rule()["groups"]["forward"]["initial_family_size"] == 1276
    root = Path(_TMP) / "fwd"
    shutil.rmtree(root, ignore_errors=True)
    fw = BF.BuilderForward(root)
    cand = G.draw_batch("syn", set(), per_cell=1)[8].to_json()
    ref = {"daily": [500.0, -200.0, 0.0, 300.0] * 40, "max_dd": 400.0}
    fw.register([{"id": "s1", "batch": "0001", "cand": cand, "reference": ref, "fingerprint": "x"}], 20260101)
    fw.register([{"id": "s1", "batch": "0001", "cand": cand, "reference": ref, "fingerprint": "x"}], 20260101)
    fw.register([{"id": "s2", "batch": "0002", "cand": cand, "reference": ref, "fingerprint": "y"}], 20260101)
    assert fw.family_size() == 2
    assert fw.z_required(2) > fw.z_required(1)
    days = [20260102 + k for k in range(0, 28)] + [20260201 + k for k in range(0, 27)]
    rng = np.random.default_rng(1)
    for d in days:
        n = 3
        trades = {"s1": [("s1", "SYN00", 20260102, 1, "09:15", 100.0, d, "15:29", 101.0, 10, 0.0, 0.0,
                          float(rng.normal(400, 50)), "time") for _ in range(n)],
                  "s2": [("s2", "SYN01", 20260102, 1, "09:15", 100.0, d, "15:29", 101.0, 10, 0.0, 0.0,
                          float(rng.normal(-400, 50)), "window_end")]}
        fw.ingest_day(d, trades)
    ev = fw.evaluate_all()
    assert ev["s1"]["status"] == "qualified", ev["s1"]
    sb = fw.status_by_id()
    assert sb["s1"]["ready"] is True and sb["s2"]["trades"] == 0      # window_end trades are never booked
    try:
        fw.ingest_day(days[0], {})
        raise AssertionError("a session is ingested once")
    except RuntimeError:
        pass
    assert fw.registry.verify()["ok"]


def test_run_pending_with_runner():
    root = Path(_TMP) / "fwd_pending"
    shutil.rmtree(root, ignore_errors=True)
    fw = BF.BuilderForward(root)
    cand = G.draw_batch("syn", set(), per_cell=1)[8].to_json()
    fw.register([{"id": "s1", "batch": "0001", "cand": cand, "reference": {}, "fingerprint": "x"}], 20260105)

    def runner(r, data_root, day):
        return {"day": day, "calendar": [20260102, 20260105, 20260106, 20260107],
                "trades": {"s1": [["s1", "A", 20260106, 1, "09:15", 1.0, 20260107, "15:29", 1.0, 1, 0, 0, 5.0, "time"]]}}
    out = BF.run_pending(root, runner=runner, today=20260107)
    assert out["processed"] == [20260106, 20260107]
    st = fw.state()
    assert sorted(st["runs"]) == [20260106, 20260107]
    out = BF.run_pending(root, runner=runner, today=20260107)
    assert out["processed"] == []


def test_flag_off_nothing_scheduled():
    with patch.object(settings, "builder_enabled", False):
        assert B.enabled() is False
        assert B.weekly_job(root=os.path.join(_TMP, "off"))["skipped"].startswith("BUILDER_ENABLED")
        assert B.weekly_job_locked()["skipped"].startswith("BUILDER_ENABLED")
        assert not os.path.exists(os.path.join(_TMP, "off"))
        assert "skipped" in BF.run_pending(os.path.join(_TMP, "off2"))
        assert "skipped" in FL.builder_family_step()
        from unittest.mock import MagicMock
        import platform_scheduler as PS
        for on in (False, True):
            with patch.object(settings, "builder_enabled", on):
                ps = PS.PlatformScheduler()
                ps._sched = MagicMock()
                ps.start()
                ids = [c.kwargs.get("id") for c in ps._sched.add_job.call_args_list]
                assert ("builder_nightly" in ids) is on and "builder_weekly" not in ids, ids
                if on:                                  # builder/v3: one batch every night at 02:30 IST
                    c = [c for c in ps._sched.add_job.call_args_list if c.kwargs.get("id") == "builder_nightly"][0]
                    assert c.kwargs["hour"] == 2 and c.kwargs["minute"] == 30 and "day_of_week" not in c.kwargs
                    assert c.kwargs["misfire_grace_time"] <= 2 * 3600        # never started close to the open
                    assert "02:30" in B.load_rule()["schedule"]["when"]
    with patch.object(settings, "builder_enabled", True), patch.object(settings, "trading_mode", "LIVE"):
        assert B.enabled() is False


def test_weekly_job_end_to_end_with_runner():
    from datetime import datetime
    root = os.path.join(_TMP, "weekly")
    shutil.rmtree(root, ignore_errors=True)
    calls = []

    def runner(r, bid):
        calls.append(bid)
        b = B.Builder(r)
        doc = b.verify_frozen(bid)
        return {"candidates": len(doc["candidates"]), "discovery_passers": 0, "shuffle_passers": 0,
                "validation_tested": 0, "validation_passers": 0, "final_looks": 0, "final_confirmed": 0,
                "proven": [], "n_disc": 1, "n_proof": 1, "v": 0.0, "best_discovery_dsr": {}, "planted": {},
                "rows": [], "windows": {}}
    sat = datetime(2026, 11, 21, 6, 0)
    with patch.object(settings, "builder_enabled", True):
        s = B.weekly_job(now=sat, root=root, runner=runner, snapshot_fn=lambda: {"source": "test", "end": 1})
        assert s["status"] == "complete" and s["batch"] == FIRST, s
        assert s["forward_reconciled"] == [PROVEN_SEEDED]          # the seeded promotion joins the forward family
        s = B.weekly_job(now=sat, root=root, runner=runner, snapshot_fn=lambda: {"source": "test", "end": 1})
        assert s["batch"] == SECOND and s["forward_reconciled"] == []
        st = B.Builder(root).state()
        assert st["evaluated"] == SEED_EVAL + 2 * BATCH and calls == [FIRST, SECOND]


def test_disk_cap():
    root = os.path.join(_TMP, "cap")
    shutil.rmtree(root, ignore_errors=True)
    with patch.object(settings, "builder_max_mb", 0.0001):
        b = B.Builder(root)
        b.ensure_genesis()
        try:
            b.freeze({"source": "test", "end": 1}, per_cell=1)
            raise AssertionError("the disk cap must stop the freeze")
        except B.DiskCapReached:
            pass
        bs = b.state()["batches"]
        assert sorted(bs) == ["0001", "0002", "0003", "0004", "0005", "0006"] and all(
            v["seeded"] for v in bs.values())                                                       # only the seeds
        with patch.object(settings, "builder_enabled", True):
            from datetime import datetime
            s = B.weekly_job(now=datetime(2026, 11, 21, 6, 0), root=root, runner=lambda r, b_: {},
                             snapshot_fn=lambda: {"source": "test", "end": 1})
        assert s["status"] == "disk_cap", s


def test_subprocess_limits():
    # the address-space limit of the evaluation process
    code = ("import builder_run, sys\nbuilder_run._limit(300)\ntry:\n    b = bytearray(600 * 1024 * 1024)\n"
            "    print('allocated')\nexcept MemoryError:\n    print('memory-limited')\nimport os\nprint(os.nice(0))\n")
    r = subprocess.run([sys.executable, "-c", code], cwd=str(HERE), capture_output=True, text=True, timeout=60)
    assert "memory-limited" in r.stdout and r.stdout.strip().endswith("10"), r.stdout + r.stderr
    # the wall-clock limit kills the process group and keeps the batch resumable
    b = new_builder("timelimit")
    rec = b.freeze(syn_source().snapshot(), per_cell=1)
    t0 = time.time()
    try:
        B.run_process(b.root, rec["batch"], "synthetic", jobs=1, time_limit_s=2, mem_mb=0, data_root=syn_root())
        raise AssertionError("the time limit must stop the run")
    except B.RunFailed as exc:
        assert "time limit" in str(exc)
    assert time.time() - t0 < 30
    assert rec["batch"] not in b.state()["results"]


def test_snapshot_in_its_own_process():
    root = os.path.join(_TMP, "snapproc")
    shutil.rmtree(root, ignore_errors=True)
    snap, inputs = B.snapshot_process(Path(root), "synthetic", data_root=syn_root(), mem_mb=0)
    assert snap["end"] == syn_source().end and snap["inputs"]["delivery"]["sha256"]
    assert inputs and (Path(root) / "inputs" / inputs["dir"] / "manifest.json").exists()
    from stratlab.builder_source import snapshot_sha
    assert snapshot_sha(snap) == snapshot_sha(syn_source().snapshot())


def test_api_shape():
    empty = B.api_status(os.path.join(_TMP, "api_empty"))
    for k in ("enabled", "rule_version", "rule_sha256", "agents", "market_types", "grid", "batches", "n_used",
              "lab_trials_count", "grammar_sizes"):
        assert k in empty, k
    assert len(empty["grid"]) == CELLS and empty["batches"] == [] and empty["n_used"] == V3_N
    b = new_builder("api")
    rec = b.freeze({"source": "test", "end": 20261109}, per_cell=1)
    s = _fake_proven_summary(b, rec["batch"])
    with patch.object(settings, "builder_enabled", True):
        b.ingest(rec["batch"], s)
    st = B.api_status(b.root)
    row = st["batches"][0]
    for k in ("id", "created", "hash", "status", "candidates", "discovery_passers", "shuffle_expected",
              "validation_passers", "final_confirmed", "proven"):
        assert k in row, k
    cell = [g for g in st["grid"] if g["proven"]]
    prom = {p["id"]: p for p in b.state()["promoted"]}
    fc = prom[s["proven"][0]]["cand"]
    g = next(g for g in st["grid"] if (g["agent"], g["mtype"]) == (fc["agent"], fc["mtype"]))
    assert sum(x["proven"] for x in cell) == 2 and g["in_forward_lab"] >= 1        # this batch's + the seeded one
    d = B.api_batch(rec["batch"], b.root)
    assert len(d["candidates"]) == CELLS and d["candidates"][0]["text"] and d["candidates"][0]["stage"] == "proven"
    assert B.api_batch("9999", b.root) is None
    # the HTTP routes
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    import api_v2
    app = FastAPI()
    app.include_router(api_v2.router, prefix="/api")
    with patch.dict(os.environ, {"BUILDER_DIR": str(b.root)}):
        c = TestClient(app)
        r = c.get("/api/v2/builder")
        assert r.status_code == 200 and r.json()["batches"][0]["id"] == rec["batch"]
        r = c.get(f"/api/v2/builder/batches/{rec['batch']}")
        assert r.status_code == 200 and len(r.json()["candidates"]) == CELLS
        assert c.get("/api/v2/builder/batches/9999").status_code == 404


def test_registry_two_writers():
    root = Path(_TMP) / "writers"
    shutil.rmtree(root, ignore_errors=True)
    a = B.Builder(root)
    a.ensure_genesis()
    other = B.Builder(root)
    other.registry.records()
    a.registry.append("note", {"x": 1})            # another process appends ...
    other.registry.append("note", {"x": 2})        # ... a stale writer must not fork the chain
    seqs = [r["seq"] for r in a.registry.records()]
    assert a.registry.verify()["ok"] and seqs == list(range(len(seqs))) and seqs[-2:] == [len(seqs) - 2, len(seqs) - 1]
    assert [r["kind"] for r in a.registry.records()][-2:] == ["note", "note"]


# ══════════════════════════════════════════════════════════════════════════
# the sandbox seeds (batches 0001-0006 of the lab sandbox count on the server)
# ══════════════════════════════════════════════════════════════════════════
def test_seed_file_pinned_and_consistent():
    sd = B.load_seed()
    assert sd["_sha256"] == B.SEED_SHA256 == hashlib.sha256(B.SEED_FILE.read_bytes()).hexdigest()
    assert sd["batch"] == "0001" and sd["n_candidates"] == 400 == len(sd["candidates"])
    assert sd["frozen_hash"].startswith("f506bc18") and sd["rule_sha256"] == B.RULE_SHA256
    assert sd["grammar_sha256"] == G.grammar_sha256("bg1")
    assert sd["n_used_after"] == SEED1_N == 2970
    assert len(sd["final_looks"]) == 2 and not any(f["confirmed"] for f in sd["final_looks"])
    assert sd["development_evaluations"]["count"] == B.load_rule()["dsr"]["development_evaluations"] == 16
    # the 400 keys are exactly batch 0001's bg1 draw (deterministic grammar; bg1 is kept byte for byte)
    assert [c["key"] for c in sd["candidates"]] == [c.key for c in G.draw_batch("0001", set(), version="bg1")]


def test_seed2_file_pinned_and_consistent():
    sd = B.load_seed(B.SEED2_FILE, expect=B.SEED2_SHA256)
    assert sd["_sha256"] == B.SEED2_SHA256 == hashlib.sha256(B.SEED2_FILE.read_bytes()).hexdigest()
    assert [p for p, _ in B.seed_files()] == [B.SEED_FILE, B.SEED2_FILE]
    assert sd["follows"]["sha256"] == B.SEED_SHA256 and sd["follows"]["frozen_hash"] == B.load_seed()["frozen_hash"]
    bs = B.seed_batches(sd)
    assert [x["batch"] for x in bs] == ["0002", "0003", "0004", "0005", "0006"]
    seen = {c["key"] for c in B.load_seed()["candidates"]}
    n = SEED1_N
    for x in bs:
        assert x["rule_sha256"] == B.RULE_SHA256 and x["grammar_sha256"] == G.grammar_sha256("bg1")
        assert x["n_candidates"] == 400 == len(x["candidates"]) == len({c["key"] for c in x["candidates"]})
        keys = [c["key"] for c in x["candidates"]]
        assert not (set(keys) & seen)                                  # never a key drawn in an earlier batch
        # each batch is the bg1 draw of its id given every earlier batch (deterministic, never re-drawn)
        assert keys == [c.key for c in G.draw_batch(x["batch"], seen, version="bg1")], x["batch"]
        seen |= set(keys)
        assert x["n_before"] == n and x["n_used_after"] == n + 400 + len(x["final_looks"])
        n = x["n_used_after"]
        assert x["counts"]["candidates"] == 400 and x["counts"]["final_looks"] == len(x["final_looks"])
    assert n == sd["n_used_after"] == SEED_N == 4979
    assert [p["id"] for p in sd["promoted"]] == [PROVEN_SEEDED]
    p = sd["promoted"][0]
    assert p["batch"] == "0003" and PROVEN_SEEDED in bs[1]["proven"] and p["dsr"] >= 0.95
    assert p["frozen_hash"] == bs[1]["frozen_hash"] and p["reference"]["daily"] and p["universe_names"]
    assert p["cand"]["agent"] == "intraday" and p["cand"]["mtype"] == "HIGH_VOL"


def test_seed_import_idempotent():
    b = new_builder("seed_idem")
    b.ensure_genesis()
    b.ensure_genesis()
    b.ensure_seed()
    kinds = [r["kind"] for r in b.registry.records()]
    assert kinds == SEED_KINDS, kinds
    assert b.registry.verify()["ok"]
    st = b.state()
    assert sorted(st["batches"]) == ["0001", "0002", "0003", "0004", "0005", "0006"]
    assert all(st["batches"][x]["seeded"] for x in st["batches"]) and st["seed"]["batch"] == "0001"
    assert sorted(st["seeds"]) == sorted(st["batches"])
    assert st["evaluated"] == SEED_EVAL and st["final_looks"] == SEED_FINALS
    assert st["n_used"] == SEED_N and b.n_base(st) == V3_N
    assert st["batches"]["0004"]["n_before"] == st["results"]["0003"]["n_used"]
    assert st["results"]["0003"]["proven"] == [PROVEN_SEEDED]
    # a fresh object on the same registry imports nothing again
    B.Builder(b.root).ensure_genesis()
    B.Builder(b.root).ensure_seed()
    assert [r["kind"] for r in b.registry.records()] == SEED_KINDS
    st_api = B.api_status(b.root)
    assert st_api["n_used"] == V3_N and {r["status"] for r in st_api["batches"]} == {"seeded"}
    assert len(st_api["batches"]) == 6 and st_api["seed"]["imported"] is True and len(st_api["seeds"]) == 6
    assert st_api["promoted"] == 1 and st_api["promoted_unregistered"] == 1
    assert B.api_batch("0001", b.root)["candidates"] == []          # the seed carries keys, not the sandbox's rows
    a3 = B.api_batch("0003", b.root)
    assert a3["status"] == "seeded" and a3["seed"]["proven"] == [PROVEN_SEEDED]
    assert a3["seed"]["file"] == B.SEED2_FILE.name and a3["cell_universes"]
    # before the registry exists the API already shows N after every seed
    assert B.api_status(os.path.join(_TMP, "seed_idem_none"))["n_used"] == V3_N


def test_seeded_promotion_registered_with_forward_family():
    b = new_builder("seed_promo")
    b.ensure_genesis()
    st = b.state()
    p = st["promoted"][0]
    assert p["id"] == PROVEN_SEEDED and p["seeded"] and not p["forward_registered"]
    assert p["batch"] == "0003" and p["frozen_hash"] == st["batches"]["0003"]["frozen_hash"]
    cat = (b.root / "catalog" / "builder_gen.py").read_text()
    assert PROVEN_SEEDED in cat                                        # the generated catalogue lists it
    assert b.reconcile_forward() == [PROVEN_SEEDED]
    assert b.reconcile_forward() == []                                # idempotent
    st = b.state()
    assert st["promoted"][0]["forward_registered"]
    import builder_forward
    fw = builder_forward.BuilderForward(b.root / "forward").state()["strategies"]
    assert PROVEN_SEEDED in fw
    assert B.api_status(b.root)["promoted_unregistered"] == 0
    # no second promotion on a later import attempt
    b.ensure_seed()
    assert sum(1 for r in b.registry.records() if r["kind"] == "promoted") == 1


def test_seed_tampered_refused():
    tmp = Path(_TMP) / "seed_tampered.json"
    txt = B.SEED_FILE.read_text().replace('"n_used_after": 2970', '"n_used_after": 2000')
    tmp.write_text(txt)
    try:
        B.load_seed(tmp)
        raise AssertionError("an edited seed must be refused")
    except B.SeedChanged:
        pass
    b = new_builder("seed_tampered")
    with patch.object(B, "SEED_FILE", tmp):
        try:
            b.ensure_genesis()
            raise AssertionError("a registry must not start on an edited seed")
        except B.SeedChanged:
            pass
        assert [r["kind"] for r in b.registry.records()] == ["genesis"]       # no seed record written
        with patch.object(settings, "builder_enabled", True):
            from datetime import datetime
            s = B.weekly_job(now=datetime(2026, 11, 21, 6, 0), root=b.root, runner=lambda r, x: {},
                             snapshot_fn=lambda: {"source": "test", "end": 1})
        assert s["status"] == "seed_changed", s
        assert not B.Builder(b.root).state()["batches"]


def test_seed2_tampered_refused():
    tmp = Path(_TMP) / "seed2_tampered.json"
    txt = B.SEED2_FILE.read_text()
    assert '"n_used_after": 4979' in txt
    tmp.write_text(txt.replace('"n_used_after": 4979', '"n_used_after": 3000'))
    try:
        B.load_seed(tmp, expect=B.SEED2_SHA256)
        raise AssertionError("an edited second seed must be refused")
    except B.SeedChanged:
        pass
    b = new_builder("seed2_tampered")
    with patch.object(B, "SEED2_FILE", tmp):
        try:
            b.ensure_genesis()
            raise AssertionError("a registry must not import an edited seed")
        except B.SeedChanged:
            pass
        # every file is verified before anything is written: not even the valid seed 0001 is imported
        assert [r["kind"] for r in b.registry.records()] == ["genesis"]
        with patch.object(settings, "builder_enabled", True):
            from datetime import datetime
            s = B.weekly_job(now=datetime(2026, 11, 21, 6, 0), root=b.root, runner=lambda r, x: {},
                             snapshot_fn=lambda: {"source": "test", "end": 1})
        assert s["status"] == "seed_changed", s
        assert not B.Builder(b.root).state()["batches"]


def test_seed_counts_in_n_and_keys_never_redrawn():
    b = new_builder("seed_n")
    rec = b.freeze({"source": "test", "end": 20261109})
    assert rec["batch"] == FIRST and rec["n_before"] == V3_N
    seeded = {c["key"] for c in B.load_seed()["candidates"]}
    for x in B.seed_batches(B.load_seed(B.SEED2_FILE, expect=B.SEED2_SHA256)):
        seeded |= {c["key"] for c in x["candidates"]}
    assert len(seeded) == SEED_EVAL and seeded <= b.drawn_keys()
    doc = json.loads(b.candidates_path(FIRST).read_text())
    assert not ({c["key"] for c in doc["candidates"]} & seeded)
    assert len(doc["candidates"]) == BATCH
    assert B.Builder(b.root).next_batch_id() == SECOND


def _fake_source_registry(b, upto: int):
    """A registry that IS the sandbox: its batches 0001..upto carry the seeds' frozen hashes (+ the promotion)."""
    b.registry.append("genesis", {"rule_version": b.rule["version"], "rule_sha256": b.rule["_sha256"],
                                  "grammar_version": G.GRAMMAR_VERSION, "grammar_sha256": G.grammar_sha256(),
                                  "lab_trials_count": 2552})
    sds = [B.load_seed()] + B.seed_batches(B.load_seed(B.SEED2_FILE, expect=B.SEED2_SHA256))
    for sd in sds[:upto]:
        b.registry.append("batch_frozen", {"batch": sd["batch"], "candidates_sha256": sd["candidates_sha256"],
                                           "n_candidates": 400, "cells": {}, "generator": {}, "rule_sha256": "x",
                                           "snapshot_sha256": sd["snapshot_sha256"],
                                           "snapshot_end": sd["snapshot_end"], "source": "lab", "n_before": 2568})
    real = B.Builder.state(b)
    for sd in sds[:upto]:
        real["batches"][sd["batch"]]["frozen_hash"] = sd["frozen_hash"]
    if upto >= 3:
        real["promoted"] = [{"id": PROVEN_SEEDED}]
    return real


def test_seed_skipped_in_its_source_registry():
    # a registry whose batches 0001-0006 ARE the seeds' batches (the sandbox) imports nothing
    b = new_builder("seed_source")
    real = _fake_source_registry(b, 6)
    with patch.object(b, "state") as fake:
        fake.return_value = real
        assert b.ensure_seed() is None
    kinds = [r["kind"] for r in b.registry.records()]
    assert "seed" not in kinds and "promoted" not in kinds
    # the real sandbox registry (when the lab scratch is present): a copy imports nothing and continues at 0007
    src = Path("/tmp/claude-0/-home-user-victor-/10a63b67-92f5-5498-8eb5-0d5b292e5470/scratchpad/builder/root"
               "/registry.jsonl")
    if src.exists():
        root = Path(_TMP) / "seed_source_real"
        shutil.rmtree(root, ignore_errors=True)
        root.mkdir(parents=True)
        shutil.copy(src, root / "registry.jsonl")
        sb = B.Builder(root, B.load_rule(B.RULE_FILE, expect=B.RULE_SHA256))
        n0 = len(sb.registry.records())
        assert sb.ensure_seed() is None and len(sb.registry.records()) == n0
        assert sb.next_batch_id() == FIRST and sb.n_base() == SEED_N


def test_seed_only_0001_source_imports_the_rest():
    # a registry that holds only seed 0001's batch (as the sandbox did on 2026-11-15) imports 0002-0006 under
    # their own ids and the promotion
    b = new_builder("seed_source_0001")
    real = _fake_source_registry(b, 1)
    with patch.object(b, "state", side_effect=lambda: _merge(real, B.Builder.state(b))):
        b.ensure_seed()
    kinds = [r["kind"] for r in b.registry.records()]
    assert kinds == ["genesis", "batch_frozen"] + ["seed"] * 5 + ["promoted"], kinds
    st = B.Builder.state(b)
    assert sorted(st["seeds"]) == ["0002", "0003", "0004", "0005", "0006"]
    assert st["promoted"][0]["batch"] == "0003"


def _merge(fake: dict, live: dict) -> dict:
    """The live state with batch 0001's frozen hash set to the seed's (the source registry's batch 0001)."""
    live["batches"]["0001"]["frozen_hash"] = fake["batches"]["0001"]["frozen_hash"]
    return live


# ══════════════════════════════════════════════════════════════════════════
# regressions (PR #26 review): resume on frozen inputs, terminal failure, own forward schedule, registration retry
# ══════════════════════════════════════════════════════════════════════════
SAT = None


def _sat():
    from datetime import datetime
    return datetime(2026, 11, 21, 6, 0)


def _nse_window_keys(bd, upto) -> list:
    import builder_data as BD
    from datetime import date, timedelta
    keys = [f"deals:{kind}:{tag}" for _s, _e, tag in bd.quarters(BD.NSE_START, upto) for kind in ("bulk", "block")]
    keys += [f"ca:{tag}" for _s, _e, tag in bd.quarters(BD.NSE_START, upto + timedelta(days=92))]
    keys += [f"mcwb:{tag}" for _s, _e, tag in bd.months(BD.NSE_START, upto)]
    keys += [f"ev:{feed}:{tag}" for feed in BD.FEEDS for _s, e, tag in bd.months(BD.EVENTS_FROM, upto)
             if feed != "ifr" or e >= date(2025, 4, 1)]
    return keys


def _mark_nse_complete(d: str) -> None:
    """Fixture: the data layer's state file as it is once its NSE archive backfill (2012 ->) is complete (every
    calendar day final, every feed window fetched). The synthetic tree itself has no state file."""
    import builder_data as BD
    from datetime import date, timedelta
    bd = BD.Builder(d)
    st = bd.state()
    upto = date.today() + timedelta(days=2)
    k = BD.NSE_START
    while k <= upto:
        st["days"][str(BD.ymd(k))] = {"cash": "no_session"}
        k += timedelta(days=1)
    for key in _nse_window_keys(bd, upto):
        st["windows"][key] = {"status": "ok", "at": 99991231}
    bd.save(st)


def _data_copy(name: str, nse_complete: bool = True) -> str:
    d = os.path.join(_TMP, name)
    shutil.rmtree(d, ignore_errors=True)
    shutil.copytree(syn_root(), d)
    if nse_complete:
        _mark_nse_complete(d)
    return d


def _refresh_data(d: str) -> None:
    """What the data layer does between two runs: one more ban row (an end-of-day file changes)."""
    p = os.path.join(d, "nse", "ban.csv.gz")
    with gzip.open(p, "rt") as fh:
        txt = fh.read()
    with gzip.open(p, "wt") as fh:
        fh.write(txt + "2026-11-10,SYN00\n")


class _Crash(RuntimeError):
    pass


def test_regression_resume_uses_frozen_inputs_after_data_refresh():
    """P1: an evaluation that died must resume on the inputs frozen with the batch, even after the data layer
    refreshed its files (before the fix the retry was refused for ever: NotFrozen on the changed snapshot)."""
    d = _data_copy("data_resume")
    root = os.path.join(_TMP, "resume")
    shutil.rmtree(root, ignore_errors=True)

    def crash(r, bid):
        raise B.RunFailed("time limit 2s exceeded (resumable: finished units are kept)")
    with patch.dict(os.environ, {"BUILDER_DATA_DIR": d}), patch.object(settings, "builder_enabled", True), \
            patch.object(settings, "builder_jobs", 1):
        s1 = B.weekly_job(now=_sat(), root=root, source="server", runner=crash)
        assert s1["status"] == "error" and s1["batch"] == FIRST, s1
        _refresh_data(d)
        s2 = B.weekly_job(now=_sat(), root=root, source="server")
    assert s2["status"] == "complete" and s2["batch"] == FIRST, s2
    st = B.Builder(root).state()
    assert FIRST in st["results"] and st["evaluated"] == SEED_EVAL + BATCH


def test_regression_terminal_failure_unblocks_queue():
    """P1: a batch that keeps failing is recorded `failed` after the rule's attempts; its candidates stay counted in N
    and in the never-redraw set, and the next run freezes a new batch (before the fix: blocked for ever)."""
    root = os.path.join(_TMP, "terminal")
    shutil.rmtree(root, ignore_errors=True)

    def crash(r, bid):
        raise B.RunFailed("engine exit -9: killed")
    snap = lambda: {"source": "test", "end": 20261109}
    with patch.object(settings, "builder_enabled", True):
        seen = [B.weekly_job(now=_sat(), root=root, runner=crash, snapshot_fn=snap) for _ in range(4)]
    b = B.Builder(root)
    st = b.state()
    assert seen[0]["batch"] == FIRST
    assert any(x.get("status") == "failed" and x.get("batch") == FIRST for x in seen), seen
    assert st["results"][FIRST].get("failed") is True
    assert SECOND in st["batches"], list(st["batches"])
    keys2 = {c["key"] for c in json.loads(b.candidates_path(FIRST).read_text())["candidates"]}
    assert keys2 <= b.drawn_keys(st)
    keys3 = {c["key"] for c in json.loads(b.candidates_path(SECOND).read_text())["candidates"]}
    assert not (keys2 & keys3)
    assert st["evaluated"] >= SEED_EVAL + BATCH and b.n_base(st) >= SEED_N + BATCH


def test_regression_unusable_inputs_of_a_just_frozen_batch_never_raise_keyerror():
    """P1 (production 15 Dec 2026, batch 0356): the FIRST evaluation of a batch frozen by the same weekly_job call
    fails with BundleCorrupt / NotFrozen -> the unrecoverable check compares the live data with the batch's freeze.
    Before the fix it read the registry state taken before the freeze: KeyError '<batch>', the night stopped with
    status error and the attempt was still counted. Now: data unchanged -> an ordinary failed attempt (retried);
    data changed -> the batch is failed at once and the queue moves on."""
    for changed in (False, True):
        root = os.path.join(_TMP, f"justfrozen_{changed}")
        shutil.rmtree(root, ignore_errors=True)
        ends = iter(range(20261109, 20261200))
        snap = (lambda: {"source": "test", "end": next(ends)}) if changed else \
            (lambda: {"source": "test", "end": 20261109})

        def corrupt(r, bid):
            raise B.RunFailed("builder_run exit 1: BundleCorrupt: frozen inputs changed")
        with patch.object(settings, "builder_enabled", True):
            s = B.weekly_job(now=_sat(), root=root, runner=corrupt, snapshot_fn=snap)
        assert "KeyError" not in str(s.get("error")), s
        st = B.Builder(root).state()
        assert s["batch"] == FIRST and st["attempts"].get(FIRST) == 1, (s, st["attempts"])
        if changed:
            assert s["status"] == "failed" and st["results"][FIRST].get("failed") is True, s
        else:
            assert s["status"] == "error" and "BundleCorrupt" in s["error"], s
            assert FIRST not in st["results"]


def test_regression_lost_inputs_and_changed_data_fail_terminally():
    """P1: frozen inputs lost (ephemeral disk wiped) AND the live data changed -> the batch is failed at once (it can
    never be evaluated on its frozen inputs again), counted, and the queue moves on."""
    d = _data_copy("data_lost")
    root = os.path.join(_TMP, "lost")
    shutil.rmtree(root, ignore_errors=True)

    def crash(r, bid):
        raise B.RunFailed("crash")
    with patch.dict(os.environ, {"BUILDER_DATA_DIR": d}), patch.object(settings, "builder_enabled", True):
        B.weekly_job(now=_sat(), root=root, source="server", runner=crash)
        for p in Path(root).glob("inputs/*"):
            shutil.rmtree(p, ignore_errors=True)
        _refresh_data(d)
        s = B.weekly_job(now=_sat(), root=root, source="server", runner=crash)
    assert s.get("status") == "failed" and s.get("batch") == FIRST, s
    st = B.Builder(root).state()
    assert st["results"][FIRST]["failed"] and st["evaluated"] == SEED_EVAL + BATCH


def test_regression_builder_forward_scheduled_without_forward_lab():
    """P2: with BUILDER_ENABLED and FORWARD_LAB_ENABLED off, the builder/v1 family still gets its own job."""
    from unittest.mock import MagicMock
    import asyncio
    import platform_scheduler as PS
    with patch.object(settings, "builder_enabled", True), patch.object(settings, "forward_lab_enabled", False):
        ps = PS.PlatformScheduler()
        ps._sched = MagicMock()
        ps.start()
        ids = [c.kwargs.get("id") for c in ps._sched.add_job.call_args_list]
        assert "forward_lab" not in ids and "builder_forward" in ids, ids
        job = [c for c in ps._sched.add_job.call_args_list if c.kwargs.get("id") == "builder_forward"][0]
        fn = job.args[0]
        with patch.object(BF, "run_pending", return_value={"status": "complete"}) as rp:
            asyncio.run(fn())
        assert rp.called
    with patch.object(settings, "builder_enabled", False):
        ps = PS.PlatformScheduler()
        ps._sched = MagicMock()
        ps.start()
        assert "builder_forward" not in [c.kwargs.get("id") for c in ps._sched.add_job.call_args_list]


def test_forward_plan_missing_is_logged_and_retried():
    """18 Dec 2026: the 07:05 forward run left no plan of the day (nothing logged) and bld_promoted's swing / minute rules
    traded nothing. Now: the run's result is logged (an ERROR for a failed family), missing_plans names a family whose
    plan file is absent, and the 08:00 / 08:35 retry runs the job again only then."""
    from unittest.mock import MagicMock
    import asyncio
    import platform_scheduler as PS
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        for d in ("forward", B.WATCH_DIR, B.BENCH_DIR):
            (root / d / "work").mkdir(parents=True)
            (root / d / "registry.jsonl").write_text("")
        assert BF.missing_plans(root, 20261218) == ["forward", B.WATCH_DIR, B.BENCH_DIR]
        (root / "forward" / "work" / "forward_20261218.json.gz").write_bytes(b"x")
        (root / B.BENCH_DIR / "registry.jsonl").unlink()            # no strategy registered: nothing to miss
        assert BF.missing_plans(root, 20261218) == [B.WATCH_DIR]
    line, bad = BF.summary({"status": "error", "error": "Killed", "watchlist": {"status": "complete", "processed": [1]},
                            "bench": {"skipped": "no builder strategy registered"}})
    assert bad and "promoted error: Killed" in line and "watchlist complete" in line and "bench skipped" in line, line
    assert BF.summary({"status": "complete", "processed": []})[1] is False
    with patch.object(settings, "builder_enabled", True):
        ps = PS.PlatformScheduler()
        ps._sched = MagicMock()
        ps.start()
        job = [c for c in ps._sched.add_job.call_args_list if c.kwargs.get("id") == "builder_forward_retry"][0]
        assert job.kwargs["hour"] == 8 and job.kwargs["minute"] == "0,35"
        retry = job.args[0]
        with patch.object(B, "enabled", return_value=True), patch.object(BF, "missing_plans", return_value=[]), \
                patch.object(BF, "run_pending", return_value={"status": "complete"}) as rp:
            asyncio.run(retry())
        assert not rp.called, "every plan present: no second run"
        with patch.object(B, "enabled", return_value=True), patch.object(BF, "missing_plans", return_value=["forward"]), \
                patch.object(BF, "run_pending", return_value={"status": "complete"}) as rp:
            asyncio.run(retry())
        assert rp.called, "a missing plan: the forward job runs again"


def test_forward_run_process_gets_its_own_memory_limit():
    """19 Dec 2026: the bench family's forward run died with MemoryError in the ATR under builder_run's default
    3,584 MB; the forward process now takes BUILDER_FORWARD_MEM_MB (6,144) and the single-threaded PROCESS_ENV."""
    import subprocess
    assert settings.builder_forward_mem_mb == 6144 and BF.forward_mem_mb() == 6144
    seen = {}

    class P:
        returncode, stderr = 1, "MemoryError: Unable to allocate"

    class FakeReg:
        def verify(self):
            return {"ok": True}

    class FakeBF:
        def __init__(self, root):
            self.registry = FakeReg()

        def state(self):
            return {"strategies": {"x": {"registered_on": 20261201}}, "runs": []}

    def fake_run(cmd, **kw):
        seen["cmd"], seen["env"] = cmd, kw["env"]
        return P()
    real, old = subprocess.run, settings.builder_forward_mem_mb
    with tempfile.TemporaryDirectory() as td, patch.object(BF, "BuilderForward", FakeBF):
        fam = Path(td) / B.BENCH_DIR
        fam.mkdir()
        (fam / "registry.jsonl").write_text("")
        subprocess.run = fake_run
        try:
            settings.builder_forward_mem_mb = 5000
            out = BF._run_pending(fam, None, None, 20261219, bench=True)
        finally:
            subprocess.run, settings.builder_forward_mem_mb = real, old
    assert out["status"] == "error" and "MemoryError" in out["error"]
    assert seen["cmd"][seen["cmd"].index("--mem-mb") + 1] == "5000"
    assert all(seen["env"][k] == v for k, v in B.PROCESS_ENV.items())


def test_regression_forward_registration_retried():
    """P2: a promotion whose forward registration failed is persisted as unregistered and registered on the next run
    (weekly or the daily forward step); idempotent."""
    with patch.object(settings, "builder_enabled", True):
        b = new_builder("regretry")
        rec = b.freeze({"source": "test", "end": 20261109}, per_cell=1)
        s = _fake_proven_summary(b, rec["batch"])
        pid = s["proven"][0]
        with patch.object(BF.BuilderForward, "register", side_effect=OSError("volume full")):
            b.ingest(rec["batch"], s)
        st = b.state()
        assert [p["id"] for p in st["promoted"]] == [PROVEN_SEEDED, pid]      # (the seeded one comes first)
        fw = BF.BuilderForward(b.root / "forward")
        assert pid not in fw.state()["strategies"]
        # the next daily forward step reconciles it
        BF.run_pending(b.root / "forward", runner=lambda r, dr, day: {"day": day, "calendar": [], "trades": {}},
                       today=20261120)
        assert {pid, PROVEN_SEEDED} <= set(BF.BuilderForward(b.root / "forward").state()["strategies"])
        assert all(p.get("forward_registered") is True for p in B.Builder(b.root).state()["promoted"])

        def n_regs():
            return len([r for r in BF.BuilderForward(b.root / "forward").registry.records() if r["kind"] == "register"])
        n0 = n_regs()
        assert 1 <= n0 <= 2                                       # the failed one + the seeded one, each once
        BF.run_pending(b.root / "forward", runner=lambda r, dr, day: {"day": day, "calendar": [], "trades": {}},
                       today=20261120)
        assert n_regs() == n0                                     # idempotent


def _watch_summary(b, bid):
    """Row 0 proven (DSR 0.97); row 1 a watchlist near miss (FINAL confirmed, DSR 0.85, every other gate passed);
    row 2 DSR 0.85 but the placebo failed; row 3 every gate but DSR 0.70 < 0.80; row 4 not past discovery."""
    s = _fake_proven_summary(b, bid)
    gates_ok = {"validation": True, "final": True, "dsr": False, "placebo": True, "shuffle": True, "planted": True}
    for k, (dsr, gates) in {1: (0.85, gates_ok), 2: (0.85, {**gates_ok, "placebo": False}),
                            3: (0.70, gates_ok)}.items():
        s["rows"][k]["stage"] = "final_confirmed"
        s["rows"][k]["proof"] = {"dsr": {"dsr": dsr}, "gates": dict(gates), "proven": False,
                                 "reference_daily": [50.0, -20.0, 0.0, 30.0] * 30}
    return s


def test_watchlist_forward_tests_near_misses_and_never_trades():
    """DSR >= 0.80 watchlist: only FINAL-confirmed rows with every other proof gate passed; its own forward family;
    never promoted, never in the catalogue or the live agent's rules; back-filled once from stored results."""
    from agents import builder_promoted as BP
    assert B.WATCH_DSR_MIN == 0.80
    with patch.object(settings, "builder_enabled", True):
        b = new_builder("watch")
        rec = b.freeze({"source": "test", "end": 20261109}, per_cell=1)
        s = _watch_summary(b, rec["batch"])
        ids = [r["id"] for r in s["rows"]]
        assert [B.watch_qualifies(r) for r in s["rows"][:5]] == [False, True, False, False, False]
        out = b.ingest(rec["batch"], s)
        st = b.state()
        assert [w["id"] for w in out["watchlist"]] == [ids[1]]
        assert [w["id"] for w in st["watchlist"]] == [ids[1]] and st["watchlist"][0]["forward_registered"]
        assert st["watchlist"][0]["trades"] is False and abs(st["watchlist"][0]["dsr"] - 0.85) < 1e-12
        assert [p["id"] for p in st["promoted"]] == [PROVEN_SEEDED, ids[0]]           # promotion unchanged
        assert st["watch_scanned"][rec["batch"]] == [ids[1]]
        # own forward family; the promoted family (and its Bonferroni count) never sees it
        assert list(BF.BuilderForward(b.root / B.WATCH_DIR).state()["strategies"]) == [ids[1]]
        assert ids[1] not in BF.BuilderForward(b.root / "forward").state()["strategies"]
        assert ids[1] not in (b.root / "catalog" / "builder_gen.py").read_text()
        try:
            b.watch(rec["batch"], ids[2], s)
            raise AssertionError("a row that failed another gate must never be watched")
        except ValueError:
            pass
        assert b.watch(rec["batch"], ids[1], s).get("already") is True
        assert b.watch(rec["batch"], ids[0], s).get("already") is True              # promoted: not watched too
        # the live agent reads only `promoted`
        with patch.object(B, "default_root", return_value=b.root):
            assert ids[1] not in {r["id"] for r in BP.promoted_rules()}
        # the daily forward step runs the watch family too, idempotently
        runner = lambda r, dr, day: {"day": day, "calendar": [], "trades": {}}       # noqa: E731
        res = BF.run_pending(b.root / "forward", runner=runner, today=20261120)
        assert "watchlist" in res and res["watchlist"].get("status") != "error"
        n0 = len(b.registry.records())
        BF.run_pending(b.root / "forward", runner=runner, today=20261120)
        assert len(B.Builder(b.root).registry.records()) == n0
        api = B.api_status(b.root)["watchlist"]
        assert api["count"] == 1 and api["trades"] is False and api["dsr_min"] == 0.80
        assert api["strategies"][0]["id"] == ids[1] and api["strategies"][0]["forward"]["status"] == "watching"
        lb = B.api_status(b.root)["leaderboard"]
        assert [r["id"] for r in lb["rows"] if r["tier"] == "watchlist"] == [ids[1]]
        w = next(r for r in lb["rows"] if r["tier"] == "watchlist")
        assert w["trades_live"] is False and w["capital_rs"] > 0 and w["forward"]["status"] == "watching"
        assert [r["rank"] for r in lb["rows"]] == list(range(1, len(lb["rows"]) + 1))

        # back-fill: a batch ingested while the watchlist step failed is scanned once from its stored result
        b2 = new_builder("watchfill")
        rec2 = b2.freeze({"source": "test", "end": 20261109}, per_cell=1)
        s2 = _watch_summary(b2, rec2["batch"])
        with patch.object(B.Builder, "_watch_batch", side_effect=OSError("boom")):
            out2 = b2.ingest(rec2["batch"], s2)
        assert "watchlist_error" in out2 and not b2.state()["watchlist"]
        assert b2.reconcile_watchlist() == [s2["rows"][1]["id"]]
        assert [w["id"] for w in b2.state()["watchlist"]] == [s2["rows"][1]["id"]]
        n1 = len(b2.registry.records())
        assert b2.reconcile_watchlist() == [] and len(b2.registry.records()) == n1


def _bench_summary(b, bid):
    """Row 0 proven; rows 1..8 passed VALIDATION (final_rejected) with rising daily Sharpe; row 9 failed VALIDATION."""
    s = _fake_proven_summary(b, bid)
    for k in range(1, 10):
        s["rows"][k]["stage"] = "final_rejected" if k < 9 else "validation_failed"
        s["rows"][k]["validation"] = {"passed": k < 9, "screen": {}, "series": {
            "trades": 40, "net": 1000.0 * k, "pf": 1.2, "n_days": 250, "sr_daily": 0.02 * k, "skew_daily": 0.0,
            "kurt_daily": 3.0}}
    s["validation_tested"] = 9
    return s


def test_bench_records_validation_passers_and_forward_tests_the_top_per_agent():
    """BENCH: every VALIDATION passer that was not proven is recorded once per batch, scored by its validation DSR;
    the top BENCH_PER_AGENT per agent (never promoted / watchlist ones) get their own forward family; a better one
    pushes a weaker one out of the top; never promoted, never in the catalogue."""
    from agents import builder_promoted as BP
    assert B.BENCH_PER_AGENT == 10 and B.BENCH_DIR == "forward_bench"
    with patch.object(settings, "builder_enabled", True):
        b = new_builder("bench")
        rec = b.freeze({"source": "test", "end": 20261109}, per_cell=1)
        s = _bench_summary(b, rec["batch"])
        ids = [r["id"] for r in s["rows"]]
        assert [B.bench_qualifies(r) for r in s["rows"][:10]] == [False] + [True] * 8 + [False]
        out = b.ingest(rec["batch"], s)
        st = b.state()
        assert sorted(out["bench"]) == sorted(ids[1:9])
        assert sorted(w["id"] for w in st["bench"]) == sorted(ids[1:9]) and st["bench_scanned"][rec["batch"]]
        sc = {w["id"]: w["score"] for w in st["bench"]}
        assert all(sc[ids[k]] is not None for k in range(1, 9))
        assert sc[ids[8]] > sc[ids[1]]                                   # higher validation Sharpe, higher DSR
        assert [p["id"] for p in st["promoted"]] == [PROVEN_SEEDED, ids[0]]           # promotion unchanged
        # top 2 per agent
        with patch.object(B, "BENCH_PER_AGENT", 2):
            top = B.bench_top(st["bench"], per_agent=2)
            by = {}
            for w in top:
                by.setdefault(w["agent"], []).append(w["id"])
            assert all(len(v) <= 2 for v in by.values())
            for agent, got in by.items():
                pool = sorted((w for w in st["bench"] if w["agent"] == agent), key=lambda w: -w["score"])
                assert got == [w["id"] for w in pool[:2]]
            done = b.reconcile_bench()
        assert sorted(done) == sorted(w["id"] for w in top)
        fw = BF.BuilderForward(b.root / B.BENCH_DIR).state()["strategies"]
        assert sorted(fw) == sorted(done)
        assert not set(done) & set(BF.BuilderForward(b.root / "forward").state()["strategies"])
        assert not any(i in (b.root / "catalog" / "builder_gen.py").read_text() for i in done)
        n0 = len(b.registry.records())
        with patch.object(B, "BENCH_PER_AGENT", 2):
            assert b.reconcile_bench() == [] and len(b.registry.records()) == n0          # idempotent
        # the forward step runs the bench family too, without touching the others
        runner = lambda r, dr, day: {"day": day, "calendar": [], "trades": {}}       # noqa: E731
        res = BF.run_pending(b.root / "forward", runner=runner, today=20261120)
        assert "bench" in res and res["bench"].get("status") != "error"
        api = B.api_status(b.root)["bench"]
        assert api["recorded"] == 8 and api["per_agent"] == 10 and all(t["forward_registered"] for t in api["top"])
        # BUILDER_BENCH_PER_AGENT (owner's request 15 Dec 2026): the registered top follows the setting, 0 = the constant
        assert B.bench_per_agent() == B.BENCH_PER_AGENT == 10
        with patch.object(settings, "builder_bench_per_agent", 3):
            assert B.bench_per_agent() == 3 and B.api_status(b.root)["bench"]["per_agent"] == 3
            by3 = {}
            for w in B.bench_top(st["bench"]):
                by3.setdefault(w["agent"], []).append(w["id"])
            assert by3 and all(len(v) <= 3 for v in by3.values())
            assert sorted(sum(by3.values(), [])) == sorted(w["id"] for w in B.bench_top(st["bench"], per_agent=3))
        with patch.object(settings, "builder_bench_per_agent", 0):
            assert B.bench_per_agent() == 10
        # BUILDER_BENCH_PER_CELL (owner's request 16 Dec 2026: trades in every market type): the per-agent top plus
        # the best N of every (agent, market type); 0 (default) = the per-agent top alone
        assert B.bench_per_cell() == 0
        syn = [{"id": f"x{a}{m}{k}", "agent": a, "mtype": m, "score": (0.9 if m == "FALLING" else 0.1) - k / 100}
               for a in ("intraday", "scalping") for m in ("FALLING", "RISING", "HIGH_VOL") for k in range(4)]
        assert {w["mtype"] for w in B.bench_top(syn, per_agent=3)} == {"FALLING"}, "the gap this closes"
        with patch.object(settings, "builder_bench_per_cell", 2):
            assert B.bench_per_cell() == 2
            top = B.bench_top(syn, per_agent=3)
            for a in ("intraday", "scalping"):
                got = [w["id"] for w in top if w["agent"] == a]
                assert got == [f"x{a}FALLING{k}" for k in range(3)] + [f"x{a}HIGH_VOL0", f"x{a}HIGH_VOL1",
                                                                         f"x{a}RISING0", f"x{a}RISING1"], got
            assert len({w["id"] for w in top}) == len(top), "no record twice"
            assert [w["id"] for w in B.bench_top(syn, exclude={"xintradayRISING0"}, per_agent=3)
                    if w["agent"] == "intraday" and w["mtype"] == "RISING"] == ["xintradayRISING1", "xintradayRISING2"]
        assert B.bench_top(syn, per_agent=3, per_cell=0) == B.bench_top(syn, per_agent=3)
        # the live agent: off by default; on, it trades the registered top ones it supports, tier "bench"
        with patch.object(B, "default_root", return_value=b.root):
            assert all(r["tier"] != "bench" for r in BP.all_rules())
            with patch.object(settings, "validated_builder_bench_enabled", True):
                bench = [r for r in BP.all_rules() if r["tier"] == "bench"]
                fw2 = BF.BuilderForward(b.root / B.BENCH_DIR).state()["strategies"]   # the run registered the top 10
                assert set(fw) <= set(fw2) and len(fw2) == 8
                assert {r["id"] for r in bench} <= set(fw2)
                for r in bench:
                    assert BP.supported(G.Candidate.from_json(r["cand"]))[0]


# ══════════════════════════════════════════════════════════════════════════
# builder/v2: the stock UNIVERSE as a grammar dimension (bg2), N continuity, wider universe in promotion / forward
# ══════════════════════════════════════════════════════════════════════════
def uni_root() -> str:
    """A synthetic tree with a NIFTY200 extension: base SYN00-02, added SYN03-07; SYN03 has complete minute data,
    SYN04-07 start in 2025 (incomplete). Four of eight names without bars would make every earlier session 'special'
    if the special-session rule looked at all names."""
    if "uroot" not in _SYN:
        root = os.path.join(_TMP, "data_uni")
        late = {f"SYN0{k}": 20250602 for k in range(4, 8)}
        SP.make_synthetic_tree(root, start=20230102, end=20261109, n_stocks=8, seed=7, n_extra=5, late=late)
        _SYN["uroot"] = root
    return _SYN["uroot"]


def uni_engine():
    if "uE" not in _SYN:
        E = BE.Engine(SP.ServerSource(uni_root()))
        E.cache_dir = os.path.join(_TMP, "cache")
        _SYN["uE"] = E
    return _SYN["uE"]


def _all_seed_keys() -> set:
    """Every key of the six sandbox seed batches (0001-0006)."""
    keys = {c["key"] for c in B.load_seed()["candidates"]}
    for x in B.seed_batches(B.load_seed(B.SEED2_FILE, expect=B.SEED2_SHA256)):
        keys |= {c["key"] for c in x["candidates"]}
    return keys


def _v1_drawn() -> set:
    """Every bg1 key a server registry holds after the seed and one v1 batch (0002)."""
    seed = {c["key"] for c in B.load_seed()["candidates"]}
    return seed | {c.key for c in G.draw_batch("0002", seed, version="bg1")}


def test_bg2_never_redraws_a_v1_key():
    drawn = _v1_drawn()
    v1 = set(drawn)
    for bid in ("0003", "0004", "0005"):
        b = G.draw_batch(bid, drawn, version="bg2")
        assert len(b) == 400 and all(c.version == "bg2" and c.universe for c in b)
        cells = {}
        for c in b:
            cells[c.cell] = cells.get(c.cell, 0) + 1
            assert c.key not in drawn, "a key of an earlier batch was drawn again"
            assert c.v1_key is None or c.v1_key not in v1, "the bg1 twin of a v1-drawn sentence was drawn again"
            assert c.key not in v1 and not c.key.startswith('["bg1"')
        assert set(cells.values()) == {20} and len(cells) == 20
        drawn |= {c.key for c in b}
    # bg1 keys are unchanged byte for byte (seed rows), a bg1 candidate's JSON carries no universe
    sd = B.load_seed()
    c1 = G.draw_batch("0001", set(), version="bg1")
    assert [c.key for c in c1] == [r["key"] for r in sd["candidates"]]
    assert all("universe" not in c.to_json() and c.v1_key == c.key for c in c1)
    # a bg2 twin of a v1 sentence IS that sentence: excluded once the bg1 key was drawn
    twin = G.Candidate.from_json({**c1[0].to_json(), "universe": c1[0].stock_universe})
    assert twin.v1_key == c1[0].key and not G.never_drawn(twin, {c1[0].key})
    wide = G.Candidate.from_json({**c1[0].to_json(), "universe": "NIFTY200"})
    assert wide.v1_key is None and G.never_drawn(wide, {c1[0].key}) and wide.key != twin.key


def test_universe_dimension_deterministic():
    drawn = _v1_drawn()
    a = G.draw_batch("0009", drawn, version="bg2")
    b = G.draw_batch("0009", drawn, version="bg2")
    assert [c.key for c in a] == [c.key for c in b]
    assert [c.key for c in a] != [c.key for c in G.draw_batch("0010", drawn, version="bg2")]
    us = {c.universe for c in a}
    assert {"NIFTY100", "NIFTY200", "INDEX"} <= us, us
    for c in a:
        assert c.universe in G.universes_for(c.agent, c.block, c.instrument)
        if c.grid in ("minute", "prev_eod"):
            assert c.universe in ("NIFTY100", "NIFTY200")
        if c.instrument != "STOCKS":
            assert c.universe == "INDEX"
    for x in a:                                       # the universe is a near-duplicate field
        for y in a:
            assert x is y or not G.near_duplicate(x, y)
    assert G.grammar_sizes("bg2")["intraday"] == 2 * G.grammar_sizes("bg1")["intraday"]
    assert G.grammar_sizes("bg2")["swing"] == 3 * G.grammar_sizes("bg1")["swing"]
    assert G.grammar_sizes("bg2")["options"] == G.grammar_sizes("bg1")["options"]
    # the widened proven rules are ordinary bg2 sentences: in the grammar, NIFTY200, no bg1 twin (no inherited proof)
    pool = {c.key for a_ in G.AGENTS for m in G.MARKET_TYPES for c in G.cell_grammar(a_, m, "bg2")}
    tw = G.proven_rule_twins()
    assert len(tw) == 12 and all(t.key in pool and t.universe == "NIFTY200" and t.v1_key is None for t in tw)
    assert all("NIFTY 200" in G.describe(t) for t in tw)
    import inspect
    assert "proven_rule_twins" not in inspect.getsource(G.draw_batch)       # the draw never special-cases them


def test_nifty200_minute_candidates_use_only_complete_names():
    import dataclasses
    E = uni_engine()
    M = E.ctx.minute
    names = lambda rows: sorted(M.syms[i] for i in rows)
    assert names(E.universe_rows("NIFTY100")) == ["SYN00", "SYN01", "SYN02"]
    assert names(E.universe_rows("NIFTY200")) == ["SYN00", "SYN01", "SYN02", "SYN03"]
    rep = E.universe_report()
    assert rep["NIFTY200"]["added_complete"] == ["SYN03"]
    assert rep["NIFTY200"]["added_incomplete"] == ["SYN04", "SYN05", "SYN06", "SYN07"]
    # special sessions come from the base names only: the four late names never make 2023-24 'special'
    assert not any(d < 20250602 for d in M.special), sorted(M.special)[:5]
    base = G.Candidate("intraday", "RISING", "gap_fade", (("g", 0.01), ("mode", "fade_day")), "o0915",
                       ("time", "o1515"), "STOCKS", "mis", "", "NIFTY200")
    seen = {}
    for u, want in (("NIFTY200", {"SYN00", "SYN01", "SYN02", "SYN03"}), ("NIFTY100", {"SYN00", "SYN01", "SYN02"}),
                    ("", {"SYN00", "SYN01", "SYN02"})):
        got = set()
        for mt in G.MARKET_TYPES:
            c = dataclasses.replace(base, mtype=mt, universe=u)
            sig = E.signals(c)
            got |= {M.syms[s] for s in sig["s"].tolist()}
            tr = BE.run_jobs(E, [BE.Job("x", c, None, 0, 20261109, False)])["x"]["trades"]
            assert {t[1] for t in tr} <= want, ({t[1] for t in tr}, u)
            es, _et = E.eligible(c, 0, 20261109)
            assert {M.syms[s] for s in es.tolist()} <= want
        assert got <= want and got, (u, got)
        seen[u] = got
    assert "SYN03" in seen["NIFTY200"]                 # the complete added name trades on NIFTY200 only
    # daily grid: TOP500 = no filter; NIFTY100 / NIFTY200 = the base / base + added names (no minute completeness)
    sw = G.Candidate("swing", "RISING", "deliv_up", (("pp", 15.0), ("day", "up")), "next_open", ("hold", 5), "STOCKS",
                     "cnc/fut", "", "TOP500")
    assert E.row_mask(sw) is None and E.row_mask(dataclasses.replace(sw, universe="")) is None
    m100 = E.row_mask(dataclasses.replace(sw, universe="NIFTY100"))
    m200 = E.row_mask(dataclasses.replace(sw, universe="NIFTY200"))
    dn = E.ctx.daily.syms
    assert {s for s, k in zip(dn, m100) if k} == {"SYN00", "SYN01", "SYN02"}
    assert {s for s, k in zip(dn, m200) if k} == {f"SYN0{k}" for k in range(8)}
    # a frozen name list (forward runs) overrides the resolution
    c = dataclasses.replace(base, mtype="RISING")
    sig = E.signals(c, names=("SYN01",))
    assert {M.syms[s] for s in sig["s"].tolist()} <= {"SYN01"}


def test_n_continuity_v1_to_v2_and_v1_batch_evaluated_under_v1():
    root = os.path.join(_TMP, "upgrade")
    shutil.rmtree(root, ignore_errors=True)
    v1 = B.Builder(root, B.load_rule(B.RULE_FILE))
    src = syn_source()
    r1 = v1.freeze(src.snapshot(), per_cell=1)                  # a builder/v1 batch (bg1) left pending
    assert r1["batch"] == FIRST and r1["generator"]["grammar_version"] == "bg1" and r1["n_before"] == SEED_N
    keys1 = {c["key"] for c in json.loads(v1.candidates_path(FIRST).read_text())["candidates"]}
    v2 = B.Builder(root, B.load_rule(B.RULE_FILE_V2))           # the builder/v2 deploy
    assert v2.rule["version"] == "builder/v2"
    v2.ensure_genesis()                                         # the weekly job's first step: the upgrade record
    st = v2.state()
    assert st["rules"] == [B.RULE_SHA256, B.RULE_SHA256_V2]
    up = st["upgrades"][0]
    assert up["n_used_before"] == SEED_N and up["evaluated_before"] == SEED_EVAL and up["batches_before"] == 7
    assert up["final_looks_before"] == SEED_FINALS and up["from_version"] == "builder/v1" and up["grammar_version"] == "bg2"
    # the pending v1 batch is resumed first and evaluated under builder/v1 (its own rule); it counts in N
    import builder_run
    s = builder_run.evaluate(root, FIRST, "synthetic", syn_root(), jobs=1, log=lambda m: None)
    assert s["rule_version"] == "builder/v1" and s["n_disc"] == SEED_N + 20
    v2.ingest(FIRST, s)
    st = v2.state()
    assert st["evaluated"] == SEED_EVAL + 20 and v2.n_base(st) == 2552 + 16 + SEED_EVAL + 20 + st["final_looks"]
    assert st["batches"][FIRST]["frozen_hash"] == r1["frozen_hash"]                  # v1 records never rewritten
    # N continues: the first v2 batch starts from the seeds' 2,400 + the v1 batch's 20 + every FINAL look so far
    r2 = v2.freeze({"source": "test", "end": 20261109}, per_cell=1)
    assert r2["batch"] == SECOND and r2["generator"]["grammar_version"] == "bg2" and r2["rule_version"] == "builder/v2"
    assert r2["n_before"] == SEED_N + 20 + st["final_looks"] - SEED_FINALS == v2.n_base(st)
    keys2 = [G.Candidate.from_json(c["cand"]) for c in json.loads(v2.candidates_path(SECOND).read_text())["candidates"]]
    seed = _all_seed_keys()
    assert all(c.key not in keys1 | seed and (c.v1_key is None or c.v1_key not in keys1 | seed) for c in keys2)
    # the registry moved on: a builder/v1 object can no longer freeze; the chain verifies; N never shrinks
    try:
        B.Builder(root, B.load_rule(B.RULE_FILE)).freeze({"source": "test", "end": 1}, per_cell=1)
        raise AssertionError("a v1 builder must not freeze on a registry upgraded to v2")
    except B.RuleChanged:
        pass
    assert v2.registry.verify()["ok"]
    assert [r["kind"] for r in v2.registry.records()].count("rule_upgrade") == 1
    B.Builder(root, B.load_rule(B.RULE_FILE_V2)).ensure_genesis()        # idempotent
    assert [r["kind"] for r in v2.registry.records()].count("rule_upgrade") == 1
    assert B.api_status(root)["n_used"] >= up["n_used_before"]
    # a fresh registry started under v2 (genesis + seeds, no upgrade record)
    fresh_root = os.path.join(_TMP, "fresh_v2")
    shutil.rmtree(fresh_root, ignore_errors=True)
    fresh = B.Builder(fresh_root, B.load_rule(B.RULE_FILE_V2))
    fresh.ensure_genesis()
    assert [r["kind"] for r in fresh.registry.records()] == SEED_KINDS
    assert fresh.state()["genesis"]["grammar_version"] == "bg2"


def test_rule_v2_pinned_and_v1_unchanged():
    r1, r2 = B.load_rule(B.RULE_FILE), B.load_rule(B.RULE_FILE_V2)
    assert r1["_sha256"] == B.RULE_SHA256 == "a455009021b9e2cfbc55106c8ee1310ac6a7135995a895b6b8cafda06fbc3c06"
    assert r2["_sha256"] == B.RULE_SHA256_V2 == hashlib.sha256((HERE / "builder_rule_v2.json").read_bytes()).hexdigest()
    assert r2["version"] == "builder/v2" and r2["supersedes"]["sha256"] == B.RULE_SHA256
    for k in ("splits", "costs", "discovery_gates", "carry", "validation", "final", "controls", "proven", "freeze"):
        assert r1[k] == r2[k], k                              # only the grammar (universe) changed
    for k in ("min", "lab_trials_count", "development_evaluations", "formula", "V"):
        assert r1["dsr"][k] == r2["dsr"][k], k
    assert r2["batch"]["per_cell"] == 20 and r2["batch"]["size"] == 400
    assert set(r2["grammar"]["universes"]) >= {"NIFTY100", "NIFTY200", "TOP500", "INDEX"}
    tmp = Path(_TMP) / "rule_v2_edit.json"
    tmp.write_text((HERE / "builder_rule_v2.json").read_text().replace('"min": 0.95', '"min": 0.90'))
    try:
        B.load_rule(tmp)
        raise AssertionError("an edited v2 rule must be refused")
    except B.RuleChanged:
        pass
    assert B.rule_by_sha(B.RULE_SHA256)["version"] == "builder/v1"


def test_promotion_and_forward_of_a_nifty200_strategy():
    """A NIFTY200 candidate proven on the batch's data is promoted like any other; its forward entry trades the
    universe frozen at the proof, read from the builder data layer's minute store (which holds the added names)."""
    import dataclasses
    E = uni_engine()
    c = G.Candidate("intraday", "RISING", "gap_fade", (("g", 0.01), ("mode", "fade_day")), "o0915",
                    ("time", "o1515"), "STOCKS", "mis", "", "NIFTY200")
    frozen = E.frozen_names(c)
    assert frozen == ["SYN00", "SYN01", "SYN02", "SYN03"]
    with patch.object(settings, "builder_enabled", True):
        b = new_builder("promo200")
        rec = b.freeze({"source": "test", "end": 20261109}, per_cell=1)
        doc = json.loads(b.candidates_path(rec["batch"]).read_text())
        doc["candidates"][0]["cand"] = c.to_json()                 # (test fixture: the first row is our candidate)
        doc["candidates"][0]["key"] = c.key
        b.candidates_path(rec["batch"]).write_text(B.canon(doc))
        s = _fake_proven_summary(b, rec["batch"])
        s["rows"][0]["proof"]["universe_names"] = frozen
        s["windows"]["T"] = 20250101                               # registered on 2025-01-01: a forward year
        b.ingest(rec["batch"], s)
    pid = s["proven"][0]
    pr = next(p for p in b.state()["promoted"] if p["id"] == pid)
    assert pr["universe"] == "NIFTY200" and pr["universe_names"] == frozen and pr["forward_registered"]
    fw = BF.BuilderForward(b.root / "forward")
    assert fw.state()["strategies"][pid]["universe_names"] == frozen
    gen = (b.root / "catalog" / "builder_gen.py").read_text()
    assert '"universe": "NIFTY200"' in gen and "SYN03" in gen
    from stratlab import builder_catalog as BC
    spec = [x for x in BC.load(str(b.root / "catalog" / "builder_gen.py")) if x.id == pid][0]
    assert spec.names == tuple(frozen) and spec.cand.universe == "NIFTY200"
    # the forward step (builder data layer's store) trades exactly the frozen names, the added SYN03 included
    res = BF.forward_trades(str(b.root / "forward"), uni_root(), 20261109, source="server")
    syms = {t[1] for t in res["trades"][pid]}
    assert syms and syms <= set(frozen), syms
    E2 = BE.Engine(SP.ServerSource(uni_root()))
    every = set()
    for mt in G.MARKET_TYPES:
        every |= {t[1] for t in BE.run_jobs(E2, [BE.Job("y", dataclasses.replace(c, mtype=mt), None, 20250101,
                                                        20261109, False)])["y"]["trades"]}
    assert "SYN03" in every


def test_api_shows_universes():
    b = new_builder("api_uni")
    rec = b.freeze({"source": "test", "end": 20261109}, per_cell=1)
    st = B.api_status(b.root)
    assert st["rule_version"] == CUR_V and st["grammar_version"] == CUR_G
    assert [r["version"] for r in st["rules"]] == CHAIN
    assert set(st["universes"]["choices"]) == {"NIFTY100", "NIFTY200", "TOP500", "INDEX"}
    row = [r for r in st["batches"] if r["id"] == rec["batch"]][0]
    assert row["rule_version"] == CUR_V and sum(row["universes"].values()) == CELLS
    seed_row = [r for r in st["batches"] if r["id"] == "0001"][0]
    assert seed_row["rule_version"] == "builder/v1" and sum(seed_row["universes"].values()) == 400
    assert all("universes" in g for g in st["grid"])
    assert sum(u["candidates"] for g in st["grid"] for u in g["universes"].values()) == SEED_EVAL + CELLS
    d = B.api_batch(rec["batch"], b.root)
    assert all(c["universe"] in G.UNIVERSES and c["universe_explicit"] for c in d["candidates"])
    assert d["rule_version"] == CUR_V and sum(sum(v.values()) for v in d["cell_universes"].values()) == CELLS


def test_new_batches_wait_for_the_minute_universe():
    d = _data_copy("data_wait")
    with patch.dict(os.environ, {"BUILDER_DATA_DIR": d}):
        b = new_builder("wait")
        assert B.data_wait_reason(b, "server") is None             # synthetic tree: universe file, nothing to add
        p = Path(d) / "minute" / "universe.json"
        u = json.loads(p.read_text())
        p.write_text(json.dumps({**u, "extra": ["NEWCO"]}))         # an added name not backfilled yet
        assert "0/1 names" in (B.data_wait_reason(b, "server") or "")
        assert B.data_wait_reason(b, "lab") is None                 # (only the server's data layer is waited for)
        assert B.data_wait_reason(B.Builder(b.root, B.load_rule(B.RULE_FILE)), "server") is None   # bg1: no wait
        with patch.object(settings, "builder_minute_universe", "nifty100"):
            assert "nifty100" in (B.data_wait_reason(b, "server") or "")
        p.unlink()
        assert B.data_wait_reason(b, "server")                      # no minute run under the new data layer yet
        with patch.object(settings, "builder_enabled", True):
            s = B.weekly_job(now=_sat(), root=b.root, source="server")
        assert s["status"] == "waiting_data" and "batch" not in s, s
        assert sorted(B.Builder(b.root).state()["batches"]) == ["0001", "0002", "0003", "0004", "0005", "0006"]
        # (only the seeds: nothing frozen, nothing counted)


def test_flag_defaults_unchanged():
    from config import Settings
    s = Settings(_env_file=None)
    assert s.builder_enabled is False and s.builder_data_enabled is False and s.forward_lab_enabled is False
    assert s.builder_minute_universe == "nifty200" and s.builder_data_max_mb == 2600.0 and s.builder_max_mb == 400.0
    assert s.builder_night_batches == 12


# ══════════════════════════════════════════════════════════════════════════
# builder/v3: the size regime "c10" (Rs 10 lakh capital per agent), grammar bg3, nightly batches
# ══════════════════════════════════════════════════════════════════════════
BG1_SHA = "2084ade2c07de51ab95700e54c200e3d60c76f97d0ee38eba0ce464f899589ea"
BG2_SHA = "8bbb31f2d0c3b911b5a1581be8b458159e74358792883f9db87cb40f4e41eef3"


def _pin(t) -> float:
    """The raw entry price of a trade tuple (its fill carries 2 bps of slippage)."""
    return t[5] / (1.0 + t[3] * BE.R.SLIP_BPS / 1e4)


def _sized_ok(t, notional: float) -> bool:
    n = notional / _pin(t)
    return n - 1.01 < t[9] < n + 0.01


def _manual_sig(E, c, n: int = 400):
    """Trigger cells of both directions on eligible cells (no market-type filter): a deterministic fixture."""
    es, et = E.eligible(c, 0, 20261109, mtype=None)
    k = np.arange(0, len(es), max(1, len(es) // n))
    sides = np.where(np.arange(len(k)) % 2 == 0, 1, -1)
    return E.sort_sig(c, es[k].tolist(), et[k].tolist(), sides.tolist(), np.linspace(1, 2, len(k)).tolist(),
                      [0] * len(k))


def test_rule_v3_pinned_and_only_size_grammar_schedule_changed():
    r2, r3 = B.load_rule(B.RULE_FILE_V2), B.load_rule(B.RULE_FILE_V3)
    assert r3["_sha256"] == B.RULE_SHA256_V3 == \
        hashlib.sha256((HERE / "builder_rule_v3.json").read_bytes()).hexdigest()
    assert B.CURRENT_RULE_SHA256 == B.RULES[-1][2] != B.RULE_SHA256_V3, "a later rule is current; v3 stays pinned and valid"
    assert r3["version"] == "builder/v3" and r3["supersedes"]["sha256"] == B.RULE_SHA256_V2
    assert [v for v, _f, _s in B.RULES] == CHAIN
    # v1 / v2 files and both grammars are byte for byte what they were
    assert B.RULE_SHA256 == hashlib.sha256((HERE / "builder_rule.json").read_bytes()).hexdigest()
    assert B.RULE_SHA256_V2 == hashlib.sha256((HERE / "builder_rule_v2.json").read_bytes()).hexdigest()
    assert G.grammar_sha256("bg1") == BG1_SHA and G.grammar_sha256("bg2") == BG2_SHA
    # unchanged: gates, splits, controls, carry, validation, final, proven, freeze, fill model, fee schedule, DSR
    for k in ("splits", "discovery_gates", "carry", "validation", "final", "controls", "proven", "freeze"):
        assert r2[k] == r3[k], k
    for k in ("fill_model", "fees"):
        assert r2["costs"][k] == r3["costs"][k], k
    for k in ("min", "lab_trials_count", "development_evaluations", "formula", "V", "series"):
        assert r2["dsr"][k] == r3["dsr"][k], k
    assert r3["batch"]["per_cell"] == 20 and r3["batch"]["size"] == 400
    assert r3["grammar"]["universes"] == r2["grammar"]["universes"]
    assert r3["grammar"]["market_types"] == r2["grammar"]["market_types"]
    # changed: the size, the grammar version and the schedule
    assert r3["costs"]["size"] != r2["costs"]["size"] and "size_rs" not in r2["costs"]
    rs = r3["costs"]["size_rs"]
    assert rs == {"regime": "c10", "equity_mis": 500000, "future": 500000, "equity_cnc": 100000,
                  "options": {"premium_rs": 100000, "max_loss_rs": 100000, "naked_margin_rs": 500000,
                              "naked_margin_pct": 0.12, "max_units_per_leg": {"NIFTY": 1800, "BANKNIFTY": 600}}}
    assert {k: float(v) for k, v in rs.items() if k not in ("regime", "options")} == BE.SIZE_TABLES["c10"]
    assert rs["options"] == BO.OPTION_SIZES["c10"]
    from stratlab import options_vrp
    assert rs["options"]["naked_margin_pct"] == options_vrp.NAKED_MARGIN_PCT           # the lab's own estimate
    assert "IS their Rs 10 lakh result" in r3["costs"]["unchanged"] and "never re-drawn" in r3["costs"]["unchanged"]
    assert "IS its Rs 10 lakh result" in r3["grammar"]["size_regime"]["unchanged"]
    assert BE.SIZE_TABLES[""] == {"equity_mis": 100000.0, "equity_cnc": 100000.0, "future": 100000.0}
    assert r3["costs"]["capital"]["per_agent_rs"] == 1000000 and "NOT capped" in r3["costs"]["capital"]["limitation"]
    assert r3["grammar"]["version"] == "bg3" and r3["grammar"]["sha256"] == G.grammar_sha256("bg3")
    assert r3["grammar"]["v2"]["sha256"] == BG2_SHA and r3["grammar"]["v1"]["sha256"] == BG1_SHA
    assert r3["grammar"]["sizes"] == G.grammar_sizes("bg3") == G.grammar_sizes("bg2")
    for a, d in r3["grammar"]["size_regime"]["counts"].items():
        rows = G.grammar(a, "bg3")
        assert d == {"re_sized": sum(1 for x in rows if x[8]), "unchanged": sum(1 for x in rows if not x[8])}, a
    assert "02:30" in r3["schedule"]["when"] and "Saturday" in r2["schedule"]["when"]
    assert r3["schedule"]["data_gates"] == ["minute_universe", "nse_archives"] and "data_gates" not in r2["schedule"]
    assert r3["schedule"]["night"]["max_batches_default"] == 12 == settings.builder_night_batches
    assert r3["schedule"]["night"]["no_new_batch_from"] == "05:15 IST" and B.NIGHT_STOP_MIN == 5 * 60 + 15
    assert "BUILDER_NIGHT_BATCHES" in r3["schedule"]["when"] and "grammar_exhausted" in r3["schedule"]["when"]
    assert "NSE archive backfill" in r3["schedule"]["data"]
    assert "minute universe is complete" in r3["schedule"]["data"]
    # an edited v3 rule is refused; a rule whose size table is not the engine's is refused by the engine
    tmp = Path(_TMP) / "rule_v3_edit.json"
    tmp.write_text((HERE / "builder_rule_v3.json").read_text().replace('"equity_mis": 500000', '"equity_mis": 900000'))
    tmp2 = Path(_TMP) / "rule_v3_edit_opt.json"
    tmp2.write_text((HERE / "builder_rule_v3.json").read_text().replace('"premium_rs": 100000', '"premium_rs": 900000'))
    try:
        B.load_rule(tmp)
        raise AssertionError("an edited v3 rule must be refused")
    except B.RuleChanged:
        pass
    E = engine()
    E.apply_rule(r3)
    E.apply_rule(r2)
    E.apply_rule(B.load_rule(B.RULE_FILE))
    assert E.sizes == BE.SIZE_TABLES
    bad = json.loads(tmp.read_text())
    try:
        E.apply_rule(bad)
        raise AssertionError("a size table that is not the engine's must be refused")
    except BE.SizeMismatch:
        pass
    assert E.sizes == BE.SIZE_TABLES
    try:
        E.apply_rule(json.loads(tmp2.read_text()))
        raise AssertionError("an option size table that is not the engine's must be refused")
    except BE.SizeMismatch:
        pass
    assert E.option_sizes == BO.OPTION_SIZES
    assert B.rule_by_sha(B.RULE_SHA256_V3)["version"] == "builder/v3"
    assert B.rule_sizes(r3)["regime"] == "c10" and B.rule_sizes(r2)["regime"] == ""
    assert B.rule_sizes(r2)["per_trade_rs"]["equity_mis"] == 100000
    # before the first run (no registry yet) the API already shows the rule, its size and what is left to test
    api = B.api_status(os.path.join(_TMP, "never_ran"))
    assert api["rule_version"] == CUR_V and api["size"]["regime"] == "c10" and api["n_used"] == V3_N
    # bg4 = bg3's 26,244 sentences + 2,944 trailing-exit sentences (intraday and scalping x 368 x 4 market types)
    # bg5 = bg4 + 2,944 ATR trailing sentences
    assert api["undrawn"]["total"] == CUR_TOTAL and api["undrawn"]["undrawn"] == CUR_TOTAL - 535
    assert api["night_batches"] == 12
    assert api["undrawn"]["per_agent"]["intraday"] == {"total": 4 * G.grammar_sizes()["intraday"], "undrawn": 4 * G.grammar_sizes()["intraday"]}     # all new
    n_opt = 4 * G.grammar_sizes()["options"]                    # bg3 re-sized lots (2304) + later new sentences
    assert n_opt >= 2304 and api["undrawn"]["per_agent"]["options"] == {"total": n_opt, "undrawn": n_opt}
    assert api["undrawn"]["per_agent"]["futures"]["undrawn"] < api["undrawn"]["per_agent"]["futures"]["total"]
    assert api["size"]["options"] == BO.OPTION_SIZES["c10"] and "IS their Rs 10 lakh result" in api["size"]["unchanged"]


def test_bg3_size_regime_classification():
    """Which sentences are re-sized: every MIS stock sentence, every stock sentence at futures costs (futures agent;
    swing sentences that can go short) and every options sentence (lots from the capital); swing long-only and
    index-futures sentences keep their bg2 identity."""
    for a in G.AGENTS:
        r2, r3 = G.grammar(a, "bg2"), G.grammar(a, "bg3")
        assert [x[:8] for x in r3] == r2, a                        # bg3 = bg2's rows + the size regime
        assert all(x[8] in ("", "c10") for x in r3)
    assert all(x[8] == "c10" for a in ("intraday", "scalping") for x in G.grammar(a, "bg3"))
    assert all(x[8] == "c10" for x in G.grammar("options", "bg3"))
    for x in G.grammar("futures", "bg3"):
        assert x[8] == ("c10" if x[0] == "STOCKS" else ""), x
    E = engine()
    seen = set()
    n_long_only = n_short = 0
    for c in G.cell_grammar("swing", "RISING", "bg3"):
        if (c.block, c.params) in seen:
            continue
        seen.add((c.block, c.params))
        sides = set(E.raw_signal(c)[2].tolist())
        if c.size == "":                                           # a twin: the engine must book only CNC longs
            assert sides <= {1}, (c.block, c.params, sides)
            assert all(BE.cost_kind(c, sd) == "equity_cnc" for sd in sides)
            n_long_only += 1
        else:
            assert G.BLOCK[c.block].side != "long"
            n_short += bool(sides & {-1})
    assert n_long_only >= 10 and n_short >= 5, (n_long_only, n_short)
    # planted carriers take the size regime of their own sentence under bg3; Rs 1 lakh under bg1 / bg2
    c3 = EV.planted_candidates(B.load_rule())
    assert c3["intraday"].size == c3["scalping"].size == "c10"
    assert c3["options"].size == "c10" and c3["swing"].size == c3["futures"].size == ""
    assert all(c.size == "" for c in EV.planted_candidates(B.load_rule(B.RULE_FILE_V2)).values())
    assert all(c.size == "" for c in EV.planted_candidates(B.load_rule(B.RULE_FILE)).values())


def test_bg3_twin_rule_and_new_keys():
    import dataclasses
    sized = G.Candidate("intraday", "RISING", "gap_fade", (("g", 0.01), ("mode", "fade_day")), "o0915",
                        ("time", "o1515"), "STOCKS", "mis", "", "NIFTY100", "c10")
    old = dataclasses.replace(sized, size="")                      # the same sentence at Rs 1 lakh (bg2)
    assert sized in G.cell_grammar("intraday", "RISING", "bg3") and old in G.cell_grammar("intraday", "RISING", "bg2")
    assert old not in G.cell_grammar("intraday", "RISING", "bg3")
    assert sized.version == "bg3" and old.version == "bg2" and sized.key != old.key
    assert json.loads(sized.key)[0] == "bg3" and json.loads(sized.key)[-2:] == ["NIFTY100", "c10"]
    assert sized.v1_key is None and old.v1_key is not None
    # a re-sized sentence is drawable although its Rs 1 lakh versions (bg2 key, bg1 twin) were drawn; once only
    assert G.never_drawn(sized, {old.key, old.v1_key})
    assert not G.never_drawn(sized, {sized.key})
    # JSON: a bg1 / bg2 candidate's JSON is unchanged (no "size"); a re-sized one round-trips with its size
    assert "size" not in old.to_json() and sized.to_json()["size"] == "c10"
    assert G.Candidate.from_json(sized.to_json()) == sized and G.Candidate.from_json(old.to_json()) == old
    assert "Rs 5 lakh per trade" in G.describe(sized) and "Rs 5 lakh" not in G.describe(old)
    sw = [c for c in G.cell_grammar("swing", "RISING", "bg3") if c.size][0]
    assert "CNC, Rs 1 lakh per trade" in G.describe(sw) and "stock futures (Rs 5 lakh per trade)" in G.describe(sw)
    # an unchanged-size sentence IS its bg2 sentence: same key; never drawn after its bg2 key or its bg1 twin
    twin = [c for c in G.cell_grammar("futures", "RISING", "bg3") if c.single][0]        # an index future: 1 lot
    assert twin.size == "" and twin.version == "bg2" and twin in G.cell_grammar("futures", "RISING", "bg2")
    # an options sentence is re-sized (its lots follow the capital): a new bg3 key, drawable again
    opt = G.cell_grammar("options", "RISING", "bg3")[0]
    opt_old = dataclasses.replace(opt, size="")
    assert opt.size == "c10" and opt.version == "bg3" and json.loads(opt.key)[0] == "bg3" and opt.v1_key is None
    assert opt_old in G.cell_grammar("options", "RISING", "bg2") and opt_old not in G.cell_grammar("options", "RISING", "bg3")
    assert G.never_drawn(opt, {opt_old.key, opt_old.v1_key}) and not G.never_drawn(opt, {opt.key})
    assert "lots from Rs 10 lakh capital" in G.describe(opt) and "lots from" not in G.describe(opt_old)
    assert not G.never_drawn(twin, {twin.key}) and not G.never_drawn(twin, {twin.v1_key})
    lo = [c for c in G.cell_grammar("swing", "RISING", "bg3") if c.size == "" and c.universe == "TOP500"][0]
    assert lo.v1_key and not G.never_drawn(lo, {lo.v1_key})
    # the draw: with EVERY bg1 and bg2 key drawn, a bg3 batch holds only re-sized sentences (new trials, new keys)
    drawn = {c.key for a in G.AGENTS for m in G.MARKET_TYPES for v in ("bg1", "bg2") for c in G.cell_grammar(a, m, v)}
    b = G.draw_batch("0007", drawn, version="bg3")
    assert b and all(c.size == "c10" and c.version == "bg3" and c.key not in drawn for c in b)
    cells = {}
    for c in b:
        cells[c.cell] = cells.get(c.cell, 0) + 1
    assert all(cells.get(f"{a}|{m}") == 20 for a in G.AGENTS_V1 for m in G.MARKET_TYPES), cells   # options too
    b2 = G.draw_batch("0008", drawn | {c.key for c in b}, version="bg3")
    assert not ({c.key for c in b2} & {c.key for c in b})
    # the seeds (bg1 keys) block only their unchanged twins: a re-sized seed sentence comes back as a new candidate
    seed = _all_seed_keys()
    b3 = G.draw_batch("0007", seed, version="bg3")
    assert len(b3) == 400 and all(G.never_drawn(c, seed) for c in b3)
    assert all(c.key not in seed and (c.v1_key is None or c.v1_key not in seed) for c in b3)
    assert G.draw_batch("0007", seed, version="bg3") == b3          # deterministic
    assert any(c.size == "c10" for c in b3) and any(c.size == "" for c in b3)


def test_v3_engine_trade_sizes_and_fee_per_rupee():
    import dataclasses
    from costs import round_trip_cost
    E = engine()
    hi = 20261109
    # MIS (intraday): Rs 5 lakh per trade under bg3, Rs 1 lakh for the same sentence under bg2
    mis = G.Candidate("intraday", "RISING", "gap_go", (("g", 0.01), ("mode", "go")), "o0920", ("time", "o1430"),
                      "STOCKS", "mis", "", "NIFTY100", "c10")
    mis_old = dataclasses.replace(mis, size="")
    sig = E.signals(mis, mtype=None)
    res = BE.run_jobs(E, [BE.Job("new", mis, sig, 0, hi, False), BE.Job("old", mis_old, sig, 0, hi, False)])
    new, old = res["new"]["trades"], res["old"]["trades"]
    assert len(new) == len(old) > 100
    assert all(_sized_ok(t, 500000.0) for t in new) and all(_sized_ok(t, 100000.0) for t in old)
    for a, b_ in zip(new, old):
        assert a[1:9] == b_[1:9]                                   # the same trade (symbol, days, side, fills)
        if a[9] >= 50:                                             # (whole shares: only the rounding differs)
            assert a[11] / (a[9] * a[5]) < b_[11] / (b_[9] * b_[5])        # the fee per rupee traded falls
    assert round_trip_cost(500000.0, 500000.0, "equity_mis") < 5 * round_trip_cost(100000.0, 100000.0, "equity_mis")
    assert round_trip_cost(500000.0, 500000.0, "future") < 5 * round_trip_cost(100000.0, 100000.0, "future")
    # scalping: MIS too
    sc = G.Candidate("scalping", "RISING", "gap_go", (("g", 0.01), ("mode", "go")), "o0920", ("time_min", 5),
                     "STOCKS", "mis", "", "NIFTY100", "c10")
    tr = BE.run_jobs(E, [BE.Job("x", sc, E.signals(sc, mtype=None), 0, hi, False)])["x"]["trades"]
    assert len(tr) > 100 and all(_sized_ok(t, 500000.0) for t in tr)
    # swing: delivery longs stay Rs 1 lakh (CNC), shorts are booked at futures costs: Rs 5 lakh under bg3
    sw = G.Candidate("swing", "RISING", "low_deliv", (), "next_open", ("hold", 3), "STOCKS", "cnc/fut", "", "TOP500",
                     "c10")
    assert sw in G.cell_grammar("swing", "RISING", "bg3")
    sw_old = dataclasses.replace(sw, size="")
    sg = _manual_sig(E, sw)
    res = BE.run_jobs(E, [BE.Job("new", sw, sg, 0, hi, False), BE.Job("old", sw_old, sg, 0, hi, False)])
    longs, shorts = [t for t in res["new"]["trades"] if t[3] > 0], [t for t in res["new"]["trades"] if t[3] < 0]
    assert len(longs) > 20 and len(shorts) > 20
    assert all(_sized_ok(t, 100000.0) for t in longs) and all(_sized_ok(t, 500000.0) for t in shorts)
    assert all(_sized_ok(t, 100000.0) for t in res["old"]["trades"])
    # the futures agent's stock sentences (futures costs): Rs 5 lakh both ways under bg3; index futures: 1 real lot
    fs = G.Candidate("futures", "RISING", "low_deliv", (), "next_open", ("hold", 2), "STOCKS", "fut", "", "NIFTY100",
                     "c10")
    assert fs in G.cell_grammar("futures", "RISING", "bg3")
    fs_old = dataclasses.replace(fs, size="")
    sg = _manual_sig(E, fs)
    res = BE.run_jobs(E, [BE.Job("new", fs, sg, 0, hi, False), BE.Job("old", fs_old, sg, 0, hi, False)])
    assert len(res["new"]["trades"]) > 40 and {t[3] for t in res["new"]["trades"]} == {1, -1}
    assert all(_sized_ok(t, 500000.0) for t in res["new"]["trades"])
    assert all(_sized_ok(t, 100000.0) for t in res["old"]["trades"])
    ix = [c for c in G.cell_grammar("futures", "RISING", "bg3") if c.instrument == "NIFTY" and c.block == "fii_flow"][0]
    assert ix.size == ""
    tr = BE.run_jobs(E, [BE.Job("x", ix, E.signals(ix, mtype=None), 0, hi, False)])["x"]["trades"]
    assert tr and {t[9] for t in tr} == {BE.sim.LOT_SIZES["NIFTY"]}
    # a bg1 candidate (no universe, no size): Rs 1 lakh, as ever
    v1 = G.Candidate("intraday", "RISING", "gap_go", (("g", 0.01), ("mode", "go")), "o0920", ("time", "o1430"),
                     "STOCKS", "mis", "")
    tr = BE.run_jobs(E, [BE.Job("x", v1, E.signals(v1, mtype=None), 0, hi, False)])["x"]["trades"]
    assert len(tr) > 100 and all(_sized_ok(t, 100000.0) for t in tr)


def test_v3_option_lots_three_formulas():
    cfg = BO.OPTION_SIZES["c10"]
    lot = 75
    # 1. long ATM: Rs 1 lakh of premium at risk -> floor(100000 / (premium x lot))
    n, b = BO.option_lots("long_atm", [("CE", 25000.0, 1)], [200.0], lot, "NIFTY", 25010.0, cfg)
    assert (n, b["rule"], b["per_lot_rs"]) == (6, "premium", 15000.0) and b["uncapped"] == 6
    assert BO.option_lots("long_atm", [("PE", 25000.0, 1)], [1400.0], lot, "NIFTY", None, cfg)[0] == 1     # never < 1
    #    debit spread: the NET premium paid per lot
    n, b = BO.option_lots("debit_spread", [("CE", 25000.0, 1), ("CE", 25500.0, -1)], [200.0, 80.0], lot, "NIFTY",
                          25010.0, cfg)
    assert (n, b["per_lot_rs"]) == (11, 9000.0)                              # 100000 // (120 x 75)
    # 2. iron condor: Rs 1 lakh of MAXIMUM LOSS -> (widest wing - net credit) x lot
    legs = [("CE", 26000.0, -1), ("PE", 24000.0, -1), ("CE", 26750.0, 1), ("PE", 23250.0, 1)]
    n, b = BO.option_lots("iron_condor", legs, [60.0, 70.0, 15.0, 20.0], lot, "NIFTY", 25000.0, cfg)
    assert b["rule"] == "max_loss" and b["per_lot_rs"] == (750.0 - 95.0) * 75 and n == 2          # 100000 // 49125
    from options_replay import Leg, _max_risk
    lab = _max_risk([Leg("CE", 26000.0, -1, 60.0), Leg("PE", 24000.0, -1, 70.0), Leg("CE", 26750.0, 1, 15.0),
                     Leg("PE", 23250.0, 1, 20.0)], 95.0, 75)
    assert lab == b["per_lot_rs"]                                            # the lab's own max-risk formula
    # 3. naked short strangle: Rs 5 lakh of margin, margin = 12 % of spot notional per lot (the lab's estimate)
    legs = [("CE", 26000.0, -1), ("PE", 24000.0, -1)]
    n, b = BO.option_lots("short_strangle", legs, [60.0, 70.0], lot, "NIFTY", 25000.0, cfg)
    assert b["rule"] == "naked_margin" and b["per_lot_rs"] == 0.12 * 25000.0 * 75 == 225000.0 and n == 2
    assert BO.option_lots("short_strangle", legs, [60.0, 70.0], lot, "NIFTY", None, cfg)[1]["per_lot_rs"] == 225000.0
    assert BO.option_lots("short_strangle", legs, [60.0, 70.0], 30, "BANKNIFTY", 55000.0, cfg)[0] == 2   # 198,000 a lot
    # the cap: one un-sliced order per leg (1,800 NIFTY / 600 BANKNIFTY units)
    n, b = BO.option_lots("long_atm", [("CE", 25000.0, 1)], [5.0], lot, "NIFTY", 25010.0, cfg)
    assert b["uncapped"] == 266 and b["cap"] == 24 and n == 24
    assert BO.option_lots("long_atm", [("CE", 55000.0, 1)], [5.0], 30, "BANKNIFTY", 55000.0, cfg)[0] == 20
    # only entry values are arguments: nothing later can be read (no look-ahead by construction)
    import inspect
    assert list(inspect.signature(BO.option_lots).parameters) == ["structure", "legs", "fills", "lot", "symbol",
                                                                   "spot", "cfg"]
    # the fee per lot falls as the lots rise (flat brokerage per order), through the existing leg-cost function
    from options_replay import leg_cost
    one, six = leg_cost(200.0, 260.0, 1, 75), leg_cost(200.0, 260.0, 1, 6 * 75)
    assert six / 6 < one and six > one


def test_v3_option_jobs_are_sized_at_entry_and_v1_v2_trade_one_lot():
    import dataclasses
    from stratlab import nsedata as N
    E = engine()
    cfg = BO.OPTION_SIZES["c10"]
    orig_position = N.Position
    seen = {}
    for structure in ("long_atm", "debit_spread", "iron_condor", "short_strangle"):
        pool = [c for c in G.cell_grammar("options", "RISING", "bg3")
                if c.structure == f"{structure}:weekly" and c.instrument == "NIFTY" and c.exit == ("opt_hold", 3)]
        cand = old = res = None
        for c in pool:                                  # a sentence that trades on the synthetic chain
            sig = E.signals(c, mtype=None)
            o = dataclasses.replace(c, size="")
            r = BE.run_jobs(E, [BE.Job("new", c, sig, 0, 20261109, False), BE.Job("old", o, sig, 0, 20261109, False)])
            if len(r["new"]["trades"]) >= 5:
                cand, old, res = c, o, r
                break
        assert cand is not None, structure
        new, was, lots = res["new"]["trades"], res["old"]["trades"], res["new"]["lots"]
        assert len(new) == len(was) == len(lots) and res["old"]["lots"] == []          # v2 sentence: 1 lot, no sizing
        by_day = {d: (n, b) for d, n, b in lots}
        n_multi = 0
        for a, b_ in zip(new, was):
            assert (a[1], a[2], a[6], a[9]) == (b_[1], b_[2], b_[6], b_[9])            # same position, same lot size
            n, basis = by_day[a[2]]
            # entry / exit values and the gross P&L are the 1-lot ones x lots (same fills: sizing changes nothing else)
            assert abs(a[5] - n * b_[5]) < 1e-2 * n and abs(a[10] - n * b_[10]) <= 0.02 * n + 0.01
            # the lots are the formula's, computed from the 1-lot ENTRY value only
            lot = a[9]
            if structure in ("long_atm", "debit_spread"):
                want = max(1, min(basis["cap"], int(cfg["premium_rs"] // (b_[5] * lot)))) if b_[5] > 0 else 1
                assert basis["rule"] == "premium" and abs(basis["per_lot_rs"] - b_[5] * lot) < 0.5
            elif structure == "iron_condor":
                want = max(1, min(basis["cap"], int(cfg["max_loss_rs"] // basis["per_lot_rs"]))) \
                    if basis["per_lot_rs"] > 0 else 1
                assert basis["rule"] == "max_loss"
            else:
                want = max(1, min(basis["cap"], int(cfg["naked_margin_rs"] // basis["per_lot_rs"])))
                assert basis["rule"] == "naked_margin"
            assert n == want and 1 <= n <= basis["cap"] == max(1, cfg["max_units_per_leg"]["NIFTY"] // lot)
            if n > 1:                                   # the fee per lot falls as the lots rise
                n_multi += 1
                assert a[11] / n < b_[11] and a[11] > b_[11]
        seen[structure] = (len(new), n_multi)
        assert all(t[9] == N.lot_size("NIFTY", t[2]) for t in new)
    assert sum(v[1] for v in seen.values()) > 0, seen                # (some positions held more than one lot)
    assert N.Position is orig_position                               # the simulator's class is restored after a job
    # a bg1 options candidate: 1 lot, the simulator untouched
    v1 = G.Candidate("options", "RISING", cand.block, cand.params, cand.entry, cand.exit, cand.instrument, "opt",
                     cand.structure)
    r1 = BE.run_jobs(E, [BE.Job("x", v1, E.signals(v1, mtype=None), 0, 20261109, False)])["x"]
    assert r1["lots"] == [] and [t[5] for t in r1["trades"]] == [t[5] for t in was]


class _SizeRecorder:
    """Records every (size regime, cost kind, Rs) the engine sizes a stock trade with."""
    def __init__(self):
        self.seen = set()
        self._orig = BE.trade_notional

    def __call__(self, c, kind, sizes=None):
        v = self._orig(c, kind, sizes)
        self.seen.add((c.size, kind, v))
        return v


def _evaluate_recording(root, bid):
    import builder_run
    rec = _SizeRecorder()
    with patch.object(BE, "trade_notional", rec):
        s = builder_run.evaluate(str(root), bid, "synthetic", syn_root(), jobs=1, log=lambda m: None)
    return s, rec.seen


def test_fresh_registry_under_v3_first_batch_0007_and_n_5434():
    b = new_builder("fresh_v3")
    b.ensure_genesis()
    assert [r["kind"] for r in b.registry.records()] == SEED_KINDS
    st = b.state()
    assert st["genesis"]["rule_version"] == CUR_V and st["genesis"]["grammar_version"] == CUR_G
    assert st["rules"] == [B.CURRENT_RULE_SHA256] and st["upgrades"] == []
    assert st["n_used"] == SEED_N == 4979 and b.next_batch_id(st) == "0007"
    assert all(st["batches"][k].get("rule_sha256") == B.RULE_SHA256 for k in st["batches"])   # the seeds are v1
    rec = b.freeze(syn_source().snapshot(), per_cell=1)
    assert rec["batch"] == "0007" and rec["n_before"] == V3_N == 5434
    assert rec["rule_version"] == CUR_V and rec["generator"]["grammar_version"] == CUR_G
    doc = json.loads(b.candidates_path("0007").read_text())
    cands = [G.Candidate.from_json(r["cand"]) for r in doc["candidates"]]
    seed = _all_seed_keys()
    assert all(G.never_drawn(c, seed) for c in cands) and [c.key for c in cands] == [r["key"] for r in doc["candidates"]]
    assert all(c.size == "c10" for c in cands if c.agent in ("intraday", "scalping"))
    assert all(c.size == "c10" for c in cands if c.agent == "options")
    assert all(c.size == "" for c in cands if c.single and c.agent == "futures")
    # evaluated at the v3 sizes (the batch rule's): MIS Rs 5 lakh, nothing re-sized trades Rs 1 lakh MIS
    s, seen = _evaluate_recording(b.root, "0007")
    assert s["rule_version"] == CUR_V and s["n_disc"] == V3_N + CELLS
    assert ("c10", "equity_mis", 500000.0) in seen and not any(k == "equity_mis" and v != 500000.0 for _r, k, v in seen)
    assert all(v == BE.SIZE_TABLES[r][k] for r, k, v in seen)
    b.ingest("0007", s)
    st = b.state()
    assert st["evaluated"] == SEED_EVAL + CELLS and b.n_base(st) == V3_N + CELLS + st["final_looks"] - SEED_FINALS
    # the next batch counts every v3 candidate and FINAL look (one N; it never shrinks)
    r2 = b.freeze({"source": "test", "end": 20261109}, per_cell=1)
    assert r2["batch"] == "0008" and r2["n_before"] == b.n_base(st) >= V3_N + CELLS
    k1 = {r["key"] for r in doc["candidates"]}
    c2 = [G.Candidate.from_json(r["cand"]) for r in json.loads(b.candidates_path("0008").read_text())["candidates"]]
    assert all(G.never_drawn(c, seed | k1) for c in c2)
    # api: the size regime of the rule and of each batch
    api = B.api_status(b.root)
    assert api["rule_version"] == CUR_V and api["size"]["regime"] == "c10"
    assert api["size"]["per_trade_rs"]["equity_mis"] == 500000 and "02:30" in api["schedule"]
    rows = {r["id"]: r for r in api["batches"]}
    assert rows["0007"]["size"]["regime"] == "c10" and rows["0001"]["size"]["regime"] == ""
    assert rows["0001"]["size"]["per_trade_rs"]["equity_mis"] == 100000
    d = B.api_batch("0007", b.root)
    assert d["size"]["regime"] == "c10" and B.api_batch("0003", b.root)["size"]["regime"] == ""
    sizes = {c["size"] for c in d["candidates"]}
    assert "c10" in sizes and sizes <= {"", "c10"}, sizes        # "" (CNC longs / index futures) only when drawn
    assert all(c["size"] == "c10" for c in d["candidates"] if c["id"].split("_")[1] in ("int", "sca"))


def test_upgrade_v1_to_v3_two_steps_and_pending_v1_batch_at_1_lakh():
    root = os.path.join(_TMP, "upgrade13")
    shutil.rmtree(root, ignore_errors=True)
    v1 = B.Builder(root, B.load_rule(B.RULE_FILE))
    r1 = v1.freeze(syn_source().snapshot(), per_cell=1)           # a builder/v1 batch left pending
    assert r1["batch"] == FIRST and r1["rule_version"] == "builder/v1"
    v3 = B.Builder(root)                                         # the deploy: the current rule is builder/v4
    assert v3.rule["version"] == CUR_V
    v3.ensure_genesis()
    st = v3.state()
    assert st["rules"] == [x[2] for x in B.RULES]
    ups = st["upgrades"]
    assert [(u["from_version"], u["to_version"], u["grammar_version"]) for u in ups] == \
        [(B.RULES[i][0], B.RULES[i + 1][0], B.load_rule(B.RULES[i + 1][1])["grammar"]["version"])
         for i in range(len(B.RULES) - 1)]
    assert [(u["from_sha256"], u["to_sha256"]) for u in ups] == \
        [(B.RULES[i][2], B.RULES[i + 1][2]) for i in range(len(B.RULES) - 1)]
    assert all(u["n_used_before"] == V3_N and u["evaluated_before"] == SEED_EVAL and u["batches_before"] == 7
               and u["final_looks_before"] == SEED_FINALS for u in ups)
    assert st["batches"][FIRST]["frozen_hash"] == r1["frozen_hash"]            # earlier records never rewritten
    B.Builder(root).ensure_genesis()                             # idempotent
    assert [r["kind"] for r in v3.registry.records()].count("rule_upgrade") == len(B.RULES) - 1
    # the pending v1 batch is evaluated under builder/v1 at Rs 1 lakh per stock trade
    s, seen = _evaluate_recording(root, FIRST)
    assert s["rule_version"] == "builder/v1" and s["n_disc"] == SEED_N + 20
    assert seen and all(r == "" and v == 100000.0 for r, _k, v in seen), seen
    v3.ingest(FIRST, s)
    st = v3.state()
    # new batches are builder/v3 (bg3); N continues
    r2 = v3.freeze({"source": "test", "end": 20261109}, per_cell=1)
    assert r2["batch"] == SECOND and r2["rule_version"] == CUR_V and r2["generator"]["grammar_version"] == CUR_G
    assert r2["n_before"] == v3.n_base(st) == V3_N + 20 + st["final_looks"] - SEED_FINALS
    keys1 = {c["key"] for c in json.loads(v3.candidates_path(FIRST).read_text())["candidates"]}
    c2 = [G.Candidate.from_json(c["cand"]) for c in json.loads(v3.candidates_path(SECOND).read_text())["candidates"]]
    assert all(G.never_drawn(c, keys1 | _all_seed_keys()) for c in c2)
    for old in (B.RULE_FILE, B.RULE_FILE_V2):                    # the registry moved on
        try:
            B.Builder(root, B.load_rule(old)).freeze({"source": "test", "end": 1}, per_cell=1)
            raise AssertionError("an earlier rule must not freeze on a registry upgraded to v3")
        except B.RuleChanged:
            pass
    assert v3.registry.verify()["ok"]
    assert B.api_status(root)["n_used"] >= SEED_N + 20
    assert [x["version"] for x in B.api_status(root)["rule_chain"]] == CHAIN


def test_upgrade_v2_to_v3_and_pending_v2_batch_at_1_lakh():
    root = os.path.join(_TMP, "upgrade23")
    shutil.rmtree(root, ignore_errors=True)
    v2 = B.Builder(root, B.load_rule(B.RULE_FILE_V2))
    r1 = v2.freeze(syn_source().snapshot(), per_cell=1)           # a builder/v2 batch (bg2) left pending
    assert r1["batch"] == FIRST and r1["rule_version"] == "builder/v2"
    assert v2.state()["rules"] == [B.RULE_SHA256_V2]
    v3 = B.Builder(root)
    v3.ensure_genesis()
    st = v3.state()
    assert st["rules"] == [x[2] for x in B.RULES[1:]]
    assert len(st["upgrades"]) == len(B.RULES) - 2
    assert st["upgrades"][0]["from_version"] == "builder/v2" and st["upgrades"][0]["grammar_version"] == "bg3"
    assert st["upgrades"][1]["from_version"] == "builder/v3" and st["upgrades"][1]["grammar_version"] == "bg4"
    s, seen = _evaluate_recording(root, FIRST)                   # under its own rule, at its own size
    assert s["rule_version"] == "builder/v2" and seen and all(r == "" and v == 100000.0 for r, _k, v in seen)
    v3.ingest(FIRST, s)
    r2 = v3.freeze({"source": "test", "end": 20261109}, per_cell=1)
    assert r2["batch"] == SECOND and r2["rule_version"] == CUR_V
    keys1 = {c["key"] for c in json.loads(v3.candidates_path(FIRST).read_text())["candidates"]}
    c1 = [G.Candidate.from_json(c["cand"]) for c in json.loads(v3.candidates_path(FIRST).read_text())["candidates"]]
    c2 = [G.Candidate.from_json(c["cand"]) for c in json.loads(v3.candidates_path(SECOND).read_text())["candidates"]]
    assert all(G.never_drawn(c, keys1 | _all_seed_keys()) for c in c2)
    # no unchanged-size sentence of the v2 batch comes back; a re-sized one may (as a new candidate, a new key)
    twins = {(c.agent, c.mtype, c.block, c.params, c.entry, c.exit, c.instrument, c.structure, c.universe)
             for c in c1}
    for c in c2:
        if c.size == "":
            assert (c.agent, c.mtype, c.block, c.params, c.entry, c.exit, c.instrument, c.structure,
                    c.universe) not in twins
    assert v3.registry.verify()["ok"]


def test_forward_family_trades_the_candidates_own_size():
    """builder_forward: a promoted strategy trades the size of its own sentence (a v1 / v2 strategy Rs 1 lakh, a v3
    re-sized one Rs 5 lakh); the seeded proven strategy is a v1 sentence."""
    import dataclasses
    root = Path(_TMP) / "fwd_size"
    shutil.rmtree(root, ignore_errors=True)
    E = engine()
    sized = None
    for c in G.cell_grammar("intraday", "RISING", "bg3"):        # a sentence that trades in the forward window
        if c.universe == "NIFTY100" and c.exit[0] == "time" and len(E.signals(c)["s"]) > 200:
            tr = BE.run_jobs(E, [BE.Job("x", c, None, 20240102, 20261109, False)])["x"]["trades"]
            if len(tr) > 30:
                sized = c
                break
    assert sized is not None and sized.size == "c10"
    old = dataclasses.replace(sized, size="")
    fw = BF.BuilderForward(root)
    fw.register([{"id": "new", "batch": "0007", "cand": sized.to_json(), "reference": {}, "fingerprint": "a"},
                 {"id": "old", "batch": "0002", "cand": old.to_json(), "reference": {}, "fingerprint": "b"}], 20240101)
    out = BF.forward_trades(str(root), syn_root(), 20261109, "synthetic")
    new, was = out["trades"]["new"], out["trades"]["old"]
    assert len(new) == len(was) > 30
    assert all(_sized_ok(t, 500000.0) for t in new) and all(_sized_ok(t, 100000.0) for t in was)
    # the seeded proven strategy (builder/v1): no size regime in its sentence -> Rs 1 lakh, reference unchanged
    b = new_builder("fwd_size_seed")
    b.ensure_genesis()
    p = [x for x in b.state()["promoted"] if x["id"] == PROVEN_SEEDED][0]
    assert "size" not in p["cand"] and G.Candidate.from_json(p["cand"]).size == ""
    assert p["rule_sha256"] == B.RULE_SHA256 and B.sizes_by_sha(p["rule_sha256"])["regime"] == ""


# ══════════════════════════════════════════════════════════════════════════
# builder/v3: nightly batches until the grammar is exhausted; the NSE archive gate
# ══════════════════════════════════════════════════════════════════════════
def _fake_runner(calls):
    def runner(r, bid):
        calls.append(bid)
        doc = B.Builder(r).verify_frozen(bid)
        return {"candidates": len(doc["candidates"]), "discovery_passers": 0, "shuffle_passers": 0,
                "validation_tested": 0, "validation_passers": 0, "final_looks": 0, "final_confirmed": 0,
                "proven": [], "n_disc": 1, "n_proof": 1, "v": 0.0, "best_discovery_dsr": {}, "planted": {},
                "rows": [], "windows": {}}
    return runner


def test_nightly_job_runs_batches_up_to_the_budget():
    from datetime import datetime
    root = os.path.join(_TMP, "night_budget")
    shutil.rmtree(root, ignore_errors=True)
    calls = []
    snap = lambda: {"source": "test", "end": 1}                     # noqa: E731
    t = datetime(2026, 11, 17, 2, 30)
    with patch.object(settings, "builder_enabled", False):
        assert B.nightly_job(now=t, root=root)["skipped"].startswith("BUILDER_ENABLED")
        assert B.nightly_job_locked(now=t, root=root)["skipped"].startswith("BUILDER_ENABLED")
        assert not os.path.exists(root)
    with patch.object(settings, "builder_enabled", True), patch.object(settings, "builder_night_batches", 3):
        fresh = B.Builder(root)
        fresh.ensure_genesis()
        before = B.grammar_progress(fresh)
        assert before["grammar"] == CUR_G and before["total"] == 4 * sum(G.grammar_sizes(CUR_G).values()) == CUR_TOTAL
        assert set(before["per_agent"]) == set(G.AGENTS) and 0 < before["undrawn"] < before["total"]
        out = B.nightly_job(now=t, root=root, runner=_fake_runner(calls), snapshot_fn=snap)
        night = out["night"]
        assert out["status"] == "complete" and night["batches"] == [FIRST, SECOND, THIRD] == calls, out
        assert night["batches_run"] == 3 and night["stopped"].startswith("night budget (3")
        assert sorted(night["results"]) == [FIRST, SECOND, THIRD] and isinstance(night["proven"], list)
        assert night["n_used"] >= V3_N and all("discovery_passers" in r for r in night["results"].values())
        st = B.Builder(root).state()
        # each batch was frozen after the one before was ingested: N grows batch by batch, no key twice
        assert [st["batches"][b_]["n_before"] for b_ in (FIRST, SECOND, THIRD)] == [V3_N, V3_N + BATCH, V3_N + 2 * BATCH]
        assert st["evaluated"] == SEED_EVAL + 3 * BATCH and sorted(st["results"])[-3:] == [FIRST, SECOND, THIRD]
        keys = [c["key"] for b_ in (FIRST, SECOND, THIRD)
                for c in json.loads(B.Builder(root).candidates_path(b_).read_text())["candidates"]]
        assert len(keys) == len(set(keys)) == 3 * BATCH
        # progress to "all tested" is visible: undrawn sentences, total and per agent, in the night record and the API
        assert night["undrawn"]["undrawn"] == before["undrawn"] - 3 * BATCH
        api = B.api_status(root)
        assert api["undrawn"] == night["undrawn"] and api["night_batches"] == 3
        assert sum(v["undrawn"] for v in api["undrawn"]["per_agent"].values()) == api["undrawn"]["undrawn"]
        assert api["last_run"]["night"]["batches_run"] == 3 and api["last_run"]["night"]["batches"] == night["batches"]
        # the next night continues where this one stopped
        out = B.nightly_job(now=t, root=root, runner=_fake_runner(calls), snapshot_fn=snap, max_batches=1)
        assert out["night"]["batches"] == ["0010"] and out["night"]["undrawn"]["undrawn"] == before["undrawn"] - 4 * BATCH


def test_nightly_job_stops_at_0645_market_hours_and_on_a_batch_that_did_not_complete():
    from datetime import datetime
    # builder/v28: batches start from 17:30 IST until 06:45 IST (v3-v27: 02:30 until 05:15)
    assert B.night_window_open(datetime(2026, 11, 17, 2, 30)) and B.night_window_open(datetime(2026, 11, 17, 6, 44))
    assert not B.night_window_open(datetime(2026, 11, 17, 6, 45)) and not B.night_window_open(datetime(2026, 11, 17, 10, 0))
    assert not B.night_window_open(datetime(2026, 11, 17, 15, 46)) and not B.night_window_open(datetime(2026, 11, 17, 17, 29))
    assert B.night_window_open(datetime(2026, 11, 17, 17, 30)) and B.night_window_open(datetime(2026, 11, 17, 23, 59))
    assert B.night_window_open(datetime(2026, 11, 17, 0, 0))
    assert B.eval_end(datetime(2026, 11, 17, 20, 0)) == datetime(2026, 11, 18, 8, 30)
    assert B.eval_end(datetime(2026, 11, 17, 2, 30)) == datetime(2026, 11, 17, 8, 30)
    seen = []

    def one_batch(**kw):
        seen.append(kw)
        return {"status": "complete", "batch": f"b{len(seen)}"}
    times = iter([datetime(2026, 11, 17, 2, 30), datetime(2026, 11, 17, 4, 0), datetime(2026, 11, 17, 6, 44),
                  datetime(2026, 11, 17, 6, 45), datetime(2026, 11, 17, 7, 0)])
    root = os.path.join(_TMP, "night_clock")
    with patch.object(settings, "builder_enabled", True), patch.object(B, "weekly_job", one_batch):
        out = B.nightly_job(root=root, clock=lambda: next(times), max_batches=12)
        assert out["night"]["batches"] == ["b1", "b2", "b3"] and "06:45" in out["night"]["stopped"], out
        # an evaluation's wall-clock limit ends at the next 08:30 IST (never into the 09:00 market-hours guard)
        assert [k["time_limit_s"] for k in seen] == [6 * 3600, 4 * 3600 + 1800, 3600 + 46 * 60]
        assert [k["now"].hour for k in seen] == [2, 4, 6]
        seen.clear()
        out = B.nightly_job(now=datetime(2026, 11, 17, 10, 0), root=root, max_batches=12)      # a trading morning
        assert out["night"]["batches"] == [] and seen == [] and "window closed" in out["night"]["stopped"]
        out = B.nightly_job(now=datetime(2026, 11, 17, 16, 0), root=root, max_batches=12)      # after the close
        assert out["night"]["batches"] == [] and seen == [] and "17:30" in out["night"]["stopped"]
        out = B.nightly_job(now=datetime(2026, 11, 17, 20, 0), root=root, max_batches=2)       # an evening run
        assert out["night"]["batches_run"] == 2 and [k["time_limit_s"] for k in seen] == [12 * 3600 + 1800] * 2
        assert B.nightly_job(root=root, now=datetime(2026, 11, 17, 2, 30), max_batches=0)["night"]["batches"] == []
        # a locked run pauses outside the lock between two batches (a waiting data-layer job goes first), never
        # before the first one, and re-checks the window after the pause
        seen.clear()
        sleeps = []
        times = iter([datetime(2026, 11, 17, 6, 40), datetime(2026, 11, 17, 6, 44), datetime(2026, 11, 17, 6, 45)])
        with patch.object(B, "weekly_job_locked", one_batch), patch.object(B.time, "sleep", sleeps.append):
            out = B.nightly_job(root=root, clock=lambda: next(times), max_batches=12, locked=True)
        assert out["night"]["batches"] == ["b1"] and sleeps == [B.BETWEEN_BATCHES_S] and "06:45" in out["night"]["stopped"]
    # (c) a batch that does not complete ends the night; the pending batch is resumed first the next night
    root = os.path.join(_TMP, "night_fail")
    shutil.rmtree(root, ignore_errors=True)
    calls = []

    def crash(r, bid):
        calls.append(bid)
        raise B.RunFailed("time limit exceeded")
    snap = lambda: {"source": "test", "end": 1}                     # noqa: E731
    t = datetime(2026, 11, 17, 2, 30)
    with patch.object(settings, "builder_enabled", True):
        out = B.nightly_job(now=t, root=root, runner=crash, snapshot_fn=snap, max_batches=5)
        assert out["status"] == "error" and out["night"]["stopped"] == "error" and out["night"]["batches"] == []
        assert calls == [FIRST] and FIRST not in B.Builder(root).state()["results"]
        out = B.nightly_job(now=t, root=root, runner=_fake_runner(calls), snapshot_fn=snap, max_batches=2)
        assert out["night"]["batches"] == [FIRST, SECOND] and calls == [FIRST, FIRST, SECOND]
    # the scheduler's job is the nightly run under the data layer's lock
    import asyncio
    import platform_scheduler as PS
    for res in ({"night": {}}, {"skipped": "BUILDER_ENABLED is off or not PAPER"},
                {"status": "waiting_data", "reason": "x", "night": {"batches_run": 0, "stopped": "waiting_data"}}):
        with patch.object(B, "nightly_job_locked", return_value=res) as m:
            asyncio.run(PS.PlatformScheduler()._builder_nightly())
            assert m.call_count == 1


def test_nightly_job_stops_when_the_grammar_is_exhausted():
    from datetime import datetime
    every = [c for a in G.AGENTS for m in G.MARKET_TYPES for c in G.cell_grammar(a, m, CUR_G)]
    cell = [c for c in every if c.cell == "intraday|RISING"]
    seed = _all_seed_keys()                                      # (an option sentence the seeds did not draw)
    remain = cell[::len(cell) // 25][:25] + [c for c in every if c.cell == "options|FALLING"
                                             and G.never_drawn(c, seed)][:3]
    left = {c.key for c in remain} | {c.v1_key for c in remain if c.v1_key}
    base = ({c.key for c in every} | {c.v1_key for c in every if c.v1_key}) - left      # everything else is drawn
    orig = B.Builder.drawn_keys
    root = os.path.join(_TMP, "night_exhaust")
    shutil.rmtree(root, ignore_errors=True)
    calls = []
    snap = lambda: {"source": "test", "end": 1}                     # noqa: E731
    t = datetime(2026, 11, 17, 2, 30)
    with patch.object(settings, "builder_enabled", True), \
            patch.object(B.Builder, "drawn_keys", lambda self, st=None: orig(self, st) | base):
        b = B.Builder(root)
        b.ensure_genesis()
        assert B.grammar_progress(b)["undrawn"] == 28
        assert B.grammar_progress(b)["per_agent"]["intraday"]["undrawn"] == 25
        out = B.nightly_job(now=t, root=root, runner=_fake_runner(calls), snapshot_fn=snap, max_batches=12)
        night = out["night"]
        assert out["status"] == "grammar_exhausted" == night["stopped"], out
        assert 2 <= night["batches_run"] < 12 and night["undrawn"]["undrawn"] == 0
        assert all(v["undrawn"] == 0 for v in night["undrawn"]["per_agent"].values())
        drawn = [c["key"] for bid in night["batches"]
                 for c in json.loads(B.Builder(root).candidates_path(bid).read_text())["candidates"]]
        assert sorted(drawn) == sorted(c.key for c in remain)          # every remaining sentence once, nothing else
        n_batches = len(B.Builder(root).state()["batches"])
        # nothing is frozen any more: one more night (or one more single batch) changes nothing
        again = B.nightly_job(now=t, root=root, runner=_fake_runner(calls), snapshot_fn=snap, max_batches=12)
        assert again["night"]["batches"] == [] and again["status"] == "grammar_exhausted"
        one = B.weekly_job(now=t, root=root, runner=_fake_runner(calls), snapshot_fn=snap)
        assert one["status"] == "grammar_exhausted" and "batch" not in one and one["undrawn"]["undrawn"] == 0
        assert len(B.Builder(root).state()["batches"]) == n_batches
        assert B.api_status(root)["undrawn"]["undrawn"] == 0


def test_new_v3_batches_wait_for_the_nse_archive_backfill():
    import builder_data as BD
    from datetime import date, timedelta
    d = _data_copy("data_nse", nse_complete=False)
    with patch.dict(os.environ, {"BUILDER_DATA_DIR": d}):
        b = new_builder("wait_nse")
        ns = B.nse_archive_status()
        assert ns["complete"] is False and "not started" in ns["reason"]
        assert "not started" in (B.data_wait_reason(b, "server") or "")
        # the gate belongs to builder/v3 (schedule.data_gates): a v2 / v1 rule does not wait for it
        assert B.data_wait_reason(B.Builder(b.root, B.load_rule(B.RULE_FILE_V2)), "server") is None
        assert B.data_wait_reason(B.Builder(b.root, B.load_rule(B.RULE_FILE)), "server") is None
        assert B.data_wait_reason(b, "lab") is None
        with patch.object(settings, "builder_enabled", True):
            s = B.weekly_job(now=_sat(), root=b.root, source="server")
            assert s["status"] == "waiting_data" and "batch" not in s and "NSE archive" in s["reason"], s
            n = B.nightly_job(now=_sat().replace(hour=2, minute=30), root=b.root, source="server", max_batches=3)
            assert n["night"]["stopped"] == "waiting_data" and n["night"]["batches"] == []
        assert sorted(B.Builder(b.root).state()["batches"]) == ["0001", "0002", "0003", "0004", "0005", "0006"]
        _mark_nse_complete(d)
        bd = BD.Builder(d)
        raw = bd.state_path.read_bytes()
        ns = B.nse_archive_status()
        assert ns == {**ns, "complete": True, "days_pending": 0, "windows_pending": 0, "windows_error": 0,
                      "from": 20120101, "reason": None}
        assert B.data_wait_reason(b, "server") is None

        def edit(fn):
            st = json.loads(raw)
            fn(st)
            bd.state_path.write_text(json.dumps(st))
            return B.nse_archive_status()
        # a calendar day the backfill has not reached
        ns = edit(lambda st: st["days"].pop("20150302"))
        assert not ns["complete"] and ns["days_pending"] == 1 and "20150302" in ns["reason"]
        assert "20150302" in B.data_wait_reason(b, "server")
        # a session whose F&O archive ended in an error (retried by the data layer): not final -> wait
        full = {"cash": "ok", "idx": "ok", "fo": "ok", "poi": "ok", "pvol": "ok", "ban": "ok", "fii": "n/a"}
        ns = edit(lambda st: st["days"].update({"20180105": {**full, "fo": "error:error"}}))
        assert not ns["complete"] and ns["days_pending"] == 1 and "error:error" in ns["reason"]
        # ... a file NSE does not have (an old 404) is final; a session with every set final is complete
        assert edit(lambda st: st["days"].update({"20180105": {**full, "fo": "missing", "ban": "stale"}}))["complete"]
        assert not edit(lambda st: st["days"].update({"20180105": {"cash": "ok", "idx": "ok"}}))["complete"]
        assert not edit(lambda st: st["days"].update({"20180105": {"cash": "error:refused"}}))["complete"]
        # the newest days are re-read by the data layer on every run: they never block
        recent = str(BD.ymd(date.today() - timedelta(days=2)))
        assert edit(lambda st: st["days"].pop(recent, None))["complete"]
        old_edge = str(BD.ymd(date.today() - timedelta(days=B.NSE_GATE_LAG_DAYS + 2)))
        assert not edit(lambda st: st["days"].pop(old_edge))["complete"]
        # feed windows: one never fetched blocks; one whose last answer was an error is reported, not waited for
        ns = edit(lambda st: st["windows"].pop("deals:bulk:2015Q1"))
        assert not ns["complete"] and ns["windows_pending"] == 1 and "deals:bulk:2015Q1" in ns["reason"]
        ns = edit(lambda st: st["windows"].update({"mcwb:201203": {"status": "error:not zip", "at": 20261101}}))
        assert ns["complete"] and ns["windows_error"] == 1 and ns["windows_pending"] == 0
        ns = edit(lambda st: st["windows"].update({"ev:fr:201405": {"status": "missing", "at": 20261101}}))
        assert ns["complete"] and ns["windows_error"] == 0
        # read-only: the data layer's state file is never written by the gate
        bd.state_path.write_bytes(raw)
        m0 = bd.state_path.stat().st_mtime_ns
        assert B.nse_archive_status()["complete"] and bd.state_path.stat().st_mtime_ns == m0
        assert bd.state_path.read_bytes() == raw


def test_server_cash_and_futures_readers_match_the_one_shot_reference_at_any_chunk_size():
    """The memory-light readers (chunked cash table, per-file futures rows) return exactly what the one-shot readers
    returned - on dashed dates, padded lower-case names, duplicate rows and a junk number - and the daily panel does
    not depend on where the chunks are cut (the snapshot process died at its address-space limit on the one-shot
    read at full scale)."""
    import glob
    import pandas as pd
    root = os.path.join(_TMP, "readers")
    SP.make_synthetic_tree(root, start=20250102, end=20261109, n_stocks=5, seed=9)
    p = os.path.join(root, "nse", "delivery.csv.gz")
    df = pd.read_csv(p, dtype=str)
    df.loc[df.index[::7], "date"] = df.loc[df.index[::7], "date"].map(lambda x: f"{x[:4]}-{x[4:6]}-{x[6:]}")
    df.loc[df.index[::5], "symbol"] = df.loc[df.index[::5], "symbol"].map(lambda x: " " + x.lower() + " ")
    df = pd.concat([df, df.iloc[[3, 3, 10, len(df) - 1]]], ignore_index=True)   # duplicates, one far from its twin
    df.loc[20, "volume"] = "n/a"
    df.to_csv(p, index=False, compression="gzip")

    def reference():                                   # the reader before the rewrite, verbatim
        d = pd.read_csv(p, dtype={"symbol": str, "bars_symbol": str},
                        usecols=["date", "symbol", "open", "high", "low", "close", "prev_close", "volume", "deliv_pct"])
        d["date"] = d["date"].astype(str).str.replace("-", "").astype(np.int64)
        for k in ("open", "high", "low", "close", "prev_close", "volume", "deliv_pct"):
            d[k] = pd.to_numeric(d[k], errors="coerce")
        d["symbol"] = d["symbol"].str.strip().str.upper()
        return d.drop_duplicates(["symbol", "date"], keep="last")

    def norm(d):
        return d.sort_values(["symbol", "date"]).reset_index(drop=True)

    def panel(chunk, tag):
        old_chunk, old_cache = SP.DELIVERY_CHUNK, os.environ["BUILDER_CACHE_DIR"]
        SP.DELIVERY_CHUNK = chunk
        os.environ["BUILDER_CACHE_DIR"] = os.path.join(_TMP, "cache_readers_" + tag)
        try:
            src = SP.ServerSource(root)
            return norm(src._delivery_frame()), src.daily_panel(), src._fut_parts()
        finally:
            SP.DELIVERY_CHUNK, os.environ["BUILDER_CACHE_DIR"] = old_chunk, old_cache
    ref = norm(reference())
    assert len(ref) == len(df) - 4 and ref["volume"].isna().sum() == 1
    frames = {}
    for chunk, tag in ((SP.DELIVERY_CHUNK, "big"), (7, "seven"), (1, "one")):
        a, (P, extra), fut = panel(chunk, tag)
        pd.testing.assert_frame_equal(ref, a[list(ref.columns)], check_dtype=False)
        frames[tag] = (P, extra, fut)
    P0, e0, f0 = frames["big"]
    assert len(P0.syms) == 5 and P0.c.shape[1] == len(set(ref["date"]))
    for tag in ("seven", "one"):
        P1, e1, _f = frames[tag]
        assert list(P0.syms) == list(P1.syms) and np.array_equal(P0.cal, P1.cal)
        for k in ("o", "h", "l", "c", "v", "member", "fo"):
            x, y = np.asarray(getattr(P0, k)), np.asarray(getattr(P1, k))
            assert x.shape == y.shape and np.array_equal(x, y, equal_nan=(x.dtype.kind == "f")), (tag, k)
        for k in ("dp", "doi"):
            assert np.array_equal(e0[k], e1[k], equal_nan=True), (tag, k)
    # official closes land in the right cell (unadjusted data: no corporate action in the synthetic tree)
    row = ref[(ref["symbol"] == P0.syms[2]) & (ref["date"] == int(P0.cal[40]))].iloc[0]
    assert abs(float(P0.c[2, 40]) - float(row["close"])) < 1e-9 and abs(float(P0.v[2, 40]) - float(row["volume"])) < 1e-6
    # futures rows: the per-file numeric reader == the one-shot string reader
    parts = [pd.read_csv(q, usecols=["date", "symbol", "expiry", "instrument", "oi"], dtype=str)
             for q in sorted(glob.glob(os.path.join(root, "nse", "fo_parts", "fut", "*.csv.gz")))]
    r = pd.concat(parts, ignore_index=True)
    assert len(r) == len(f0) and len(f0) > 1000
    assert np.array_equal(r["date"].str.replace("-", "").astype(np.int64).to_numpy(), f0["day"].to_numpy())
    assert np.array_equal(r["expiry"].str.replace("-", "").astype(np.int64).to_numpy(), f0["exp"].to_numpy())
    assert np.array_equal(pd.to_numeric(r["oi"], errors="coerce").fillna(0.0).to_numpy(), f0["oi"].to_numpy())
    assert list(r["symbol"].str.strip().str.upper()) == list(f0["symbol"]) and list(r["instrument"]) == list(f0["instrument"])


def test_snapshot_process_gets_its_own_memory_limit_and_single_threaded_libraries():
    """The snapshot process takes BUILDER_SNAPSHOT_MEM_MB (not the 4,096 MB default it died at) and both child
    processes run one thread per numeric library with two malloc arenas (RLIMIT_AS counts their reservations)."""
    import subprocess
    assert settings.builder_snapshot_mem_mb == 6144 and B.snapshot_mem_mb() == 6144
    for k in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
        assert B.PROCESS_ENV[k] == "1"
    assert B.PROCESS_ENV["MALLOC_ARENA_MAX"] == "2"
    seen = {}

    class P:
        returncode, stderr = 1, "x" * 3000 + "MemoryError: the end"

    def fake_run(cmd, **kw):
        seen["cmd"], seen["env"] = cmd, kw["env"]
        return P()
    real, old = subprocess.run, settings.builder_snapshot_mem_mb
    subprocess.run = fake_run
    try:
        settings.builder_snapshot_mem_mb = 5000
        root = Path(_TMP) / "snaproot"
        root.mkdir(exist_ok=True)
        try:
            B.snapshot_process(root, "server")
            raise AssertionError("a failed snapshot process must raise")
        except B.RunFailed as exc:
            assert "MemoryError: the end" in str(exc) and len(str(exc)) > 1000     # enough of the traceback is kept
        assert seen["cmd"][seen["cmd"].index("--mem-mb") + 1] == "5000"
        assert all(seen["env"][k] == v for k, v in B.PROCESS_ENV.items())
        try:
            B.snapshot_process(root, "server", mem_mb=3000)
        except B.RunFailed:
            pass
        assert seen["cmd"][seen["cmd"].index("--mem-mb") + 1] == "3000"
    finally:
        subprocess.run, settings.builder_snapshot_mem_mb = real, old


def _bars(rows, t0=555):
    """rows = [(o, h, l, c)] one per minute from t0 (09:15)."""
    tt = [t0 + i for i in range(len(rows))]
    o, h, l, c = ([r[i] for r in rows] for i in range(4))
    return tt, o, h, l, c, [1000] * len(rows)


def test_v4_trailing_stop_walk_long_and_short():
    day = 20250102
    # long, trail 1%: entry 100 at the 09:15 open; best rises to 110 (stop 108.9); bar 4 touches 108.5 -> filled 108.9
    tt, o, h, l, c, v = _bars([(100, 101, 99.5, 100.5), (100.5, 105, 100, 104.5), (104.5, 110, 104, 109.5),
                               (109.5, 109.8, 108.5, 109)])
    r = BE.walk_session(tt, o, h, l, c, v, +1, (555, "trail", 0.01), day)
    assert r[0] == 100 and abs(r[1] - 108.9) < 1e-9 and r[3] == "stop", r
    # the stop is checked before it moves inside a bar: bar 1's low 99.5 is above the first stop (99), no exit
    assert r[2] != BE._hm(555)
    # a bar that opens through the stop fills at its open (gap), not at the stop
    tt, o, h, l, c, v = _bars([(100, 110, 100, 109), (105, 106, 104, 105)])
    r = BE.walk_session(tt, o, h, l, c, v, +1, (555, "trail", 0.01), day)
    assert r[1] == 105 and r[3] == "stop", r
    # short, trail 1%: entry 100, best falls to 90 (stop 90.9); a high of 91 touches it -> 90.9
    tt, o, h, l, c, v = _bars([(100, 100.5, 95, 95.5), (95.5, 95.9, 90, 90.5), (90.5, 91, 90.2, 90.8)])
    r = BE.walk_session(tt, o, h, l, c, v, -1, (555, "trail", 0.01), day)
    assert abs(r[1] - 90.9) < 1e-9 and r[3] == "stop", r
    # no touch all day: out at the 15:15 square-off
    tt, o, h, l, c, v = _bars([(100, 100.2, 99.8, 100)] * (BE.SQUARE_MIN - 555 + 5))
    r = BE.walk_session(tt, o, h, l, c, v, +1, (555, "trail", 0.01), day)
    assert r[3] == "time" and r[2] == BE._hm(BE.SQUARE_MIN), r


def test_v4_breakeven_trail_arms_only_after_the_move_and_never_below_entry():
    day = 20250102
    # trail_be 1%: before +1% the stop stays at 99 (initial); price goes to 100.8 then 99.2 -> no exit (99 not touched)
    rows = [(100, 100.8, 99.6, 100.5), (100.5, 100.6, 99.2, 99.5), (99.5, 99.7, 98.9, 99.0)]
    tt, o, h, l, c, v = _bars(rows)
    r = BE.walk_session(tt, o, h, l, c, v, +1, (555, "trail_be", 0.01), day)
    assert abs(r[1] - 99.0) < 1e-9 and r[3] == "stop", r              # the initial stop, not a trailed one
    # plain trail on the same bars trails from bar 1: best 100.8 -> stop 99.792, touched by 99.2 in bar 2
    r = BE.walk_session(tt, o, h, l, c, v, +1, (555, "trail", 0.01), day)
    assert abs(r[1] - 100.8 * 0.99) < 1e-9, r
    # once +1% is reached (best 101), the stop is max(best*0.99, entry) = 100: a dip to 99.9 exits at entry
    tt, o, h, l, c, v = _bars([(100, 101, 99.8, 100.8), (100.8, 100.9, 99.9, 100.1)])
    r = BE.walk_session(tt, o, h, l, c, v, +1, (555, "trail_be", 0.01), day)
    assert r[1] == 100 and r[3] == "stop", r


def test_v4_scalping_trail_has_a_time_limit():
    day = 20250102
    tt, o, h, l, c, v = _bars([(100, 100.1, 99.9, 100)] * 60)
    r = BE.walk_session(tt, o, h, l, c, v, +1, (555, "trail_min", 0.005, 30), day)
    assert r[3] == "time" and r[2] == BE._hm(555 + 30), r
    r = BE.walk_session(tt, o, h, l, c, v, +1, (555, "trail_be_min", 0.005, 30), day)
    assert r[3] == "time" and r[2] == BE._hm(555 + 30), r


def test_bg4_is_bg3_plus_trailing_sentences_with_new_keys():
    assert G.VERSIONS.index(G.GRAMMAR_VERSION) >= G.VERSIONS.index("bg5") and G.grammar_sha256("bg3") == \
        json.loads((HERE / "builder_rule_v3.json").read_text())["grammar"]["sha256"]
    for a in G.AGENTS:
        g3, g4 = G.grammar(a, "bg3"), G.grammar(a, "bg4")
        assert g4[:len(g3)] == g3, a                                    # bg3 byte for byte, in order
        extra = g4[len(g3):]
        if a not in G.TRAIL_EXITS:
            assert extra == [], a
            continue
        assert extra and all(r[5] in G.TRAIL_EXITS[a] for r in extra)
        assert all(r[0] == "STOCKS" and G.BLOCK[r[2]].grid == "minute" for r in extra)
        assert len(extra) == len(set(map(repr, extra))) and len(extra) % len(G.TRAIL_EXITS[a]) == 0
    assert G.grammar_sizes("bg4") == {"intraday": 2720, "scalping": 1196, "swing": 2055, "options": 576,
                                      "futures": 750}
    tr = [c for c in G.cell_grammar("intraday", "RISING", "bg4") if c.exit[0] in G.TRAIL_KINDS]
    assert tr and all(c.version == "bg4" and c.v1_key is None and json.loads(c.key)[0] == "bg4" for c in tr)
    c = tr[0]
    assert G.Candidate.from_json(c.to_json()) == c and G.never_drawn(c, set()) and not G.never_drawn(c, {c.key})
    assert "trail" in G.describe(c).lower()
    # a bg3 sentence keeps its key under bg4 (no re-test of anything already drawn)
    base = [c for c in G.cell_grammar("intraday", "RISING", "bg4") if c.exit[0] not in G.TRAIL_KINDS]
    assert base == G.cell_grammar("intraday", "RISING", "bg3")


def test_live_builder_agent_accepts_trailing_rules():
    from agents import builder_promoted as BP
    assert set(G.TRAIL_KINDS) <= set(BP.SUPPORTED_EXITS)
    for agent in ("intraday", "scalping"):
        ok = [x for m in G.MARKET_TYPES for x in G.cell_grammar(agent, m, "bg4")
              if x.exit[0] in G.TRAIL_KINDS and BP.supported(x)[0]]
        assert ok, agent
        for c in ok:
            m0 = G.ENTRY_MIN[c.entry]
            want = min(m0 + int(c.exit[2]), BE.SQUARE_MIN) if c.exit[0].endswith("_min") else BE.SQUARE_MIN
            assert BP.exit_deadline_min(c) == want and BP.walk_of(c) == (m0,) + tuple(c.exit), c


def test_rule_v4_pinned_and_v3_unchanged():
    r4 = B.load_rule(B.RULE_FILE_V4)
    assert r4["_sha256"] == B.RULE_SHA256_V4 == hashlib.sha256((HERE / "builder_rule_v4.json").read_bytes()).hexdigest()
    assert r4["version"] == "builder/v4" and r4["supersedes"]["sha256"] == B.RULE_SHA256_V3
    assert r4["grammar"]["version"] == "bg4" and r4["grammar"]["sha256"] == G.grammar_sha256("bg4")
    r3 = B.load_rule(B.RULE_FILE_V3)
    for k in r3:
        if k not in ("version", "written", "supersedes", "grammar", "statement", "_sha256") and \
                not k.startswith("candidate_note"):
            assert r4.get(k) == r3[k], k                                # statistics, schedule, sizing: unchanged


def test_v5_atr_fraction_and_walk():
    # 15 sessions: closes 100, each next session high 102 / low 99 -> TR = max(3, |102-100|, |99-100|) = 3
    prev = [(101.0, 99.0, 100.0)] + [(102.0, 99.0, 100.0)] * 14
    assert abs(BE.atr_fraction(prev, 1.0) - 0.03) < 1e-12 and abs(BE.atr_fraction(prev, 0.5) - 0.015) < 1e-12
    assert BE.atr_fraction(prev[1:], 1.0) is None, "15 sessions needed (14 true ranges)"
    assert abs(BE.atr_fraction([(1, 1, 1)] * 5 + prev, 1.0) - 0.03) < 1e-12, "only the last 15 count"
    # a gap counts: previous close 100, next session 105-104 -> TR = 5
    gap = [(101.0, 99.0, 100.0)] + [(105.0, 104.0, 100.0)] * 14
    assert abs(BE.atr_fraction(gap, 1.0) - 0.05) < 1e-12
    assert BE.atr_fraction([(100.0, 100.0, 100.0)] * 15, 1.0) is None, "zero ATR: no trade"
    for kind, base in G.ATR_BASE.items():
        w = (555, kind, 0.5) + ((30,) if kind.endswith("_min") else ())
        aw = BE.atr_walk(w, prev)
        assert aw[:2] == (555, base) and abs(aw[2] - 0.015) < 1e-12 and aw[3:] == w[3:], aw
        assert BE.atr_walk(w, prev[:3]) is None
    # an ATR walk fills exactly as the bg4 walk at that distance
    tt, o, h, l, c, v = _bars([(100, 101, 99.5, 100.5), (100.5, 105, 100, 104.5), (104.5, 110, 104, 109.5),
                               (109.5, 109.8, 108, 109)])
    a = BE.walk_session(tt, o, h, l, c, v, +1, BE.atr_walk((555, "trail_atr", 1.0 / 3), prev), 20250102)
    b = BE.walk_session(tt, o, h, l, c, v, +1, (555, "trail", 0.01), 20250102)
    assert a == b and a[3] == "stop", (a, b)


def test_bg5_is_bg4_plus_atr_sentences_with_new_keys():
    for a in G.AGENTS:
        g4, g5 = G.grammar(a, "bg4"), G.grammar(a, "bg5")
        assert g5[:len(g4)] == g4, a
        extra = g5[len(g4):]
        if a not in G.ATR_EXITS:
            assert extra == []
            continue
        assert len(extra) == len(g4) - len(G.grammar(a, "bg3")), "one ATR row per bg4 trailing row"
        assert all(r[5] in G.ATR_EXITS[a] for r in extra)
    assert G.grammar_sha256("bg4") == json.loads((HERE / "builder_rule_v4.json").read_text())["grammar"]["sha256"]
    at = [c for c in G.cell_grammar("scalping", "SIDEWAYS", "bg5") if c.exit[0] in G.ATR_KINDS]
    assert at and all(c.version == "bg5" and c.v1_key is None and json.loads(c.key)[0] == "bg5" for c in at)
    assert G.Candidate.from_json(at[0].to_json()) == at[0] and "ATR(14)" in G.describe(at[0])
    assert not (set(c.key for c in at) & set(c.key for c in G.cell_grammar("scalping", "SIDEWAYS", "bg4")))


def test_engine_resolves_atr_walks_from_the_symbols_earlier_sessions():
    E = engine()
    M = E.ctx.minute
    srow = M.stocks[0]
    sym = M.syms[srow]
    parts = E.src.minute_parts(sym)
    index = {int(d): (pi, k) for pi, sd in enumerate(parts) for k, d in enumerate(sd.days.tolist())}
    days = sorted(index)
    reqs, want = [], {}
    for i, t in enumerate([t for t in range(len(E.mcal)) if int(E.mcal[t]) in index][:30]):
        d = int(E.mcal[t])
        walk = (555, "trail_atr", 0.5)
        prev = [x for x in days if x < d and x not in M.special][-(BE.ATR_N + 1):]
        hlc = []
        for x in prev:
            sd = parts[index[x][0]]
            a, b = int(sd.starts[index[x][1]]), int(sd.ends[index[x][1]])
            hlc.append(BE.session_hlc(sd.h[a:b], sd.l[a:b], sd.c[a:b]))
        w2 = BE.atr_walk(walk, hlc)
        if w2 is None:
            want[i] = None
        else:
            sd = parts[index[d][0]]
            a, b = int(sd.starts[index[d][1]]), int(sd.ends[index[d][1]])
            want[i] = BE.walk_session(sd.t[a:b], sd.o[a:b], sd.h[a:b], sd.l[a:b], sd.c[a:b], sd.v[a:b], 1, w2, d)
        reqs.append((i, srow, t, 1, walk))
    got = E.resolve_walks(reqs)
    assert got == want
    assert any(v is None for v in want.values()) and any(v is not None for v in want.values()), \
        "the first sessions have no ATR history (not taken); later ones trade"


def test_rule_v5_pinned_and_v4_unchanged():
    r5 = B.load_rule(B.RULE_FILE_V5)
    assert r5["_sha256"] == B.RULE_SHA256_V5 == \
        hashlib.sha256((HERE / "builder_rule_v5.json").read_bytes()).hexdigest()
    assert r5["version"] == "builder/v5" and r5["supersedes"]["sha256"] == B.RULE_SHA256_V4
    assert r5["grammar"]["version"] == "bg5" and r5["grammar"]["sha256"] == G.grammar_sha256("bg5")
    r4 = B.load_rule(B.RULE_FILE_V4)
    assert r4["_sha256"] == B.RULE_SHA256_V4
    for k in r4:
        if k not in ("version", "written", "supersedes", "grammar", "statement", "_sha256") and \
                not k.startswith("candidate_note"):
            assert r5.get(k) == r4[k], k


def test_live_builder_agent_trades_atr_rules_with_kite_history():
    from datetime import date as _d, datetime as _dt
    from agents import builder_promoted as BP
    assert set(G.ATR_KINDS) <= set(BP.SUPPORTED_EXITS)
    c = [x for x in G.cell_grammar("scalping", "HIGH_VOL", "bg5") if x.exit[0] == "trail_atr_min" and BP.supported(x)[0]]
    assert c and BP.exit_deadline_min(c[0]) == min(G.ENTRY_MIN[c[0].entry] + 30, BE.SQUARE_MIN)
    # prev_sessions_hlc: one Kite call, grouped per day, the day itself and special sessions skipped, last 15 kept
    days = [_d(2026, 10, d) for d in range(1, 31)] + [_d(2026, 11, 2)]
    rows = []
    for i, d in enumerate(days):
        for m in (0, 1):
            rows.append({"date": _dt(d.year, d.month, d.day, 9, 15 + m), "open": 1, "high": 100 + i + m,
                         "low": 90 + i - m, "close": 95 + i + m})

    class _K:
        def get_instrument_tokens(self, syms, ex):
            return {syms[0]: 1}

        def historical_data(self, tok, a, b, iv):
            return rows
    import kite_client
    with patch.object(kite_client, "kite_client", _K()), patch.object(BP, "SPECIAL_SESSIONS", {_d(2026, 10, 30)}):
        out = BP.prev_sessions_hlc("X", _d(2026, 11, 2))
    assert len(out) == 15 and out[-1] == (101 + 28, 89 + 28, 96 + 28), out[-1]     # 29 Oct (30 Oct special)


class _P6:
    """A tiny daily panel (rows = symbols) for the bg6 signal tests."""

    def __init__(self, c, v=None, h=None, l=None, excl=None):
        import numpy as np
        self.c = np.asarray(c, float)
        self.h = self.c * 1.001 if h is None else np.asarray(h, float)
        self.l = self.c * 0.999 if l is None else np.asarray(l, float)
        self.o = self.c.copy()
        self.v = np.ones_like(self.c) * 1000 if v is None else np.asarray(v, float)
        self.cal = np.arange(20200101, 20200101 + self.c.shape[1], dtype=np.int64)
        self.excl = excl or {}

    @property
    def shape(self):
        return self.c.shape


class _C6:
    def __init__(self, P):
        self.daily = P
        self._c = {}

    def d(self, name):
        if "d:" + name in self._c:
            return self._c["d:" + name]
        from stratlab import datagen_features as F
        P = self.daily
        return {"ret5": lambda: P.c / F.lag(P.c, 5) - 1.0, "ret20": lambda: P.c / F.lag(P.c, 20) - 1.0,
                "vr": lambda: P.v / F.trailing_mean(P.v, 20, 15)}[name]()


def test_bg6_price_history_signals():
    import numpy as np
    T_ = 300
    base = np.full(T_, 100.0)
    # short-term reversal: -10 % over 5 sessions at t=50 (losers x=8 %: long), +13 % at t=100 (winners x=12 %: short)
    c = base.copy()
    c[46:51] = [98, 96, 94, 92, 90]
    c[51:96] = 90
    c[96:101] = [93, 96, 99, 101, 102]
    c[101:] = 102
    trig, side, _r, _h = BE.r_st_reversal(_C6(_P6([c])), 0.08, "losers")
    assert side[0, 50] == 1 and trig[0, 50] and not trig[0, 45]
    trig, side, _r, _h = BE.r_st_reversal(_C6(_P6([c])), 0.12, "winners")
    assert trig[0, 100] and side[0, 100] == -1 and trig.sum() == 1 + int(trig[0, 99])
    # ... but not while a corporate-action day lies in the 6-session window
    P = _P6([c], excl={0: [int(_P6([c]).cal[48])]})
    assert not BE.r_st_reversal(_C6(P), 0.08, "losers")[0][0, 50]
    assert BE.ca_clean(P, 6)[0, 54] and not BE.ca_clean(P, 6)[0, 53]
    # 52-week high: a steady rise is always at its high once 200 sessions exist; a fall 5 % below is not (x = 3 %)
    up = 100 * 1.001 ** np.arange(T_)
    t6, s6, _r, _h = BE.r_high52(_C6(_P6([up])), 0.03)
    assert not t6[0, :199].any() and t6[0, 260] and s6[0, 260] == 1
    dn = up.copy()
    dn[280:] = up[279] * 0.95
    assert not BE.r_high52(_C6(_P6([dn])), 0.03)[0][0, 285] and BE.r_high52(_C6(_P6([dn])), 0.01)[0][0, 270]
    # 12-1 momentum: +60 % between 252 and 21 sessions ago
    m = np.full(T_, 100.0)
    m[20:] = np.linspace(100, 160, T_ - 20)
    t7 = BE.r_mom12_1(_C6(_P6([m])), 0.5)[0]
    assert not t7[0, :252].any() and t7[0, 299] == (m[299 - 21] / m[299 - 252] - 1 >= 0.5)
    # 200-day cross on volume: below the mean for 230 sessions, a jump above on 3x volume at t=250
    x = np.full(T_, 100.0)
    x[200:250] = 95
    x[250:] = 110
    v = np.full(T_, 1000.0)
    v[250] = 3000
    t8, s8, _r, _h = BE.r_ma200(_C6(_P6([x], v=[v])), 2.0, "up")
    assert t8[0, 250] and s8[0, 250] == 1 and t8.sum() == 1
    assert not BE.r_ma200(_C6(_P6([x], v=[v * 0 + 1000])), 2.0, "up")[0].any(), "the volume filter"
    # 20-day breakout / breakdown on volume
    b = np.full(T_, 100.0)
    b[120] = 104
    b[200] = 95
    v2 = np.full(T_, 1000.0)
    v2[[120, 200]] = 3000
    P = _P6([b], v=[v2], h=[b * 1.001], l=[b * 0.999])
    assert BE.r_breakout20(_C6(P), 2.5, "up")[0][0, 120] and BE.r_breakout20(_C6(P), 2.5, "up")[0].sum() == 1
    t9, s9, _r, _h = BE.r_breakout20(_C6(P), 1.5, "down")
    assert t9[0, 200] and s9[0, 200] == -1 and t9.sum() == 1


def test_bg6_is_bg5_plus_new_daily_blocks():
    for a in G.AGENTS:
        g5, g6 = G.grammar(a, "bg5"), G.grammar(a, "bg6")
        assert g6[:len(g5)] == g5, a
        extra = g6[len(g5):]
        assert all(r[2] in G.BG6_BLOCKS for r in extra)
        assert len(extra) == {"swing": 960, "futures": 180}.get(a, 0), (a, len(extra))
    assert 4 * sum(G.grammar_sizes("bg6").values()) == 36692 == 32132 + 4 * (960 + 180)
    fut = {r[2] for r in G.grammar("futures", "bg6")[len(G.grammar("futures", "bg5")):]}
    assert fut == {"st_rev_winners", "ma200_down", "breakdown20"}, "futures: the short-side blocks only"
    for v in ("bg1", "bg2", "bg3", "bg4", "bg5"):
        assert not any(r[2] in G.BG6_BLOCKS for a in G.AGENTS for r in G.grammar(a, v)), v
    sw = [c for c in G.cell_grammar("swing", "FALLING", "bg6") if c.block in G.BG6_BLOCKS]
    assert all(c.version == "bg6" and c.v1_key is None and json.loads(c.key)[0] == "bg6" for c in sw)
    assert {c.size for c in sw if c.block == "high52"} == {""} and {c.size for c in sw if c.block == "breakdown20"} == {"c10"}
    assert G.Candidate.from_json(sw[0].to_json()) == sw[0] and "5 sessions" in G.describe(sw[0])
    assert all(G.BLOCK[b].fn.startswith("be:") and G.BLOCK[b].fn[3:] in BE.EXTRA for b in G.BG6_BLOCKS)


def test_pending_daily_entries_equal_the_engines_next_session_plan():
    """Live support parity: the entries pending_daily computes on data cut at day D are exactly the trades the
    engine itself plans to enter at D+1 once D+1's data exists (same symbols, same sides, same order)."""
    E = engine()
    picks = [("SIDEWAYS", "high52", (("x", 0.03),)), ("HIGH_VOL", "st_rev_winners", (("x", 0.08), ("mode", "winners"))),
             ("HIGH_VOL", "vix_high_losers", ()), ("SIDEWAYS", "nr7_up", (("p", 0.5),))]
    checked = 0
    for mt, blk, params in picks:
        c = [x for x in G.cell_grammar("swing", mt, "bg7") if x.block == blk and x.params == params
             and x.exit == ("hold", 5) and x.universe == "TOP500"][0]
        days = sorted({int(t) for t in E.signals(c)["t"].tolist()})
        for t in days[len(days) // 3::max(1, len(days) // 5)][:4]:
            if t + 1 >= len(E.dcal):
                continue
            D, D1 = int(E.dcal[t]), int(E.dcal[t + 1])
            ED = BE.Engine(SP.ServerSource(syn_root(), upto=D))
            assert int(ED.dcal[-1]) == D
            held = {x[1] for x in BE.run_jobs(ED, [BE.Job("k", c, None, 0, D, False)])["k"]["trades"]
                    if x[-1] == "window_end"}
            pend = ED.pending_daily(c, ED.signals(c), held)
            EN = BE.Engine(SP.ServerSource(syn_root(), upto=D1))
            got = [(x[1], int(x[3])) for x in BE.run_jobs(EN, [BE.Job("k", c, None, 0, D1, False)])["k"]["trades"]
                   if int(x[2]) == D1]
            assert sorted(got) == sorted((p[0], p[1]) for p in pend), (blk, D, pend, got)
            checked += bool(pend)
    assert checked >= 4, "the check must cover days that actually have entries"


def test_live_time_and_vwap_exits_match_the_engine():
    """bld_promoted's walk_of for "time" (14:30 / 15:15), "signal" and "signal_min" (VWAP) exits, walked on the day's
    1-minute bars, gives the engine's own entry and exit prices for every planned trade."""
    from agents import builder_promoted as BP
    E = engine()
    M = E.ctx.minute
    n = 0
    for agent, kinds in (("intraday", ("time", "signal")), ("scalping", ("signal_min",))):
        for ex_kind in kinds:
            cs = [c for m in G.MARKET_TYPES for c in G.cell_grammar(agent, m, "bg6")
                  if c.block == "gap_fade" and c.exit[0] == ex_kind and BP.supported(c)[0]]
            assert cs, (agent, ex_kind)
            for c in cs[:6]:
                rows = E.plan(c, E.signals(c), int(E.mcal[0]), int(E.mcal[-1]))
                walks = E.resolve_walks([(k, r[0], r[1], r[2], r[9]) for k, r in enumerate(rows) if r[9] is not None])
                for k, (s_, t, side, _e, _x, pin, pout, _fi, _xl, walk) in enumerate(rows[:15]):
                    sym, d = M.syms[s_], int(E.mcal[t])
                    parts = E.src.minute_parts(sym)
                    hit = [(sd, i) for sd in parts for i, dd in enumerate(sd.days.tolist()) if int(dd) == d]
                    sd, i = hit[0]
                    a, b = int(sd.starts[i]), int(sd.ends[i])
                    live = BE.walk_session(sd.t[a:b], sd.o[a:b], sd.h[a:b], sd.l[a:b], sd.c[a:b], sd.v[a:b], side,
                                           BP.walk_of(c), d)
                    if walk is None:                         # a time exit: the engine's panel prices
                        assert live is not None and abs(live[0] - pin) < 1e-9 and abs(live[1] - pout) < 1e-9, \
                            (c.exit, sym, d, live, pin, pout)
                    else:
                        assert live == walks[k], (c.exit, sym, d, live, walks[k])
                    assert BP.exit_deadline_min(c) >= G.ENTRY_MIN[c.entry]
                    n += 1
    assert n >= 30, n


def test_live_early_exit_equals_the_engines_walk():
    """bld_promoted checks stop / target / trail / VWAP exits EVERY MINUTE (18 Dec 2026): early_exit on the completed
    bars of the moment is either nothing yet or exactly the engine's whole-session exit (same price, same bar), never
    before that bar has completed; at the end of the day it finds every non-time exit the engine books. 400 random
    sessions x every exit kind x every minute."""
    from datetime import date as _date
    from agents import builder_promoted as BP
    rng = np.random.default_rng(18122026)
    day = _date(2026, 12, 18)
    walks = [("bracket", 0.005, 2.0), ("bracket_min", 0.003, 3.0, 30), ("signal",), ("signal_min", 0, 30),
             ("trail", 0.005), ("trail", 0.01), ("trail_be", 0.005), ("trail_min", 0.003, 30), ("trail_be_min", 0.005, 30)]
    n_hit = n_chk = 0
    for _ in range(400):
        tt = np.arange(555, 930)
        if rng.random() < 0.2:                               # a few missing minutes
            tt = np.sort(rng.choice(tt, size=len(tt) - 5, replace=False))
        c = 100 * np.exp(np.cumsum(rng.normal(0, 0.0015, len(tt))))
        o = np.r_[100.0, c[:-1]] * np.exp(rng.normal(0, 0.0005, len(tt)))
        h = np.maximum(o, c) * (1 + np.abs(rng.normal(0, 0.0008, len(tt))))
        l = np.minimum(o, c) * (1 - np.abs(rng.normal(0, 0.0008, len(tt))))
        v = rng.integers(100, 5000, len(tt)).astype(float)
        bars = {"tt": tt, "o": o, "h": h, "l": l, "c": c, "v": v}
        m0 = int(rng.choice([555, 560, 570, 585, 660, 870]))
        for w in walks:
            walk = (m0,) + w
            side = int(rng.choice([1, -1]))
            full = BE.walk_session(tt, o, h, l, c, v, side, walk, 20261218)
            first = None
            for now in range(m0, 931):
                e = BP.early_exit(bars, walk, now, side, day)
                if e is None:
                    continue
                assert full is not None and full[3] != "time" and e == full, (walk, side, now, e, full)
                hh, mm = divmod(int(now), 60)
                assert int(full[2].replace(":", "") if isinstance(full[2], str) else full[2]) < hh * 100 + mm, \
                    (walk, now, full)                        # the exit bar completed before the check
                first = now if first is None else first
                n_chk += 1
            if full is not None and full[3] != "time":
                assert first is not None, (walk, side, full)
                n_hit += 1
    assert n_hit >= 500 and n_chk >= 5000, (n_hit, n_chk)


def test_rule_v6_pinned_and_v5_unchanged():
    r6 = B.load_rule(B.RULE_FILE_V6)
    assert r6["_sha256"] == B.RULE_SHA256_V6 == hashlib.sha256((HERE / "builder_rule_v6.json").read_bytes()).hexdigest()
    assert r6["version"] == "builder/v6" and r6["supersedes"]["sha256"] == B.RULE_SHA256_V5
    assert r6["grammar"]["version"] == "bg6" and r6["grammar"]["sha256"] == G.grammar_sha256("bg6")
    r5 = B.load_rule(B.RULE_FILE_V5)
    for k in r5:
        if k not in ("version", "written", "supersedes", "grammar", "statement", "_sha256") and \
                not k.startswith("candidate_note"):
            assert r6.get(k) == r5[k], k


def test_bg7_mean_reversion_signals():
    import numpy as np
    T_ = 260
    up = 100 * 1.002 ** np.arange(T_)                      # a steady uptrend: above its 200-day mean
    # RSI(2): two sharp down days after a rise -> RSI(2) near 0; flat -> 50
    c = up.copy()
    c[240], c[241] = c[239] * 0.97, c[239] * 0.94
    r = BE.rsi2([c])
    assert r[0, 241] < 5 and r[0, 230] > 90 and abs(BE.rsi2([np.full(10, 5.0)])[0, 9] - 50.0) < 1e-9
    t, sd, _r, _h = BE.r_rsi2_dip(_C6(_P6([c])), 5.0)
    assert t[0, 241] and sd[0, 241] == 1 and not t[0, 230]
    down = 100 * 0.998 ** np.arange(T_)
    down[240], down[241] = down[239] * 0.97, down[239] * 0.94
    assert not BE.r_rsi2_dip(_C6(_P6([down])), 5.0)[0][0, 241], "below the 200-day mean: no trade"
    # IBS: close at the day's low inside the uptrend
    h, l = up * 1.01, up * 0.99
    cc = up.copy()
    cc[250] = l[250] + 0.05 * (h[250] - l[250])
    t2 = BE.r_ibs_low(_C6(_P6([cc], h=[h], l=[l])), 0.1)[0]
    assert t2[0, 250] and not t2[0, 249]
    # down streak: 3 lower closes in a row (not 2) above the mean
    d = up.copy()
    d[245:248] = [d[244] * 0.995, d[244] * 0.99, d[244] * 0.985]
    t3 = BE.r_down_streak(_C6(_P6([d])), 3)[0]
    assert t3[0, 247] and not t3[0, 246] and not BE.r_down_streak(_C6(_P6([d])), 4)[0][0, 247]
    # NR7 with the close high in the range
    hh, ll = up * 1.02, up * 0.98
    hh[200], ll[200] = up[200] * 1.002, up[200] * 0.999
    c4 = up.copy()
    c4[200] = ll[200] + 0.9 * (hh[200] - ll[200])
    t4 = BE.r_nr7_up(_C6(_P6([c4], h=[hh], l=[ll])), 0.75)[0]
    assert t4[0, 200] and t4.sum() >= 1 and not t4[0, 199]
    # gap up that holds (close >= open), and one that fades
    c5 = np.full(T_, 100.0)
    o5 = c5.copy()
    o5[100], c5[100] = 104.0, 105.0
    o5[150], c5[150] = 106.0, 101.0
    P5 = _P6([c5])
    P5.o = np.asarray([o5])
    t5 = BE.r_gap_up_hold(_C6(P5), 0.03)[0]
    assert t5[0, 100] and not t5[0, 150] and t5.sum() == 1
    # the SELL side: the mirror images inside a downtrend
    dn = 100 * 0.998 ** np.arange(T_)
    sp = dn.copy()
    sp[240], sp[241] = sp[239] * 1.03, sp[239] * 1.06
    t6, s6, _r, _h = BE.r_rsi2_spike(_C6(_P6([sp])), 5.0)
    assert t6[0, 241] and s6[0, 241] == -1 and not BE.r_rsi2_spike(_C6(_P6([c])), 5.0)[0][0, 241]
    hd, ld = dn * 1.01, dn * 0.99
    ch = dn.copy()
    ch[250] = ld[250] + 0.95 * (hd[250] - ld[250])
    t7, s7, _r, _h = BE.r_ibs_high(_C6(_P6([ch], h=[hd], l=[ld])), 0.1)
    assert t7[0, 250] and s7[0, 250] == -1 and not t7[0, 249]
    us = dn.copy()
    us[245:248] = [us[244] * 1.005, us[244] * 1.01, us[244] * 1.015]
    t8 = BE.r_up_streak(_C6(_P6([us])), 3)
    assert t8[0][0, 247] and t8[1][0, 247] == -1 and not t8[0][0, 246]
    h9, l9 = dn * 1.02, dn * 0.98
    h9[200], l9[200] = dn[200] * 1.002, dn[200] * 0.999
    c9 = dn.copy()
    c9[200] = l9[200] + 0.1 * (h9[200] - l9[200])
    t9, s9, _r, _h = BE.r_nr7_down(_C6(_P6([c9], h=[h9], l=[l9])), 0.75)
    assert t9[0, 200] and s9[0, 200] == -1
    c10, o10 = np.full(T_, 100.0), np.full(T_, 100.0)
    o10[100], c10[100] = 96.0, 95.0
    o10[150], c10[150] = 94.0, 99.0
    P10 = _P6([c10])
    P10.o = np.asarray([o10])
    t10, s10, _r, _h = BE.r_gap_down_hold(_C6(P10), 0.03)
    assert t10[0, 100] and s10[0, 100] == -1 and not t10[0, 150] and t10.sum() == 1
    # index blocks on NIFTY 50 (one signal row) and the 14:30 momentum block
    class _N:
        pass
    PN = _P6([up])
    PN.nifty = {"o": up.copy(), "c": c.copy()}
    PN.vix = {"c": np.full(T_, 15.0)}
    tn = BE.r_idx_rsi2(_C6(PN), 5.0, "dip")
    assert tn[0].shape == (1, T_) and tn[0][0, 241] and tn[1][0, 241] == 1
    PN.cal = np.array([20250100 + (i // 21) * 100 + (i % 21) + 1 for i in range(T_)], dtype=np.int64)
    tm = BE.r_idx_tom(_C6(PN))[0][0]
    assert tm[20] and tm[41] and not tm[19] and not tm[T_ - 1], "the last session of each month (never the last row)"
    go = np.full(T_, 100.0)
    go2 = go.copy()
    go2[100] = 101.0                                     # opens 1 % up, closes at 101.5 >= open
    PN.nifty = {"o": go2, "c": np.where(np.arange(T_) == 100, 101.5, go)}
    tg = BE.r_idx_gap_hold(_C6(PN), 0.01, "up")
    assert tg[0][0, 100] and tg[0].sum() == 1 and not BE.r_idx_gap_hold(_C6(PN), 0.01, "down")[0][0, 100]
    assert BE.r_idx_gap_hold(_C6(PN), 0.01, "down")[0][0, 101], "101.5 -> opens 100 (-1.5 %), closes at the open"

    class _M:
        pass
    M = _M()
    M.f = {"pc": np.full((2, 5), 100.0), "c0944": np.array([[100.2] * 5, [101.5] * 5]),
           "c1429": np.array([[98.5] * 5, [100.1] * 5]), "nb": np.full((2, 5), 375.0)}
    M.shape, M.stocks = (2, 5), [0, 1]

    class _CM:
        minute = M

        def m(self, name):
            return np.ones((2, 5), bool)
    t11, s11, _r, _h = BE.r_halfhour_mom(_CM(), 0.01, "day")
    assert t11[0].all() and (s11[0] == -1).all() and not t11[1].any(), "day: -1.5 % -> short from 14:30"
    t12, s12, _r, _h = BE.r_halfhour_mom(_CM(), 0.01, "open30")
    assert t12[1].all() and (s12[1] == 1).all() and not t12[0].any(), "open30: +1.5 % at 09:44 -> long"
    # corporate actions suppress (3 lower closes inside a split window)
    P = _P6([d], excl={0: [int(_P6([d]).cal[240])]})
    assert not BE.r_down_streak(_C6(P), 3)[0][0, 247]


def test_bg7_is_bg6_plus_buy_and_sell_daily_blocks_traded_live():
    from agents import builder_promoted as BP
    for a in G.AGENTS_V1:
        g6, g7 = G.grammar(a, "bg6"), G.grammar(a, "bg7")
        assert g7[:len(g6)] == g6, a
        extra = g7[len(g6):]
        want = {"swing": 1200, "futures": 680, "options": 912, "intraday": 1816, "scalping": 72}[a]
        assert len(extra) == want, (a, len(extra))
        assert all(r[2] in G.BG7_BLOCKS | G.BG6_BLOCKS for r in extra)
        assert all(r[8] == ("" if G.BLOCK[r[2]].side == "long" else "c10") for r in extra if a == "swing")
    assert 4 * sum(G.grammar_sizes("bg7").values()) == 55412 == 36692 + 4 * 4680
    fx = G.grammar("futures", "bg7")[len(G.grammar("futures", "bg6")):]
    assert {r[2] for r in fx if r[0] == "STOCKS"} == {"rsi2_spike", "ibs_high", "up_streak", "nr7_down",
                                                        "gap_down_hold"}, "futures stocks: sell side only"
    assert {r[0] for r in fx} == {"STOCKS", "NIFTY", "BANKNIFTY"} and len({r[2] for r in fx if r[0] == "NIFTY"}) == 12
    ox = G.grammar("options", "bg7")[len(G.grammar("options", "bg6")):]
    assert {r[2] for r in ox} == {b.name for b in G.BLOCKS_BG7_IDX} and all(r[1] == "opt" for r in ox)
    ix = G.grammar("intraday", "bg7")[len(G.grammar("intraday", "bg6")):]
    assert {r[2] for r in ix} == {b.name for b in G.BLOCKS_BG6 + G.BLOCKS_BG7} | {"halfhour_mom"}
    assert {r[4] for r in ix if r[2] == "halfhour_mom"} == {"o1430"} and \
        {r[4] for r in ix if r[2] != "halfhour_mom"} == {"o0915", "o0920"}
    sx = G.grammar("scalping", "bg7")[len(G.grammar("scalping", "bg6")):]
    assert {r[2] for r in sx} == {"halfhour_mom"} and all(r[5][0] in ("time_min", "bracket_min", "signal_min")
                                                         for r in sx)
    sides = {b.side for b in G.BLOCKS_BG7}
    assert sides == {"long", "short"} and sum(b.side == "short" for b in G.BLOCKS_BG7) == 5
    assert sum(b.side == "short" for b in G.BLOCKS_BG7_IDX) == 5 and len(G.BLOCKS_BG7_IDX) == 12
    for v in ("bg1", "bg2", "bg3", "bg4", "bg5", "bg6"):
        assert not any(r[2] in G.BG7_BLOCKS for a in G.AGENTS for r in G.grammar(a, v)), v
    c7 = [c for a in G.AGENTS for m in G.MARKET_TYPES for c in G.cell_grammar(a, m, "bg7") if c.version == "bg7"]
    assert len(c7) == 4 * 4680 and all(c.v1_key is None and json.loads(c.key)[0] == "bg7" for c in c7)
    stock_daily = [c for c in c7 if c.agent in ("swing", "futures") and c.instrument == "STOCKS"]
    assert stock_daily and all(BP.supported(c) == (True, "") for c in stock_daily), \
        "every swing / futures stock sentence is tradeable live (PAPER) the day it passes"
    assert all(G.BLOCK[b].fn[3:] in BE.EXTRA for b in G.BG7_BLOCKS)


def test_rule_v7_pinned_and_v6_unchanged():
    r7 = B.load_rule(B.RULE_FILE_V7)
    assert r7["_sha256"] == B.RULE_SHA256_V7 == hashlib.sha256((HERE / "builder_rule_v7.json").read_bytes()).hexdigest()
    assert r7["version"] == "builder/v7" and r7["supersedes"]["sha256"] == B.RULE_SHA256_V6
    assert r7["grammar"]["version"] == "bg7" and r7["grammar"]["sha256"] == G.grammar_sha256("bg7")
    r6 = B.load_rule(B.RULE_FILE_V6)
    for k in r6:
        if k not in ("version", "written", "supersedes", "grammar", "statement", "_sha256") and \
                not k.startswith("candidate_note"):
            assert r7.get(k) == r6[k], k


def test_bg8_event_signals_point_in_time():
    import csv
    import gzip
    import numpy as np
    from stratlab import datagen_features as F
    cal = [20250106, 20250107, 20250108, 20250109, 20250110, 20250113, 20250114, 20250115, 20250116, 20250117]
    P = _P6([np.full(len(cal), 100.0), np.full(len(cal), 50.0)])
    P.cal = np.asarray(cal, np.int64)
    P.syms, P.six = ["AAA", "BBB"], {"AAA": 0, "BBB": 1}
    d = os.path.join(_TMP, "ev_bg8")
    os.makedirs(d, exist_ok=True)
    with gzip.open(os.path.join(d, "boardmeet.csv.gz"), "wt", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["symbol", "isin", "meeting_date", "purpose", "is_results", "notice_ts"])
        w.writerow(["AAA", "x", "2025-01-15", "results", "1", "2025-01-07 16:10:00"])   # after the 7th's close
        w.writerow(["BBB", "x", "2025-01-15", "dividend", "0", "2025-01-06 10:00:00"])  # not a results meeting
    old = F.EVENTS
    try:
        F.EVENTS = d
        C = _C6(P)
        C._c = {}
        nb = BE.bm_next(C)
    finally:
        F.EVENTS = old
    # known from the 8th (notice after the 7th's 15:30 close); weekdays to Wed 15 Jan; none for the non-results row
    assert nb[0, 1] == 0 and nb[0, 2] == 5 and nb[0, 5] == 2 and nb[0, 6] == 1 and nb[0, 7] == 0, nb[0]
    assert not nb[1].any()
    t, sd, _r, hold = BE.r_pre_results(C, 5)
    assert t[0, 2] and hold[0, 2] == 4 and t[0, 5] and hold[0, 5] == 1 and not t[0, 6] and (sd[t] == 1).all()
    assert not BE.r_pre_results(C, 3)[0][0, 2], "lead 3: 5 weekdays away is too early"
    # dividend run-up: 2 % dividend known on the 7th, ex-date Thu 16 Jan -> 6 weekdays before = Wed 8 Jan
    C._c["d:ca"] = {"splitbonus": [], "dividend": [(0, 20250107, 20250116, 2.0), (1, 20250110, 20250116, 5.0)]}
    t2, s2, r2, h2 = BE.r_div_runup(C, 0.01)
    assert t2[0, 2] and h2[0, 2] == 5 and abs(r2[0, 2] - 0.02) < 1e-12 and t2[0].sum() == 1
    assert not t2[1].any(), "BBB's dividend became known after the decision day"
    assert not BE.r_div_runup(C, 0.03)[0].any()


def test_bg8_is_bg7_plus_event_swing_blocks_traded_live():
    from agents import builder_promoted as BP
    for a in G.AGENTS_V1:
        g7, g8 = G.grammar(a, "bg7"), G.grammar(a, "bg8")
        assert g8[:len(g7)] == g7, a
        assert len(g8) - len(g7) == (36 if a == "swing" else 0), a
    assert 4 * sum(G.grammar_sizes("bg8").values()) == 55556 == 55412 + 144
    c8 = [c for m in G.MARKET_TYPES for c in G.cell_grammar("swing", m, "bg8") if c.version == "bg8"]
    assert len(c8) == 144 and all(json.loads(c.key)[0] == "bg8" and c.v1_key is None and c.size == "" for c in c8)
    assert all(BP.supported(c) == (True, "") for c in c8), "CNC longs: traded live the morning after a pass"
    assert {c.exit[0] for c in c8 if c.block == "div_runup"} == {"event"}
    for v in G.VERSIONS[:G.VERSIONS.index("bg8")]:
        assert not any(r[2] in G.BG8_BLOCKS for a in G.AGENTS for r in G.grammar(a, v)), v


def test_rule_v8_pinned_and_v7_unchanged():
    r8 = B.load_rule(B.RULE_FILE_V8)
    assert r8["_sha256"] == B.RULE_SHA256_V8 == hashlib.sha256((HERE / "builder_rule_v8.json").read_bytes()).hexdigest()
    assert r8["version"] == "builder/v8" and r8["supersedes"]["sha256"] == B.RULE_SHA256_V7
    assert r8["grammar"]["version"] == "bg8" and r8["grammar"]["sha256"] == G.grammar_sha256("bg8")
    r7 = B.load_rule(B.RULE_FILE_V7)
    for k in r7:
        if k not in ("version", "written", "supersedes", "grammar", "statement", "_sha256") and \
                not k.startswith("candidate_note"):
            assert r8.get(k) == r7[k], k


def _bdays(n, start="2024-01-01"):
    import numpy as np
    d = np.arange(np.datetime64(start), np.datetime64(start) + 3 * n, dtype="datetime64[D]")
    d = d[np.is_busday(d)][:n]
    return np.array([int(str(x).replace("-", "")) for x in d], np.int64)


def test_bg9_pairs_signal_point_in_time():
    import numpy as np
    T_ = 400
    rng = np.random.default_rng(7)
    f = rng.normal(0, 0.01, T_)
    la = np.cumsum(f + rng.normal(0, 0.002, T_))
    lb = np.cumsum(f + rng.normal(0, 0.002, T_))
    lc = np.cumsum(rng.normal(0, 0.01, T_))
    ld = np.cumsum(rng.normal(0, 0.01, T_))
    ts = 360
    la[ts:] -= 0.06                                   # A falls 6 % against its twin B on session ts
    P = _P6(100.0 * np.exp(np.vstack([la, lb, lc, ld])))
    P.cal = _bdays(T_)
    P.member = np.ones(P.shape, bool)
    z = BE.pair_z(_C6(P))
    assert np.isnan(z[:, :BE.PAIR_LOOK + 1]).all(), "no peer before a full return window"
    assert z[0, ts] <= -2.5 and z[1, ts] >= 2.5, (z[0, ts], z[1, ts])
    assert np.isnan(z[2]).all() and np.isnan(z[3]).all(), "independent stocks have no peer (corr < 0.6)"
    t, sd, _r, _h = BE.r_pair_rev(_C6(P), 2.5, "laggard")
    assert t[0, ts] and sd[0, ts] == 1 and not t[1, ts]
    t, sd, _r, _h = BE.r_pair_rev(_C6(P), 2.5, "leader")
    assert t[1, ts] and sd[1, ts] == -1 and not t[0, ts]
    # point in time: the z of every session up to ts is the same when the panel ends at ts
    P2 = _P6(P.c[:, :ts + 1])
    P2.cal, P2.member = P.cal[:ts + 1], P.member[:, :ts + 1]
    z2 = BE.pair_z(_C6(P2))
    assert np.allclose(np.nan_to_num(z[:, :ts + 1], nan=9e9), np.nan_to_num(z2, nan=9e9))
    # a peer must be a member on the month's first session
    P.member[1, :] = False
    zb = BE.pair_z(_C6(P))
    assert np.isnan(zb[0]).all() and np.isnan(zb[1]).all()
    # a corporate-action exclusion on either leg inside the 60-session window suppresses the pair
    P.member[1, :] = True
    P.excl = {1: np.array([int(P.cal[ts - 10])], np.int64)}
    zc = BE.pair_z(_C6(P))
    assert np.isnan(zc[0, ts]) and np.isnan(zc[1, ts]) and np.isfinite(zc[0, ts - 11])


def test_bg9_vrp_rich_signal():
    import numpy as np
    T_ = 60
    P = _P6(np.full((1, T_), 100.0))
    c = 10000.0 * np.exp(np.cumsum(np.r_[0.0, np.tile([0.01, -0.01], T_)[:T_ - 1]]))   # 1 % daily moves
    P.nifty = {"o": c.copy(), "c": c}
    vix = np.full(T_, 20.0)
    P.vix = {"c": vix}
    C = _C6(P)
    rv = BE.nifty_rv20(C)
    assert np.isnan(rv[:20]).all() and np.isfinite(rv[20:]).all()
    lr = np.diff(np.log(c))
    assert abs(rv[40] - lr[21:41].std(ddof=1) * np.sqrt(252) * 100) < 1e-9
    assert 15.0 < rv[40] < 17.0                        # 1 % a day ~ 15.9 annualised
    t, sd, rk, _h = BE.r_vrp_rich(C, 3.0, "any")
    assert t[0, 40] and sd[0, 40] == 1 and abs(rk[0, 40] - (20.0 - rv[40])) < 1e-9 and not t[0, :20].any()
    assert not BE.r_vrp_rich(C, 6.0, "any")[0].any()
    C._c["d:vix_pct"] = np.where(np.arange(T_) >= 50, 0.6, 0.4)
    th = BE.r_vrp_rich(C, 3.0, "high")[0]
    assert th[0, 50:].all() and not th[0, :50].any()


def test_bg9_is_bg8_plus_pairs_and_vrp():
    from agents import builder_promoted as BP
    want = {"swing": 240, "futures": 60, "intraday": 192, "options": 192, "scalping": 0}
    for a in G.AGENTS_V1:
        g8, g9 = G.grammar(a, "bg8"), G.grammar(a, "bg9")
        assert g9[:len(g8)] == g8, a
        assert len(g9) - len(g8) == want[a], (a, len(g9) - len(g8))
    assert 4 * sum(G.grammar_sizes("bg9").values()) == 58292 == 55556 + 4 * sum(want.values())
    c9 = [c for a in G.AGENTS for m in G.MARKET_TYPES for c in G.cell_grammar(a, m, "bg9") if c.version == "bg9"]
    assert len(c9) == 4 * sum(want.values())
    assert all(json.loads(c.key)[0] == "bg9" and c.v1_key is None for c in c9)
    opt = [c for c in c9 if c.agent == "options"]
    assert {c.structure.split(":")[0] for c in opt} == {"short_strangle", "iron_condor"}, "VRP sells premium only"
    assert all(c.size == "" for c in c9 if c.agent == "swing" and c.block == "pair_laggard")
    assert all(c.size == "c10" for c in c9 if c.block == "pair_leader")
    assert {c.block for c in c9 if c.agent == "futures"} == {"pair_leader"}
    assert all(BP.supported(c) == (True, "") for c in c9 if c.agent == "swing"), "swing pairs trade live"
    for v in G.VERSIONS[:G.VERSIONS.index("bg9")]:
        assert not any(r[2] in G.BG9_BLOCKS for a in G.AGENTS for r in G.grammar(a, v)), v


def test_rule_v9_pinned_and_v8_unchanged():
    r9 = B.load_rule(B.RULE_FILE_V9)
    assert r9["_sha256"] == B.RULE_SHA256_V9 == hashlib.sha256((HERE / "builder_rule_v9.json").read_bytes()).hexdigest()
    assert r9["version"] == "builder/v9" and r9["supersedes"]["sha256"] == B.RULE_SHA256_V8
    assert r9["grammar"]["version"] == "bg9" and r9["grammar"]["sha256"] == G.grammar_sha256("bg9")
    assert r9["grammar"]["sizes"] == G.grammar_sizes("bg9")
    r8 = B.load_rule(B.RULE_FILE_V8)
    for k in r8:
        if k not in ("version", "written", "supersedes", "grammar", "statement", "_sha256") and \
                not k.startswith("candidate_note"):
            assert r9.get(k) == r8[k], k


def test_bg10_daily_signals():
    import numpy as np
    T_ = 80
    # overnight momentum: +0.3 % every night, -0.3 % every day (tug), flat closes -> 20-night sum ~ 6 %
    o = np.empty(T_)
    c = np.full(T_, 100.0)
    o[:] = c * 1.003
    o[0] = 100.0
    P = _P6([c])
    P.o = o[None, :]
    t, sd, rk, _h = BE.r_overnight_mom(_C6(P), 0.05, "tug")
    on = np.log(1.003)
    assert not t[0, :20].any() and t[0, 21:].all() and (sd[t] == 1).all()
    assert abs(rk[0, 30] - 20 * on) < 1e-12
    assert not BE.r_overnight_mom(_C6(P), 0.07, "any")[0].any()
    # without the tug condition the same nights pass when the days also rise
    P2 = _P6([np.cumprod(np.full(T_, 1.004)) * 100.0])
    P2.o = np.r_[100.0, P2.c[0, :-1] * 1.003][None, :]
    assert BE.r_overnight_mom(_C6(P2), 0.05, "any")[0][0, 30] and not BE.r_overnight_mom(_C6(P2), 0.05, "tug")[0][0, 30]
    # MAX effect: a +10 % day at t=40 marks t=40..60 (21 sessions), short
    c3 = np.full(T_, 100.0)
    c3[40:] = 110.0
    t3, sd3, rk3, _h = BE.r_max_lottery(_C6(_P6([c3])), 0.08)
    assert t3[0, 40:61].all() and not t3[0, 61:].any() and not t3[0, :40].any() and (sd3[t3] == -1).all()
    assert abs(rk3[0, 50] - 0.1) < 1e-12 and not BE.r_max_lottery(_C6(_P6([c3])), 0.12)[0].any()
    # a corporate-action exclusion in the look-back suppresses it (a split is not a lottery day)
    P4 = _P6([c3], excl={0: np.array([int(_P6([c3]).cal[40])], np.int64)})
    assert not BE.r_max_lottery(_C6(P4), 0.08)[0][0, 40:62].any()


def test_bg10_rel_open30_signal():
    import numpy as np

    class _M:
        pass
    M = _M()
    M.syms = ["AAA", "BBB", "_NIFTY50_min"]
    M.six = {s: i for i, s in enumerate(M.syms)}
    M.stocks = [0, 1]
    o = np.full((3, 4), 100.0)
    c = np.array([[101.5, 100.2, 99.0, 100.0], [99.0, 100.0, 100.0, 100.0], [100.5, 100.0, 100.0, 100.0]])
    M.f = {"o0915": o, "c0944": c}
    M.shape = o.shape

    class _CM:
        minute = M

        def m(self, name):
            assert name == "prev_ok"
            return np.ones(o.shape, bool)
    t, sd, rk, _h = BE.r_rel_open30(_CM(), 0.01, "cont")
    # AAA +1.5 % vs NIFTY +0.5 % -> +1 % rel (long); BBB -1 % vs +0.5 % -> -1.5 % (short); index rows never trade
    assert t[0, 0] and sd[0, 0] == 1 and t[1, 0] and sd[1, 0] == -1 and not t[2].any()
    assert t[0, 2] and sd[0, 2] == -1 and not t[0, 1] and not t[0, 3]
    tf, sf, _r, _h = BE.r_rel_open30(_CM(), 0.01, "fade")
    assert (tf == t).all() and (sf[t] == -sd[t]).all()


def test_bg10_is_bg9_plus_return_anatomy():
    want = {"swing": 360, "futures": 60, "intraday": 384, "scalping": 72, "options": 0}
    for a in G.AGENTS_V1:
        g9, g10 = G.grammar(a, "bg9"), G.grammar(a, "bg10")
        assert g10[:len(g9)] == g9, a
        assert len(g10) - len(g9) == want[a], (a, len(g10) - len(g9))
    assert 4 * sum(G.grammar_sizes("bg10").values()) == 61796 == 58292 + 4 * sum(want.values())
    c10 = [c for a in G.AGENTS for m in G.MARKET_TYPES for c in G.cell_grammar(a, m, "bg10") if c.version == "bg10"]
    assert len(c10) == 4 * sum(want.values())
    assert all(json.loads(c.key)[0] == "bg10" and c.v1_key is None for c in c10)
    assert {c.block for c in c10 if c.agent == "futures"} == {"max_lottery"}
    assert {c.entry for c in c10 if c.block == "rel_open30"} == {"o0945"}
    for v in G.VERSIONS[:G.VERSIONS.index("bg10")]:
        assert not any(r[2] in G.BG10_BLOCKS for a in G.AGENTS for r in G.grammar(a, v)), v


def test_rule_v10_pinned_and_v9_unchanged():
    r = B.load_rule(B.RULE_FILE_V10)
    assert r["_sha256"] == B.RULE_SHA256_V10 == hashlib.sha256((HERE / "builder_rule_v10.json").read_bytes()).hexdigest()
    assert r["version"] == "builder/v10" and r["supersedes"]["sha256"] == B.RULE_SHA256_V9
    assert r["grammar"]["version"] == "bg10" and r["grammar"]["sha256"] == G.grammar_sha256("bg10")
    assert r["grammar"]["sizes"] == G.grammar_sizes("bg10")
    r9 = B.load_rule(B.RULE_FILE_V9)
    for k in r9:
        if k not in ("version", "written", "supersedes", "grammar", "statement", "_sha256") and \
                not k.startswith("candidate_note"):
            assert r.get(k) == r9[k], k


def test_bg11_is_bg10_plus_futures_buy_side():
    from agents import builder_promoted as BP
    for a in G.AGENTS_V1:
        g10, g11 = G.grammar(a, "bg10"), G.grammar(a, "bg11")
        assert g11[:len(g10)] == g10, a
        assert len(g11) - len(g10) == (1290 if a == "futures" else 0), (a, len(g11) - len(g10))
    assert 4 * sum(G.grammar_sizes("bg11").values()) == 66956 == 61796 + 5160
    c11 = [c for m in G.MARKET_TYPES for c in G.cell_grammar("futures", m, "bg11") if c.version == "bg11"]
    assert len(c11) == 5160 and all(json.loads(c.key)[0] == "bg11" and c.v1_key is None for c in c11)
    assert all(c.product == "fut" and c.size == "c10" and c.instrument == "STOCKS" for c in c11)
    assert all(G.BLOCK[c.block].side == "long" for c in c11), "the buy side only"
    assert not {"split_runup", "pre_results", "div_runup"} & {c.block for c in c11}
    assert {BE.cost_kind(c, 1) for c in c11} == {"future"}, "booked at stock-futures costs"
    assert all(BP.supported(c) == (True, "") for c in c11[:200]), "futures daily stock rules trade live"
    for v in G.VERSIONS[:G.VERSIONS.index("bg11")]:   # before bg11 no futures sentence used a long-only block
        assert not any(r[0] == "STOCKS" and r[2] in G.BG11_FUT_LONG for r in G.grammar("futures", v)), v


def test_rule_v11_pinned_and_v10_unchanged():
    r = B.load_rule(B.RULE_FILE_V11)
    assert r["_sha256"] == B.RULE_SHA256_V11 == hashlib.sha256((HERE / "builder_rule_v11.json").read_bytes()).hexdigest()
    assert r["version"] == "builder/v11" and r["supersedes"]["sha256"] == B.RULE_SHA256_V10
    assert r["grammar"]["version"] == "bg11" and r["grammar"]["sha256"] == G.grammar_sha256("bg11")
    assert r["grammar"]["sizes"] == G.grammar_sizes("bg11")
    r10 = B.load_rule(B.RULE_FILE_V10)
    for k in r10:
        if k not in ("version", "written", "supersedes", "grammar", "statement", "_sha256") and \
                not k.startswith("candidate_note"):
            assert r.get(k) == r10[k], k


def test_bg12_indicator_signals():
    import numpy as np
    T_ = 260
    # a long decline then a rise: every up-trend indicator fires once around the turn, never in the decline
    c = np.r_[np.linspace(200, 100, 130), np.linspace(100, 200, 130)]
    P = _P6([c], h=[c * 1.01], l=[c * 0.99])
    P.cal = _bdays(T_)
    C = _C6(P)
    t, sd, _r, _h = BE.r_ema_cross(C, "10_30", "up")
    days = np.where(t[0])[0]
    assert len(days) == 1 and 130 < days[0] < 160 and sd[0, days[0]] == 1, days
    assert not BE.r_ema_cross(C, "10_30", "down")[0][0, 40:].any()
    tm, sm, _r, _h = BE.r_macd_cross(C, "any", "up")
    dm = np.where(tm[0])[0]
    assert len(dm) >= 1 and dm[0] > 125 and (sm[tm] == 1).all(), dm
    d = BE.supertrend_dir(_C6(P), 3.0)
    assert (d[0, 60:125] == -1).all() and (d[0, 200:] == 1).all()
    ts, ss, _r, _h = BE.r_supertrend(_C6(P), 3.0, "up")
    assert ts[0].sum() == 1 and 130 < np.where(ts[0])[0][0] < 170
    # Bollinger reversion: a sharp one-day drop inside a long up-trend -> long that day only
    c2 = np.linspace(100, 200, T_)
    c2[240] = c2[239] * 0.92
    P2 = _P6([c2])
    tb, sb, _r, _h = BE.r_bollinger(_C6(P2), 2.0, "lower")
    assert tb[0, 240] and sb[0, 240] == 1 and tb[0].sum() == 1
    assert not BE.r_bollinger(_C6(P2), 2.0, "upper")[0].any(), "never short inside an up-trend"


def test_bg12_is_bg11_plus_classic_indicators():
    from agents import builder_promoted as BP
    want = {"swing": 960, "futures": 480, "intraday": 768, "scalping": 0, "options": 0}
    for a in G.AGENTS_V1:
        g11, g12 = G.grammar(a, "bg11"), G.grammar(a, "bg12")
        assert g12[:len(g11)] == g11, a
        assert len(g12) - len(g11) == want[a], (a, len(g12) - len(g11))
    assert 4 * sum(G.grammar_sizes("bg12").values()) == 75788 == 66956 + 4 * sum(want.values())
    c12 = [c for a in G.AGENTS for m in G.MARKET_TYPES for c in G.cell_grammar(a, m, "bg12") if c.version == "bg12"]
    assert len(c12) == 4 * sum(want.values()) and all(json.loads(c.key)[0] == "bg12" and c.v1_key is None for c in c12)
    fut = [c for c in c12 if c.agent == "futures"]
    assert {G.BLOCK[c.block].side for c in fut} == {"long", "short"}, "the futures agent trades both sides"
    assert all(BP.supported(c) == (True, "") for c in c12 if c.agent in ("swing", "futures"))
    for v in G.VERSIONS[:G.VERSIONS.index("bg12")]:
        assert not any(r[2] in G.BG12_BLOCKS for a in G.AGENTS for r in G.grammar(a, v)), v


def test_rule_v12_pinned_and_v11_unchanged():
    r = B.load_rule(B.RULE_FILE_V12)
    assert r["_sha256"] == B.RULE_SHA256_V12 == hashlib.sha256((HERE / "builder_rule_v12.json").read_bytes()).hexdigest()
    assert r["version"] == "builder/v12" and r["supersedes"]["sha256"] == B.RULE_SHA256_V11
    assert r["grammar"]["version"] == "bg12" and r["grammar"]["sha256"] == G.grammar_sha256("bg12")
    r11 = B.load_rule(B.RULE_FILE_V11)
    for k in r11:
        if k not in ("version", "written", "supersedes", "grammar", "statement", "_sha256") and \
                not k.startswith("candidate_note"):
            assert r.get(k) == r11[k], k


def test_bg13_is_bg12_plus_intraday_events():
    for a in G.AGENTS_V1:
        g12, g13 = G.grammar(a, "bg12"), G.grammar(a, "bg13")
        assert g13[:len(g12)] == g12, a
        assert len(g13) - len(g12) == (192 if a == "intraday" else 0), (a, len(g13) - len(g12))
    assert 4 * sum(G.grammar_sizes("bg13").values()) == 76556 == 75788 + 768
    c13 = [c for m in G.MARKET_TYPES for c in G.cell_grammar("intraday", m, "bg13") if c.version == "bg13"]
    assert len(c13) == 768 and {c.block for c in c13} == {"pre_results", "div_runup"}
    assert all(json.loads(c.key)[0] == "bg13" and c.v1_key is None and c.product == "mis" and c.size == "c10"
               for c in c13)
    assert all(c.version == "bg8" for m in G.MARKET_TYPES for c in G.cell_grammar("swing", m, "bg13")
               if c.block in G.BG8_BLOCKS), "the swing event sentences keep their bg8 keys"
    for v in G.VERSIONS[:G.VERSIONS.index("bg13")]:
        assert not any(r[2] in G.BG8_BLOCKS for r in G.grammar("intraday", v)), v


def test_rule_v13_pinned_and_v12_unchanged():
    r = B.load_rule(B.RULE_FILE_V13)
    assert r["_sha256"] == B.RULE_SHA256_V13 == hashlib.sha256((HERE / "builder_rule_v13.json").read_bytes()).hexdigest()
    assert r["version"] == "builder/v13" and r["supersedes"]["sha256"] == B.RULE_SHA256_V12
    assert r["grammar"]["version"] == "bg13" and r["grammar"]["sha256"] == G.grammar_sha256("bg13")
    r12 = B.load_rule(B.RULE_FILE_V12)
    for k in r12:
        if k not in ("version", "written", "supersedes", "grammar", "statement", "_sha256") and \
                not k.startswith("candidate_note"):
            assert r.get(k) == r12[k], k


def test_bg14_index_trend_signals():
    import numpy as np
    T_ = 400
    c = np.r_[np.linspace(100, 80, 200), np.linspace(80, 120, 200)]
    P = _P6(np.full((1, T_), 100.0))
    P.nifty = {"o": c.copy(), "c": c}
    C = _C6(P)
    C._c["d:vix_pct"] = np.where(np.arange(T_) < 300, 0.5, 0.9)
    t, sd, _r, _h = BE.r_idx_tsmom(C, 63, "up", "any")
    days = np.where(t[0])[0]
    assert len(days) == 1 and 200 < days[0] < 263 and sd[0, days[0]] == 1, days
    assert not BE.r_idx_tsmom(C, 63, "down", "any")[0][0, 100:].any(), "no down turn after the first one"
    tc = BE.r_idx_tsmom(C, 63, "up", "calm")[0]
    assert (tc[0] == t[0]).all() if days[0] < 300 else not tc[0].any()
    te, se, _r, _h = BE.r_idx_ema_cross(C, "10_30", "up")
    de = np.where(te[0])[0]
    assert len(de) == 1 and 200 < de[0] < 230 and (se[te] == 1).all()
    tm = BE.r_idx_macd(C, "any", "up")[0]
    assert tm[0, 200:].any() and not tm[0, 60:195].any()


def test_bg14_is_bg13_plus_index_futures_trend():
    for a in G.AGENTS_V1:
        g13, g14 = G.grammar(a, "bg13"), G.grammar(a, "bg14")
        assert g14[:len(g13)] == g13, a
        assert len(g14) - len(g13) == (256 if a == "futures" else 0), (a, len(g14) - len(g13))
    assert 4 * sum(G.grammar_sizes("bg14").values()) == 77580 == 76556 + 1024
    c14 = [c for m in G.MARKET_TYPES for c in G.cell_grammar("futures", m, "bg14") if c.version == "bg14"]
    assert len(c14) == 1024 and all(json.loads(c.key)[0] == "bg14" and c.v1_key is None for c in c14)
    assert {c.instrument for c in c14} == {"NIFTY", "BANKNIFTY"} and {c.size for c in c14} == {""}
    assert {c.exit for c in c14 if c.block.startswith("idx_tsmom")} == set(G.TSMOM_EXITS)
    assert {G.BLOCK[c.block].side for c in c14} == {"long", "short"}
    for v in G.VERSIONS[:G.VERSIONS.index("bg14")]:
        assert not any(r[2] in G.BG14_BLOCKS for a in G.AGENTS for r in G.grammar(a, v)), v


def test_rule_v14_pinned_and_v13_unchanged():
    r = B.load_rule(B.RULE_FILE_V14)
    assert r["_sha256"] == B.RULE_SHA256_V14 == hashlib.sha256((HERE / "builder_rule_v14.json").read_bytes()).hexdigest()
    assert r["version"] == "builder/v14" and r["supersedes"]["sha256"] == B.RULE_SHA256_V13
    assert r["grammar"]["version"] == "bg14" and r["grammar"]["sha256"] == G.grammar_sha256("bg14")
    r13 = B.load_rule(B.RULE_FILE_V13)
    for k in r13:
        if k not in ("version", "written", "supersedes", "grammar", "statement", "_sha256") and \
                not k.startswith("candidate_note"):
            assert r.get(k) == r13[k], k


def test_bg15_minute_fields_from_bars():
    import numpy as np
    from stratlab import data as D
    from stratlab import datagen_features as F
    from stratlab import minute_extra as MX
    # one session: 09:15 .. 11:05, prices rising 0.1 per minute, h = c + 0.5, l = c - 0.5, volume 10
    tt = np.arange(555, 666)
    c = 100.0 + 0.1 * np.arange(len(tt))
    sd = D.SymbolData("AAA", np.full(len(tt), 20250106, np.int32), tt.astype(np.int16), c - 0.05, c + 0.5, c - 0.5,
                      c, np.full(len(tt), 10.0), np.array([0]), np.array([len(tt)]), np.array([20250106], np.int32))
    z = MX.session_summary(sd)
    assert set(MX.EXTRA_MIN_FIELDS) <= set(z) and not set(MX.EXTRA_MIN_FIELDS) & set(F.MIN_FIELDS)
    assert abs(z["h0929"][0] - (c[14] + 0.5)) < 1e-9 and abs(z["l0929"][0] - (c[0] - 0.5)) < 1e-9
    assert abs(z["h0944"][0] - (c[29] + 0.5)) < 1e-9 and abs(z["l0944"][0] - (c[0] - 0.5)) < 1e-9
    assert abs(z["vw0944"][0] - np.mean(c[:30])) < 1e-9, "VWAP of (h+l+c)/3 with equal volume"
    assert abs(z["c1059"][0] - c[104]) < 1e-9 and abs(z["o1100"][0] - (c[105] - 0.05)) < 1e-9
    # a session without its 09:15 bar has no opening range
    sd2 = D.SymbolData("AAA", np.full(len(tt) - 1, 20250106, np.int32), tt[1:].astype(np.int16), c[1:], c[1:] + 0.5,
                       c[1:] - 0.5, c[1:], np.full(len(tt) - 1, 10.0), np.array([0]), np.array([len(tt) - 1]),
                       np.array([20250106], np.int32))
    z2 = MX.session_summary(sd2)
    assert np.isnan(z2["h0929"][0]) and np.isnan(z2["vw0944"][0])


def test_bg15_orb_and_vwap_signals():
    import numpy as np

    class _M:
        pass
    M = _M()
    M.syms = ["AAA", "BBB", "_NIFTY50_min"]
    M.six = {s: i for i, s in enumerate(M.syms)}
    M.stocks = [0, 1]
    M.shape = (3, 2)
    M.f = {"pc": np.full((3, 2), 100.0), "h0929": np.full((3, 2), 101.0), "l0929": np.full((3, 2), 99.0),
           "c0944": np.array([[101.5, 100.5], [98.0, 100.0], [102.0, 102.0]]), "h0944": np.full((3, 2), 102.0),
           "l0944": np.full((3, 2), 98.5), "c1059": np.array([[103.0, 100.0], [97.0, 98.0], [100.0, 100.0]]),
           "vw0944": np.full((3, 2), 100.0)}

    class _CM:
        minute = M

        def m(self, name):
            return np.ones(M.shape, bool)
    t, sd, rk, _h = BE.r_orb(_CM(), "15", 0.0, "cont")
    assert t[0, 0] and sd[0, 0] == 1 and t[1, 0] and sd[1, 0] == -1 and not t[0, 1] and not t[1, 1]
    assert not t[2].any(), "index rows never trade"
    assert BE.r_orb(_CM(), "15", 0.006, "cont")[0][0, 0] is np.False_ or not BE.r_orb(_CM(), "15", 0.006, "cont")[0][0, 0]
    tf, sf, _r, _h = BE.r_orb(_CM(), "15", 0.0, "fade")
    assert (tf == t).all() and (sf[t] == -sd[t]).all()
    t3, s3, _r, _h = BE.r_orb(_CM(), "30", 0.0, "cont")
    assert t3[0, 0] and s3[0, 0] == 1 and t3[1, 0] and s3[1, 0] == -1 and not t3[0, 1] and t3[1, 1] and s3[1, 1] == -1
    tv, sv, rv, _h = BE.r_vwap_dev(_CM(), 0.01, "fade")
    assert tv[0, 0] and sv[0, 0] == -1 and tv[1, 0] and sv[1, 0] == 1 and not tv[0, 1]
    del M.f["h0929"]                         # a bundle frozen before bg15: no range fields -> no signal at all
    assert not BE.r_orb(_CM(), "15", 0.0, "cont")[0].any()


def test_bg15_bundle_carries_the_minute_fields_and_old_bundles_still_load():
    import numpy as np
    import shutil
    from stratlab import builder_bundle as BB
    from stratlab import datagen_features as F
    from stratlab import minute_extra as MX
    d = os.path.join(_TMP, "bundle15")
    shutil.rmtree(d, ignore_errors=True)
    BB.write_bundle(syn_source(), d)
    M = BB.BundleSource(d).ctx().minute
    src = syn_source().ctx().minute
    for k in MX.EXTRA_MIN_FIELDS:
        assert np.allclose(np.nan_to_num(M.f[k], nan=-1), np.nan_to_num(src.f[k], nan=-1)), k
    # an older bundle (no mx_ arrays) loads with the base fields only
    z = dict(np.load(os.path.join(d, "arrays.npz"), allow_pickle=True))
    old = {k: v for k, v in z.items() if not k.startswith("mx_")}
    M2 = F.MinutePanel(list(old["msyms"]), old["mcal"], {k: old["m_" + k] for k in F.MIN_FIELDS}, set(), {})
    assert not set(MX.EXTRA_MIN_FIELDS) & set(M2.f)


def test_bg15_is_bg14_plus_opening_range_vwap():
    want = {"intraday": 288, "scalping": 216, "swing": 0, "options": 0, "futures": 0}
    for a in G.AGENTS_V1:
        g14, g15 = G.grammar(a, "bg14"), G.grammar(a, "bg15")
        assert g15[:len(g14)] == g14, a
        assert len(g15) - len(g14) == want[a], (a, len(g15) - len(g14))
    assert 4 * sum(G.grammar_sizes("bg15").values()) == 79596 == 77580 + 4 * sum(want.values())
    c15 = [c for a in G.AGENTS for m in G.MARKET_TYPES for c in G.cell_grammar(a, m, "bg15") if c.version == "bg15"]
    assert len(c15) == 2016 and all(json.loads(c.key)[0] == "bg15" and c.v1_key is None for c in c15)
    assert {c.entry for c in c15} == {"o0945", "o1100"} and "o1100" not in G.ENTRY_MIN, "live fingerprint unchanged"
    assert all(not (c.exit[0] == "time" and G.ENTRY_ALL[c.exit[1]] <= G.ENTRY_ALL[c.entry] + 30) for c in c15)
    for v in G.VERSIONS[:G.VERSIONS.index("bg15")]:
        assert not any(r[2] in G.BG15_BLOCKS for a in G.AGENTS for r in G.grammar(a, v)), v


def test_rule_v15_pinned_and_v14_unchanged():
    r = B.load_rule(B.RULE_FILE_V15)
    assert r["_sha256"] == B.RULE_SHA256_V15 == hashlib.sha256((HERE / "builder_rule_v15.json").read_bytes()).hexdigest()
    assert r["version"] == "builder/v15" and r["supersedes"]["sha256"] == B.RULE_SHA256_V14
    assert r["grammar"]["version"] == "bg15" and r["grammar"]["sha256"] == G.grammar_sha256("bg15")
    r14 = B.load_rule(B.RULE_FILE_V14)
    for k in r14:
        if k not in ("version", "written", "supersedes", "grammar", "statement", "_sha256") and \
                not k.startswith("candidate_note"):
            assert r.get(k) == r14[k], k


def test_bg16_indicator_signals():
    import numpy as np
    # Donchian: flat, then a step up / down -> one signal on the step day
    c = np.full(120, 100.0)
    c[80:] = 110.0
    t, sd, _r, _h = BE.r_donchian(_C6(_P6([c])), 20, "up")
    assert list(np.where(t[0])[0]) == [80] and sd[0, 80] == 1
    assert not BE.r_donchian(_C6(_P6([c])), 20, "down")[0].any()
    c2 = c.copy()
    c2[80:] = 90.0
    t2, s2, _r, _h = BE.r_donchian(_C6(_P6([c2])), 55, "down")
    assert list(np.where(t2[0])[0]) == [80] and s2[0, 80] == -1
    # oscillators on a decline then a rise: each up signal fires once near the turn, never in the decline
    v = np.r_[np.linspace(200, 100, 130), np.linspace(100, 200, 130)]
    P = _P6([v], h=[v * 1.01], l=[v * 0.99])
    for fn, arg in ((BE.r_stoch, 20.0), (BE.r_cci, 100.0), (BE.r_adx_di, 20.0)):
        t, sd, _r, _h = fn(_C6(P), arg, "up")
        d = np.where(t[0])[0]
        assert len(d) >= 1 and all(128 <= x <= 160 for x in d) and (sd[t] == 1).all(), (fn.__name__, d)
        assert not fn(_C6(P), arg, "down")[0][0, 40:128].any(), fn.__name__
    # Keltner: a quiet range, then a jump: fires on the jump day only (a fresh break)
    k = np.full(120, 100.0)
    k[100:] = 106.0
    tk, sk, _r, _h = BE.r_keltner(_C6(_P6([k], h=[k + 1.0], l=[k - 1.0])), 1.5, "up")
    assert list(np.where(tk[0])[0]) == [100] and sk[0, 100] == 1
    # inside bar: mother bar at 50, inside bar at 51, close above the mother's high at 52
    c3 = np.full(80, 100.0)
    h3, l3 = c3 + 1.0, c3 - 1.0
    h3[50], l3[50] = 105.0, 95.0
    h3[51], l3[51] = 103.0, 97.0
    c3[52], h3[52], l3[52] = 106.0, 106.5, 104.0
    ti, si, _r, _h = BE.r_inside_bar(_C6(_P6([c3], h=[h3], l=[l3])), "any", "up")
    assert list(np.where(ti[0])[0]) == [52] and si[0, 52] == 1
    # narrow CPR: h 101 / l 99 / c 100.2 -> width 0.13 %, close above TC: long at 0.25 %, nothing at 0.1 %
    c4 = np.full(30, 100.2)
    P4 = _P6([c4], h=[np.full(30, 101.0)], l=[np.full(30, 99.0)])
    assert BE.r_cpr_narrow(_C6(P4), 0.0025, "up")[0][0].all()
    assert not BE.r_cpr_narrow(_C6(P4), 0.001, "up")[0].any()
    assert not BE.r_cpr_narrow(_C6(P4), 0.0025, "down")[0].any()


def test_bg16_is_bg15_plus_more_classic_indicators():
    from agents import builder_promoted as BP
    want = {"swing": 1680, "futures": 840, "intraday": 1344, "scalping": 0, "options": 0}
    for a in G.AGENTS_V1:
        g15, g16 = G.grammar(a, "bg15"), G.grammar(a, "bg16")
        assert g16[:len(g15)] == g15, a
        assert len(g16) - len(g15) == want[a], (a, len(g16) - len(g15))
    assert 4 * sum(G.grammar_sizes("bg16").values()) == 95052 == 79596 + 4 * sum(want.values())
    c16 = [c for a in G.AGENTS for m in G.MARKET_TYPES for c in G.cell_grammar(a, m, "bg16") if c.version == "bg16"]
    assert len(c16) == 15456 and all(json.loads(c.key)[0] == "bg16" and c.v1_key is None for c in c16)
    assert {G.BLOCK[c.block].side for c in c16 if c.agent == "futures"} == {"long", "short"}
    assert all(BP.supported(c) == (True, "") for c in c16 if c.agent in ("swing", "futures"))
    for v in G.VERSIONS[:G.VERSIONS.index("bg16")]:
        assert not any(r[2] in G.BG16_BLOCKS for a in G.AGENTS for r in G.grammar(a, v)), v


def test_rule_v16_pinned_and_v15_unchanged():
    r = B.load_rule(B.RULE_FILE_V16)
    assert r["_sha256"] == B.RULE_SHA256_V16 == hashlib.sha256((HERE / "builder_rule_v16.json").read_bytes()).hexdigest()
    assert r["version"] == "builder/v16" and r["supersedes"]["sha256"] == B.RULE_SHA256_V15
    assert r["grammar"]["version"] == "bg16" and r["grammar"]["sha256"] == G.grammar_sha256("bg16")
    r15 = B.load_rule(B.RULE_FILE_V15)
    for k in r15:
        if k not in ("version", "written", "supersedes", "grammar", "statement", "_sha256") and \
                not k.startswith("candidate_note"):
            assert r.get(k) == r15[k], k


def test_bg17_signals():
    import numpy as np
    # Williams %R: a one-day drop inside a long up-trend -> long that day only; never short inside an up-trend
    c = np.linspace(100, 200, 260)
    c[240] = c[239] * 0.95
    tw, sw, _r, _h = BE.r_willr(_C6(_P6([c])), 5.0, "low")
    assert list(np.where(tw[0])[0]) == [240] and sw[0, 240] == 1
    assert not BE.r_willr(_C6(_P6([c])), 5.0, "high")[0].any()

    # opening relative strength (5 / 15 minutes) and the 15-minute shock on a hand-built minute panel
    class _M:
        pass
    M = _M()
    M.syms = ["AAA", "BBB", "_NIFTY50_min"]
    M.six = {sym: i for i, sym in enumerate(M.syms)}
    M.stocks = [0, 1]
    o = np.full((3, 3), 100.0)
    c5 = np.array([[100.8, 100.0, 100.0], [99.6, 100.0, 100.0], [100.2, 100.0, 100.0]])
    c15 = np.array([[101.5, 100.0, 98.0], [100.0, 100.0, 100.0], [100.2, 100.0, 100.0]])
    pc = np.array([[100.0, 100.0, 100.0], [100.0, 100.0, 100.0], [100.0, 100.0, 100.0]])
    pc[0, 2] = 101.0                                  # AAA gaps -1 % on day 2: not an open15 shock
    M.f = {"o0915": o, "c0919": c5, "c0929": c15, "pc": pc}
    M.shape = o.shape

    class _CM:
        minute = M

        def m(self, name):
            if name == "prev_ok":
                return np.ones(o.shape, bool)
            assert name == "gap"
            return M.f["o0915"] / M.f["pc"] - 1.0
    t, sd, _r, _h = BE.r_rel_open(_CM(), "5", 0.006, "cont")
    # AAA +0.8 % vs NIFTY +0.2 % -> +0.6 % (long); BBB -0.4 % vs +0.2 % -> -0.6 % (short); the index never trades
    assert t[0, 0] and sd[0, 0] == 1 and t[1, 0] and sd[1, 0] == -1 and not t[2].any() and not t[:, 1:].any()
    tf, sf, _r, _h = BE.r_rel_open(_CM(), "5", 0.006, "fade")
    assert (tf == t).all() and (sf[t] == -sd[t]).all()
    t15, s15, _r, _h = BE.r_rel_open(_CM(), "15", 0.01, "cont")
    assert t15[0, 0] and s15[0, 0] == 1 and not t15[1].any()
    to, so, _r, _h = BE.r_open15(_CM(), 0.01, "cont")
    assert to[0, 0] and so[0, 0] == 1 and not to[0, 2], "a gap day is not a 15-minute shock"
    assert not to[1].any() and not to[2].any()

    # index rules on NIFTY 50's close
    T_ = 260
    v = np.r_[np.linspace(200, 100, 130), np.linspace(100, 200, 130)]
    P = _P6([v])
    P.nifty = {"o": v.copy(), "c": v}
    tr, sr, _r, _h = BE.r_idx_rsi14(_C6(P), 30.0, "up")
    dr = np.where(tr[0])[0]
    assert len(dr) == 1 and 129 < dr[0] < 150 and sr[0, dr[0]] == 1, dr
    assert not BE.r_idx_rsi14(_C6(P), 30.0, "down")[0][0, 20:129].any()
    u = np.linspace(100, 200, T_)
    u[240] = u[239] * 0.92
    P2 = _P6([u])
    P2.nifty = {"o": u.copy(), "c": u}
    tb, sb, _r, _h = BE.r_idx_boll(_C6(P2), 2.0, "low")
    assert list(np.where(tb[0])[0]) == [240] and sb[0, 240] == 1
    assert not BE.r_idx_boll(_C6(P2), 2.0, "high")[0].any()
    st = np.full(200, 100.0)
    st[150:] = 105.0
    P3 = _P6([st])
    P3.nifty = {"o": st.copy(), "c": st}
    td, sdn, _r, _h = BE.r_idx_donchian(_C6(P3), 55, "up")
    assert list(np.where(td[0])[0]) == [150] and sdn[0, 150] == 1


def test_bg17_gives_every_agent_new_sentences():
    want = {"swing": 240, "futures": 360, "intraday": 480, "scalping": 216, "options": 1536}
    for a in G.AGENTS_V1:
        g16, g17 = G.grammar(a, "bg16"), G.grammar(a, "bg17")
        assert g17[:len(g16)] == g16, a
        assert len(g17) - len(g16) == want[a], (a, len(g17) - len(g16))
    assert 4 * sum(G.grammar_sizes("bg17").values()) == 106380 == 95052 + 4 * sum(want.values())
    c17 = [c for a in G.AGENTS for m in G.MARKET_TYPES for c in G.cell_grammar(a, m, "bg17") if c.version == "bg17"]
    assert len(c17) == 11328 and all(json.loads(c.key)[0] == "bg17" and c.v1_key is None for c in c17)
    assert {c.agent for c in c17} == set(G.AGENTS_V1), "every agent gets new sentences"
    opt = [c for c in c17 if c.agent == "options"]
    assert {c.block for c in opt} == {b.name for b in G.BLOCKS_BG14 + G.BLOCKS_BG17_IDX}
    assert all(c.version == "bg14" for m in G.MARKET_TYPES for c in G.cell_grammar("futures", m, "bg17")
               if c.block in G.BG14_BLOCKS), "the futures agent's bg14 sentences keep their keys"
    assert {c.instrument for c in c17 if c.agent == "futures"} == {"STOCKS", "NIFTY", "BANKNIFTY"}
    assert all(not (c.exit[0] == "time" and G.ENTRY_ALL[c.exit[1]] <= G.ENTRY_ALL[c.entry] + 30) for c in c17
               if c.agent in ("intraday", "scalping"))
    for v in G.VERSIONS[:G.VERSIONS.index("bg17")]:
        assert not any(r[2] in G.BG17_BLOCKS for a in G.AGENTS for r in G.grammar(a, v)), v
        assert not any(r[2] in G.BG14_BLOCKS for r in G.grammar("options", v)), v


def test_rule_v17_pinned_and_v16_unchanged():
    r = B.load_rule(B.RULE_FILE_V17)
    assert r["_sha256"] == B.RULE_SHA256_V17 == hashlib.sha256((HERE / "builder_rule_v17.json").read_bytes()).hexdigest()
    assert r["version"] == "builder/v17" and r["supersedes"]["sha256"] == B.RULE_SHA256_V16
    assert r["grammar"]["version"] == "bg17" and r["grammar"]["sha256"] == G.grammar_sha256("bg17")
    r16 = B.load_rule(B.RULE_FILE_V16)
    for k in r16:
        if k not in ("version", "written", "supersedes", "grammar", "statement", "_sha256") and \
                not k.startswith("candidate_note"):
            assert r.get(k) == r16[k], k


def test_bg18_signals():
    import numpy as np
    # consolidation breakout: 20 quiet sessions (span 2 %), then a close above their high -> long that day
    c = np.full(80, 100.0)
    c[60] = 104.0
    P = _P6([c], h=[np.where(np.arange(80) == 60, 104.5, 101.0)], l=[np.full(80, 99.0)])
    t, sd, _r, _h = BE.r_consol(_C6(P), 0.08, "up")
    assert list(np.where(t[0])[0]) == [60] and sd[0, 60] == 1
    assert not BE.r_consol(_C6(P), 0.08, "down")[0].any() and not BE.r_consol(_C6(P), 0.01, "up")[0].any()
    # momentum gainer: 3 green sessions, rising closes, opens >= previous close
    c2 = np.full(40, 100.0)
    o2 = c2.copy()
    for k, (oo, cc) in enumerate(((100.0, 101.0), (101.0, 102.0), (102.0, 103.0))):
        o2[30 + k], c2[30 + k] = oo, cc
    c2[33:] = 103.0
    o2[33:] = 103.0
    P2 = _P6([c2], h=[c2 + 0.5], l=[o2 - 0.5])
    P2.o = o2
    tm, sm, _r, _h = BE.r_mom3(_C6(P2), "any", "up")
    assert list(np.where(tm[0])[0]) == [32] and sm[0, 32] == 1
    assert not BE.r_mom3(_C6(P2), "rising", "up")[0].any(), "flat volume is not rising"
    # oscillator / trend rules on a decline then a rise: up signals only around or after the turn
    v = np.r_[np.linspace(200, 100, 130), np.linspace(100, 200, 130)]
    P3 = _P6([v], h=[v * 1.01], l=[v * 0.999])
    P3.o = np.r_[v[:1], v[:-1]][None, :]
    for fn, arg in ((BE.r_rsi_sma, 50.0), (BE.r_psar, 20.0), (BE.r_ichimoku, "any")):
        t, sd, _r, _h = fn(_C6(P3), arg, "up")
        d = np.where(t[0])[0]
        assert len(d) >= 1 and all(d >= 125) and (sd[t] == 1).all(), (fn.__name__, d)
        dn = fn(_C6(P3), arg, "down")[0][0]
        assert not dn[140:].any(), (fn.__name__, np.where(dn)[0])
    # Heikin-Ashi: a decline, then a gap-up day whose low stays above the HA open -> the first green candle without
    # a lower wick, after a red one: long that day only
    hv = np.r_[np.linspace(200, 100, 40), np.full(10, 111.0)]
    Ph = _P6([hv], h=[hv * 1.01], l=[hv * 0.99])
    Ph.o = np.r_[hv[:1], hv[:-1]][None, :]
    Ph.o[0, 40], Ph.h[0, 40], Ph.l[0, 40], Ph.c[0, 40] = 108.0, 112.0, 107.0, 111.0
    th, shh, _r, _h = BE.r_heikin(_C6(Ph), 1, "up")
    assert list(np.where(th[0])[0]) == [40] and shh[0, 40] == 1, np.where(th[0])[0]
    assert not BE.r_heikin(_C6(Ph), 1, "down")[0][0, 30:].any()
    # trend template: a long steady rise turns it on once (never on the way down)
    u = np.r_[np.linspace(150, 100, 150), np.linspace(100, 220, 200)]
    tt, st_, _r, _h = BE.r_trend_template(_C6(_P6([u], h=[u * 1.005], l=[u * 0.995])), 0.25, "up")
    d = np.where(tt[0])[0]
    assert len(d) == 1 and d[0] > 250 and st_[0, d[0]] == 1, d
    # MA bounce: a close resting on SMA(20) for 3 sessions, then up and above it
    w = np.full(60, 100.0)
    w[50] = 101.0
    tb, sb, _r, _h = BE.r_ma_bounce(_C6(_P6([w])), 20, "up")
    assert list(np.where(tb[0])[0]) == [50] and sb[0, 50] == 1
    # Heikin-Ashi of a constant bar is flat (no turn) and ha_open follows the recursion
    ho, hc, hh, hl = BE.heikin_ashi(_P6([np.full(10, 100.0)]))
    assert np.allclose(ho, 100.0) and np.allclose(hc, 100.0)

    # minute: open = low / high (09:15-09:29) and the morning surge on a hand-built minute panel
    class _M:
        pass
    M = _M()
    M.syms = ["AAA", "BBB", "CCC", "_NIFTY50_min"]
    M.six = {sym: i for i, sym in enumerate(M.syms)}
    M.stocks = [0, 1, 2]
    one = np.ones((4, 1))
    M.f = {"o0915": one * 100.0, "pc": one * 100.0,
           "l0929": np.array([[100.0], [98.0], [99.0], [99.0]]), "h0929": np.array([[102.0], [100.0], [101.0], [101.0]]),
           "c0929": np.array([[101.5], [98.5], [100.5], [100.0]]),
           "c1059": np.array([[104.0], [95.0], [101.0], [100.0]])}
    M.shape = (4, 1)

    class _CM:
        minute = M

        def m(self, name):
            assert name == "prev_ok"
            return np.ones(M.shape, bool)
    to, so, _r, _h = BE.r_ohl(_CM(), 0.001, "cont")
    assert to[0, 0] and so[0, 0] == 1 and to[1, 0] and so[1, 0] == -1 and not to[2, 0] and not to[3, 0]
    tf, sf, _r, _h = BE.r_ohl(_CM(), 0.001, "fade")
    assert (tf == to).all() and (sf[to] == -so[to]).all()
    ts, ss, _r, _h = BE.r_surge(_CM(), 0.03, "fade")
    assert ts[0, 0] and ss[0, 0] == -1 and ts[1, 0] and ss[1, 0] == 1 and not ts[2, 0] and not ts[3, 0]
    M.f.pop("c1059")
    assert not BE.r_surge(_CM(), 0.03, "cont")[0].any(), "no field (an older bundle): no signal"

    # index: RSI vs its average after a decline, and a tight-range breakout on NIFTY 50's closes
    P5 = _P6([v])
    P5.nifty = {"o": v.copy(), "c": v}
    ti, si, _r, _h = BE.r_idx_rsi_sma(_C6(P5), 50.0, "up")
    d = np.where(ti[0])[0]
    assert len(d) >= 1 and all(d >= 125) and (si[ti] == 1).all(), d
    q = np.full(60, 100.0)
    q[40] = 103.0
    P6 = _P6([q])
    P6.nifty = {"o": q.copy(), "c": q}
    tq, sq, _r, _h = BE.r_idx_consol(_C6(P6), 0.04, "up")
    assert list(np.where(tq[0])[0]) == [40] and sq[0, 40] == 1


def test_bg18_gives_every_agent_github_rules():
    want = {"swing": 1800, "futures": 1060, "intraday": 1632, "scalping": 144, "options": 384}
    for a in G.AGENTS_V1:
        g17, g18 = G.grammar(a, "bg17"), G.grammar(a, "bg18")
        assert g18[:len(g17)] == g17, a
        assert len(g18) - len(g17) == want[a], (a, len(g18) - len(g17))
    assert 4 * sum(G.grammar_sizes("bg18").values()) == 126460 == 106380 + 4 * sum(want.values())
    c18 = [c for a in G.AGENTS for m in G.MARKET_TYPES for c in G.cell_grammar(a, m, "bg18") if c.version == "bg18"]
    assert len(c18) == 20080 and all(json.loads(c.key)[0] == "bg18" and c.v1_key is None for c in c18)
    assert {c.agent for c in c18} == set(G.AGENTS_V1), "every agent gets new sentences"
    assert {c.block for c in c18 if c.agent == "options"} == {b.name for b in G.BLOCKS_BG18_IDX}
    assert {c.instrument for c in c18 if c.agent == "futures"} == {"STOCKS", "NIFTY", "BANKNIFTY"}
    assert all(not (c.exit[0] == "time" and G.ENTRY_ALL[c.exit[1]] <= G.ENTRY_ALL[c.entry] + 30) for c in c18
               if c.agent in ("intraday", "scalping"))
    assert all(BE.EXTRA[G.BLOCK[b].fn.split(":", 1)[1]] for b in G.BG18_BLOCKS)
    for v in G.VERSIONS[:G.VERSIONS.index("bg18")]:
        assert not any(r[2] in G.BG18_BLOCKS for a in G.AGENTS for r in G.grammar(a, v)), v


def test_rule_v18_pinned_and_v17_unchanged():
    r = B.load_rule(B.RULE_FILE_V18)
    assert r["_sha256"] == B.RULE_SHA256_V18 == hashlib.sha256((HERE / "builder_rule_v18.json").read_bytes()).hexdigest()
    assert r["version"] == "builder/v18" and r["supersedes"]["sha256"] == B.RULE_SHA256_V17
    assert r["grammar"]["version"] == "bg18" and r["grammar"]["sha256"] == G.grammar_sha256("bg18")
    r17 = B.load_rule(B.RULE_FILE_V17)
    for k in r17:
        if k not in ("version", "written", "supersedes", "grammar", "statement", "_sha256") and \
                not k.startswith("candidate_note"):
            assert r.get(k) == r17[k], k



def test_bg19_signals():
    import numpy as np
    # VCP: three 10-session windows of contracting range (8 % -> 5 % -> 2 %), then a close above the 30-session high
    n = 60
    c = np.full(n, 100.0)
    h = np.full(n, 101.0)
    lo = np.full(n, 99.0)
    for a, b, w in ((20, 30, 0.08), (30, 40, 0.05), (40, 50, 0.02)):
        h[a:b], lo[a:b] = 100.0 * (1 + w / 2), 100.0 * (1 - w / 2)
    c[50], h[50] = 105.0, 105.5
    P = _P6([c], h=[h], l=[lo])
    t, sd, _r, _h = BE.r_vcp(_C6(P), 0.06, "up")
    assert list(np.where(t[0])[0]) == [50] and sd[0, 50] == 1, np.where(t[0])[0]
    assert not BE.r_vcp(_C6(P), 0.01, "up")[0].any(), "newest range 2 % > 1 %"
    lo2 = lo.copy()
    lo2[30:40] = 92.0                                       # the middle window wider than the oldest: no contraction
    assert not BE.r_vcp(_C6(_P6([c], h=[h], l=[lo2])), 0.06, "up")[0].any()
    # volume dry-up: day 30's volume the lowest of 20, day 31 closes above day 30's high on more volume
    v = np.full(40, 1000.0)
    v[30], v[31] = 100.0, 1500.0
    cv = np.full(40, 100.0)
    cv[31] = 102.0
    Pv = _P6([cv], v=[v])
    t, sd, _r, _h = BE.r_vol_dry(_C6(Pv), 20, "up")
    assert list(np.where(t[0])[0]) == [31] and sd[0, 31] == 1
    assert not BE.r_vol_dry(_C6(Pv), 20, "down")[0].any()
    cv2 = cv.copy()
    cv2[31] = 98.0
    t, sd, _r, _h = BE.r_vol_dry(_C6(_P6([cv2], v=[v])), 20, "down")
    assert list(np.where(t[0])[0]) == [31] and sd[0, 31] == -1
    # Camarilla: yesterday h 102 l 98 c 100 (R 4: H4 102.2, H3 101.1, L3 98.9, L4 97.8)
    cc = np.full(10, 100.0)
    hh, ll = np.full(10, 102.0), np.full(10, 98.0)
    cc[5] = 102.5
    hh[5] = 103.0
    Pc = _P6([cc], h=[hh], l=[ll])
    t, sd, _r, _h = BE.r_camarilla(_C6(Pc), "brk", "up")
    assert list(np.where(t[0])[0]) == [5] and sd[0, 5] == 1
    assert not BE.r_camarilla(_C6(Pc), "brk", "down")[0].any()
    Pr = _P6([np.full(10, 100.0)], h=[np.full(10, 102.0)], l=[np.full(10, 98.0)])
    Pr.o = np.full((1, 10), 100.0)
    Pr.o[0, 6], Pr.h[0, 6], Pr.l[0, 6], Pr.c[0, 6] = 101.0, 101.5, 99.0, 100.5   # tags H3, red close back below
    t, sd, _r, _h = BE.r_camarilla(_C6(Pr), "rev", "down")
    assert list(np.where(t[0])[0]) == [6] and sd[0, 6] == -1, np.where(t[0])[0]
    assert not BE.r_camarilla(_C6(Pr), "rev", "up")[0][0, 6]
    # CPR position: day 6 h 100.4 l 99.6 c 100.36 -> pivot 100.12, BC 100, TC 100.24 (width 0.24 %); day 7 opens at
    # 100 (inside), closes 101 above the top
    cp = np.full(10, 100.0)
    cp[6] = 100.36
    Pp = _P6([cp], h=[np.full(10, 100.4)], l=[np.full(10, 99.6)])
    Pp.o = np.full((1, 10), 100.0)
    Pp.o[0, 6] = 100.36                                     # day 6 itself opens above its (zero-width) range: no trade
    Pp.c[0, 7], Pp.h[0, 7] = 101.0, 101.2
    t, sd, _r, _h = BE.r_cpr_pos(_C6(Pp), 0.005, "up")
    assert list(np.where(t[0])[0]) == [7] and sd[0, 7] == 1
    assert not BE.r_cpr_pos(_C6(Pp), 0.002, "up")[0].any(), "width 0.24 % > 0.2 %"
    # golden ratio: yesterday's range 2, close up 1.3 (0.65 x) -> 0.618 fires, 1.0 does not
    cg = np.full(10, 100.0)
    cg[4] = 101.3
    Pg = _P6([cg], h=[np.full(10, 101.0)], l=[np.full(10, 99.0)])
    Pg.h[0, 4] = 101.5
    t, sd, _r, _h = BE.r_golden(_C6(Pg), 0.618, "up")
    assert list(np.where(t[0])[0]) == [4] and sd[0, 4] == 1
    assert not BE.r_golden(_C6(Pg), 1.0, "up")[0].any() and not BE.r_golden(_C6(Pg), 0.618, "down")[0].any()
    # previous-day high break: open inside yesterday's range, close above its high; the sma50 filter needs history
    cd = np.full(80, 100.0)
    cd[70] = 101.0
    Pd = _P6([cd], h=[np.where(np.arange(80) == 70, 101.2, 100.5)], l=[np.full(80, 99.5)])
    Pd.o = np.full((1, 80), 100.0)
    t, sd, _r, _h = BE.r_pdhl(_C6(Pd), "any", "up")
    assert list(np.where(t[0])[0]) == [70] and sd[0, 70] == 1
    t, _s, _r, _h = BE.r_pdhl(_C6(Pd), "sma50", "up")
    assert list(np.where(t[0])[0]) == [70]
    assert not BE.r_pdhl(_C6(Pd), "any", "down")[0].any()

    # minute: the second candle's failed break
    class _M:
        pass
    M = _M()
    M.syms = ["AAA", "BBB", "CCC", "_NIFTY50_min"]
    M.six = {sym: i for i, sym in enumerate(M.syms)}
    M.stocks = [0, 1, 2]
    one = np.ones((4, 1))
    M.f = {"pc": one * 100.0,
           "h0929": np.array([[101.0], [101.0], [101.0], [101.0]]), "l0929": np.array([[99.0], [99.0], [99.0], [99.0]]),
           "c0929": np.array([[100.5], [99.5], [100.5], [100.0]]),
           "h0944": np.array([[101.5], [101.0], [101.6], [101.5]]), "l0944": np.array([[99.0], [98.5], [99.0], [99.0]]),
           "c0944": np.array([[100.0], [100.0], [100.8], [99.0]])}
    M.shape = (4, 1)

    class _CM:
        minute = M

        def m(self, name):
            assert name == "prev_ok"
            return np.ones(M.shape, bool)
    t2, s2, _r, _h = BE.r_candle2(_CM(), 0.0, "cont")
    # AAA: took out the high, closed below candle 1's close -> short; BBB: took out the low, closed above -> long;
    # CCC: took out the high and held above candle 1's close -> nothing; the index row never trades
    assert t2[0, 0] and s2[0, 0] == -1 and t2[1, 0] and s2[1, 0] == 1 and not t2[2, 0] and not t2[3, 0]
    tf, sf, _r, _h = BE.r_candle2(_CM(), 0.0, "fade")
    assert (tf == t2).all() and (sf[t2] == -s2[t2]).all()
    assert not BE.r_candle2(_CM(), 0.006, "cont")[0][0, 0], "AAA took out the high by 0.5 % < 0.6 %"
    M.f.pop("h0944")
    assert not BE.r_candle2(_CM(), 0.0, "cont")[0].any(), "no field (an older bundle): no signal"

    # index: NIFTY momentum-gainer candles and an SMA bounce
    o = np.full(60, 100.0)
    q = np.full(60, 100.0)
    for k, (oo, cc_) in enumerate(((100.0, 101.0), (101.0, 102.0), (102.0, 103.0))):
        o[50 + k], q[50 + k] = oo, cc_
    o[53:], q[53:] = 103.0, 103.0
    Pi = _P6([q])
    Pi.nifty = {"o": o, "c": q}
    ti, si, _r, _h = BE.r_idx_mom3(_C6(Pi), "any", "up")
    assert list(np.where(ti[0])[0]) == [52] and si[0, 52] == 1
    ti, si, _r, _h = BE.r_idx_mom3(_C6(Pi), "sma50", "up")
    assert list(np.where(ti[0])[0]) == [52]
    assert not BE.r_idx_mom3(_C6(Pi), "any", "down")[0].any()
    w = np.full(60, 100.0)
    w[50] = 100.5
    Pb = _P6([w])
    Pb.nifty = {"o": w.copy(), "c": w}
    tb, sb, _r, _h = BE.r_idx_ma_bounce(_C6(Pb), 20, "up")
    assert list(np.where(tb[0])[0]) == [50] and sb[0, 50] == 1
    td = BE.r_idx_ma_bounce(_C6(Pb), 20, "down")[0]
    assert list(np.where(td[0])[0]) == [51], "back below the mean and down the next day: the mirror image"


def test_bg19_gives_every_agent_the_rest_of_the_survey():
    want = {"swing": 1320, "futures": 820, "intraday": 1152, "scalping": 72, "options": 384}
    for a in G.AGENTS_V1:
        g18, g19 = G.grammar(a, "bg18"), G.grammar(a, "bg19")
        assert g19[:len(g18)] == g18, a
        assert len(g19) - len(g18) == want[a], (a, len(g19) - len(g18))
    assert 4 * sum(G.grammar_sizes("bg19").values()) == 141452 == 126460 + 4 * sum(want.values())
    c19 = [c for a in G.AGENTS for m in G.MARKET_TYPES for c in G.cell_grammar(a, m, "bg19") if c.version == "bg19"]
    assert len(c19) == 14992 and all(json.loads(c.key)[0] == "bg19" and c.v1_key is None for c in c19)
    assert {c.agent for c in c19} == set(G.AGENTS_V1), "every agent gets new sentences"
    assert {c.block for c in c19 if c.agent == "options"} == {b.name for b in G.BLOCKS_BG19_IDX}
    assert {c.block for c in c19 if c.agent == "scalping"} == {b.name for b in G.BLOCKS_BG19_MIN}
    assert {c.instrument for c in c19 if c.agent == "futures"} == {"STOCKS", "NIFTY", "BANKNIFTY"}
    assert all(not (c.exit[0] == "time" and G.ENTRY_ALL[c.exit[1]] <= G.ENTRY_ALL[c.entry] + 30) for c in c19
               if c.agent in ("intraday", "scalping"))
    assert all(BE.EXTRA[G.BLOCK[b].fn.split(":", 1)[1]] for b in G.BG19_BLOCKS)
    for v in G.VERSIONS[:G.VERSIONS.index("bg19")]:
        assert not any(r[2] in G.BG19_BLOCKS for a in G.AGENTS for r in G.grammar(a, v)), v
    assert not (G.BG19_BLOCKS & G.BG18_BLOCKS)


def test_rule_v19_pinned_and_v18_unchanged():
    r = B.load_rule(B.RULE_FILE_V19)
    assert r["_sha256"] == B.RULE_SHA256_V19 == hashlib.sha256((HERE / "builder_rule_v19.json").read_bytes()).hexdigest()
    assert r["version"] == "builder/v19" and r["supersedes"]["sha256"] == B.RULE_SHA256_V18
    assert r["grammar"]["version"] == "bg19" and r["grammar"]["sha256"] == G.grammar_sha256("bg19")
    r18 = B.load_rule(B.RULE_FILE_V18)
    assert r18["grammar"]["sha256"] == G.grammar_sha256("bg18"), "bg18 unchanged"
    for k in r18:
        if k not in ("version", "written", "supersedes", "grammar", "statement", "_sha256") and \
                not k.startswith("candidate_note"):
            assert r.get(k) == r18[k], k


def test_bg20_signals():
    import numpy as np
    # calendar: weekdays left in the month and the weekday, from the dates alone
    cal = np.array([20261204, 20261207, 20261228, 20261229, 20261230, 20261231, 20270101], np.int64)
    assert list(BE._weekday(cal)) == [4, 0, 0, 1, 2, 3, 4]
    assert list(BE._weekdays_left_in_month(cal)) == [19, 18, 3, 2, 1, 0, 20]
    P = _P6([np.full(len(cal), 100.0)])
    P.cal = cal
    t, sd, _r, _h = BE.r_tom_stock(_C6(P), 3, "any")
    assert list(np.where(t[0])[0]) == [2] and sd[0, 2] == 1
    assert list(np.where(BE.r_tom_stock(_C6(P), 1, "any")[0][0])[0]) == [4]
    # Monday reversal: Friday 4 Dec down 3 % -> long; a Monday drop is ignored
    c = np.array([100.0, 97.0, 94.0, 94.0, 94.0, 94.0, 94.0])
    Pw = _P6([c])
    Pw.cal = np.array([20261203, 20261204, 20261207, 20261208, 20261209, 20261210, 20261211], np.int64)
    t, sd, _r, _h = BE.r_weekend_rev(_C6(Pw), 0.02, "down")
    assert list(np.where(t[0])[0]) == [1] and sd[0, 1] == 1
    assert not BE.r_weekend_rev(_C6(Pw), 0.04, "down")[0].any() and not BE.r_weekend_rev(_C6(Pw), 0.02, "up")[0].any()
    # low volatility: 10 stocks with fixed volatilities; stock 0 calms down late and enters the calmest 10 %
    rng = np.random.default_rng(1)
    T, S = 320, 10
    sig = np.linspace(0.01, 0.03, S)[:, None] * np.ones((S, T))
    sig[0, :] = 0.05
    sig[0, 240:] = 0.001
    lr = rng.standard_normal((S, T)) * sig + 0.001
    lr[0, :240] = np.where(np.arange(240) % 2 == 0, 0.05, -0.05)        # stock 0: violent but flat ...
    lr[0, 240:] = 0.004                                                  # ... then a calm steady rise
    px = 100.0 * np.exp(np.cumsum(lr, axis=1))
    tl, sl, _r, _h = BE.r_low_vol(_C6(_P6(px)), 0.1, "up")
    d = np.where(tl[0])[0]
    assert len(d) >= 1 and all(d > 240) and (sl[tl] == 1).all(), d
    # NIFTY Monday reversal and the calm-VIX entry
    Pi = _P6([c])
    Pi.cal = Pw.cal
    Pi.nifty = {"o": c.copy(), "c": c}
    ti, si, _r, _h = BE.r_idx_weekend_rev(_C6(Pi), 0.015, "down")
    assert list(np.where(ti[0])[0]) == [1] and si[0, 1] == 1

    class _CV(_C6):
        def d(self, name):
            assert name == "vix_pct"
            return self.vp
    n = 80
    q = np.linspace(100, 120, n)
    Pc = _P6([q])
    Pc.nifty = {"o": q.copy(), "c": q}
    cv = _CV(Pc)
    cv.vp = np.full(n, 0.5)
    cv.vp[70:] = 0.15
    tc, sc, _r, _h = BE.r_idx_calm(cv, 0.2, "up")
    assert list(np.where(tc[0])[0]) == [70] and sc[0, 70] == 1
    assert not BE.r_idx_calm(cv, 0.1, "up")[0].any()

    # minute: the afternoon trend
    class _M:
        pass
    M = _M()
    M.syms = ["AAA", "BBB", "CCC", "_NIFTY50_min"]
    M.six = {sym: i for i, sym in enumerate(M.syms)}
    M.stocks = [0, 1, 2]
    one = np.ones((4, 1))
    M.f = {"pc": one * 100.0, "c0944": one * 100.5,
           "c1429": np.array([[102.0], [99.0], [101.0], [103.0]])}
    M.shape = (4, 1)

    class _CM:
        minute = M

        def m(self, name):
            return np.ones(M.shape, bool)
    ta, sa, _r, _h = BE.r_aft_trend(_CM(), 0.01, "cont")
    # AAA +1.5 % above yesterday: long; BBB -1.5 % from 09:44 and below yesterday: short; CCC +0.5 %: nothing
    assert ta[0, 0] and sa[0, 0] == 1 and ta[1, 0] and sa[1, 0] == -1 and not ta[2, 0] and not ta[3, 0]
    tf, sf, _r, _h = BE.r_aft_trend(_CM(), 0.01, "fade")
    assert (tf == ta).all() and (sf[ta] == -sa[ta]).all()


def test_bg20_gives_every_agent_regular_rules():
    want = {"swing": 600, "futures": 420, "intraday": 568, "scalping": 72, "options": 288}
    for a in G.AGENTS_V1:
        g19, g20 = G.grammar(a, "bg19"), G.grammar(a, "bg20")
        assert g20[:len(g19)] == g19, a
        assert len(g20) - len(g19) == want[a], (a, len(g20) - len(g19))
    assert 4 * sum(G.grammar_sizes("bg20").values()) == 149244 == 141452 + 4 * sum(want.values())
    c20 = [c for a in G.AGENTS for m in G.MARKET_TYPES for c in G.cell_grammar(a, m, "bg20") if c.version == "bg20"]
    assert len(c20) == 7792 and all(json.loads(c.key)[0] == "bg20" and c.v1_key is None for c in c20)
    assert {c.agent for c in c20} == set(G.AGENTS_V1), "every agent gets new sentences"
    assert {c.block for c in c20 if c.agent == "options"} == {b.name for b in G.BLOCKS_BG20_IDX}
    assert {c.block for c in c20 if c.agent == "scalping"} == {b.name for b in G.BLOCKS_BG20_MIN}
    assert {c.instrument for c in c20 if c.agent == "futures"} == {"STOCKS", "NIFTY", "BANKNIFTY"}
    assert all(not (c.exit[0] == "time" and G.ENTRY_ALL[c.exit[1]] <= G.ENTRY_ALL[c.entry] + 30) for c in c20
               if c.agent in ("intraday", "scalping"))
    assert all(BE.EXTRA[G.BLOCK[b].fn.split(":", 1)[1]] for b in G.BG20_BLOCKS)
    for v in G.VERSIONS[:G.VERSIONS.index("bg20")]:
        assert not any(r[2] in G.BG20_BLOCKS for a in G.AGENTS for r in G.grammar(a, v)), v


def test_rule_v20_pinned_and_v19_unchanged():
    r = B.load_rule(B.RULE_FILE_V20)
    assert r["_sha256"] == B.RULE_SHA256_V20 == hashlib.sha256((HERE / "builder_rule_v20.json").read_bytes()).hexdigest()
    assert r["version"] == "builder/v20" and r["supersedes"]["sha256"] == B.RULE_SHA256_V19
    assert r["grammar"]["version"] == "bg20" and r["grammar"]["sha256"] == G.grammar_sha256("bg20")
    r19 = B.load_rule(B.RULE_FILE_V19)
    assert r19["grammar"]["sha256"] == G.grammar_sha256("bg19"), "bg19 unchanged"
    for k in r19:
        if k not in ("version", "written", "supersedes", "grammar", "statement", "_sha256") and \
                not k.startswith("candidate_note"):
            assert r.get(k) == r19[k], k


def test_bg21_signals():
    import csv
    import gzip
    import numpy as np
    from stratlab import datagen_features as F
    # board meetings by purpose: AAA buyback (notice after the 7th's close), BBB bonus + results, AAA results only
    cal = [20250106, 20250107, 20250108, 20250109, 20250110, 20250113, 20250114, 20250115, 20250116, 20250117]
    P = _P6([np.full(len(cal), 100.0), np.full(len(cal), 50.0)])
    P.cal = np.asarray(cal, np.int64)
    P.syms, P.six = ["AAA", "BBB"], {"AAA": 0, "BBB": 1}
    d = os.path.join(_TMP, "ev_bg21")
    os.makedirs(d, exist_ok=True)
    with gzip.open(os.path.join(d, "boardmeet.csv.gz"), "wt", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["symbol", "isin", "meeting_date", "purpose", "is_results", "notice_ts"])
        w.writerow(["AAA", "x", "2025-01-15", "Buyback", "0", "2025-01-07 16:10:00"])
        w.writerow(["BBB", "x", "2025-01-14", "Financial Results/Bonus issue", "1", "2025-01-06 10:00:00"])
        w.writerow(["AAA", "x", "2025-01-16", "Financial Results", "1", "2025-01-06 10:00:00"])
    old = F.EVENTS
    try:
        F.EVENTS = d
        C = _C6(P)
        C._c = {}
        bb, bo = BE.bm_next_kind(C, "buyback"), BE.bm_next_kind(C, "bonus")
    finally:
        F.EVENTS = old
    assert list(bb[0]) == [0, 0, 5, 4, 3, 2, 1, 0, 0, 0] and not bb[1].any(), bb
    assert list(bo[1]) == [6, 5, 4, 3, 2, 1, 0, 0, 0, 0] and not bo[0].any(), bo
    t, sd, _r, h = BE.r_pre_meeting(C, "buyback", 5, "pre")
    assert list(np.where(t[0])[0]) == [2, 3, 4, 5] and h[0, 2] == 4 and h[0, 5] == 1 and (sd[t] == 1).all()
    tp, _s, _r, hp = BE.r_pre_meeting(C, "buyback", 5, "post")
    assert (tp == t).all() and hp[0, 2] == 6 and hp[0, 5] == 3, "post: the close of the session after the meeting"
    assert list(np.where(BE.r_pre_meeting(C, "bonus", 5, "pre")[0][1])[0]) == [1, 2, 3, 4]
    # frog in the pan: stock 0 climbs in small steady steps, stock 1 as much in jumps, 8 flat noisy stocks
    rng = np.random.default_rng(3)
    T, S = 300, 10
    lr = rng.standard_normal((S, T)) * 0.01
    lr[0] = 0.003
    lr[1] = np.where(np.arange(T) % 2 == 0, 0.035, -0.029)
    px = 100.0 * np.exp(np.cumsum(lr, axis=1))
    tf, sf, _r, _h = BE.r_fip_mom(_C6(_P6(px)), 0.2, -0.05)
    assert list(np.where(tf[0])[0]) == [252] and not tf[1].any() and (sf[tf] == 1).all(), np.where(tf)
    # Amihud illiquidity on the first session of a month: stock 1 is the most illiquid but trades < Rs 1 crore a day
    dates = np.arange(np.datetime64("2024-01-01"), np.datetime64("2025-06-30"))
    dates = dates[np.is_busday(dates)][:T]
    cal_i = np.array([int(str(x).replace("-", "")) for x in dates], np.int64)
    v = np.full((S, T), 1e7)
    v[0], v[1] = 2e5, 5e4
    Pa = _P6(100.0 * np.exp(np.cumsum(rng.standard_normal((S, T)) * 0.01, axis=1)), v=v)
    Pa.cal = cal_i
    ti, si, _r, _h = BE.r_illiq(_C6(Pa), 0.1, 1e7)
    first = [t_ for t_ in range(1, T) if cal_i[t_] // 100 != cal_i[t_ - 1] // 100 and t_ >= 220]
    assert list(np.where(ti[0])[0]) == first and ti.sum() == len(first) and (si[ti] == 1).all(), np.where(ti)
    # monthly expiry: last Thursday, last Tuesday from Sep 2025
    assert [BE.monthly_expiry(m) for m in (202401, 202508, 202509, 202612)] == [20240125, 20250828, 20250930, 20261229]
    ds = np.arange(np.datetime64("2025-08-18"), np.datetime64("2025-10-01"))
    ds = ds[np.is_busday(ds)]
    cal_e = np.array([int(str(x).replace("-", "")) for x in ds], np.int64)
    Pe = _P6([np.full(len(cal_e), 100.0)])
    Pe.cal = cal_e
    Pe.nifty = {"o": np.full(len(cal_e), 100.0), "c": np.full(len(cal_e), 100.0)}
    te, se, _r, _h = BE.r_idx_expiry_week(_C6(Pe), 3)
    assert [int(cal_e[i]) for i in np.where(te[0])[0]] == [20250825, 20250925] and (se[te] == 1).all()

    # index overnight: index rows only, filter up = above yesterday's close at 15:20
    class _M:
        pass
    M = _M()
    M.syms = ["AAA", "_NIFTY50_min", "_NIFTYBANK_min"]
    M.six = {sym: i for i, sym in enumerate(M.syms)}
    M.stocks = [0]
    M.shape = (3, 1)
    M.f = {"pc": np.ones((3, 1)) * 100.0, "c1520": np.array([[105.0], [101.0], [99.0]])}

    class _CM:
        minute = M

        def m(self, name):
            return np.ones(M.shape, bool)
    to, so, _r, _h = BE.r_idx_overnight(_CM(), "any")
    assert list(to[:, 0]) == [False, True, True] and (so[to] == 1).all()
    assert list(BE.r_idx_overnight(_CM(), "up")[0][:, 0]) == [False, True, False]


def test_bg21_adds_the_internet_survey_rules():
    want = {"swing": 552, "futures": 288, "intraday": 192, "scalping": 0, "options": 96}
    for a in G.AGENTS_V1:
        g20, g21 = G.grammar(a, "bg20"), G.grammar(a, "bg21")
        assert g21[:len(g20)] == g20, a
        assert len(g21) - len(g20) == want[a], (a, len(g21) - len(g20))
    assert 4 * sum(G.grammar_sizes("bg21").values()) == 153756 == 149244 + 4 * sum(want.values())
    c21 = [c for a in G.AGENTS for m in G.MARKET_TYPES for c in G.cell_grammar(a, m, "bg21") if c.version == "bg21"]
    assert len(c21) == 4512 and all(json.loads(c.key)[0] == "bg21" and c.v1_key is None for c in c21)
    assert len({c.key for c in c21}) == len(c21), "no duplicate sentence"
    assert {c.agent for c in c21} == {"swing", "futures", "intraday", "options"}
    assert {c.block for c in c21 if c.agent == "options"} == {"idx_expiry_week"}
    assert {(c.block, c.entry, c.exit) for c in c21 if c.block == "idx_overnight"} == {
        ("idx_overnight", "o1521", ("overnight",)), ("idx_overnight", "o1521", ("hold_m", 5))}
    assert {c.instrument for c in c21 if c.agent == "futures"} == {"STOCKS", "NIFTY", "BANKNIFTY"}
    ev = [c for c in c21 if c.block in ("pre_buyback", "pre_bonus")]
    assert all(c.exit == ("event",) or dict(c.params)["mode"] == "pre" for c in ev), "a bracket ignores the mode"
    assert all(dict(c.params)["mode"] == "pre" for c in ev if c.agent == "intraday")
    assert all(c.product == "cnc/fut" for c in ev if c.agent == "swing")
    assert all(not (c.exit[0] == "time" and G.ENTRY_ALL[c.exit[1]] <= G.ENTRY_ALL[c.entry] + 30) for c in c21
               if c.agent == "intraday")
    assert all(BE.EXTRA[G.BLOCK[b].fn.split(":", 1)[1]] for b in G.BG21_BLOCKS)
    for v in G.VERSIONS[:G.VERSIONS.index("bg21")]:
        assert not any(r[2] in G.BG21_BLOCKS for a in G.AGENTS for r in G.grammar(a, v)), v


def test_rule_v21_pinned_and_v20_unchanged():
    r = B.load_rule(B.RULE_FILE_V21)
    assert r["_sha256"] == B.RULE_SHA256_V21 == hashlib.sha256((HERE / "builder_rule_v21.json").read_bytes()).hexdigest()
    assert r["version"] == "builder/v21" and r["supersedes"]["sha256"] == B.RULE_SHA256_V20
    assert r["grammar"]["version"] == "bg21" and r["grammar"]["sha256"] == G.grammar_sha256("bg21")
    r20 = B.load_rule(B.RULE_FILE_V20)
    assert r20["grammar"]["sha256"] == G.grammar_sha256("bg20"), "bg20 unchanged"
    for k in r20:
        if k not in ("version", "written", "supersedes", "grammar", "statement", "_sha256") and \
                not k.startswith("candidate_note"):
            assert r.get(k) == r20[k], k



def test_bg22_signals():
    import numpy as np
    base = [100.0] * 10 + [98.0, 96.0, 94.0, 92.0]
    # engulfing: red day 13, then a green body covering it after an 8 % fall
    c = np.array(base + [94.0, 94.0, 94.0, 94.0])
    P = _P6([c])
    P.o = c.copy()
    P.o[13], P.o[14] = 93.0, 91.5
    t, sd, _r, _h = BE.r_engulf(_C6(P), 0.06, "up")
    assert list(np.where(t[0])[0]) == [14] and sd[0, 14] == 1
    assert not BE.r_engulf(_C6(P), 0.03, "down")[0].any()
    # hammer on day 14
    c = np.array(base + [93.0, 93.0, 93.0])
    h, l = c * 1.001, c * 0.999
    h[14], l[14] = 93.2, 89.0
    P = _P6([c], h=[h], l=[l])
    P.o[0, 14] = 92.5
    t, sd, _r, _h = BE.r_hammer(_C6(P), 0.06, "up")
    assert list(np.where(t[0])[0]) == [14] and sd[0, 14] == 1
    assert not BE.r_hammer(_C6(P), 0.03, "down")[0].any()
    # pocket pivot: an up day on 5x volume over a quiet zig-zag
    T = 80
    c = 100.0 + 0.1 * (np.arange(T) % 2)
    c[70] = 102.0
    v = np.full(T, 1000.0)
    v[70] = 5000.0
    for n in (10, 50):
        t, sd, _r, _h = BE.r_pocket_pivot(_C6(_P6([c], v=[v])), n)
        assert list(np.where(t[0])[0]) == [70] and sd[0, 70] == 1, n
    # relative strength line: NIFTY flat, the stock flat then rising from session 150
    T = 200
    c = np.where(np.arange(T) < 150, 100.0, 100.0 + 0.5 * (np.arange(T) - 149))
    P = _P6([c])
    P.nifty = {"o": np.full(T, 100.0), "c": np.full(T, 100.0)}
    t, sd, _r, _h = BE.r_rs_line(_C6(P), 55, "up", "any")
    d = np.where(t[0])[0]
    assert d[0] == 150 and (d >= 150).all() and (sd[t] == 1).all()
    assert not BE.r_rs_line(_C6(P), 55, "up", "lead")[0].any(), "the price leads: no lead signal"
    assert not BE.r_rs_line(_C6(P), 55, "down")[0].any()
    # squeeze: noisy, then 30 quiet sessions, then a close far above the band
    rng = np.random.default_rng(5)
    c = 100.0 + rng.standard_normal(200) * 2.0
    c[150:180] = 100.0 + 0.01 * (np.arange(30) % 2)
    c[180] = 103.0
    c[181:] = 103.0
    t, sd, _r, _h = BE.r_squeeze(_C6(_P6([c])), 60, "up")
    assert 180 in np.where(t[0])[0] and sd[0, 180] == 1
    assert not BE.r_squeeze(_C6(_P6([c])), 60, "down")[0][0, 150:].any()
    P = _P6([c])
    P.nifty = {"o": c.copy(), "c": c}
    ti, si, _r, _h = BE.r_idx_squeeze(_C6(P), 60, "up")
    assert (ti[0] == t[0]).all()
    # money flow: 41 falling sessions (to 80 at session 40), then up days from 41: MFI(14) crosses 20 on the third (43)
    c = np.r_[100.0 - 0.5 * np.arange(41), 80.0 + np.arange(1, 10)]
    t, sd, _r, _h = BE.r_mfi(_C6(_P6([c], h=[c], l=[c])), 20.0, "up")
    assert list(np.where(t[0])[0]) == [43], np.where(t[0])
    # on-balance volume rises while the price drifts down
    T = 80
    up = np.arange(T) % 2 == 1
    c = np.where(up, 101.0, 100.0)
    v = np.full(T, 1000.0)
    k = np.arange(40, T)
    c[40:] = np.where(up[40:], 100.5, 99.9) - 0.05 * (k - 40)
    v[40:] = np.where(up[40:], 3000.0, 1000.0)
    t, sd, _r, _h = BE.r_obv(_C6(_P6([c], v=[v])), 20, "up")
    d = np.where(t[0])[0]
    assert len(d) and (d >= 40).all() and up[d].all() and (sd[t] == 1).all(), d
    assert not BE.r_obv(_C6(_P6([c], v=[v])), 20, "down")[0][0, 40:].any()
    # NIFTY engulfing
    c = np.array(base + [94.0, 94.0])
    o = c.copy()
    o[13], o[14] = 93.0, 91.5
    P = _P6([c])
    P.nifty = {"o": o, "c": c}
    t, sd, _r, _h = BE.r_idx_engulf(_C6(P), 0.02, "up")
    assert list(np.where(t[0])[0]) == [14] and sd[0, 14] == 1


def test_bg22_adds_chart_rules():
    want = {"swing": 1680, "futures": 1000, "intraday": 1344, "scalping": 0, "options": 384}
    for a in G.AGENTS_V1:
        g21, g22 = G.grammar(a, "bg21"), G.grammar(a, "bg22")
        assert g22[:len(g21)] == g21, a
        assert len(g22) - len(g21) == want[a], (a, len(g22) - len(g21))
    assert 4 * sum(G.grammar_sizes("bg22").values()) == 171388 == 153756 + 4 * sum(want.values())
    c22 = [c for a in G.AGENTS for m in G.MARKET_TYPES for c in G.cell_grammar(a, m, "bg22") if c.version == "bg22"]
    assert len(c22) == 17632 == len({c.key for c in c22})
    assert all(json.loads(c.key)[0] == "bg22" and c.v1_key is None for c in c22)
    assert {c.block for c in c22 if c.agent == "options"} == {b.name for b in G.BLOCKS_BG22_IDX}
    assert {c.instrument for c in c22 if c.agent == "futures"} == {"STOCKS", "NIFTY", "BANKNIFTY"}
    assert all(BE.EXTRA[G.BLOCK[b].fn.split(":", 1)[1]] for b in G.BG22_BLOCKS)
    for v in G.VERSIONS[:G.VERSIONS.index("bg22")]:
        assert not any(r[2] in G.BG22_BLOCKS for a in G.AGENTS for r in G.grammar(a, v)), v


def test_rule_v22_pinned_and_v21_unchanged():
    r = B.load_rule(B.RULE_FILE_V22)
    assert r["_sha256"] == B.RULE_SHA256_V22 == hashlib.sha256((HERE / "builder_rule_v22.json").read_bytes()).hexdigest()
    assert r["version"] == "builder/v22" and r["supersedes"]["sha256"] == B.RULE_SHA256_V21
    assert r["grammar"]["version"] == "bg22" and r["grammar"]["sha256"] == G.grammar_sha256("bg22")
    r21 = B.load_rule(B.RULE_FILE_V21)
    assert r21["grammar"]["sha256"] == G.grammar_sha256("bg21"), "bg21 unchanged"
    for k in r21:
        if k not in ("version", "written", "supersedes", "grammar", "statement", "_sha256") and \
                not k.startswith("candidate_note"):
            assert r.get(k) == r21[k], k



def test_bg23_option_chain_inputs_and_signals():
    import csv
    import gzip
    import numpy as np
    from stratlab import datagen_features as F
    d = os.path.join(_TMP, "nse_bg23")
    for sub in ("optidx", "optstk"):
        os.makedirs(os.path.join(d, "fo_parts", sub), exist_ok=True)
    cal = [20250106, 20250107, 20250108]

    def w(path, head, rows):
        with gzip.open(path, "wt", newline="") as fh:
            wr = csv.writer(fh)
            wr.writerow(head)
            wr.writerows(rows)
    ih = ["date", "symbol", "expiry", "strike", "type", "open", "high", "low", "close", "settle", "contracts", "oi",
          "chg_oi", "underlying", "lot"]
    for day in cal[:2]:                        # no part for the 8th
        iso = f"{str(day)[:4]}-{str(day)[4:6]}-{str(day)[6:]}"
        w(os.path.join(d, "fo_parts", "optidx", f"{day}.csv.gz"), ih, [
            [iso, "NIFTY", "2025-01-09", 24000, "CE", 0, 0, 0, 0, 0, 10, 100, 0, 23800, 75],
            [iso, "NIFTY", "2025-01-09", 24200, "CE", 0, 0, 0, 0, 0, 10, 300, 0, 23800, 75],
            [iso, "NIFTY", "2025-01-09", 23500, "PE", 0, 0, 0, 0, 0, 10, 400, 0, 23800, 75],
            [iso, "NIFTY", "2025-01-30", 23000, "PE", 0, 0, 0, 0, 0, 10, 200, 0, 23800, 75],
            [iso, "BANKNIFTY", "2025-01-09", 50000, "PE", 0, 0, 0, 0, 0, 10, 9999, 0, 51000, 30]])
        w(os.path.join(d, "fo_parts", "optstk", f"{day}.csv.gz"),
          ["date", "symbol", "expiry", "call_oi", "put_oi", "call_vol", "put_vol", "chg_call_oi", "chg_put_oi",
           "max_call_oi_strike", "max_put_oi_strike", "n_strikes", "underlying"],
          [[iso, "AAA", "2025-01-30", 1000, 500, 1, 1, 0, 0, 110, 90, 10, 100],
           [iso, "AAA", "2025-02-27", 1000, 1500, 1, 1, 0, 0, 120, 80, 10, 100],
           [iso, "ZZZ", "2025-01-30", 1000, 500, 1, 1, 0, 0, 110, 90, 10, 100]])
    P = _P6([np.full(3, 100.0), np.full(3, 50.0)])
    P.cal = np.asarray(cal, np.int64)
    P.syms, P.six = ["AAA", "BBB"], {"AAA": 0, "BBB": 1}
    old = (F.NSE_NEW, F.OLD_VIEW)
    try:
        F.NSE_NEW = F.OLD_VIEW = d
        o = BE.opt_sent(_C6(P))
    finally:
        F.NSE_NEW, F.OLD_VIEW = old
    assert np.allclose(o["idx_pcr"][:2], 600 / 400) and np.isnan(o["idx_pcr"][2]), "NIFTY only, every expiry"
    assert np.allclose(o["idx_cw"][:2], 24200 / 23800 - 1) and np.allclose(o["idx_pw"][:2], 23500 / 23800 - 1)
    assert np.allclose(o["stk_pcr"][0, :2], 1.0) and np.isnan(o["stk_pcr"][1]).all(), "AAA: 2000 / 2000"
    assert np.allclose(o["stk_cw"][0, :2], 0.10) and np.allclose(o["stk_pw"][0, :2], -0.10), "nearest expiry"
    # signals on injected series
    T = 300
    C = _C6(_P6([np.full(T, 100.0)]))
    pcr = 1.0 + 0.01 * np.sin(np.arange(T))
    pcr[280] = 2.0
    cw = np.full(T, 0.02)
    cw[290] = -0.001
    pw = np.full(T, -0.03)
    pw[270:272] = -0.004
    C._c["d:opt_sent"] = {"idx_pcr": pcr, "idx_cw": cw, "idx_pw": pw,
                          "stk_pcr": pcr[None, :].astype(np.float32), "stk_cw": cw[None, :], "stk_pw": pw[None, :]}
    t, sd, _r, _h = BE.r_idx_pcr(C, 0.95, "high")
    assert 280 in np.where(t[0])[0] and sd[0, 280] == 1
    t, sd, _r, _h = BE.r_idx_oi_wall(C, 0.005, "support")
    assert list(np.where(t[0])[0]) == [270] and sd[0, 270] == 1, "first day only"
    assert list(np.where(BE.r_idx_oi_wall(C, 0.0, "break_up")[0][0])[0]) == [290]
    assert not BE.r_idx_oi_wall(C, 0.0, "break_down")[0].any()
    ts, ss, _r, _h = BE.r_stk_pcr(C, 0.95, "high")
    assert 280 in np.where(ts[0])[0] and ss[0, 280] == 1
    assert list(np.where(BE.r_stk_oi_wall(C, "break_up", 0.0)[0][0])[0]) == [290]
    assert not BE.r_stk_oi_wall(C, "break_up", 0.01)[0].any(), "a 0.1 % break is under the 1 % margin"


def test_bg23_adds_option_chain_rules():
    want = {"swing": 480, "futures": 440, "intraday": 384, "scalping": 0, "options": 480}
    for a in G.AGENTS_V1:
        g22, g23 = G.grammar(a, "bg22"), G.grammar(a, "bg23")
        assert g23[:len(g22)] == g22, a
        assert len(g23) - len(g22) == want[a], (a, len(g23) - len(g22))
    assert 4 * sum(G.grammar_sizes("bg23").values()) == 178524 == 171388 + 4 * sum(want.values())
    c23 = [c for a in G.AGENTS for m in G.MARKET_TYPES for c in G.cell_grammar(a, m, "bg23") if c.version == "bg23"]
    assert len(c23) == 7136 == len({c.key for c in c23})
    assert all(json.loads(c.key)[0] == "bg23" and c.v1_key is None for c in c23)
    assert {c.block for c in c23 if c.agent == "options"} == {b.name for b in G.BLOCKS_BG23_IDX}
    assert all(BE.EXTRA[G.BLOCK[b].fn.split(":", 1)[1]] for b in G.BG23_BLOCKS)
    for v in G.VERSIONS[:G.VERSIONS.index("bg23")]:
        assert not any(r[2] in G.BG23_BLOCKS for a in G.AGENTS for r in G.grammar(a, v)), v


def test_rule_v23_pinned_and_v22_unchanged():
    r = B.load_rule(B.RULE_FILE_V23)
    assert r["_sha256"] == B.RULE_SHA256_V23 == hashlib.sha256((HERE / "builder_rule_v23.json").read_bytes()).hexdigest()
    assert r["version"] == "builder/v23" and r["supersedes"]["sha256"] == B.RULE_SHA256_V22
    assert r["grammar"]["version"] == "bg23" and r["grammar"]["sha256"] == G.grammar_sha256("bg23")
    r22 = B.load_rule(B.RULE_FILE_V22)
    assert r22["grammar"]["sha256"] == G.grammar_sha256("bg22"), "bg22 unchanged"
    for k in r22:
        if k not in ("version", "written", "supersedes", "grammar", "statement", "_sha256") and \
                not k.startswith("candidate_note"):
            assert r.get(k) == r22[k], k



def test_bg24_long_otm_plan_and_lots():
    from types import SimpleNamespace
    k = np.arange(24000.0, 26050.0, 50.0)
    c = SimpleNamespace(spot=25010.0, expiry=20210128, strike=k, ce_close=np.full(len(k), 10.0),
                        pe_close=np.full(len(k), 10.0), ce_vol=np.full(len(k), 5.0), pe_vol=np.full(len(k), 5.0))
    up = BO.make_plan(c, "long_otm", +1, "expiry")
    dn = BO.make_plan(c, "long_otm", -1, "expiry")
    assert [(l.typ, l.strike, l.side) for l in up.legs] == [("CE", 25500.0, 1)]      # nearest 25,010 x 1.02 = 25,510
    assert [(l.typ, l.strike, l.side) for l in dn.legs] == [("PE", 24500.0, 1)]      # nearest 25,010 x 0.98 = 24,510
    atm = BO.make_plan(c, "long_atm", +1, "expiry")
    assert [(l.typ, l.strike) for l in atm.legs] == [("CE", 25000.0)], "long_atm unchanged"
    c.ce_vol[k > c.spot] = 0.0                       # no traded OTM call -> no trade (never an ITM substitute)
    assert BO.make_plan(c, "long_otm", +1, "expiry") is None
    cfg = BO.OPTION_SIZES["c10"]
    assert BO.option_lots("long_otm", [("CE", 25500.0, 1)], [40.0], 75, "NIFTY", 25010.0, cfg)[:1] == \
        BO.option_lots("long_atm", [("CE", 25500.0, 1)], [40.0], 75, "NIFTY", 25010.0, cfg)[:1]
    assert BO.option_lots("long_otm", [("CE", 25500.0, 1)], [40.0], 75, "NIFTY", 25010.0, cfg)[1]["rule"] == "premium"


def test_bg24_adds_otm_twins_of_long_atm():
    for a in G.AGENTS:
        g23, g24 = G.grammar(a, "bg23"), G.grammar(a, "bg24")
        assert g24[:len(g23)] == g23, a
        atm = [r for r in g23 if a == "options" and r[6].startswith("long_atm:")]
        assert g24[len(g23):] == [r[:6] + ("long_otm:" + r[6].split(":")[1],) + r[7:] for r in atm], a
    assert sum(G.grammar_sizes("bg24").values()) - sum(G.grammar_sizes("bg23").values()) == 2424
    c24 = [c for a in G.AGENTS for m in G.MARKET_TYPES for c in G.cell_grammar(a, m, "bg24") if c.version == "bg24"]
    assert len(c24) == 4 * 2424 == len({c.key for c in c24})
    assert all(json.loads(c.key)[0] == "bg24" and c.v1_key is None and c.structure.startswith("long_otm:")
               and c.size == "c10" for c in c24)
    assert "out of the money" in G.describe(c24[0])
    for v in G.VERSIONS[:G.VERSIONS.index("bg24")]:
        assert not any(r[6].startswith("long_otm") for r in G.grammar("options", v)), v


def test_rule_v24_pinned_and_v23_unchanged():
    r = B.load_rule(B.RULE_FILE_V24)
    assert r["_sha256"] == B.RULE_SHA256_V24 == hashlib.sha256((HERE / "builder_rule_v24.json").read_bytes()).hexdigest()
    assert r["version"] == "builder/v24" and r["supersedes"]["sha256"] == B.RULE_SHA256_V23
    assert r["grammar"]["version"] == "bg24" and r["grammar"]["sha256"] == G.grammar_sha256("bg24")
    r23 = B.load_rule(B.RULE_FILE_V23)
    assert r23["grammar"]["sha256"] == G.grammar_sha256("bg23"), "bg23 unchanged"
    for k in r23:
        if k not in ("version", "written", "supersedes", "grammar", "statement", "_sha256") and \
                not k.startswith("candidate_note"):
            assert r.get(k) == r23[k], k


def test_leaderboard_return_on_capital():
    opts = [c for c in G.cell_grammar("options", "RISING", "bg24")]
    strang = next(c for c in opts if c.structure.startswith("short_strangle"))
    otm = next(c for c in opts if c.structure.startswith("long_otm"))
    assert B.capital_per_position(strang.to_json()) == (500000.0, "naked margin")
    assert B.capital_per_position(otm.to_json()) == (100000.0, "premium")
    intr = next(c for c in G.cell_grammar("intraday", "RISING", "bg24"))
    assert B.capital_per_position(intr.to_json())[0] == 5.0 * BE.NOTIONAL * B.MIS_MARGIN_PCT
    ref = {"daily": [0.0, 2000.0, 0.0, 2000.0], "net": 4000.0, "max_dd": 500.0, "sessions": 4}
    rows = B.leaderboard([{"id": "p1", "cand": strang.to_json(), "text": "s", "dsr": 0.97, "reference": ref}],
                         [{"id": "w1", "cand": otm.to_json(), "text": "o", "dsr": 0.85, "reference": ref}],
                         {"p1": {"days": 10, "net": 5000.0, "trades": 2, "status": "watching"}}, {})["rows"]
    assert [r["id"] for r in rows] == ["w1", "p1"]                 # same Rs, a fifth of the capital ranks first
    assert rows[0]["ref_daily_pct"] == 1.0 and rows[1]["ref_daily_pct"] == 0.2
    assert rows[1]["forward"]["daily_pct"] == 0.1 and "forward" not in rows[0]
    assert rows[0]["trades_live"] is False and rows[1]["trades_live"] is True


def test_bg25_option_selling_plans_and_lots():
    from types import SimpleNamespace
    k = np.arange(23500.0, 26550.0, 50.0)
    c = SimpleNamespace(spot=25010.0, expiry=20210128, strike=k, ce_close=np.full(len(k), 10.0),
                        pe_close=np.full(len(k), 10.0), ce_vol=np.full(len(k), 5.0), pe_vol=np.full(len(k), 5.0))
    legs = lambda p: [(l.typ, l.strike, l.side) for l in p.legs]          # noqa: E731
    assert legs(BO.make_plan(c, "credit_spread", +1, "expiry")) == [("PE", 24500.0, -1), ("PE", 23750.0, 1)]
    assert legs(BO.make_plan(c, "credit_spread", -1, "expiry")) == [("CE", 25500.0, -1), ("CE", 26250.0, 1)]
    assert legs(BO.make_plan(c, "short_otm", +1, "expiry")) == [("PE", 24500.0, -1)]
    assert legs(BO.make_plan(c, "short_otm", -1, "expiry")) == [("CE", 25500.0, -1)]
    c.pe_vol[k < 24500.0] = 0.0                      # no traded wing further out -> no spread (the naked leg still trades)
    assert BO.make_plan(c, "credit_spread", +1, "expiry") is None
    assert BO.make_plan(c, "short_otm", +1, "expiry") is not None
    cfg = BO.OPTION_SIZES["c10"]
    n, b = BO.option_lots("credit_spread", [("PE", 24500.0, -1), ("PE", 23750.0, 1)], [60.0, 20.0], 75, "NIFTY",
                          25010.0, cfg)
    assert b["rule"] == "max_loss" and b["per_lot_rs"] == (750.0 - 40.0) * 75 and n == 1                 # 53,250 a lot
    n, b = BO.option_lots("short_otm", [("PE", 24500.0, -1)], [60.0], 75, "NIFTY", 25010.0, cfg)
    assert b["rule"] == "naked_margin" and n == int(500000 // (0.12 * 25010.0 * 75))
    opts = G.cell_grammar("options", "RISING", "bg25")
    cs = next(x for x in opts if x.structure.startswith("credit_spread"))
    so = next(x for x in opts if x.structure.startswith("short_otm"))
    assert B.capital_per_position(cs.to_json()) == (100000.0, "max loss")
    assert B.capital_per_position(so.to_json()) == (500000.0, "naked margin")


def test_bg25_adds_selling_twins_of_long_atm():
    for a in G.AGENTS:
        g24, g25 = G.grammar(a, "bg24"), G.grammar(a, "bg25")
        assert g25[:len(g24)] == g24, a
        atm = [r for r in g24 if a == "options" and r[6].startswith("long_atm:")]
        assert g25[len(g24):] == [r[:6] + (st + ":" + r[6].split(":")[1],) + r[7:]
                                  for st in ("credit_spread", "short_otm") for r in atm], a
    assert sum(G.grammar_sizes("bg25").values()) - sum(G.grammar_sizes("bg24").values()) == 4848
    c25 = [c for a in G.AGENTS for m in G.MARKET_TYPES for c in G.cell_grammar(a, m, "bg25") if c.version == "bg25"]
    assert len(c25) == 4 * 4848 == len({c.key for c in c25})
    assert all(json.loads(c.key)[0] == "bg25" and c.v1_key is None and c.size == "c10" for c in c25)
    assert {c.structure.split(":")[0] for c in c25} == {"credit_spread", "short_otm"}
    assert "bull put spread" in G.describe(next(c for c in c25 if c.structure.startswith("credit_spread")))
    assert "naked" in G.describe(next(c for c in c25 if c.structure.startswith("short_otm")))
    for v in G.VERSIONS[:G.VERSIONS.index("bg25")]:
        assert not any(r[6].split(":")[0] in G.OPTION_STRUCTURES_BG25 for r in G.grammar("options", v)), v


def test_rule_v25_pinned_and_v24_unchanged():
    r = B.load_rule(B.RULE_FILE_V25)
    assert r["_sha256"] == B.RULE_SHA256_V25 == hashlib.sha256((HERE / "builder_rule_v25.json").read_bytes()).hexdigest()
    assert r["version"] == "builder/v25" and r["supersedes"]["sha256"] == B.RULE_SHA256_V24
    assert r["grammar"]["version"] == "bg25" and r["grammar"]["sha256"] == G.grammar_sha256("bg25")
    r24 = B.load_rule(B.RULE_FILE_V24)
    assert r24["grammar"]["sha256"] == G.grammar_sha256("bg24"), "bg24 unchanged"
    for k in r24:
        if k not in ("version", "written", "supersedes", "grammar", "statement", "_sha256") and \
                not k.startswith("candidate_note"):
            assert r.get(k) == r24[k], k


def test_bg26_straddle_and_iron_fly_plans_and_lots():
    from types import SimpleNamespace
    k = np.arange(23500.0, 26550.0, 50.0)
    c = SimpleNamespace(spot=25010.0, expiry=20210128, strike=k, ce_close=np.full(len(k), 10.0),
                        pe_close=np.full(len(k), 10.0), ce_vol=np.full(len(k), 5.0), pe_vol=np.full(len(k), 5.0))
    legs = lambda p: [(l.typ, l.strike, l.side) for l in p.legs]          # noqa: E731
    assert legs(BO.make_plan(c, "short_straddle", +1, "expiry")) == [("CE", 25000.0, -1), ("PE", 25000.0, -1)]
    assert legs(BO.make_plan(c, "short_straddle", -1, "expiry")) == [("CE", 25000.0, -1), ("PE", 25000.0, -1)]
    assert legs(BO.make_plan(c, "iron_fly", +1, "expiry")) == [("CE", 25000.0, -1), ("PE", 25000.0, -1),
                                                               ("CE", 25750.0, 1), ("PE", 24250.0, 1)]
    c.ce_vol[k > 25000.0] = 0.0                      # no traded call wing -> no iron fly (the straddle still trades)
    assert BO.make_plan(c, "iron_fly", +1, "expiry") is None
    assert BO.make_plan(c, "short_straddle", +1, "expiry") is not None
    cfg = BO.OPTION_SIZES["c10"]
    n, b = BO.option_lots("iron_fly", [("CE", 25000.0, -1), ("PE", 25000.0, -1), ("CE", 25750.0, 1),
                                       ("PE", 24250.0, 1)], [200.0, 200.0, 20.0, 20.0], 75, "NIFTY", 25010.0, cfg)
    assert b["rule"] == "max_loss" and b["per_lot_rs"] == (750.0 - 360.0) * 75 and n == int(100000 // (390.0 * 75))
    n, b = BO.option_lots("short_straddle", [("CE", 25000.0, -1), ("PE", 25000.0, -1)], [200.0, 200.0], 75, "NIFTY",
                          25010.0, cfg)
    assert b["rule"] == "naked_margin" and n == int(500000 // (0.12 * 25010.0 * 75))
    opts = G.cell_grammar("options", "RISING", "bg26")
    fly = next(x for x in opts if x.structure.startswith("iron_fly"))
    sd = next(x for x in opts if x.structure.startswith("short_straddle"))
    assert B.capital_per_position(fly.to_json()) == (100000.0, "max loss")
    assert B.capital_per_position(sd.to_json()) == (500000.0, "naked margin")
    assert "iron fly" in G.describe(fly) and "straddle" in G.describe(sd)


def test_bg26_adds_index_minute_futures_and_option_straddles():
    for a in G.AGENTS:
        g25, g26 = G.grammar(a, "bg25"), G.grammar(a, "bg26")
        assert g26[:len(g25)] == g25, a
        if a not in ("futures", "options"):
            assert g26 == g25, a
    new_f = G.grammar("futures", "bg26")[len(G.grammar("futures", "bg25")):]
    assert len(new_f) == 7 * 4 * 2 * len(G.IDX_MIN_EXITS) == 224
    assert {r[2] for r in new_f} == G.BG26_BLOCKS and {r[0] for r in new_f} == {"NIFTY", "BANKNIFTY"}
    assert all(r[1] == "fut" and r[4] == G.BLOCK[r[2]].ready and r[7] == "INDEX" and r[8] == "" for r in new_f)
    g25o = G.grammar("options", "bg25")
    new_o = G.grammar("options", "bg26")[len(g25o):]
    twins = [r for r in g25o if r[6].split(":")[0] in ("short_strangle", "iron_condor")]
    assert new_o[:len(twins)] == [r[:6] + ({"short_strangle": "short_straddle", "iron_condor": "iron_fly"}[
        r[6].split(":")[0]] + ":" + r[6].split(":")[1],) + r[7:] for r in twins]
    neu = new_o[len(twins):]
    assert {r[2] for r in neu} == set(G.NEUTRAL_BG26_BLOCKS)
    assert {r[6].split(":")[0] for r in neu} == {"short_strangle", "iron_condor", "short_straddle", "iron_fly"}
    assert all(r[5][0] != "opt_signal" or r[5] == ("opt_signal", "vix_pct50") for r in neu)
    assert sum(G.grammar_sizes("bg26").values()) - sum(G.grammar_sizes("bg25").values()) == 224 + len(new_o) == 1568
    c26 = [c for a in G.AGENTS for m in G.MARKET_TYPES for c in G.cell_grammar(a, m, "bg26") if c.version == "bg26"]
    assert len(c26) == 4 * 1568 == len({c.key for c in c26})
    assert all(json.loads(c.key)[0] == "bg26" and c.v1_key is None for c in c26)
    old = {c.key for a in G.AGENTS for c in G.cell_grammar(a, "RISING", "bg25")}
    assert all(c.version != "bg26" for a in G.AGENTS for c in G.cell_grammar(a, "RISING", "bg25"))
    assert not old & {c.key for c in c26}
    for v in G.VERSIONS[:G.VERSIONS.index("bg26")]:
        assert not any(r[6].split(":")[0] in G.OPTION_STRUCTURES_BG26 for r in G.grammar("options", v)), v
        assert not any(r[2] in G.BG26_BLOCKS for r in G.grammar("futures", v)), v


def test_bg26_index_minute_blocks_are_the_stock_functions_on_the_index_rows():
    """r_idx_min_* = the unchanged stock block on the NIFTY 50 / NIFTY BANK rows of the minute grid: identical
    triggers / sides there, nothing on any stock row; the engine's signals of a futures sentence sit on its own index."""
    E = engine()
    M = E.ctx.minute
    idx = [M.six[n] for n in BE.F.INDEX_MIN]
    pairs = {"r_idx_min_halfhour": "r_halfhour_mom", "r_idx_min_orb": "r_orb", "r_idx_min_open15": "r_open15",
             "r_idx_min_ohl": "r_ohl", "r_idx_min_candle2": "r_candle2", "r_idx_min_aft_trend": "r_aft_trend"}
    hits = 0
    for b in G.BLOCKS_BG26_IDXMIN:
        wrapped = BE.block_fn(b.fn)
        stock = BE.EXTRA.get(pairs[b.fn[3:]]) or getattr(BE, pairs[b.fn[3:]])
        for kw in b.combos():
            kw = dict(kw)
            t1, s1, _r1, _h1 = wrapped(E.ctx, **kw)
            t1, s1 = np.asarray(t1), np.asarray(s1)
            others = np.ones(M.shape[0], bool)
            others[idx] = False
            assert not t1[others].any(), (b.name, kw)
            class _Ix:
                def __init__(s_, ctx):
                    s_._c = ctx
                    s_.minute = BE._IndexRowsPanel(ctx.minute)
                def __getattr__(s_, k):
                    return getattr(s_._c, k)
            t2, s2, _r2, _h2 = stock(_Ix(E.ctx), **kw)
            t2, s2 = np.asarray(t2), np.asarray(s2)
            assert (t1[idx] == t2[idx]).all() and (np.where(t1[idx], s1[idx] if s1.ndim else s1, 0) ==
                                                  np.where(t2[idx], s2[idx] if s2.ndim else s2, 0)).all(), b.name
            hits += int(t1[idx].sum())
        for inst, row in (("NIFTY", "_NIFTY50_min"), ("BANKNIFTY", "_NIFTYBANK_min")):
            c = next(x for x in G.cell_grammar("futures", "RISING", "bg26") if x.block == b.name and
                     x.instrument == inst)
            assert set(E.signals(c, mtype=None)["s"].tolist()) <= {M.six[row]}, (b.name, inst)
    assert hits > 100, hits
    assert BE.block_fn("be:r_orb") is not BE.block_fn("be:r_idx_min_orb")


def test_live_index_minute_signal_equals_the_engine():
    """Live support parity for the futures agent's bg26 index minute rules (bld_promoted's all-day path, index rows):
    the engine's block on the live panel (history + today's column cut at the entry minute) triggers exactly the
    engine's side for that day."""
    from stratlab import builder_live as BL
    E = engine()
    M = E.ctx.minute
    checked = days_with = 0
    for b in G.BLOCKS_BG26_IDXMIN:
        for inst in ("NIFTY", "BANKNIFTY"):
            c = next(x for x in G.cell_grammar("futures", "RISING", "bg26") if x.block == b.name and
                     x.instrument == inst)
            assert c.entry in BL.LIVE_ENTRIES
            sig = E.signals(c, mtype=None)
            ts = sorted({int(t) for t in sig["t"].tolist() if int(t) > BL.HIST + 1})
            quiet = sorted(set(range(BL.HIST + 2, len(E.mcal))) - set(ts))
            for t in ts[:2] + ts[-1:] + quiet[:1]:
                d = int(E.mcal[t])
                want = [(inst, int(sd)) for tt, sd in zip(sig["t"].tolist(), sig["side"].tolist()) if int(tt) == t]
                rows = BL.minute_rows(E, c, None)
                hist = BL.minute_history(E, rows, upto=t)
                today = {}
                for i in rows:
                    bars = _day_bars(E, M.syms[i], d)
                    if bars is not None:
                        today[M.syms[i]] = BL.today_fields(bars, M.f["pc"][i, t], d, G.ENTRY_ALL[c.entry])
                got = BL.minute_signal(c, hist, today, d, None)
                assert [(x[0], x[1]) for x in got] == want, (b.name, inst, d, got, want)
                checked += 1
                days_with += bool(want)
    assert checked >= 40 and days_with >= 30, (checked, days_with)


def test_rule_v26_pinned_and_v25_unchanged():
    r = B.load_rule(B.RULE_FILE_V26)
    assert r["_sha256"] == B.RULE_SHA256_V26 == hashlib.sha256((HERE / "builder_rule_v26.json").read_bytes()).hexdigest()
    assert r["version"] == "builder/v26" and r["supersedes"]["sha256"] == B.RULE_SHA256_V25
    assert r["grammar"]["version"] == "bg26" and r["grammar"]["sha256"] == G.grammar_sha256("bg26")
    r25 = B.load_rule(B.RULE_FILE_V25)
    assert r25["grammar"]["sha256"] == G.grammar_sha256("bg25"), "bg25 unchanged"
    for k in r25:
        if k not in ("version", "written", "supersedes", "grammar", "statement", "_sha256") and \
                not k.startswith("candidate_note"):
            assert r.get(k) == r25[k], k


def test_bg27_adds_the_banknifty_agent():
    assert G.AGENTS[-1] == G.AGENT_BN and G.agents_of("bg26") == G.AGENTS_V1 and G.agents_of("bg27") == G.AGENTS
    for a in G.AGENTS_V1:
        assert G.grammar(a, "bg27") == G.grammar(a, "bg26"), a
    for v in G.VERSIONS[:G.VERSIONS.index("bg27")]:
        assert G.grammar(G.AGENT_BN, v) == [], v
    g = G.grammar(G.AGENT_BN, "bg27")
    assert len(g) == G.grammar_sizes("bg27")[G.AGENT_BN] == 6452
    assert {r[0] for r in g} == {"BANKNIFTY"} and {r[7] for r in g} == {"INDEX"}
    assert all((r[8] == "c10") == (r[1] == "opt") for r in g)
    assert {r[2] for r in g} == G.BN_BLOCKS | G.BG26_BLOCKS and len(G.BLOCKS_BN_DAILY) == 38
    assert all(G.BLOCK[b.name].fn.startswith("be:r_bn_") for b in G.BLOCKS_BN_DAILY)
    for r in g:
        if r[1] == "opt":
            st = r[6].split(":")[0]
            neutral = st in G.OPTION_STRUCTURES["neutral"] + G.OPTION_STRUCTURES_BG26
            assert not neutral or r[2] == "bn_idx_calm", r
            assert r[5][0] != "opt_signal" or r[5] == (("opt_signal", "vix_pct50") if neutral else ("opt_signal", "sma10"))
    cs = [c for m in G.MARKET_TYPES for c in G.cell_grammar(G.AGENT_BN, m, "bg27")]
    assert len(cs) == 4 * 6452 == len({c.key for c in cs})
    assert all(json.loads(c.key)[:2] == ["bg27", "banknifty"] and c.v1_key is None for c in cs)
    assert all(c.horizon == "intraday" for c in cs if c.grid == "idx_minute")
    assert all(G.is_opt(c) == (c.product == "opt") for c in cs)
    old = {c.key for a in G.AGENTS_V1 for c in G.cell_grammar(a, "RISING", "bg26")}
    assert not old & {c.key for c in cs}
    assert G.grammar_sha256("bg26") == B.load_rule(B.RULE_FILE_V26)["grammar"]["sha256"]
    d27 = G.draw_batch("9999", [], version="bg27")
    d26 = G.draw_batch("9999", [], version="bg26")
    assert len(d27) == 480 and sum(c.agent == G.AGENT_BN for c in d27) == 80
    assert len(d26) == 400 and not any(c.agent == G.AGENT_BN for c in d26)
    assert "BANK NIFTY" in G.describe(next(c for c in cs if c.block == "bn_rel")) and \
        "BANK BANK" not in " ".join(G.describe(c) for c in cs[:200])


def test_bg27_bank_blocks_are_the_nifty_functions_on_bank_niftys_own_bars():
    """r_bn_* = the unchanged NIFTY index function on a context whose index series IS BANK NIFTY's daily bars (from
    the _NIFTYBANK_min minute bars), with its own feature cache: computing the BANK NIFTY version never changes the
    NIFTY one, and the two differ."""
    import copy
    E = engine()
    b = E.idx["BANKNIFTY"]
    assert np.isfinite(b["c"]).sum() > 1000 and E.ctx.bank_daily is b
    differ = 0
    for blk in G.BLOCKS_BN_DAILY:
        if blk.name == "bn_rel":
            continue
        base = BE.block_fn("be:r_" + blk.fn[8:])
        kw = dict(next(iter(blk.combos())))
        before = [np.asarray(x) for x in base(E.ctx, **kw)[:2]]
        t1, s1 = [np.asarray(x) for x in BE.block_fn(blk.fn)(E.ctx, **kw)[:2]]
        after = [np.asarray(x) for x in base(E.ctx, **kw)[:2]]
        assert all((x == y).all() for x, y in zip(before, after)), blk.name
        manual = copy.copy(E.ctx)
        manual.daily = BE._BankDailyPanel(E.ctx.daily, b)
        manual._c = {}
        t2, s2 = [np.asarray(x) for x in base(manual, **kw)[:2]]
        assert (t1 == t2).all() and (s1 == s2).all(), blk.name
        differ += int((t1 != before[0]).any())
    assert differ >= 20, differ
    t, s, r, _h = BE.r_bn_rel(E.ctx, n=5, x=0.01, mode="cont")
    bc, nc = b["c"], E.ctx.daily.nifty["c"]
    k = int(np.nonzero(np.asarray(t)[0])[0][10])
    rel = (bc[k] / bc[k - 5] - 1) - (nc[k] / nc[k - 5] - 1)
    assert abs(rel) >= 0.01 and np.asarray(s)[0, k] == np.sign(rel) and abs(np.asarray(r)[0, k] - abs(rel)) < 1e-12
    assert np.asarray(BE.r_bn_rel(E.ctx, n=5, x=0.01, mode="fade")[1])[0, k] == -np.sign(rel)
    # minute: BANK NIFTY's relative opening move; NIFTY's own row never triggers
    M = E.ctx.minute
    t, s, _r, _h = BE.r_idx_min_rel_open(E.ctx, win="15", x=0.003, mode="cont")
    t = np.asarray(t)
    assert t[M.six["_NIFTYBANK_min"]].sum() > 50 and not t[M.six["_NIFTY50_min"]].any()
    assert not np.delete(t, [M.six["_NIFTYBANK_min"]], axis=0).any()


def test_bg27_banknifty_live_parity():
    """The BANKNIFTY agent's live paths decide as the engine: index futures from the evening's signal (pending on data
    cut at D = the engine's D+1 entries) and the intraday minute rules on today's bars cut at the entry minute."""
    from stratlab import builder_live as BL
    from agents import builder_promoted as BP
    E = engine()
    M = E.ctx.minute
    cs = G.cell_grammar(G.AGENT_BN, "RISING", "bg27")
    assert all(BP.supported(c)[0] for c in cs)
    assert all(BP.is_idx_daily(c) for c in cs if c.grid == "idx_daily" and c.product == "fut")
    assert all(BP.is_option(c) for c in cs if c.product == "opt")
    assert all(BP.is_minute_rule(c) for c in cs if c.grid == "idx_minute")
    daily = {}
    for c in cs:
        if c.grid == "idx_daily" and c.product == "fut" and c.exit == ("hold", 2):
            daily.setdefault(c.block, c)
    n_d = 0
    for blk in ("bn_idx_breakout", "bn_idx_gap_up_hold", "bn_rel", "bn_idx_macd_up", "bn_idx_up_streak"):
        c = daily[blk]
        days = [t for t in sorted({int(t) for t in E.signals(c, mtype=None)["t"].tolist()}) if 250 < t < len(E.dcal) - 2]
        for t in days[:2] + days[-1:]:
            D, D1 = int(E.dcal[t]), int(E.dcal[t + 1])
            ED = BE.Engine(SP.ServerSource(syn_root(), upto=D))
            held = {x[1] for x in BE.run_jobs(ED, [BE.Job("k", c, None, 0, D, False)])["k"]["trades"]
                    if x[-1] == "window_end"}
            pend = BL.pending_next_open(ED, c, held, None, next_day=D1)
            EN = BE.Engine(SP.ServerSource(syn_root(), upto=D1))
            got = [(x[1], int(x[3])) for x in BE.run_jobs(EN, [BE.Job("k", c, None, 0, D1, False)])["k"]["trades"]
                   if int(x[2]) == D1]
            assert sorted(got) == sorted((p[0], p[1]) for p in pend), (blk, D, pend, got)
            n_d += bool(got)
    assert n_d >= 5, n_d
    n_m = 0
    for blk in ("bn_rel_open5", "bn_rel_open15", "bn_rel_open30", "idx_orb15"):
        c = next(x for x in cs if x.block == blk)
        sig = E.signals(c, mtype=None)
        ts = sorted({int(t) for t in sig["t"].tolist() if int(t) > BL.HIST + 1})
        for t in ts[:2] + ts[-1:]:
            d = int(E.mcal[t])
            want = [("BANKNIFTY", int(sd)) for tt, sd in zip(sig["t"].tolist(), sig["side"].tolist()) if int(tt) == t]
            rows = BL.minute_rows(E, c, None)
            hist = BL.minute_history(E, rows, upto=t)
            today = {}
            for i in rows:
                bars = _day_bars(E, M.syms[i], d)
                if bars is not None:
                    today[M.syms[i]] = BL.today_fields(bars, M.f["pc"][i, t], d, G.ENTRY_ALL[c.entry])
            got = BL.minute_signal(c, hist, today, d, None)
            assert [(x[0], x[1]) for x in got] == want, (blk, d, got, want)
            n_m += bool(want)
    assert n_m >= 10, n_m


def test_bg27_banknifty_options_live_step_equals_the_engine():
    """The BANKNIFTY agent's option sentences: live_step on data cut at D decides D+1 as the engine does at D+1."""
    E = engine()
    lo = int(E.dcal[250])
    cs = [c for c in G.cell_grammar(G.AGENT_BN, "RISING", "bg27") if c.product == "opt" and
          c.block in ("bn_idx_breakout", "bn_idx_breakdown") and c.exit[0] in ("opt_hold", "opt_expiry")]
    picks = {}
    for c in cs:
        picks.setdefault((c.structure.split(":")[0], c.exit[0]), c)
    seen = 0
    for (_st, _ex), c in sorted(picks.items())[:6]:
        days = sorted({int(t) for t in E.signals(c)["t"].tolist() if 260 < int(t) < len(E.dcal) - 4})
        for t in days[:1]:
            D, D1, D2 = (int(E.dcal[t + i]) for i in range(3))
            ls = BO.live_step(BE.Engine(SP.ServerSource(syn_root(), upto=D)), c, "k", lo, D1)
            full = BE.run_jobs(BE.Engine(SP.ServerSource(syn_root(), upto=D2)),
                               [BE.Job("k", c, None, lo, D2, False)])["k"]["trades"]
            ent = [x for x in full if int(x[2]) == D1]
            if ls["entry"]:
                if ent:
                    seen += 1
            else:
                assert not ent, (c.structure, D1, ent)
    assert seen >= 2, seen


def test_rule_v27_pinned_and_v26_unchanged():
    r = B.load_rule(B.RULE_FILE_V27)
    assert r["_sha256"] == B.RULE_SHA256_V27 == hashlib.sha256((HERE / "builder_rule_v27.json").read_bytes()).hexdigest()
    assert r["version"] == "builder/v27" and r["supersedes"]["sha256"] == B.RULE_SHA256_V26
    assert r["grammar"]["version"] == "bg27" and r["grammar"]["sha256"] == G.grammar_sha256("bg27")
    assert r["batch"]["size"] == 480 == len(G.agents_of("bg27")) * 4 * r["batch"]["per_cell"]
    car = EV.planted_candidates(r)
    assert set(car) == set(G.AGENTS) and car[G.AGENT_BN].instrument == "BANKNIFTY"
    r26 = B.load_rule(B.RULE_FILE_V26)
    assert r26["grammar"]["sha256"] == G.grammar_sha256("bg26"), "bg26 unchanged"
    assert r["controls"]["planted"]["carriers"] == {**r26["controls"]["planted"]["carriers"],
                                                    G.AGENT_BN: r["controls"]["planted"]["carriers"][G.AGENT_BN]}
    for k in r26:
        if k not in ("version", "written", "supersedes", "grammar", "statement", "_sha256", "batch", "controls") and \
                not k.startswith("candidate_note"):
            assert r.get(k) == r26[k], k


def test_bg28_participant_inputs_and_signals():
    """stratlab/part_extra reads the participant-wise OI files the way datagen_features.build_participant does (old
    era <= OLD_END from OLD_VIEW, new era after it from NSE_NEW; FII / Pro rows; a missing column or file = NaN), and
    each bg28 block function decides as written on injected series."""
    from stratlab import datagen_features as F
    from stratlab import part_extra as PX
    d_old, d_new = os.path.join(_TMP, "px_old"), os.path.join(_TMP, "px_new")
    for d in (d_old, d_new):
        os.makedirs(d, exist_ok=True)
    o_day, n_day = F.OLD_END, F.OLD_END + 1
    with gzip.open(os.path.join(d_old, "participant_oi.csv.gz"), "wt") as fh:   # an older file: no option columns
        fh.write("date,client_type,fut_idx_long,fut_idx_short,fut_stk_long,fut_stk_short\n")
        fh.write(f"{o_day},FII,100,50,7,3\n{o_day},Pro,10,20,1,1\n{o_day},Client,9,9,9,9\n{n_day},FII,1,1,1,1\n")
    iso = f"{str(n_day)[:4]}-{str(n_day)[4:6]}-{str(n_day)[6:]}"
    with gzip.open(os.path.join(d_new, "participant_oi.csv.gz"), "wt") as fh:
        fh.write("date,client_type,fut_idx_long,fut_idx_short,fut_stk_long,fut_stk_short,opt_idx_call_long,"
                 "opt_idx_put_long,opt_idx_call_short,opt_idx_put_short\n")
        fh.write(f"{iso},FII,300,100,40,20,11,12,13,14\n{iso},Pro ,5,6,7,8,1,2,3,4\n{o_day},FII,999,999,9,9,9,9,9,9\n")
    P = _P6([np.full(3, 100.0)])
    P.cal = np.asarray([o_day, n_day, n_day + 1], np.int64)
    P.tix = {int(x): i for i, x in enumerate(P.cal)}
    old = (F.NSE_NEW, F.OLD_VIEW)
    try:
        F.NSE_NEW, F.OLD_VIEW = d_new, d_old
        x = PX.build_participant_extra(P)
        F.NSE_NEW = os.path.join(_TMP, "px_missing")              # a missing era: its sessions are NaN, no error
        y = PX.build_participant_extra(P)
    finally:
        F.NSE_NEW, F.OLD_VIEW = old
    assert set(x) == set(PX.PART_X_KEYS) and len(PX.PART_X_KEYS) == 16
    assert x["fii_fut_idx_long"][0] == 100 and x["fii_fut_idx_short"][0] == 50, "old era from OLD_VIEW only"
    assert x["fii_fut_idx_long"][1] == 300 and x["fii_fut_stk_short"][1] == 20, "new era from NSE_NEW only"
    assert np.isnan(x["fii_opt_idx_call_long"][0]) and x["fii_opt_idx_put_short"][1] == 14, "missing column = NaN"
    assert x["pro_fut_idx_short"][0] == 20 and x["pro_opt_idx_put_long"][1] == 2 and np.isnan(x["pro_fut_idx_long"][2])
    assert y["fii_fut_idx_long"][0] == 100 and np.isnan(y["fii_fut_idx_long"][1])
    # signals on injected series
    T = 400
    rng = np.random.default_rng(3)
    C = _C6(_P6([np.full(T, 100.0)]))
    px = {k: np.full(T, 1000.0) for k in PX.PART_X_KEYS}
    share = 0.5 + 0.01 * rng.standard_normal(T)
    share[300], share[301], share[350] = 0.9, 0.9, 0.1
    px["fii_fut_idx_long"], px["fii_fut_idx_short"] = 1000.0 * share, 1000.0 * (1 - share)
    walk = np.cumsum(rng.standard_normal(T))
    px["fii_opt_idx_call_long"] = 1000.0 + walk
    px["fii_opt_idx_call_long"][320:] += 50.0                     # a +50 step in the bullish options position
    px["fii_fut_stk_short"] = 1000.0 + walk
    px["fii_fut_stk_short"][330:] += 50.0                         # FIIs add stock-futures shorts: net falls
    px["pro_fut_idx_long"] = 1000.0 + walk
    px["pro_fut_idx_long"][340:] += 50.0
    C._c["d:part_x"] = px
    t, s, _r, _h = BE.r_fii_long_share(C, 0.1, "with")
    assert t[0, 300] and s[0, 300] == 1 and not t[0, 301], "entering the top decile, first day only"
    assert t[0, 350] and s[0, 350] == -1
    assert BE.r_fii_long_share(C, 0.1, "against")[1][0, 300] == -1
    t, s, _r, _h = BE.r_fii_opt_bias(C, 1.5)
    assert t[0, 320] and s[0, 320] == 1 and not t[0, :200].any(), "200 earlier changes needed"
    t, s, _r, _h = BE.r_fii_stk_fut(C, 1.5)
    assert t[0, 330] and s[0, 330] == -1
    t, s, _r, _h = BE.r_pro_flow(C, 1.5, "with")
    assert t[0, 340] and s[0, 340] == 1 and BE.r_pro_flow(C, 1.5, "against")[1][0, 340] == -1
    C._c["d:part_x"] = {k: np.full(T, np.nan) for k in PX.PART_X_KEYS}     # no data: no signal
    assert not any(BE.block_fn(b.fn)(C, **dict(next(iter(b.combos()))))[0].any() for b in G.BLOCKS_BG28_IDX)
    # stock blocks: delivery % with OI, institutional deal streaks
    c = np.full((2, 30), 100.0)
    c[0, 25:], c[1, 25:] = 103.0, 97.0
    C = _C6(_P6(c))
    C._c["d:ret1"] = C.daily.c / F.lag(C.daily.c, 1) - 1.0
    C._c["d:dp_shock"] = np.full((2, 30), 12.0)
    doi = np.full((2, 30), 0.12)
    doi[1, 25] = 0.05
    C._c["d:doi"] = doi
    t, s, _r, _h = BE.r_deliv_oi(C, 10.0, "up")
    assert list(zip(*np.nonzero(t))) == [(0, 25)] and s[0, 25] == 1
    assert not BE.r_deliv_oi(C, 15.0, "up")[0].any(), "delivery shock 12 < 15 points"
    assert not BE.r_deliv_oi(C, 10.0, "down")[0].any(), "OI up only 5 % on the down day"
    C.daily.excl = {0: np.asarray([C.daily.cal[25]])}
    assert not BE.r_deliv_oi(C, 10.0, "up")[0].any(), "ca_clean"
    inst = np.zeros((2, 30))
    inst[0, [10, 12]] = 12.0                                     # 2 buy days in 5, net 24 crore
    inst[1, [20, 21, 22]] = -8.0                                 # 3 sell days, net -24 crore
    C._c["d:deals"] = {"inst": inst, "other": np.zeros((2, 30))}
    t, s, r, _h = BE.r_inst_streak(C, 2, "accum")
    assert list(zip(*np.nonzero(t))) == [(0, 12), (0, 13), (0, 14)] and r[0, 12] == 24.0
    assert not BE.r_inst_streak(C, 3, "accum")[0].any()
    t, s, _r, _h = BE.r_inst_streak(C, 3, "distrib")
    assert list(zip(*np.nonzero(t))) == [(1, 22), (1, 23), (1, 24)] and (s[t] == -1).all()
    inst[1, 22] = -3.0                                           # net -19 crore: under Rs 20 crore
    assert not BE.r_inst_streak(C, 2, "distrib")[0].any()


def test_bg28_adds_participant_rules():
    want = {"intraday": 384, "scalping": 0, "swing": 480, "options": 1440, "futures": 480, G.AGENT_BN: 840}
    assert G.agents_of("bg28") == G.AGENTS and len(G.AGENTS) == 6
    for a in G.AGENTS:
        g27, g28 = G.grammar(a, "bg27"), G.grammar(a, "bg28")
        assert g28[:len(g27)] == g27, a
        assert len(g28) - len(g27) == want[a], (a, len(g28) - len(g27))
        assert all(r[2] in G.BG28_BLOCKS for r in g28[len(g27):]), a
    assert G.grammar_sha256("bg27") == B.load_rule(B.RULE_FILE_V30)["grammar"]["sha256"], "bg27 unchanged"
    assert 4 * sum(G.grammar_sizes("bg28").values()) == 254188 == 239692 + 4 * sum(want.values())
    c28 = [c for a in G.AGENTS for m in G.MARKET_TYPES for c in G.cell_grammar(a, m, "bg28") if c.version == "bg28"]
    assert len(c28) == 14496 == len({c.key for c in c28}) == 4 * sum(want.values())
    assert all(json.loads(c.key)[0] == "bg28" and c.v1_key is None for c in c28)
    old = {c.key for a in G.AGENTS for c in G.cell_grammar(a, "RISING", "bg27")}
    assert not old & {c.key for c in c28}
    assert {c.block for c in c28 if c.agent in ("options", G.AGENT_BN)} == {b.name for b in G.BLOCKS_BG28_IDX}
    assert {c.instrument for c in c28 if c.agent == G.AGENT_BN} == {"BANKNIFTY"}
    assert {c.structure.split(":")[0] for c in c28 if G.is_opt(c)} == set(G.BG28_DIRECTIONAL)
    assert all(c.size == "c10" for c in c28 if G.is_opt(c) or c.instrument == "STOCKS" and c.agent != "swing")
    assert all(c.size == "" for c in c28 if c.product == "fut" and c.instrument != "STOCKS")
    assert {c.block for c in c28 if c.agent == "intraday"} == {b.name for b in G.BLOCKS_BG28}
    assert {c.grid for c in c28 if c.agent == "intraday"} == {"prev_eod"}
    fut_long = {c.block for c in c28 if c.agent == "futures" and c.instrument == "STOCKS"}
    assert fut_long == {b.name for b in G.BLOCKS_BG28}, "futures: both sides"
    assert all(BE.EXTRA[G.BLOCK[b].fn.split(":", 1)[1]] for b in G.BG28_BLOCKS)
    for v in G.VERSIONS[:G.VERSIONS.index("bg28")]:
        assert not any(r[2] in G.BG28_BLOCKS for a in G.agents_of(v) for r in G.grammar(a, v)), v
    d28 = G.draw_batch("9999", [], version="bg28")
    assert len(d28) == 480 and sum(c.agent == G.AGENT_BN for c in d28) == 80


def test_bg28_signals_use_no_future_data():
    """Every bg28 block on the synthetic server data: the signal at t computed on data CUT at t equals the signal at t
    on the full data (decided in the evening of t from data dated <= t); the participant fields are read from the
    synthetic participant_oi file (FII / Pro, index + stock futures + index options)."""
    E = engine()
    px = BE.part_extra(E.ctx)
    assert all(np.isfinite(px[k]).sum() > 1000 for k in px), {k: int(np.isfinite(v).sum()) for k, v in px.items()}
    full, days = {}, set()
    for b in G.BLOCKS_BG28 + G.BLOCKS_BG28_IDX:
        for p in b.combos():
            tr, sd, _r, _h = BE.block_fn(b.fn)(E.ctx, **dict(p))
            full[(b.name, p)] = (np.asarray(tr), np.asarray(sd))
        tr = full[(b.name, next(iter(b.combos())))][0]
        if b.name.startswith("inst_"):
            continue                                  # the synthetic deals are too sparse for a streak
        hit = sorted({int(t) for t in np.nonzero(tr)[1].tolist() if 300 < t < len(E.dcal) - 1})
        assert hit, b.name
        days.add(hit[len(hit) // 2])
    days = sorted(days)[:5] + [int(len(E.dcal) // 2)]
    syms = E.ctx.daily.syms
    checked = 0
    for t in days:
        D = int(E.dcal[t])
        ctx = SP.ServerSource(syn_root(), upto=D).ctx()
        assert int(ctx.daily.cal[-1]) == D
        ix = [ctx.daily.syms.index(s) for s in syms]
        for (name, p), (tr, sd) in full.items():
            b = G.BLOCK[name]
            t2, s2, _r, _h = BE.block_fn(b.fn)(ctx, **dict(p))
            t2, s2 = np.asarray(t2)[:, -1], np.asarray(s2)[:, -1]
            if b.grid == "daily":
                t2, s2 = t2[ix], s2[ix]
            assert (t2 == tr[:, t]).all() and (s2 == sd[:, t]).all(), (name, p, D)
            checked += int(t2.any())
    assert checked >= 10, checked


def test_bg28_bundle_freezes_participant_fields_and_old_bundles_load():
    from stratlab import builder_bundle as BB
    from stratlab import part_extra as PX
    d = os.path.join(_TMP, "bundle28")
    shutil.rmtree(d, ignore_errors=True)
    BB.write_bundle(syn_source(), d)
    want = BE.part_extra(syn_source().ctx())
    got = BB.BundleSource(d).ctx()._c["d:part_x"]
    for k in PX.PART_X_KEYS:
        assert np.allclose(np.nan_to_num(got[k], nan=-1), np.nan_to_num(want[k], nan=-1)), k
    c = BB.BundleSource(d).ctx()
    a = np.asarray(BE.r_fii_opt_bias(c, 1.0)[0])
    assert a.any() and (a == np.asarray(BE.r_fii_opt_bias(engine().ctx, 1.0)[0])).all()
    # a bundle frozen before bg28 (no f_px_ arrays): loads, every participant field NaN, no signal, no live read
    z = dict(np.load(os.path.join(d, "arrays.npz"), allow_pickle=True))
    np.savez_compressed(os.path.join(d, "arrays.npz"), **{k: v for k, v in z.items() if not k.startswith("f_px_")})
    man = json.load(open(os.path.join(d, "manifest.json")))
    p = os.path.join(d, "arrays.npz")
    man["files"]["arrays.npz"] = {"sha256": BB._sha(p), "bytes": os.path.getsize(p)}
    with open(os.path.join(d, "manifest.json"), "w") as fh:
        json.dump(man, fh, sort_keys=True, default=str)
    c = BB.BundleSource(d).ctx()
    assert all(np.isnan(c._c["d:part_x"][k]).all() for k in PX.PART_X_KEYS)
    for b in G.BLOCKS_BG28_IDX:
        assert not np.asarray(BE.block_fn(b.fn)(c, **dict(next(iter(b.combos()))))[0]).any(), b.name
    assert np.asarray(BE.r_deliv_oi(c, 10.0, "up")[0]).any(), "the stock blocks read data every bundle holds"


def test_bg28_rules_are_live_supported():
    """bld_promoted accepts every bg28 sentence (index rules through the forward plan / options live_step; stock
    rules swing / futures / intraday next morning), and the forward plan of an index rule and of a next-morning
    stock rule decides as the engine does one session later."""
    from stratlab import builder_live as BL
    from agents import builder_promoted as BP
    cs = [c for a in G.AGENTS for c in G.cell_grammar(a, "RISING", "bg28") if c.block in G.BG28_BLOCKS]
    assert all(BP.supported(c)[0] for c in cs)
    assert all(BP.is_idx_daily(c) for c in cs if c.grid == "idx_daily" and c.product == "fut")
    assert all(BP.is_option(c) for c in cs if c.product == "opt")
    assert all(BP.is_swing(c) for c in cs if c.agent in ("swing", "futures") and c.instrument == "STOCKS")
    assert all(BP.is_minute_rule(c) for c in cs if c.agent == "intraday")
    idx = next(c for c in cs if c.agent == G.AGENT_BN and c.block == "fii_opt_bias" and c.product == "fut"
               and c.exit == ("hold", 2))
    stk = next(c for c in cs if c.agent == "intraday" and c.block == "deliv_oi_up" and c.exit[0] == "time")
    assert BP.supported(idx) == (True, "") and BP.supported(stk) == (True, "")
    E = engine()
    n = 0
    for c in (idx, stk):
        days = [t for t in sorted({int(t) for t in E.signals(c, mtype=None)["t"].tolist()})
                if 250 < t < len(E.dcal) - 2]
        for t in days[len(days) // 2:][:2]:
            D, D1 = int(E.dcal[t]), int(E.dcal[t + 1])
            ED = BE.Engine(SP.ServerSource(syn_root(), upto=D))
            names = ED.frozen_names(c)
            held = {x[1] for x in BE.run_jobs(ED, [BE.Job("k", c, None, 0, D, False, names=names and tuple(names))]
                                              )["k"]["trades"] if x[-1] == "window_end"}
            pend = BL.pending_next_open(ED, c, held, names, next_day=D1)
            EN = BE.Engine(SP.ServerSource(syn_root(), upto=D1))
            got = [(x[1], int(x[3])) for x in BE.run_jobs(EN, [BE.Job("k", c, None, 0, D1, False,
                                                                      names=names and tuple(names))])["k"]["trades"]
                   if int(x[2]) == D1]
            if c.grid == "prev_eod":
                M = EN.ctx.minute
                tm = EN.mcal.tolist().index(D1)
                pend = [(s, sd, r) for s, sd, r in pend if np.isfinite(M.f[c.entry][M.six[s], tm])][:BE.MAX_PER_DAY]
            assert sorted(got) == sorted((p[0], p[1]) for p in pend), (c.block, D, pend, got)
            n += bool(got)
    assert n >= 2, n


def test_rule_v31_pinned_and_v30_unchanged():
    """builder/v31 changes ONLY the grammar (bg28 = bg27 + the participant / delivery-OI / deal-streak sentences):
    every other section is builder/v30's word for word (its schedule included)."""
    r = B.load_rule(B.RULE_FILE_V31)
    assert r["_sha256"] == B.RULE_SHA256_V31 == hashlib.sha256((HERE / "builder_rule_v31.json").read_bytes()).hexdigest()
    assert r["version"] == "builder/v31" and r["supersedes"]["sha256"] == B.RULE_SHA256_V30 and r["written"] == "2026-12-19"
    assert ("builder/v31", B.RULE_FILE_V31, B.RULE_SHA256_V31) in B.RULES     # pinned and valid (v32 is current)
    assert r["grammar"]["version"] == "bg28" and r["grammar"]["sha256"] == G.grammar_sha256("bg28")
    r30 = B.load_rule(B.RULE_FILE_V30)
    assert r30["grammar"]["sha256"] == G.grammar_sha256("bg27"), "bg27 unchanged"
    assert {k: v for k, v in r["grammar"].items() if k not in ("version", "sha256", "participant_positioning")} == \
        {k: v for k, v in r30["grammar"].items() if k not in ("version", "sha256")}
    for k in set(r) | set(r30):
        if k not in ("version", "written", "supersedes", "grammar", "grammar_note_v31", "_sha256"):
            assert r.get(k) == r30.get(k), k
    assert r["batch"]["size"] == 480 == len(G.agents_of("bg28")) * 4 * r["batch"]["per_cell"]
    assert set(EV.planted_candidates(r)) == set(G.AGENTS)
    assert "14496 new keys, 254188 sentences" in r["grammar"]["participant_positioning"]


_BG29_WANT = {"intraday": 3360, "scalping": 1992, "swing": 1440, "options": 1920, "futures": 1200, G.AGENT_BN: 1100}
_BG29_ALL = G.BLOCKS_BG29 + G.BLOCKS_BG29_IDX + G.BLOCKS_BG29_BN + G.BLOCKS_BG29_MIN + G.BLOCKS_BG29_IDXMIN


def _bg29_trail(r) -> bool:
    return r[5][0] in G.TRAIL_KINDS + G.ATR_KINDS and r[2] in G.BG29_TRAIL_BLOCKS


def test_bg29_adds_rules():
    """bg29 = bg28 byte for byte + the bg29 blocks and the trailing / ATR-trailing exits of the bg7-bg20 minute
    blocks; every new sentence is a new bg29 key, no bg28 key changes."""
    assert G.agents_of("bg29") == G.AGENTS and G.VERSIONS.index("bg29") < G.VERSIONS.index(G.GRAMMAR_VERSION)
    for a in G.AGENTS:
        g28, g29 = G.grammar(a, "bg28"), G.grammar(a, "bg29")
        assert g29[:len(g28)] == g28, a
        assert len(g29) - len(g28) == _BG29_WANT[a], (a, len(g29) - len(g28))
        new = g29[len(g28):]
        assert all(r[2] in G.BG29_BLOCKS or _bg29_trail(r) for r in new), a
        assert len(set(new)) == len(new) and not set(new) & set(g28), a
    assert G.grammar_sha256("bg28") == B.load_rule(B.RULE_FILE_V31)["grammar"]["sha256"], "bg28 unchanged"
    assert G.grammar_sha256("bg27") == B.load_rule(B.RULE_FILE_V30)["grammar"]["sha256"], "bg27 unchanged"
    assert 4 * sum(G.grammar_sizes("bg29").values()) == 298236 == 254188 + 4 * sum(_BG29_WANT.values())
    # every bg28 key, its v1 twin and its version are unchanged (fingerprint of bg28's 254,188 keys)
    h = hashlib.sha256()
    for a in G.agents_of("bg28"):
        for m in G.MARKET_TYPES:
            for c in G.cell_grammar(a, m, "bg28"):
                h.update(c.key.encode()); h.update(str(c.v1_key).encode()); h.update(c.version.encode())
    assert h.hexdigest() == "0b3f69429ed1c15bcc4df7ae0af775bb2ad57b49bc24b9af1a999382237a7042"
    c29 = [c for a in G.AGENTS for m in G.MARKET_TYPES for c in G.cell_grammar(a, m, "bg29") if c.version == "bg29"]
    assert len(c29) == 44048 == len({c.key for c in c29}) == 4 * sum(_BG29_WANT.values())
    assert all(json.loads(c.key)[0] == "bg29" and c.v1_key is None for c in c29)
    old = {c.key for a in G.AGENTS for m in G.MARKET_TYPES for c in G.cell_grammar(a, m, "bg28")}
    assert not old & {c.key for c in c29}
    trail = [c for c in c29 if c.block in G.BG29_TRAIL_BLOCKS]
    assert len(trail) == 4 * 2 * 768 and {c.agent for c in trail} == {"intraday", "scalping"}
    assert {c.block for c in trail} == G.BG29_TRAIL_BLOCKS
    assert all(c.exit in G.TRAIL_EXITS[c.agent] + G.ATR_EXITS[c.agent] for c in trail)
    assert {c.block for c in c29 if c.agent == "options"} == {b.name for b in G.BLOCKS_BG29_IDX}
    assert {c.block for c in c29 if c.agent == G.AGENT_BN} == \
        {b.name for b in G.BLOCKS_BG29_BN + G.BLOCKS_BG29_IDXMIN}
    assert {c.instrument for c in c29 if c.agent == G.AGENT_BN} == {"BANKNIFTY"}
    assert {c.structure.split(":")[0] for c in c29 if G.is_opt(c)} == set(G.BG28_DIRECTIONAL)
    assert {c.block for c in c29 if c.agent == "scalping"} - G.BG29_TRAIL_BLOCKS == {b.name for b in G.BLOCKS_BG29_MIN}
    assert {c.block for c in c29 if c.agent == "swing"} == {b.name for b in G.BLOCKS_BG29}
    assert {c.block for c in c29 if c.agent == "futures" and c.instrument == "STOCKS"} == {b.name for b in G.BLOCKS_BG29}
    assert all(c.size == "c10" for c in c29 if G.is_opt(c) or c.instrument == "STOCKS" and c.agent != "swing")
    assert all(c.size == "" for c in c29 if c.product == "fut" and c.instrument != "STOCKS")
    for c in c29:      # a minute rule's time exit is > 30 minutes after its entry
        if c.grid in ("minute", "idx_minute") and c.exit[0] == "time":
            assert G.ENTRY_ALL[c.exit[1]] > G.ENTRY_ALL[c.entry] + 30, c
    assert all(G.BLOCK[b].fn.split(":", 1)[1] in BE.EXTRA for b in G.BG29_BLOCKS)
    for v in G.VERSIONS[:G.VERSIONS.index("bg29")]:
        assert not any(r[2] in G.BG29_BLOCKS or _bg29_trail(r) for a in G.agents_of(v) for r in G.grammar(a, v)), v
    d29 = G.draw_batch("9999", [], version="bg29")
    assert len(d29) == 480 and sum(c.agent == G.AGENT_BN for c in d29) == 80
    assert "BANK NIFTY" in G.describe(next(c for c in c29 if c.block == "bn_idx_pullback3"))


def test_bg29_block_signals():
    """Each bg29 block on the synthetic data does what its sentence says (checked by hand at triggered cells); stock
    minute blocks never trigger on an index row, index minute blocks only on the index rows."""
    E = engine()
    P, M = E.ctx.daily, E.ctx.minute
    c, h, l = (np.asarray(a, float) for a in (P.c, P.h, P.l))
    # pullback3: close > SMA50 > SMA200 after a 3-session fall
    t, s, _r, _h = BE.r_pullback3(E.ctx, 0.04, "up")
    t = np.asarray(t)
    i, k = [int(x[0]) for x in np.nonzero(t)]
    assert c[i, k] / c[i, k - 3] - 1 <= -0.04 and c[i, k] > np.mean(c[i, k - 49:k + 1]) > np.mean(c[i, k - 199:k + 1])
    t, s, _r, _h = BE.r_pullback3(E.ctx, 0.04, "down")
    i, k = [int(x[0]) for x in np.nonzero(np.asarray(t))]
    assert c[i, k] / c[i, k - 3] - 1 >= 0.04 and np.asarray(s)[i, k] == -1
    # NR-n breakout
    t, s, _r, _h = BE.r_nr_break(E.ctx, 7, "up")
    ii, kk = np.nonzero(np.asarray(t))
    for i, k in list(zip(ii.tolist(), kk.tolist()))[:20]:
        rng = h[i, k - 7:k] - l[i, k - 7:k]
        assert rng[-1] <= rng.min() + 1e-12 and c[i, k] > h[i, k - 1]
    # unfilled gap
    t, s, _r, _h = BE.r_gap_unfilled(E.ctx, 0.02, "up")
    o = np.asarray(P.o, float)
    for i, k in zip(*[x.tolist() for x in np.nonzero(np.asarray(t))]):
        assert o[i, k - 1] / c[i, k - 2] - 1 >= 0.02 and min(l[i, k - 1], l[i, k]) > c[i, k - 2] and c[i, k] >= c[i, k - 1]
    # cross-sectional relative strength (>= XS_MIN ranked names: none on 4 synthetic stocks; 2 for the check)
    assert not np.asarray(BE.r_rs_rank(E.ctx, 20, 0.1, "up")[0]).any()
    keep = BE.XS_MIN
    try:
        BE.XS_MIN = 2
        t, s, _r, _h = BE.r_rs_rank(E.ctx, 20, 0.1, "up")
        t = np.asarray(t)
        assert t.any() and (np.asarray(s)[t] == 1).all()
        nc = np.asarray(P.nifty["c"], float)
        i, k = [int(x[0]) for x in np.nonzero(t)]
        rel = c[:, k] / c[:, k - 20] - 1 - (nc[k] / nc[k - 20] - 1)
        assert rel[i] == np.nanmax(rel) and c[i, k] > c[i, k - 20]
        assert np.asarray(BE.r_rs_rank(E.ctx, 20, 0.1, "down")[0]).any()
    finally:
        BE.XS_MIN = keep
    # VIX peak, post-expiry
    vc = np.asarray(P.vix["c"], float)
    t = np.asarray(BE.r_vix_peak(E.ctx, 0.1, 0.05)[0])[0]
    assert t.any() and all(vc[k] / vc[k - 1] - 1 <= -0.05 for k in np.nonzero(t)[0])
    t, s, _r, _h = BE.r_idx_post_expiry(E.ctx, 0.01, "cont")
    for k in np.nonzero(np.asarray(t)[0])[0].tolist():
        d = int(P.cal[k])
        assert BE.monthly_expiry(d // 100) == d and np.asarray(s)[0, k] == np.sign(nc[k] / nc[k - 5] - 1)
    assert (np.asarray(BE.r_idx_post_expiry(E.ctx, 0.01, "fade")[1]) == -np.asarray(s)).all()
    # minute blocks
    idx_rows = [M.six["_NIFTY50_min"], M.six["_NIFTYBANK_min"]]
    for b in G.BLOCKS_BG29_MIN + G.BLOCKS_BG29_IDXMIN:
        for p in b.combos():
            t = np.asarray(BE.block_fn(b.fn)(E.ctx, **dict(p))[0])
            on_idx = t[idx_rows].any()
            assert on_idx == (b.grid == "idx_minute") or not t.any(), (b.name, p)
            if b.grid == "minute":
                assert not t[idx_rows].any(), b.name
            else:
                assert not np.delete(t, idx_rows, axis=0).any(), b.name
        assert np.asarray(BE.block_fn(b.fn)(E.ctx, **dict(list(b.combos())[0]))[0]).any() or b.name == "idx_orb_narrow"
    pc, o9, c5 = M.f["pc"], M.f["o0915"], M.f["c0919"]
    t, s, _r, _h = BE.r_gap_trend(E.ctx, 0.01, 5, "with")
    for i, k in list(zip(*[x.tolist() for x in np.nonzero(np.asarray(t))]))[:30]:
        tr, gap, r5 = pc[i, k] / pc[i, k - 5] - 1, o9[i, k] / pc[i, k] - 1, c5[i, k] / o9[i, k] - 1
        assert abs(tr) >= 0.02 and abs(gap) >= 0.01 and np.sign(gap) == np.sign(tr) == np.sign(r5) == np.asarray(s)[i, k]
    t, s, _r, _h = BE.r_orb_narrow(E.ctx, 0.75, "cont")
    hi, lo, cc = M.f["h0944"], M.f["l0944"], M.f["c1059"]
    for i, k in list(zip(*[x.tolist() for x in np.nonzero(np.asarray(t))]))[:30]:
        assert (cc[i, k] > hi[i, k]) == (np.asarray(s)[i, k] == 1) and (cc[i, k] > hi[i, k] or cc[i, k] < lo[i, k])


def test_bg29_signals_use_no_future_data():
    """Look-ahead: for every bg29 block (daily, index, BANK NIFTY, minute, index minute) the signal at session t on
    data CUT at t (ServerSource upto = t's date) equals the signal at t on the full data. Daily blocks are decided in
    the evening of t from data dated <= t; minute blocks use earlier sessions and today's fields before the entry
    (the intraday cut at the entry minute is checked by test_live_minute_signal_equals_the_engine and below)."""
    E = engine()
    keep = BE.XS_MIN
    BE.XS_MIN = 2                                       # let rs_rank trigger on the 4 synthetic stocks
    try:
        full, days_d, days_m = {}, set(), set()
        for b in _BG29_ALL:
            for p in b.combos():
                tr, sd, _r, _h = BE.block_fn(b.fn)(E.ctx, **dict(p))
                full[(b.name, p)] = (np.asarray(tr), np.asarray(sd))
            tr = np.asarray(np.any([full[(b.name, p)][0] for p in b.combos()], axis=0))
            hit = sorted({int(t) for t in np.nonzero(tr)[1].tolist() if 200 < t < len(E.dcal) - 1})
            if b.name in ("idx_orb_narrow", "bn_idx_brk_vix_up") and not hit:
                continue                              # (rare on the synthetic data; still compared on every cut)
            assert hit, b.name
            (days_m if b.grid in ("minute", "idx_minute") else days_d).add(hit[len(hit) // 2])
        assert len(E.mcal) == len(E.dcal) and (np.asarray(E.mcal) == np.asarray(E.dcal)).all()
        days = sorted(days_d)[:4] + sorted(days_m)[:4] + [int(len(E.dcal) // 2)]
        syms = E.ctx.daily.syms
        msyms = E.ctx.minute.syms
        checked = 0
        for t in days:
            D = int(E.dcal[t])
            ctx = BE.Engine(SP.ServerSource(syn_root(), upto=D)).ctx
            assert int(ctx.daily.cal[-1]) == D
            ix = [ctx.daily.syms.index(x) for x in syms]
            mx = [ctx.minute.syms.index(x) for x in msyms]
            for (name, p), (tr, sd) in full.items():
                b = G.BLOCK[name]
                t2, s2, _r, _h = BE.block_fn(b.fn)(ctx, **dict(p))
                t2, s2 = np.asarray(t2)[:, -1], np.asarray(s2)[:, -1]
                if b.grid == "daily":
                    t2, s2 = t2[ix], s2[ix]
                elif b.grid in ("minute", "idx_minute"):
                    t2, s2 = t2[mx], s2[mx]
                assert (t2 == tr[:, t]).all() and (s2[t2] == sd[:, t][t2]).all(), (name, p, D)
                checked += int(t2.any())
        assert checked >= 20, checked
    finally:
        BE.XS_MIN = keep


def test_bg29_rules_are_live_supported():
    """bld_promoted accepts every bg29 sentence, and per block family the live path decides as the engine: next-open
    plans on data cut at D (swing, futures stock, intraday next morning, NIFTY / BANKNIFTY index futures, the
    BANKNIFTY agent) = the engine's D+1 entries; options live_step at D = the engine's D+1 entry; index-minute rules
    (NIFTY / BANKNIFTY futures, the BANKNIFTY agent) and the stock minute blocks on today's bars CUT at the entry
    minute = the engine's signal; the trailing-exit sentences run in the engine."""
    from stratlab import builder_live as BL
    from agents import builder_promoted as BP
    cs = [c for a in G.AGENTS for c in G.cell_grammar(a, "RISING", "bg29") if c.version == "bg29"]
    assert len(cs) == sum(_BG29_WANT.values())
    assert all(BP.supported(c)[0] for c in cs), next(BP.supported(c) for c in cs if not BP.supported(c)[0])
    assert all(BP.is_idx_daily(c) for c in cs if c.grid == "idx_daily" and c.product == "fut")
    assert all(BP.is_option(c) for c in cs if c.product == "opt")
    assert all(BP.is_swing(c) for c in cs if c.agent in ("swing", "futures") and c.instrument == "STOCKS")
    assert all(BP.is_minute_rule(c) for c in cs if c.agent in ("intraday", "scalping"))
    assert all(BP.is_minute_rule(c) for c in cs if c.grid == "idx_minute")
    assert all(c.entry in BL.LIVE_ENTRIES for c in cs if c.grid in ("minute", "idx_minute", "prev_eod"))
    E = engine()

    def pick(agent, block, inst=None, ex=None, prod=None):
        return next(c for c in cs if c.agent == agent and c.block == block and (inst is None or c.instrument == inst)
                    and (ex is None or c.exit == ex) and (prod is None or c.product == prod))

    nxt = [pick("swing", "nr_break_up", ex=("hold", 5)), pick("futures", "rally3"), pick("futures", "nr_break_up"),
           pick("intraday", "nr_break_down"), pick("intraday", "pullback3"),
           pick("futures", "idx_pullback3", "NIFTY", ("hold", 2), "fut"),
           pick("futures", "idx_post_expiry", "BANKNIFTY", ("hold", 2), "fut"),
           pick(G.AGENT_BN, "bn_idx_rally3", ex=("hold", 2), prod="fut"),
           pick(G.AGENT_BN, "bn_idx_post_expiry", ex=("hold", 2), prod="fut")]
    n = 0
    for c in nxt:
        days = [t for t in sorted({int(t) for t in E.signals(c, mtype=None)["t"].tolist()}) if 250 < t < len(E.dcal) - 2]
        assert days, (c.agent, c.block)
        for t in days[len(days) // 2:][:2]:
            D, D1 = int(E.dcal[t]), int(E.dcal[t + 1])
            ED = BE.Engine(SP.ServerSource(syn_root(), upto=D))
            names = ED.frozen_names(c)
            held = {x[1] for x in BE.run_jobs(ED, [BE.Job("k", c, None, 0, D, False, names=names and tuple(names))]
                                              )["k"]["trades"] if x[-1] == "window_end"}
            pend = BL.pending_next_open(ED, c, held, names, next_day=D1)
            EN = BE.Engine(SP.ServerSource(syn_root(), upto=D1))
            got = [(x[1], int(x[3])) for x in BE.run_jobs(EN, [BE.Job("k", c, None, 0, D1, False,
                                                                      names=names and tuple(names))])["k"]["trades"]
                   if int(x[2]) == D1]
            if c.grid == "prev_eod":
                M = EN.ctx.minute
                tm = EN.mcal.tolist().index(D1)
                pend = [(s, sd, r) for s, sd, r in pend if np.isfinite(M.f[c.entry][M.six[s], tm])][:BE.MAX_PER_DAY]
            assert sorted(got) == sorted((p[0], p[1]) for p in pend), (c.agent, c.block, D, pend, got)
            n += bool(got)
    assert n >= 6, n
    # options: live_step on data cut at D decides D+1 as the engine
    lo = int(E.dcal[250])
    seen = 0
    for blk in ("idx_rally3", "idx_post_expiry", "bn_idx_pullback3"):
        agent = G.AGENT_BN if blk.startswith("bn_") else "options"
        c = next(x for x in cs if x.agent == agent and x.block == blk and x.product == "opt"
                 and x.structure.startswith("long_atm") and x.exit[0] == "opt_hold")
        days = sorted({int(t) for t in E.signals(c)["t"].tolist() if 260 < int(t) < len(E.dcal) - 4})
        for t in days[:2]:
            D, D1, D2 = (int(E.dcal[t + i]) for i in range(3))
            ls = BO.live_step(BE.Engine(SP.ServerSource(syn_root(), upto=D)), c, "k", lo, D1)
            full = BE.run_jobs(BE.Engine(SP.ServerSource(syn_root(), upto=D2)),
                               [BE.Job("k", c, None, lo, D2, False)])["k"]["trades"]
            ent = [x for x in full if int(x[2]) == D1]
            if ls["entry"]:
                seen += bool(ent)
            else:
                assert not ent, (c.block, D1, ent)
    assert seen >= 1, seen
    # minute: every bg29 minute block (stocks) and index-minute block (NIFTY, BANKNIFTY, the BANKNIFTY agent)
    M = E.ctx.minute
    mins = {}
    for c in cs:
        if c.grid in ("minute", "idx_minute") and c.block in G.BG29_BLOCKS:
            mins.setdefault((c.agent, c.block, c.instrument), c)
    assert {k[1] for k in mins} == {b.name for b in G.BLOCKS_BG29_MIN + G.BLOCKS_BG29_IDXMIN}
    hit = set()
    for (_a, blk, inst), c in sorted(mins.items()):
        names = E.frozen_names(c)
        sig = E.signals(c, mtype=None, names=names)
        ts = sorted({int(t) for t in sig["t"].tolist() if int(t) > BL.HIST + 1})
        for t in ts[:1] + ts[-1:]:
            d = int(E.mcal[t])
            if c.grid == "idx_minute":
                want = [(c.instrument, int(sd)) for tt, sd in zip(sig["t"].tolist(), sig["side"].tolist()) if int(tt) == t]
            else:
                want = [(E.names(c)[s], int(sd)) for s, tt, sd in zip(sig["s"].tolist(), sig["t"].tolist(),
                                                                      sig["side"].tolist()) if int(tt) == t]
            rows = BL.minute_rows(E, c, names)
            hist = BL.minute_history(E, rows, upto=t)
            today = {}
            for i in rows:
                bars = _day_bars(E, M.syms[i], d)
                if bars is not None:
                    today[M.syms[i]] = BL.today_fields(bars, M.f["pc"][i, t], d, G.ENTRY_ALL[c.entry])
            got = BL.minute_signal(c, hist, today, d, names)
            assert [(x[0], x[1]) for x in got] == want, (c.agent, blk, inst, d, got, want)
            if want:
                hit.add((blk, inst))
    assert {b for b, _i in hit} >= {b.name for b in G.BLOCKS_BG29_MIN} | {"idx_gap_trend", "idx_lasthour_gap"}, hit
    assert {i for _b, i in hit} >= {"STOCKS", "NIFTY", "BANKNIFTY"}, hit
    # the trailing / ATR-trailing exits on the bg7-bg20 minute blocks run in the engine (and walk like any trail)
    for agent in ("intraday", "scalping"):
        for blk in ("orb15", "halfhour_mom", "aft_trend"):
            for kind in ("trail", "atr"):
                c = next(x for x in cs if x.agent == agent and x.block == blk and
                         (x.exit[0] in G.ATR_KINDS if kind == "atr" else x.exit[0] in G.TRAIL_KINDS))
                tr = BE.run_jobs(E, [BE.Job("k", c, None, 0, int(E.dcal[-1]), False)])["k"]["trades"]
                assert tr, (agent, blk, c.exit)


def test_rule_v32_pinned_and_v31_unchanged():
    """builder/v32 changes ONLY the grammar (bg29 = bg28 + the price-pattern / volatility-regime / relative-strength /
    expiry / opening-variation sentences and the bg7-bg20 minute blocks' trailing exits): every other section is
    builder/v31's word for word (its schedule included)."""
    r = B.load_rule(B.RULE_FILE_V32)
    assert r["_sha256"] == B.RULE_SHA256_V32 == hashlib.sha256((HERE / "builder_rule_v32.json").read_bytes()).hexdigest()
    assert r["version"] == "builder/v32" and r["supersedes"]["sha256"] == B.RULE_SHA256_V31 and r["written"] == "2026-12-20"
    assert ("builder/v32", B.RULE_FILE_V32, B.RULE_SHA256_V32) in B.RULES     # pinned and valid (v33 is current)
    assert r["grammar"]["version"] == "bg29" and r["grammar"]["sha256"] == G.grammar_sha256("bg29")
    r31 = B.load_rule(B.RULE_FILE_V31)
    assert r31["grammar"]["sha256"] == G.grammar_sha256("bg28"), "bg28 unchanged"
    assert {k: v for k, v in r["grammar"].items() if k not in ("version", "sha256", "price_patterns_and_open_variations")} == \
        {k: v for k, v in r31["grammar"].items() if k not in ("version", "sha256")}
    for k in set(r) | set(r31):
        if k not in ("version", "written", "supersedes", "grammar", "grammar_note_v32", "_sha256"):
            assert r.get(k) == r31.get(k), k
    assert r["batch"]["size"] == 480 == len(G.agents_of("bg29")) * 4 * r["batch"]["per_cell"]
    assert set(EV.planted_candidates(r)) == set(G.AGENTS)
    assert "44048 new keys, 298236 sentences" in r["grammar"]["price_patterns_and_open_variations"]



_BG30_WANT = {"intraday": 2304, "scalping": 0, "swing": 2880, "options": 2880, "futures": 1920, G.AGENT_BN: 1680}
_BG30_ALL = G.BLOCKS_BG30 + G.BLOCKS_BG30_IDX + G.BLOCKS_BG30_BN


def test_bg30_adds_rules():
    """bg30 = bg29 byte for byte + the Aroon / TRIX / Vortex / Hull / CMF / force-index stock blocks and the TRIX /
    Hull / rate-of-change index blocks; every new sentence is a new bg30 key, no bg29 key changes."""
    assert G.agents_of("bg30") == G.AGENTS and G.VERSIONS.index("bg30") < G.VERSIONS.index(G.GRAMMAR_VERSION)
    for a in G.AGENTS:
        g29, g30 = G.grammar(a, "bg29"), G.grammar(a, "bg30")
        assert g30[:len(g29)] == g29, a
        assert len(g30) - len(g29) == _BG30_WANT[a], (a, len(g30) - len(g29))
        new = g30[len(g29):]
        assert all(r[2] in G.BG30_BLOCKS for r in new), a
        assert len(set(new)) == len(new) and not set(new) & set(g29), a
    assert G.grammar_sha256("bg29") == B.load_rule(B.RULE_FILE_V32)["grammar"]["sha256"], "bg29 unchanged"
    assert 4 * sum(G.grammar_sizes("bg30").values()) == 344892 == 298236 + 4 * sum(_BG30_WANT.values())
    h = hashlib.sha256()          # every bg29 key, its v1 twin and its version are unchanged
    for a in G.agents_of("bg29"):
        for m in G.MARKET_TYPES:
            for c in G.cell_grammar(a, m, "bg29"):
                h.update(c.key.encode()); h.update(str(c.v1_key).encode()); h.update(c.version.encode())
    assert h.hexdigest() == "4dd31addc7b51258cf120ad9614ea8346808b81fa90c31ed6e77c7b44255a97a"
    c30 = [c for a in G.AGENTS for m in G.MARKET_TYPES for c in G.cell_grammar(a, m, "bg30") if c.version == "bg30"]
    assert len(c30) == 46656 == len({c.key for c in c30}) == 4 * sum(_BG30_WANT.values())
    assert all(json.loads(c.key)[0] == "bg30" and c.v1_key is None for c in c30)
    old = {c.key for a in G.AGENTS for m in G.MARKET_TYPES for c in G.cell_grammar(a, m, "bg29")}
    assert not old & {c.key for c in c30}
    assert {c.block for c in c30 if c.agent == "options"} == {b.name for b in G.BLOCKS_BG30_IDX}
    assert {c.block for c in c30 if c.agent == G.AGENT_BN} == {b.name for b in G.BLOCKS_BG30_BN}
    assert {c.instrument for c in c30 if c.agent == G.AGENT_BN} == {"BANKNIFTY"}
    assert {c.structure.split(":")[0] for c in c30 if G.is_opt(c)} == set(G.BG28_DIRECTIONAL)
    assert {c.block for c in c30 if c.agent == "swing"} == {b.name for b in G.BLOCKS_BG30}
    assert {c.block for c in c30 if c.agent == "futures" and c.instrument == "STOCKS"} == {b.name for b in G.BLOCKS_BG30}
    assert {c.block for c in c30 if c.agent == "intraday"} == {b.name for b in G.BLOCKS_BG30}
    assert {c.entry for c in c30 if c.agent == "intraday"} == {"o0915", "o0920"}
    assert all(c.size == "c10" for c in c30 if G.is_opt(c) or c.instrument == "STOCKS" and c.agent != "swing")
    assert all(c.size == "" for c in c30 if c.product == "fut" and c.instrument != "STOCKS")
    assert all(G.BLOCK[b].fn.split(":", 1)[1] in BE.EXTRA for b in G.BG30_BLOCKS)
    for v in G.VERSIONS[:G.VERSIONS.index("bg30")]:
        assert not any(r[2] in G.BG30_BLOCKS for a in G.agents_of(v) for r in G.grammar(a, v)), v
    d30 = G.draw_batch("9999", [], version="bg30")
    assert len(d30) == 480 and sum(c.agent == G.AGENT_BN for c in d30) == 80
    assert "BANK NIFTY" in G.describe(next(c for c in c30 if c.block == "bn_idx_hull_up"))


def _ref_series(c, h=None, l=None, v=None):
    import pandas as pd
    return pd.Series(c, dtype=float), (pd.Series(h, dtype=float) if h is not None else None), \
        (pd.Series(l, dtype=float) if l is not None else None), (pd.Series(v, dtype=float) if v is not None else None)


def test_bg30_indicators_match_a_reference():
    """The bg30 indicators equal a plain pandas re-implementation on one synthetic stock (Aroon, TRIX, Vortex, Hull,
    Chaikin Money Flow, force index), and each block triggers exactly where its sentence says."""
    import pandas as pd
    E = engine()
    P = E.ctx.daily
    i = 0
    c, h, l, v = (np.asarray(x, float)[i] for x in (P.c, P.h, P.l, P.v))
    C, H, L, V = (pd.Series(x) for x in (c, h, l, v))
    # Aroon(25)
    up, dn = BE._aroon(P.h, P.l, 25)
    n = 25
    ru = H.rolling(n + 1).apply(lambda a: 100.0 * (n - (n - int(np.flatnonzero(a == a.max())[-1]))) / n, raw=True)
    rd = L.rolling(n + 1).apply(lambda a: 100.0 * (n - (n - int(np.flatnonzero(a == a.min())[-1]))) / n, raw=True)
    k = np.isfinite(ru.to_numpy())
    assert k.sum() > 1000 and np.allclose(up[i][k], ru.to_numpy()[k]) and np.allclose(dn[i][k], rd.to_numpy()[k])
    # TRIX(15)
    e = C.ewm(span=15, adjust=False, min_periods=15).mean()
    e = e.ewm(span=15, adjust=False, min_periods=15).mean().ewm(span=15, adjust=False, min_periods=15).mean()
    rt = 100.0 * e.pct_change(fill_method=None)
    bt = BE._trix(P.c, 15)[i]
    k = np.isfinite(rt.to_numpy())
    assert k.sum() > 1000 and np.allclose(bt[k], rt.to_numpy()[k])
    # Hull(20)
    def wma(s, m):
        w = np.arange(1, m + 1, dtype=float)
        return s.rolling(m).apply(lambda a: (a * w).sum() / w.sum(), raw=True)
    rh = wma(2 * wma(C, 10) - wma(C, 20), 4)
    bh = BE._hma(P.c, 20)[i]
    k = np.isfinite(rh.to_numpy())
    assert k.sum() > 1000 and np.allclose(bh[k], rh.to_numpy()[k])
    # CMF(20) and the force index EMA(13)
    mfm = ((C - L) - (H - C)) / (H - L)
    rc = (mfm * V).rolling(20).sum() / V.rolling(20).sum()
    tr, sd, _r, _h = BE.r_cmf(E.ctx, thr=0.1, trend="any", mode="up")
    rcv = rc.to_numpy()
    want = (rcv > 0.1) & (np.r_[np.nan, rcv[:-1]] <= 0.1)
    got = np.asarray(tr)[i]
    ok = BE.ca_clean(P, 21)[i] & np.isfinite(rcv) & np.isfinite(np.r_[np.nan, rcv[:-1]])
    assert got.sum() > 3 and (got == (want & ok)).all()
    fi = ((C - C.shift(1)) * V).ewm(span=13, adjust=False, min_periods=13).mean().to_numpy()
    em = C.ewm(span=50, adjust=False, min_periods=50).mean().to_numpy()
    tr, sd, _r, _h = BE.r_force(E.ctx, n=50, k=13, mode="down")
    f1, e1 = np.r_[np.nan, fi[:-1]], np.r_[np.nan, em[:-1]]
    ok = BE.ca_clean(P, 52)[i] & np.isfinite(fi) & np.isfinite(f1) & np.isfinite(em) & np.isfinite(e1)
    want = ok & (em < e1) & (fi < 0) & (f1 >= 0)
    assert np.asarray(tr)[i].sum() > 3 and (np.asarray(tr)[i] == want).all() and (np.asarray(sd)[i][want] == -1).all()
    # Vortex(14)
    pc = C.shift(1)
    trr = pd.concat([H - L, (H - pc).abs(), (L - pc).abs()], axis=1).max(axis=1)
    vip = (H - L.shift(1)).abs().rolling(14).sum() / trr.rolling(14).sum()
    vim = (L - H.shift(1)).abs().rolling(14).sum() / trr.rolling(14).sum()
    d = (vip - vim).to_numpy()
    d1 = np.r_[np.nan, d[:-1]]
    tr, sd, _r, _h = BE.r_vortex(E.ctx, n=14, trend="any", mode="up")
    ok = BE.ca_clean(P, 16)[i] & np.isfinite(d) & np.isfinite(d1)
    assert (np.asarray(tr)[i] == (ok & (d > 0) & (d1 <= 0))).all() and np.asarray(tr)[i].sum() > 3
    # index rate of change on NIFTY 50's closes
    nc = pd.Series(np.asarray(P.nifty["c"], float))
    roc = (nc / nc.shift(20) - 1.0).to_numpy()
    tr, sd, _r, _h = BE.r_idx_roc(E.ctx, n=20, trend="any", mode="down")
    want = np.isfinite(roc) & np.isfinite(np.r_[np.nan, roc[:-1]]) & (roc < 0) & (np.r_[np.nan, roc[:-1]] >= 0)
    assert np.asarray(tr)[0].sum() > 3 and (np.asarray(tr)[0] == want).all()


def test_bg30_trend_filter_lookback_is_corporate_action_clean():
    """A bg30 block with a trend filter (sma50 / sma200) never trades on a session whose trend window holds a
    corporate-action exclusion day: an exclusion 40 sessions before a Hull / Vortex / CMF signal removes it."""
    E = engine()
    P = E.ctx.daily
    saved = P.excl
    try:
        for fn, kw, back in ((BE.r_hull, dict(n=20, trend="sma200", mode="up"), 150),
                             (BE.r_vortex, dict(n=14, trend="sma50", mode="up"), 40),
                             (BE.r_cmf, dict(thr=0.05, trend="sma50", mode="up"), 40)):
            P.excl = saved
            tr = np.asarray(fn(E.ctx, **kw)[0])
            ss, ts = np.nonzero(tr)
            k = [j for j in range(len(ts)) if ts[j] > back + 5]
            assert k, fn.__name__
            s, t = int(ss[k[len(k) // 2]]), int(ts[k[len(k) // 2]])
            ex = {kk: v for kk, v in (saved or {}).items()}
            ex[s] = np.array([int(P.cal[t - back])], np.int64)
            P.excl = ex
            assert not np.asarray(fn(E.ctx, **kw)[0])[s, t], fn.__name__
    finally:
        P.excl = saved


def test_bg30_signals_use_no_future_data():
    """Look-ahead: for every bg30 block (daily stock, NIFTY 50, BANK NIFTY) the signal at session t on data CUT at t
    (ServerSource upto = t's date) equals the signal at t on the full data."""
    E = engine()
    full, days = {}, set()
    for b in _BG30_ALL:
        for p in b.combos():
            tr, sd, _r, _h = BE.block_fn(b.fn)(E.ctx, **dict(p))
            full[(b.name, p)] = (np.asarray(tr), np.asarray(sd))
        tr = np.asarray(np.any([full[(b.name, p)][0] for p in b.combos()], axis=0))
        hit = sorted({int(t) for t in np.nonzero(tr)[1].tolist() if 200 < t < len(E.dcal) - 1})
        assert hit, b.name
        days.add(hit[len(hit) // 2])
    days = sorted(days)[:6] + [int(len(E.dcal) // 2)]
    syms = E.ctx.daily.syms
    checked = 0
    for t in days:
        D = int(E.dcal[t])
        ctx = BE.Engine(SP.ServerSource(syn_root(), upto=D)).ctx
        assert int(ctx.daily.cal[-1]) == D
        ix = [ctx.daily.syms.index(x) for x in syms]
        for (name, p), (tr, sd) in full.items():
            b = G.BLOCK[name]
            t2, s2, _r, _h = BE.block_fn(b.fn)(ctx, **dict(p))
            t2, s2 = np.asarray(t2)[:, -1], np.asarray(s2)[:, -1]
            if b.grid == "daily":
                t2, s2 = t2[ix], s2[ix]
            assert (t2 == tr[:, t]).all() and (s2[t2] == sd[:, t][t2]).all(), (name, p, D)
            checked += int(t2.any())
    assert checked >= 20, checked


def test_bg30_rules_are_live_supported():
    """bld_promoted accepts every bg30 sentence, and the live path decides as the engine: next-open plans on data cut
    at D (swing, futures stock, intraday next morning, NIFTY / BANKNIFTY index futures, the BANKNIFTY agent) = the
    engine's D+1 entries; options live_step at D = the engine's D+1 entry."""
    from stratlab import builder_live as BL
    from agents import builder_promoted as BP
    cs = [c for a in G.AGENTS for c in G.cell_grammar(a, "RISING", "bg30") if c.version == "bg30"]
    assert len(cs) == sum(_BG30_WANT.values())
    assert all(BP.supported(c)[0] for c in cs), next(BP.supported(c) for c in cs if not BP.supported(c)[0])
    assert all(BP.is_idx_daily(c) for c in cs if c.grid == "idx_daily" and c.product == "fut")
    assert all(BP.is_option(c) for c in cs if c.product == "opt")
    assert all(BP.is_swing(c) for c in cs if c.agent in ("swing", "futures") and c.instrument == "STOCKS")
    assert all(BP.is_minute_rule(c) for c in cs if c.agent == "intraday")
    assert all(c.entry in BL.LIVE_ENTRIES for c in cs if c.grid == "prev_eod")
    E = engine()

    def pick(agent, block, inst=None, ex=None, prod=None):
        return next(c for c in cs if c.agent == agent and c.block == block and (inst is None or c.instrument == inst)
                    and (ex is None or c.exit == ex) and (prod is None or c.product == prod))

    nxt = [pick("swing", "hull_up", ex=("hold", 5)), pick("futures", "aroon_down"), pick("futures", "vortex_up"),
           pick("intraday", "force_down"), pick("intraday", "cmf_up"), pick("swing", "trix_down", ex=("hold", 5)),
           pick("futures", "idx_trix_up", "NIFTY", ("hold", 2), "fut"),
           pick("futures", "idx_roc_down", "BANKNIFTY", ("hold", 2), "fut"),
           pick(G.AGENT_BN, "bn_idx_hull_up", ex=("hold", 2), prod="fut")]
    n = 0
    for c in nxt:
        days = [t for t in sorted({int(t) for t in E.signals(c, mtype=None)["t"].tolist()}) if 250 < t < len(E.dcal) - 2]
        assert days, (c.agent, c.block)
        for t in days[len(days) // 2:][:2]:
            D, D1 = int(E.dcal[t]), int(E.dcal[t + 1])
            ED = BE.Engine(SP.ServerSource(syn_root(), upto=D))
            names = ED.frozen_names(c)
            held = {x[1] for x in BE.run_jobs(ED, [BE.Job("k", c, None, 0, D, False, names=names and tuple(names))]
                                              )["k"]["trades"] if x[-1] == "window_end"}
            pend = BL.pending_next_open(ED, c, held, names, next_day=D1)
            EN = BE.Engine(SP.ServerSource(syn_root(), upto=D1))
            got = [(x[1], int(x[3])) for x in BE.run_jobs(EN, [BE.Job("k", c, None, 0, D1, False,
                                                                      names=names and tuple(names))])["k"]["trades"]
                   if int(x[2]) == D1]
            if c.grid == "prev_eod":
                M = EN.ctx.minute
                tm = EN.mcal.tolist().index(D1)
                pend = [(s, sd, r) for s, sd, r in pend if np.isfinite(M.f[c.entry][M.six[s], tm])][:BE.MAX_PER_DAY]
            assert sorted(got) == sorted((p[0], p[1]) for p in pend), (c.agent, c.block, D, pend, got)
            n += bool(got)
    assert n >= 6, n
    lo = int(E.dcal[250])
    seen = 0
    for blk in ("idx_hull_down", "idx_roc_up", "bn_idx_trix_up"):
        agent = G.AGENT_BN if blk.startswith("bn_") else "options"
        c = next(x for x in cs if x.agent == agent and x.block == blk and x.product == "opt"
                 and x.structure.startswith("long_atm") and x.exit[0] == "opt_hold")
        days = sorted({int(t) for t in E.signals(c)["t"].tolist() if 260 < int(t) < len(E.dcal) - 4})
        for t in days[:2]:
            D, D1, D2 = (int(E.dcal[t + i]) for i in range(3))
            ls = BO.live_step(BE.Engine(SP.ServerSource(syn_root(), upto=D)), c, "k", lo, D1)
            fl = BE.run_jobs(BE.Engine(SP.ServerSource(syn_root(), upto=D2)),
                             [BE.Job("k", c, None, lo, D2, False)])["k"]["trades"]
            ent = [x for x in fl if int(x[2]) == D1]
            if ls["entry"]:
                seen += bool(ent)
            else:
                assert not ent, (c.block, D1, ent)
    assert seen >= 1, seen


def test_rule_v33_pinned_and_v32_unchanged():
    """builder/v33 changes ONLY the grammar (bg30 = bg29 + the Aroon / TRIX / Vortex / Hull / CMF / force-index and
    index TRIX / Hull / rate-of-change sentences): every other section is builder/v32's word for word."""
    r = B.load_rule(B.RULE_FILE_V33)
    assert r["_sha256"] == B.RULE_SHA256_V33 == hashlib.sha256((HERE / "builder_rule_v33.json").read_bytes()).hexdigest()
    assert r["version"] == "builder/v33" and r["supersedes"]["sha256"] == B.RULE_SHA256_V32 and r["written"] == "2026-12-22"
    assert ("builder/v33", B.RULE_FILE_V33, B.RULE_SHA256_V33) in B.RULES     # pinned and valid (v34 is current)
    assert r["grammar"]["version"] == "bg30" and r["grammar"]["sha256"] == G.grammar_sha256("bg30")
    r32 = B.load_rule(B.RULE_FILE_V32)
    assert r32["grammar"]["sha256"] == G.grammar_sha256("bg29"), "bg29 unchanged"
    assert {k: v for k, v in r["grammar"].items() if k not in ("version", "sha256", "classic_indicators_3")} == \
        {k: v for k, v in r32["grammar"].items() if k not in ("version", "sha256")}
    for k in set(r) | set(r32):
        if k not in ("version", "written", "supersedes", "grammar", "grammar_note_v33", "_sha256"):
            assert r.get(k) == r32.get(k), k
    assert r["batch"]["size"] == 480 == len(G.agents_of("bg30")) * 4 * r["batch"]["per_cell"]
    assert set(EV.planted_candidates(r)) == set(G.AGENTS)
    assert "46656 new keys, 344892 sentences" in r["grammar"]["classic_indicators_3"]


_BG31_WANT = {"intraday": 3072, "scalping": 0, "swing": 3840, "options": 2880, "futures": 2400, G.AGENT_BN: 1680}
_BG31_ALL = G.BLOCKS_BG31 + G.BLOCKS_BG31_IDX + G.BLOCKS_BG31_BN


def test_bg31_adds_rules():
    """bg31 = bg30 byte for byte + the Stochastic RSI / Awesome / TSI / Ultimate / KAMA / key-reversal / climax /
    wide-range stock blocks and the Stochastic RSI / TSI / KAMA index blocks; every new sentence is a new bg31 key, no bg30 key changes."""
    assert G.agents_of("bg31") == G.AGENTS and G.GRAMMAR_VERSION == "bg31"
    for a in G.AGENTS:
        g30, g31 = G.grammar(a, "bg30"), G.grammar(a, "bg31")
        assert g31[:len(g30)] == g30, a
        assert len(g31) - len(g30) == _BG31_WANT[a], (a, len(g31) - len(g30))
        new = g31[len(g30):]
        assert all(r[2] in G.BG31_BLOCKS for r in new), a
        assert len(set(new)) == len(new) and not set(new) & set(g30), a
    assert G.grammar_sha256("bg30") == B.load_rule(B.RULE_FILE_V33)["grammar"]["sha256"], "bg30 unchanged"
    assert 4 * sum(G.grammar_sizes("bg31").values()) == 400380 == 344892 + 4 * sum(_BG31_WANT.values())
    h = hashlib.sha256()          # every bg30 key, its v1 twin and its version are unchanged
    for a in G.agents_of("bg30"):
        for m in G.MARKET_TYPES:
            for c in G.cell_grammar(a, m, "bg30"):
                h.update(c.key.encode()); h.update(str(c.v1_key).encode()); h.update(c.version.encode())
    assert h.hexdigest() == "b7f831bae481096b5cebd183ee7d2a54d87d2eb6a32791b013ae03afe2022eaa"
    c31 = [c for a in G.AGENTS for m in G.MARKET_TYPES for c in G.cell_grammar(a, m, "bg31") if c.version == "bg31"]
    assert len(c31) == 55488 == len({c.key for c in c31}) == 4 * sum(_BG31_WANT.values())
    assert all(json.loads(c.key)[0] == "bg31" and c.v1_key is None for c in c31)
    old = {c.key for a in G.AGENTS for m in G.MARKET_TYPES for c in G.cell_grammar(a, m, "bg30")}
    assert not old & {c.key for c in c31}
    assert {c.block for c in c31 if c.agent == "options"} == {b.name for b in G.BLOCKS_BG31_IDX}
    assert {c.block for c in c31 if c.agent == G.AGENT_BN} == {b.name for b in G.BLOCKS_BG31_BN}
    assert {c.instrument for c in c31 if c.agent == G.AGENT_BN} == {"BANKNIFTY"}
    assert {c.structure.split(":")[0] for c in c31 if G.is_opt(c)} == set(G.BG28_DIRECTIONAL)
    assert {c.block for c in c31 if c.agent == "swing"} == {b.name for b in G.BLOCKS_BG31}
    assert {c.block for c in c31 if c.agent == "futures" and c.instrument == "STOCKS"} == {b.name for b in G.BLOCKS_BG31}
    assert {c.block for c in c31 if c.agent == "intraday"} == {b.name for b in G.BLOCKS_BG31}
    assert {c.entry for c in c31 if c.agent == "intraday"} == {"o0915", "o0920"}
    assert all(c.size == "c10" for c in c31 if G.is_opt(c) or c.instrument == "STOCKS" and c.agent != "swing")
    assert all(c.size == "" for c in c31 if c.product == "fut" and c.instrument != "STOCKS")
    assert all(G.BLOCK[b].fn.split(":", 1)[1] in BE.EXTRA for b in G.BG31_BLOCKS)
    for v in G.VERSIONS[:G.VERSIONS.index("bg31")]:
        assert not any(r[2] in G.BG31_BLOCKS for a in G.agents_of(v) for r in G.grammar(a, v)), v
    d31 = G.draw_batch("9999", [], version="bg31")
    assert len(d31) == 480 and sum(c.agent == G.AGENT_BN for c in d31) == 80
    assert "BANK NIFTY" in G.describe(next(c for c in c31 if c.block == "bn_idx_kama_up"))



def test_bg31_indicators_match_a_reference():
    """The bg31 indicators equal a plain pandas / loop re-implementation on one synthetic stock (Stochastic RSI, TSI,
    KAMA, Awesome Oscillator, Ultimate Oscillator), and the bar-pattern blocks (key reversal, volume climax, wide-range
    bar) trigger exactly where their sentences say."""
    import pandas as pd
    E = engine()
    P = E.ctx.daily
    i = 0
    c, h, l, v = (np.asarray(x, float)[i] for x in (P.c, P.h, P.l, P.v))
    C, H, L, V = (pd.Series(x) for x in (c, h, l, v))
    sh = lambda a: np.r_[np.nan, a[:-1]]
    # Stochastic RSI %K
    d = C.diff()
    up = d.clip(lower=0).ewm(alpha=1 / 14, adjust=False, min_periods=14).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / 14, adjust=False, min_periods=14).mean()
    rsi = 100.0 - 100.0 / (1.0 + up / dn)
    st = 100.0 * (rsi - rsi.rolling(14).min()) / (rsi.rolling(14).max() - rsi.rolling(14).min())
    rk = st.rolling(3).mean().to_numpy()
    bk = BE._stochrsi_k(P.c)[i]
    k = np.isfinite(rk)
    assert k.sum() > 1000 and np.allclose(bk[k], rk[k])
    tr, sd, _r, _h = BE.r_stochrsi(E.ctx, lvl=20, trend="any", mode="up")
    want = BE.ca_clean(P, 32)[i] & np.isfinite(rk) & np.isfinite(sh(rk)) & (rk > 20) & (sh(rk) <= 20)
    assert np.asarray(tr)[i].sum() > 3 and (np.asarray(tr)[i] == want).all()
    # TSI(25, 13)
    ee = lambda s, n: s.ewm(span=n, adjust=False, min_periods=n).mean()
    rt = (100.0 * ee(ee(d, 25), 13) / ee(ee(d.abs(), 25), 13)).to_numpy()
    bt = BE._tsi(P.c)[i]
    k = np.isfinite(rt)
    assert k.sum() > 1000 and np.allclose(bt[k], rt[k])
    # KAMA(10, 2, 30), plain loop
    n = 10
    ref = np.full(len(c), np.nan)
    prev = None
    for t in range(n, len(c)):
        win = c[t - n:t + 1]
        if not np.isfinite(win).all():
            continue
        vol = np.abs(np.diff(win)).sum()
        er = abs(c[t] - c[t - n]) / vol if vol > 0 else 0.0
        sc = (er * (2 / 3 - 2 / 31) + 2 / 31) ** 2
        if prev is None:
            prev = c[t - 1]
        prev = prev + sc * (c[t] - prev)
        ref[t] = prev
    bkm = BE._kama(P.c, 10)[i]
    k = np.isfinite(ref)
    assert k.sum() > 1000 and (np.isfinite(bkm) == k).all() and np.allclose(bkm[k], ref[k])
    tr, sd, _r, _h = BE.r_kama(E.ctx, n=10, trend="any", mode="down")
    dd = c - ref
    want = BE.ca_clean(P, 12)[i] & np.isfinite(dd) & np.isfinite(sh(dd)) & (dd < 0) & (sh(dd) >= 0)
    assert np.asarray(tr)[i].sum() > 3 and (np.asarray(tr)[i] == want).all() and (np.asarray(sd)[i][want] == -1).all()
    # Awesome Oscillator
    mp = (H + L) / 2.0
    ao = (mp.rolling(5).mean() - mp.rolling(34).mean()).to_numpy()
    a1, a2, a3 = sh(ao), sh(sh(ao)), sh(sh(sh(ao)))
    ok = BE.ca_clean(P, 38)[i] & np.isfinite(ao) & np.isfinite(a3)
    tr, sd, _r, _h = BE.r_awesome(E.ctx, kind="zero", trend="any", mode="up")
    assert np.asarray(tr)[i].sum() > 3 and (np.asarray(tr)[i] == (ok & (ao > 0) & (a1 <= 0))).all()
    tr, sd, _r, _h = BE.r_awesome(E.ctx, kind="saucer", trend="any", mode="down")
    want = ok & (ao < 0) & (ao < a1) & (a1 > a2) & (a2 > a3)
    assert np.asarray(tr)[i].sum() > 3 and (np.asarray(tr)[i] == want).all()
    # Ultimate Oscillator
    pc = C.shift(1)
    tl, th = pd.concat([L, pc], axis=1).min(axis=1, skipna=False), pd.concat([H, pc], axis=1).max(axis=1, skipna=False)
    bp, trr = C - tl, th - tl
    a = [bp.rolling(m).sum() / trr.rolling(m).sum() for m in (7, 14, 28)]
    uo = (100.0 * (4 * a[0] + 2 * a[1] + a[2]) / 7.0).to_numpy()
    tr, sd, _r, _h = BE.r_uo(E.ctx, lvl=35, trend="any", mode="up")
    want = BE.ca_clean(P, 30)[i] & np.isfinite(uo) & np.isfinite(sh(uo)) & (uo > 35) & (sh(uo) <= 35)
    assert np.asarray(tr)[i].sum() > 3 and (np.asarray(tr)[i] == want).all()
    # key reversal, volume climax, wide-range bar: checked bar by bar on every stock
    hh, ll, cc, vv = (np.asarray(x, float) for x in (P.h, P.l, P.c, P.v))
    for fn, kw in ((BE.r_keyrev, dict(n=5, conf="high", mode="up")), (BE.r_keyrev, dict(n=10, conf="close", mode="down")),
                   (BE.r_climax, dict(n=50, pos=0.5, mode="up")), (BE.r_climax, dict(n=50, pos=0.5, mode="down")),
                   (BE.r_wide_range, dict(n=7, trend="any", mode="up")),
                   (BE.r_wide_range, dict(n=7, trend="any", mode="down"))):
        tr = np.asarray(fn(E.ctx, **kw)[0])
        ss, ts = np.nonzero(tr)
        assert len(ts) > 5, (fn.__name__, kw, len(ts))
        n = kw["n"]
        for s, t in list(zip(ss.tolist(), ts.tolist()))[:40]:
            if fn is BE.r_keyrev and kw["mode"] == "up":
                assert ll[s, t] < ll[s, t - n:t].min() and cc[s, t] > hh[s, t - 1]
            elif fn is BE.r_keyrev:
                assert hh[s, t] > hh[s, t - n:t].max() and cc[s, t] < cc[s, t - 1]
            elif fn is BE.r_climax:
                assert vv[s, t] > vv[s, t - n:t].max()
                pos = (cc[s, t] - ll[s, t]) / (hh[s, t] - ll[s, t])
                assert (cc[s, t] < cc[s, t - 1] and pos >= 0.5) if kw["mode"] == "up" else \
                    (cc[s, t] > cc[s, t - 1] and 1 - pos >= 0.5)
            else:
                rg = hh[s, t] - ll[s, t]
                assert rg > (hh[s, t - n:t] - ll[s, t - n:t]).max()
                pos = (cc[s, t] - ll[s, t]) / rg
                assert (pos >= 0.75 and cc[s, t] > hh[s, t - 1]) if kw["mode"] == "up" else \
                    (pos <= 0.25 and cc[s, t] < ll[s, t - 1])
    # the index blocks read NIFTY 50's closes
    nc = np.asarray(P.nifty["c"], float)
    kn = BE._stochrsi_k(nc[None, :])[0]
    tr, sd, _r, _h = BE.r_idx_stochrsi(E.ctx, lvl=30, trend="any", mode="down")
    want = np.isfinite(kn) & np.isfinite(sh(kn)) & (kn < 70) & (sh(kn) >= 70)
    assert np.asarray(tr)[0].sum() > 3 and (np.asarray(tr)[0] == want).all()


def test_bg31_trend_filter_lookback_is_corporate_action_clean():
    """A bg31 block with a trend filter never trades on a session whose trend window holds a corporate-action
    exclusion day."""
    E = engine()
    P = E.ctx.daily
    saved = P.excl
    try:
        for fn, kw, back in ((BE.r_kama, dict(n=10, trend="sma200", mode="up"), 150),
                             (BE.r_stochrsi, dict(lvl=30, trend="sma200", mode="up"), 150),
                             (BE.r_uo, dict(lvl=35, trend="sma200", mode="up"), 150),
                             (BE.r_awesome, dict(kind="zero", trend="sma50", mode="up"), 45),
                             (BE.r_wide_range, dict(n=7, trend="sma50", mode="up"), 40)):
            P.excl = saved
            tr = np.asarray(fn(E.ctx, **kw)[0])
            ss, ts = np.nonzero(tr)
            k = [j for j in range(len(ts)) if ts[j] > back + 5]
            assert k, fn.__name__
            s, t = int(ss[k[len(k) // 2]]), int(ts[k[len(k) // 2]])
            ex = {kk: v for kk, v in (saved or {}).items()}
            ex[s] = np.array([int(P.cal[t - back])], np.int64)
            P.excl = ex
            assert not np.asarray(fn(E.ctx, **kw)[0])[s, t], fn.__name__
    finally:
        P.excl = saved


def test_bg31_signals_use_no_future_data():
    """Look-ahead: for every bg31 block (daily stock, NIFTY 50, BANK NIFTY) the signal at session t on data CUT at t
    (ServerSource upto = t's date) equals the signal at t on the full data."""
    E = engine()
    full, days = {}, set()
    for b in _BG31_ALL:
        for p in b.combos():
            tr, sd, _r, _h = BE.block_fn(b.fn)(E.ctx, **dict(p))
            full[(b.name, p)] = (np.asarray(tr), np.asarray(sd))
        tr = np.asarray(np.any([full[(b.name, p)][0] for p in b.combos()], axis=0))
        hit = sorted({int(t) for t in np.nonzero(tr)[1].tolist() if 200 < t < len(E.dcal) - 1})
        assert hit, b.name
        days.add(hit[len(hit) // 2])
    days = sorted(days)[:6] + [int(len(E.dcal) // 2)]
    syms = E.ctx.daily.syms
    checked = 0
    for t in days:
        D = int(E.dcal[t])
        ctx = BE.Engine(SP.ServerSource(syn_root(), upto=D)).ctx
        assert int(ctx.daily.cal[-1]) == D
        ix = [ctx.daily.syms.index(x) for x in syms]
        for (name, p), (tr, sd) in full.items():
            b = G.BLOCK[name]
            t2, s2, _r, _h = BE.block_fn(b.fn)(ctx, **dict(p))
            t2, s2 = np.asarray(t2)[:, -1], np.asarray(s2)[:, -1]
            if b.grid == "daily":
                t2, s2 = t2[ix], s2[ix]
            assert (t2 == tr[:, t]).all() and (s2[t2] == sd[:, t][t2]).all(), (name, p, D)
            checked += int(t2.any())
    assert checked >= 20, checked


def test_bg31_rules_are_live_supported():
    """bld_promoted accepts every bg31 sentence, and the live path decides as the engine: next-open plans on data cut
    at D (swing, futures stock, intraday next morning, NIFTY / BANKNIFTY index futures, the BANKNIFTY agent) = the
    engine's D+1 entries; options live_step at D = the engine's D+1 entry."""
    from stratlab import builder_live as BL
    from agents import builder_promoted as BP
    cs = [c for a in G.AGENTS for c in G.cell_grammar(a, "RISING", "bg31") if c.version == "bg31"]
    assert len(cs) == sum(_BG31_WANT.values())
    assert all(BP.supported(c)[0] for c in cs), next(BP.supported(c) for c in cs if not BP.supported(c)[0])
    assert all(BP.is_idx_daily(c) for c in cs if c.grid == "idx_daily" and c.product == "fut")
    assert all(BP.is_option(c) for c in cs if c.product == "opt")
    assert all(BP.is_swing(c) for c in cs if c.agent in ("swing", "futures") and c.instrument == "STOCKS")
    assert all(BP.is_minute_rule(c) for c in cs if c.agent == "intraday")
    assert all(c.entry in BL.LIVE_ENTRIES for c in cs if c.grid == "prev_eod")
    E = engine()

    def pick(agent, block, inst=None, ex=None, prod=None):
        return next(c for c in cs if c.agent == agent and c.block == block and (inst is None or c.instrument == inst)
                    and (ex is None or c.exit == ex) and (prod is None or c.product == prod))

    nxt = [pick("swing", "kama_up", ex=("hold", 5)), pick("futures", "keyrev_down"), pick("futures", "wide_range_up"),
           pick("intraday", "uo_down"), pick("intraday", "awesome_up"), pick("swing", "tsi_down", ex=("hold", 5)),
           pick("futures", "idx_tsi_up", "NIFTY", ("hold", 2), "fut"),
           pick("futures", "idx_kama_down", "BANKNIFTY", ("hold", 2), "fut"),
           pick(G.AGENT_BN, "bn_idx_stochrsi_up", ex=("hold", 2), prod="fut")]
    n, hit = 0, set()
    for c in nxt:
        ts = sorted({int(t) for t in E.signals(c)["t"].tolist()})
        if c.grid == "prev_eod":          # signals() answers on the execution (minute) grid: t = the ENTRY session
            dl = E.dcal.tolist()
            days = [dl.index(int(E.mcal[t])) - 1 for t in ts if int(E.mcal[t]) in dl]
        else:
            days = ts
        days = [t for t in days if 250 < t < len(E.dcal) - 2]
        assert days, (c.agent, c.block)
        for t in days[len(days) // 2:][:2]:
            D, D1 = int(E.dcal[t]), int(E.dcal[t + 1])
            ED = BE.Engine(SP.ServerSource(syn_root(), upto=D))
            names = ED.frozen_names(c)
            held = {x[1] for x in BE.run_jobs(ED, [BE.Job("k", c, None, 0, D, False, names=names and tuple(names))]
                                              )["k"]["trades"] if x[-1] == "window_end"}
            pend = BL.pending_next_open(ED, c, held, names, next_day=D1)
            EN = BE.Engine(SP.ServerSource(syn_root(), upto=D1))
            got = [(x[1], int(x[3])) for x in BE.run_jobs(EN, [BE.Job("k", c, None, 0, D1, False,
                                                                      names=names and tuple(names))])["k"]["trades"]
                   if int(x[2]) == D1]
            if c.grid == "prev_eod":
                M = EN.ctx.minute
                tm = EN.mcal.tolist().index(D1)
                pend = [(s, sd, r) for s, sd, r in pend if np.isfinite(M.f[c.entry][M.six[s], tm])][:BE.MAX_PER_DAY]
            assert sorted(got) == sorted((p[0], p[1]) for p in pend), (c.agent, c.block, D, pend, got)
            n += bool(got)
            if got:
                hit.add((c.agent, c.grid))
    assert n >= 10 and {("intraday", "prev_eod"), ("swing", "daily"), ("futures", "daily"), ("futures", "idx_daily")} <= hit, (n, hit)
    lo = int(E.dcal[250])
    seen = 0
    for blk in ("idx_kama_down", "idx_stochrsi_up", "bn_idx_tsi_up"):
        agent = G.AGENT_BN if blk.startswith("bn_") else "options"
        c = next(x for x in cs if x.agent == agent and x.block == blk and x.product == "opt"
                 and x.structure.startswith("long_atm") and x.exit[0] == "opt_hold")
        days = sorted({int(t) for t in E.signals(c)["t"].tolist() if 260 < int(t) < len(E.dcal) - 4})
        for t in days[:2]:
            D, D1, D2 = (int(E.dcal[t + i]) for i in range(3))
            ls = BO.live_step(BE.Engine(SP.ServerSource(syn_root(), upto=D)), c, "k", lo, D1)
            fl = BE.run_jobs(BE.Engine(SP.ServerSource(syn_root(), upto=D2)),
                             [BE.Job("k", c, None, lo, D2, False)])["k"]["trades"]
            ent = [x for x in fl if int(x[2]) == D1]
            if ls["entry"]:
                seen += bool(ent)
            else:
                assert not ent, (c.block, D1, ent)
    assert seen >= 1, seen


def test_rule_v34_pinned_and_v33_unchanged():
    """builder/v34 changes ONLY the grammar (bg31 = bg30 + the Stochastic RSI / Awesome / TSI / Ultimate / KAMA / key-reversal / climax /
    wide-range and index Stochastic RSI / TSI / KAMA sentences): every other section is builder/v33's word for word."""
    r = B.load_rule(B.RULE_FILE_V34)
    assert r["_sha256"] == B.RULE_SHA256_V34 == hashlib.sha256((HERE / "builder_rule_v34.json").read_bytes()).hexdigest()
    assert r["version"] == "builder/v34" and r["supersedes"]["sha256"] == B.RULE_SHA256_V33 and r["written"] == "2026-12-24"
    assert B.RULES[-1] == ("builder/v34", B.RULE_FILE_V34, B.RULE_SHA256_V34) and B.CURRENT_RULE_SHA256 == B.RULE_SHA256_V34
    assert r["grammar"]["version"] == "bg31" == G.GRAMMAR_VERSION and r["grammar"]["sha256"] == G.grammar_sha256("bg31")
    r32 = B.load_rule(B.RULE_FILE_V33)
    assert r32["grammar"]["sha256"] == G.grammar_sha256("bg30"), "bg30 unchanged"
    assert {k: v for k, v in r["grammar"].items() if k not in ("version", "sha256", "classic_indicators_4")} == \
        {k: v for k, v in r32["grammar"].items() if k not in ("version", "sha256")}
    for k in set(r) | set(r32):
        if k not in ("version", "written", "supersedes", "grammar", "grammar_note_v34", "_sha256"):
            assert r.get(k) == r32.get(k), k
    assert r["batch"]["size"] == 480 == len(G.agents_of("bg31")) * 4 * r["batch"]["per_cell"]
    assert set(EV.planted_candidates(r)) == set(G.AGENTS)
    assert "55488 new keys, 400380 sentences" in r["grammar"]["classic_indicators_4"]


def test_rule_v30_pinned_non_trading_days_test_all_day():
    """builder/v30 (owner's request 19 Dec 2026: two days without a market, use them for testing) changes ONLY the
    schedule's window: a non-trading day has no window (hourly start at :10), trading days keep 17:30 - 06:45 and the
    market-hours guard, evaluations end by the next TRADING day's 08:30; everything else is builder/v29's."""
    from datetime import datetime
    import asyncio
    import platform_scheduler as PS
    r = B.load_rule(B.RULE_FILE_V30)
    assert r["_sha256"] == B.RULE_SHA256_V30 == hashlib.sha256((HERE / "builder_rule_v30.json").read_bytes()).hexdigest()
    assert r["version"] == "builder/v30" and r["supersedes"]["sha256"] == B.RULE_SHA256_V29
    assert ("builder/v30", B.RULE_FILE_V30, B.RULE_SHA256_V30) in B.RULES     # pinned and valid (v31 is current)
    r29 = B.load_rule(B.RULE_FILE_V29)
    assert r["grammar"] == r29["grammar"] and r["grammar"]["version"] == "bg27"    # (bg28 from builder/v31)
    for k in set(r) | set(r29):
        if k not in ("version", "written", "supersedes", "schedule", "schedule_note_v30", "_sha256"):
            assert r.get(k) == r29.get(k), k
    for k in set(r["schedule"]) | set(r29["schedule"]):
        if k not in ("when", "night"):
            assert r["schedule"].get(k) == r29["schedule"].get(k), k
    night = r["schedule"]["night"]
    assert {k: v for k, v in night.items() if k not in ("non_trading_day", "eval_end")} == r29["schedule"]["night"]
    assert "not a trading day" in r["schedule"]["when"] and "every hour at :10" in r["schedule"]["when"]
    sat, sun, mon, fri = (datetime(2026, 12, 19, 10, 0), datetime(2026, 12, 20, 16, 0), datetime(2026, 12, 21, 10, 0),
                          datetime(2026, 12, 18, 10, 0))
    assert B.night_window_open(sat) and B.night_window_open(sun) and B.night_window_open(datetime(2026, 12, 20, 23, 0))
    assert not B.night_window_open(mon) and not B.night_window_open(fri)          # trading days keep their window
    assert not B.night_window_open(datetime(2026, 12, 21, 6, 45)) and B.night_window_open(datetime(2026, 12, 21, 6, 44))
    assert B.eval_end(sat) == datetime(2026, 12, 21, 8, 30) == B.eval_end(datetime(2026, 12, 19, 8, 0))
    assert B.eval_end(datetime(2026, 12, 18, 20, 0)) == datetime(2026, 12, 21, 8, 30)    # Fri night -> Monday 08:30
    assert B.eval_end(datetime(2026, 12, 17, 20, 0)) == datetime(2026, 12, 18, 8, 30)    # a weekday night: unchanged
    # the night loop runs on through a Saturday afternoon (v29 stopped: "night window closed")
    seen = []

    def one(**kw):
        seen.append(kw)
        return {"status": "complete", "batch": f"b{len(seen)}"}
    with patch.object(settings, "builder_enabled", True), patch.object(B, "weekly_job", one):
        n = B.nightly_job(now=datetime(2026, 12, 19, 14, 0), root=os.path.join(_TMP, "night_v30"), max_batches=3)["night"]
        assert n["batches"] == ["b1", "b2", "b3"] and "budget" in n["stopped"], n
        assert seen[0]["time_limit_s"] == int((datetime(2026, 12, 21, 8, 30) - datetime(2026, 12, 19, 14, 0)).total_seconds())
        n = B.nightly_job(now=mon, root=os.path.join(_TMP, "night_v30b"), max_batches=3)["night"]
        assert n["batches"] == [] and "night window closed" in n["stopped"]
    # scheduler: resume on a restart during a weekend day; hourly :10 start only on a non-trading day, never while busy
    assert PS.PlatformScheduler.builder_resume_due(sat) and not PS.PlatformScheduler.builder_resume_due(fri)
    ps = PS.PlatformScheduler()
    with patch.object(B, "nightly_job_locked", return_value={"night": {}}) as m:
        with patch.object(PS, "_now_ist", return_value=fri):
            asyncio.run(ps._builder_holiday())
        assert m.call_count == 0
        with patch.object(PS, "_now_ist", return_value=sat):
            ps._builder_busy = True
            asyncio.run(ps._builder_holiday())
            assert m.call_count == 0
            ps._builder_busy = False
            asyncio.run(ps._builder_holiday())
        assert m.call_count == 1
    src = (HERE / "platform_scheduler.py").read_text()
    assert 'self._builder_holiday, "cron", minute=10, id="builder_holiday"' in src


def test_rule_v29_pinned_schedule_only_failed_batch_is_skipped():
    """builder/v29 (owner's request 16 Dec 2026: skip a failed batch and continue testing) changes ONLY the schedule's
    stop condition; grammar bg27, gates, costs, DSR, night window ... are builder/v28's word for word."""
    r = B.load_rule(B.RULE_FILE_V29)
    assert r["_sha256"] == B.RULE_SHA256_V29 == hashlib.sha256((HERE / "builder_rule_v29.json").read_bytes()).hexdigest()
    assert r["version"] == "builder/v29" and r["supersedes"]["sha256"] == B.RULE_SHA256_V28
    assert ("builder/v29", B.RULE_FILE_V29, B.RULE_SHA256_V29) in B.RULES     # pinned and valid (v30 is current)
    r28 = B.load_rule(B.RULE_FILE_V28)
    assert r["grammar"] == r28["grammar"] and r["grammar"]["version"] == "bg27"    # (bg28 from builder/v31)
    for k in set(r) | set(r28):
        if k not in ("version", "written", "supersedes", "schedule", "schedule_note_v29", "_sha256"):
            assert r.get(k) == r28.get(k), k
    for k in set(r["schedule"]) | set(r28["schedule"]):
        if k not in ("when", "night"):
            assert r["schedule"].get(k) == r28["schedule"].get(k), k
    night, n28 = r["schedule"]["night"], r28["schedule"]["night"]
    assert {k: v for k, v in night.items() if k not in ("failed_batch", "max_failed_in_a_row")} == n28
    assert night["max_failed_in_a_row"] == B.MAX_NIGHT_FAILS == 3 and "failed" in r["schedule"]["when"]
    # the night loop: a `failed` batch is skipped (counted toward the budget), 3 in a row stop the run; any other
    # incomplete status still stops it at once
    from datetime import datetime
    root = os.path.join(_TMP, "night_v29")
    seq = iter(["complete", "failed", "complete", "failed", "failed", "failed", "complete"])
    seen = []

    def one(**kw):
        seen.append(kw)
        return {"status": next(seq), "batch": f"b{len(seen)}"}
    t = datetime(2026, 11, 17, 20, 0)
    with patch.object(settings, "builder_enabled", True), patch.object(B, "weekly_job", one):
        out = B.nightly_job(now=t, root=root, max_batches=12)
        n = out["night"]
        assert n["batches"] == ["b1", "b3"] and n["failed"] == ["b2", "b4", "b5", "b6"], n
        assert "3 failed batches in a row" in n["stopped"] and len(seen) == 6
        seq = iter(["failed", "complete", "complete"])
        seen.clear()
        n = B.nightly_job(now=t, root=root, max_batches=2)["night"]
        assert n["failed"] == ["b1"] and n["batches"] == ["b2"] and "budget" in n["stopped"]
        seq = iter(["failed", "error"])
        seen.clear()
        n = B.nightly_job(now=t, root=root, max_batches=12)["night"]
        assert n["failed"] == ["b1"] and n["batches"] == [] and n["stopped"] == "error"
    # end to end: the first batch's inputs are unusable and the live data changed -> recorded failed, and the same
    # run goes on to freeze and evaluate the next batch (v28 stopped here until the next night)
    root = os.path.join(_TMP, "night_v29_e2e")
    shutil.rmtree(root, ignore_errors=True)
    ends = iter(range(20261109, 20261200))
    calls = []
    ok = _fake_runner(calls)

    def runner(r, bid):
        if bid == FIRST:
            raise B.RunFailed("builder_run exit 1: NotFrozen: batch data snapshot changed since the freeze")
        return ok(r, bid)
    with patch.object(settings, "builder_enabled", True):
        out = B.nightly_job(now=t, root=root, runner=runner, snapshot_fn=lambda: {"source": "test", "end": next(ends)},
                            max_batches=2)
    st = B.Builder(root).state()
    assert out["night"]["failed"] == [FIRST] and out["night"]["batches"] == [SECOND], out["night"]
    assert st["results"][FIRST].get("failed") is True and SECOND in st["results"] and calls == [SECOND]


def test_rule_v28_pinned_schedule_only():
    """builder/v28 changes ONLY the schedule (17:30 -> 06:45 night window): grammar bg27, gates, costs, DSR ... are
    builder/v27's word for word."""
    r = B.load_rule(B.RULE_FILE_V28)
    assert r["_sha256"] == B.RULE_SHA256_V28 == hashlib.sha256((HERE / "builder_rule_v28.json").read_bytes()).hexdigest()
    assert r["version"] == "builder/v28" and r["supersedes"]["sha256"] == B.RULE_SHA256_V27
    assert ("builder/v28", B.RULE_FILE_V28, B.RULE_SHA256_V28) in B.RULES     # pinned and valid (v29 is current)
    r27 = B.load_rule(B.RULE_FILE_V27)
    assert r["grammar"] == r27["grammar"] and r["grammar"]["version"] == "bg27"    # (bg28 from builder/v31)
    for k in set(r) | set(r27):
        if k not in ("version", "written", "supersedes", "schedule", "schedule_note_v28", "_sha256"):
            assert r.get(k) == r27.get(k), k
    night = r["schedule"]["night"]
    assert night["no_new_batch_from"] == "06:45 IST" and night["no_new_batch_before"] == "17:30 IST"
    assert B.NIGHT_STOP_MIN_V28 == 6 * 60 + 45 and B.NIGHT_START_MIN_V28 == 17 * 60 + 30
    assert night["max_batches_default"] == 12 == settings.builder_night_batches
    assert "17:30" in r["schedule"]["when"] and "grammar_exhausted" in r["schedule"]["when"]
    assert r["schedule"]["data_gates"] == r27["schedule"]["data_gates"]
    # the scheduler starts the run at 17:30 and at 02:30; a start while a run is going is skipped
    import asyncio
    import platform_scheduler as PS
    ps = PS.PlatformScheduler()
    ps._builder_busy = True
    with patch.object(B, "nightly_job_locked", return_value={"night": {}}) as m:
        asyncio.run(ps._builder_nightly())
        assert m.call_count == 0
        ps._builder_busy = False
        asyncio.run(ps._builder_nightly())
        assert m.call_count == 1 and ps._builder_busy is False
    src = (HERE / "platform_scheduler.py").read_text()
    assert 'hour=17, minute=30, id="builder_evening"' in src and 'hour=2, minute=30, id="builder_nightly"' in src


def test_builder_resumes_after_a_restart_in_the_night_window():
    """Owner's request 18 Dec 2026: a deploy / restart inside the night window (17:30 .. 06:30 IST) schedules a
    one-shot builder run 3 minutes later (17 Dec: the 17:41 restart left it idle until 02:30); never in the day /
    market hours or too close to 06:45, never with BUILDER_RESUME_ON_START off or the builder off."""
    from datetime import datetime, timedelta
    from unittest.mock import MagicMock
    import platform_scheduler as PS
    from zoneinfo import ZoneInfo
    IST = ZoneInfo("Asia/Kolkata")
    due = PS.PlatformScheduler.builder_resume_due
    at = lambda h, m: datetime(2026, 12, 17, h, m, tzinfo=IST)            # noqa: E731
    for h, m, want in ((17, 29, False), (17, 30, True), (17, 41, True), (23, 56, True), (2, 0, True), (6, 29, True),
                       (6, 30, False), (6, 45, False), (9, 0, False), (12, 0, False), (15, 42, False)):
        assert due(at(h, m)) is want, (h, m)
    with patch.object(settings, "builder_resume_on_start", False):
        assert due(at(17, 41)) is False
    for now, on, want in ((at(17, 41), True, True), (at(12, 0), True, False), (at(17, 41), False, False)):
        with patch.object(settings, "builder_enabled", on), patch.object(PS, "_now_ist", return_value=now):
            ps = PS.PlatformScheduler()
            ps._sched = MagicMock()
            ps.start()
            calls = [c for c in ps._sched.add_job.call_args_list if c.kwargs.get("id") == "builder_resume"]
            assert bool(calls) is want, (now, on)
            if calls:
                c = calls[0]
                assert c.args[0] == ps._builder_nightly and c.args[1] == "date"
                assert c.kwargs["run_date"] == now + timedelta(minutes=3)
    # a resume while a cron start is running is skipped by _builder_busy (test_rule_v28_pinned_schedule_only)


def test_options_live_step_equals_the_engine_one_session_later():
    """Live support parity (agents/builder_promoted options path): what live_step decides for session D+1 on data cut
    at D - the entry's legs, the exit (expiry / hold / manage) or holding on - is exactly what the options engine does
    at D+1 once D+1's data exists, for every structure (buying, spreads, condor, strangle, credit spread, naked)."""
    E = engine()
    cache = {}

    def eng(d):
        if d not in cache:
            x = BE.Engine(SP.ServerSource(syn_root(), upto=d))
            x.cache_dir = E.cache_dir
            cache[d] = x
        return cache[d]
    lo = int(E.dcal[250])
    cands = {}
    for c in G.cell_grammar("options", "RISING", CUR_G):
        if c.instrument == "NIFTY" and c.block in ("fii_flow", "vrp_rich") and c.structure.endswith(":weekly"):
            cands.setdefault((c.structure, c.exit[0]), c)
    assert {k[0].split(":")[0] for k in cands} == {"long_atm", "long_otm", "debit_spread", "credit_spread", "short_otm",
                                                   "short_strangle", "iron_condor", "short_straddle", "iron_fly"}
    seen = {"entry": 0, "legs": 0, "exit": 0, "hold": 0}
    for (_st, _ex), c in sorted(cands.items()):
        sig_days = sorted({int(t) for t in E.signals(c)["t"].tolist() if 260 < int(t) < len(E.dcal) - 4})
        for t in sig_days[:2]:
            for k in (t, t + 1, t + 2):
                D, D1, D2, D3 = (int(E.dcal[k + i]) for i in range(4))
                ls = BO.live_step(eng(D), c, "k", lo, D1)
                full = BE.run_jobs(eng(D2), [BE.Job("k", c, None, lo, D2, False)])["k"]["trades"]
                if ls["held"]:
                    tr = [x for x in full if int(x[2]) == ls["held"]["entry_date"]]
                    assert tr, (c.structure, c.exit, D1, ls)
                    if ls["exit_today"]:
                        assert int(tr[0][6]) == D1 and tr[0][-1].startswith(ls["exit_today"]), (c.structure, ls, tr[0])
                        seen["exit"] += 1
                    else:
                        assert int(tr[0][6]) > D1, (c.structure, c.exit, D1, ls, tr[0])
                        seen["hold"] += 1
                elif ls["entry"]:
                    if not [x for x in full if int(x[2]) == D1]:
                        # the engine fills at D1's EOD close: a leg without a traded D1 row means no entry (live: no
                        # two-sided quote = no order); anything else is a parity failure
                        from stratlab import nsedata as N
                        rows = [N.option_eod("NIFTY", ls["entry"]["expiry"], k, typ, D1)
                                for typ, k, _sd in ls["entry"]["legs"]]
                        assert any(r is None or not r["contracts"] > 0 or not r["close"] > 0 for r in rows), \
                            (c.structure, c.exit, D1, ls)
                        continue
                    l2 = BO.live_step(eng(D2), c, "k", lo, D3)
                    if l2["held"] and l2["held"]["entry_date"] == D1:
                        assert l2["held"]["legs"] == ls["entry"]["legs"], (l2, ls)
                        seen["legs"] += 1
                    seen["entry"] += 1
                else:
                    assert not [x for x in full if int(x[2]) == D1], (c.structure, c.exit, D1, full[-1:])
    assert seen["entry"] >= 10 and seen["legs"] >= 5 and seen["exit"] >= 5 and seen["hold"] >= 5, seen

_BARS: dict = {}


def _day_bars(E, sym: str, d: int):
    if (sym, d) not in _BARS:
        _BARS[(sym, d)] = _day_bars_raw(E, sym, d)
    return _BARS[(sym, d)]


def _day_bars_raw(E, sym: str, d: int):
    for sd in E.src.minute_parts(sym):
        for i, dd in enumerate(sd.days.tolist()):
            if int(dd) == d:
                a, b = int(sd.starts[i]), int(sd.ends[i])
                return {"tt": sd.t[a:b].astype(int), "o": sd.o[a:b], "h": sd.h[a:b], "l": sd.l[a:b], "c": sd.c[a:b],
                        "v": sd.v[a:b]}
    return None


def test_live_minute_signal_equals_the_engine():
    """Live support parity (bld_promoted's all-day minute path): the engine's own block function on the live panel
    (the last HIST sessions of the engine's minute fields + today's column from the day's bars CUT at the entry
    minute) triggers exactly the engine's symbols, sides and order for that day, and today's entry field is the
    engine's entry price - for every minute block and entry time of the intraday / scalping agents."""
    from stratlab import builder_live as BL
    E = engine()
    M = E.ctx.minute
    seen = {}
    for agent in ("intraday", "scalping"):
        for mt in G.MARKET_TYPES:
            for c in G.cell_grammar(agent, mt, CUR_G):
                if c.grid == "minute" and c.entry in BL.LIVE_ENTRIES:
                    k = (c.block, c.entry)
                    if len(seen.setdefault(k, {})) < 2:
                        seen[k].setdefault(c.params, c)
    seen = {(b, p, e): c for (b, e), v in seen.items() for p, c in v.items()}
    assert {k[2] for k in seen} == set(BL.LIVE_ENTRIES), sorted({k[2] for k in seen})
    checked, days_with = 0, 0
    blocks_hit = set()
    for (_b, _p, _e), c in sorted(seen.items(), key=lambda kv: repr(kv[0])):
        names = E.frozen_names(c)
        sig = E.signals(c, mtype=None, names=names)
        ts = sorted({int(t) for t in sig["t"].tolist() if int(t) > BL.HIST + 1})
        for t in ts[:2] + ts[-1:]:
            d = int(E.mcal[t])
            want = [(E.names(c)[s], int(sd)) for s, tt, sd in zip(sig["s"].tolist(), sig["t"].tolist(),
                                                                  sig["side"].tolist()) if int(tt) == t]
            rows = BL.minute_rows(E, c, names)
            hist = BL.minute_history(E, rows, upto=t)
            cut = G.ENTRY_ALL[c.entry]
            today = {}
            for i in rows:
                b = _day_bars(E, M.syms[i], d)
                if b is not None:
                    today[M.syms[i]] = BL.today_fields(b, M.f["pc"][i, t], d, cut)
            got = BL.minute_signal(c, hist, today, d, names)
            assert [(x[0], x[1]) for x in got] == want, (c.block, c.params, c.entry, d, got, want)
            for sym, _sd, _rk in got:
                eng = M.f[c.entry][M.six[sym], t]
                if np.isfinite(eng):
                    assert abs(today[sym][c.entry] - eng) < 1e-9, (c.block, sym, d, today[sym][c.entry], eng)
            checked += 1
            days_with += bool(want)
            blocks_hit.add(c.block)
    assert checked >= 40 and days_with >= 30 and len(blocks_hit) >= 10, (checked, days_with, sorted(blocks_hit))


def test_live_minute_fields_never_read_bars_after_the_entry_minute():
    """today_fields: a field whose bars end at / after the cut is missing; bars after the cut change nothing."""
    from stratlab import builder_live as BL
    E = engine()
    M = E.ctx.minute
    sym = M.syms[M.stocks[0]]
    d = int(E.mcal[100])
    b = _day_bars(E, sym, d)
    f945 = BL.today_fields(b, 100.0, d, 585)
    late = {k: (v + 1000 if k != "tt" else v) for k, v in b.items()}
    k = np.asarray(b["tt"]) > 585
    mixed = {kk: np.where(k, late[kk], b[kk]) if kk != "tt" else b[kk] for kk in b}
    f945b = BL.today_fields(mixed, 100.0, d, 585)
    assert all((np.isnan(f945[x]) and np.isnan(f945b[x])) or f945[x] == f945b[x] for x in f945 if x != "nb")
    assert np.isfinite(f945["c0944"]) and np.isfinite(f945["o0945"]) and np.isfinite(f945["h0944"])
    assert np.isnan(f945["c1059"]) and np.isnan(f945["o1100"]) and np.isnan(f945["c1429"]) and np.isnan(f945["v_day"])
    assert f945["pc"] == 100.0


def test_live_next_open_entries_equal_the_engines_next_session_plan():
    """Live support parity for rules decided on the evening: what pending_next_open computes on data cut at D is
    exactly what the engine enters at D+1 once D+1's data exists - the intraday agent's prev_eod rules (every
    eligible name in order; the engine books the first MAX_PER_DAY with an entry price) and the futures agent's
    NIFTY / BANKNIFTY index-futures rules (idx_daily, one per day)."""
    from stratlab import builder_live as BL
    E = engine()
    picks = []
    for mt in G.MARKET_TYPES:
        for c in G.cell_grammar("intraday", mt, CUR_G):
            if c.grid == "prev_eod" and c.exit[0] == "time" and c.block in ("high52", "nr7_up", "rsi2_dip",
                                                                            "st_rev_losers", "ema_cross_up"):
                picks.append(c)
        for c in G.cell_grammar("futures", mt, CUR_G):
            if c.grid == "idx_daily" and c.exit[0] == "hold" and c.exit[1] in (2, 3):
                picks.append(c)
    by = {}
    for c in picks:
        by.setdefault((c.grid, c.block, c.instrument), c)
    checked = {"prev_eod": 0, "idx_daily": 0}
    for (grid, _b, _i), c in sorted(by.items()):
        days = sorted({int(t) for t in E.signals(c, mtype=None)["t"].tolist()})
        days = [t for t in days if 250 < t < len(E.dcal) - 2]
        for t in days[len(days) // 3::max(1, len(days) // 4)][:3]:
            D, D1 = int(E.dcal[t]), int(E.dcal[t + 1])
            ED = BE.Engine(SP.ServerSource(syn_root(), upto=D))
            names = ED.frozen_names(c)
            held = {x[1] for x in BE.run_jobs(ED, [BE.Job("k", c, None, 0, D, False, names=names and tuple(names))]
                                              )["k"]["trades"] if x[-1] == "window_end"}
            pend = BL.pending_next_open(ED, c, held, names, next_day=D1)
            EN = BE.Engine(SP.ServerSource(syn_root(), upto=D1))
            got = [(x[1], int(x[3])) for x in BE.run_jobs(EN, [BE.Job("k", c, None, 0, D1, False,
                                                                      names=names and tuple(names))])["k"]["trades"]
                   if int(x[2]) == D1]
            if grid == "prev_eod":
                M = EN.ctx.minute
                tm = EN.mcal.tolist().index(D1)
                live = [(s, sd) for s, sd, _r in pend if np.isfinite(M.f[c.entry][M.six[s], tm])][:BE.MAX_PER_DAY]
                assert sorted(got) == sorted(live), (c.block, D, pend, got)
            else:
                assert sorted(got) == sorted((p[0], p[1]) for p in pend), (c.block, c.instrument, D, pend, got)
            checked[grid] += bool(pend)
    assert checked["prev_eod"] >= 3 and checked["idx_daily"] >= 3, checked


def test_forward_run_writes_live_inputs_for_minute_next_morning_and_index_rules():
    """builder_forward.forward_trades (07:05): pending lists for next-open rules (daily, idx_daily, prev_eod; options
    excluded) and the minute history of the minute rules' universes ending on the last session of the data."""
    from stratlab import builder_live as BL
    root = Path(_TMP) / "fwd_live"
    shutil.rmtree(root, ignore_errors=True)
    pick = {}
    for mt in G.MARKET_TYPES:
        for c in G.cell_grammar("intraday", mt, CUR_G):
            if c.grid == "minute" and c.block == "surge" and c.universe == "NIFTY100":
                pick.setdefault("minute", c)
            if c.grid == "prev_eod" and c.block == "high52" and c.universe == "NIFTY100":
                pick.setdefault("prev_eod", c)
        for c in G.cell_grammar("futures", mt, CUR_G):
            if c.grid == "idx_daily":
                pick.setdefault("idx_daily", c)
    assert set(pick) == {"minute", "prev_eod", "idx_daily"}, set(pick)
    fw = BF.BuilderForward(root)
    fw.register([{"id": k, "batch": "0007", "cand": c.to_json(), "reference": {}, "fingerprint": k}
                 for k, c in pick.items()], 20260101)
    out = BF.forward_trades(str(root), syn_root(), 20261109, "synthetic")
    assert isinstance(out["pending"]["prev_eod"], list) and isinstance(out["pending"]["idx_daily"], list), out["pending"]
    assert "minute" not in out["pending"]
    h = out["minute_hist"]
    E = engine()
    assert h["cal"][-1] == int(E.mcal[-1]) and len(h["cal"]) == BL.HIST
    assert {"_NIFTY50_min", "_NIFTYBANK_min"} <= set(h["syms"]) and len(h["syms"]) >= 4
    assert set(h["fields"]) >= {"pc", "c1059", "nb", "vw0944"} and len(h["fields"]["pc"][0]) == BL.HIST
    import json
    json.loads(json.dumps(out))                                # the plan file is plain JSON (NaN allowed)


def test_options_live_step_turn_of_month_uses_the_next_session_date():
    """idx_tom reads the next session's date: on the last session of the data live_step decides it with the session it
    plans for, so a turn-of-the-month options rule enters live exactly when the engine does one session later."""
    E = engine()
    c = [x for m in G.MARKET_TYPES for x in G.cell_grammar("options", m, CUR_G)
         if x.block == "idx_tom" and x.instrument == "NIFTY" and x.structure == "long_atm:weekly"
         and x.exit[0] == "opt_hold"][0]
    lo = int(E.dcal[250])
    ts = [int(t) for t in E.signals(c)["t"].tolist() if 260 < int(t) < len(E.dcal) - 3]
    seen = 0
    for t in ts[:3]:
        D, D1, D2 = (int(E.dcal[t + i]) for i in range(3))
        ls = BO.live_step(BE.Engine(SP.ServerSource(syn_root(), upto=D)), c, "k", lo, D1)
        full = BE.run_jobs(BE.Engine(SP.ServerSource(syn_root(), upto=D2)), [BE.Job("k", c, None, lo, D2, False)])
        entered = [x for x in full["k"]["trades"] if int(x[2]) == D1]
        if ls["held"] is None and not ls["exit_today"]:
            assert bool(ls["entry"]) == bool(entered) or (ls["entry"] and not entered), (D, ls, entered)
            seen += bool(ls["entry"])
    assert seen >= 1, "a month end must produce a live entry"


def test_prune_evaluated_keeps_results_and_trades():
    """23 Dec 2026: an ingested batch's per-unit work files are deleted (disk cap); result, candidates and the
    validation / FINAL trade files (read by reference_series) stay; a batch not yet ingested is untouched."""
    import builder as B
    b = new_builder("prune")
    snap = {"source": "test", "end": 20261109}
    r1 = b.freeze(snap, per_cell=1)
    r2 = b.freeze(snap, per_cell=1)
    for bid in (r1["batch"], r2["batch"]):
        w = b.batch_dir(bid) / "work"
        (w / "trades").mkdir(parents=True)
        for n in B.PRUNE_WORK:
            (w / n.replace("*", "NIFTY")).write_text("x" * 1000)
        (w / "trades" / "val_c1.csv.gz").write_text("t")
    # mark r1 ingested by appending its result record the way ingest does (no evaluation needed here)
    b.registry.append("batch_result", {"batch": r1["batch"], "candidates": 0, "discovery_passers": [],
                                       "shuffle_passers": [], "validation_tested": 0, "validation_passers": [],
                                       "final_looks": 0, "final_confirmed": [], "proven": [], "n_disc": 0,
                                       "n_proof": 0, "n_used": b.state()["n_used"], "v": 1})
    out = b.prune_evaluated()
    w1, w2 = b.batch_dir(r1["batch"]) / "work", b.batch_dir(r2["batch"]) / "work"
    assert out["batches"] == 1 and out["freed_mb"] >= 0
    assert sorted(p.name for p in w1.iterdir()) == ["trades"]
    assert (w1 / "trades" / "val_c1.csv.gz").exists() and b.candidates_path(r1["batch"]).exists()
    assert len(list(w2.glob("*.json"))) == 6 and (w2 / "run.log").exists()
    assert b.prune_evaluated()["batches"] == 0              # idempotent


TESTS = [(n, f) for n, f in list(globals().items()) if n.startswith("test_") and callable(f)]


def main() -> int:
    bad = 0
    for n, f in TESTS:
        t0 = time.time()
        try:
            f()
            print(f"PASS  {n}  ({time.time() - t0:.1f}s)")
        except Exception as exc:
            bad += 1
            import traceback
            traceback.print_exc()
            print(f"FAIL  {n}: {type(exc).__name__}: {exc}")
    print(f"\n{len(TESTS) - bad}/{len(TESTS)} passed")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
