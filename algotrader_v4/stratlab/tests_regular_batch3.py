"""
stratlab/tests_regular_batch3.py - tests for stratlab/regular_batch3.py (the fifth "regular" study): no look-ahead in
any rule (option plans with every bar from the entry minute on replaced by noise; index intraday entries / exits with
today's bars from a cut minute on replaced by noise; swing signal matrices with every session after a cut replaced by
noise), the option structures and signals by hand, Parabolic SAR / Stochastic sanity, and the trial count. Synthetic
data only (no scratch). Run by test_pipeline.py (section "STRATLAB: regular batch 3") or directly:
python -m stratlab.tests_regular_batch3
"""
from __future__ import annotations

import copy
import random

import numpy as np

from . import regular_batch3 as B
from . import regular_opt_engine as E
from . import regular_swing as RS
from . import tests_regular_batch2 as T2


def _day_with_gap(r, g, dte=0):
    day = T2._opt_day(r, dte=dte)
    day.prev_close = float(day.spot["o"][0]) / (1 + g)
    return day


def t_opt_plans_no_lookahead():
    r = random.Random(21)
    seen = set()
    for i in range(40):
        day = _day_with_gap(r, (0.006, -0.006, 0.0)[i % 3], dte=0 if i % 2 else 3)
        for name, fn in B.PLANS.items():
            base = fn(day)
            if base is None:
                continue
            seen.add(name)
            pert = fn(T2._noise_from(day, base.entry, r))
            assert T2._plan_key(pert) == T2._plan_key(base), (name, T2._plan_key(base), T2._plan_key(pert))
    assert seen >= {"GAP_CS", "GAPF_CS", "IC_WIDE", "IC_WIDE_T50", "STRG1330", "ORB_CS_1", "ORB_CS_5", "ORB_CS_15",
                    "PDHL_CS_1", "PDHL_CS_5", "PDHL_CS_15"}, seen


def t_opt_structures_by_hand():
    r = random.Random(4)
    up = _day_with_gap(r, 0.006)
    k0 = E.atm(up, B.T0)
    p = B.p_gap_cs(up)
    assert [(lg.strike, lg.typ, lg.side) for lg in p.legs] == [(k0, "PE", -1), (k0 - 200, "PE", 1)] and p.entry == B.T0
    p = B.p_gap_cs(up, fade=True)
    assert [(lg.strike, lg.typ, lg.side) for lg in p.legs] == [(k0, "CE", -1), (k0 + 200, "CE", 1)]
    flat = _day_with_gap(r, 0.001)
    assert B.p_gap_cs(flat) is None and B.p_gap_cs(flat, fade=True) is None
    p = B.p_ic_wide_t50(up)
    assert p.comb_target == 0.5 and len(p.legs) == 4 and p.sizing == "defined"
    p = B.p_strg1330(up)
    s = E.spot_at(up, B.LATE_T)
    assert p.entry == B.LATE_T and p.legs[0].strike >= s * 1.005 and p.legs[1].strike <= s * 0.995
    assert all(lg.stop == 0.5 and lg.side == -1 for lg in p.legs)
    # ORB: a 5-minute close above the 09:15-09:44 high after 09:45 -> bull put spread at that bar's end
    d = copy.deepcopy(up)
    hi = float(np.nanmax(d.spot["h"][:30]))
    for m in range(30, 375):
        d.spot["c"][m] = d.spot["o"][m] = d.spot["h"][m] = d.spot["l"][m] = hi - 5
    for m in range(40, 45):
        d.spot["c"][m] = d.spot["h"][m] = hi + 10
    assert B.orb_signal(d, 5) == (45, 1), B.orb_signal(d, 5)
    assert B.orb_signal(d, 1) == (41, 1), B.orb_signal(d, 1)       # the 1-minute bar 09:55 completes at 09:56
    assert B.orb_signal(d, 15) == (45, 1), B.orb_signal(d, 15)     # the 09:45-09:59 bar closes above at 10:00
    # quiet open: needs a narrow first half hour vs the previous 20 daily ranges
    d.hist = [("2025-01-01", 1.0, 25_500.0, 24_500.0, 25_000.0)] * 20
    for m in range(30):
        d.spot["h"][m], d.spot["l"][m] = 25_000.0 + 5, 25_000.0 - 5
    d.spot["c"][29] = 25_000.0
    assert B.quiet_open(d)
    d.hist = [("2025-01-01", 1.0, 25_010.0, 24_990.0, 25_000.0)] * 20
    assert not B.quiet_open(d)


