"""Tests of index_quote_recorder.py (a fake Kite; no network)."""
import asyncio
import gzip
import json
from datetime import date, datetime
from unittest import mock

import pytest

import index_quote_recorder as R
from config import settings

NOW, E1, E2 = datetime(2026, 12, 28, 9, 20, 50), date(2026, 12, 29), date(2027, 1, 5)
SPOT = 25512.0


class Kite:
    def __init__(self, session=True, fail=0):
        self.calls, self.session, self.fail = [], session, fail

    def has_session(self):
        return self.session

    def get_instruments(self, ex):
        assert ex == "NFO"
        return [{"name": n, "instrument_type": t, "expiry": e, "strike": float(k), "lot_size": 65,
                 "tradingsymbol": f"{n}{e:%y%b%d}{k}{t}".upper()} for n in ("NIFTY", "BANKNIFTY") for e in (E1, E2)
                for k in range(24000, 27050, 50) for t in ("CE", "PE")]

    def quote_kite(self, ins):
        self.calls.append(ins)
        if self.fail:
            self.fail -= 1
            raise RuntimeError("Kite is down")
        out = {}
        for i in ins:
            if i == R.SPOT:
                out[i] = {"last_price": SPOT}
            elif "25500" in i:                              # at the money: one tick wide, deep
                out[i] = {"last_price": 100.0, "volume": 5, "oi": 7, "depth": {
                    "buy": [{"price": 99.95, "quantity": 6500}], "sell": [{"price": 100.0, "quantity": 6500}]}}
            else:                                           # the others: a lot at the touch, 10 lots two levels down
                out[i] = {"last_price": 10.0, "volume": 1, "oi": 2, "depth": {
                    "buy": [{"price": 9.9, "quantity": 65}, {"price": 9.7, "quantity": 6500}],
                    "sell": [{"price": 10.1, "quantity": 65}, {"price": 10.3, "quantity": 6500}]}}
        return out

    def __getattr__(self, name):                       # any other call (an order!) fails the test
        raise AssertionError(name)


@pytest.fixture(autouse=True)
def _fresh():
    R._state.clear()
    yield
    R._state.clear()


def _snap(tmp, now=NOW, kite=None, on=True):
    with mock.patch.object(settings, "index_quote_recorder_enabled", on):
        return R.snapshot(now, kite or Kite(), tmp, lambda d: d.weekday() < 5, pause=0)


def test_off_by_default_and_closed_market(tmp_path):
    assert type(settings).model_fields["index_quote_recorder_enabled"].default is False
    k = Kite()
    assert "off" in _snap(tmp_path, kite=k, on=False)["skipped"]
    assert _snap(tmp_path, datetime(2026, 12, 28, 15, 30), k)["skipped"] == "market closed"
    assert _snap(tmp_path, datetime(2026, 12, 28, 9, 14, 50), k)["skipped"] == "market closed"
    assert _snap(tmp_path, datetime(2026, 12, 27, 10, 0), k)["skipped"] == "market closed"
    assert not k.calls and not list(tmp_path.iterdir())
    assert "session" in _snap(tmp_path, kite=Kite(False))["skipped"]


def test_one_request_a_minute_and_the_rows(tmp_path):
    k = Kite()
    assert _snap(tmp_path, kite=k) == {"rows": 66, "requests": 2}
    assert k.calls[0] == [R.SPOT] and k.calls[1][0] == R.SPOT and len(k.calls[1]) == 67
    assert all("NIFTY26DEC29" in c and "BANK" not in c for c in k.calls[1][1:])        # the nearest expiry only
    assert _snap(tmp_path, datetime(2026, 12, 28, 9, 21, 50), k) == {"rows": 66, "requests": 1} and len(k.calls) == 3
    lines = (tmp_path / "20261228.csv").read_text().splitlines()
    assert lines[0] == ",".join(R.COLS) and len(lines) == 133
    rows = [dict(zip(R.COLS, x.split(","))) for x in lines[1:67]]
    assert [r["strike"] for r in rows[:2]] == ["24700", "24700"] and rows[-1]["strike"] == "26300"
    atm = [r for r in rows if r["atm"] == "1"]
    assert [(r["strike"], r["type"]) for r in atm] == [("25500", "CE"), ("25500", "PE")]
    assert atm[0] == {"ts": "09:20:50", "spot": "25512.0", "expiry": "2026-12-29", "left": "1", "strike": "25500",
                      "type": "CE", "lot": "65", "atm": "1", "bid": "99.95", "ask": "100.0", "bq": "6500", "aq": "6500",
                      "sell1": "99.95", "buy1": "100.0", "sellN": "99.95", "buyN": "100.0", "ltp": "100.0", "volume": "5",
                      "oi": "7"}
    far = rows[0]
    assert (far["sell1"], far["buy1"], far["sellN"], far["buyN"]) == ("9.9", "10.1", "9.72", "10.28")


