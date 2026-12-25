"""Tests of regular batch 12 (synthetic bars only; no real data, no result)."""
import numpy as np

from stratlab import regular_batch4 as B4
from stratlab import regular_batch9 as B9
from stratlab import regular_opt_engine as E
from stratlab import regular_sensex2 as S
from test_regular_sensex import _day


def test_rules_and_nifty_untouched():
    assert S.N_STUDY == 10 and B4.PREM_FAR["NIFTY"] == 10.0 and B4.PREM_FAR["SENSEX"] == 30.0
    assert B9.STEP == 50 and E.MAX_UNITS["NIFTY"] == 1800
    legs = [(g.strike, g.typ, g.side, g.stop) for g in B4.p_strg05(_day(np.full(375, 80000.0))).legs]
    assert legs == [(80400, "CE", -1, 0.5), (79600, "PE", -1, 0.5)]


def test_no_look_ahead():
    a, b = np.full(375, 80000.0), np.full(375, 80000.0)
    b[S.E.mins("09:20"):] += 900
    for fn in (B4.p_strg05, B4.p_prem10):
        x, y = ([(g.strike, g.typ) for g in fn(_day(p)).legs] for p in (a, b))
        assert x == y


def test_week_correlation():
    a = [{"entry_date": f"2026-0{m}-05", "net": n} for m, n in ((1, 5), (2, -3), (3, 4))]
    b = [{"entry_date": f"2026-0{m}-06", "net": -n["net"]} for m, n in zip((1, 2, 3), a)]
    assert S.week_corr(a, a, "2026-01-01") == 1.0
    assert S.week_corr(a, [], "2026-01-01") is None and S.week_corr(a, b, "2026-01-01") < 0
