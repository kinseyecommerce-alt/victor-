"""Tests of the two halves of the closing-auction fix (29 Dec 2026) on made-up prices: a paper order in a share never fills at
the best offer of an auction book (validated_base.order_touch), and the attn_on purchases that did are corrected by rule, once,
with every booked value kept (ledger_errata.py, performance.correct, shadow_registry.correct_trade); the stored day totals
follow the ledger."""
import asyncio
import copy
import json
import os
import sys
import tempfile
from datetime import date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("PERFORMANCE_FILE", os.path.join(tempfile.mkdtemp(), "performance.json"))
os.environ["SHADOW_TRIALS_CSV"] = os.path.join(tempfile.mkdtemp(), "absent_trials.csv")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pandas as pd  # noqa: E402
import pytest  # noqa: E402

import builder_data as BD  # noqa: E402
import ledger_errata as LE  # noqa: E402
import performance as PM  # noqa: E402
import platform_scheduler as PS  # noqa: E402
import shadow_registry as SR  # noqa: E402
from agents.validated_base import order_touch, paper_marketable, touch_of  # noqa: E402
from config import settings  # noqa: E402
from costs import round_trip_cost  # noqa: E402
from kite_client import kite_client  # noqa: E402

AUCTION_BOOK = {"ltp": 100.0, "bid": 103.0, "ask": 97.0}


# ── no paper fill at an auction book's price ──────────────────────────────────
@pytest.mark.parametrize("quote, buy, sell", [
    ({"ltp": 100.0, "bid": 99.95, "ask": 100.05}, 100.05, 99.95),          # normal trading: the touch
    (AUCTION_BOOK, 100.0, 100.0),                                          # the closing auction: 3 % price limits
    ({"ltp": 100.0, "bid": 100.4, "ask": 99.8}, 100.0, 100.0),             # crossed, however little
    ({"ltp": 100.0, "bid": 101.2, "ask": 100.5}, 100.5, 100.0),            # a worse touch is what the order pays
    ({"ltp": 100.0, "bid": 99.1, "ask": 99.2}, 99.2, 99.1),                # not crossed, 0.8 % better: a fast market
    ({"ltp": 100.0, "bid": 0, "ask": 98.5}, 100.0, 100.0),                 # one-sided and 1.5 % better: no price
    ({"ltp": 100.0, "bid": 101.5, "ask": 0}, 100.0, 100.0),
    ({"ltp": 100.0, "bid": 96.0, "ask": 104.0}, 104.0, 96.0),              # a wide book costs what it costs
    ({"ltp": 100.0, "bid": 0, "ask": None}, 100.0, 100.0),                 # no touch: the last price
    ({"ltp": 0, "bid": 99.0, "ask": 101.0}, 101.0, 99.0),                  # no last price: nothing to compare with
    ({}, 0.0, 0.0), (None, 0.0, 0.0),
])
def test_order_touch_of_a_share(quote, buy, sell):
    for exchange in ("NSE", "BSE"):
        assert (order_touch(quote, "BUY", exchange), order_touch(quote, "SELL", exchange)) == (buy, sell)


def test_an_option_keeps_its_touch():
    old_trade = {"ltp": 10.0, "bid": 6.0, "ask": 6.2}                      # the last trade is an hour old
    for exchange in ("NFO", "BFO"):
        assert order_touch(old_trade, "BUY", exchange) == 6.2 and order_touch(old_trade, "SELL", exchange) == 6.0
        assert order_touch(AUCTION_BOOK, "BUY", exchange) == 97.0


