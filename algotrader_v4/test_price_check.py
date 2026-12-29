"""Tests of the morning price check (price_check.py, 29 Dec 2026) on made-up prices: which booked prices belong to a day, which
of them look wrong, when the check runs, and that it stays a check."""
import asyncio
import os
import sys
import tempfile
from datetime import date, datetime
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("PERFORMANCE_FILE", os.path.join(tempfile.mkdtemp(), "performance.json"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pandas as pd  # noqa: E402
import pytest  # noqa: E402

import builder_data as BD  # noqa: E402
import performance as PM  # noqa: E402
import platform_scheduler as PS  # noqa: E402
import price_check as PC  # noqa: E402
from agents.validated_base import ValidatedAgent, ValidatedPosition, order_touch  # noqa: E402
from config import settings  # noqa: E402

D = date(2026, 12, 29)                                                      # a Tuesday


def row(symbol="AAA", t="2026-12-29T15:15:00+05:30", opened="2026-12-29T09:15:05+05:30", **kw):
    r = {"strategy": "x", "symbol": symbol, "exchange": "NSE", "product": "MIS", "entry": 100.0, "exit": 101.0, "t": t, "opened": opened, **kw}
    return {k: v for k, v in r.items() if v is not None}


def pos(symbol="AAA", opened="2026-12-29T15:21:04+05:30", px=100.0, **kw):
    return SimpleNamespace(**{"agent": "attn_on", "symbol": symbol, "exchange": "NSE", "product": "CNC", "entry_px": px, "opened": opened, **kw})


def test_which_prices_belong_to_the_day():
    rows = [row("AAA"), row("BBB", opened="2026-12-24T09:15:05+05:30", product="CNC"),                     # bought earlier
            row("CCC", opened=None), row("DDD", t="2026-12-30T09:15:05+05:30"),                         # old row; sold later
            row("EEE", t="2026-12-28T15:15:00+05:30", opened="2026-12-28T09:15:05+05:30"),              # the day before
            row("FFF", t="2026-12-29T08:20:00+05:30", opened="2026-12-01T09:15:05+05:30", product="CNC"),   # an earlier session's
            row("JJJ", opened="2026-12-22T09:15:05+05:30", product="CNC", note="bld0276_fut_ris_05_7df100: time on 20261224"),
            row("KKK", t="2026-12-29T08:20:00+05:30", opened="2026-12-01T09:15:05+05:30", product="CNC", note="catastrophe stop (20261228)"),
            row("NIFTY26D2925200CE", exchange="NFO", product="NRML"), row("NIFTY 50", product="NRML"),
            row("LLL", exchange="BSE")]                                                                    # another exchange's file
    got = PC.booked(D, rows, [pos("GGG"), pos("HHH", opened="2026-12-28T15:21:04+05:30"), pos("III", exchange="NFO", product="NRML")])
    assert got == [("x", "AAA", "exit", 101.0, "15:15", D), ("x", "AAA", "entry", 100.0, "09:15", D), ("x", "BBB", "exit", 101.0, "15:15", D),
                   ("x", "CCC", "exit", 101.0, "15:15", D), ("x", "DDD", "entry", 100.0, "09:15", D),
                   ("x", "JJJ", "exit", 101.0, "15:15", date(2026, 12, 24)), ("x", "KKK", "exit", 101.0, "08:20", date(2026, 12, 28)),
                   ("attn_on", "GGG", "entry", 100.0, "15:21", D)]


@pytest.mark.parametrize("what, px, at, ok", [
    ("entry", 100.0, "09:15", True), ("exit", 95.0, "15:15", True), ("exit", 110.0, "15:15", True),
    ("entry", 110.07, "10:00", True), ("exit", 94.94, "10:00", True),       # the range + 5 bps slippage + 1 bp + a paisa
    ("entry", 110.10, "10:00", False), ("exit", 94.90, "10:00", False),
    ("entry", 97.0, "15:09", True), ("entry", 97.0, "15:10", False), ("entry", 97.0, "15:21", False),       # close 100: 3 % off
    ("entry", 98.1, "15:21", True), ("entry", 101.9, "15:21", True), ("entry", 102.1, "15:21", False),
    ("exit", 97.0, "15:21", True),                                          # an exit may fall anywhere in the range
])
def test_what_looks_wrong(what, px, at, ok):
    bad = PC.looks_wrong([("x", "AAA", what, px, at, D)], {D: {"AAA": (95.0, 110.0, 100.0)}}, 5.0)
    assert (bad == []) == ok
    assert ok or (bad[0].startswith(f"x AAA {what} {px:.2f} at {at} (") and len(bad) == 1)


def test_a_price_without_a_row_in_its_days_file_is_not_judged():
    files = {D: {"AAA": (95.0, 110.0, 100.0)}, date(2026, 12, 24): None}
    assert PC.looks_wrong([("x", "ZZZ", "exit", 1.0, "10:00", D), ("x", "AAA", "exit", 1.0, "09:15", date(2026, 12, 24)),
                          ("x", "AAA", "exit", 1.0, "09:15", date(2026, 12, 23))], files, 5.0) == []


@pytest.fixture
def files(tmp_path, monkeypatch):
    """The data layer's daily file with 28 and 29 December and 1 January."""
    monkeypatch.setenv("BUILDER_DATA_DIR", str(tmp_path / "builder_data"))
    monkeypatch.setattr(settings, "paper_slippage_bps", 5.0)
    (tmp_path / "builder_data" / "nse").mkdir(parents=True)
    f = BD.DeliveryFile(BD.Builder().root / "nse")
    for d in (date(2026, 12, 28), D, date(2027, 1, 1)):
        f.append(BD.ymd(d), pd.DataFrame([{**{c: 1.0 for c in BD.DELIVERY_COLS}, "date": BD.ymd(d), "symbol": "AAA", "bars_symbol": "AAA",
                                           **({"low": 85.0, "high": 95.0, "close": 90.0} if d.day == 28 else {"low": 95.0, "high": 110.0, "close": 100.0})}]))
    return f


@pytest.fixture
def log():
    lines = []
    sink = PC.logger.add(lambda m: lines.append((m.record["level"].name, m.record["message"])), level="INFO")
    yield lines
    PC.logger.remove(sink)


def test_the_mistake_it_was_made_for(files, log):
    """A purchase of 15:21 at the lowest offer of the closing auction's book: named the next morning, before it is even sold."""
    book = {"ltp": 100.0, "bid": 103.0, "ask": 97.0}
    out = PC.run(date(2026, 12, 30), [], [pos(px=book["ask"])])
    assert len(out["bad"]) == 1 and "attn_on AAA entry 97.00 at 15:21" in out["bad"][0] and "-3.0 % from the official close" in out["bad"][0]
    assert [x for x, _ in log] == ["ERROR"] and "1 of 1 booked share prices look wrong" in log[0][1]
    assert PC.run(date(2026, 12, 30), [], [pos(px=order_touch(book, "BUY"))])["bad"] == []


def test_the_allowance_is_the_paper_slippage_of_the_settings(files, monkeypatch):
    high = [row(t="2026-12-29T15:15:00+05:30", opened=None, exit=110.5)]                                    # 0.45 % above the high
    assert len(PC.run(date(2026, 12, 30), high, [])["bad"]) == 1
    monkeypatch.setattr(settings, "paper_slippage_bps", 50.0)
    assert PC.run(date(2026, 12, 30), high, [])["bad"] == []


def test_an_exit_is_judged_by_the_day_its_note_names(files):
    late = {"opened": "2026-12-18T09:15:05+05:30", "product": "CNC", "exit": 90.0}
    assert len(PC.run(date(2026, 12, 30), [row(**late, note="r: time on 20261228")], [])["bad"]) == 0        # 28 Dec: 85 - 95
    assert len(PC.run(date(2026, 12, 30), [row(**late, note="r: time")], [])["bad"]) == 1                    # 29 Dec: 95 - 110


def test_a_clean_day(files, log):
    out = PC.run(date(2026, 12, 30), [row("AAA"), row("ZZZ")], [])
    assert out == {"day": "2026-12-29", "prices": 4, "bad": [], "unknown": 2}
    assert log == [("INFO", "[price-check] 2026-12-29: 4 booked share prices compared with the exchange's daily file, none looks wrong (2 not in the file)")]


def test_a_missing_file_is_said_and_nothing_is_judged(files, log):
    out = PC.run(date(2026, 12, 31), [row(t="2026-12-30T15:15:00+05:30", opened=None)], [])
    assert out == {"day": "2026-12-30", "prices": 1, "bad": None} and [x for x, _ in log] == ["WARNING"]


@pytest.mark.parametrize("today, checked", [(date(2026, 12, 30), "2026-12-29"), (date(2027, 1, 2), "2027-01-01"),       # Saturday
                                            (date(2027, 1, 3), None), (date(2027, 1, 4), None)])                         # Sunday, Monday
def test_each_trading_day_is_checked_once(files, today, checked):
    assert PC.run(today, [], []).get("day") == checked


def test_it_reads_the_ledger_and_the_open_positions(files):
    agent = SimpleNamespace(positions=lambda: [pos(px=120.0)])
    with patch.object(PM.performance, "trades", [row("AAA", entry=120.0)]), \
            patch.dict("agents.strategy_agents.ALL_AGENTS", {"a": agent, "b": object()}, clear=True):
        out = PC.run(date(2026, 12, 30))
    assert out["prices"] == 3 and len(out["bad"]) == 2


@pytest.mark.parametrize("on", [True, False])
def test_the_job_exists_only_with_the_data_layer(on):
    async def jobs():
        s = PS.PlatformScheduler()
        with patch.object(settings, "builder_data_enabled", on), patch.object(PS.settings, "builder_data_enabled", on):
            s.start()
        try:
            return {j.id: j for j in s._sched.get_jobs()}
        finally:
            s._sched.shutdown(wait=False)
    j = asyncio.run(jobs())
    assert ("price_check" in j) == on
    assert not on or [str(f) for f in j["price_check"].trigger.fields][5:7] == ["6", "50"]


def test_the_job_never_raises(log):
    with patch.object(PC, "run", side_effect=RuntimeError("damaged file")) as run, \
            patch.object(PS, "_now_ist", return_value=datetime(2026, 12, 30, 6, 50)):
        asyncio.run(PS.PlatformScheduler._price_check())
    assert run.call_args.args == (date(2026, 12, 30),) and [x for x, _ in log] == ["ERROR"]


def test_every_ledger_row_says_when_its_trade_was_opened(tmp_path):
    a = ValidatedAgent()
    a.name, a.LAB_ID, a.VERSION = "x", "L", "v"
    p = ValidatedPosition("P1", "x", "AAA", "NSE", "MIS", "BUY", 10, 100.0, 100.0, "2026-12-29T09:15:05+05:30")
    a._positions[p.oid] = p
    with patch.object(PM, "FILE", tmp_path / "performance.json"), patch.object(a, "_save_book"):
        ledger = PM.Performance()
        with patch.object(PM, "performance", ledger):
            a._close(p, 101.0, "n")
    assert ledger.trades[0]["opened"] == "2026-12-29T09:15:05+05:30" and ledger.trades[0]["exit"] == 101.0
