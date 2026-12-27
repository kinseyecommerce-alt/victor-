"""
stratlab/tests_regular_batch20.py - tests for stratlab/regular_batch20.py (option selling with two expiries): the plans by
hand, no look-ahead (every price from the entry minute on replaced by noise: the same plan, ratio and held-trade spec),
the engine's fills on a chain that holds two expiries by hand (stops, late fills, doubled haircut, front legs alone),
the term-structure ratio and its causal median split by hand, the held rules on a cycle's minute axis by hand (a missing
exit bar, the one-night rule, the diagonal's strikes, regular_batch9's stop), the size against the engine's, the loader on
a small vendor-shaped tree (cycles, sessions without front rows, the strike window, part splits; needs pyarrow, which the
app's requirements do not have: it passes without doing anything there), a whole run end to end, the add rule on made-up
trades and the trial count. Run by test_pipeline.py (section "STRATLAB: regular batch 20") or directly:
python -m stratlab.tests_regular_batch20
"""
from __future__ import annotations

import calendar
import json
import math
import os
import random
import shutil
import tempfile
from datetime import date, timedelta

import numpy as np

import costs
from . import regular_batch20 as B
from . import regular_batch9 as B9
from . import regular_opt_engine as E
from . import regular_options as RO
from . import tests_regular_batch2 as T2

N = E.NMIN
Q = 65            # 2026 lot; Rs 5 lakh // (2 short legs x 12 % x 25,010 x 65 = Rs 3,90,156) = 1 lot


# ------------------------------------------------------------------------------------------------------- made-up days
def _steps(*pts):
    """[(minute, value), ...] -> an array that takes each value from its minute on."""
    a = np.full(N, np.nan)
    for m, v in pts:
        a[m:] = v
    return a


def _leg(c):
    c = np.full(N, float(c)) if np.isscalar(c) else np.asarray(c, float)
    return {k: c.copy() for k in "ohlc"}


def _day(chain, spot=25_010.0, day="2026-01-08", expiry="2026-01-08"):
    s = np.full(N, float(spot)) if np.isscalar(spot) else np.asarray(spot, float)
    return E.Day("NIFTY", day, expiry, (date.fromisoformat(expiry) - date.fromisoformat(day)).days,
                 {k: s.copy() for k in "ohlc"}, chain, 25_000.0, [], None)


def _hand(legs, q, mult=1.0):
    """legs = [(side, entry price, exit price)] -> (gross, net): every fill mult x max(Rs 0.05, 1 %) worse, costs a leg."""
    h = lambda p: mult * max(0.05, 0.01 * p)
    fills = []
    for side, p0, p1 in legs:
        e, z = p0 + side * h(p0), p1 - side * h(p1)
        fills.append((e, z) if side > 0 else (z, e))                      # (bought at, sold at)
    gross = sum(s - b for b, s in fills) * q
    return gross, gross - sum(costs.round_trip_cost(b * q, s * q, "option") for b, s in fills)


def _eq(t, hand):
    return abs(t["gross"] - hand[0]) < 0.011 and abs(t["net"] - hand[1]) < 0.011


def _two(day, r):
    """The day with a next-expiry copy of every leg (prices about x 2.5, its own path) under "CE2" / "PE2"."""
    for (k, t), a in list(day.chain.items()):
        f = 2.5 * np.exp(np.cumsum([r.gauss(0, 0.004) for _ in range(N)]))
        day.chain[(k, t + "2")] = {x: np.round(a[x] * f, 2) for x in "ohlc"}
    return day


def _cycle(r, n=3, start=date(2026, 1, 6)):
    """(expiry, n consecutive made-up sessions ending on it), each with front and next legs."""
    exp = (start + timedelta(days=n - 1)).isoformat()
    days = []
    for i in range(n):
        d = _two(T2._opt_day(r, dte=n - 1 - i), r)
        d.day, d.expiry = (start + timedelta(days=i)).isoformat(), exp
        days.append(d)
    return exp, days


def _flat_cycle():
    """Three sessions ending on their expiry, flat prices a day: the calendar's legs at 25,000 and the diagonal's."""
    px = {(25_000, "CE"): (120.0, 90.0, 30.0), (25_000, "PE"): (110.0, 95.0, 5.0),
          (25_000, "CE2"): (320.0, 300.0, 290.0), (25_000, "PE2"): (310.0, 305.0, 270.0),
          (25_300, "CE"): (20.0, 12.0, 0.5), (24_750, "PE"): (18.0, 10.0, 0.3),
          (25_400, "CE2"): (60.0, 50.0, 45.0), (24_600, "PE2"): (55.0, 48.0, 40.0)}
    days = [_day({k: _leg(v[i]) for k, v in px.items()}, day=f"2026-01-{6 + i:02d}", expiry="2026-01-08")
            for i in range(3)]
    days[2].chain[(25_000, "CE")] = _leg(_steps((0, 40.0), (100, 30.0)))    # the expiry morning is not the afternoon
    return "2026-01-08", days


VIX = lambda day: 14.0