@pytest.fixture
def paper():
    """The paper broker, empty, with the 5 bps paper slippage; everything as before afterwards."""
    keep = {k: getattr(settings, k) for k in ("trading_mode", "paper_data_source", "paper_slippage_bps")}
    orders, rows = kite_client._paper_orders, kite_client._paper_positions
    settings.trading_mode, settings.paper_data_source, settings.paper_slippage_bps = "PAPER", "KITE", 5.0
    kite_client._paper_orders, kite_client._paper_positions = [], []
    with patch.object(kite_client, "_paper_ltp", return_value=0.0), patch("trading_state.check_order"), \
            patch("drift_monitor.record_fill"):
        yield kite_client
    kite_client._paper_orders, kite_client._paper_positions = orders, rows
    for k, v in keep.items():
        setattr(settings, k, v)


def test_the_paper_broker_never_books_the_auction_books_price(paper):
    _oid, px = paper_marketable("AAA", "NSE", "BUY", 10, "CNC", AUCTION_BOOK, "VAL-ATTN-IN")
    assert px == 100.05                                                     # the last price + 5 bps, not 97
    _oid, px = paper_marketable("BBB", "NSE", "SELL", 10, "MIS", AUCTION_BOOK, "VAL-AUC-OUT")
    assert px == 99.95
    _oid, px = paper_marketable("CCC", "NSE", "BUY", 10, "CNC", {"ltp": 100.0, "bid": 99.9, "ask": 100.2}, "VAL-ATTN-IN")
    assert px == 100.25                                                     # normal trading: the offer + 5 bps, as before
    with pytest.raises(ValueError):
        paper_marketable("DDD", "NSE", "BUY", 10, "CNC", {}, "VAL-ATTN-IN")


def test_a_crossed_opening_book_is_not_measured_as_a_touch():
    assert touch_of(AUCTION_BOOK, "BUY", 100.0) == {} and touch_of(AUCTION_BOOK, "SELL", 100.0) == {}
    assert touch_of({"ltp": 100.0, "bid": 99.9, "ask": 100.1}, "BUY", 100.0)["touch_px"] == 100.1
    assert touch_of({"ltp": 100.0, "ask": 100.1}, "BUY", 100.0)["touch_px"] == 100.1        # one-sided: as before


# ── the rule of the correction ────────────────────────────────────────────────
FIELDS = {"entry", "signal", "slip_bps", "gross", "cost", "net", "cost_cnc", "cost_lab_future", "note"}


def row(exit_day, symbol="AAA", oid="P1", entry=97.0, exit=101.0, qty=1000, **kw):
    """An attn_on ledger row as the agent books it."""
    cost = round_trip_cost(entry * qty, exit * qty, "equity_cnc")
    gross = round((exit - entry) * qty, 2)
    return {"t": f"{exit_day}T09:15:05+05:30", "strategy": "attn_on", "version": "v", "symbol": symbol, "side": "BUY",
            "qty": qty, "entry": entry, "exit": exit, "gross": gross, "cost": cost, "net": round(gross - cost, 2),
            "product": "CNC", "exchange": "NSE", "note": "n", "oid": oid, "signal": entry, "slip_bps": 0.0,
            "cost_kind": "equity_cnc", "cost_cnc": cost, "cost_lab_future": 1.0, "exit_kind": "normal", **kw}


@pytest.mark.parametrize("exit_day, bought", [
    ("2026-08-03", None),                    # bought Fri 31 Jul: normal trading to 15:30
    ("2026-08-04", date(2026, 8, 3)),        # the first session with the closing auction from 15:15
    ("2026-11-23", date(2026, 11, 20)),      # over a weekend
    ("2026-11-25", date(2026, 11, 23)),      # over the holiday of 24 Nov
    ("2026-12-07", date(2026, 12, 4)),       # the last one
    ("2026-12-08", None),                    # bought Mon 7 Dec: normal trading to 15:30 again
])
def test_the_purchase_day_decides(exit_day, bought):
    assert LE.bought_in_the_auction(row(exit_day)) == bought


@pytest.mark.parametrize("change", [{"strategy": "auc_fade"}, {"strategy": "bld_promoted"}, {"side": "SELL"},
                                    {"exit_kind": "late_exit"}, {"exit_kind": None}])
