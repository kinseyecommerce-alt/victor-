"""Tests of the VIX-brake study (stratlab/vix_brake.py). No market data needed (synthetic VIX and trades; the repo
diagnostic reads forward_lab_baseline.json from the repository).

    cd algotrader_v4 && python -m stratlab.tests_vix_brake
"""
from __future__ import annotations

from datetime import date, timedelta

from . import vix_brake as B


def _days(n, start=date(2024, 1, 1)):
    out, d = [], start
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


def t_variants_frozen():
    # the pre-registered list: 5 variants + the baseline, nothing added after results
    assert list(B.VARIANTS) == ["B0", "B1", "B2", "B3", "B4", "B5"]
    assert B.VARIANTS["B1"] == ("skip_chg", 0.15) and B.VARIANTS["B2"] == ("skip_chg", 0.20)
    assert B.VARIANTS["B3"] == ("skip_chg", 0.25) and B.VARIANTS["B4"] == ("graded_chg", (0.15, 0.25))
    assert B.VARIANTS["B5"] == ("skip_pct", 0.90)


def t_features_use_only_past_closes():
    ds = _days(10)
    vix = {d: 10.0 for d in ds}
    vix[ds[8]] = 12.0                       # p for an entry on ds[9]
    vix[ds[9]] = 99.0                       # the entry day's own close must never be read
    f = B.vix_features(vix, ds[9])
    assert f["p"] == ds[8] and abs(f["chg5"] - 0.2) < 1e-12 and f["pct"] is None   # < 251 closes: no percentile
    assert B.vix_features(vix, ds[0]) == {"p": None, "chg5": None, "pct": None}
    assert B.vix_features(vix, ds[3])["chg5"] is None                                 # < 6 closes


def t_percentile_strictly_below():
    ds = _days(260)
    vix = {d: float(i % 100) for i, d in enumerate(ds)}
    entry = ds[-1]
    p = ds[-2]
    f = B.vix_features(vix, entry)
    ref = [vix[d] for d in ds[-2 - 250:-2]]
    assert len(ref) == 250 and abs(f["pct"] - sum(1 for x in ref if x < vix[p]) / 250) < 1e-12


def t_scales():
    s = B.brake_scale
    assert s("B0", {"chg5": 5.0, "pct": 1.0}) == 1.0
    assert s("B1", {"chg5": 0.15}) == 1.0 and s("B1", {"chg5": 0.1501}) == 0.0          # strictly above
    assert s("B2", {"chg5": 0.19}) == 1.0 and s("B2", {"chg5": 0.21}) == 0.0
    assert s("B4", {"chg5": 0.10}) == 1.0 and s("B4", {"chg5": 0.20}) == 0.5 and s("B4", {"chg5": 0.30}) == 0.0
    assert s("B5", {"pct": 0.89}) == 1.0 and s("B5", {"pct": 0.90}) == 0.0
    for v in B.VARIANTS:                     # missing history never brakes
        assert s(v, {"chg5": None, "pct": None}) == 1.0


def t_overlay_only_touches_entries_and_halves():
    ds = _days(12)
    vix = {d: 10.0 for d in ds}
    vix[ds[9]] = 12.0                        # +20 % over 5 sessions before ds[10]
    calm = {"entry": ds[6], "exit": ds[8], "net": 100.0, "net_half": 45.0}
    hot = {"entry": ds[10], "exit": ds[11], "net": -1000.0, "net_half": -510.0}
    one_lot = {"entry": ds[10], "exit": ds[11], "net": -1000.0, "net_half": None}
    tr, n = B.apply_brake([calm, hot], vix, "B4")
    assert n == 1 and [t["net"] for t in tr] == [100.0, -510.0] and tr[1]["exit"] == ds[11]
    tr, n = B.apply_brake([calm, one_lot], vix, "B4")              # 1 lot cannot halve: skipped
    assert n == 1 and [t["net"] for t in tr] == [100.0]
    tr, n = B.apply_brake([calm, hot], vix, "B3")                  # +20 % < 25 %: untouched
    assert n == 0 and tr == [calm, hot]


