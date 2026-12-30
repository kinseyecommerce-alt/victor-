"""python -m stratlab.tests_regular_batch27 - synthetic checks of regular_batch27 (no market data)."""
from datetime import date

import numpy as np

from . import regular_batch24 as B24
from . import regular_batch27 as R


def rows_of(nets):
    """[(day, now net, version net, stopped)] -> study rows for one strategy."""
    same = lambda a: {"net": a, "worse": a - 10, "raw": a + 10, "stopped": False, "credit": 100.0}      # noqa: E731
    return [("vrp_naked", "NIFTY", day, {"now": same(a), "STOP_2": same(a), "STOP_3": same(a),
                                         "STOP_1": {"net": b, "worse": b - 10, "raw": b + 10, "stopped": st, "credit": 100.0}})
            for day, a, b, st in nets]


def main():
    assert R.N_STUDY == 12 and R.N_LAB + R.N_STUDY == 351_135
    assert set(R.RULES) == {"vrp_naked", "vrp_winged", "opt_ic2510", "opt_wcfri"}
    assert all(R.RULES[s] == B24.HOLD_RULES[s] for s in R.RULES), "entries, strikes and sizes are batch 24's rows"
    legs, side = [(20500, "CE", -1), (19500, "PE", -1)], np.array([-1.0, -1.0])
    o = np.full((2, 60), 50.0)
    c = o.copy()
    d0 = date(2024, 1, 4)
    # a quiet cycle: no version differs from the present exit
    g = R.trade(o, c, side, 5, 50, legs, 20000.0, d0)
    assert all(g[v]["net"] == g["now"]["net"] and not g[v]["stopped"] for v in R.STOPS) and g["now"]["out"] == 50
    assert g["now"]["raw"] > g["now"]["net"] > g["now"]["worse"], "raw = before the assumed slippage, worse = twice it"
    # loss of 1.2 credits at the close of bar 10: STOP_1 leaves at bar 11's OPEN, STOP_2 and STOP_3 stay
    c2, o2 = c.copy(), o.copy()
    c2[:, 10] = 110.0
    o2[:, 11] = 104.0
    c2[:, 11:] = 60.0
    o2[:, 12:] = 60.0
    g = R.trade(o2, c2, side, 5, 50, legs, 20000.0, d0)
    assert g["STOP_1"]["stopped"] and g["STOP_1"]["out"] == 11 and not g["STOP_2"]["stopped"] and not g["STOP_3"]["stopped"]
    assert g["STOP_2"]["net"] == g["now"]["net"] > g["STOP_1"]["net"], "the loss came back: the stop sold it"
    # a gap: the first bar after the trigger opens far beyond the limit, and that open is the fill
    o3 = o2.copy()
    o3[:, 11] = 400.0
    g3 = R.trade(o3, c2, side, 5, 50, legs, 20000.0, d0)
    assert g3["STOP_1"]["net"] < 3 * g["STOP_1"]["net"] < 0
    # a loss at exactly the limit counts; a profit never stops
    c4 = c.copy()
    c4[:, 10] = 100.0
    assert R.trade(o, c4, side, 5, 50, legs, 20000.0, d0)["STOP_1"]["stopped"]
    c5 = c.copy()
    c5[:, 10:] = 1.0
    assert not any(R.trade(o, c5, side, 5, 50, legs, 20000.0, d0)[v]["stopped"] for v in R.STOPS)
    # no entry bar, or no credit: no trade
    o6 = o.copy()
    o6[0, 5] = np.nan
    assert R.trade(o6, c, side, 5, 50, legs, 20000.0, d0) is None
    assert R.trade(o, c, np.array([-1.0, 1.0]), 5, 50, [(20500, "CE", -1), (20600, "CE", 1)], 20000.0, d0) is None
    # the judge
    assert R.drawdown([10, -30, 5, -10, 50]) == 35 and R.drawdown([1, 2]) == 0
    assert R.within(80, 100) and not R.within(79, 100) and R.within(-58, -49) and not R.within(-60, -49)
    sess = [f"2024-01-{i:02d}" for i in range(1, 31)]                # discovery: days before sess[21]
    quiet = [(sess[i], 100.0, 100.0, False) for i in range(0, 30, 2)]
    r = R.judge(rows_of(quiet), "STOP_1", sess)
    assert not r["earn_screen"] and not r["guard_screen"] and "final" not in r, "no difference: no FINAL look"
    # a guard: the two bad cycles cost half as much, nothing else changes
    guard = [(d, a, (-200.0 if a < 0 else a), a < 0) for d, a, _b, _s in quiet]
    guard[2] = (sess[4], -400.0, -200.0, True)
    guard[13] = (sess[26], -400.0, -200.0, True)
    r = R.judge(rows_of(guard), "STOP_1", sess)
    assert r["guard_screen"] and r["guards"] and r["stopped"] == 2 and r["stopped_too_early"] == 0
    assert r["worst_stop_in_credits"] == 2.0 and r["final"]["gain"] == 200
    assert not r["earn_screen"], "one better cycle in discovery is no t of 2.5"
    # a stop that only sells losses that came back is neither
    bad = [(d, a, (a - 150.0 if i % 3 == 0 else a), i % 3 == 0) for i, (d, a, _b, _s) in enumerate(quiet)]
    r = R.judge(rows_of(bad), "STOP_1", sess)
    assert not r["earn_screen"] and not r["guard_screen"] and r["stopped_too_early"] == r["stopped"] == 5
    rep = R.evaluate(rows_of(guard), sess)
    assert rep["take"] == {"vrp_naked": "STOP_1"} and rep["n_trials"] == 351_135
    print("regular_batch27: all synthetic checks passed")


if __name__ == "__main__":
    main()
