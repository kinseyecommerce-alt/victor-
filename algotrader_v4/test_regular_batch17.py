"""Tests of stratlab/regular_batch17.py on made-up prices (no market data)."""
from datetime import date, timedelta

import numpy as np

from stratlab import regular_batch17 as R

DAYS = [d.isoformat() for d in (date(2015, 1, 1) + timedelta(days=i) for i in range(480)) if d.weekday() < 5]
T = len(DAYS)


def _world(edit=lambda k, j, r: r, n=30):
    """rows_of(day): n flat companies at 100, value falling with the number; edit() changes one row."""
    at = {d: j for j, d in enumerate(DAYS)}

    def rows(d):
        out = []
        for k in range(n):
            r = edit(k, at[d], ["EQ", 100.0, 101.0, 99.0, 100.0, 1e9 - k * 1e6, 1e4])
            if r:
                out.append((f"S{k:02d}", f"INE{k:02d}", *r))
        return out
    return R.panel(DAYS, rows)


def test_split_is_bought_next_open_and_adjusted():
    def e(k, j, r):
        if k == 3 and j >= 300:
            r[1:5] = [50.0, 50.5, 49.5, 50.0] if j < 303 else [55.0, 55.5, 54.5, 55.0]
        return r
    names, A, BE, G = _world(e)
    assert abs(A["c"][3, 310] - 110) < 1e-9
    r = R.run(DAYS, names, A, BE, G)
    t = r["SPLIT_5"][0]
    assert (t["symbol"], t["j0"], t["j1"], len(r["SPLIT_5"])) == ("S03", 301, 306, 1) and t["net_raw"] > 9000 and t["net"] < t["net_raw"]


def test_surveillance_release_and_slots():
    names, A, BE, G = _world(lambda k, j, r: (["BE"] + r[1:]) if k < 14 and 290 <= j < 300 else r)
    r = R.run(DAYS, names, A, BE, G)["T2T_20"]
    assert len(r) == R.SLOTS and {(t["j0"], t["j1"]) for t in r} == {(301, 321)} and r[0]["symbol"] == "S00"


def test_day_rules_use_only_the_past():
    def e(k, j, r):
        if k == 5 and j == 300:
            r[1:5] = [100.0, 100.0, 95.0, 95.0]                       # falls 5 %, closes at its low
        if k == 5 and j > 300:
            r[1:5] = [95.0, 97.0, 95.0, 97.0]
        if k == 7 and j == 310:
            r[1:5], r[6] = [100.0, 105.0, 100.0, 104.0], 1e5          # retail rush
        return r
    r = R.run(DAYS, *_world(e))
    assert [(t["symbol"], t["j0"], t["j1"]) for t in r["CLV_DAY"]] == [("S05", 301, 301)] and r["CLV_DAY"][0]["net"] > 0
    assert [(t["symbol"], t["j0"], t["side"]) for t in r["SMALLTKT_DAY"]] == [("S07", 311, -1)]
    assert not any(t["symbol"] == "S05" and t["j0"] == 300 for t in r["INTRA_S"])
    assert any(t["symbol"] == "S05" and t["j0"] == 301 for t in r["INTRA_S"])


def test_weekly_reversal_starts_on_the_first_session_of_a_week():
    r = R.run(DAYS, *_world())["REV_W"]
    assert {date.fromisoformat(t["entry_date"]).weekday() for t in r[10:]} == {0} and all(t["j1"] - t["j0"] == 5 for t in r[10:])