# ------------------------------------------------------------------------------------------------------------- plans
def t_plans_by_hand():
    d = _day({})                                                 # index 25,010: ATM 25,000
    key = lambda p: [(lg.strike, lg.typ, lg.side, lg.stop) for lg in p.legs]
    cal = [(25_000, "CE", -1, None), (25_000, "PE", -1, None), (25_000, "CE2", 1, None), (25_000, "PE2", 1, None)]
    assert key(B.p_cal(d)) == cal
    assert key(B.p_cal_sl(d)) == [(25_000, "CE", -1, 0.5), (25_000, "PE", -1, 0.5), *cal[2:]]
    # 25,010 x 1.005 = 25,135.05 -> 25,150; x 0.995 = 24,884.95 -> 24,850; x 1.01 = 25,260.1 -> 25,300; x 0.99 -> 24,750
    assert key(B.p_xdcal(d)) == [(25_150, "CE", -1, None), (24_850, "PE", -1, None), (25_150, "CE2", 1, None),
                                 (24_850, "PE2", 1, None)]
    assert key(B.p_xdiag(d)) == [(25_150, "CE", -1, None), (24_850, "PE", -1, None), (25_300, "CE2", 1, None),
                                 (24_750, "PE2", 1, None)]
    assert key(B.p_nw_str(d)) == [(25_000, "CE2", -1, 0.5), (25_000, "PE2", -1, 0.5)]
    for fn in (B.p_cal, B.p_cal_sl, B.p_xdcal, B.p_xdiag, B.p_nw_str, B.p_str):
        p = fn(d)
        assert (p.entry, p.exit, p.sizing) == (E.mins("09:20"), E.mins("15:15"), "sell")
        assert p.comb_stop is None and p.comb_target is None and not p.sl_to_cost
    # the straddle TSR / TSC trade is regular_options' STR_0920_SL50, leg for leg
    ref = E.Plan(E.mins("09:20"), E.mins("15:15"), RO.straddle(d, E.mins("09:20"), 0.50))
    assert T2._plan_key(B.p_str(d)) == T2._plan_key(ref)
    # the diagonal's wing is at least one strike beyond the short leg: at 5,000 both percentages give 5,050 / 4,950
    low = _day({}, spot=5_000.0)
    assert key(B.p_xdiag(low)) == [(5_050, "CE", -1, None), (4_950, "PE", -1, None), (5_100, "CE2", 1, None),
                                   (4_900, "PE2", 1, None)]
    # the strikes come from the close of the bar BEFORE 09:20
    s = np.full(N, 25_010.0)
    s[B.T_IN:] = 25_260.0
    assert key(B.p_cal(_day({}, spot=s))) == cal
    assert B.plan_of(B.p_cal, _day({}, spot=np.full(N, np.nan))) is None       # no index bar: no plan
    assert B.plan_of(B.p_xdiag, _day({}, spot=np.full(N, np.nan))) is None


def t_plans_see_nothing_from_the_entry_minute_on():
    r = random.Random(2001)
    fns = {**{v: fn for v, (fn, _k) in B.INTRA.items()}, "STR": B.p_str}
    seen = set()
    for i in range(6):
        day = _two(T2._opt_day(r, dte=0 if i % 2 else 2), r)
        pert = T2._noise_from(day, B.T_IN, r)
        for name, fn in fns.items():
            base = B.plan_of(fn, day)
            assert base is not None, name
            seen.add(name)
            assert T2._plan_key(B.plan_of(fn, pert)) == T2._plan_key(base), name
        assert B.ts_ratio(day) is not None and B.ts_ratio(pert) == B.ts_ratio(day)
    assert seen == set(fns)
    for name in B.POS:                                           # the held rules: noise from the entry minute to the end
        exp, days = _cycle(r)
        sp = B.pos_spec(name, days, exp, VIX)
        a, m0 = sp[0], sp[1]
        pert = [T2._noise_from(d, m0 if i == a else (0 if i > a else N), r) for i, d in enumerate(days)]
        assert B.pos_spec(name, pert, exp, VIX) == sp, name
        base, late = (B.pos_trade(name, days, exp, VIX, lag=x) for x in (0, 1))
        got = B.pos_trade(name, pert, exp, VIX)
        assert (base is None) == (got is None)
        if base is not None:                                     # same legs, same size; only the prices after differ
            assert (got["legs"], got["qty"], got["entry_date"]) == (base["legs"], base["qty"], base["entry_date"])
            assert late is None or late["legs"] == base["legs"]


# ------------------------------------------------------------------------------------ the engine on two expiries
def _xday():
    """Expiry day at 25,010: F call 100 -> 160 at minute 100 -> 120 at minute 250, F put 100 -> 10 at minute 200,
    N call 300 -> 340 at minute 100, N put 300 -> 250 at minute 200."""
    return _day({(25_000, "CE"): _leg(_steps((0, 100.0), (100, 160.0), (250, 120.0))),
                 (25_000, "PE"): _leg(_steps((0, 100.0), (200, 10.0))),
                 (25_000, "CE2"): _leg(_steps((0, 300.0), (100, 340.0))),
                 (25_000, "PE2"): _leg(_steps((0, 300.0), (200, 250.0)))})


def t_two_expiry_fills_by_hand():
    d = _xday()
    # calendar, no stop: sold 99 / 99, bought 303 / 303; out 15:15: bought back 121.2 / 10.1, sold 336.6 / 247.5
    t = B.run_plan(d, B.p_cal(d))
    assert t["qty"] == Q and t["reason"] == "time" and t["exit_m"] == B.T_OUT and t["entry_date"] == d.day
    assert abs(t["gross"] - (-22.2 + 88.9 + 33.6 - 55.5) * Q) < 0.011
    assert _eq(t, _hand([(-1, 100, 120), (-1, 100, 10), (1, 300, 340), (1, 300, 250)], Q))
    assert t["legs"] == [(25_000, "CE", -1), (25_000, "PE", -1), (25_000, "CE2", 1), (25_000, "PE2", 1)]
    # 50 % stops on the short legs: the call is bought back in the bar that opens at 160 (level 150) at 161.6;
    # the long legs stay to 15:15
    s = B.run_plan(d, B.p_cal_sl(d))
    assert s["reason"] == "leg_stop" and s["qty"] == Q
    assert abs(s["gross"] - (-62.6 + 88.9 + 33.6 - 55.5) * Q) < 0.011
    assert _eq(s, _hand([(-1, 100, 160), (-1, 100, 10), (1, 300, 340), (1, 300, 250)], Q))
    # the front legs alone: the same short legs and quantity, no long legs
    f = B.run_plan(d, B.p_cal_sl(d), only_front=True)
    assert f["qty"] == Q and f["legs"] == [(25_000, "CE", -1), (25_000, "PE", -1)]
    assert abs(f["gross"] - (-62.6 + 88.9) * Q) < 0.011
    # next week's straddle sold: 297 / 297; stops at 450 never hit; bought back 343.4 / 252.5
    n = B.run_plan(d, B.p_nw_str(d))
    assert n["qty"] == Q and n["reason"] == "time" and abs(n["gross"] - (-46.4 + 44.5) * Q) < 0.011
    assert B.run_plan(d, B.p_nw_str(d), only_front=True) is None        # it has no front leg
    # the doubled haircut: stop LEVELS do not move, every fill is 2 % worse (-11.2 a unit), and the engine is restored
    orig = E.haircut
    x = B.run_plan(d, B.p_cal_sl(d), mult=2.0)
    assert E.haircut is orig
    assert abs(x["gross"] - (-65.2 + 87.8 + 27.2 - 61.0) * Q) < 0.011
    assert _eq(x, _hand([(-1, 100, 160), (-1, 100, 10), (1, 300, 340), (1, 300, 250)], Q, mult=2.0))
    # all legs or nothing: a missing next-expiry leg, or a leg without its entry bar
    del d.chain[(25_000, "PE2")]
    assert B.run_plan(d, B.p_cal(d)) is None and B.run_plan(d, B.p_str(d)) is not None
    d = _xday()
    for k in "ohlc":
        d.chain[(25_000, "CE2")][k][B.T_IN] = np.nan
    assert B.run_plan(d, B.p_cal(d)) is None
    assert B.run_plan(d, None) is None