def t_metrics_drawdown_on_exit_sessions():
    d = _days(6)
    tr = [{"entry": d[0], "exit": d[1], "net": 100.0}, {"entry": d[1], "exit": d[2], "net": -300.0},
          {"entry": d[2], "exit": d[2], "net": 50.0}, {"entry": d[3], "exit": d[4], "net": -100.0}]
    m = B.metrics(tr)
    # by exit session: +100, -250, -100 -> peak 100, trough -250 -> dd 350
    assert m["max_dd"] == 350.0 and m["net"] == -250.0 and m["worst"] == -300.0 and m["cycles"] == 4
    assert m["pf"] == round(150 / 400, 3)


def t_compare_and_verdict():
    ds = _days(30)
    vix = {d: 10.0 for d in ds}
    vix[ds[19]] = 13.0                      # spike before ds[20]
    trades = [{"entry": ds[i], "exit": ds[i + 1], "net": 1000.0, "net_half": 495.0} for i in range(6, 20, 2)]
    trades.append({"entry": ds[20], "exit": ds[21], "net": -3000.0, "net_half": -1505.0})
    trades.append({"entry": ds[22], "exit": ds[23], "net": 1000.0, "net_half": 495.0})
    c = B.compare(trades, vix)
    assert c["B0"]["max_dd"] == 3000.0 and not c["B0"]["clearly_helps"]
    assert c["B1"]["max_dd"] == 0.0 and c["B1"]["dd_cut"] == 1.0 and c["B1"]["touched"] == 1
    assert c["B1"]["net_given"] < 0 and c["B1"]["clearly_helps"]     # skipping the loss adds net
    assert c["B3"]["clearly_helps"] and c["B3"]["touched"] == 1     # +30 % > 25 %: B3 also skips
    assert c["B4"]["clearly_helps"] is (c["B4"]["worst"] >= c["B0"]["worst"])
    table = {"vrp_winged": c, "vrp_naked": c}
    v = B.verdict(table)
    assert v["implement"] == "B1"
    bad = {"entry": ds[20], "exit": ds[21], "net": 50000.0, "net_half": 24000.0}   # a third strategy that loses net
    table["opt_ic2510"] = B.compare([bad] + trades[:3], vix)
    assert "B1" not in B.verdict(table)["qualifying"]
    assert B.verdict({"vrp_winged": c})["implement"] is None          # both VRP strangles required


def t_repo_diagnostic_matches_the_lab_reference():
    r = B.repo_diagnostic()
    assert r["cycles"] == 152 and abs(r["net"] - 196702.7) < 0.05
    assert abs(r["max_dd"] - 129760.24) < 0.05                       # = forward_lab_baseline's own max_dd
    assert r["n_after_loss"] + r["n_after_win"] == 151


TESTS = [
    ("vix_brake: the pre-registered variant list is frozen", t_variants_frozen),
    ("vix_brake: features from VIX closes strictly before the entry day", t_features_use_only_past_closes),
    ("vix_brake: 250-session percentile = share strictly below", t_percentile_strictly_below),
    ("vix_brake: brake scales; missing history = no change", t_scales),
    ("vix_brake: overlay skips / halves entries only; 1 lot cannot halve", t_overlay_only_touches_entries_and_halves),
    ("vix_brake: drawdown on the exit-session series", t_metrics_drawdown_on_exit_sessions),
    ("vix_brake: acceptance rule and verdict", t_compare_and_verdict),
    ("vix_brake: repo diagnostic reproduces the lab reference", t_repo_diagnostic_matches_the_lab_reference),
]


if __name__ == "__main__":
    for _n, _f in TESTS:
        _f()
        print("ok  ", _n)
