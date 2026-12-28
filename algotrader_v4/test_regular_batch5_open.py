"""The opening-price check on regular batch 5's trades (stratlab/regular_batch5_open.py): a diagnostic, no rule."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import numpy as np  # noqa: E402

from stratlab import regular_batch5 as B5  # noqa: E402
from stratlab import regular_batch5_open as O  # noqa: E402


def _panel():
    #            session 0      1      2
    o = np.array([[100.0, 100.0, 100.0], [50.0, 50.0, 50.0]])
    h = np.array([[101.0, 103.0, 100.05], [50.0, 52.0, 51.0]])
    l = np.array([[99.95, 97.0, 96.0], [48.0, 49.0, 49.98]])
    return o, h, l


def test_open_best_split_and_worse_entries():
    o, h, l = _panel()
    row = {"AAA": 0, "BBB": 1}
    trades = [
        {"symbol": "AAA", "j0": 0, "side": 1, "qty": 10, "net": 80.0, "entry_date": "2020-01-01"},    # long, open = low
        {"symbol": "AAA", "j0": 1, "side": 1, "qty": 10, "net": -30.0, "entry_date": "2020-01-02"},   # long, low far below
        {"symbol": "AAA", "j0": 2, "side": -1, "qty": 10, "net": 40.0, "entry_date": "2021-06-01"},   # short, open = high
        {"symbol": "BBB", "j0": 1, "side": -1, "qty": 20, "net": -10.0, "entry_date": "2021-06-02"},  # short, high above
        {"symbol": "BBB", "j0": 2, "side": 1, "qty": 20, "net": 5.0, "entry_date": "2021-06-03"},     # long, open = low
    ]
    r = O.open_check(trades, o, h, l, row, cut="2021-01-01")
    assert r["all"] == {"trades": 5, "net": 85.0, "pf": 3.125, "avg": 17.0}
    assert r["final"]["trades"] == 3 and r["final"]["net"] == 35.0
    assert (r["open_best"]["trades"], r["open_best"]["net"]) == (3, 125.0)
    assert r["open_best"]["share_of_trades"] == 0.6 and r["open_best"]["share_of_net"] == round(125.0 / 85.0, 4)
    assert (r["open_not_best"]["trades"], r["open_not_best"]["net"]) == (2, -40.0)
    # 0.5 % worse: each trade loses open x qty x 0.005 = 5.0 (AAA) / 5.0 (BBB: 50 x 20 x 0.005)
    w = r["worse_entry"]["0.5%"]
    assert w["all"]["net"] == 85.0 - 5 * 5.0 and w["final"]["net"] == 35.0 - 3 * 5.0
    assert (w["years_positive"], w["years"]) == (2, 2)
    assert set(r["worse_entry"]) == {"0.1%", "0.2%", "0.3%", "0.5%"}


def test_it_reads_the_study_and_changes_nothing_in_it():
    assert O.VARIANTS == ("GF3_8", "GF2_5", "GF1_3") and all(v in B5.VARIANTS for v in O.VARIANTS)
    assert O.BEST_TOL == 0.001 and O.WORSE == (0.001, 0.002, 0.003, 0.005)
    assert O.stats([]) == {"trades": 0, "net": 0, "pf": None, "avg": None}