def t_late_fills_keep_the_legs():
    s = np.full(N, 25_010.0)
    s[B.T_IN:] = 25_260.0                                        # a rule that looked again at 09:21 would pick 25,250
    ramp = lambda base: _leg(base + 0.5 * np.arange(N))
    chain = {(25_000, "CE"): ramp(100.0), (25_000, "PE"): ramp(90.0), (25_000, "CE2"): ramp(300.0),
             (25_000, "PE2"): ramp(310.0)}
    d = _day(chain, spot=s)
    plan = B.p_cal(d)
    base, late = B.run_plan(d, plan), B.run_plan(d, plan, lag=1)
    assert late["legs"] == base["legs"] and late["exit_m"] == B.T_OUT + 1
    at = lambda m: [(-1, 100 + 0.5 * m, 100 + 0.5 * (m + 355)), (-1, 90 + 0.5 * m, 90 + 0.5 * (m + 355)),
                    (1, 300 + 0.5 * m, 300 + 0.5 * (m + 355)), (1, 310 + 0.5 * m, 310 + 0.5 * (m + 355))]
    assert _eq(base, _hand(at(5), Q)) and _eq(late, _hand(at(6), Q))
    assert late["net"] != base["net"]
    same = E.simulate(d, E.Plan(B.T_IN + 1, B.T_OUT + 1, plan.legs))
    assert (same["net"], same["gross"]) == (late["net"], late["gross"])


# ---------------------------------------------------------------------------------------------- term structure
def t_term_structure_ratio_by_hand():
    fc, fp = _leg(100.0), _leg(90.0)
    for k in "ohlc":
        fp[k][3], fp[k][4] = 95.0, np.nan                        # the put's last bar before 09:20 is the 09:18 one
        fc[k][B.T_IN:] = 500.0                                   # nothing from 09:20 on is read
    d = _day({(25_000, "CE"): fc, (25_000, "PE"): fp, (25_000, "CE2"): _leg(200.0), (25_000, "PE2"): _leg(210.0)})
    assert abs(B.ts_ratio(d) - (100.0 + 95.0) / 410.0) < 1e-12
    no_next = _day({k: v for k, v in d.chain.items() if k[1] != "PE2"})
    assert B.ts_ratio(no_next) is None
    zero = _day({**d.chain, (25_000, "PE2"): _leg(0.0)})
    assert B.ts_ratio(zero) is None
    empty = _day({**d.chain, (25_000, "CE"): _leg(np.full(N, np.nan))})
    assert B.ts_ratio(empty) is None
    assert B.ts_ratio(_day(d.chain, spot=np.full(N, np.nan))) is None
    late = _day({**d.chain, (25_000, "CE2"): _leg(_steps((B.T_IN, 200.0)))})      # its first bar is the 09:20 one
    assert B.ts_ratio(late) is None


def t_term_structure_split_by_hand():
    rows = [(f"d{i:03d}", 0, float(i + 1)) for i in range(20)]            # R = 1 .. 20: median 10.5
    assert B.ts_split(rows) == {}                                          # no decision before 20 earlier values
    rows += [("d020", 0, 11.0)]                                            # 11 > 10.5: rich
    rows += [("d021", 1, 99.0)]                                            # another number of days: its own history
    rows += [("d022", 0, None)]                                            # no R: no decision, not remembered
    rows += [("d023", 0, 11.0)]                                            # history 2 .. 20 and 11: median 11 -> not above
    rows += [("d024", 0, 11.0)]                                            # history 3 .. 20, 11, 11: median 11 again
    rows += [("d025", 0, 11.2)]                                            # history 4 .. 20, 11, 11, 11: median 11 -> above
    got = B.ts_split(rows)
    assert got == {"d020": "TSR_STR-all", "d023": "TSC_STR-all", "d024": "TSC_STR-all", "d025": "TSR_STR-all"}, got
    for n in range(len(rows)):                                             # causal: a later session changes nothing
        part = B.ts_split(rows[:n])
        assert part == {k: v for k, v in got.items() if k in {x[0] for x in rows[:n]}}
    assert B.TS_HIST == 20 and B.TS == ("TSR_STR-all", "TSC_STR-all")


