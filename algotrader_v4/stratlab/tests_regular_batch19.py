"""
stratlab/tests_regular_batch19.py - tests for stratlab/regular_batch19.py (option volume / open-interest rules): no
look-ahead in any rule (every price, volume and open interest from a cut minute on replaced by noise: round trips that
ended before the cut are unchanged and the trip open at the cut starts the same; the one-shot OI plans are unchanged by
noise from their entry minute), the VWAP, the straddle and rolling charts, the walker's fills, the leg / band rules, the
OI wall, the OI change and max pain by hand, the slippage stress, the OI validity rule, the part split, the add rule
on made-up trades and the trial count. Synthetic data only (no parquet). Run by test_pipeline.py (section "STRATLAB:
regular batch 19") or directly: python -m stratlab.tests_regular_batch19
"""
from __future__ import annotations

import json
import random

import numpy as np

from . import regular_batch19 as B
from . import regular_opt_engine as E
from . import tests_regular_batch2 as T2

N = E.NMIN
WALK = ("VWS_FIX", "VWS_ROLL", "VWB_FIX", "LEGMOM_BUY", "LEGMOM_SELL", "VWMR_CE", "VWMR_PE")
ONE_SHOT = {"OIWALL": B.p_oiwall, "OICHG": B.p_oichg, "MAXPAIN": B.p_maxpain}


# ------------------------------------------------------------------------------------------------------- made-up days
def _steps(*pts):
    """[(minute, value), ...] -> an array that takes each value from its minute on."""
    a = np.full(N, np.nan)
    for m, v in pts:
        a[m:] = v
    return a


def _leg(c, v=100.0, oi=None):
    c = np.asarray(c, float)
    a = {k: c.copy() for k in "ohlc"}
    a["v"] = np.full(N, float(v)) if np.isscalar(v) else np.asarray(v, float).copy()
    a["oi"] = np.full(N, np.nan) if oi is None else np.asarray(oi, float).copy()
    return a


def _day(chain, spot=25_010.0, dte=0, sym="NIFTY"):
    s = np.full(N, float(spot)) if np.isscalar(spot) else np.asarray(spot, float)
    return E.Day(sym=sym, day="2026-01-08", expiry="2026-01-08" if dte == 0 else "2026-01-13", dte=dte,
                 spot={k: s.copy() for k in "ohlc"}, chain=chain, prev_close=25_000.0, hist=[], prev_spot=None)


def _hole(a, m):
    for k in "ohlc":
        a[k][m] = np.nan
    a["v"][m], a["oi"][m] = 0.0, np.nan


def _tape_day(r, dte=0, holes=0.03):
    """tests_regular_batch2's random option day with volumes, an OI print every third minute and missing bars."""
    day = T2._opt_day(r, dte)
    for a in day.chain.values():
        a["v"] = np.array([r.randrange(0, 40) * 25.0 for _ in range(N)])
        oi, x = np.full(N, np.nan), r.randrange(200, 4000) * 75.0
        for m in range(0, N, 3):
            x = max(75.0, x + r.randrange(-20, 21) * 75.0)
            oi[m] = x
        a["oi"] = oi
        for m in range(N):
            if r.random() < holes:
                _hole(a, m)
    return day


def _noise19(day, m0, r):
    """A copy with every price, volume and open interest at minute >= m0 changed (the pattern of missing bars kept)."""
    d = T2._noise_from(day, m0, r)
    n = N - m0
    for a in d.chain.values():
        has = np.isfinite(a["c"][m0:])
        a["v"][m0:] = np.where(has, np.array([r.randrange(0, 40) * 25.0 for _ in range(n)]), 0.0)
        a["oi"][m0:] = np.where(np.isfinite(a["oi"][m0:]),
                                np.array([r.randrange(1, 4000) * 75.0 for _ in range(n)]), np.nan)
    return d


def _key(t):
    return (t["entry_m"], t["exit_m"], tuple(t["legs"]), t["qty"], t["net"], t["reason"])


def _trips(parts):
    return [(t["entry_m"], t["exit_m"], tuple(t["legs"])) for t in parts]


