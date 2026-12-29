"""Tests of stratlab/regular_batch24.py (trailing stops against the present exits) on made-up prices only: no market data, no result."""
import csv
import datetime as dt
import json

import numpy as np
import pytest

import costs
from stratlab import regular_batch9 as B9
from stratlab import regular_batch24 as T
from stratlab import regular_opt_engine as E
from stratlab import regular_options as RO

NAN = np.nan


def _bars(path, wick=0.0):
    """A session whose closes follow `path` (then stay flat): open = the close before, high / low = the bar's ends +- wick."""
    c = np.full(T.NM, float(path[-1]))
    c[:len(path)] = path
    o = np.concatenate([[path[0]], c[:-1]])
    return o, np.maximum(o, c) + wick, np.minimum(o, c) - wick, c


def _mirror(b, base=100.0):
    """The same session upside down (a short's view of a long)."""
    o, h, l, c = b
    return 2 * base - o, 2 * base - l, 2 * base - h, 2 * base - c


def test_trials():
    assert T.N_STUDY == 72 and T.N_LAB + T.N_STUDY == 351099 and len(T.STRATEGIES) == 23
    assert sum(len(T.versions(s)) for s in T.SHARES) == 24 and sum(len(T.versions(s)) for s in T.HOLD_RULES) == 12
    assert [s for r in T.DAY_RULES.values() for s in r if "LEG" not in T.versions(s)] == ["opt_straddle_comb", "opt_jade_exp", "opt_icwide_exp"]


def test_trail_closes_at_the_next_bar():
    b = _bars([100, 101, 102, 103, 102.5, 101.9, 101.0, 100.0])           # best 103 (bar 3) -> stop 101.97, reached in bar 5
    p0, px, own, k, why = T.walk(*b, 1, T.LAST, "TRAIL", 0.01)
    assert (p0, px, k, why) == (100, 101.9, 5, "stop") and own == pytest.approx(103 * 0.99)
    assert T.walk(*b, 1, T.LAST)[1:] == (100, 100, T.LAST, "time")
    s = T.walk(*_mirror(b), -1, T.LAST, "LOCK", 0.01)                     # a short that gains the same way: best 97 -> 97.97, bar 5
    assert s[1:] == (98.1, pytest.approx(97 * 1.01), 5, "stop")
    assert T.walk(*_bars([100, 99.5, 98.9, 101]), 1, T.LAST, "TRAIL", 0.01)[1:4] == (98.9, 99.0, 2)     # from the start: a plain stop


def test_a_bar_never_raises_and_hits_its_own_stop():
    o, h, l, c = _bars([100, 100, 100, 100])
    h[1], l[1] = 105, 99.5                                                # the wide bar: the stop before it was 99, after it 103.95
    p0, px, own, k, why = T.walk(o, h, l, c, 1, T.LAST, "TRAIL", 0.01)
    assert (px, own, k, why) == (100, 100, 2, "stop")                    # the next bar opens below the raised stop: a gap through it


def test_lock_waits_for_its_profit_and_never_gives_up_the_entry():
    down = _bars([100, 98, 95, 90])
    assert T.walk(*down, 1, T.LAST, "LOCK", 0.01)[1:] == (90, 90, T.LAST, "time")                       # never in profit: no stop
    small = _bars([100, 100.9, 99.0, 98.0])
    assert T.walk(*small, 1, T.LAST, "LOCK", 0.01)[4] == "time"
    b = _bars([100, 101, 100.2, 99.9, 97])                                # +1 % -> stop max(99.99, 100) = 100
    assert T.walk(*b, 1, T.LAST, "LOCK", 0.01)[1:] == (99.9, 100.0, 3, "stop")