# --------------------------------------------------------------------------------------------------- held rules
def t_held_rules_by_hand():
    exp, days = _flat_cycle()
    cal = [[25_000, "CE", -1], [25_000, "PE", -1], [25_000, "CE2", 1], [25_000, "PE2", 1]]
    # PCAL_K2: in 10:20 two sessions before expiry (120 / 110 sold, 320 / 310 bought), out 15:15 on expiry (30 / 5, 290 / 270)
    t = B.pos_trade("PCAL_K2", days, exp, VIX)
    assert (t["entry_date"], t["exit_date"], t["expiry"], t["qty"]) == ("2026-01-06", "2026-01-08", exp, Q)
    assert t["legs"] == cal and t["reason"] == "time"
    assert abs(t["gross"] - (88.5 + 103.85 - 36.1 - 45.8) * Q) < 0.011
    assert _eq(t, _hand([(-1, 120, 30), (-1, 110, 5), (1, 320, 290), (1, 310, 270)], Q))
    # PCAL_K2_T1: the same entry, out 15:15 the day before expiry (90 / 95, 300 / 305)
    t = B.pos_trade("PCAL_K2_T1", days, exp, VIX)
    assert (t["entry_date"], t["exit_date"]) == ("2026-01-06", "2026-01-07")
    assert abs(t["gross"] - (27.9 + 12.95 - 26.2 - 11.15) * Q) < 0.011
    # PCAL_K1: in 10:20 the day before expiry
    t = B.pos_trade("PCAL_K1", days, exp, VIX)
    assert (t["entry_date"], t["exit_date"]) == ("2026-01-07", "2026-01-08")
    assert _eq(t, _hand([(-1, 90, 30), (-1, 95, 5), (1, 300, 290), (1, 305, 270)], Q))
    # ON_CAL_T1: in 15:15 the day before expiry, out 09:20 on expiry, when the call still trades at 40
    t = B.pos_trade("ON_CAL_T1", days, exp, VIX)
    assert (t["entry_date"], t["exit_date"]) == ("2026-01-07", "2026-01-08")
    assert abs(t["gross"] - (48.7 + 89.0 - 15.9 - 40.75) * Q) < 0.011
    # PDIAG_K2: sd = 25,010 x 14 % x sqrt(2 / 365) = 259.2 -> short 25,300 CE / 24,750 PE (regular_batch9's naked
    # strikes), long next-expiry 25,400 CE / 24,600 PE
    sd = 25_010.0 * 0.14 * math.sqrt(2 / 365)
    assert abs(sd - 259.2) < 0.05
    legs = B.diag_legs(25_010.0, sd)
    assert legs == [(25_300, "CE", -1), (24_750, "PE", -1), (25_400, "CE2", 1), (24_600, "PE2", 1)]
    assert legs[:2] == B9.legs_of("naked", 25_010.0, sd)
    t = B.pos_trade("PDIAG_K2", days, exp, VIX)
    assert t["legs"] == [list(x) for x in legs] and t["qty"] == Q
    assert abs(t["gross"] - (19.25 + 17.47 - 16.05 - 15.95) * Q) < 0.011
    assert _eq(t, _hand([(-1, 20, 0.5), (-1, 18, 0.3), (1, 60, 45), (1, 55, 40)], Q))
    assert B.pos_trade("PDIAG_K2", days, exp, lambda day: None) is None          # no VIX close: no trade
    assert B.diag_legs(5_000.0, 10.0)[2:] == [(5_100, "CE2", 1), (4_900, "PE2", 1)]   # wings one strike beyond
    # the front legs alone, the doubled haircut, the late fill
    f = B.pos_trade("PCAL_K2", days, exp, VIX, only_front=True)
    assert f["legs"] == cal[:2] and f["qty"] == Q and abs(f["gross"] - (88.5 + 103.85) * Q) < 0.011
    x = B.pos_trade("PCAL_K2", days, exp, VIX, mult=2.0)
    assert _eq(x, _hand([(-1, 120, 30), (-1, 110, 5), (1, 320, 290), (1, 310, 270)], Q, mult=2.0))
    days[0].chain[(25_000, "CE")] = _leg(_steps((0, 120.0), (B.P_IN + 1, 126.0)))
    late = B.pos_trade("PCAL_K2", days, exp, VIX, lag=1)
    assert _eq(late, _hand([(-1, 126, 30), (-1, 110, 5), (1, 320, 290), (1, 310, 270)], Q))
    assert _eq(B.pos_trade("PCAL_K2", days, exp, VIX), _hand([(-1, 120, 30), (-1, 110, 5), (1, 320, 290), (1, 310, 270)], Q))
    # a leg without a bar at the exit minute leaves at its last close; without one at the entry minute: no trade
    exp, days = _flat_cycle()
    for k in "ohlc":
        days[2].chain[(25_000, "PE2")][k][300:] = np.nan
    t = B.pos_trade("PCAL_K2", days, exp, VIX)
    assert _eq(t, _hand([(-1, 120, 30), (-1, 110, 5), (1, 320, 290), (1, 310, 270)], Q))
    for k in "ohlc":
        days[0].chain[(25_000, "PE")][k][B.P_IN] = np.nan
    assert B.pos_trade("PCAL_K2", days, exp, VIX) is None and B.pos_trade("PCAL_K1", days, exp, VIX) is not None
    exp, days = _flat_cycle()
    del days[0].chain[(25_000, "CE2")]                                           # next week not listed yet that day
    assert B.pos_trade("PCAL_K2", days, exp, VIX) is None


def t_held_rules_need_the_cycle():
    exp, days = _flat_cycle()
    assert B.pos_spec("PCAL_K2", days[:2], exp, VIX) is None                      # the cycle lacks its expiry session
    assert B.pos_spec("PCAL_K2", days[1:], exp, VIX) is None                      # two sessions: no K2
    assert B.pos_spec("PCAL_K1", days[1:], exp, VIX)[0] == 0
    assert B.pos_spec("ON_CAL_T1", days[2:], exp, VIX) is None
    assert B.pos_spec("PCAL_K2", [], exp, VIX) is None
    a, m0, b, m1, legs, s = B.pos_spec("PCAL_K2_T1", days, exp, VIX)
    assert (a, m0, b, m1, s) == (0, E.mins("10:20"), 1, E.mins("15:15"), 25_010.0)
    assert B.pos_spec("ON_CAL_T1", days, exp, VIX)[:4] == (1, E.mins("15:15"), 2, E.mins("09:20"))
    assert {v: (x[0], x[2]) for v, x in B.POS.items()} == {"PCAL_K2": (2, 0), "PCAL_K1": (1, 0), "PCAL_K2_T1": (2, 1),
                                                           "PDIAG_K2": (2, 0), "ON_CAL_T1": (1, 0)}
    for k in "ohlc":
        days[0].spot[k][:] = np.nan
    assert B.pos_spec("PCAL_K2", days, exp, VIX) is None                          # no index bar before the entry
    vix = B.vix_reader({"2026-01-05": 14.0, "2026-01-06": 15.0})
    assert (vix("2026-01-05"), vix("2026-01-06"), vix("2026-01-07"), vix("2026-02-01")) == (None, 14.0, 15.0, 15.0)


def t_walker_selfcheck_by_hand():
    """regular_batch9's NK_K2 through this file's walker: the 25,300 / 24,750 strangle, stop at a loss of the credit."""
    exp, days = _flat_cycle()
    t = B.chk_nk_k2(days, exp, VIX)
    assert t["legs"] == [[25_300, "CE", -1], [24_750, "PE", -1]] and t["reason"] == "time" and t["qty"] == Q
    assert abs(t["gross"] - (19.25 + 17.47) * Q) < 0.011
    # the call at 70 from minute 50 of the next session: 70 + 10 = 80 >= 2 x 38 at that close -> out at the next open
    days[1].chain[(25_300, "CE")] = _leg(_steps((0, 12.0), (50, 70.0)))
    t = B.chk_nk_k2(days, exp, VIX)
    assert t["reason"] == "comb_stop" and t["exit_date"] == "2026-01-07"
    assert _eq(t, _hand([(-1, 20, 70), (-1, 18, 10)], Q))
    assert B.chk_nk_k2(days[1:], exp, VIX) is None and B.chk_nk_k2(days, exp, lambda d: None) is None


