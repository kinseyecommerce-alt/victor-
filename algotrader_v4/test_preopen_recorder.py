"""Tests of preopen_recorder.py (a fake Kite and made-up prices; no network, no orders): the picks equal what the agents
themselves plan, the exits equal the study's, and a whole recorded day is compared trade by trade."""
import asyncio
import csv
import gzip
import json
import os
import tempfile
from contextlib import contextmanager
from datetime import date, datetime, time, timedelta
from unittest import mock

os.environ.setdefault("PERFORMANCE_FILE", os.path.join(tempfile.mkdtemp(), "performance.json"))

import numpy as np  # noqa: E402
import pytest  # noqa: E402

import agents.candidate_gapclose as GC  # noqa: E402
import agents.candidate_gaphalf as GH  # noqa: E402
import agents.validated_auction as VA  # noqa: E402
import event_calendar  # noqa: E402
import ist_clock  # noqa: E402
import preopen_recorder as R  # noqa: E402
import validated_data as VD  # noqa: E402
from agents.strategy_agents import ALL_AGENTS  # noqa: E402
from config import Settings, settings  # noqa: E402
from ist_clock import _IST  # noqa: E402
from sebi_compliance import sebi_compliance  # noqa: E402
from stratlab import regular_batch24 as RB24  # noqa: E402

DAY, BEFORE = date(2026, 12, 30), 20261229                       # a Wednesday and the session before it
NEAR = list(VD.UNIVERSE)[:40]
WIDE = NEAR + [f"WIDE{i}" for i in range(40)]


def at(hh, mm, ss=0, day=DAY):
    return datetime.combine(day, time(hh, mm, ss))


@contextmanager
def market(pcs, trail=0.0, scale=1.0, cap=None, guard=False, splits=(), paid=None, **more):
    """The agents' settings and the stored previous closes of a made-up day; everything is put back after."""
    new = {"preopen_recorder_enabled": True, "validated_notional_scale": 1.0, "validated_auction_notional_scale": scale,
           "validated_auction_variant": "2PCT", "validated_auction_trail_pct": trail, "validated_ex_date_guard": guard,
           **more}
    if cap:
        new |= {f"validated_{x}_max_gross": cap for x in ("auction", "gap_close", "gap_half")}
    store = {"symbols": {s: [VD.SessionSummary(BEFORE, 375, 1e6, pcs[s], 555, pcs[s])] for s in NEAR if s in pcs}}
    days = {n: ALL_AGENTS[n]._day for n in R.AGENTS}
    pats = [mock.patch.object(settings, k, v) for k, v in new.items()]
    pats += [mock.patch.object(VD, "_cache", store), mock.patch.object(GH, "universe", lambda: WIDE),
             mock.patch.object(GH, "prev_closes", lambda ns, day: {s: pcs[s] for s in ns if s in pcs} if day == DAY else {}),
             mock.patch.object(event_calendar, "_price_actions", {s: [(DAY, "Bonus 1:1")] for s in splits}),
             mock.patch.object(event_calendar, "_entitlements", {s: [(DAY, "dividend", x)] for s, x in (paid or {}).items()}),
             mock.patch.object(event_calendar, "_loaded_at", at(8, 55))]
    for p in pats:
        p.start()
    R._state.clear()
    try:
        yield
    finally:
        for p in reversed(pats):
            p.stop()
        R._state.clear()
        for n, d in days.items():
            ALL_AGENTS[n]._day = d


class Kite:
    """Quotes from {share: {"09:00": expected price, "09:07": ...}} (the newest one not after `now`)."""

    def __init__(self, book, session=True, old=()):
        self.book, self.session, self.old, self.now, self.calls, self.fail = book, session, set(old), None, [], 0

    def has_session(self):
        return self.session

    def quote_kite(self, ins):
        self.calls.append(ins)
        if self.fail:
            self.fail -= 1
            raise RuntimeError("Kite is down")
        out = {}
        for key in ins:
            s, t = key.split(":")[1], self.now.strftime("%H:%M")
            if s not in self.book:
                continue
            px = [v for k, v in sorted(self.book[s].items()) if k <= t]
            done = t >= "09:12"
            out[key] = {"last_price": px[-1] if done and px else 100.0, "volume": 2000 if done else 0,
                        "ohlc": {"open": px[-1] if px else 0, "close": 100.0}, "buy_quantity": 700, "sell_quantity": 900,
                        "depth": {"buy": [{"price": 99.5, "quantity": 10}], "sell": []},
                        "timestamp": self.now - timedelta(days=s in self.old, seconds=2)}
        return out

    def __getattr__(self, name):                                 # any other call (an order!) fails the test
        raise AssertionError(name)


