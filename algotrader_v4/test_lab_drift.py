"""Tests of lab_drift.json / lab_drift_build.py and of the drift monitor's use of them (27 Dec 2026): the agents that
came from the regular studies are compared with their tested rule, counted bet for bet as the study counts them, and
none of it can change a trade size."""
import json
import os
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("PERFORMANCE_FILE", os.path.join(tempfile.mkdtemp(), "performance.json"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pytest  # noqa: E402

import drift_monitor as DM  # noqa: E402
import lab_drift_build as B  # noqa: E402
import risk_budget  # noqa: E402
from agents.strategy_agents import ALL_AGENTS  # noqa: E402
from config import settings  # noqa: E402
from ist_clock import now_ist  # noqa: E402

HERE = Path(__file__).resolve().parent
REFS = json.loads((HERE / "lab_drift.json").read_text())["strategies"]
OLD = json.loads((HERE / "lab_risk.json").read_text())["strategies"]
NEW_AGENTS = sorted(n for n, a in ALL_AGENTS.items() if str(a.LAB_ID) in REFS)
PCTS = ("p5", "p50", "p95", "p99")
SWITCHED = {"AUC-FADE-2PCT-RUN_2"}      # auc_fade's LAB_ID while its trailing stop is on (VALIDATED_AUCTION_TRAIL_PCT, 29 Dec 2026)


def _days(n, per_day=1, net=100.0, **kw):
    """n x per_day ledger rows on n consecutive days ending today."""
    d0 = now_ist().date() - timedelta(days=n - 1)
    return [{"t": f"{(d0 + timedelta(days=i)).isoformat()}T15:15:{j:02d}", "net": net, "oid": f"o{i}-{j}", **kw}
            for i in range(n) for j in range(per_day)]


def _drift(name, rows, dd=0.0, sessions=None, factor=None):
    a = ALL_AGENTS[name]
    ps = [patch.object(a, "ledger_rows", return_value=rows), patch.object(a, "drawdown", return_value=dd),
          patch.object(DM, "recent_fills", return_value=[])]
    if sessions is not None:
        ps.append(patch.object(DM, "_sessions_between", return_value=sessions))
    if factor is not None:
        ps.append(patch.object(DM, "_size_factor", return_value=factor))
    for p in ps:
        p.start()
    try:
        return DM.strategy_drift(name, a)
    finally:
        for p in ps:
            p.stop()


# ── the reference file ───────────────────────────────────────────────────────────────────────────────────────────
def test_every_agent_with_one_tested_rule_has_a_reference():
    src = {n: DM.reference(n, a)[1] for n, a in ALL_AGENTS.items()}
    assert [n for n, s in src.items() if not s] == ["bld_promoted",            # not one rule: nothing to compare with
                                                   "opt_sensex_move",         # its study failed: no result to hold it to
                                                   "next50_gold",             # a holding, no trades to compare
                                                   "panic_buy",               # 41 panics in 14 years: trades of one panic are one bet
                                                   "fut_expiry_week"]         # studied on a basket of shares in percent, no rupee record
    assert sorted(n for n, s in src.items() if s == "lab_risk") == sorted(
        ["auc_fade", "attn_on", "vrp_winged", "pead_h60", "vrp_naked", "opt_ic2510", "opt_wcfri"])
    assert len(NEW_AGENTS) == 23 and all(src[n] == "lab_drift" for n in NEW_AGENTS)
    assert set(REFS) == {str(ALL_AGENTS[n].LAB_ID) for n in NEW_AGENTS} | SWITCHED        # no entry without an agent
    assert not set(REFS) & set(OLD)                                            # one reference per rule, in one file


def test_the_reference_file_is_consistent():
    for k, r in REFS.items():
        assert r["bet"] in ("row", "group", "day") and isinstance(r["fixed_size"], bool), k
        assert r["trades"] > 0 and r["sessions"] > 0 and r["ref_slippage_bps"] > 0 and r["fill_model"], k
        assert r["trades_per_session"] == round(r["trades"] / r["sessions"], 4), k
        assert (HERE / r["study"]).is_file(), k
        assert "daily_std" not in r and "daily_mean" not in r, k               # nothing an allocator could size from
        assert abs(r["net_mean"] * r["trades"] - r["net_total"]) <= max(1.0, 0.06 * r["trades"]), k
        if r.get("partial"):
            assert k == "AF2_HALF" and "mean20_band" not in r and "block_dd" not in r
            continue
        for band in ("mean20_band", "block_dd", "block_total"):
            v = [r[band][p] for p in PCTS]
            assert v == sorted(v), (k, band)
        assert r["mean20_band"]["p5"] < r["net_mean"] < r["mean20_band"]["p95"], k
        assert 0 < r["block_dd"]["p5"] and r["observed_max_dd"] > 0 and r["worst_day"] < 0, k
        assert r["horizon"] <= 726 and r["first"] < r["last"], k
    opt = [k for k, r in REFS.items() if r.get("slip_floor_rs")]
    assert len(opt) == 17 and all(REFS[k]["fixed_size"] and REFS[k]["ref_slippage_bps"] == 100.0 for k in opt)
    assert {k: REFS[k]["bet"] for k in ("NK_K2", "NK_K3", "GF3_8", "SP_D1_5", "AF2_HALF", "BANIN_S")} == {
        "NK_K2": "group", "NK_K3": "group", "GF3_8": "row", "SP_D1_5": "row", "AF2_HALF": "row", "BANIN_S": "row"}
    b = REFS["BANIN_S"]                                  # stratlab/REGULAR_BATCH21.md: 1,919 trades in 3,429 sessions
    assert (b["trades"], b["sessions"], round(b["net_total"]), b["ref_slippage_bps"]) == (1919, 3429, 994095, 10.0)
    k = REFS["A90_S"]                                    # stratlab/REGULAR_BATCH44.md
    assert (k["trades"], k["sessions"], round(k["net_total"]), k["ref_slippage_bps"]) == (744, 1092, 301522, 15.0)
    k = REFS["RIGHTS_S"]                                 # stratlab/REGULAR_BATCH40.md: 594 trades in 3,455 sessions
    assert (k["trades"], k["sessions"], round(k["net_total"]), k["ref_slippage_bps"]) == (594, 3455, 232099, 15.0)
    assert not b["fixed_size"] and b["worst_day"] == -58034.23 and b["first"] == "2013-01-17"
    assert all(REFS[k]["bet"] == "day" for k in opt if not k.startswith("NK_") and not k.endswith("_SETTLE_1520"))
    assert [(REFS[k]["trades"], round(REFS[k]["net_total"])) for k in ("NIFTY_SETTLE_1520", "SENSEX_SETTLE_1520")] == [
        (137, 87366), (147, 109214)]                     # stratlab/REGULAR_BATCH45.md, SELL_1520 + BUY_1520
    t = REFS["AUC-FADE-2PCT-RUN_2"]                      # stratlab/REGULAR_BATCH24.md at Rs 1 lakh a trade (the study: Rs 50 lakh)
    assert (t["trades"], t["sessions"], round(t["net_total"] * 50), round(t["observed_max_dd"] * 50)) == (2626, 1200, 32608647, 3362964)
    assert (t["bet"], t["fixed_size"], t["ref_slippage_bps"], t["win_pct"]) == ("row", False, 5.0, 39.9)


def test_the_allocator_never_sees_these_references():
    saved = settings.risk_budget_daily_vol
    try:
        settings.risk_budget_daily_vol = 500.0                                  # a budget so small it cuts every size
        assert risk_budget.scale("auc_fade") < 1.0                              # a lab_risk.json agent is cut ...
        for n in NEW_AGENTS + ["bld_promoted"]:
            assert not risk_budget.lab_stats(n) and risk_budget.scale(n) == 1.0, n          # ... these never are
    finally:
        settings.risk_budget_daily_vol = saved
    assert "lab_drift" not in (HERE / "risk_budget.py").read_text()


def test_a_missing_or_broken_file_means_no_reference(tmp_path):
    DM.drift_refs.cache_clear()
    try:
        with patch.object(DM, "LAB_DRIFT_FILE", tmp_path / "none.json"):
            assert DM.drift_refs() == {} and DM.reference("gap_close", ALL_AGENTS["gap_close"]) == ({}, "")
            assert _drift("gap_close", _days(30, net=-9e6))["status"] == "no_reference"
        DM.drift_refs.cache_clear()
        (tmp_path / "bad.json").write_text('{"strategies": [1, 2]}')
        with patch.object(DM, "LAB_DRIFT_FILE", tmp_path / "bad.json"):
            assert DM.drift_refs() == {}
    finally:
        DM.drift_refs.cache_clear()
    assert DM.reference("gap_close", ALL_AGENTS["gap_close"])[1] == "lab_drift"


# ── the monitor with these references ────────────────────────────────────────────────────────────────────────────
def test_a_session_of_legs_and_re_entries_is_one_bet():
    rows = _days(4, per_day=2, group="first")
    for r, net in zip(rows, (850.0, 850.0) + (500.0, -800.0) * 3):                # day sums +1,700, then 3 x -300
        r["net"] = net
    rows += [{**rows[0], "t": rows[0]["t"][:10] + "T12:30:20", "oid": "re", "group": "re-entry", "net": 0.0}]
    d = _drift("opt_straddle_re", rows, dd=1400.0, factor=7.0)
    assert (d["reference"], d["bet"], d["trades"]) == ("lab_drift", "day", 4)          # 9 rows, 4 sessions
    assert d["size_factor"] == 1.0                                 # the agent sizes by the study's rule, not the scale
    assert d["expectancy"]["last20_mean"] == 200.0 and d["expectancy"]["n"] == 4
    assert d["expectancy"]["lab_mean"] == REFS["STRRE1230-exp"]["net_mean"]
    assert d["drawdown"]["live"] == 900.0                          # the fall of the bets (the single legs': 1,400)
    assert d["drawdown"]["lab_block_dd"] == REFS["STRRE1230-exp"]["block_dd"]


def test_a_structure_is_one_bet_and_a_stock_trade_is_one_bet():
    legs = [{**r, "group": f"g{i // 2}"} for i, r in enumerate(_days(3, per_day=4, net=50.0))]
    d = _drift("opt_strangle_k2", legs)
    assert (d["bet"], d["trades"], d["size_factor"]) == ("group", 6, 1.0)
    assert d["expectancy"]["last20_mean"] == 100.0
    d = _drift("gap_close", _days(3, per_day=4, net=50.0, group="same"), factor=2.0)
    assert (d["bet"], d["trades"], d["size_factor"]) == ("row", 12, 2.0)               # stock agents follow the scale
    assert d["expectancy"]["lab_band"]["p5"] == round(2 * REFS["GF3_8"]["mean20_band"]["p5"], 2)
    assert d["drawdown"]["lab_block_dd"]["p99"] == round(2 * REFS["GF3_8"]["block_dd"]["p99"], 2)


def test_warnings_against_the_tested_rule():
    r = REFS["STR1030_SL30-exp"]
    ok = _drift("opt_straddle_1030", _days(25, net=r["net_mean"]), sessions=120)
    assert ok["status"] == "ok" and ok["frequency"]["ratio"] == round(25 / 120 / r["trades_per_session"], 3)
    often = _drift("opt_straddle_1030", _days(25, net=r["net_mean"]), sessions=25)     # a bet every session
    assert often["status"] == "warn" and "trade frequency" in often["warnings"][0]
    early = _drift("opt_straddle_1030", _days(19, net=r["net_mean"]), sessions=19)     # too early to say
    assert early["status"] == "ok"
    poor = _drift("opt_straddle_1030", _days(25, net=r["mean20_band"]["p5"] - 1), sessions=120)
    assert poor["status"] == "warn" and "below the lab band p5" in poor["warnings"][0]
    few = _drift("opt_straddle_1030", _days(19, net=-9e5), sessions=120)
    assert not [w for w in few["warnings"] if "band" in w]                             # fewer than 20 bets
    deep = _drift("opt_straddle_1030", _days(3), dd=r["block_dd"]["p95"] + 1, sessions=15)
    assert deep["status"] == "warn" and "p95" in deep["warnings"][0] and not deep["alerts"]
    worse = _drift("opt_straddle_1030", _days(3), dd=r["block_dd"]["p99"], sessions=15)
    assert worse["status"] == "alert" and "p99" in worse["alerts"][0] and not worse["warnings"]
    fine = _drift("opt_straddle_1030", _days(3), dd=r["block_dd"]["p95"] - 1, sessions=15)
    assert fine["status"] == "ok"


def test_option_slippage_is_compared_on_the_prices_the_fills_saw():
    cheap = _days(20, net=10.0, signal=2.0, slip_bps=250.0)        # a Rs 2 option: the study's Rs 0.05 is 250 bps
    d = _drift("opt_icwide_exp", cheap, sessions=120)
    assert d["fill_quality"]["lab_slippage_bps"] == 250.0 and not d["warnings"]
    d = _drift("opt_icwide_exp", _days(20, net=10.0, signal=2.0, slip_bps=256.0), sessions=120)
    assert d["warnings"] == ["mean entry slippage 256.0 bps vs lab 250.0 bps"]
    dear = _days(20, net=10.0, signal=120.0, slip_bps=40.0)         # a Rs 120 option: 1 % = 100 bps
    d = _drift("opt_icwide_exp", dear, sessions=120)
    assert d["fill_quality"]["lab_slippage_bps"] == 100.0 and d["fill_quality"]["entry_slip_bps_mean"] == 40.0
    assert not d["warnings"]
    d = _drift("opt_icwide_exp", cheap[:10] + dear[:10], sessions=120)
    assert d["fill_quality"]["lab_slippage_bps"] == 175.0
    d = _drift("opt_icwide_exp", _days(3), sessions=120)                               # no priced fill yet
    assert d["fill_quality"]["lab_slippage_bps"] == 100.0
    stock = _drift("gap_close", _days(20, net=10.0, signal=2.0, slip_bps=11.0), sessions=20)
    assert stock["fill_quality"]["lab_slippage_bps"] == 5.0 and "slippage 11.0 bps vs lab 5.0" in stock["warnings"][0]


def test_a_summary_only_reference_checks_frequency_and_fills():
    d = _drift("gap_half", _days(25, per_day=5, net=-90000.0), dd=9e7, sessions=25)
    assert d["partial"].startswith("summary only") and d["reference"] == "lab_drift"
    assert d["status"] == "ok" and d["frequency"]["lab_per_session"] == 4.8636         # no band: nothing to breach
    assert d["expectancy"]["lab_band"] == {} and d["expectancy"]["lab_mean"] == 1017.8
    assert d["drawdown"]["lab_block_dd"] == {} and d["drawdown"]["lab_observed_max_dd"] is None
    d = _drift("gap_half", _days(25, per_day=1), sessions=25)
    assert d["status"] == "warn" and "trade frequency 0.21" in d["warnings"][0]


def test_the_builder_container_and_the_first_lab_are_unchanged():
    d = _drift("bld_promoted", _days(30, net=-9e6), dd=9e9)
    assert d["status"] == "no_reference" and not d["warnings"] and "reference" not in d
    d = _drift("attn_on", _days(3))
    assert d["reference"] == "lab_risk" and "bet" not in d and d["trades"] == 3
    assert d["drawdown"]["lab_observed_max_dd"] == round(OLD["SWING-ATTN-ON-3X"]["observed_max_dd"] * d["size_factor"], 2)
    legs = [{**r, "group": f"g{i // 4}"} for i, r in enumerate(_days(2, per_day=4))]
    assert _drift("vrp_winged", legs)["trades"] == 2                 # lab_risk.json: structures summed, as before
    st = DM.status()["strategies"]
    assert set(st) == set(ALL_AGENTS) and not [n for n, x in st.items() if x.get("error")]


# ── the builder ──────────────────────────────────────────────────────────────────────────────────────────────────
def _files(n_days=60, trades_ok=True):
    d0 = date(2024, 1, 1)
    cal = [(d0 + timedelta(days=i)).isoformat() for i in range(n_days)]
    opt = lambda k, day="entry_date": [{day: cal[i], "net": 100.0 * ((i + k) % 7 - 2), "symbol": "X"}
                                       for i in range(0, n_days, 2)]
    rep = lambda rows, off=0: {"trades": len(rows) + off, "net": round(sum(t["net"] for t in rows), 2)}
    ref = {s["table"][1]: opt(i) for i, s in enumerate(B.SOURCES.values()) if s["src"] == "b20"}
    nk = {k: opt(i, "exit_date") for i, k in enumerate(("NK_K2", "NK_K3"))}
    sx = {k: opt(i)[5:20] for i, k in enumerate(("A_1030", "A_1200"))}
    stock = lambda k: [{"j0": 260 + i // 3, "symbol": f"S{i % 3}", "net": 50.0 * ((i + k) % 5 - 1.5)} for i in range(90)]
    gf, sp, bn, rt = stock(0), stock(1), stock(2), stock(3)
    ip = [{**t, "j0": t["j0"] + 2623 - 260} for t in stock(4)]
    tr = [["auc_fade", f"S{i % 3}", cal[i // 3], {"now": {"net": -1.0}, "RUN_2": {"net": 2500.0 * (i % 5 - 1.5)}}] for i in range(90)]
    row = lambda i, rows, off=0: {"id": i, **rep(rows, off)}
    return {
        "b20": {"ts": [[d, 0, 1.0] for d in cal], "ref": ref,
                "report": {"refs": {k: rep(v, 0 if trades_ok else 1) for k, v in ref.items()}}},
        "b9": {"trades": nk, "report": {"results": [row(k, v) for k, v in nk.items()]}},
        "sensex": {"trades": sx, "report": {"sessions": 30, "first": cal[10], "last": cal[45],
                                            "results": [row(k, v) for k, v in sx.items()]}},
        "b5": {"trades": {"GF3_8": gf}, "report": {"sessions": 30, "first": cal[0], "last": cal[29],
                                                   "results": [row("GF3_8", gf)]}},
        "split": {"trades": {"SP_D1_5": sp}, "report": {"sessions": [cal[0], cal[29], 30, cal[20]],
                                                        "results": [row("SP_D1_5", sp)]}},
        "b21": {"trades": {"BANIN_S": bn}, "report": {"sessions": [cal[0], cal[29], 30, cal[20]],
                                                      "results": [row("BANIN_S", bn)]}},
        "b40": {"trades": {"RIGHTS_S": rt}, "report": {"sessions": [cal[0], cal[29], 30, cal[20]],
                                                       "results": [row("RIGHTS_S", rt)]}},
        "b44": {"trades": {"A90_S": ip}, "report": {"sessions": [cal[0], cal[29], 30, cal[20]],
                                                    "results": [row("A90_S", ip)]}},
        "b45": {"trades": {f"{x} set": {"SELL_1520": opt(i), "BUY_1520": opt(i + 2)} for i, x in enumerate(("NIFTY", "SENSEX"))},
                "days": {"NIFTY": cal, "SENSEX": cal}, "report": {"results": [
                    row(f"{x}_SETTLE_1520", opt(i) + opt(i + 2)) for i, x in enumerate(("NIFTY", "SENSEX"))]}},
        "b24": {"rows": tr + [["gap_half", "S0", cal[0], {"RUN_2": {"net": 9e9}}]], "days": [int(d.replace("-", "")) for d in cal[:30]],
                "report": {"sessions": {"auc_fade": [cal[0], cal[20], cal[29], 30]}, "strategies": {"auc_fade": {"versions": {
                    "RUN_2": {"trades": 90, "net": sum(t[3]["RUN_2"]["net"] for t in tr)}}}}}},
    }


def test_the_builder_on_made_up_study_files():
    out = B.build(_files(), n_mc=200, log=lambda *_a: None)["strategies"]
    assert set(out) == set(REFS) and {k: (r["bet"], r["fixed_size"]) for k, r in out.items()} == {
        k: (r["bet"], r["fixed_size"]) for k, r in REFS.items()}
    r = out["STRADDLE920-sl50-expiry"]
    assert (r["trades"], r["sessions"], r["trades_per_session"], r["horizon"]) == (30, 60, 0.5, 60)
    assert r["net_total"] == sum(100.0 * (i % 7 - 2) for i in range(0, 60, 2)) and r["worst_day"] == -200.0
    assert r["slip_floor_rs"] == 0.05 and "daily_std" not in r
    s = out["SENSEX_A_1030"]                             # laid on the 36 calendar days of its range, counted as 30
    assert (s["trades"], s["sessions"], s["trades_per_session"], s["horizon"]) == (15, 30, 0.5, 36)
    g = out["GF3_8"]                                     # three trades a session, each a bet
    assert (g["trades"], g["sessions"], g["trades_per_session"]) == (90, 30, 3.0) and "slip_floor_rs" not in g
    t = out["AUC-FADE-2PCT-RUN_2"]                       # booked at Rs 50 lakh a trade, kept at Rs 1 lakh
    assert (t["trades"], t["sessions"], t["net_total"], t["first"], t["last"]) == (90, 30, 2250.0, "2024-01-01", "2024-01-30")
    n = out["NIFTY_SETTLE_1520"]                         # both rules of the index, each trade a bet
    assert (n["trades"], n["sessions"], n["trades_per_session"]) == (60, 60, 1.0)
    assert out["AF2_HALF"]["trades_per_session"] == 4.8636 and out["AF2_HALF"]["partial"]
    again = B.build(_files(), n_mc=200, log=lambda *_a: None)["strategies"]
    assert again == out                                  # fixed seeds: the same inputs give the same file


def test_the_builder_refuses_a_table_the_study_did_not_report():
    with pytest.raises(ValueError, match="are not the study's"):
        B.build(_files(trades_ok=False), n_mc=50, log=lambda *_a: None)
    f = _files()
    f["b9"]["report"]["results"] = []
    with pytest.raises(ValueError, match="no row for NK_K2"):
        B.build(f, n_mc=50, log=lambda *_a: None)
    f = _files()
    f["sensex"]["trades"]["A_1030"][0]["entry_date"] = "2031-01-01"
    f["sensex"]["report"]["results"] = [{"id": k, "trades": len(v), "net": round(sum(t["net"] for t in v), 2)}
                                        for k, v in f["sensex"]["trades"].items()]
    with pytest.raises(ValueError, match="not a session of the calendar"):
        B.build(f, n_mc=50, log=lambda *_a: None)
    f = _files()
    f["b5"]["trades"]["GF3_8"][0]["j0"] = 999
    with pytest.raises(ValueError, match="outside the study's 30 sessions"):
        B.build(f, n_mc=50, log=lambda *_a: None)


def test_one_study_alone_replaces_only_its_own_entries(tmp_path):
    f = _files()["b24"]
    days = f.pop("days")
    for name, x in (("res", f), ("days", {"cal": days}), ("out", {"strategies": {"GF3_8": {"trades": 7}, "AUC-FADE-2PCT-RUN_2": {}}})):
        (tmp_path / f"{name}.json").write_text(json.dumps(x))
    p = {n: str(tmp_path / f"{n}.json") for n in ("res", "days", "out")}
    assert B.main(["--b24", p["res"], "--b24-days", p["days"], "--out", p["out"], "--mc", "50"]) == 0
    got = json.loads((tmp_path / "out.json").read_text())["strategies"]
    assert set(got) == {"GF3_8", "AUC-FADE-2PCT-RUN_2", "AF2_HALF"} and got["GF3_8"] == {"trades": 7}
    assert got["AUC-FADE-2PCT-RUN_2"]["trades"] == 90
    (tmp_path / "days.json").write_text(json.dumps({"cal": days[:-1]}))
    with pytest.raises(ValueError, match="the list of sessions is not the study's"):
        B.main(["--b24", p["res"], "--b24-days", p["days"], "--out", p["out"], "--mc", "50"])


def test_bands_come_from_runs_of_consecutive_bets():
    calm = [10.0, -10.0] * 200
    stormy = [10.0] * 200 + [-10.0] * 200                # the same bets, bad ones together
    a, b = B.window_means(calm, n_mc=500), B.window_means(stormy, n_mc=500)
    assert len(a) == 500 and abs(a.mean()) < 1 and abs(b.mean()) < 2 and b.std() > 3 * a.std()
    assert B.window_means([5.0, 7.0], n_mc=10).shape == (10,)                   # fewer bets than the window
    dd, tot = B.block_bands([100.0, -50.0] * 300, horizon=100, n_mc=300)
    assert [dd[p] for p in PCTS] == sorted(dd[p] for p in PCTS) and dd["p5"] >= 50.0
    assert 1500 < tot["p50"] < 3500                                             # 100 sessions of +25 on average
