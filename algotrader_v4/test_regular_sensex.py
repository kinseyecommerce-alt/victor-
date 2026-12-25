"""Tests of the SENSEX option study (synthetic bars only; no real data, no result)."""
import numpy as np

from stratlab import regular_opt_engine as E
from stratlab import regular_sensex as S


def _day(path, sym="SENSEX", day="2026-03-05", dte=0):
    """A session whose index follows `path` (375 closes) and options worth intrinsic + 100."""
    c = np.asarray(path, float)
    o = np.concatenate([[c[0]], c[:-1]])
    spot = {"o": o, "h": np.maximum(o, c), "l": np.minimum(o, c), "c": c}
    st, k0, chain = E.STEP[sym], round(c[0] / E.STEP[sym]) * E.STEP[sym], {}
    for k in range(k0 - 27 * st, k0 + 28 * st, st):
        for typ, sg in (("CE", 1), ("PE", -1)):
            a, b = (np.maximum(sg * (x - k), 0) + 100 for x in (o, c))
            chain[(k, typ)] = {"o": a, "h": np.maximum(a, b), "l": np.minimum(a, b), "c": b}
    return E.Day(sym, day, day, dte, spot, chain)


FALL = 80000 - np.minimum(np.arange(375) * 10.0, 800)                    # 800 points down by 10:35


def test_follow_legs_and_direction():
    d, up = _day(FALL), _day(160000 - FALL)
    t = S.M("10:15")                                                       # the 10:14 close = 79410 -> ATM 79400
    legs = lambda x, k: [(g.strike, g.typ, g.side) for g in S.f_plan(x, k, t).legs]
    assert S.move_side(d, t) == -1 and S.move_side(up, t) == 1
    assert legs(d, "CS") == [(79400, "CE", -1), (80000, "CE", 1)]
    assert legs(d, "DS") == [(79400, "PE", 1), (78800, "PE", -1)]
    assert legs(d, "BUY") == [(79400, "PE", 1)]
    assert legs(d, "RCS") == [(79400, "PE", -1), (78800, "PE", 1)]
    assert legs(up, "CS")[0] == (80600, "PE", -1) and legs(up, "BUY") == [(80600, "CE", 1)]
    assert S.move_side(_day(80000 - np.minimum(np.arange(375) * 5.0, 310)), t) == 0
    assert S.follow("BUY", "10:15")(d)["net"] > 0 > S.follow("RCS", "10:15")(d)["net"]


def test_no_look_ahead():
    t = S.M("10:15")
    later = FALL.copy()
    later[t:] += 3000
    for k in ("CS", "DS", "BUY", "RCS"):
        a, b = (S.f_plan(_day(p), k, t) for p in (FALL, later))
        assert [(g.strike, g.typ, g.side) for g in a.legs] == [(g.strike, g.typ, g.side) for g in b.legs]


def test_sizes_jade_and_doubled_haircut():
    d = _day(FALL)
    assert E.lot_size("SENSEX", S.date(2024, 6, 1)) == 10 and E.lot_size("SENSEX", S.date(2026, 3, 5)) == 20
    assert (E.STEP["NIFTY"], E.MAX_UNITS["NIFTY"]) == (50, 1800)            # the NIFTY engine is untouched
    j = S.s_jade(d)
    assert j["legs"] == [(79100, "PE", -1), (80400, "CE", -1), (80700, "CE", 1)] and j["qty"] % 20 == 0
    h = E.haircut
    for v, (fn, _w) in S.VARIANTS.items():
        t = S.two(fn, d)
        assert t is None or t["net_2x"] < t["net"], v
    assert E.haircut is h and S.two(S.follow("CS", "10:15"), _day(np.full(375, 80000.0))) is None


def test_judge_needs_nifty_and_the_final_window():
    import datetime as D
    days = [((D.date(2024, 1, 5) + D.timedelta(7 * i)).isoformat(), True) for i in range(120)]
    r = np.random.default_rng(1)
    mk = lambda sign: [{"entry_date": d, "net": float(sign * 500 + r.normal(0, 900)), "gross": 0.0, "net_2x": sign * 400.0}
                       for d, _e in days]
    tr = {v: mk(-1) for v in S.VARIANTS}
    for v in ("A_1030", "F_CS_1015", "F_DS_1015"):
        tr[v] = mk(1)
    rep = S.evaluate(days, tr, {**{v: mk(-1) for v in S.MOVES}, "F_CS_1015": mk(1)})
    assert rep["passes"] == ["A_1030", "F_CS_1015"] and set(rep["add"]) == set(rep["passes"])
    assert S.N_STUDY == 35 and rep["n_trials"] == 350867 and S.RO.P.SCREEN_MIN_TRADES["intraday"] == 150
