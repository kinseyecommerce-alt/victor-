"""Tests of stratlab/regular_momrot_pit.py on made-up files (no market data)."""
import numpy as np
import pytest

from stratlab import regular_momrot_pit as P


def test_panel_follows_renames_and_removes_splits():
    D = {"a": [("OLD", "INE1", 100, 100, 0, 5)], "b": [("NEW", "INE1", 51, 50, 100, 5)], "c": [("NEW", "INE2", 45, 40, 50, 5)]}
    names, O, C, V = P.panel(list("abc"), D.get)
    assert names == ["NEW"] and np.allclose(C[0], [100, 100 * 50 / 51, 100 * 40 / 51]) and O[0, 1] == pytest.approx(100)


def test_list_is_known_at_entry_and_top_momentum_is_bought():
    from datetime import date, timedelta
    days = [(date(2015, 1, 1) + timedelta(days=i)).isoformat() for i in range(420)]
    n = 30
    C = np.array([100 * (1 + 0.0002 * k) ** np.arange(420) for k in range(n)])
    V = np.array([np.full(420, 1000.0 - k) for k in range(n)])
    a = P.months(days)[0]
    assert P.the_list(C, V, a, 10, 20) == list(range(10, 20))
    V2 = V.copy()
    V2[25, a:] = 1e9                                                     # tomorrow's volume must not matter
    assert P.the_list(C, V2, a, 10, 20) == list(range(10, 20))
    tr, odd = P.run(days, [f"S{k:02d}" for k in range(n)], C.copy(), C, V, 0, 30)
    m = [t for t in tr if t["entry_date"] == days[a]]
    assert sorted(t["symbol"] for t in m) == [f"S{k}" for k in range(20, 30)] and odd == 0 and sum(t["net"] for t in m) > 0
    O = C.copy()
    b = P.months(days)[1]
    O[29, b:], C[29, b:] = np.nan, np.nan                                # the company vanishes: half the last close
    t = next(t for t in P.run(days, [f"S{k:02d}" for k in range(n)], O, C, V, 0, 30)[0] if t["symbol"] == "S29")
    assert t["net_raw"] < -40000