def t_size_is_the_engines():
    r = random.Random(2002)
    for _ in range(300):
        s = r.uniform(8_000, 30_000)
        d = date(2021, 6, 1) + timedelta(days=r.randrange(0, 2_000))
        day = _day({}, spot=s, day=d.isoformat(), expiry=d.isoformat())
        for n_short, n_long in ((2, 2), (2, 0), (1, 1)):
            legs = [E.Leg(25_000, "CE", -1)] * n_short + [E.Leg(25_000, "CE2", 1)] * n_long
            plan = E.Plan(B.T_IN, B.T_OUT, legs)
            assert B.qty(n_short, s, d) == E.units(day, plan, [100.0] * len(legs)), (s, d, n_short)
    assert B.qty(2, 25_010.0, date(2026, 1, 6)) == Q and B.qty(2, 25_010.0, date(2025, 6, 2)) == 75
    assert B.qty(2, 10_000.0, date(2026, 1, 6)) == 3 * 65          # 5,00,000 // 1,56,000 = 3 lots


# ----------------------------------------------------------------------------------------------------------- data
def t_front_view_is_the_engines_day():
    d = _day({(25_000, "CE"): _leg(1.0), (25_000, "PE"): _leg(2.0), (25_000, "CE2"): _leg(3.0),
              (25_800, "CE"): _leg(4.0), (25_850, "CE"): _leg(5.0), (24_200, "PE"): _leg(6.0), (24_150, "PE"): _leg(7.0),
              (26_500, "PE2"): _leg(8.0)})
    v = B.front_view(d)
    assert sorted(v.chain) == [(24_200, "PE"), (25_000, "CE"), (25_000, "PE"), (25_800, "CE")]      # 16 steps of 50
    assert all(v.chain[k] is d.chain[k] for k in v.chain)
    assert (v.day, v.expiry, v.dte, v.sym) == (d.day, d.expiry, d.dte, d.sym) and v.spot is d.spot
    assert len(d.chain) == 8                                                    # the day itself is untouched
    assert B.day_k0(d) == 25_000 and B.REF_WIDTH == 16 and B.WIDTH == 40
    assert B.next_of(["a", "b", "c"]) == {"a": "b", "b": "c", "c": None} and B.next_of([]) == {}


def _tree(root):
    """A small tree in the vendor's layout: 9 sessions (one of 100 bars), three expiries, a session without front rows,
    a strike outside the window. -> (sessions, the option rows written, by expiry)."""
    import pandas as pd
    days = ["2026-01-05", "2026-01-06", "2026-01-07", "2026-01-08", "2026-01-09", "2026-01-12", "2026-01-13",
            "2026-01-14", "2026-01-15"]
    ts = lambda d, m: pd.Timestamp(f"{d} 09:15:00+05:30") + pd.Timedelta(minutes=m)
    ix = []
    for i, d in enumerate(days):
        for m in range(100 if d == "2026-01-07" else N):
            p = 25_010.0 + i + 0.01 * m                          # every open rounds to 25,000
            ix.append({"timestamp": ts(d, m), "open": p, "high": p + 1, "low": p - 1, "close": p + 0.5,
                       "volume": 0, "trading_day": d, "symbol": "NIFTY"})
    os.makedirs(os.path.join(root, "index"))
    pd.DataFrame(ix).to_parquet(os.path.join(root, "index", "NIFTY.parquet"))
    has = {"2026-01-08": ["2026-01-05", "2026-01-07", "2026-01-08"],                       # no row on 01-06
           "2026-01-15": ["2026-01-06", "2026-01-08", "2026-01-09", "2026-01-12", "2026-01-13", "2026-01-14",
                          "2026-01-15"],
           "2026-01-22": ["2026-01-13", "2026-01-14", "2026-01-15"]}
    os.makedirs(os.path.join(root, "options", "NIFTY"))
    for j, (e, ds) in enumerate(has.items()):
        rows = []
        for d in ds:
            for k in (25_000, 25_050, 27_000, 27_050):                                     # 27,000 = 40 steps: the edge
                for t, base in (("CE", 100.0), ("PE", 80.0)):
                    for m in range(0, N, 7):
                        p = base + 50 * j + days.index(d) + 0.1 * m + (k - 25_000) / 100
                        rows.append({"timestamp": ts(d, m), "open": p, "high": p + 2, "low": p - 2, "close": p + 1,
                                     "volume": 10, "open_interest": 100, "trading_day": d, "symbol": "NIFTY",
                                     "strike": k, "option_type": t, "expiry": e})
        f = pd.DataFrame(rows)
        pd.concat([f, f.iloc[:5]]).to_parquet(os.path.join(root, "options", "NIFTY", e + ".parquet"))   # duplicates
    return days, has


