"""
stratlab/tests_regular_batch2.py - tests for stratlab/regular_batch2.py (the fourth "regular" study): no look-ahead in
any rule (option plans with every bar from the entry minute on replaced by noise; index intraday entries with today's
bars from a cut minute on replaced by noise; swing signal matrices with every session after a cut replaced by noise;
the VIX brake with the day's and later VIX changed), pivot / Camarilla levels and the option structures by hand, and
the trial count. Synthetic data only (no scratch). Run by test_pipeline.py (section "STRATLAB: regular batch 2") or
directly: python -m stratlab.tests_regular_batch2
"""
from __future__ import annotations

import copy
import random

import numpy as np

from . import regular_batch2 as B
from . import regular_opt_engine as E
from . import regular_swing as RS


def _path(r, s0, n=E.NMIN, sig=0.0009):
    drift = r.choice([-1, 1]) * r.uniform(0, 0.0003)
    ret = np.array([r.gauss(drift if m % 120 < 60 else -drift, sig) for m in range(n)])
    c = s0 * np.exp(np.cumsum(ret))
    o = np.concatenate([[s0], c[:-1]])
    h = np.maximum(o, c) * (1 + np.abs(np.array([r.gauss(0, 0.0004) for _ in range(n)])))
    l = np.minimum(o, c) * (1 - np.abs(np.array([r.gauss(0, 0.0004) for _ in range(n)])))
    return {"o": o, "h": h, "l": l, "c": c}


