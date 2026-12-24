"""Test of stratlab/regular_gap_pit.py on made-up files (no market data)."""
from datetime import date, timedelta

from stratlab import regular_gap_pit as G
from stratlab import regular_momrot_pit as P


def test_gap_fades_on_the_list_of_the_month():
    days = [(date(2015, 1, 1) + timedelta(days=i)).isoformat() for i in range(300)]
    R = {d: [(f"S{k:03d}", f"INE{k}", 100.0, 100.0, 100.0, 1e6 - k) for k in range(210)] for d in days}
    d = days[290]
    R[d][5] = ("S005", "INE5", 105.0, 102.0, 100.0, 1.0)                  # large, gap up 5 %
    R[d][150] = ("S150", "INE150", 95.0, 99.0, 100.0, 1.0)                # mid, gap down 5 %, touches the stop
    R[d][160] = ("S160", "INE160", 110.0, 104.0, 100.0, 1.0)              # mid, gap up 10 %
    R[d][205] = ("S205", "INE205", 95.0, 99.0, 100.0, 1.0)                # too small
    names, _O, C, V = P.panel(days, R.get)
    hl = {"S005": (106, 101), "S150": (99, 92), "S160": (111, 103), "S205": (99, 92)}
    r = G.trades(days, R.get, lambda _d: {**{f"S{k:03d}": (100, 100) for k in range(210)}, **hl}, C, V, names)
    on = {v: [(t["symbol"], t["side"], t["net"] > 0) for t in ts if t["entry_date"] == d] for v, ts in r.items()}
    assert on == {"LARGE_GF3_8": [("S005", -1, True)], "MID_3_8": [("S150", 1, True)], "MID_3_8_SL3": [("S150", 1, False)],
                  "MID_8_15": [("S160", -1, True)]}
