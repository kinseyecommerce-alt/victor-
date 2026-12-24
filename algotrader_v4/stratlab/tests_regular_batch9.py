"""python -m stratlab.tests_regular_batch9 - synthetic checks of regular_batch9 (no market data)."""
import numpy as np

from . import regular_batch9 as R


def main():
    assert R.N_STUDY == 21
    # strikes: at or beyond the distance, wings strictly further out
    ic = R.legs_of("ic", 20010.0, 200.0)
    assert ic == [(20250, "CE", -1), (19800, "PE", -1), (20350, "CE", 1), (19700, "PE", 1)], ic
    assert R.legs_of("ic", 20000.0, 1.0)[2][0] > R.legs_of("ic", 20000.0, 1.0)[0][0]
    assert R.legs_of("trend", 20000.0, 200.0, 1) == [(19900, "PE", -1), (19800, "PE", 1)]
    assert R.legs_of("trend", 20000.0, 200.0, -1) == [(20100, "CE", -1), (20200, "CE", 1)]
    assert R.legs_of("trend", 20000.0, 200.0, 0) == []
    side = np.array([-1.0, -1.0])
    o = np.full((2, 50), 100.0)
    c = o.copy()
    # stop: a close at bar 10 doubles the premium -> out at bar 11's OPEN, never at the trigger bar
    c[:, 10] = 210.0
    o[:, 11] = 190.0
    ent, out, x = R.walk(o, c, side, 5, 40, stop=1.0)
    assert x == 11 and (out == 190.0).all() and (ent == 100.0).all()
    # nothing after the exit, or before the entry, changes a trade
    o2, c2 = o.copy(), c.copy()
    o2[:, 12:], c2[:, 11:], o2[:, :5], c2[:, :5] = 7.0, 7.0, 9.0, 9.0
    assert R.walk(o2, c2, side, 5, 40, stop=1.0)[2] == 11
    # target, time exit, missing bars
    c3 = np.full((2, 50), 100.0)
    c3[:, 20:] = 45.0
    assert R.walk(o, c3, side, 5, 40, target=0.5)[2] == 21
    o4 = np.full((2, 50), 100.0)
    o4[0, 40] = np.nan
    c4 = np.full((2, 50), 100.0)
    c4[0, 30:] = np.nan
    c4[0, 29] = 33.0
    _e, out, x = R.walk(o4, c4, side, 5, 40)
    assert x == 40 and out[0] == 33.0 and out[1] == 100.0
    o4[1, 5] = np.nan
    assert R.walk(o4, c4, side, 5, 40) is None
    from datetime import date
    q = R.size(ic, [50, 50, 30, 30], 20010.0, date(2026, 3, 2))
    assert q % R.E.lot_size("NIFTY", date(2026, 3, 2)) == 0 and (100 - 40) * q <= 100000
    print("tests_regular_batch9: all passed")


if __name__ == "__main__":
    main()