def test_other_rows_are_never_touched(change):
    r = row("2026-11-25", **change)
    assert LE.bought_in_the_auction(r) is None and LE.closing_auction_changes([r], lambda s, d: 100.0) == ({}, [])


def test_the_right_values_by_hand():
    asked = []
    changes, missing = LE.closing_auction_changes([row("2026-11-25")], lambda s, d: asked.append((s, d)) or 100.0)
    new = changes["P1"]
    assert asked == [("AAA", date(2026, 11, 23))] and missing == [] and list(changes) == ["P1"]
    assert new["entry"] == 100.05 and new["signal"] == 100.0 and new["slip_bps"] == 5.0
    assert new["gross"] == 950.0                                            # (101 - 100.05) x 1,000
    assert new["cost"] == new["cost_cnc"] == round_trip_cost(100_050.0, 101_000.0, "equity_cnc")
    assert new["cost_lab_future"] == round_trip_cost(100_050.0, 101_000.0, "future") < new["cost"]
    assert new["net"] == round(950.0 - new["cost"], 2)
    assert new["note"] == LE.NOTE + "; n"                                    # what the dashboard shows next to the trade
    assert set(new) == FIELDS


def test_a_row_booked_at_futures_costs_keeps_them():
    changes, _ = LE.closing_auction_changes([row("2026-11-25", cost_kind="future")], lambda s, d: 100.0)
    assert changes["P1"]["cost"] == changes["P1"]["cost_lab_future"]


def test_a_missing_close_is_named_and_a_corrected_row_is_left_alone():
    rows = [row("2026-11-25"), row("2026-11-26", "BBB", "P2"), row("2026-11-26", "CCC", "P3", erratum="x"),
            row("2026-11-26", "DDD", oid=None)]
    changes, missing = LE.closing_auction_changes(rows, lambda s, d: {"AAA": 100.0}.get(s))
    assert list(changes) == ["P1"] and missing == ["BBB 2026-11-25"]


# ── the ledger ────────────────────────────────────────────────────────────────
@pytest.fixture
def ledger(tmp_path):
    """A Performance on its own file: two wrong rows, two right ones, the day totals of 25 / 26 Nov and 8 Dec."""
    with patch.object(PM, "FILE", tmp_path / "performance.json"):
        p = PM.Performance()
        p.trades = [row("2026-11-25"), row("2026-11-25", "FFF", "F1", strategy="auc_fade", entry=100.0),
                    row("2026-11-26", "BBB", "P2", entry=194.0, exit=199.0, qty=500), row("2026-12-08", "CCC", "P3")]
        p.days = {}
        for d in ("2026-11-25", "2026-11-26", "2026-12-08"):
            rows = [t for t in p.trades if t["t"][:10] == d]
            p.days[d] = {"date": d, "gross": round(sum(t["gross"] for t in rows), 2),
                         "costs": round(sum(t["cost"] for t in rows), 2), "ai_cost_inr": 7.0, "trades": len(rows),
                         "nifty50": 25000.0}
            p.days[d]["net"] = round(p.days[d]["gross"] - p.days[d]["costs"] - 7.0, 2)
        p._extra = {"other": 1}
        p._save()
        yield p


CLOSES = {("AAA", date(2026, 11, 23)): 100.0, ("BBB", date(2026, 11, 25)): 200.0}


def close_of(s, d):
    return CLOSES.get((s, d))