def t_idx_rules_no_lookahead():
    r = random.Random(31)
    hits = {v: 0 for v in B.IDX_RULES}
    for _rep in range(25):
        ds = T2._idx_ctx(r, n=8)
        a = ds[-1]
        ph, pl, pc = B.B.daily_hlc(ds[-2])
        lv = B.B.levels(ph, pl, pc)
        for nr7 in (True, False):
            ctx = {"prevs": ds[-4:-1], "prev_h": ph, "prev_l": pl, "nr7": nr7}
            for v, fn in B.IDX_FNS.items():
                base = fn(a, lv, ctx)
                hits[v] += len(base)
                for t in (16, 40, 77, 130, 200, 290, 350):
                    b = copy.deepcopy(a)
                    f = np.exp(np.array([r.gauss(0, 0.01) for _ in range(E.NMIN - t)]))
                    for k in "ohlc":
                        b[k][t:] = b[k][t:] * f
                    pert = fn(b, lv, ctx)
                    want = [(e[0], e[1]) for e in base if e[0] < t]
                    got = [(e[0], e[1]) for e in pert if e[0] < t]
                    assert got == want, (v, t, want, got)
                    assert [e for e in base if e[2] < t] == [e for e in pert if e[2] < t], (v, t)
    assert all(hits[v] > 0 for v in B.IDX_RULES if v != "GAPFILL"), hits


def t_gapfill_by_hand():
    a = {k: np.full(E.NMIN, 25_100.0) for k in "ohlc"}
    lv = {"C": 25_000.0}
    ev = B.r_gapfill(a, lv, {})
    assert ev and ev[0][:2] == (B.T0, -1), ev                  # 0.4 % gap up -> short at 09:20
    a["c"][100] = 24_990.0                                     # a close through the previous close -> target
    ev = B.r_gapfill(a, lv, {})
    assert ev[0][2:] == (101, "target"), ev
    a2 = {k: np.full(E.NMIN, 25_600.0) for k in "ohlc"}       # 2.4 % gap: outside the band
    assert B.r_gapfill(a2, lv, {}) == []


def t_psar_stoch_sane():
    r = random.Random(2)
    x = np.cumsum([r.gauss(0, 1) for _ in range(300)]) + 100
    h, l = x + 0.5, x - 0.5
    t = B.psar(h, l)
    assert set(np.unique(t)) <= {-1.0, 1.0} and (t != np.roll(t, 1)).sum() > 3
    k, d = B.stoch(h, l, x)
    ok = k[~np.isnan(k)]
    assert len(ok) and ok.min() >= 0 and ok.max() <= 100 and np.isnan(d[:15]).all()
    up = np.linspace(100, 200, 100)                           # a steady rise: SAR stays long
    assert (B.psar(up + 0.1, up - 0.1)[5:] == 1).all()


def t_swing_signals_no_lookahead():
    r = random.Random(23)
    A_ = T2._panel(r, S=12, T=700)
    for rule in B.SWING_RULES:
        base = B.swing_signals(rule, A_)[0]
        assert np.nan_to_num(base, nan=0).astype(bool).any(), rule
        for t in (330, 470, 620):
            P = {k: v.copy() for k, v in A_.items()}
            f = np.exp(np.array([[r.gauss(0, 0.05) for _ in range(P["c"].shape[1] - t - 1)]
                                 for _ in range(P["c"].shape[0])]))
            for k in "ohlcv":
                P[k][:, t + 1:] *= f
            pert = B.swing_signals(rule, P)[0]
            assert (np.nan_to_num(base[:, :t + 1], nan=0) == np.nan_to_num(pert[:, :t + 1], nan=0)).all(), (rule, t)


def t_swing_walk_runs():
    r = random.Random(27)
    A_ = T2._panel(r, S=6, T=500)
    days = [f"2020-{1 + j // 28 % 12:02d}-{1 + j % 28:02d}" for j in range(500)]
    N = {k: np.nanmean(A_[k], axis=0) for k in "ohlcv"}
    n = 0
    for rule in B.SWING_RULES:
        for mkt in (False, True):
            ts = B.run_swing_rule(rule, days, [f"S{i}" for i in range(6)], A_, N, mkt)
            n += len(ts)
            for t in ts:
                assert t["j0"] > RS.WARM and t["j1"] >= t["j0"]
    assert n > 0


def t_trial_count():
    assert len(B.OPT_VARIANTS) == 22 and len(B.IDX_RULES) == 17 and len(B.SWING_VARIANTS) == 14
    assert B.N_STUDY == 92 and B.N_LAB >= 200085


TESTS = [
    ("regular_batch3: option plans see nothing from their entry minute on (40 synthetic days)", t_opt_plans_no_lookahead),
    ("regular_batch3: gap / ORB credit spreads, wide condor target, late strangle, quiet open by hand", t_opt_structures_by_hand),
    ("regular_batch3: index intraday entries / exits before a cut are unchanged by later bars", t_idx_rules_no_lookahead),
    ("regular_batch3: gap fill entry, target and gap band by hand", t_gapfill_by_hand),
    ("regular_batch3: Parabolic SAR and Stochastic sanity", t_psar_stoch_sane),
    ("regular_batch3: swing signals on day t unchanged by later sessions", t_swing_signals_no_lookahead),
    ("regular_batch3: swing walks run, entries after warm-up", t_swing_walk_runs),
    ("regular_batch3: pre-registered trial count (92)", t_trial_count),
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