# ----------------------------------------------------------------------------------------------------- no look-ahead
def t_walk_rules_no_lookahead():
    r = random.Random(1901)
    trips = {k: 0 for k in WALK}
    for i in range(6):
        day = _tape_day(r, dte=i % 2)
        tp = B.Tape(day)
        base = {(k, lag): B.parts_of(k, day, tp, lag) for k in WALK for lag in (0, 1)}
        for x in (r.choice(B.MC) + 1, r.randrange(20, 120), r.randrange(120, 240), r.randrange(240, 356)):
            pert = _noise19(day, x, r)
            tq = B.Tape(pert)
            for (k, lag), b in base.items():
                p = B.parts_of(k, pert, tq, lag)
                done = [_key(t) for t in b if t["exit_m"] < x]
                assert [_key(t) for t in p if t["exit_m"] < x] == done, (k, lag, x)
                trips[k] += len(done)
                if len(b) > len(done) and b[len(done)]["entry_m"] <= x:      # the trip open at the cut
                    assert len(p) > len(done), (k, lag, x)
                    assert _trips(p)[len(done)][0] == b[len(done)]["entry_m"], (k, lag, x)
                    assert _trips(p)[len(done)][2] == tuple(b[len(done)]["legs"]), (k, lag, x)
    assert all(v >= 10 for v in trips.values()), trips                      # every rule really traded


def t_oi_plans_no_lookahead():
    r = random.Random(1902)
    seen = {k: 0 for k in ONE_SHOT}
    for i in range(12):
        day = _tape_day(r, dte=i % 2)
        tp = B.Tape(day)
        for name, fn in ONE_SHOT.items():
            for lag in (0, 1):
                base = fn(day, tp, lag)
                if base is None:
                    continue
                seen[name] += 1
                pert = _noise19(day, base.entry, r)
                assert T2._plan_key(fn(pert, B.Tape(pert), lag)) == T2._plan_key(base), (name, lag)
                assert base.entry == (B.T0 if name == "OIWALL" else B.T1) + lag and base.exit == B.TX
    assert all(v >= 4 for v in seen.values()), seen


def t_tape_reads_nothing_after_the_minute():
    r = random.Random(1903)
    day = _tape_day(r)
    k0 = E.atm(day, B.T0)
    tp = B.Tape(day)
    for x in (30, 150, 300):
        tq = B.Tape(_noise19(day, x, r))
        for a, b in ((tp.leg(k0, "CE"), tq.leg(k0, "CE")), (tp.straddle(k0), tq.straddle(k0)),
                     (tp.rolling(), tq.rolling())):
            for u, w in zip(a, b):
                assert np.array_equal(u[:x], w[:x], equal_nan=True)
        assert all(tp.oi_at(k0, t, x - 1) == tq.oi_at(k0, t, x - 1) for t in ("CE", "PE"))


# ------------------------------------------------------------------------------------------------------ VWAP, charts
def t_vwap_and_ffill_by_hand():
    nan = float("nan")
    assert np.array_equal(B.ffill(np.array([nan, 3.0, nan, nan, 5.0, nan])), np.array([nan, 3, 3, 3, 5, 5]),
                          equal_nan=True)
    v = B.vwap(np.array([10.0, 12.0, nan, 11.0, 20.0]), np.array([100.0, 300.0, 50.0, 0.0, 100.0]))
    assert np.allclose(v, [10.0, 11.5, 11.5, 11.5, (1000 + 3600 + 2000) / 500.0])
    v = B.vwap(np.array([10.0, 12.0]), np.array([0.0, 4.0]))                 # nothing traded yet -> no VWAP
    assert v[0] != v[0] and v[1] == 12.0


def t_leg_and_straddle_chart_by_hand():
    ce = {"o": _steps((0, 100)), "h": _steps((0, 104), (1, 110), (2, 102)), "l": _steps((0, 99), (1, 100), (2, 96)),
          "c": _steps((0, 100), (1, 108), (2, 96)), "v": _steps((0, 50), (1, 150), (2, 100)),
          "oi": np.full(N, np.nan)}
    pe = _leg(_steps((0, 90), (1, 80), (3, 70)), v=_steps((0, 200), (3, 400)))
    _hole(pe, 2)                                                    # no PE bar in minute 2: last close, no weight
    tp = B.Tape(_day({(25_000, "CE"): ce, (25_000, "PE"): pe}))
    c, typ, v, vw = tp.leg(25_000, "CE")
    assert list(c[:3]) == [100, 108, 96] and np.allclose(typ[:3], [101.0, 106.0, 98.0])
    assert np.allclose(vw[:3], [101.0, (101 * 50 + 106 * 150) / 200.0, (101 * 50 + 106 * 150 + 98 * 100) / 300.0])
    pc, ptyp, pv, pvw = tp.leg(25_000, "PE")
    assert list(pc[:4]) == [90, 80, 80, 70] and list(ptyp[:4]) == [90, 80, 80, 70] and list(pv[:4]) == [200, 200, 0, 400]
    assert np.allclose(pvw[:4], [90.0, 85.0, 85.0, (90 * 200 + 80 * 200 + 70 * 400) / 800.0])
    chart, svw = tp.straddle(25_000)
    assert list(chart[:4]) == [190, 188, 176, 166]                  # closes; minute 2 keeps the PE's last close
    num = [(101 + 90) * 250, (106 + 80) * 350, (98 + 80) * 100, (98 + 70) * 500]
    den = [250, 350, 100, 500]
    assert np.allclose(svw[:4], np.cumsum(num) / np.cumsum(den))
    assert tp.leg(24_000, "CE") is None and tp.straddle(24_000) is None