def t_loader_on_a_small_tree():
    try:
        import pyarrow  # noqa: F401
    except ImportError:                      # the app's requirements have no parquet engine: nothing to read
        return
    root = tempfile.mkdtemp(prefix="rb20_test_")
    try:
        days, has = _tree(root)
        spot, sess = B.index_sessions(root)
        assert sess == [d for d in days if d != "2026-01-07"]                 # 100 index bars: not a session
        full = list(B.iter_cycles(root))
        assert [(e, nx) for e, nx, _d, _r in full] == [("2026-01-08", "2026-01-15"), ("2026-01-15", "2026-01-22")]
        (e1, _n1, d1, r1), (e2, _n2, d2, r2) = full
        assert [d.day for d in d1] == ["2026-01-05", "2026-01-06", "2026-01-08"] and r1 == {"2026-01-05", "2026-01-08"}
        assert [d.day for d in d2] == sess[3:] and r2 == set(sess[3:])
        assert [d.dte for d in d1] == [3, 2, 0] and all(d.expiry == e1 for d in d1)
        kinds = lambda d: sorted({t for _k, t in d.chain})
        assert kinds(d1[0]) == ["CE", "PE"]                                    # next week has no row that day
        assert kinds(d1[1]) == ["CE2", "PE2"]                                  # no front row: only next week's legs
        assert kinds(d1[2]) == ["CE", "CE2", "PE", "PE2"]
        assert [kinds(d) for d in d2] == [["CE", "PE"]] * 2 + [["CE", "CE2", "PE", "PE2"]] * 3
        assert all(sorted({k for k, _t in d.chain}) == [25_000, 25_050, 27_000] for d in d1 + d2)   # 27,050 is outside
        # values: the front leg from its own file, the next leg from the next file (50 more), bars only where written
        a, b = d1[2].chain[(25_000, "CE")], d1[2].chain[(25_000, "CE2")]
        assert a["o"][0] == 100.0 + 3 and b["o"][0] == 150.0 + 3 and a["c"][7] == 100.0 + 3 + 0.7 + 1
        assert np.isnan(a["o"][1]) and np.isfinite(a["o"]).sum() == len(range(0, N, 7))
        assert d2[4].chain[(27_000, "PE2")]["o"][14] == 80.0 + 100 + 8 + 1.4 + 20
        assert np.array_equal(d1[1].spot["o"], spot["2026-01-06"]["o"])
        # every split of the expiries gives the same cycles
        for n in (2, 3):
            parts = [c for i in range(n) for c in B.iter_cycles(root, part=(i, n))]
            assert [(c[0], c[1], [d.day for d in c[2]], c[3]) for c in parts] == \
                   [(c[0], c[1], [d.day for d in c[2]], c[3]) for c in full]
            for c, f in zip(parts, full):
                for x, y in zip(c[2], f[2]):
                    assert sorted(x.chain) == sorted(y.chain)
                    assert all(np.array_equal(x.chain[k][z], y.chain[k][z], equal_nan=True) for k in x.chain for z in "ohlc")
        # the engine's own days are the front legs of the cycle's days
        eng = {d.day: d for d in E.iter_days(root, "NIFTY")}
        for d in d1 + d2:
            v = B.front_view(d)
            if d.day in r1 | r2:
                assert sorted(v.chain) == sorted(eng[d.day].chain)
                assert all(np.array_equal(v.chain[k]["c"], eng[d.day].chain[k]["c"], equal_nan=True) for k in v.chain)
            else:
                assert not v.chain and d.day not in eng
    finally:
        shutil.rmtree(root, ignore_errors=True)


# ------------------------------------------------------------------------------------------------------------- run
def _rows(days, f, exp=None):
    return [{"entry_date": d, "net": f(i), "gross": f(i), "cost": 0.0, "expiry": (exp or {}).get(d, d)}
            for i, d in enumerate(days)]