def _opt_day(r, dte=0):
    prev = _path(r, 25_000.0)
    spot = _path(r, float(prev["c"][-1]))
    lo, hi = int(min(spot["l"]) * 0.97 // 50 * 50), int(max(spot["h"]) * 1.03 // 50 * 50) + 50
    chain = {}
    for k in range(lo, hi, 50):
        for typ in ("CE", "PE"):
            mny = (spot["c"][0] - k) if typ == "CE" else (k - spot["c"][0])
            p0 = max(1.0, 60 + 0.5 * mny) if mny > -400 else 2.0
            p = p0 * np.exp(np.cumsum(np.array([r.gauss(0, 0.01) for _ in range(E.NMIN)])))
            o = np.concatenate([[p[0]], p[:-1]])
            h = np.maximum(o, p) * 1.01
            l = np.minimum(o, p) * 0.99
            chain[(k, typ)] = {"o": np.round(o, 2), "h": np.round(h, 2), "l": np.round(l, 2), "c": np.round(p, 2)}
    hist = [(f"2025-{1 + i // 28:02d}-{1 + i % 28:02d}", 1.0, 1.0, 1.0, 24_000.0 + 20 * i + r.gauss(0, 100))
            for i in range(60)]
    return E.Day(sym="NIFTY", day="2026-01-08", expiry="2026-01-08" if dte == 0 else "2026-01-13", dte=dte,
                 spot=spot, chain=chain, prev_close=float(prev["c"][-1]), hist=hist, prev_spot=prev)


def _noise_from(day, m0, r):
    """A copy of the day with every o / h / l / c value at minute >= m0 (index and every option) scaled by noise
    (the NaN pattern is kept: the rules may only test a bar's existence at the entry minute)."""
    d = copy.deepcopy(day)
    arrs = [d.spot] + list(d.chain.values())
    for a in arrs:
        f = np.exp(np.array([r.gauss(0, 0.05) for _ in range(E.NMIN - m0)]))
        for k in "ohlc":
            a[k][m0:] = a[k][m0:] * f
    return d


def _plan_key(p):
    if p is None:
        return None
    return (p.entry, p.exit, p.sizing, p.comb_stop, p.spot_band,
            tuple((lg.strike, lg.typ, lg.side, lg.ratio, lg.stop) for lg in p.legs))


def t_opt_plans_no_lookahead():
    r = random.Random(7)
    seen = set()
    for i in range(30):
        day = _opt_day(r, dte=0 if i % 2 else 3)
        for name, fn in B.PLANS.items():
            base = fn(day)
            if base is None:
                continue
            seen.add(name)
            pert = fn(_noise_from(day, base.entry, r))
            assert _plan_key(pert) == _plan_key(base), (name, _plan_key(base), _plan_key(pert))
    assert seen >= {"CS_ST", "CS_EMA", "BWB", "JADE", "STRADJ", "HEDGED", "PRS12", "CRS12", "IC_PREM", "IC_WIDE"}, seen


def t_opt_structures_by_hand():
    r = random.Random(3)
    day = _opt_day(r)
    s = E.spot_at(day, B.T0)
    k0 = E.atm(day, B.T0)
    p = B.p_bwb(day)
    assert [(lg.strike, lg.typ, lg.side, lg.ratio) for lg in p.legs] == \
        [(k0, "PE", 1, 1), (k0 - 100, "PE", -1, 2), (k0 - 300, "PE", 1, 1)]
    p = B.p_jade(day)
    kp = int(np.floor(s * 0.99 / 50) * 50)
    kc = int(np.ceil(s * 1.005 / 50) * 50)
    assert [(lg.strike, lg.typ, lg.side) for lg in p.legs] == [(kp, "PE", -1), (kc, "CE", -1), (kc + 100, "CE", 1)]
    p = B._spread(day, B.T0, 1)
    assert [(lg.strike, lg.typ, lg.side) for lg in p.legs] == [(k0, "PE", -1), (k0 - 200, "PE", 1)]
    assert p.sizing == "defined" and p.comb_stop == 1.0
    p = B._spread(day, B.T0, -1)
    assert [(lg.strike, lg.typ, lg.side) for lg in p.legs] == [(k0, "CE", -1), (k0 + 200, "CE", 1)]
    assert B._spread(day, B.T0, 0) is None
    p = B.p_hedged(day)
    assert len(p.legs) == 4 and p.legs[2].strike >= s * 1.02 and p.legs[3].strike <= s * 0.98
    assert p.legs[0].stop == 0.30 and p.legs[2].stop is None
    t = B.strat("STRADJ")(day)
    assert t is None or 1 <= t.get("n_sub", 1) <= 4


def t_vix_brake_causal():
    days = [f"2026-01-{d:02d}" for d in range(1, 21)]
    vix = {d: 12.0 for d in days}
    vd = sorted(vix)
    assert not B.vix_brake(vd, vix, "2026-01-12")
    v2 = dict(vix)
    v2["2026-01-12"] = 40.0                       # the day itself and later never count
    v2["2026-01-15"] = 40.0
    assert not B.vix_brake(sorted(v2), v2, "2026-01-12")
    v2["2026-01-11"] = 15.1                       # +25.8 % over 5 sessions before the day -> brake
    assert B.vix_brake(sorted(v2), v2, "2026-01-12")
    v2["2026-01-11"] = 14.9                       # +24.2 % -> no brake
    assert not B.vix_brake(sorted(v2), v2, "2026-01-12")
    assert not B.vix_brake(vd, vix, "2026-01-04")    # too little history


def t_levels_by_hand():
    lv = B.levels(110.0, 90.0, 100.0)
    assert abs(lv["P"] - 100.0) < 1e-9 and abs(lv["BC"] - 100.0) < 1e-9 and abs(lv["TC"] - 100.0) < 1e-9
    assert abs(lv["R1"] - 110.0) < 1e-9 and abs(lv["S1"] - 90.0) < 1e-9 and abs(lv["R2"] - 120.0) < 1e-9
    assert abs(lv["H3"] - 105.5) < 1e-9 and abs(lv["H4"] - 111.0) < 1e-9 and abs(lv["L4"] - 89.0) < 1e-9
    lv = B.levels(120.0, 100.0, 118.0)
    p = 338 / 3
    assert abs(lv["P"] - p) < 1e-9 and abs(lv["top"] - (2 * p - 110)) < 1e-9 and lv["bot"] == 110.0


def _idx_ctx(r, n=6):
    days = [_path(r, 25_000.0)]
    for _ in range(n - 1):
        days.append(_path(r, float(days[-1]["c"][-1]), sig=0.0012))
    return days


def t_idx_rules_no_lookahead():
    r = random.Random(11)
    hits = {v: 0 for v in B.IDX_RULES}
    for _rep in range(25):
        ds = _idx_ctx(r)
        a = ds[-1]
        lv = B.levels(*B.daily_hlc(ds[-2]))
        for wp in (0.1, 0.9):
            ctx = {"prevs": ds[-4:-1], "wpct": wp}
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
                    # an exit before the cut is decided by bars before it
                    assert [e for e in base if e[2] < t] == [e for e in pert if e[2] < t], (v, t)
    assert all(hits[v] > 0 for v in B.IDX_RULES if v != "CPR_BRK_N"), hits


def t_idx_trade_costs_and_fills():
    r = random.Random(5)
    a = _path(r, 25_000.0)
    tr = B.idx_day_trades("NIFTY", "2026-01-08", a, [(30, 1, 100, "time"), (120, -1, 300, "stop")])
    import costs
    lot = E.lot_size("NIFTY", __import__("datetime").date(2026, 1, 8))
    g = (a["o"][100] * (1 - B.FUT_SLIP) - a["o"][30] * (1 + B.FUT_SLIP)) * lot
    g += (a["o"][120] * (1 - B.FUT_SLIP) - a["o"][300] * (1 + B.FUT_SLIP)) * lot
    c = costs.round_trip_cost(a["o"][30] * (1 + B.FUT_SLIP) * lot, a["o"][100] * (1 - B.FUT_SLIP) * lot, "future")
    c += costs.round_trip_cost(a["o"][300] * (1 + B.FUT_SLIP) * lot, a["o"][120] * (1 - B.FUT_SLIP) * lot, "future")
    assert abs(tr["gross"] - round(g, 2)) < 0.02 and abs(tr["net"] - round(g - c, 2)) < 0.05 and tr["n_sub"] == 2
    a["o"][30] = np.nan                                # a missing entry bar: that trade is not taken
    assert B.idx_day_trades("NIFTY", "2026-01-08", a, [(30, 1, 100, "time")]) is None


def _panel(r, S=25, T=700):
    A_ = {k: np.full((S, T), np.nan) for k in "ohlcv"}
    for i in range(S):
        c = 100 * np.exp(np.cumsum(np.array([r.gauss(0.0006, 0.018) for _ in range(T)])))
        o = np.concatenate([[100.0], c[:-1]]) * np.exp(np.array([r.gauss(0, 0.004) for _ in range(T)]))
        A_["o"][i], A_["c"][i] = o, c
        A_["h"][i] = np.maximum(o, c) * (1 + np.abs(np.array([r.gauss(0, 0.008) for _ in range(T)])))
        A_["l"][i] = np.minimum(o, c) * (1 - np.abs(np.array([r.gauss(0, 0.008) for _ in range(T)])))
        A_["v"][i] = np.exp(np.array([r.gauss(10, 0.6) for _ in range(T)]))
    return A_


def t_swing_signals_no_lookahead():
    r = random.Random(13)
    A_ = _panel(r)
    for rule in ("MINERVINI", "VCP", "WEINSTEIN", "CRSI"):
        base = B.swing_signals(rule, A_)[0]
        for t in (300, 455, 610):
            P = {k: v.copy() for k, v in A_.items()}
            f = np.exp(np.array([[r.gauss(0, 0.05) for _ in range(P["c"].shape[1] - t - 1)]
                                 for _ in range(P["c"].shape[0])]))
            for k in "ohlcv":
                P[k][:, t + 1:] *= f
            pert = B.swing_signals(rule, P)[0]
            assert (base[:, :t + 1] == pert[:, :t + 1]).all(), (rule, t)
    cr = B.connors_rsi(A_["c"])
    ok = cr[~np.isnan(cr)]
    assert len(ok) and ok.min() >= 0 and ok.max() <= 100


def t_swing_walk_and_market_filter():
    r = random.Random(17)
    A_ = _panel(r, S=6, T=400)
    days = [f"2020-{1 + j // 28 % 12:02d}-{1 + j % 28:02d}" for j in range(400)]
    N = {k: np.nanmean(A_[k], axis=0) for k in "ohlcv"}
    for rule in B.SWING_RULES:
        for mkt in (False, True):
            ts = B.run_swing_rule(rule, days, [f"S{i}" for i in range(6)], A_, N, mkt)
            for t in ts:
                assert t["j0"] > RS.WARM and t["j1"] >= t["j0"]
    ok = B.market_ok(N, 400, True)
    assert not ok[0] or ok[0]      # shape only
    assert ok.shape == (400,)


def t_trial_count():
    assert len(B.OPT_VARIANTS) == 28 and len(B.IDX_RULES) == 9 and len(B.SWING_VARIANTS) == 11
    assert B.N_STUDY == 85 and B.N_LAB >= 176148


TESTS = [
    ("regular_batch2: option plans see nothing from their entry minute on (30 synthetic days)", t_opt_plans_no_lookahead),
    ("regular_batch2: option structures (BWB, jade lizard, credit spreads, hedged straddle) by hand", t_opt_structures_by_hand),
    ("regular_batch2: VIX brake reads only closes before the day (the app's vix_chg5 > 25 %)", t_vix_brake_causal),
    ("regular_batch2: CPR / floor pivot / Camarilla levels by hand", t_levels_by_hand),
    ("regular_batch2: index intraday entries before a cut are unchanged by later bars", t_idx_rules_no_lookahead),
    ("regular_batch2: index futures fills (+-0.01 %), costs and a missing entry bar", t_idx_trade_costs_and_fills),
    ("regular_batch2: swing signals on day t unchanged by later sessions", t_swing_signals_no_lookahead),
    ("regular_batch2: swing walks run, entries after warm-up", t_swing_walk_and_market_filter),
    ("regular_batch2: pre-registered trial count (85)", t_trial_count),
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