def t_rolling_chart_follows_the_atm_strike():
    spot = _steps((0, 25_010), (5, 25_060))                                  # ATM 25,000, then 25,050
    chain = {(25_000, "CE"): _leg(_steps((0, 100)), v=10), (25_000, "PE"): _leg(_steps((0, 90)), v=10),
             (25_050, "CE"): _leg(_steps((0, 80)), v=30), (25_050, "PE"): _leg(_steps((0, 115)), v=30)}
    chart, vw = B.Tape(_day(chain, spot=spot)).rolling()
    assert list(chart[:5]) == [190] * 5 and list(chart[5:8]) == [195] * 3
    assert np.allclose(vw[:5], 190.0) and np.isclose(vw[5], (190 * 20 * 5 + 195 * 60) / 160.0)
    assert np.isclose(vw[7], (190 * 100 + 195 * 180) / 280.0)


# --------------------------------------------------------------------------------------------------- walker and rules
def _vws_day():
    """The 25,000 straddle (CE = PE = half): 200, a dip to 190 inside a candle (minutes 16-18), 205 from 19, 198 from
    24 (below its VWAP at the 09:39 close), 210 from 34 (above it at the 09:49 close) to the end."""
    half = _steps((0, 100.0), (16, 95.0), (19, 102.5), (24, 99.0), (34, 105.0))
    return _day({(25_000, "CE"): _leg(half), (25_000, "PE"): _leg(half)})


def t_walker_fills_the_minute_after_a_5_minute_close():
    day = _vws_day()
    tp = B.Tape(day)
    chart, vw = tp.straddle(25_000)
    assert chart[14] == vw[14] == 200.0                                      # equal: no entry at 09:29
    assert chart[17] < vw[17] and chart[19] > vw[19]                         # the dip is over by the 09:34 close
    assert np.isclose(vw[24], 4993 / 25.0) and np.isclose(vw[34], 6985 / 35.0)
    legs = [(25_000, "CE", -1), (25_000, "PE", -1)]
    for roll in (False, True):                                               # a flat index: both charts are the same
        parts = B.r_vws(day, tp, roll=roll)
        assert _trips(parts) == [(25, 35, tuple(legs))], _trips(parts)
        t = parts[0]
        assert t["qty"] == 65 and t["reason"] == "time"
        assert np.isclose(t["gross"], (98.01 - 106.05) * 2 * 65) and t["net"] < t["gross"]
        stop = B.ROLL_STOP if roll else None
        ref = E.simulate(day, E.Plan(25, 35, [E.Leg(25_000, "CE", -1, stop=stop), E.Leg(25_000, "PE", -1, stop=stop)]))
        assert t["net"] == ref["net"]
    late = B.r_vws(day, tp, lag=1)
    assert _trips(late) == [(26, 36, tuple(legs))]
    longs = B.r_vws(day, tp, long=True)                                      # the mirror: above the VWAP at 09:34
    lg = tuple((25_000, t, 1) for t in ("CE", "PE"))
    assert _trips(longs) == [(20, 25, lg), (35, B.TX, lg)]
    assert _trips(B.r_vws(day, tp, lag=1, long=True)) == [(21, 26, lg), (36, B.TX, lg)]      # 15:15 is not delayed
    row = B.day_row("VWB_FIX", day, tp)
    assert row["n_sub"] == 2 and np.isclose(row["net"], sum(t["net"] for t in longs))
    assert B.day_row("VWS_FIX", _day({}), B.Tape(_day({}))) is None


def t_a_missing_entry_bar_asks_again_at_the_next_close():
    day = _vws_day()
    _hole(day.chain[(25_000, "CE")], 25)
    parts = B.r_vws(day, B.Tape(day))
    assert [(t["entry_m"], t["exit_m"]) for t in parts] == [(30, 35)]


def t_stopped_legs_free_the_rule():
    day = _vws_day()
    for typ in ("CE", "PE"):                                                 # both 50 % stops hit inside minute 27
        day.chain[(25_000, typ)]["h"][27] = 150.0
    tp = B.Tape(day)
    parts = B.r_vws(day, tp, roll=True)
    assert [(t["entry_m"], t["exit_m"], t["reason"]) for t in parts] == [(25, 27, "leg_stop"), (30, 35, "time")]
    assert np.isclose(parts[0]["gross"], (98.01 - (148.5 + 1.485)) * 2 * 65)
    assert [(t["entry_m"], t["exit_m"]) for t in B.r_vws(day, tp)] == [(25, 35)]          # VWS_FIX has no leg stop


