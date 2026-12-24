"""Tests of stratlab/regular_batch14.py on made-up prices (no market data)."""
import numpy as np
import pytest

from stratlab import regular_batch14 as R
from stratlab import regular_batch9 as B9

DAYS = [f"2020-{1 + i // 28:02d}-{1 + i % 28:02d}" for i in range(300)]


def _flat(n, T=300, p=100.0):
    return {k: np.full((n, T), p) for k in "ohlcv"}


def test_count_and_booking():
    assert R.N_STUDY == 15 and len(R.PAIRS) == 18
    t = R.book(DAYS, "X", 0, 100.0, 1, 90.0, -1, 0.001, "equity_mis", 1e5)
    assert t["qty"] == 1000 and t["gross"] == pytest.approx(1000 * (99.9 - 90.09)) and t["net_2x"] < t["net"] < t["gross"]
    assert R.book(DAYS, "X", 0, 2e5, 1, 2e5, 1, 0.001, "equity_mis", 1e5) is None


def test_mid_gap_fade():
    A = _flat(2)
    N = {k: np.full(300, 100.0) for k in "ohlcv"}
    A["o"][0, 270], A["h"][0, 270], A["c"][0, 270] = 105.0, 109.0, 102.0        # gap up 5 %: short, reaches the 3 % stop
    A["o"][1, 280], A["l"][1, 280], A["c"][1, 280] = 97.5, 97.0, 99.0           # gap down 2.5 %: long
    A["o"][:, 271], A["o"][:, 281] = A["c"][:, 270], A["c"][:, 280]
    r = R.run_mid(DAYS, ["A", "B"], A, N)
    a, s = r["MG3_8"][0], r["MG3_8_SL3"][0]
    assert a["side"] == -1 and a["net"] > 0 > s["net"] and s["exit"] == pytest.approx(105 * 1.03 * 1.001)
    assert [t["symbol"] for t in r["MG2_3"]][:1] == ["B"] and r["MG2_3"][0]["side"] == 1 and not r["MG8_15"]


def test_income_legs():
    assert R._legs("CC_SD1", 25000, 400) == [(25400, "CE", -1)] and R._legs("CSP_SD05", 25000, 400) == [(24800, "PE", -1)]
    assert R._legs("CSP_TR", 25000, 400, -1) == [] and R._legs("CSP_TR", 25000, 400, 1) == [(24800, "PE", -1)]
    assert R._legs("naked", 25000, 400) == [(25400, "CE", -1), (24600, "PE", -1)] and R._LEGS is not R._legs
    assert B9.N_STUDY == 21


def test_etf_shop_buys_the_dip_and_sells_at_six_percent():
    A = _flat(2)
    A["c"][1, 265:270] = 95.0
    A["o"][1, 266:270] = 95.0
    A["c"][1, 270:] = A["o"][1, 271:] = 101.0
    A["o"][1, 270] = 95.0
    r = R.run_etf(DAYS, ["NIFTYBEES", "X"], A)["ETF_SHOP"]
    t = r[0]
    assert (t["symbol"], t["j0"], t["j1"]) == ("X", 266, 271) and t["net"] == t["net_raw"] > 0


def test_pair_fades_the_wide_side_and_is_neutral():
    rng = np.random.default_rng(1)
    P = {s: {"o": np.full(300, 100.0), "c": 100 + rng.normal(0, 0.05, 300)} for s in {x for p in R.PAIRS for x in p}}
    P["TCS"]["c"][270], P["TCS"]["o"][271], P["TCS"]["c"][271] = 104.0, 104.0, 100.0
    r = R.run_pairs(DAYS, P)
    d = [t for t in r["PAIR_DAY"] if t["symbol"] == "TCS/INFY"]
    assert d[0]["entry_date"] == DAYS[271] and d[0]["side"] == -1 and d[0]["net"] > 0
    z = [t for t in r["PAIR_60"] if t["symbol"] == "TCS/INFY" and t["entry_date"] == DAYS[271]]
    assert z and z[0]["side"] == -1 and z[0]["net"] > 0