def test_run_keeps_only_winners():
    lose = _bars([100, 99.5, 99.4, 99.3, 99.2, 99.1, 105])
    assert T.walk(*lose, 1, 5, "RUN", 0.01)[1:] == (99.2, 99.2, 5, "time")
    win = _bars([100, 101, 102, 103, 104, 105, 106, 107, 105.5, 104])      # best 107 -> 105.93, reached in bar 8
    assert T.walk(*win, 1, 5)[1] == 104
    assert T.walk(*win, 1, 5, "RUN", 0.01)[1:] == (105.5, pytest.approx(107 * 0.99), 8, "stop")
    up = _bars(100 + np.arange(370) * 0.01)
    assert T.walk(*up, 1, 5, "RUN", 0.01)[1:4:2] == (pytest.approx(100 + 359 * 0.01), T.LAST)            # out at 15:15 at the latest
    behind = _bars([100, 104, 104, 104, 102, 102, 110])                   # 102 at the normal exit is already behind 104 x 0.99
    assert T.walk(*behind, 1, 5, "RUN", 0.01)[1:] == (102, 102, 5, "time")
    t = _bars([100, 101, 102, 103, 101.5, 101])                            # target 101.5 reached in bar 2; best 103 -> 101.97 in bar 4
    assert T.walk(*t, 1, 15, None, 0, 101.5)[1:] == (101.5, 101.5, 2, "target")
    assert T.walk(*t, 1, 15, "RUN", 0.01, 101.5)[1:] == (101.5, pytest.approx(103 * 0.99), 4, "stop")


def test_stop_before_target_missing_bars_and_late_entries():
    o, h, l, c = _bars([100, 100, 100, 100])
    h[1], l[1] = 102, 98
    assert T.walk(o, h, l, c, 1, 15, "TRAIL", 0.01, 101.5)[2:] == (99.0, 1, "stop")
    assert T.walk(o, h, l, c, 1, 15, None, 0, 101.5)[4] == "target"
    b = [a.copy() for a in _bars([100, 101, 102, 103, 102.5, 101.9, 101.0, 100.0])]
    for a in b:
        a[4:7] = NAN                                                      # bars 4-6 missing: the stop is seen in bar 7, filled in bar 8
    assert T.walk(*b, 1, T.LAST, "TRAIL", 0.01)[1:4:2] == (100, 7)
    for a in b:
        a[8:] = NAN                                                       # nothing afterwards: the last known close
    assert T.walk(*b, 1, T.LAST, "TRAIL", 0.01)[1] == 100 and T.walk(*b, 1, T.LAST)[1] == 100
    b[0][0] = NAN
    assert T.walk(*b, 1, T.LAST) is None
    t = _bars([102, 103, 104])
    assert T.walk(*t, 1, 15, None, 0, 101.0) is None                      # the price is beyond the target before the entry
    assert T.walk(*_bars([100, 101, 102]), 1, T.LAST, i0=1)[0] == 100 and T.walk(*_bars([100, 101]), -1, T.LAST, worse=.005)[0] == 99.5


def _slow(o, h, l, c, side, hold, kind, x):
    """The rule written a second way: every stop level from the bars before it, then the first bar that reaches its level."""
    f = (lambda a: a) if side > 0 else (lambda a: 200 - a)
    O, H, L, C = (f(a) for a in ((o, h, l, c) if side > 0 else (o, l, h, c)))
    if side < 0:                                                          # percent distances are of the real price
        lev = lambda b: 200 - (200 - b) * (1 + x)
        prof = lambda b: 1 - (200 - b) / (200 - O[0])
    else:
        lev = lambda b: b * (1 - x)
        prof = lambda b: b / O[0] - 1
    for k in range(hold):
        best = max([O[0], *H[:k]])
        s = lev(best) if kind == "TRAIL" else (max(lev(best), O[0]) if prof(best) >= x else -1e9)
        if L[k] <= s:
            return f(O[k + 1]), k
    return f(O[hold]), hold