def _legmom_day():
    ce = _steps((0, 100.0), (16, 110.0), (25, 85.0))
    pe = _steps((0, 100.0), (16, 90.0), (25, 115.0))
    return _day({(25_000, "CE"): _leg(ce), (25_000, "PE"): _leg(pe)})


def t_leg_momentum_buys_the_strong_leg_or_sells_the_weak_one():
    day = _legmom_day()
    tp = B.Tape(day)
    ce, pe = tp.leg(25_000, "CE"), tp.leg(25_000, "PE")
    assert [B.leg_state(ce, pe, m) for m in (14, 19, 24, 29)] == [0, 1, 1, -1]
    buy = B.r_legmom(day, tp)
    assert _trips(buy) == [(20, 30, ((25_000, "CE", 1),)), (30, B.TX, ((25_000, "PE", 1),))]   # reversed at one close
    sell = B.r_legmom(day, tp, sell=True)
    assert _trips(sell) == [(20, 30, ((25_000, "PE", -1),)), (30, B.TX, ((25_000, "CE", -1),))]
    assert buy[0]["qty"] == 65 * int(100_000 // (110.0 * 65))                 # Rs 1 L of premium
    assert sell[0]["qty"] == 65 * int(500_000 // (0.12 * 25_010 * 65))        # Rs 5 L margin, one short leg
    only_ce = _day({(25_000, "CE"): _leg(_steps((0, 100.0), (16, 110.0))), (25_000, "PE"): _leg(_steps((0, 100.0)))})
    assert B.r_legmom(only_ce, B.Tape(only_ce)) == []                         # the PE is not below its VWAP: no state


def t_vwap_band_rule_by_hand():
    ce = _steps((0, 100.0), (16, 99.5), (20, 98.0), (30, 100.3), (35, 101.0))
    day = _day({(25_000, "CE"): _leg(ce), (25_000, "PE"): _leg(_steps((0, 100.0)))})
    tp = B.Tape(day)
    c, _typ, _v, vw = tp.leg(25_000, "CE")
    assert 0.99 * vw[19] < c[19] < vw[19]                                    # under the VWAP but inside the band
    assert c[24] < 0.99 * vw[24] and vw[34] < c[34] < 1.01 * vw[34] and c[39] > 1.01 * vw[39]
    assert _trips(B.r_vwmr(day, tp, typ="CE")) == [(25, 40, ((25_000, "CE", 1),))]
    assert B.r_vwmr(day, tp, typ="PE") == []


# ------------------------------------------------------------------------------------------------------ open interest
def _oi(*pts):
    a = np.full(N, np.nan)
    for m, v in pts:
        a[m] = v
    return a


def _oi_chain(calls, puts, lo=24_500, hi=25_500):
    """Flat Rs 50 options on every strike; calls / puts: strike -> OI array (default: no print at all)."""
    return {(k, t): _leg(_steps((0, 50.0)), oi=(calls if t == "CE" else puts).get(k))
            for k in range(lo, hi + 50, 50) for t in ("CE", "PE")}


def t_oi_wall_by_hand():
    calls = {25_000: _oi((3, 9_000)), 25_050: _oi((3, 1_000)), 25_100: _oi((3, 3_000), (12, 5_000)),
             25_150: _oi((6, 5_000)), 25_200: _oi((3, 3_000), (15, 90_000))}        # 25,200's jump comes too late
    puts = {25_050: _oi((3, 9_999)), 25_000: _oi((3, 4_000)), 24_950: _oi((9, 7_000)), 24_900: _oi((0, 7_000)),
            24_850: _oi((3, 6_000), (20, 80_000))}
    day = _day(_oi_chain(calls, puts))
    tp = B.Tape(day)
    assert tp.oi_at(25_100, "CE", 11) == 3_000 and tp.oi_at(25_100, "CE", 14) == 5_000
    assert tp.oi_at(25_150, "CE", 5) != tp.oi_at(25_150, "CE", 5) and tp.oi_at(26_000, "CE", 14) != tp.oi_at(1, "CE", 1)
    assert B.walls(day, tp, B.T0) == (25_100, 24_950)             # ties go to the strike nearer the index (25,010)
    assert B.walls(day, tp, 21) == (25_200, 24_850)               # once those prints are known
    p = B.p_oiwall(day, tp)
    assert T2._plan_key(p) == (B.T0, B.TX, "sell", None, None,
                               ((25_100, "CE", -1, 1, 1.0), (24_950, "PE", -1, 1, 1.0)))
    none = _day(_oi_chain(calls, {}))
    assert B.walls(none, B.Tape(none), B.T0) is None and B.p_oiwall(none, B.Tape(none)) is None


def t_oi_change_by_hand():
    ks = range(24_750, 25_300, 50)                                            # the ATM 25,000 and 5 strikes each side

    def chain(dc, dp, late=0.0, skip=()):
        calls = {k: _oi((3, 10_000), (30, 10_000 + dc), (50, 10_000 + late)) for k in ks if k not in skip}
        puts = {k: _oi((0, 20_000), (40, 20_000 + dp), (50, 20_000 + late)) for k in ks if k not in skip}
        calls[25_300], puts[24_700] = _oi((3, 0), (30, 10 ** 9)), _oi((3, 0), (30, 10 ** 9))      # outside the window
        return _day(_oi_chain(calls, puts))

    day = chain(100, 300)
    tp = B.Tape(day)
    assert B.oi_side(day, tp, B.T1) == 1
    assert T2._plan_key(B.p_oichg(day, tp)) == (B.T1, B.TX, "defined", 1.0, None,
                                                ((25_000, "PE", -1, 1, None), (24_800, "PE", 1, 1, None)))
    day = chain(300, 100, late=10 ** 7)                                       # prints after 09:59 are not known
    assert B.oi_side(day, B.Tape(day), B.T1) == -1
    assert T2._plan_key(B.p_oichg(day, B.Tape(day)))[5] == ((25_000, "CE", -1, 1, None), (25_200, "CE", 1, 1, None))
    day = chain(200, 200)
    assert B.oi_side(day, B.Tape(day), B.T1) == 0 and B.p_oichg(day, B.Tape(day)) is None
    day = chain(100, 300, skip=tuple(ks)[:6])                                 # only 5 strikes with all four values
    assert B.oi_side(day, B.Tape(day), B.T1) == 0
    day = chain(100, 300, skip=tuple(ks)[:5])                                 # 6 are enough
    assert B.oi_side(day, B.Tape(day), B.T1) == 1
    first = {k: _oi((5, 10_000), (30, 99_000)) for k in ks}                   # first print after 09:19: no reference
    day = _day(_oi_chain(first, {k: _oi((0, 1), (30, 2)) for k in ks}))
    assert B.oi_side(day, B.Tape(day), B.T1) == 0


def _pain(ks, oc, op, x):
    return sum(c * max(x - k, 0) + p * max(k - x, 0) for k, c, p in zip(ks, oc, op))


def t_max_pain_by_hand():
    ks = list(range(24_500, 25_550, 50))                                      # 21 strikes

    def day_of(calls, puts, lo=24_500, hi=25_500):
        c = {k: _oi((3, calls.get(k, 0))) for k in range(lo, hi + 50, 50)}
        p = {k: _oi((6, puts.get(k, 0))) for k in range(lo, hi + 50, 50)}
        return _day(_oi_chain(c, p, lo, hi))

    day = day_of({25_200: 1_000}, {24_800: 1_000})                 # no pain anywhere from 24,800 to 25,200
    tp = B.Tape(day)
    assert B.max_pain(day, tp, B.T1) == 25_000 and B.p_maxpain(day, tp) is None      # nearest the index, too near
    day = day_of({24_600: 1_000}, {25_400: 3_000})
    tp = B.Tape(day)
    assert B.max_pain(day, tp, B.T1) == 25_400                                # the index is below it: bullish
    assert T2._plan_key(B.p_maxpain(day, tp))[5] == ((25_000, "PE", -1, 1, None), (24_800, "PE", 1, 1, None))
    day = day_of({24_600: 3_000}, {25_400: 1_000})
    tp = B.Tape(day)
    assert B.max_pain(day, tp, B.T1) == 24_600                                # above it: bearish
    assert T2._plan_key(B.p_maxpain(day, tp)) == (B.T1, B.TX, "defined", 1.0, None,
                                                  ((25_000, "CE", -1, 1, None), (25_200, "CE", 1, 1, None)))
    r = random.Random(1904)
    for _ in range(20):                                                       # against the definition, strike by strike
        oc, op = [r.randrange(0, 500) * 75 for _ in ks], [r.randrange(0, 500) * 75 for _ in ks]
        day = day_of(dict(zip(ks, oc)), dict(zip(ks, op)))
        best = min(ks, key=lambda x: (_pain(ks, oc, op, x), abs(x - 25_010), x))
        assert B.max_pain(day, B.Tape(day), B.T1) == best
    day = day_of({24_600: 3_000}, {25_400: 1_000}, lo=24_550)                  # 20 strikes: too few
    assert B.max_pain(day, B.Tape(day), B.T1) is None and B.p_maxpain(day, B.Tape(day)) is None
    late = day_of({24_600: 3_000}, {25_400: 1_000})
    for (k, t), a in late.chain.items():
        a["oi"][B.T1] = 10 ** 9 if k == 25_400 and t == "CE" else a["oi"][B.T1]      # printed in the entry minute
    assert B.max_pain(late, B.Tape(late), B.T1) == 24_600


def t_oi_validity_rule():
    def day_of(vals, sym="NIFTY"):
        return _day({(25_000, "CE"): _leg(_steps((0, 50.0)), oi=_oi(*enumerate(vals)))}, sym=sym)

    assert B.oi_ok(day_of([75 * i for i in range(1, 60)]))
    assert B.oi_ok(day_of([50 * i for i in range(1, 60)]))                     # 50-unit lots (2021-24)
    assert not B.oi_ok(day_of([75 * i + (i == 7) for i in range(1, 60)]))      # one value that is not whole lots
    assert not B.oi_ok(day_of([0, 0, 0] + [75 * i for i in range(1, 58)]))     # 5 % zeros
    assert B.oi_ok(day_of([0, 0] + [75 * i for i in range(1, 58)]))
    assert not B.oi_ok(day_of([])) and not B.oi_ok(_day({}))
    assert not B.oi_ok(day_of([15 * i for i in range(1, 60)]))
    assert B.oi_ok(day_of([15 * i for i in range(1, 60)], sym="BANKNIFTY"))


# ----------------------------------------------------------------------------------------- stress, parts, add rule, N
def t_doubled_haircut_only_changes_the_fills():
    day = _vws_day()
    tp = B.Tape(day)
    base = B.r_vws(day, tp)[0]
    orig = E.haircut
    with B.haircut_x(2.0):
        assert E.haircut(99.0) == 2 * 0.99 and E.haircut(1.0) == 0.10
        hard = B.r_vws(day, tp)[0]
    assert E.haircut is orig
    assert (hard["entry_m"], hard["exit_m"], hard["qty"], hard["reason"]) == (25, 35, base["qty"], "time")
    assert np.isclose(hard["gross"], (99 - 1.98 - 105 - 2.10) * 2 * 65) and hard["net"] < base["net"]
    try:
        with B.haircut_x(3.0):
            raise RuntimeError("x")
    except RuntimeError:
        pass
    assert E.haircut is orig


def t_parts_cover_every_expiry_once():
    for n_exp in (1, 5, 8, 9, 62, 267):
        exps = [f"e{i:03d}" for i in range(n_exp)]
        assert B._part(exps, None) == (None, exps)
        for n in (1, 3, 4, 8):
            got = []
            for i in range(n):
                skip, mine = B._part(exps, (i, n))
                assert skip == (exps[len(got) - 1] if got and mine else None) or not mine
                got += mine
            assert got == exps


def _rows(days, f):
    return [{"entry_date": d, "net": f(i), "gross": f(i), "cost": 0.0} for i, d in enumerate(days)]


def t_add_rule_on_made_up_trades():
    r = random.Random(1905)
    sess = [f"20{21 + i // 250:02d}-{1 + (i % 250) // 25:02d}-{1 + i % 25:02d}" for i in range(1000)]
    assert sess == sorted(set(sess))
    oi = sess[:400]
    cut, oi_cut = sess[int(1000 * B.P.DISCOVERY_FRAC)], oi[int(400 * B.P.DISCOVERY_FRAC)]      # the judge's own cuts
    win3 = lambda w: (lambda i: w if i % 3 else -400.0)                        # w = 300: PF 1.5, every year positive
    lose = lambda i: -100.0 if i % 2 else 80.0
    tr = {v: _rows(sess if era == "px" else oi, lose) for v, (_n, _k, era) in B.VARIANTS.items()}
    tr["VWS_FIX-all"] = _rows(sess, win3(300.0))
    tr["VWMR_CE-all"] = _rows(sess, win3(290.0))                               # the same bet, lower PF
    tr["OIWALL-all"] = _rows(oi, lambda i: 250.0 if i % 5 else -500.0)         # another bet, PF 2
    tr["MAXPAIN-all"] = _rows(oi, win3(280.0))                                 # VWS_FIX-all's bet on the OI sessions
    ref = {k: _rows(sess, lambda i: r.gauss(0, 100)) for k in B.references()}
    scale = lambda rows, f: [dict(t, net=f * t["net"]) for t in rows]
    tr2 = {v: scale(t, 0.9) for v, t in tr.items()}
    trl = {v: scale(t, 0.8) for v, t in tr.items()}
    rep = B.evaluate(sess, oi, tr, tr2, trl, ref)
    by = {x["id"]: x for x in rep["results"]}
    assert rep["n_trials"] == 350_973 and rep["sessions"] == 1000 and rep["oi_sessions"] == 400
    assert [v for v in B.VARIANTS if by[v]["passes"]] == ["VWS_FIX-all", "VWMR_CE-all", "OIWALL-all", "MAXPAIN-all"]
    assert by["OIWALL-all"]["sessions"] == 400 and by["OIWALL-all"]["final_from"] == oi_cut
    assert by["OIWALL-all"]["final"]["trades"] == sum(d >= oi_cut for d in oi) == 120
    assert by["VWS_FIX-all"]["final_from"] == cut and by["VWS_FIX-all"]["final"]["pf"] == 1.5
    assert not by["VWB_FIX-all"]["screen"] and not by["VWB_FIX-all"]["passes"]
    assert by["VWB_FIX-all"]["final"] == "not looked at (screen failed)"
    assert rep["add"] == ["OIWALL-all", "VWS_FIX-all"], rep["add"]             # of the same bets only the best one
    assert not rep["proven"]                                                    # nothing is proven at this N
    fin = [t["net"] for t in tr["VWS_FIX-all"] if t["entry_date"] >= cut]
    assert by["VWS_FIX-all"]["final_no_best3"] == round(sum(sorted(fin)[:-3]), 2)
    assert by["VWS_FIX-all"]["final_2x"] == round(0.9 * sum(fin), 2)
    assert by["VWS_FIX-all"]["final_late"] == round(0.8 * sum(fin), 2)
    # two rules with different histories are compared on the sessions both could trade: the better OI rule wins
    alt = dict(tr)
    alt["MAXPAIN-all"] = _rows(oi, win3(330.0))
    assert B.evaluate(sess, oi, alt, tr2, trl, ref)["add"] == ["OIWALL-all", "MAXPAIN-all"]
    # each robustness leg decides on its own
    for bad in ("tr2", "trl"):
        a2, al = dict(tr2), dict(trl)
        (a2 if bad == "tr2" else al)["VWS_FIX-all"] = scale(tr["VWS_FIX-all"], -0.1)
        got = B.evaluate(sess, oi, tr, a2, al, ref)
        assert got["add"] == ["OIWALL-all", "VWMR_CE-all"], (bad, got["add"])   # the next best of that bet steps in
    few = dict(tr)
    few["VWS_FIX-all"] = [t if t["entry_date"] < cut else dict(t, net=-1.0) for t in tr["VWS_FIX-all"]]
    for i in (750, 800, 850):                                                   # FINAL is three lucky days
        few["VWS_FIX-all"][i] = dict(few["VWS_FIX-all"][i], net=50_000.0)
    x = {v["id"]: v for v in B.evaluate(sess, oi, few, tr2, trl, ref)["results"]}["VWS_FIX-all"]
    assert x["screen"] and x["final"]["net"] > 0 and x["final_no_best3"] < 0 and not x["passes"]
    same = dict(ref)
    same["JADE-exp"] = scale(tr["VWS_FIX-all"], 2.0)                            # a reference with the same daily P&L
    rep = B.evaluate(sess, oi, tr, tr2, trl, same)
    assert rep["add"] == ["OIWALL-all"]
    assert rep["same_bet_passers"] == ["VWS_FIX-all", "VWMR_CE-all", "MAXPAIN-all"]
    none = dict(ref)
    none["JADE-exp"] = []                                                       # no correlation available: fails
    assert B.evaluate(sess, oi, tr, tr2, trl, none)["add"] == []


def t_run_end_to_end_on_made_up_days():
    """work() -> collect() -> evaluate() as main() runs them, on 12 made-up sessions in two parts."""
    r = random.Random(1906)
    days = []
    for i in range(12):
        d = _tape_day(r, dte=0 if i % 3 == 0 else 2, holes=0.01)
        d.day = f"2026-01-{i + 1:02d}"
        d.expiry = d.day if d.dte == 0 else f"2026-01-{i + 3:02d}"
        if i >= 9:                                                # the OI column stops being whole lots
            for a in d.chain.values():
                a["oi"] = a["oi"] + 1.0
        days.append(d)
    old, orig = B.iter_days, E.haircut
    B.iter_days = lambda data_dir, sym, width, part: iter(days[part[0] * 6:(part[0] + 1) * 6])
    try:
        ps = [B.work(("-", "NIFTY", (i, 2))) for i in (1, 0)]
    finally:
        B.iter_days = old
    assert E.haircut is orig
    sessions, oi, tr, tr2, trl, ref = B.collect(ps)
    assert sessions == [d.day for d in days] and oi == sessions[:9]
    exp = {d.day for d in days if d.dte == 0}
    for v, (name, kind, era) in B.VARIANTS.items():
        dates = [t["entry_date"] for t in tr[v]]
        assert dates == sorted(set(dates)) and all(t["variant"] == v for t in tr[v]), v      # one row a day
        assert set(dates) <= (exp if kind == "exp" else set(sessions)) and (era != "oi" or set(dates) <= set(oi)), v
        assert [t["entry_date"] for t in tr2[v]] == dates
        assert all(x["net"] < t["net"] for x, t in zip(tr2[v], tr[v])), v                  # slippage only costs
        assert {t["entry_date"] for t in trl[v]} <= (exp if kind == "exp" else set(sessions))
        assert len(dates) >= (2 if kind == "exp" else 6) or name == "MAXPAIN", (v, len(dates))
    assert set(ref) == set(B.references()) and sum(len(x) for x in ref.values()) > 0
    rep = B.evaluate(sessions, oi, tr, tr2, trl, ref)
    assert [x["id"] for x in rep["results"]] == list(B.VARIANTS) and rep["add"] == [] and not rep["proven"]
    assert all(x["screen"] is False for x in rep["results"])       # 12 sessions can never reach 150 trade-days
    assert rep["oi_sessions"] == 9 and rep["oi_last"] == sessions[8]
    assert '"screen": false' in json.dumps(rep)                    # the report holds plain JSON values only


def t_trial_count_and_clock():
    assert B.N_STUDY == len(B.VARIANTS) == 12 and B.N_LAB == 350_961
    assert {v[0] for v in B.VARIANTS.values()} == set(B.RULES) == set(WALK) | set(ONE_SHOT)
    assert sorted(v for v, x in B.VARIANTS.items() if x[2] == "oi") == ["MAXPAIN-all", "OICHG-all", "OIWALL-all"]
    assert sorted(v for v, x in B.VARIANTS.items() if x[1] == "exp") == ["VWS_FIX-exp", "VWS_ROLL-exp"]
    m = E.mins
    assert B.MC[0] == m("09:29") and B.MC[-1] == m("15:09") and all(b - a == 5 for a, b in zip(B.MC, B.MC[1:]))
    assert (B.T0, B.T1, B.TX, B.OI_REF) == (m("09:30"), m("10:00"), m("15:15"), m("09:19"))
    assert set(B.references()) == set(B.B4.refs()) | {"STR1030_SL30-exp", "STR1200_SL40-exp", "PREM10_SL100-exp"}


TESTS = [
    ("regular_batch19: the 7 VWAP rules see nothing from a cut minute on (6 synthetic days, fills on time and late)",
     t_walk_rules_no_lookahead),
    ("regular_batch19: the OI wall / OI change / max pain plans see nothing from their entry minute on",
     t_oi_plans_no_lookahead),
    ("regular_batch19: every chart value at minute m is built from bars up to m", t_tape_reads_nothing_after_the_minute),
    ("regular_batch19: VWAP and forward fill by hand", t_vwap_and_ffill_by_hand),
    ("regular_batch19: leg VWAP and the straddle chart by hand (a minute without a bar)",
     t_leg_and_straddle_chart_by_hand),
    ("regular_batch19: the rolling chart follows the ATM strike", t_rolling_chart_follows_the_atm_strike),
    ("regular_batch19: fills at the minute after a 5-minute close; a cross inside a candle is ignored",
     t_walker_fills_the_minute_after_a_5_minute_close),
    ("regular_batch19: a missing entry bar asks again at the next close",
     t_a_missing_entry_bar_asks_again_at_the_next_close),
    ("regular_batch19: stopped legs free the rule for the next close", t_stopped_legs_free_the_rule),
    ("regular_batch19: leg momentum buys the strong leg / sells the weak one and reverses",
     t_leg_momentum_buys_the_strong_leg_or_sells_the_weak_one),
    ("regular_batch19: the 1 % VWAP band rule by hand", t_vwap_band_rule_by_hand),
    ("regular_batch19: OI walls by hand (ties, late prints)", t_oi_wall_by_hand),
    ("regular_batch19: OI change since 09:19 by hand", t_oi_change_by_hand),
    ("regular_batch19: max pain by hand and against its definition", t_max_pain_by_hand),
    ("regular_batch19: the OI validity rule (whole lots, few zeros)", t_oi_validity_rule),
    ("regular_batch19: the doubled haircut changes only the fills and is always restored",
     t_doubled_haircut_only_changes_the_fills),
    ("regular_batch19: the parts of a parallel run cover every expiry once", t_parts_cover_every_expiry_once),
    ("regular_batch19: screen / FINAL / stress / same-bet / add rule on made-up trades", t_add_rule_on_made_up_trades),
    ("regular_batch19: a whole run (parts -> trade tables -> verdicts) on 12 made-up sessions",
     t_run_end_to_end_on_made_up_days),
    ("regular_batch19: pre-registered trial count (12), clock and references", t_trial_count_and_clock),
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