def test_apply_corrects_once_and_hides_nothing(ledger, tmp_path):
    before, days = copy.deepcopy(ledger.trades), copy.deepcopy(ledger.days)
    raw = PM.FILE.read_text()
    out = LE.apply(ledger, close_of)
    assert out["corrected"] == 2 and out["missing"] == []
    fixed = [t for t in ledger.trades if t.get("erratum")]
    assert [t["oid"] for t in fixed] == ["P1", "P2"] and {t["erratum"] for t in fixed} == {LE.CLOSING_AUCTION}
    for t, old in zip(ledger.trades, before):
        if not t.get("erratum"):
            assert t == old                                                 # every other row is the very same
            continue
        new = [k for k in t if k.endswith("_booked")]
        assert {k[:-7] for k in new} == FIELDS
        assert all(t[k] == old[k[:-7]] for k in new)
        assert {k: v for k, v in t.items() if k in old and k + "_booked" not in t} == \
               {k: v for k, v in old.items() if k + "_booked" not in t}     # symbol, quantity, exit, note ... unchanged
        assert t["net"] == round((t["exit"] - t["entry"]) * t["qty"] - t["cost"], 2) < t["net_booked"]
    assert out["net"] == round(sum(t["net"] for t in fixed), 2) < out["net_booked"] == \
           round(sum(t["net"] for t in before if t["oid"] in ("P1", "P2")), 2)
    for d in days:                                                          # the day totals follow; AI cost and index stay
        rows = [t for t in ledger.trades if t["t"][:10] == d]
        assert ledger.days[d]["net"] == pytest.approx(sum(t["net"] for t in rows) - 7.0, abs=0.011)
        assert ledger.days[d]["nifty50"] == 25000.0 and ledger.days[d]["ai_cost_inr"] == 7.0
        assert ledger.days[d]["trades"] == len(rows)
    assert ledger.days["2026-12-08"] == days["2026-12-08"]
    kept = tmp_path / f"performance.before-{LE.CLOSING_AUCTION}.json"
    assert kept.read_text() == raw                                          # the file as it was
    again = PM.Performance()                                                # and all of it is on the disk
    assert again.trades == ledger.trades and again.days == ledger.days and again._extra == {"other": 1}
    state = copy.deepcopy((ledger.trades, ledger.days))                     # the next start: nothing read, nothing written
    with patch.object(ledger, "_save", side_effect=AssertionError("nothing to save")), \
            patch.object(LE, "official_close", side_effect=AssertionError("nothing to look up")):
        assert LE.apply(ledger) == {"corrected": 0, "net_booked": 0.0, "net": 0.0, "missing": []}
        assert ledger.correct("another", {"P1": {"entry": 1.0}, "P2": {"entry": 1.0}}) == []
    assert (ledger.trades, ledger.days) == state and kept.read_text() == raw


def test_apply_waits_for_a_missing_close(ledger, tmp_path):
    out = LE.apply(ledger, lambda s, d: CLOSES.get((s, d)) if s == "AAA" else None)
    assert out["corrected"] == 1 and out["missing"] == ["BBB 2026-11-25"]
    raw = (tmp_path / f"performance.before-{LE.CLOSING_AUCTION}.json").read_text()
    out = LE.apply(ledger, close_of)                                        # the next start, the file is there now
    assert out["corrected"] == 1 and out["missing"] == [] and all(t.get("erratum") for t in ledger.trades if t["oid"] in ("P1", "P2"))
    assert (tmp_path / f"performance.before-{LE.CLOSING_AUCTION}.json").read_text() == raw, "the first copy is the original"


def test_no_copy_of_the_old_file_no_correction(ledger):
    state = copy.deepcopy((ledger.trades, ledger.days))
    with patch.object(PM.safe_store, "write", side_effect=OSError("no space left on device")), pytest.raises(OSError):
        LE.apply(ledger, close_of)
    assert (ledger.trades, ledger.days) == state and not ledger._lock.locked()


def test_without_a_row_to_correct_the_exchange_files_are_not_read(ledger):
    ledger.trades = [t for t in ledger.trades if t["oid"] not in ("P1", "P2")]
    with patch.object(LE, "official_close", side_effect=AssertionError("read")):
        assert LE.apply(ledger)["corrected"] == 0


