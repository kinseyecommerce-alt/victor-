"""Tests of regular batch 13 (synthetic bars only; no real data, no result)."""
import os

import numpy as np
import pandas as pd

from stratlab import regular_stockopt as S


def _file(root, paths, expiry, sym="ABC"):
    """A monthly file: {day: 375 stock prices}; options worth intrinsic + 20."""
    rows = []
    for d, p in paths.items():
        t0 = pd.Timestamp(f"{d} 09:15", tz="Asia/Kolkata")
        o = np.concatenate([[p[0]], p[:-1]])
        for k in range(900, 1110, 10):
            for typ, sg in (("CE", 1), ("PE", -1)):
                a, b = (np.maximum(sg * (x - k), 0) + 20.0 for x in (o, p))
                rows.append(pd.DataFrame({"timestamp": [t0 + pd.Timedelta(minutes=i) for i in range(375)], "open": a,
                                          "high": np.maximum(a, b), "close": b, "volume": 10, "trading_day": d,
                                          "strike": k, "option_type": typ}))
    os.makedirs(root / sym, exist_ok=True)
    f = root / sym / f"{expiry}.parquet"
    pd.concat(rows).to_parquet(f)
    return str(f)


FLAT = np.full(375, 1000.0)


def _nets(rows):
    return {v: r["net"] for v, _d, _s, _k, r in rows}


def test_calm_moving_and_gap_days(tmp_path):
    fall = 1000 - np.clip(np.arange(375) - 75, 0, 60) * 1.0                 # 6 % down from 10:30
    f = _file(tmp_path, {"2026-01-22": FLAT, "2026-01-23": FLAT, "2026-01-27": fall}, "2026-01-27")
    rows = S.stock_month((f, "2026-01-22"))
    calm = _nets([r for r in rows if r[1] == "2026-01-23"])
    last = _nets([r for r in rows if r[1] == "2026-01-27"])
    assert set(calm) == {"S_0920", "S_1030", "S_1200", "S_1430", "W_0920", "W_1030", "W_1200", "ON_STR"}
    assert all(x < 0 for x in calm.values())                                # nothing moved: only costs
    assert "ON_STR" not in last and "X_1030" in last and last["X_1030"] < calm["S_1030"]   # stopped on one side
    assert abs(last["S_1200"] - calm["S_1200"]) < 1.0 + abs(calm["S_1200"]) * 0.1          # sold after the fall: calm again
    up = _file(tmp_path, {"2026-02-20": FLAT, "2026-02-23": FLAT * 1.04 - np.arange(375) * 0.1}, "2026-02-24", "UP")
    g = _nets(S.stock_month((up, "2026-02-01")))
    assert g["GAP_FADE"] > 0 and "GAP_STR" in g                             # +4 % gap, then it falls back


def test_no_look_ahead(tmp_path):
    late = FLAT.copy()
    late[S.M("10:30"):] = 1035.0
    a, b = (S.stock_month((_file(tmp_path, {"2026-01-22": FLAT, "2026-01-23": p}, "2026-01-27", n), "2026-01-22"))
            for p, n in ((FLAT, "A"), (late, "B")))
    assert {r[0] for r in a if r[0].startswith("S_")} == {r[0] for r in b if r[0].startswith("S_")}
    assert "GAP_STR" not in _nets(a) and "GAP_STR" not in _nets(b)          # the later jump is not a gap
    assert _nets(b)["S_1030"] < _nets(a)["S_1030"] and abs(_nets(b)["S_1430"] - _nets(a)["S_1430"]) < 300


def test_basket_takes_ten_by_rank_and_window(tmp_path):
    r = {"net": 1.0, "net_2x": 0.5, "gross": 2.0}
    t = S.baskets([("S_0920", "2026-01-23", f"S{i:02d}", i, r) for i in range(15)])["S_0920"]
    assert len(t) == 1 and t[0]["net"] == 10.0 and sorted(t[0]["stocks"]) == [f"S{i:02d}" for i in range(5, 15)]
    os.makedirs(tmp_path / "Q")
    for n in ("2024-02-29", "2024-03-28", "2025-09-30"):
        open(tmp_path / "Q" / f"{n}.parquet", "w").close()
    assert [s for _f, s in S.files(str(tmp_path))] == ["2024-01-29", "2024-02-29", "2025-08-30"]
    assert S.N_STUDY == 12
