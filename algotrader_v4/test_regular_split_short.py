"""Tests of stratlab/regular_split_short.py on made-up prices (no market data)."""
from stratlab import regular_split_short as R
from test_regular_batch17 import DAYS, _world


def test_short_after_a_split():
    def e(k, j, r):
        if k == 3 and j >= 300:
            r[1:5] = [50.0, 50.5, 49.5, 50.0]
        if k == 3 and j == 301:
            r[1:5] = [50.0, 50.0, 48.0, 48.0]
        return r
    names, A, _BE, G = _world(e)
    r = R.run(DAYS, names, A, G)
    assert [(t["j0"], t["j1"], t["side"]) for t in r["SP_D1"]] == [(301, 301, -1)] and r["SP_D1"][0]["net"] > 3000
    assert [t["j0"] for t in r["SP_D0"]] == [300] and [t["j0"] for t in r["SP_D1_5"]] == [301, 302, 303, 304, 305]
    assert len(r["SP_D1_5_L"]) == 5