def snap(k, tmp, hh, mm, ss, **kw):
    k.now = at(hh, mm, ss)
    return R.snapshot(k.now, k, tmp, is_td=lambda d: d.weekday() < 5, **kw)


def morning(k, tmp):
    for i in range(28):
        assert "rows" in snap(k, tmp, 9, i // 2, 20 + 30 * (i % 2))


def bars(points, open_px, minutes=375):
    """1-minute bars as builder_promoted.day_minutes gives them: straight lines through {minute: price}."""
    m = np.interp(np.arange(minutes + 1), list(points), list(points.values())).round(2)
    o, c = m[:-1].copy(), m[1:]
    o[0] = open_px
    return {"tt": np.arange(minutes) + 555, "o": o, "h": np.maximum(o, c), "l": np.minimum(o, c), "c": c, "v": np.ones(minutes)}


def net_of(name, side, qty, pc, p0, b, trail):
    """The study's own result for this quantity."""
    _lo, _hi, hold, _rs, slip = RB24.SHARES[name]
    w = RB24.walk(b["o"], b["h"], b["l"], b["c"], side, hold, *(("RUN", trail / 100) if trail else (None, 0.0)),
                  target=(p0 + pc) / 2 if name == "gap_half" else None)
    return round(RB24.money(w[0], w[1], side, qty * p0 * (1 + side * slip) * 1.0000001, slip), 2)


# ── recording ────────────────────────────────────────────────────────────────────────────────────────────────────
def test_off_by_default_and_only_in_the_opening_session(tmp_path):
    assert Settings.model_fields["preopen_recorder_enabled"].default is False
    k = Kite({"A": {"09:00": 1}})
    with market({}):
        with mock.patch.object(settings, "preopen_recorder_enabled", False):
            assert "off" in snap(k, tmp_path, 9, 7, 50)["skipped"]
        for t in ((9, 0, 0), (9, 14, 0), (9, 14, 20), (9, 15, 5), (15, 34, 0)):
            assert snap(k, tmp_path, *t) == {"skipped": "not the opening session"}
        assert R.snapshot(at(9, 7, 50, date(2026, 12, 27)), k, tmp_path, lambda d: d.weekday() < 5)["skipped"]
        assert snap(Kite({}, session=False), tmp_path, 9, 7, 50) == {"skipped": "no Kite session"}
        with mock.patch.object(R, "MAX_MB", 0):
            assert "MB used" in snap(k, tmp_path, 9, 7, 50)["skipped"]
        assert not k.calls and not list(tmp_path.iterdir())
        assert snap(Kite({}), tmp_path, 9, 7, 50) == {"skipped": "no quotes"} and not list(tmp_path.iterdir())


def test_one_request_a_run_and_the_rows(tmp_path):
    with market({}):
        k = Kite({**{s: {"09:00": 0, "09:03": 101.5} for s in WIDE}, R.INDEX: {"09:00": 25000.0}}, old=["WIDE1"])
        assert snap(k, tmp_path, 9, 0, 20) == {"rows": 81, "at": "09:00:20"}
        assert snap(k, tmp_path, 9, 3, 50) == {"rows": 81, "at": "09:03:50"}
        want = [*VD.UNIVERSE, *WIDE[40:], R.INDEX]               # the 97, the wider list, the index: each name once
        assert k.calls == [[f"NSE:{s}" for s in want]] * 2
        with mock.patch.object(R.time, "monotonic", side_effect=[100.0, 103.4]):       # a slow answer: the time it came
            assert snap(k, tmp_path, 9, 4, 20)["at"] == "09:04:23"
        with mock.patch.object(R, "MAX_NAMES", 60):                                    # Kite takes 500 names a request
            assert len(R.names()) == 61 and R.names()[-1] == R.INDEX
    with open(tmp_path / "20261230.csv", newline="") as fh:
        rows = list(csv.DictReader(fh))
    assert tuple(rows[0]) == R.COLS and len(rows) == 243
    assert rows[81] == {"ts": "09:03:50", "symbol": NEAR[0], "expected": "101.5", "ltp": "100.0", "volume": "0",
                        "buy_qty": "700", "sell_qty": "900", "bid": "99.5", "bid_qty": "10", "ask": "0", "ask_qty": "0",
                        "quote_ts": "09:03:48"}
    assert [r["quote_ts"] for r in rows if r["symbol"] == "WIDE1"] == [f"2026-12-29 09:0{t}" for t in ("0:18", "3:48", "4:18")]
    snaps = R.read_day(tmp_path / "20261230.csv")
    assert list(snaps) == ["09:00:20", "09:03:50", "09:04:23"]
    assert snaps["09:03:50"]["WIDE1"] == {"expected": 0.0, "volume": 0.0, "old": True}         # yesterday's: no price
    k.now = at(9, 7, 50)
    with market({}), mock.patch.object(k, "quote_kite", lambda ins: {"NSE:A": {"ohlc": {"open": 5}}}):       # no time stamp
        assert R.snapshot(k.now, k, tmp_path / "x", lambda d: True)["rows"] == 1
    assert R.read_day(tmp_path / "x" / "20261230.csv") == {"09:07:50": {"A": {"expected": 0.0, "volume": 0.0, "old": True}}}
    assert NEAR[0] not in R.prices(snaps, "09:00:20") and R.prices(snaps, "09:03:50")[NEAR[0]] == 101.5
    assert R.prices(snaps, None) == {}


def test_a_failed_run_costs_that_run_only(tmp_path):
    with market({}), mock.patch.object(R, "default_root", lambda: tmp_path), mock.patch("kite_client.kite_client") as k:
        k.has_session.return_value = True
        k.quote_kite.side_effect = RuntimeError("Kite is down")
        with mock.patch.object(ist_clock, "now_ist", lambda: at(9, 7, 50).replace(tzinfo=_IST)), \
                mock.patch.object(R.logger, "warning") as w, mock.patch.object(R.logger, "info") as info:
            R.run_snapshot(), R.run_snapshot()
            assert w.call_count == 1 and "Kite is down" in w.call_args[0][1]           # the same failure is logged once
            k.quote_kite.side_effect = quotes_0750
            R.run_snapshot()
            k.quote_kite.side_effect = RuntimeError("Kite is down")
            R.run_snapshot()
            assert w.call_count == 2 and not info.called                              # a run that worked in between
            with R._lock:
                R.run_snapshot()
            assert w.call_count == 3 and "still going" in w.call_args[0][1]
    assert [p.name for p in tmp_path.iterdir()] == ["20261230.csv"]


def quotes_0750(ins):
    k = Kite({i.split(":")[1]: {"09:00": 101.0} for i in ins})
    k.now = at(9, 7, 50)
    return k.quote_kite(ins)


def test_which_answer_decides():
    s = {t: {} for t in ("09:04:51", "09:05:21", "09:05:51", "09:06:21", "09:07:51", "09:08:21", "09:11:51", "09:13:51")}
    at_ = lambda *a: R.last_run(s, *a)                            # noqa: E731
    assert at_(R.DECIDE_FROM, R.DECIDE_BY) == "09:07:51" and at_("09:00", R.EARLY) == "09:04:51" and at_(R.MATCHED) == "09:13:51"
    del s["09:07:51"]
    s["09:07:56"] = {}                                            # too late to send an order before 09:08:00
    assert at_(R.DECIDE_FROM, R.DECIDE_BY) == "09:06:21"
    del s["09:06:21"]
    assert at_(R.DECIDE_FROM, R.DECIDE_BY) is None                # nothing after 09:06: no decision


# ── the same trades as the agents ────────────────────────────────────────────────────────────────────────────────
def own_plan(name, q):
    """What the agent itself plans at 09:15:05 with these opening prices (every order refused by the test)."""
    a, now = ALL_AGENTS[name], lambda: at(9, 15, 5).replace(tzinfo=_IST)
    a._day = {}

    async def no_wait(_s):                                       # auc_fade asks again when an opening price is missing
        pass
    with mock.patch.object(VA, "now_ist", now), mock.patch.object(GC, "now_ist", now), mock.patch.object(GH, "now_ist", now), \
            mock.patch.object(VA, "_sleep", no_wait), mock.patch.object(VD, "quotes", lambda ins: q), \
            mock.patch.object(type(a), "entry_block_reason", lambda self, approval=True: None), \
            mock.patch.object(type(a), "_save_book", lambda self: None), mock.patch.object(a.state, "errors", []), \
            mock.patch.object(sebi_compliance, "pre_order_check", lambda **kw: (False, None, "test")):
        assert asyncio.run(a.enter(q))["entered"] == 0
    return a._day["planned"]


def test_the_picks_equal_the_agents_own_plan():
    rng, n = np.random.default_rng(7), {x: 0 for x in R.AGENTS}
    for i in range(25):
        pcs = {s: float(p) for s, p in zip(WIDE, rng.uniform(40, 6000, 80).round(2)) if rng.random() > .05}
        gap = rng.normal(0, rng.choice([.01, .03]), 80)
        px = {s: round(pcs[s] * (1 + g), 2) for s, g in zip(WIDE, gap) if s in pcs and rng.random() > .05}
        big = sorted(px, key=lambda s: -abs(px[s] / pcs[s] - 1))
        paid = {s: round(abs(pcs[s] - px[s]), 2) for s in big[3:6] if px[s] < pcs[s]}           # gaps that are only a payout
        with market(pcs, scale=float(rng.choice([1, 50])), cap=float(rng.choice([4e5, 1.2e6])), guard=bool(i % 2),
                    splits=big[1:3], paid=paid):
            for name in R.AGENTS:
                mine = R.picks(name, R.closes(DAY)[name], px, DAY)
                assert [[p.symbol, p.side, p.qty] for p in mine] == own_plan(name, {s: {"open": x} for s, x in px.items()})
                assert not {p.symbol for p in mine} & {*big[1:3], *(paid if i % 2 else ())}
                n[name] += len(mine)
    assert min(n.values()) > 40, n
    with market({s: 100.0 for s in WIDE}):                        # a store that misses the last session: no trades
        VD._cache["symbols"] = {s: [VD.SessionSummary(20261224, 375, 1e6, 100.0, 555, 100.0)] for s in NEAR}
        assert R.closes(DAY)["auc_fade"] == R.closes(DAY)["gap_close"] == {} and len(R.closes(DAY)["gap_half"]) == 80


def test_the_exits_equal_the_study():
    rng, seen = np.random.default_rng(3), set()
    for i in range(400):
        pc, side = float(rng.uniform(50, 4000)), int(rng.choice([-1, 1]))
        p0 = round(pc * (1 - side * rng.uniform(.031, .079)), 2)
        walk = p0 * np.exp(np.cumsum(rng.normal(0, rng.choice([.0005, .002]), 376)))
        b = bars(dict(enumerate(walk)), p0)
        if i % 5 == 0:                                            # minutes without a trade are missing in Kite's answer
            keep = np.sort(np.r_[0, 1 + rng.choice(374, 300, replace=False)])
            b = {k: v[keep] for k, v in b.items()}
        full = {k: np.full(375, np.nan) for k in "ohlc"}
        for k in "ohlc":
            full[k][b["tt"] - 555] = b[k]
        for name, trail in (("auc_fade", 0.0), ("auc_fade", 2.0), ("gap_close", 0.0), ("gap_half", 0.0)):
            got = R.result(name, side, 37, pc, p0, b, trail)
            assert got == net_of(name, side, 37, pc, p0, full, trail), (name, i)
            seen.add((name, trail, got > 0))
    assert len(seen) == 8
    assert R.result("auc_fade", 1, 1, 100, 97, None, 0.0) is None
    b = bars({0: 100, 5: 101, 60: 101.5, 120: 99, 374: 99}, 100)  # back to its entry price: that is where the stop waits
    wrong = {**b, "o": np.r_[99.0, b["o"][1:]]}                   # the entry is the official price, not the first bar's
    assert R.result("auc_fade", 1, 37, 103, 100, wrong, 2.0) == R.result("auc_fade", 1, 37, 103, 100, b, 2.0) > -20


# ── a whole day ──────────────────────────────────────────────────────────────────────────────────────────────────
S = dict(zip(("same", "missed", "unfilled", "edge", "stale", "far", "over"), NEAR))
SEEN = {"same": 97.5, "missed": 98.5, "unfilled": 103.0, "edge": 102.5, "stale": 90.0, "far": 91.5, "over": 92.2}
OPEN = {"same": 97.4, "missed": 96.5, "unfilled": 101.0, "edge": 102.0, "stale": 100.5, "far": 91.8, "over": 91.6}


def a_day():
    """Previous close 100 for all. same: fades -2.6 %; missed: only -1.5 % expected; unfilled: +3 % expected, +1 % came;
    edge: opened exactly at the 2 % limit (auc_fade's rule wants more than 2 %, gap_half's takes it); stale: an old quote;
    far: beyond 8 % before and at the open (auc_fade only); over: -7.8 % expected, -8.4 % opened (two rules stop at 8 %)."""
    book = {s: {"09:00": 0, "09:02": 100.4, "09:12": 100.2} for s in WIDE}
    for k, s in S.items():
        book[s] = {"09:00": 100.0, "09:04": (SEEN[k] + 100) / 2, "09:06": SEEN[k], "09:12": OPEN[k]}
    book[R.INDEX] = {"09:00": 25000.0}
    paths = {S["same"]: {0: 97.4, 5: 98.4, 60: 102, 374: 99}, S["missed"]: {0: 96.5, 5: 96, 374: 97},
             S["edge"]: {0: 102, 5: 101, 20: 100, 374: 103}, S["far"]: {0: 91.8, 374: 93}, S["over"]: {0: 91.6, 374: 94}}
    return Kite(book, old=[S["stale"]]), {s: bars(p, OPEN[k]) for k, s in S.items() for p in [paths.get(s)] if p}


@contextmanager
def recorded(tmp, trail=2.0, day_bars=None, **kw):
    k, b = a_day()
    b = b if day_bars is None else day_bars
    opens = {s: {"open": OPEN[k_]} for k_, s in S.items()} | {s: {"open": 100.2} for s in WIDE if s not in S.values()}
    with market({s: 100.0 for s in WIDE}, trail=trail, **kw), mock.patch.object(VD, "quotes", lambda ins: opens), \
            mock.patch.object(R, "day_minutes", lambda s, d: b.get(s)):
        morning(k, tmp)
        yield k


def test_a_whole_day_is_compared_trade_by_trade(tmp_path):
    with recorded(tmp_path):
        with open(tmp_path / "20261230.csv", "a") as f:
            f.write("09:13:59," + S["same"])                      # a line cut short by a restart
        ALL_AGENTS["auc_fade"]._day = {"date": DAY.isoformat(), "planned": [[S[k], 1, 9] for k in
                                                                         ("over", "far", "missed", "same")]}
        ALL_AGENTS["gap_half"]._day = {"date": DAY.isoformat(), "planned": [[S["same"], 1, 9]]}
        ALL_AGENTS["gap_close"]._day = {"date": "2026-12-29", "planned": []}
        assert R.finish(tmp_path, DAY, closed=False) == []        # the market is still open
        assert R.finish(tmp_path, DAY, closed=True) == ["2026-12-30"]
        assert R.finish(tmp_path, DAY, closed=True) == []         # nothing is done twice
        assert sorted(p.name for p in tmp_path.iterdir()) == ["20261230.csv.gz", "20261230.json"]
        d = R.load(tmp_path)["2026-12-30"]
        assert {k: d[k] for k in ("runs", "at", "shares", "priced", "old", "counted")} == {
            "runs": 28, "at": "09:07:50", "shares": 80, "priced": 79, "old": 1, "counted": True}
        assert d["distance"] == round((100.4 / 100.2 - 1) * 100, 3) and d["distance_early"] == d["distance"]
        got = {n: {kind: {r["s"]: r for r in a[kind]} for kind in ("paper", "orders")} for n, a in d["agents"].items()}
        books = {n: ({k for k in S if S[k] in a["paper"]}, {k for k in S if S[k] in a["orders"]},
                     {k for k in S if (a["orders"].get(S[k]) or {}).get("filled")}) for n, a in got.items()}
        assert books == {
            "auc_fade": ({"same", "missed", "far", "over"}, {"same", "unfilled", "edge", "far", "over"},
                         {"same", "edge", "far", "over"}),
            "gap_close": ({"missed"}, {"unfilled", "over"}, {"over"}),
            "gap_half": ({"same", "missed", "edge"}, {"same", "unfilled", "edge", "over"}, {"same", "edge", "over"})}
        assert [d["agents"][n]["as_agent"] for n in R.AGENTS] == [True, None, False]
        assert [d["agents"][n]["trail"] for n in R.AGENTS] == [2.0, 0.0, 0.0]
        b = {s: R.day_minutes(s, DAY) for s in S.values()}
        for n, lakh in (("auc_fade", 1e5), ("gap_close", 1e5), ("gap_half", 5e5)):
            for kind in ("paper", "orders"):
                for s, r in got[n][kind].items():
                    k = next(x for x in S if S[x] == s)
                    seen = OPEN[k] if kind == "paper" else SEEN[k]
                    assert (r["side"], r["gap"], r["open_gap"]) == (1 if seen < 100 else -1, round(seen - 100, 3),
                                                                    round(OPEN[k] - 100, 3))
                    assert r["qty"] == int(lakh // seen)          # an order's size comes from the price it was sent on
                    if r["filled"]:
                        assert r["net"] == net_of(n, r["side"], r["qty"], 100.0, OPEN[k], b[s], 2.0 if n == "auc_fade" else 0)
                        assert r["share"] == round(r["qty"] / 2000, 4)
                    else:
                        assert "net" not in r and "share" not in r
        t = R.summary(tmp_path)
        assert (t["days"], t["counted"], t["first"], t["last"]) == (1, 1, "2026-12-30", "2026-12-30")
        a = t["agents"]["auc_fade"]
        assert (a["sessions"], a["paper_trades"], a["orders_sent"], a["orders_filled"], a["same_trades"]) == (1, 4, 5, 4, 3)
        assert a["paper_net"] == round(sum(r["net"] for r in got["auc_fade"]["paper"].values()), 2) != a["orders_net"]
        assert a["answer"] == "waiting: 1 of 30 sessions, 4 of 60 trades"
        assert a["share_of_auction"] == round((1025 + 1084) / 2 / 2000, 4)             # the middle of 975, 1025, 1084, 1092
        text = R.lines("2026-12-30", d, t)
        assert len(text) == 4 and "28 answers; at 09:07:50 expected prices for 79 of 80 names (1 quotes" in text[0]
        assert "4 trades" in text[1] and "5 sent / 4 filled" in text[1] and "(same 3)" in text[1]
        assert f"(missed {S['missed']}; extra {S['edge']})" in text[1] and "NOT the shares" not in text[1]
        assert f"(missed {S['missed']}; extra {S['over']})" in text[2] and "2 sent / 1 filled" in text[2]
        assert "NOT the shares the agent planned" in text[3]
    with gzip.open(tmp_path / "20261230.csv.gz", "rt", newline="") as fh:
        rows = list(csv.DictReader(fh))
    assert {r["symbol"]: float(r["expected"]) for r in rows if r["ts"] == "official"}[S["far"]] == 91.8
    assert sum(r["ts"] == "previous" and r["expected"] == "100.0" for r in rows) == 80
    assert len(R.read_day(tmp_path / "20261230.csv.gz")) == 28    # the added blocks are not read as answers


def test_a_day_without_prices_or_bars(tmp_path):
    with recorded(tmp_path, day_bars={}):
        assert R.finish(tmp_path, DAY, closed=True) == []         # no minute bars yet: kept for the next day
        assert [p.name for p in tmp_path.iterdir()] == ["20261230.csv"]
        with mock.patch.object(VD, "quotes", side_effect=AssertionError):              # an earlier day: from the file only
            assert R.finish(tmp_path, date(2026, 12, 31), closed=False) == ["2026-12-30"]
        d = R.load(tmp_path)["2026-12-30"]
        assert d["shares"] == 80 and d["counted"] and {r["net"] for r in d["agents"]["auc_fade"]["paper"]} == {None}
        assert R.summary(tmp_path)["agents"]["auc_fade"]["paper_net"] == 0
    later = tmp_path / "late"
    with recorded(later):
        snaps = R.read_day(later / "20261230.csv")
        some = {t: {s: {**r, "expected": 0.0} if i > 63 and "09:06" <= t < "09:08" else r
                    for i, (s, r) in enumerate(x.items())} for t, x in snaps.items()}
        opens = R.official(DAY, DAY, snaps)
        assert R.compare(DAY, snaps, opens, R.closes(DAY))["counted"] is True
        bad = R.compare(DAY, some, opens, R.closes(DAY))
        assert (bad["priced"], bad["shares"]) == (63, 80)         # 64 of 80 would be enough
        assert (bad["counted"], bad["agents"], bad["why"]) == (False, {}, "too few expected prices before 09:08")
        assert R.compare(DAY, snaps, {}, R.closes(DAY))["why"] == "no official opening prices"
        none = R.compare(DAY, {}, opens, R.closes(DAY))
        assert (none["at"], none["counted"], none["shares"]) == (None, False, 0)
        assert list(R.compare(DAY, snaps, opens, {**R.closes(DAY), "auc_fade": {}})["agents"]) == ["gap_close", "gap_half"]
        assert "not counted: too few" in R.lines("x", bad, R.summarise({"x": bad}))[0]
        assert R.summarise({"x": bad})["agents"]["auc_fade"]["sessions"] == 0


def test_one_bad_day_does_not_stop_the_others(tmp_path):
    with market({}), mock.patch.object(VD, "quotes", lambda ins: {}):
        for d in range(1, 9):
            (tmp_path / f"2027010{d}.csv").write_text(",".join(R.COLS) + "\n")
        real = R.read_day
        with mock.patch.object(R, "read_day", lambda f: 1 / 0 if f.stem == "20270101" else real(f)), \
                mock.patch.object(R.logger, "warning") as w:
            assert R.finish(tmp_path, date(2027, 1, 7), closed=False) == ["2027-01-02", "2027-01-03", "2027-01-04"]
            assert w.call_count == 1
        (tmp_path / "20270103.json").write_text("not json")
        assert list(R.load(tmp_path)) == ["2027-01-02", "2027-01-04"]
        assert R.finish(tmp_path, date(2027, 1, 7), closed=False) == ["2027-01-01", "2027-01-05", "2027-01-06"]
        assert (tmp_path / "20270107.csv").exists() and (tmp_path / "20270108.csv").exists()   # today and tomorrow stay


def test_a_quantity_that_never_moved_is_not_the_auctions():
    q = lambda **v: {s: {"expected": 1.0, "volume": x} for s, x in v.items()}          # noqa: E731
    s = {"09:00:20": q(A=0, B=500, C=0), "09:07:50": q(A=0, B=500, C=0), "09:13:50": q(A=70, B=500, C=0)}
    assert R.auction_volume(s) == {"A": 70} and R.auction_volume({}) == {}


# ── the planned use ──────────────────────────────────────────────────────────────────────────────────────────────
def test_the_answer_follows_the_rule_written_beforehand():
    assert (R.READY_SESSIONS, R.READY_TRADES, R.KEEP_TRADES, R.KEEP_NET, R.MAX_SHARE) == (30, 60, 0.8, 0.7, 0.10)
    t = lambda n, net: [{"net": net}] * n                         # noqa: E731
    for args, want in (((29, t(99, 5), t(99, 5), 99, .01), "waiting: 29 of 30 sessions, 99 of 60 trades"),
                       ((40, t(59, 5), t(59, 5), 59, .01), "waiting: 40 of 30 sessions, 59 of 60 trades"),
                       ((30, t(60, -1), t(60, 5), 60, .01), "no: the paper trades themselves lost money"),
                       ((30, t(60, 5), t(60, 5), 47, .01), "no: the orders made only 47 of 60 paper trades"),
                       ((30, t(60, 10), t(60, 6.9), 48, .01), "no: the orders kept only 69% of the paper profit"),
                       ((30, t(60, 10), t(60, 7), 48, None), "open: the auction's quantity is not known"),
                       ((30, t(60, 10), t(60, 7), 48, .10), "yes"),
                       ((30, t(60, 10), t(60, 7), 48, .25), "only smaller: at about 40% of today's size")):
        assert R.answer(*args) == want
    one = lambda s, side, filled=True: {"s": s, "side": side, "filled": filled, "net": 10.0, "share": .04}     # noqa: E731
    day = {"counted": True, "agents": {"auc_fade": {
        "paper": [one("A", 1), one("B", 1)], "orders": [one("A", 1), one("B", -1), one("C", 1, False)]}}}
    s = R.summarise({f"2027-01-{i:02d}": day for i in range(1, 31)} | {"2027-02-01": {"counted": False, "agents": {}}})
    a = s["agents"]["auc_fade"]
    assert (s["days"], s["counted"], a["sessions"], a["same_trades"], a["orders_filled"]) == (31, 30, 30, 30, 60)
    assert a["answer"] == "no: the orders made only 30 of 60 paper trades"         # the same share on the other side is no match
    assert s["agents"]["gap_half"]["answer"].startswith("waiting: 0") and R.summarise({})["agents"]["gap_close"]["sessions"] == 0


# ── the app ──────────────────────────────────────────────────────────────────────────────────────────────────────
def test_the_two_jobs_log_and_never_raise(tmp_path):
    k, b = a_day()
    said = []
    now = lambda *t: mock.patch.object(ist_clock, "now_ist", lambda: at(*t).replace(tzinfo=_IST))      # noqa: E731
    with recorded(tmp_path / "x"), mock.patch.object(R, "default_root", lambda: tmp_path), \
            mock.patch("kite_client.kite_client", k), \
            mock.patch.object(R.logger, "info", lambda f, *a: said.append(f.format(*a))), \
            mock.patch.object(R.logger, "warning", lambda f, *a: said.append("WARNING " + f.format(*a))):
        for i in range(29):                                       # 09:00:20 .. 09:14:20
            k.now = at(9, i // 2, 20 + 30 * (i % 2))
            with now(9, i // 2, 20 + 30 * (i % 2)):
                R.run_snapshot()
        assert len(said) == 1 and said[0].startswith("[preopen] recorded: 28 answers; at 09:07:50 expected prices for 79 of 80")
        with now(9, 20):
            R.run_summary()
        assert said.pop().startswith("WARNING [preopen] nothing compared") and (tmp_path / "20261230.csv").exists()
        with now(15, 34):
            R.run_summary()
        assert len(said) == 5 and all(x.startswith("[preopen] 2026-12-30") for x in said[1:])
        with now(15, 34), mock.patch.object(R, "load", side_effect=RuntimeError("disk")):
            R.run_summary()
        assert said.pop() == "WARNING [preopen] summary failed: disk"
        with now(15, 34), mock.patch.object(settings, "preopen_recorder_enabled", False), mock.patch.object(R, "finish", 1 / 1):
            R.run_summary()
        with mock.patch.object(ist_clock, "now_ist", lambda: datetime(2026, 12, 27, 15, 34, tzinfo=_IST)), \
                mock.patch.object(R, "finish", None):
            R.run_summary()                                       # a Sunday
        assert len(said) == 5
        import main
        seen = main.validated_status()["preopen"]
        assert seen == R.summary() and seen["agents"]["auc_fade"]["paper_trades"] == 4
        with mock.patch.object(R, "summary", side_effect=RuntimeError("disk")):
            assert main.validated_status()["preopen"] == {"error": "disk"}
        json.dumps(seen)


def test_jobs_only_when_enabled():
    import platform_scheduler as P

    async def ids(on):
        s = P.PlatformScheduler()
        with mock.patch.object(settings, "preopen_recorder_enabled", on):
            s.start()
        try:
            return {j.id: j for j in s._sched.get_jobs()}
        finally:
            await s.stop()
    off, on = asyncio.run(ids(False)), asyncio.run(ids(True))
    assert set(on) - set(off) == {"preopen", "preopen_summary"} and not set(off) - set(on)     # nothing else changes
    f = {x.name: str(x) for x in on["preopen"].trigger.fields}
    assert (f["hour"], f["minute"], f["second"]) == ("9", "0-13", "20,50") and on["preopen"].misfire_grace_time == 8
    f = {x.name: str(x) for x in on["preopen_summary"].trigger.fields}
    assert (f["hour"], f["minute"]) == ("15", "34")
