"""Tests of stock_quote_recorder.py (a fake Kite; no network)."""
import asyncio
from datetime import date, datetime
from unittest import mock

import stock_quote_recorder as R
from config import settings

NOW, E1, E2 = datetime(2026, 12, 28, 9, 20, 40), date(2026, 12, 29), date(2027, 1, 28)


class Kite:
    def __init__(self, session=True):
        self.calls, self.session = [], session

    def has_session(self):
        return self.session

    def get_instruments(self, ex):
        assert ex == "NFO"
        return [{"name": s, "instrument_type": t, "expiry": e, "strike": float(k), "lot_size": 100,
                 "tradingsymbol": f"{s}{e:%y%b}{k}{t}"} for s in R.STOCKS[:2] for e in (E1, E2)
                for k in range(900, 1110, 10) for t in ("CE", "PE")]

    def quote_kite(self, ins):
        self.calls.append(ins)
        if ins[0].startswith("NSE:"):
            return {i: {"last_price": 1003.0} for i in ins}
        return {i: {"last_price": 20.0, "volume": 5, "oi": 7, "depth": {
            "buy": [{"price": 19.9, "quantity": 50}, {"price": 19.7, "quantity": 500}],
            "sell": [{"price": 20.1, "quantity": 50}, {"price": 20.3, "quantity": 500}]}} for i in ins}

    def __getattr__(self, name):                       # any other call (an order!) fails the test
        raise AssertionError(name)


def _snap(tmp, now=NOW, kite=None, on=True):
    with mock.patch.object(settings, "stock_quote_recorder_enabled", on):
        return R.snapshot(now, kite or Kite(), tmp, lambda d: d.weekday() < 5, pause=0)


def test_off_by_default_and_closed_market(tmp_path):
    assert type(settings).model_fields["stock_quote_recorder_enabled"].default is False
    k = Kite()
    assert "off" in _snap(tmp_path, kite=k, on=False)["skipped"]
    assert _snap(tmp_path, datetime(2026, 12, 28, 15, 30), k)["skipped"] == "market closed"
    assert _snap(tmp_path, datetime(2026, 12, 27, 10, 0), k)["skipped"] == "market closed"
    assert not k.calls and not list(tmp_path.iterdir())
    assert "session" in _snap(tmp_path, kite=Kite(False))["skipped"]


def test_snapshot_and_summary(tmp_path):
    k = Kite()
    assert _snap(tmp_path, kite=k) == {"rows": 12, "stocks": 2} and len(k.calls) == 2
    assert _snap(tmp_path, datetime(2026, 12, 28, 9, 25, 40), k)["rows"] == 12
    lines = (tmp_path / "20261228.csv").read_text().splitlines()
    assert lines[0] == ",".join(R.COLS) and len(lines) == 25
    assert lines[1].split(",")[1:] == ["SBIN", "1003.0", "2026-12-29", "1", "1000.0", "CE", "100", "1", "19.9", "20.1", "19.8",
                                       "20.2", "20.0", "5", "7"]
    with open(tmp_path / "20261228.csv", "a") as f:
        f.write("2026-12-28T09:30:40,SBIN,10")                            # cut short by a restart
    s = R.summary(tmp_path)
    assert s["days"] == 1 and s["all"] == {"quotes": 8, "median": 1.0, "p90": 1.0, "no_lot": 0.0} == s["last5"]
    assert s["stocks"] == {"ICICIBANK": 1.0, "SBIN": 1.0}


def test_lot_price_and_disk_cap(tmp_path):
    assert R.lot_price([{"price": 10, "quantity": 30}], 100) == 0.0 == R.lot_price([], 100)
    assert R.summary(tmp_path / "none")["all"]["median"] is None
    with mock.patch.object(R, "MAX_MB", 0):
        assert "MB used" in _snap(tmp_path)["skipped"]


def test_jobs_only_when_enabled():
    import platform_scheduler as P

    async def ids(on):
        s = P.PlatformScheduler()
        with mock.patch.object(settings, "stock_quote_recorder_enabled", on):
            s.start()
        try:
            return {j.id for j in s._sched.get_jobs()}
        finally:
            await s.stop()
    want = {"stock_quotes", "stock_quotes_first", "stock_quotes_last", "stock_quotes_summary"}
    assert not want & asyncio.run(ids(False)) and want <= asyncio.run(ids(True))