def test_the_official_close_comes_from_the_stored_daily_file(ledger, tmp_path, monkeypatch):
    monkeypatch.setenv("BUILDER_DATA_DIR", str(tmp_path / "builder_data"))
    (tmp_path / "builder_data" / "nse").mkdir(parents=True)
    f = BD.DeliveryFile(BD.Builder().root / "nse")
    base = {c: 1.0 for c in BD.DELIVERY_COLS}
    for (s, d), c in CLOSES.items():
        f.append(BD.ymd(d), pd.DataFrame([{**base, "date": BD.ymd(d), "symbol": x, "bars_symbol": x, "close": v}
                                          for x, v in ((s, c), ("ZZZ", 5.0))]))
    get = LE.official_close()
    assert get("AAA", date(2026, 11, 23)) == 100.0 and get("ZZZ", date(2026, 11, 25)) == 5.0
    assert get("AAA", date(2026, 11, 25)) is None and get("AAA", date(2026, 11, 26)) is None
    assert LE.apply(ledger)["corrected"] == 2


# ── the day totals follow the ledger ──────────────────────────────────────────
def test_a_trade_booked_after_the_snapshot_enters_the_days_total(ledger):
    clock = [datetime(2026, 12, 9, 15, 35)]
    with patch.object(PM, "now_ist", side_effect=lambda: clock[0]), patch.object(PM.Performance, "_benchmark_closes", return_value=[]):
        ledger.record_trade("auc_fade", "GGG", "BUY", 100, 100.0, 500.0, exit_price=105.0)
        snap = ledger.snapshot_today()
        assert ledger.days["2026-12-09"]["net"] == snap["net"] and ledger.days["2026-12-09"]["trades"] == 1
        clock[0] = datetime(2026, 12, 9, 19, 35)                            # PEAD's evening stop
        late = ledger.record_trade("pead_h60", "HHH", "BUY", 100, 100.0, -2000.0, exit_price=80.0, cost_kind="equity_cnc")
        assert ledger.days["2026-12-09"]["trades"] == 2
        assert ledger.days["2026-12-09"]["net"] == round(snap["net"] + late["net"], 2)
        clock[0] = datetime(2026, 12, 10, 10, 0)                            # a day without a snapshot gets none here
        ledger.record_trade("auc_fade", "III", "BUY", 100, 100.0, 500.0, exit_price=105.0)
        assert "2026-12-10" not in ledger.days
    assert PM.Performance().days == ledger.days


def test_the_next_snapshot_repairs_an_older_day(ledger):
    ledger.trades.append(row("2026-12-08", "KKK", "P9"))                    # booked by an old build: the total lacks it
    was = ledger.days["2026-12-08"]["net"]
    with patch.object(PM, "now_ist", side_effect=lambda: datetime(2026, 12, 9, 15, 35)), \
            patch.object(PM.Performance, "_benchmark_closes", return_value=[]):
        ledger.snapshot_today()
    assert ledger.days["2026-12-08"]["net"] == round(was + ledger.trades[-1]["net"], 2)
    assert ledger.days["2026-12-08"]["trades"] == 2


def test_the_oldest_day_of_a_trimmed_ledger_is_left_alone(ledger):
    days = copy.deepcopy(ledger.days)
    del ledger.trades[0]                                                    # half of 25 Nov was cut off
    with patch.object(PM, "MAX_TRADES", len(ledger.trades)):
        assert ledger._resum_days() == [] and ledger.days == days
    assert ledger._resum_days() == ["2026-11-25"]                           # not trimmed: the rows are the truth
    ledger.days["2026-11-26"] = {"date": "2026-11-26", "net": 1.0}          # an old snapshot without its parts
    ledger.trades.append({"strategy": "old", "net": 5.0})                   # and an old row without a time
    assert ledger._resum_days() == [] and ledger.days["2026-11-26"]["net"] == 1.0


