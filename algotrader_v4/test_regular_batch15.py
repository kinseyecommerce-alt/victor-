"""Tests of stratlab/regular_batch15.py on made-up prices (no market data)."""
import numpy as np

from stratlab import regular_batch15 as R
from stratlab import regular_swing as RS


def _data(n=30, T=700):
    from datetime import date, timedelta
    rng = np.random.default_rng(3)
    c = 100 * np.exp(np.cumsum(rng.normal(0.0004, 0.02, (n, T)), axis=1))
    o = c * (1 + rng.normal(0, 0.005, (n, T)))
    A = {"o": o, "c": c, "h": np.maximum(o, c) * 1.01, "l": np.minimum(o, c) * 0.99, "v": rng.uniform(1e5, 5e5, (n, T))}
    for k in A:
        A[k][0, :300] = np.nan                                           # listed late
    N = {k: x[1:].mean(axis=0) for k, x in A.items()}
    days, d = [], date(2015, 1, 1)
    while len(days) < T:
        if d.weekday() < 5:
            days.append(d.isoformat())
        d += timedelta(days=1)
    return days, [f"S{i:02d}" for i in range(n)], A, N


def test_sma_needs_its_bars():
    x = np.arange(10.0)
    assert np.allclose(R.sma(x, 4)[3:], RS.sma(x, 4)[3:]) and np.isnan(R.sma(x, 4)[:3]).all()
    x[:5] = np.nan
    assert np.isnan(R.sma(x, 4)[7]) and R.sma(x, 4)[8] == 6.5


def test_every_rule_runs_and_restores_the_helpers():
    D = _data()
    keep = RS.sma, RS.SLIP
    assert R.N_STUDY == 19 == len(set(R.VARIANTS))
    n = 0
    for v in R.VARIANTS:
        ts = R.both(*(v, *D))
        n += bool(ts)
        assert all(t["net_2x"] <= t["net"] + 1e-6 or t["qty"] == 0 for t in ts if t.get("side", 1) == 1) or v in R.SWING, v
        assert all(t["symbol"] != "S00" or t["j0"] >= 560 for t in ts), v
    assert n >= 15 and (RS.sma, RS.SLIP) == keep