def t_add_rule_on_made_up_trades():
    r = random.Random(2003)
    sess = [f"20{21 + i // 250:02d}-{1 + (i % 250) // 25:02d}-{1 + i % 25:02d}" for i in range(1000)]
    assert sess == sorted(set(sess))
    cyc = {d: sess[min(i // 5 * 5 + 4, 999)] for i, d in enumerate(sess)}       # 200 cycles of 5 sessions
    cycles = sorted(set(cyc.values()))
    cut = sess[int(1000 * B.P.DISCOVERY_FRAC)]
    rows = lambda f, days=sess: _rows(days, f, cyc)
    win3 = lambda w: (lambda i: w if i % 3 else -400.0)                          # w = 300: PF 1.5, every year positive
    lose = lambda i: -100.0 if i % 2 else 80.0
    tr = {v: rows(lose) for v in B.VARIANTS}
    tr["XCAL-exp"] = rows(win3(300.0))
    tr["XDIAG-exp"] = rows(win3(290.0))                                          # the same bet, lower PF
    tr["CAL-all"] = rows(lambda i: 250.0 if i % 7 else -900.0)                   # another bet, PF 1.67
    thin = [d for d in sess if d < cut] + [d for d in sess if d >= cut][::6]     # 50 FINAL trades only
    tr["PCAL_K2"] = rows(lambda i: 200.0 if i % 4 else -300.0, thin)             # PF 2 as well
    assert sum(d >= cut for d in thin) == 50 < B.MIN_FINAL
    ref = {k: rows(lambda i: r.gauss(0, 100)) for k in B.B19.references()}
    ref9 = {k: rows(lambda i: r.gauss(0, 100)) for k in B.B9_REFS}
    scale = lambda ts, f: [dict(t, net=f * t["net"]) for t in ts]
    run = {"sessions": sess, "cycles": cycles, "tr": tr, "tr2": {v: scale(t, 0.9) for v, t in tr.items()},
           "trl": {v: scale(t, 0.8) for v, t in tr.items()}, "trf": {v: scale(tr[v], 1.5) for v in B.HEDGED},
           "ref": ref, "ts": [(d, i % 4, 1.0 + (i % 7) / 10) for i, d in enumerate(sess)], "chk": rows(lose)[::5]}
    rep = B.evaluate(run, ref9)
    by = {x["id"]: x for x in rep["results"]}
    assert rep["n_trials"] == 350_986 and rep["sessions"] == 1000 and rep["cycles"] == 200 and rep["final_from"] == cut
    assert [v for v in B.VARIANTS if by[v]["screen"]] == ["XCAL-exp", "XDIAG-exp", "CAL-all", "PCAL_K2"]
    assert [v for v in B.VARIANTS if by[v]["passes"]] == ["XCAL-exp", "XDIAG-exp", "CAL-all"]
    assert rep["add"] == ["CAL-all", "XCAL-exp"], rep["add"]                     # of the same bets only the best one
    assert rep["thin_final"] == ["PCAL_K2"] and by["PCAL_K2"]["final"]["trades"] == 50
    assert by["PCAL_K2"]["final"]["net"] > 0 and by["PCAL_K2"]["final"]["pf"] >= B.FINAL_PF     # only too few trades
    assert by["XDCAL-exp"]["final"] == "not looked at (screen failed)" and not by["XDCAL-exp"]["passes"]
    assert not rep["proven"] and rep["hedged_twins"] == []
    fin = [t["net"] for t in tr["XCAL-exp"] if t["entry_date"] >= cut]
    assert by["XCAL-exp"]["final_no_best3"] == round(sum(sorted(fin)[:-3]), 2)
    assert by["XCAL-exp"]["final_2x"] == round(0.9 * sum(fin), 2)
    assert by["XCAL-exp"]["final_late"] == round(0.8 * sum(fin), 2) and by["XCAL-exp"]["final"]["pf"] == 1.5
    assert set(by["XCAL-exp"]["corr_cycle"]) == set(ref) | set(ref9) and set(by["XCAL-exp"]["corr_day"]) == set(ref)
    assert by["PCAL_K2"]["corr_day"] == {} and set(by["PCAL_K2"]["corr_cycle"]) == set(ref) | set(ref9)
    assert rep["front_only"]["XCAL-exp"]["net"] == round(1.5 * sum(t["net"] for t in tr["XCAL-exp"]), 2)
    assert set(rep["front_only"]) == set(B.HEDGED) and set(rep["refs"]) == set(ref) | set(ref9)
    assert json.loads(json.dumps(rep))["results"][0]["screen"] is True          # plain JSON values only
    # each robustness leg decides on its own; the next best of that bet steps in
    for bad in ("tr2", "trl"):
        alt = dict(run)
        alt[bad] = dict(run[bad])
        alt[bad]["XCAL-exp"] = scale(tr["XCAL-exp"], -0.1)
        assert B.evaluate(alt, ref9)["add"] == ["CAL-all", "XDIAG-exp"], bad
    few = dict(run, tr=dict(tr))
    few["tr"]["XCAL-exp"] = [t if t["entry_date"] < cut else dict(t, net=-1.0) for t in tr["XCAL-exp"]]
    for i in (750, 800, 850):                                                   # FINAL is three lucky days
        few["tr"]["XCAL-exp"][i] = dict(few["tr"]["XCAL-exp"][i], net=50_000.0)
    x = {v["id"]: v for v in B.evaluate(few, ref9)["results"]}["XCAL-exp"]
    assert x["screen"] and x["final"]["net"] > 0 and x["final_no_best3"] < 0 and not x["passes"]
    # the same bet as an agent: per cycle against regular_batch9's rule, or per session against an intraday one
    twin9 = dict(ref9, NK_K2=scale(tr["XCAL-exp"], 2.0))
    rep = B.evaluate(run, twin9)
    assert rep["add"] == ["CAL-all"]
    assert [(h["id"], h["of"], h["corr"]) for h in rep["hedged_twins"]] == [("XCAL-exp", "NK_K2", 1.0),
                                                                              ("XDIAG-exp", "NK_K2", 1.0)]
    assert rep["hedged_twins"][0]["worst"] == -400.0 and rep["hedged_twins"][0]["worst_of_twin"] == -800.0
    twin = dict(run, ref=dict(ref, **{"JADE-exp": scale(tr["CAL-all"], 3.0)}))
    rep = B.evaluate(twin, ref9)
    assert rep["add"] == ["XCAL-exp"] and [h["id"] for h in rep["hedged_twins"]] == ["CAL-all"]
    none = dict(run, ref=dict(ref, **{"JADE-exp": []}))                         # no correlation available: the same bet
    assert B.evaluate(none, ref9)["add"] == []
    # the self-checks count equal cycles and equal straddle days
    chk = dict(run, chk=scale(ref9["NK_K2"], 1.0)[:150])
    sc = B.evaluate(chk, ref9)["selfcheck"]
    assert (sc["cycles_compared"], sc["cycles_equal"]) == (30, 30) and sc["cycles_only_one_has"] == 170


def _made_up_cycles(r, n=8):
    """n cycles of 3 sessions (the middle session of cycle 2 has no front row) -> [(expiry, next, days, real)]."""
    out = []
    for i in range(n):
        exp, days = _cycle(r, 3, date(2026, 1, 6) + timedelta(days=7 * i))
        real = {d.day for d in days}
        if i == 2:
            real.discard(days[1].day)
        out.append((exp, (date.fromisoformat(exp) + timedelta(days=7)).isoformat(), days, real))
    return out


def t_run_end_to_end_on_made_up_cycles():
    """work() -> collect() -> evaluate() as main() runs them: 8 made-up cycles of 3 sessions in two parts."""
    r = random.Random(2004)
    cyc = _made_up_cycles(r)
    path = os.path.join(tempfile.mkdtemp(prefix="rb20_vix_"), "vix.json")
    t0 = calendar.timegm(date(2026, 1, 1).timetuple()) + 6 * 3600      # 06:00 UTC: the same day in India
    with open(path, "w") as f:                                    # a VIX close for every day of the made-up month
        json.dump({"chart": {"result": [{"timestamp": [t0 + 86_400 * i for i in range(70)],
                                         "indicators": {"quote": [{"close": [14.0] * 70}]}}]}}, f)
    old, old_hist, orig = B.iter_cycles, B.TS_HIST, E.haircut
    B.iter_cycles = lambda data_dir, sym, width, part: iter(cyc[part[0] * 4:(part[0] + 1) * 4])
    B.TS_HIST = 2
    try:
        ps = [B.work(("-", path, (i, 2))) for i in (1, 0)]
        dc = [B.data_check(("-", path, (i, 2))) for i in (0, 1)]
        run = B.collect(ps)
        assert E.haircut is orig
        sessions = [d.day for c in cyc for d in c[2]]
        assert run["sessions"] == sessions and run["cycles"] == [c[0] for c in cyc]
        exp_days = {c[0] for c in cyc}
        tr, tr2, trl, trf = (run[k] for k in ("tr", "tr2", "trl", "trf"))
        assert set(tr) == set(tr2) == set(trl) == set(trf) == set(B.VARIANTS)
        side = B.ts_split(run["ts"])
        assert [x[0] for x in run["ts"]] == sessions and len(side) >= 12
        for v in B.VARIANTS:
            dates = [t["entry_date"] for t in tr[v]]
            assert dates == sorted(set(dates)) and all(t["variant"] == v for t in tr[v]), v
            assert [t["entry_date"] for t in tr2[v]] == dates, v
            assert all(x["net"] < t["net"] for x, t in zip(tr2[v], tr[v])), v            # slippage only costs
            assert all(t["expiry"] == next(c[0] for c in cyc if t["entry_date"] in {d.day for d in c[2]}) for t in tr[v])
            assert (len(trf[v]) > 0) == (v in B.HEDGED and len(dates) > 0), v
        for v, (_fn, kind) in B.INTRA.items():
            assert len(tr[v]) >= (6 if kind == "exp" else 18), (v, len(tr[v]))
            assert {t["entry_date"] for t in tr[v]} <= (exp_days if kind == "exp" else set(sessions))
        for v in B.TS:                                           # the straddle, only on the days its side was decided
            assert {t["entry_date"] for t in tr[v]} <= {d for d, x in side.items() if x == v} and len(tr[v]) >= 3
            assert all(set(t["legs"]) <= {(t["legs"][0][0], "CE", -1), (t["legs"][0][0], "PE", -1)} for t in tr[v])
        for v, (ka, _m0, kb, _m1, _kind) in B.POS.items():       # one trade a cycle, from its own session
            assert len(tr[v]) >= 6 and all(t["entry_date"] == next(c[2][2 - ka].day for c in cyc if c[0] == t["expiry"])
                                           for t in tr[v])
            assert all(t["exit_date"] == next(c[2][2 - kb].day for c in cyc if c[0] == t["expiry"]) for t in tr[v])
        missing = cyc[2][2][1].day                               # the session the engine does not have
        assert set(run["ref"]) == set(B.B19.references()) and sum(len(x) for x in run["ref"].values()) > 20
        assert all(t["entry_date"] != missing for x in run["ref"].values() for t in x)
        assert len(run["chk"]) >= 6
        rep = B.evaluate(run, {k: [] for k in B.B9_REFS})
        assert [x["id"] for x in rep["results"]] == list(B.VARIANTS) and rep["add"] == [] and not rep["proven"]
        assert all(x["screen"] is False for x in rep["results"])  # 24 sessions can never reach 150 trades
        assert '"screen": false' in json.dumps(rep) and rep["cycles"] == 8
        # the data check counts the same sessions and never prices a trade
        assert sorted(d for c in dc for d in c["sessions"]) == sessions
        assert sorted(d for c in dc for d in c["no_front"]) == [missing] and sum(c["complete"] for c in dc) == 8
        for v in (*B.INTRA, *B.POS):
            ready = sorted(d for c in dc for d in c["ready"][v])
            assert ready == [t["entry_date"] for t in tr[v]], v
        assert sorted(x for c in dc for x in c["ts"]) == sorted(run["ts"])
    finally:
        B.iter_cycles, B.TS_HIST = old, old_hist
        shutil.rmtree(os.path.dirname(path), ignore_errors=True)


def t_trial_count_and_clock():
    assert B.N_STUDY == len(B.VARIANTS) == 13 and B.N_LAB == 350_973
    assert B.VARIANTS == ("XCAL-exp", "XCAL_SL50-exp", "XDCAL-exp", "XDIAG-exp", "NW_STR_SL50-exp", "CAL-all",
                          "TSR_STR-all", "TSC_STR-all", "PCAL_K2", "PCAL_K1", "PCAL_K2_T1", "PDIAG_K2", "ON_CAL_T1")
    assert sorted(v for v, (_f, k) in B.INTRA.items() if k == "exp") == ["NW_STR_SL50-exp", "XCAL-exp", "XCAL_SL50-exp",
                                                                        "XDCAL-exp", "XDIAG-exp"]
    m = E.mins
    assert (B.T_IN, B.T_OUT, B.P_IN, B.N_IN, B.N_OUT) == (m("09:20"), m("15:15"), m("10:20"), m("15:15"), m("09:20"))
    assert (B.P_IN, B.T_OUT, B.N_IN, B.N_OUT) == (B9.IN, B9.OUT, B9.ON_IN, B9.ON_OUT)       # regular_batch9's clock
    assert (B.STOP, B.OTM_S, B.OTM_L, B.Z_S, B.Z_L, B.MIN_BARS) == (0.50, 0.005, 0.010, 1.0, 1.5, 300)
    assert (B.FINAL_PF, B.CORR_MAX, B.MIN_FINAL) == (1.10, 0.70, 60)
    assert set(B.HEDGED) == set(B.VARIANTS) - {"NW_STR_SL50-exp", "TSR_STR-all", "TSC_STR-all"}
    assert B.B9_REFS == ("NK_K2", "NK_K3", "R_NAKED", "R_FRI") and set(B.B9_REFS) <= set(B9.VARIANTS) | set(B9.REFS)
    assert B9.VARIANTS["NK_K2"] == ("hold", 2, "naked", 1.0, None)             # what the walker self-check replays


TESTS = [
    ("regular_batch20: the calendar / double calendar / diagonal / next-week plans by hand", t_plans_by_hand),
    ("regular_batch20: every plan, the ratio and the held rules see nothing from the entry minute on",
     t_plans_see_nothing_from_the_entry_minute_on),
    ("regular_batch20: the engine's fills on two expiries by hand (stop, front legs alone, doubled haircut)",
     t_two_expiry_fills_by_hand),
    ("regular_batch20: a late fill keeps the on-time legs", t_late_fills_keep_the_legs),
    ("regular_batch20: the front / next straddle ratio by hand", t_term_structure_ratio_by_hand),
    ("regular_batch20: rich / cheap against the median of the 20 earlier sessions, causal",
     t_term_structure_split_by_hand),
    ("regular_batch20: the held calendars, the one-night rule and the diagonal by hand", t_held_rules_by_hand),
    ("regular_batch20: a held rule needs its cycle, its sessions and an index bar", t_held_rules_need_the_cycle),
    ("regular_batch20: the walker replays regular_batch9's stopped strangle by hand", t_walker_selfcheck_by_hand),
    ("regular_batch20: the size is the engine's sell size (short legs only)", t_size_is_the_engines),
    ("regular_batch20: the references see the engine's own day (front legs, 16 steps)", t_front_view_is_the_engines_day),
    ("regular_batch20: the two-expiry loader on a small vendor-shaped tree (cycles, window, parts)",
     t_loader_on_a_small_tree),
    ("regular_batch20: screen / FINAL / thin FINAL / stress / same-bet / add rule on made-up trades",
     t_add_rule_on_made_up_trades),
    ("regular_batch20: a whole run (parts -> trade tables -> verdicts) on 8 made-up cycles",
     t_run_end_to_end_on_made_up_cycles),
    ("regular_batch20: pre-registered trial count (13), clock and references", t_trial_count_and_clock),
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