def test_a_failed_run_waits_and_never_overlaps(tmp_path):
    k = Kite(fail=1)
    with pytest.raises(RuntimeError):
        _snap(tmp_path, kite=k)
    for i in range(R.BACKOFF):
        assert _snap(tmp_path, datetime(2026, 12, 28, 9, 21 + i, 50), k)["skipped"] == "waiting after a failed run"
    assert len(k.calls) == 1
    assert _snap(tmp_path, datetime(2026, 12, 28, 9, 30, 50), k)["rows"] == 66
    with R._lock:
        assert "still going" in _snap(tmp_path, kite=k)["skipped"]
    with mock.patch.object(R, "MAX_MB", 0):
        assert "MB used" in _snap(tmp_path, kite=k)["skipped"]
    with mock.patch.object(R.logger, "warning") as w, mock.patch.object(R, "snapshot", side_effect=RuntimeError("x")):
        R.run_snapshot(), R.run_snapshot()
    assert w.call_count == 1                                                    # the same failure is logged once


def test_cells_and_the_cost_of_one_fill():
    assert [R.band_of(x) for x in (0.5, 5, 19.99, 20, 99, 100, 200, 900)] == ["<5", "5-20", "5-20", "20-50", "50-100",
                                                                             "100-200", "200+", "200+"]
    assert [R.time_of(t) for t in ("09:19:50", "09:30:50", "14:59:50", "15:00:50")] == ["open", "mid", "mid", "late"]
    assert [R._bin(x) for x in (0, 0.024, 0.026, 0.49, 0.52, 1.98, 2.2, 19.9, 55)] == ["0", "0.02", "0.03", "0.49", "0.5",
                                                                                      "2", "2", "20", "20"]
    row = dict.fromkeys(R.COLS, "0")
    q = lambda ts, s, b, **kw: {**row, "ts": ts, "left": "1", "sell1": str(s), "buy1": str(b), "bid": str(s), "ask": str(b),
                                "sellN": str(s), "buyN": str(b), **kw}
    d = R.digest_rows([q("09:18:50", 99.0, 101.0),                               # before the rules trade: not counted
                       q("09:20:50", 99.95, 100.05, atm="1"), q("09:20:50", 99.9, 100.1, sellN="0"),
                       q("12:00:50", 3.95, 4.05), q("12:00:50", 0, 0, bid="7.0", ask="7.2"), q("12:00:50", 0, 0),
                       {"ts": "12:01:50", "left": "1"}])                         # a line cut short by a restart
    assert d["rows"] == 6 and d["left"] == 1 and sorted(d["cells"]) == [
        "other/mid/5-20", "other/mid/<5", "other/open/100-200", "other/open/atm"]
    c = d["cells"]["other/open/100-200"]
    assert c["n"] == 2 and c["h"] == {"0.05": 1, "0.1": 1} and c["s"] == 0.15 and c["lab"] == 2.0
    assert c["t1"] == 0 and c["nb"] == 1 and c["sb"] == 0.05
    assert d["cells"]["other/open/atm"]["n"] == 1
    cheap = d["cells"]["other/mid/<5"]                                           # Rs 4: the lab's floor is 1.25 %
    assert cheap["h"] == {"1.25": 1} and cheap["lab"] == 1.25 and cheap["t1"] == 0
    assert d["cells"]["other/mid/5-20"] == {"n": 1, "no_lot": 1, "s": 0.0, "h": {}, "lab": 0.0, "t1": 0, "nb": 0, "sb": 0.0}
    s = R.summarise({"2026-12-28": d, "2026-12-29": {"left": 0, "rows": 5, "cells": {}}, "junk": 3})
    assert (s["days"], s["expiry_days"], s["first"], s["last"], s["ready"]) == (2, 1, "2026-12-28", "2026-12-29", False)
    assert s["cells"]["other/open/100-200"] == {"quotes": 2, "mean": 0.075, "median": 0.05, "p90": 0.05, "lab": 1.0,
                                                "one_tick": 0.0, "no_lot": 0.0, "big": 0.05, "usable": False}
    assert s["cells"]["other/mid/5-20"]["mean"] is None and s["cells"]["other/mid/5-20"]["no_lot"] == 1.0
    many = {f"2027-01-{i:02d}": {"left": i % 5, "rows": 1, "cells": {"x": {"n": 100, "no_lot": 0, "s": 5.0, "h": {
        "0.05": 100}, "lab": 100.0, "t1": 100, "nb": 0, "sb": 0.0}}} for i in range(1, 31)}
    t = R.summarise(many)
    assert t["ready"] and t["cells"]["x"]["usable"] and t["cells"]["x"]["one_tick"] == 1.0 and t["cells"]["x"]["big"] is None
    assert R.log_line(t)["cells [quotes, mean %, median %, p90 %, lab %]"] == {"x": [3000, 0.05, 0.05, 0.05, 1.0]}
    h = {"0.1": 9, "5": 1}                                                      # the value at index int(q x (n - 1))
    assert (R._pct(h, 0.5), R._pct(h, 0.9), R._pct(h, 1.0), R._pct({}, 0.5)) == (0.1, 0.1, 5.0, None)


