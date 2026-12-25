"""Tests of stratlab/regular_batch16.py on made-up prices (no market data)."""
from datetime import date, timedelta

import numpy as np

from stratlab import regular_batch16 as R

T = 340
DAYS = [(date(2015, 1, 1) + timedelta(days=i)).isoformat() for i in range(T)]


def _flat(n=420):
    P = np.full((n, T), 100.0)
    V = np.repeat((1e9 - np.arange(n) * 1e5)[:, None], T, axis=1)
    return [f"S{k:03d}" for k in range(n)], P.copy(), P.copy(), V, np.full(T, 100.0)


def test_shocks_and_small_gaps():
    names, O, C, V, N = _flat()
    C[3, 300:], O[3, 301:] = 90.0, 90.0                          # large name falls 10 %, then ...
    C[3, 301:], O[3, 302:] = 95.0, 95.0                          # ... bounces the next day
    O[250, 310], C[250, 310] = 95.0, 98.0                        # small company, gap down 5 %, partly filled
    O[410, 310] = 95.0                                           # outside every list
    r = R.run(DAYS, names, O, C, V, [], N)
    a, b = r["CR_DAY"][0], r["CR_5"][0]
    assert (a["symbol"], a["j0"], a["side"]) == ("S003", 301, 1) and a["net"] > 0 and b["j1"] == 306 and b["net"] > 0
    assert [t["symbol"] for t in r["SG_3_8"]] == ["S250"] == [t["symbol"] for t in r["SG_3_8_DN"]] and r["SG_3_8"][0]["net"] > 0
    assert not r["SG_8_15_DN"] and not r["SU_DAY"]


def test_new_listing_rules():
    names, O, C, V, N = _flat(3)
    O[2, :300] = C[2, :300] = np.nan
    O[2, 300], C[2, 300] = 100.0, 105.0
    O[2, 301:], C[2, 301:] = 105.0, 105.0
    C[2, 305:], O[2, 306:] = 120.0, 120.0
    C[2, 320:], O[2, 321:] = 110.0, 110.0
    r = R.run(DAYS, names, O, C, V, [(2, 300, 1.10)], N)
    assert r["IPO_GO"][0]["j0"] == 301 and r["IPO_GO"][0]["j1"] == 306 and not r["IPO_DIP"]
    t = r["IPO_BRK"][0]
    assert (t["j0"], t["j1"]) == (306, 321) and t["net"] < 0


def test_a_listing_is_new_in_every_series():
    e = lambda s, i, v: (s, i, 10.0, 11.0, 0.0, v)
    days = [f"d{k:02d}" for k in range(30)]
    rows = {d: [e("OLD", "INE0", 1e9)] for d in days}
    al = {d: {"INE0": ("EQ", 12.0), "S:OLD": ("EQ", 12.0), "INE2": ("BE", 12.0), "S:TT": ("BE", 12.0)} for d in days}
    rows["d25"] = rows["d25"] + [e("NEW", "INE1", 1e9), e("TT", "INE2", 1e9), e("TINY", "INE3", 1e6)]
    al["d25"] = {**al["d25"], "INE1": ("EQ", 12.0), "INE3": ("EQ", 12.0)}
    assert R.ipos(days, rows, al.get, None) == [(1, 25, 1.2)]