# ── the observer ──────────────────────────────────────────────────────────────
def test_the_observer_appends_the_correction(ledger):
    agent = SimpleNamespace(name="attn_on", VERSION="v", LAB_ID="L", LAB_FINGERPRINT="f", product="CNC")
    reg = SR.ShadowRegistry(tempfile.mkdtemp())
    reg.register(SR.agent_spec(agent), date(2026, 11, 10))
    sid = SR.agent_spec(agent).id
    assert SR.sync_validated_agents(reg, {"attn_on": agent}, ledger.trades) == 3
    first = [json.dumps(r, sort_keys=True) for r in reg.ledger(sid).records()]
    assert reg.status()["shadows"][sid]["net"] == round(sum(t["net"] for t in ledger.trades if t["strategy"] == "attn_on"), 2)
    LE.apply(ledger, close_of)
    assert SR.sync_validated_agents(reg, {"attn_on": agent}, ledger.trades) == 0        # no new trade ...
    recs = reg.ledger(sid).records()
    assert [json.dumps(r, sort_keys=True) for r in recs[:len(first)]] == first          # ... nothing rewritten ...
    assert [r["kind"] for r in recs[len(first):]] == ["correction"] * 2 and reg.verify_all()["ok"]
    assert {r["data"]["reason"] for r in recs[len(first):]} == {LE.CLOSING_AUCTION}
    trades = reg.trades(sid)
    assert [t["key"] for t in trades] == ["P1", "P2", "P3"]                             # ... and the numbers are the ledger's
    for t, r in zip(trades, [t for t in ledger.trades if t["strategy"] == "attn_on"]):
        assert (t["entry_fill"], t["gross"], t["cost"], t["net"]) == (r["entry"], r["gross"], r["cost"], r["net"])
        assert t["notional"] == round(r["entry"] * r["qty"], 2)
    assert reg.evaluate(sid)["net"] == round(sum(t["net"] for t in trades), 2) and reg.evaluate(sid)["chain_ok"]
    assert SR.sync_validated_agents(reg, {"attn_on": agent}, ledger.trades) == 0 and len(reg.ledger(sid).records()) == len(recs)


def test_a_correction_needs_a_copied_trade():
    reg = SR.ShadowRegistry(tempfile.mkdtemp())
    reg.register(SR.ShadowSpec("x", "f", "r", "manual", {"max_hold_days": 0}), date(2026, 11, 10))
    t = {"key": "k", "trade_key": "k", "day": "2026-11-25", "net": 5.0}
    assert reg.correct_trade("x", t, "e") is None and reg.trades("x") == []
    reg.record_trade("x", t)
    assert reg.correct_trade("x", t, "e") is None                                       # nothing differs
    assert reg.correct_trade("x", {**t, "net": 1.0}, "e") and reg.correct_trade("x", {**t, "net": 2.0}, "e")
    assert [x["net"] for x in reg.trades("x")] == [2.0]                                 # the last one counts


# ── the start-up job ──────────────────────────────────────────────────────────
@pytest.mark.parametrize("broken", [False, True])
def test_the_start_up_job_corrects_last_and_survives_a_fault(broken):
    order = []

    async def call(name, stage, *a):
        order.append((name, stage))

    def errata():
        order.append(("errata", ""))
        if broken:
            raise RuntimeError("no file")

    sched = PS.PlatformScheduler()
    with patch.object(sched, "_validated_agents", return_value=["attn_on", "auc_fade"]), \
            patch.object(sched, "_validated_call", side_effect=call), patch.object(LE, "apply", side_effect=errata), \
            patch.object(PS, "_now_ist", return_value=datetime(2026, 12, 27, 12, 0)):      # a Sunday: no store refresh
        asyncio.run(sched._validated_catch_up())
    assert order == [("attn_on", "catch_up"), ("auc_fade", "catch_up"), ("errata", "")]


def test_the_session_dates_of_the_rule():
    assert (LE.AUCTION_FROM, LE.AUCTION_TO, LE.SLIPPAGE) == (date(2026, 8, 3), date(2026, 12, 4), 0.0005)
    assert Path(LE.__file__).name == "ledger_errata.py" and LE.AUCTION_TO + timedelta(days=3) == date(2026, 12, 7)