def test_walk_equals_a_second_implementation():
    rng = np.random.default_rng(24)
    n = 0
    for i in range(240):
        path = 100 * np.exp(np.cumsum(rng.normal(0, 0.0012, T.NM)))
        b = _bars(path, wick=0.03)
        for side in (1, -1):
            for kind in ("TRAIL", "LOCK"):
                for x in (0.005, 0.02):
                    w = T.walk(*b, side, T.LAST, kind, x)
                    px, k = _slow(*b, side, T.LAST, kind, x)
                    assert w[1] == pytest.approx(px) and w[3] == k
                    n += w[4] == "stop"
    assert n > 900


def test_money_and_share_day():
    n = T.money(100.0, 102.0, 1, 1e5, 0.0005)
    q, e, z = int(1e5 // 100.05), 100.05, 102 * 0.9995
    assert n == pytest.approx((z - e) * q - costs.round_trip_cost(e * q, z * q, "equity_mis"))
    m = T.money(100.0, 98.0, -1, 1e5, 0.0015, 0.001)
    e, z = 99.85, 98 * 1.0025
    assert m == pytest.approx((e - z) * int(1e5 // e) - costs.round_trip_cost(z * int(1e5 // e), e * int(1e5 // e), "equity_mis"))
    assert T.money(2e5, 2e5, 1, 1e5, 0) is None
    b = np.stack(_bars([97, 97.5, 98, 98.6, 97.2, 97.1, 97]))             # a gap down of 3 %, half of it back in bar 3
    s, sym, day, r = T.share_day((["gap_half", 0.03, "A", 20260303, 1, 100.0], b))
    assert (s, sym, day) == ("gap_half", "A", "2026-03-03") and set(r) == {"now", *T.SH_VERSIONS["gap_half"]}
    assert r["now"]["net"] == T.money(97, 98.5, 1, 5e5, 0.0005) == r["LOCK_1"]["net"]
    assert r["now"]["open_best"] and r["now"]["best"] == pytest.approx(98.6 / 97 - 1) and r["now"]["kept"] == pytest.approx(98.5 / 97 - 1)
    assert r["RUN_1"]["net"] == T.money(97, 97.2, 1, 5e5, 0.0005) and r["RUN_1"]["worse"] < r["RUN_1"]["net"] < r["RUN_1"]["own"]
    assert r["now"]["worse"] == r["now"]["net"] and r["now"]["in05"] < r["now"]["in03"] < r["now"]["net"]
    assert T.share_day((["gap_close", 0.03, "A", 20260303, 1, 100.0], np.full((4, T.NM), 1e6))) is None


DAYS = [20260302 + i for i in range(5)] + [20260309 + i for i in range(5)]
PREV = dict(zip(DAYS[1:], DAYS[:-1]))


def _stamps(day, minutes):
    d = dt.date(day // 10000, day // 100 % 100, day % 100)
    return (d - dt.date(1970, 1, 1)).days * 1440 + T.OPEN_T + np.asarray(minutes)


def _share(opens, closes, days=DAYS, bars=T.NM, vol=1e4):
    """Sessions of one share: flat at the day's open until the last bar, which closes at the day's close."""
    m, p = [], {k: [] for k in "ohlcv"}
    for i, d in enumerate(days):
        n = bars[i] if isinstance(bars, list) else bars
        m.append(_stamps(d, np.arange(n)))
        c = np.full(n, float(opens[i]))
        c[-1] = closes[i]
        for k, a in zip("ohlcv", (np.full(n, float(opens[i])), np.maximum(c, opens[i]), np.minimum(c, opens[i]), c, np.full(n, vol))):
            p[k].append(a)
    return T.sessions_of(np.concatenate(m), {k: np.concatenate(a) for k, a in p.items()})


def test_sessions_and_gap_selection():
    s = _share([100, 102, 97, 100, 100, 125, 100, 100, 100, 100], [100] * 10)
    days, n, last, b = s
    assert days == DAYS and list(n) == [T.NM] * 10 and last[0] == 100 and b["o"].shape == (10, T.NM)
    rows = T.gap_rows("A", s, PREV, True)
    assert [(r[0], r[3], r[4]) for r in rows] == [("gap_half", DAYS[1], -1), ("auc_fade", DAYS[2], 1), ("gap_half", DAYS[2], 1),
                                                 ("gap_close", DAYS[2], 1)]          # exactly 2 % is not "> 2 %"; 25 % is no gap trade
    assert {r[0] for r in T.gap_rows("A", s, PREV, False)} == {"gap_half"}
    short = _share([100, 100, 97] + [100] * 7, [100] * 10, bars=[T.NM, 60, T.NM] + [T.NM] * 7)           # a 60-bar special session
    assert T.gap_rows("A", short, PREV, True) == []                                   # the calendar had a session in between: no trade
    cal = {**PREV, DAYS[2]: DAYS[0]}                                                  # ... unless the calendar left it out as well
    assert [r[3] for r in T.gap_rows("A", short, cal, True)] == [DAYS[2]] * 3


def test_top_ten_a_day():
    rows = [("gap_half", 0.02 + 0.001 * (i % 7), f"S{i:02d}", DAYS[1], 1, 100.0) for i in range(15)]
    rows += [("split_short", 0.0, f"Z{i:02d}", DAYS[1], -1, NAN) for i in range(12)]
    kept = [rows[i] for i in T.top_a_day(rows)]
    gaps = [r for r in kept if r[0] == "gap_half"]
    assert len(gaps) == 10 and sum(r[0] == "split_short" for r in kept) == 12
    assert [r[2] for r in gaps[:4]] == ["S06", "S13", "S05", "S12"] and min(r[1] for r in gaps) >= max(
        r[1] for r in rows if r[0] == "gap_half" and r not in gaps)


def test_split_events_and_sessions(tmp_path):
    head = ["SYMBOL", "SERIES", "EX_DATE", "ACTION_TYPE", "SHARE_FACTOR"]
    rows = [("A", "EQ", "2026-03-04", "split", "2.0"), ("A", "EQ", "2026-03-04", "split", "2.0"), ("A", "EQ", "2026-03-04", "bonus", "5.0"),
            ("B", "EQ", "2026-03-04", "bonus", "1.3333"), ("C", "SM", "2026-03-04", "split", "2.0"), ("D", "EQ", "2026-03-04", "dividend", ""),
            ("E", "EQ", "2026-03-04", "bonus", "1.5")]
    with open(tmp_path / "ca.csv", "w", newline="") as f:
        csv.writer(f).writerows([head, *rows])
    ev = T.split_events(str(tmp_path / "ca.csv"))
    assert ev == {"A": [(20260304, 10.0)], "E": [(20260304, 1.5)]}
    adj = _share([100] * 10, [100] * 10)                                   # Rs 375 crore a day, already adjusted
    got = T.split_rows("A", adj, DAYS, ev["A"])
    assert [r[3] for r in got] == DAYS[3:8] and {(r[0], r[4]) for r in got} == {("split_short", -1)}
    raw = _share([100, 100] + [10] * 8, [100, 100] + [10] * 8, vol=1e5)    # not adjusted: 100 -> 10
    assert [r[3] for r in T.split_rows("A", raw, DAYS, ev["A"])] == DAYS[3:8]
    assert T.split_rows("A", _share([100, 100] + [60] * 8, [100, 100] + [60] * 8, vol=1e5), DAYS, ev["A"]) == []   # neither: not that event
    assert T.split_rows("A", _share([100] * 10, [100] * 10, vol=1), DAYS, ev["A"]) == []                 # hardly traded
    assert len(T.split_rows("A", adj, DAYS, [(20260304, 10.0), (20260305, 2.0)])) == 6                   # overlapping: one short a day
    assert T.split_rows("A", adj, DAYS, [(DAYS[0], 2.0), (20270101, 2.0)]) == []


def _day(ce, pe, sym="NIFTY", spot=25000.0):
    """An expiry session with a flat index; every call / put follows the made-up premium paths."""
    s = np.full(T.NM, spot)
    a = {t: dict(zip("ohlc", _bars(p))) for t, p in (("CE", ce), ("PE", pe))}
    st = E.STEP[sym]
    k0 = int(round(spot / st) * st)
    return E.Day(sym, "2026-03-03", "2026-03-03", 0, {k: s for k in "ohlc"}, {(k0 + i * st, t): a[t] for i in range(-27, 28) for t in a})


def test_overlay_uses_the_engines_own_trailing():
    fn = T.DAY_RULES["NIFTY"]["opt_straddle_exp"][1]
    fall = [100] * 6 + [60] * 5 + [85] * 3 + [60] * 40                      # credit 200: best +80, then +30: given back 50 = 25 %
    d = _day(fall, fall)
    base, real = fn(d), E.simulate
    with T.overlay("LOCK_30"):
        a = fn(d)
    with T.overlay("LOCK_50"):
        b = fn(d)
    with T.overlay("LEG"):                                                 # the stop falls from 150 to 110: 85 does not reach it
        c = fn(d)
    assert base["reason"] == "time" and base["net"] == b["net"] == c["net"]
    assert a["reason"] == "trail" and a["exit_m"] == 12 and a["net"] < base["net"]
    up = [100] * 6 + [60] * 5 + [120] * 3 + [20] * 40
    d = _day(up, up)
    with T.overlay("LEG"):
        c = fn(d)
    assert fn(d)["reason"] == "time" and c["reason"] == "leg_stop" and c["exit_m"] == 11
    with pytest.raises(RuntimeError), T.overlay("LOCK_30"):
        raise RuntimeError
    assert E.simulate is real
    plan = E.Plan(5, 360, RO.straddle(d, 5, None) + [E.Leg(25500, "CE", 1, stop=0.5)])
    with T.overlay("LEG"):
        E.simulate(d, plan)
    assert not any(g.trail_1to1 for g in plan.legs) and plan.trail is None    # the caller's plan is never changed


def test_every_day_rule_runs_with_every_version():
    rng = np.random.default_rng(5)
    for sym, rules in T.DAY_RULES.items():
        ce, pe = (np.maximum(0.5, 100 * np.exp(np.cumsum(rng.normal(-0.003, 0.03, T.NM)))) for _ in "ab")
        d = _day(ce, pe, sym, 25000.0 if sym == "NIFTY" else 80000.0)
        for s, (_when, fn, _leg) in rules.items():
            for v in ("now", *T.versions(s)):
                with T.overlay(v):
                    t = T.SX.two(fn, d)
                assert t is None or t["net_2x"] < t["net"]
            assert t is not None or s == "opt_st30_sell"                     # a flat index gives no Supertrend signal


def test_hold_walk():
    n = 40
    c = np.stack([np.concatenate([[100, 80, 60, 50, 60, 66, 70], np.full(n - 7, 20.0)])] * 2)
    o = np.concatenate([np.full((2, 1), 100.0), c[:, :-1]], axis=1)
    side = np.array([-1.0, -1.0])
    ent, out, x = T.hold_walk(o, c, side, 0, 30, 1.0)
    assert (list(ent), list(out), x) == ([100, 100], [20, 20], 30)
    ent, out, x = T.hold_walk(o, c, side, 0, 30, 1.0, T.LOCKS["LOCK_30"])       # credit 200, best 100; 30 given back at bar 5 (66 + 66)
    assert (list(out), x) == ([66, 66], 6)
    assert T.hold_walk(o, c, side, 0, 30, 1.0, T.LOCKS["LOCK_50"])[2] == 7        # best = 50 %, 20 % given back at bar 6
    c2 = c.copy()
    c2[:, 1:4] = 90                                                       # best 10 %: no lock before the fall to 20
    assert T.hold_walk(o, c2, side, 0, 30, None, T.LOCKS["LOCK_30"])[2] == 30
    o3 = o.copy()
    o3[0, 6] = NAN                                                        # no bar at the fill minute: the last known close
    assert list(T.hold_walk(o3, c, side, 0, 30, 1.0, T.LOCKS["LOCK_30"])[1]) == [66, 66]
    assert T.hold_walk(np.full((2, n), NAN), c, side, 0, 30) is None
    loss = np.stack([np.concatenate([[100, 60, 210], np.full(n - 3, 50.0)])] * 2)
    lo = np.concatenate([np.full((2, 1), 100.0), loss[:, :-1]], axis=1)
    assert T.hold_walk(lo, loss, side, 0, 30, 1.0, T.LOCKS["LOCK_50"])[2] == 3 == B9.walk(lo, loss, side, 0, 30, 1.0)[2]


def test_legs_and_option_money():
    assert T.legs_of("ic2510", 25010.0, 400.0) == [(25300, "CE", -1), (24700, "PE", -1), (25550, "CE", 1), (24450, "PE", 1)]
    assert T.legs_of("naked", 25010.0, 400.0) == B9.legs_of("naked", 25010.0, 400.0)
    n1 = T.option_net(np.array([-1.0]), [100.0], [40.0], 65)
    assert n1 == pytest.approx((99.0 - 40.4) * 65 - costs.round_trip_cost(40.4 * 65, 99.0 * 65, "option"), abs=0.01)
    assert T.option_net(np.array([-1.0]), [100.0], [40.0], 65, 2) < n1 and T.option_net(np.array([1.0]), [1.0], [0.0], 65) < -65


def _rows(gain, s="gap_close", n=200, base=100.0):
    day0 = dt.date(2024, 1, 1)
    days = [(day0 + dt.timedelta(days=i)).isoformat() for i in range(n)]
    out = []
    for i, d in enumerate(days):
        now = {k: base for k in ("net", "worse", "own", "late", "in03", "in05")} | {"best": .02, "kept": .01, "open_best": i % 4 == 0}
        out.append((s, "A", d, {"now": now, **{v: {k: base + gain(v, i) for k in ("net", "worse", "own", "late", "in03", "in05")}
                                              for v in T.versions(s)}}))
    return days, out


def test_judge_and_one_version_per_strategy():
    noise = np.random.default_rng(1).normal(0, 20, 200)
    g = {"TRAIL_1": lambda i: 10 + noise[i], "TRAIL_2": lambda i: 15 + noise[i], "TRAIL_3": lambda i: (30 if i < 140 else -30) + noise[i],
         "LOCK_1": lambda i: -10 + noise[i], "LOCK_2": lambda i: (30 if i < 70 else -5) + noise[i], "LOCK_3": lambda i: 0.0}
    days, rows = _rows(lambda v, i: g[v](i))
    rep = T.evaluate(rows, {"gap_close": days})
    r = rep["strategies"]["gap_close"]["versions"]
    assert {v for v in r if r[v]["screen"]} == {"TRAIL_1", "TRAIL_2", "TRAIL_3"} and rep["take"] == {"gap_close": "TRAIL_2"}
    assert r["TRAIL_3"]["final_gain"] < 0 and not r["TRAIL_3"]["passes"] and "final_gain" not in r["LOCK_1"] and "final_gain" not in r["LOCK_2"]
    assert r["LOCK_3"]["t"] == 0 and r["LOCK_3"]["changed"] == 0 and r["TRAIL_1"]["changed"] == 200
    now = rep["strategies"]["gap_close"]["now"]
    assert now["trades"] == 200 and now["open_was_best"] == 0.25 and now["net_open_was_best"] == 5000 and now["kept_pct"] == 1.0
    assert rep["n_trials"] == 351099 and set(rep["strategies"]) == {"gap_close"}
    for r_ in rows:
        r_[3]["TRAIL_2"]["worse"] = 50.0                                   # better only while the fills are perfect
    assert T.evaluate(rows, {"gap_close": days})["take"] == {"gap_close": "TRAIL_1"}


# ------------------------------------------------------------------------------------------- the whole study on a made-up data source
def _source(root, sessions=14):
    pa, pq = pytest.importorskip("pyarrow"), pytest.importorskip("pyarrow.parquet")
    import pandas as pd
    from validated_data import UNIVERSE
    rng = np.random.default_rng(9)
    days, d = [], dt.date(2026, 3, 2)
    while len(days) < sessions:
        if d.weekday() < 5:
            days.append(d)
        d += dt.timedelta(days=1)
    ymd = [int(x.strftime("%Y%m%d")) for x in days]
    (root / "min").mkdir(parents=True)
    a, b = sorted(UNIVERSE)[:2]
    recs = []
    for sym in sorted([a, b, "NIFTY", "ZZSPLIT", "ZZOTHER"]):
        px = 100.0
        for i, x in enumerate(ymd):
            o0 = px * (1 + (0.03 if (i + (sym == b)) % 3 == 0 else -0.025 if sym in (a, b) else 0.0)) if i and sym != "NIFTY" else px
            if sym == "ZZSPLIT" and i:
                o0 = px
            c = o0 * np.exp(np.cumsum(rng.normal(0, 0.001, T.NM)))
            o = np.concatenate([[o0], c[:-1]])
            recs.append(pd.DataFrame({"symbol": sym, "timestamp": pd.to_datetime((_stamps(x, np.arange(T.NM)) - 330) * 60, unit="s", utc=True),
                                      "open": o, "high": np.maximum(o, c), "low": np.minimum(o, c), "close": c, "volume": 10000}))
            px = float(c[-1])
    df = pd.concat(recs)
    sc = pa.schema([("symbol", pa.string()), ("timestamp", pa.timestamp("us", "UTC")), *((k, pa.float32()) for k in ("open", "high", "low", "close")),
                    ("volume", pa.int64())])
    pq.write_table(pa.Table.from_pandas(df, schema=sc, preserve_index=False), root / "min" / "m0.parquet", row_group_size=8000)
    v = pd.DataFrame({"symbol": "INDIA VIX", "timestamp": pd.to_datetime([dt.datetime(x.year, x.month, x.day) for x in [dt.date(2026, 2, 27), *days]], utc=True)
                      - pd.Timedelta(minutes=330), "close": 15.0})
    v.to_parquet(root / "day.parquet")
    (root / "nifty200.csv").write_text(f"Company Name,Symbol\nx,{a}\ny,{b}\nz,NOTHERE\n")
    (root / "mis.json").write_text(json.dumps([{"tradingsymbol": "ZZSPLIT", "mis_multiplier": 5.0}, {"tradingsymbol": "ZZOTHER", "mis_multiplier": 1.0}]))
    ex = days[3].isoformat()
    (root / "nse_corporate_actions.csv").write_text(
        "SYMBOL,SERIES,EX_DATE,ACTION_TYPE,SHARE_FACTOR\n" + "".join(f"{s},EQ,{ex},split,2.0\n" for s in ("ZZSPLIT", "ZZOTHER")))
    for sym, spot, st, exps in (("NIFTY", 25000.0, 50, (days[3], days[8], days[13])), ("SENSEX", 80000.0, 100, (days[5], days[11]))):
        (root / "opt" / "index").mkdir(parents=True, exist_ok=True)
        (root / "opt" / "options" / sym).mkdir(parents=True)
        bars = {}
        for x in days:
            c = spot * np.exp(np.cumsum(rng.normal(0, 0.0006, T.NM)))
            bars[x], spot = np.concatenate([[spot], c]), float(c[-1])
        ts = lambda x: pd.Timestamp(x.isoformat() + " 09:15", tz="Asia/Kolkata") + pd.to_timedelta(np.arange(T.NM), unit="min")
        frame = lambda x, p, **kw: pd.DataFrame({"timestamp": ts(x), "open": p[:-1], "high": np.maximum(p[:-1], p[1:]), "low": np.minimum(p[:-1], p[1:]),
                                                 "close": p[1:], "trading_day": x.isoformat(), **kw})
        pd.concat([frame(x, p) for x, p in bars.items()]).to_parquet(root / "opt" / "index" / f"{sym}.parquet")
        for e in exps:
            part = []
            for x in [x for x in days if x <= e][-6:]:
                p = bars[x]
                k0 = int(round(p[0] / st) * st)
                left = (e - x).days + 1 - np.arange(T.NM + 1) / T.NM
                for k in range(k0 - 30 * st, k0 + 31 * st, st):
                    for typ, sg in (("CE", 1), ("PE", -1)):
                        val = np.maximum(sg * (p - k), 0) + 0.004 * p * np.sqrt(left + 1e-9) * np.exp(-((p - k) / (0.012 * p)) ** 2) + 0.5
                        part.append(frame(x, val, strike=k, option_type=typ))
            pd.concat(part).to_parquet(root / "opt" / "options" / sym / f"{e.isoformat()}.parquet")
    return a, b, ymd


def test_whole_study_on_made_up_data(tmp_path):
    a, b, ymd = _source(tmp_path / "src")
    src, work = str(tmp_path / "src"), str(tmp_path / "work")
    rep = T.prepare(src, work, 2)
    assert rep["sessions"] == 14 and "NOTHERE" in rep["gap shares not in the data"] and rep["split or bonus events"] == 1
    assert rep["trades"]["split_short"] == 5 and all(rep["trades"][s] > 3 for s in T.SHARES)
    meta = json.load(open(work + "/rows.json"))
    assert {r[2] for r in meta["rows"] if r[0] == "split_short"} == {"ZZSPLIT"} and {r[2] for r in meta["rows"]} == {a, b, "ZZSPLIT"}
    assert meta["cal"] == ymd
    rep, rows = T.run(src, work, 2)
    st = rep["strategies"]
    assert set(T.SHARES) <= set(st) and {"vrp_naked", "vrp_winged", "opt_ic2510", "opt_strangle_k2", "opt_strangle_k3", "opt_wcfri"} <= set(st)
    assert st["opt_straddle_exp"]["now"]["trades"] == 3 and st["opt_sensex_1030"]["now"]["trades"] == 2 and st["vrp_naked"]["now"]["trades"] == 3
    assert rep["sessions"]["opt_straddle_exp"][3] == 14 and rep["sessions"]["opt_sensex_1030"][3] == 12
    json.dumps({"report": rep, "rows": rows})
    # the split into runs of expiries changes nothing: the straddle's own function on the plain session iterator gives the same nets
    want = {d.day: T.SX.two(RO.s_str("09:20", 0.50), d)["net"] for d in E.iter_days(src + "/opt", "NIFTY", 16) if d.dte == 0}
    assert {r[2]: r[3]["now"]["net"] for r in rows if r[0] == "opt_straddle_exp"} == want
    # and the present exits of the strangles held to expiry are batch 9's own trades
    sess, jobs = B9.jobs_of(src + "/opt", work + "/vix.json")
    ref = [B9.cycle(j) for j in jobs]
    for s, v in (("vrp_naked", "R_NAKED"), ("opt_wcfri", "R_FRI"), ("opt_strangle_k2", "NK_K2"), ("opt_strangle_k3", "NK_K3")):
        assert {r[2]: r[3]["now"]["net"] for r in rows if r[0] == s} == {t["entry_date"]: t["net"] for c in ref for t in c[v]}, s
        assert {r[2]: r[3]["now"]["worse"] for r in rows if r[0] == s} == {t["entry_date"]: t["net_2x"] for c in ref for t in c[v]}, s