def test_a_finished_day_is_summed_and_gzipped(tmp_path):
    k = Kite()
    for m in (20, 21):
        _snap(tmp_path, datetime(2026, 12, 28, 9, m, 50), k)
    with open(tmp_path / "20261228.csv", "a") as f:
        f.write("09:22:50,25512.0,2026-12")                                   # cut short by a restart
    assert R.finish_days(tmp_path, date(2026, 12, 28), closed=False) == []      # the market is still open
    assert R.finish_days(tmp_path, date(2026, 12, 28), closed=True) == ["2026-12-28"]
    assert sorted(p.name for p in tmp_path.iterdir()) == ["20261228.csv.gz", "digest.json"]
    with gzip.open(tmp_path / "20261228.csv.gz", "rt") as f:
        assert len(f.read().splitlines()) == 134
    assert R.finish_days(tmp_path, date(2026, 12, 29), closed=True) == []       # nothing is done twice
    s = R.summary(tmp_path)
    assert s["days"] == 1 and s["expiry_days"] == 0 and not s["ready"]
    atm = s["cells"]["other/open/atm"]
    assert atm["quotes"] == 4 and atm["median"] == 0.03 and atm["lab"] == 1.0 and atm["one_tick"] == 1.0
    far = s["cells"]["other/open/5-20"]
    assert far["quotes"] == 128 and far["mean"] == 1.0 and far["median"] == 1.0 and far["big"] == 2.8
    (tmp_path / "digest.json").write_text("not json")                           # a lost digest is rebuilt from the gzip
    assert R.finish_days(tmp_path, date(2026, 12, 29), closed=True) == ["2026-12-28"] and R.summary(tmp_path) == s
    for d in ("20261229", "20261230", "20261231", "20270101"):
        (tmp_path / f"{d}.csv").write_text(",".join(R.COLS) + "\n")
    assert len(R.finish_days(tmp_path, date(2027, 1, 4), closed=True)) == R.MAX_DIGEST
    assert json.loads((tmp_path / "digest.json").read_text())["2026-12-29"] == {"left": None, "rows": 0, "cells": {}}


def test_expiry_day_cells(tmp_path):
    _snap(tmp_path, datetime(2026, 12, 29, 15, 10, 50))
    R.finish_days(tmp_path, date(2026, 12, 29), closed=True)
    s = R.summary(tmp_path)
    assert s["expiry_days"] == 1 and set(s["cells"]) == {"expiry/late/5-20", "expiry/late/50-100", "expiry/late/atm"}


def test_jobs_only_when_enabled():
    import platform_scheduler as P

    async def ids(on):
        s = P.PlatformScheduler()
        with mock.patch.object(settings, "index_quote_recorder_enabled", on):
            s.start()
        try:
            return {j.id: j for j in s._sched.get_jobs()}
        finally:
            await s.stop()
    want = {"index_quotes", "index_quotes_first", "index_quotes_last", "index_quotes_summary"}
    off, on = asyncio.run(ids(False)), asyncio.run(ids(True))
    assert not want & set(off) and want <= set(on)
    assert set(on) - set(off) == want                                           # nothing else changes with the switch
    second = {str(f) for j in (on["index_quotes"], on["index_quotes_first"], on["index_quotes_last"])
              for f in j.trigger.fields if f.name == "second"}
    assert second == {"50"}
