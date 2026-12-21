"""
stratlab/tests_regular_batch4.py - tests for stratlab/regular_batch4.py (expiry-day option selling, the sixth "regular"
study): no look-ahead in any plan (every bar from the entry minute on replaced by noise), the VIX median filter reads
only closes before the day, the structures by hand, and the trial count. Synthetic data only. Run by test_pipeline.py
(section "STRATLAB: regular batch 4") or directly: python -m stratlab.tests_regular_batch4
"""
from __future__ import annotations

import random

import numpy as np

from . import regular_batch4 as B
from . import regular_opt_engine as E
from . import tests_regular_batch2 as T2


def t_plans_no_lookahead():
    r = random.Random(41)
    seen = set()
    for i in range(30):
        day = T2._opt_day(r, dte=0)
        day.prev_close = float(day.spot["o"][0]) * (1 + (0.001 if i % 2 else 0.01))
        for vx in (1, -1, 0):
            ctx = {"vix": vx}
            for name, fn in B.PLANS.items():
                base = fn(day, ctx)
                if base is None:
                    continue
                seen.add(name)
                pert = fn(T2._noise_from(day, base.entry, r), ctx)
                assert T2._plan_key(pert) == T2._plan_key(base), (name, T2._plan_key(base), T2._plan_key(pert))
    assert seen == set(B.PLANS), set(B.PLANS) - seen


def t_re1430_reads_only_the_morning():
    r = random.Random(43)
    for _ in range(10):
        day = T2._opt_day(r, dte=0)
        a = B.s_str_re1430(day)
        b = B.s_str_re1430(T2._noise_from(day, E.mins("14:30"), r))
        if a is None:
            assert b is None
            continue
        assert (a.get("n_sub", 1) > 1) == (b.get("n_sub", 1) > 1)   # the re-entry decision is made before 14:30


def t_vix_side_causal():
    days = [f"2025-{1 + i // 28:02d}-{1 + i % 28:02d}" for i in range(300)]
    vix = {d: 10.0 + (i % 10) for i, d in enumerate(days)}
    vd = sorted(vix)
    day = days[250]
    base = B.vix_side(vd, vix, day)
    v2 = dict(vix)
    v2[day] = 99.0                                     # the day itself and later never count
    v2[days[260]] = 1.0
    assert B.vix_side(sorted(v2), v2, day) == base
    v2[days[249]] = 50.0
    assert B.vix_side(sorted(v2), v2, day) == 1
    v2[days[249]] = 0.5
    assert B.vix_side(sorted(v2), v2, day) == -1
    assert B.vix_side(vd, vix, days[50]) == 0           # < 100 closes of history


def t_structures_by_hand():
    r = random.Random(5)
    d = T2._opt_day(r)
    s = E.spot_at(d, B.T0)
    p = B.p_strg05(d)
    assert p.legs[0].strike >= s * 1.005 and p.legs[1].strike <= s * 0.995 and p.legs[0].stop == 0.5
    p = B.p_strg05(d, stop=None, comb=0.30)
    assert p.comb_stop == 0.30 and p.legs[0].stop is None
    p = B.p_ifly1(d)
    k0 = E.atm(d, B.T0)
    assert [(lg.strike, lg.typ, lg.side) for lg in p.legs[:2]] == [(k0, "CE", -1), (k0, "PE", -1)]
    assert p.legs[2].strike >= s * 1.01 and p.legs[3].strike <= s * 0.99 and p.sizing == "defined"
    p = B.p_prem10(d)
    assert p is None or (p.legs[0].strike > k0 and p.legs[1].strike < k0)
    d.prev_close = float(d.spot["o"][0]) * 1.01
    assert B.p_str_filtered(d, {"vix": 1}, "qgap") is None
    d.prev_close = float(d.spot["o"][0]) * 1.001
    assert B.p_str_filtered(d, {"vix": 0}, "qgap") is not None
    assert B.p_str_filtered(d, {"vix": -1}, 1) is None and B.p_str_filtered(d, {"vix": 1}, 1) is not None
    assert np.isfinite(s)


def t_trial_count():
    assert len(B.VARIANTS) == 16 and B.N_STUDY == 32 and B.N_LAB >= 210092


TESTS = [
    ("regular_batch4: expiry-day plans see nothing from their entry minute on (30 synthetic days)", t_plans_no_lookahead),
    ("regular_batch4: the 14:30 re-entry is decided from the morning only", t_re1430_reads_only_the_morning),
    ("regular_batch4: the VIX median filter reads only closes before the day", t_vix_side_causal),
    ("regular_batch4: strangle / iron fly / premium / gap and VIX filters by hand", t_structures_by_hand),
    ("regular_batch4: pre-registered trial count (32)", t_trial_count),
]


if __name__ == "__main__":
    bad = 0
    for name, f in TESTS:
        try:
            f()
            print("ok  ", name)
        except Exception as exc:            # pragma: no cover
            bad += 1
            import traceback
            print("FAIL", name, repr(exc)[:400])
            traceback.print_exc(limit=4)
    raise SystemExit(1 if bad else 0)
