"""Tests of auc_fade's trailing stop (29 Dec 2026, VALIDATED_AUCTION_TRAIL_PCT, version RUN_2 of stratlab/regular_batch24.py) on
made-up prices: whole days played minute by minute through the live agent must exit where the study exits, the default must be
the 09:20 exit exactly as before, and a kept trade must survive a restart, a missing quote, missing bars and another agent's
trade in the same stock."""
import asyncio
import copy
import json
import os
import re
import sys
import tempfile
from contextlib import contextmanager
from datetime import date, datetime, time, timedelta
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("PERFORMANCE_FILE", os.path.join(tempfile.mkdtemp(), "performance.json"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import numpy as np  # noqa: E402
import pytest  # noqa: E402

import agents.validated_auction as VA  # noqa: E402
import api_v2  # noqa: E402
import bot_state  # noqa: E402
import drift_monitor as DM  # noqa: E402
import event_calendar  # noqa: E402
import paper_book as PB  # noqa: E402
import performance as PM  # noqa: E402
import platform_scheduler as PS  # noqa: E402
import risk_budget  # noqa: E402
import shadow_registry as SR  # noqa: E402
import tick_engine as TE  # noqa: E402
import validated_data as VD  # noqa: E402
from agents.base_agent import overnight_hold_qty  # noqa: E402
from agents.strategy_agents import ALL_AGENTS  # noqa: E402
from agents.validated_base import PlannedTrade  # noqa: E402
from config import Settings, settings  # noqa: E402
from ist_clock import _IST  # noqa: E402
from kite_client import kite_client  # noqa: E402
from performance import performance  # noqa: E402
from sebi_compliance import KillSwitchState, sebi_compliance  # noqa: E402
from stratlab import regular_batch24 as RB24  # noqa: E402

DAY = date(2026, 11, 13)                              # a Friday session
A = ALL_AGENTS["auc_fade"]
SYMS = list(VD.UNIVERSE)[:12]
PIN = "1c6c58b91dc67b6b"
KEYS = ("trading_mode", "paper_data_source", "validated_only", "validated_auction_enabled", "validated_auction_variant",
        "validated_notional_scale", "validated_auction_notional_scale", "validated_auction_trail_pct",
        "validated_auction_max_gross", "paper_slippage_bps", "validated_ex_date_guard")


def at(hh, mm, ss=0, day=DAY):
    return datetime.combine(day, time(hh, mm, ss)).replace(tzinfo=_IST)


def path(points, base=100.0):
    """A session (o, h, l, c) of 375 minutes from {minute: price in % of `base`}: straight lines in between, flat after."""
    m = np.interp(np.arange(376), list(points), [base * v / 100 for v in points.values()]).round(2)
    o, c = m[:-1], m[1:]
    return o, np.maximum(o, c), np.minimum(o, c), c


class World:
    """The clock, the made-up sessions behind the quotes and the minute bars, and what is switched off."""

    def __init__(self, sessions, now, spread=0.0):
        self.s, self.t, self.spread = sessions, now, spread
        self.no_quote, self.no_bars, self.asked = set(), set(), []

    def i(self):
        return self.t.hour * 60 + self.t.minute - 555

    def now(self):
        return self.t

    async def sleep(self, s):
        self.t += timedelta(seconds=s)

    def px(self, s):
        return float(self.s[s][0][min(self.i(), 374)])

    def quotes(self, ins):
        out = {}
        for s in ins:
            if s in self.s and s not in self.no_quote:
                o, h, l, _c = self.s[s]
                px, i = self.px(s), self.i()
                out[s] = {"ltp": px, "open": float(o[0]), "prev_close": 0.0, "bid": round(px - self.spread, 2),
                          "ask": round(px + self.spread, 2), "volume": 1000, "high": float(max([px, *h[:i]])),
                          "low": float(min([px, *l[:i]]))}
        return out

    def bars(self, symbol, day):
        """Kite's answer: the completed minutes and the running one, whose numbers must never be used."""
        self.asked.append((symbol, self.t))
        if symbol in self.no_bars or day != self.t.date():
            return None
        o, h, l, c = self.s[symbol]
        i = min(self.i(), 374)
        k = np.flatnonzero(np.isfinite(c[:i]))
        wild = {"o": 1e6, "h": 1e7, "l": 1e-3, "c": 1.0}
        return {"tt": np.append(k, i) + 555, **{n: np.append(a[k], wild[n]) for n, a in zip("ohlc", (o, h, l, c))},
                "v": np.ones(len(k) + 1)}


@contextmanager
def world(sessions, gaps, trail=2.0, variant="2PCT", now=None, spread=0.0, scale=1.0, slippage=0.0):
    """PAPER with Kite data, a clock that sleeps advance, an empty paper account and ledger; everything put back after.
    gaps: {symbol: the opening gap in %} -> the previous close in the store."""
    w = World(sessions, now or at(9, 15, 5), spread)
    pcs = {s: float(sessions[s][0][0]) / (1 + g / 100) for s, g in gaps.items()}
    store = {"symbols": {s: [VD.SessionSummary(20261112, 375, 1e6, pc, 555, pc)] for s, pc in pcs.items()}, "updated": None}
    saved, toggle = {k: getattr(settings, k) for k in KEYS}, bot_state.is_agent_enabled("auc_fade")
    book = (list(kite_client._paper_orders), copy.deepcopy(kite_client._paper_positions))
    pb = (PB._restore_attempted, PB._last_body, PB._book_day, os.environ.get("PAPER_BOOK_FILE"))
    pats = [patch.object(VA, "now_ist", w.now), patch.object(VA, "_sleep", w.sleep), patch.object(VA, "day_minutes", w.bars),
            patch.object(PB, "now_ist", w.now), patch.object(PM, "now_ist", w.now), patch.object(VD, "quotes", w.quotes),
            patch.object(VD, "_cache", store), patch.object(performance, "trades", []),
            patch.object(TE.tick_engine, "_latest_tick", {}), patch.object(sebi_compliance, "_state", KillSwitchState.ACTIVE),
            patch.object(event_calendar, "_price_actions", {}), patch.object(event_calendar, "_loaded_at", w.t)]
    for p in pats:
        p.start()
    try:
        os.environ["PAPER_BOOK_FILE"] = os.path.join(tempfile.mkdtemp(), "paper_book.json")
        new = ("PAPER", "KITE", True, True, variant, 1.0, scale, trail, 1e7, slippage, False)
        for k, v in zip(KEYS, new):
            setattr(settings, k, v)
        bot_state.set_agent_enabled("auc_fade", True)
        _wipe()
        PB._restore_attempted, PB._last_body, PB._book_day = True, None, PB.session_day()
        yield w
    finally:
        for p in reversed(pats):
            p.stop()
        for k, v in saved.items():
            setattr(settings, k, v)
        bot_state.set_agent_enabled("auc_fade", toggle)
        _wipe()
        A.state.running = False
        kite_client._paper_orders[:], kite_client._paper_positions[:] = book
        PB._restore_attempted, PB._last_body, PB._book_day = pb[:3]
        os.environ.pop("PAPER_BOOK_FILE", None)
        if pb[3] is not None:
            os.environ["PAPER_BOOK_FILE"] = pb[3]


def _wipe():
    """What a restart does to the memory."""
    kite_client._paper_orders.clear()
    kite_client._paper_positions.clear()
    PB._last_body = None
    A._pos.clear()
    A._day, A.day_log, A._kill, A._dd_since = {}, [], None, ""
    A.deviations.clear()
    A.state.errors.clear()
    A.state.trades_today = A.state.pnl_today = 0
    A.state.running = True


def run(coro):
    return asyncio.run(coro)


def row(sym):
    return next((p["quantity"] for p in kite_client._paper_positions if p["tradingsymbol"] == sym and p["product"] == "MIS"), 0)


def play(w, last=(15, 15)):
    """The timetable of a day: 09:15:05, 09:20:00, every minute at :10, 15:15:00."""
    out = [run(A.enter())]
    w.t = at(9, 20)
    out.append(run(A.exit()))
    m = 561
    while m < last[0] * 60 + last[1]:
        w.t = at(m // 60, m % 60, 10)
        run(A.check_trail())
        m += 1
    if last == (15, 15):
        w.t = at(15, 15)
        out.append(run(A.trail_exit()))
    return out


def random_sessions(rng, syms, vol=0.0025):
    """Random walks with paise steps (some days with a trend, now and then a jump), gaps of 2.1-9 % either way."""
    out, gaps = {}, {}
    for s in syms:
        step = rng.normal(rng.normal(0, 1.5e-4), vol, 376) + (rng.random(376) < .003) * rng.normal(0, .01, 376)
        p = rng.uniform(80, 3000) * np.exp(np.cumsum(step))
        o, c = p[:-1].round(2), p[1:].round(2)
        o = (o * (1 + rng.normal(0, 3e-4, 375))).round(2)
        w = np.abs(rng.normal(0, 6e-4, (2, 375)))
        out[s] = (o, (np.maximum(o, c) * (1 + w[0])).round(2), (np.minimum(o, c) * (1 - w[1])).round(2), c)
        gaps[s] = float(rng.choice([-1, 1]) * rng.uniform(2.1, 9))
    return out, gaps


# ── the rule is the study's ──────────────────────────────────────────────────────────────────────────────────────
def test_the_walk_equals_the_study_at_every_minute():
    rng, seen = np.random.default_rng(1), {"kept": 0, "stopped": 0, "to the end": 0}
    for n in range(300):
        side = 1 if n % 2 else -1
        o, h, l, c = random_sessions(rng, ["X"], vol=float(rng.choice([.0003, .0006, .002])))[0]["X"]
        gone = rng.random(375) < rng.choice([0, .02, .3])               # minutes without a trade
        gone[0] = False
        for a in (o, h, l, c):
            a[gone] = np.nan
        p0, px, _own, k, why = RB24.walk(o, h, l, c, side, 5, "RUN", .02)
        kept = not (k == 5 and why == "time")
        have = np.flatnonzero(~gone)
        now = first = None
        for now in range(561, 916):                                     # 09:21 .. 15:15: the first minute that shows the hit
            b = have[have < now - 555]
            bars = {"tt": b + 555, **{x: a[b] for x, a in zip("ohlc", (o, h, l, c))}}
            w = VA.trail_walk(bars, side, p0, 2.0, now)
            if w is None:
                assert not (b >= 5).any()
                continue
            assert w["keep"] == kept and w["last"] == 555 + b[-1]
            if w["hit"] is not None:
                first = now
                break
        if not kept:
            continue
        seen["kept"] += 1
        if why == "stop":
            assert first is not None and w["hit"] == 555 + k == first - 1
            assert px == RB24.first_open(o, c, k + 1)
            seen["stopped"] += 1
        else:
            assert first is None and k == RB24.LAST and now == 915
            seen["to the end"] += 1
    assert seen["stopped"] > 50 and seen["to the end"] > 10, seen


def test_whole_days_exit_where_the_study_exits():
    """12 made-up days of 10 stocks, played by the agent's own timetable: same trades kept, same minute, same price."""
    rng, n = np.random.default_rng(24), {"09:20 exit": 0, "trailing stop": 0, "15:15 exit": 0}
    for _ in range(12):
        ses, gaps = random_sessions(rng, SYMS[:10], vol=float(rng.choice([.0005, .0015])))
        with world(ses, gaps) as w:
            assert play(w)[0]["entered"] == 10
            assert len(performance.trades) == 10 and not A.positions() and not A.deviations
            for t in performance.trades:
                o, h, l, c = ses[t["symbol"]]
                side = 1 if t["side"] == "BUY" else -1
                p0, px, _own, k, why = RB24.walk(o, h, l, c, side, 5, "RUN", .02)
                want = ("09:20 exit", 560) if (k, why) == (5, "time") else \
                    ("trailing stop", 555 + k + 1) if why == "stop" else ("15:15 exit", 915)
                if want == ("trailing stop", 915):                       # reached in the 15:14 bar: sold by the 15:15:00 exit
                    want = ("15:15 exit", 915)
                ts = datetime.fromisoformat(t["t"])
                note = t["note"].split(",")[0]
                assert (note, ts.hour * 60 + ts.minute, t["entry"], t["exit"]) == (*want, p0, px), t
                n[note] += 1
                if note == "09:20 exit":
                    assert "trail_pct" not in t and "against" not in t["note"]
                    continue
                ref = float(o[5])                                         # what the 09:20 exit would have got
                assert (t["trail_pct"], t["px_0920"]) == (2.0, ref)
                assert t["trail_gain_rs"] == round((t["exit"] - ref) * t["qty"] * side, 2)
                assert t["note"] == f"{note}, Rs {t['trail_gain_rs']:+,.0f} against 09:20"
            assert all(p["quantity"] == 0 for p in kite_client._paper_positions)
    assert min(n.values()) > 5, n


def test_pinned_to_the_study():
    assert VA.TRAIL_FINGERPRINT == PIN, "stratlab/regular_batch24.py changed: new study, new version"
    assert RB24.SH_VERSIONS["auc_fade"][VA.TRAIL_VERSION] == ("RUN", VA.TRAIL_PCT / 100) and VA.HOLD_MIN == 5
    assert (VA.TRAIL_END.hour * 60 + VA.TRAIL_END.minute) == RB24.OPEN_T + RB24.LAST


# ── off = as before ──────────────────────────────────────────────────────────────────────────────────────────────
def test_off_by_default_and_for_every_untested_value():
    assert Settings.model_fields["validated_auction_trail_pct"].default == 0.0
    ses = {s: path({0: 100, 5: 99, 60: 96, 374: 95}) for s in SYMS[:3]}          # three shorts in profit at 09:20
    for trail, variant in ((0.0, "2PCT"), (0.0, "3PCT"), (2.0, "3PCT"), (1.0, "2PCT"), (3.0, "2PCT"), (-2.0, "2PCT")):
        with world(ses, dict.fromkeys(ses, 4.0), trail=trail, variant=variant) as w:
            assert A.trail == 0.0 and A.LAB_ID == f"AUC-FADE-{variant}" and A.VERSION == f"{A.LAB_ID}/auction1/v1"
            assert A.LAB_FINGERPRINT == VA.LAB_FINGERPRINT and A.LAB_EXPECTATION is VA.LAB_EXPECTATIONS[variant]
            run(A.enter())
            w.t = at(9, 20)
            assert run(A.exit()) == {"closed": 3, "open": 0}                     # no `kept` key: the old answer
            assert [(t["note"], t["exit"]) for t in performance.trades] == [("09:20 exit", 99.0)] * 3
            assert not any(k in t for t in performance.trades for k in ("trail_pct", "px_0920", "trail_gain_rs"))
            w.t = at(9, 21, 10)
            assert run(A.check_trail()) == {"closed": 0} and not w.asked         # and not one request for bars
            st = A.get_status()["trailing_stop"]
            assert st["pct"] == 0.0 and st["held"] == 0 and st["text"].startswith("off: every trade leaves at 09:20")
            assert ("ignored" in st["text"]) == bool(trail)


def test_on_is_another_rule_with_its_own_record():
    with world({SYMS[0]: path({0: 100})}, {SYMS[0]: 4.0}):
        assert A.LAB_ID == "AUC-FADE-2PCT-RUN_2" and A.VERSION == "AUC-FADE-2PCT-RUN_2/auction1/v1"
        assert A.base_id == "AUC-FADE-2PCT" and A.LAB_FINGERPRINT == f"{VA.LAB_FINGERPRINT}+{PIN}"
        assert A.LAB_EXPECTATION["FINAL"]["trades"] == 672 and A.LAB_EXPECTATION["live_only_guards"] is VA.LIVE_ONLY_GUARDS
        old = {"t": "2026-11-12T09:20:00+05:30", "strategy": "auc_fade", "version": "AUC-FADE-2PCT/auction1/v1", "net": -9e6}
        performance.trades.append(old)
        assert A.ledger_rows() == [] and A.drawdown() == 0.0                     # the earlier rule's trades are not its own
        ready = A.live_readiness()
        assert ready["ready"] is False and "trailing stop" in ready["note"] and "AUC-FADE-2PCT/live" in ready["criteria"]
        lab, src = DM.reference("auc_fade", A)
        assert src == "lab_drift" and (lab["trades"], lab["sessions"], lab["bet"]) == (2626, 1200, "row")
        spec = SR.agent_spec(A)
        assert spec.id == "auc_fade@AUC-FADE-2PCT-RUN_2/auction1/v1" and spec.family == A.LAB_ID
        assert spec.config["backtest_max_dd"] == lab["observed_max_dd"] == 67259.27
        assert risk_budget.scale("auc_fade") == 1.0                                 # the size does not depend on the rule's id
    assert SR.agent_spec(A).family in ("AUC-FADE-3PCT", "AUC-FADE-2PCT")         # off again


def test_the_agents_built_on_it_never_trail():
    kids = [a for a in ALL_AGENTS.values() if isinstance(a, VA.AuctionFadeAgent) and a is not A]
    assert sorted(a.name for a in kids) == ["ban_short", "gap_close", "gap_half", "ipo_short", "rights_short", "split_short"]
    with world({SYMS[0]: path({0: 100})}, {SYMS[0]: 4.0}):
        for a in kids:
            ids = (a.LAB_ID, a.VERSION, a.LAB_FINGERPRINT)
            assert a.trail == 0.0 and not a.trailing() and "trailing_stop" not in a.get_status()
            assert "RUN_2" not in "".join(ids) and PIN not in a.LAB_FINGERPRINT


# ── a kept trade ─────────────────────────────────────────────────────────────────────────────────────────────────
WIN, LOSE = path({0: 100, 5: 99, 60: 90, 120: 95, 374: 95}), path({0: 100, 5: 101, 60: 90, 374: 90})


def test_the_winner_stays_the_loser_leaves_and_the_stop_follows():
    a, b = SYMS[:2]
    with world({a: WIN, b: LOSE}, {a: 4.0, b: 4.0}, spread=0.05, slippage=5.0) as w:
        run(A.enter())
        w.t = at(9, 20)
        assert run(A.exit()) == {"closed": 1, "open": 1, "kept": 1}
        p, = A.positions()
        assert (p.symbol, p.side, p.overnight, performance.trades[0]["symbol"]) == (a, "SELL", True, b)
        assert p.meta["trail"] == 2.0 and p.meta["best_px"] == 99.0 and p.meta["stop_px"] == 100.0    # never worse than the entry
        assert p.meta["px_0920"] == round(99.05 * 1.0005, 2)                       # the ask with the paper slippage
        assert A.trailing() == [p] and overnight_hold_qty()[(a, "MIS")] == -p.qty
        stops = []
        for m in range(561, 615):
            w.t = at(m // 60, m % 60, 10)
            assert run(A.check_trail())["closed"] == 0
            stops.append(p.meta["stop_px"])
        assert stops == sorted(stops, reverse=True) and stops[-1] == round(p.meta["best_px"] * 1.02, 2) < 95      # only ever closer
        st = A.get_status()
        assert st["trailing_stop"]["held"] == 1 and st["positions"][0]["meta"]["stop_px"] == stops[-1]
        while A.positions():                                                       # 90 at 10:15, back up: out near 91.8
            m += 1
            w.t = at(m // 60, m % 60, 10)
            run(A.check_trail())
        t = performance.trades[-1]
        assert t["symbol"] == a and t["stop_px"] == round(t["best_px"] * 1.02, 2) == 91.8 and t["best_px"] == 90.0
        assert 91.8 < t["exit"] < 92.1 and t["exit_kind"] == "normal" and t["trail_gain_rs"] > 0
        assert t["net"] == pytest.approx((t["entry"] - t["exit"]) * t["qty"] - t["cost"], abs=.02) and row(a) == 0
        assert not A.deviations and not overnight_hold_qty().get((a, "MIS"))


def test_the_square_off_leaves_it_and_the_last_exit_takes_it():
    a = SYMS[0]
    ses = {a: path({0: 100, 374: 80})}                                             # falls all day: the stop is never reached
    with world(ses, {a: 4.0}) as w:
        play(w, last=(15, 15 - 1))
        w.t = at(15, 15)
        assert kite_client.squareoff_all_positions(hold=overnight_hold_qty()) == [] and row(a) < 0
        assert run(A.trail_exit()) == {"closed": 1, "open": 0} and row(a) == 0
        t, = performance.trades
        assert t["note"].startswith("15:15 exit, Rs +") and t["exit"] == ses[a][0][360] and t["exit_kind"] == "normal"


def test_a_missed_last_exit_is_done_late():
    a = SYMS[0]
    with world({a: path({0: 100, 374: 80})}, {a: 4.0}) as w:
        play(w, last=(14, 0))
        w.t = at(15, 16, 10)                                                        # the 15:15:00 job never ran
        assert run(A.check_trail()) == {"closed": 1, "open": 0}
        assert performance.trades[0]["exit_kind"] == "late_exit" and A.deviations == {"late_exit": 1}


# ── when something is missing ────────────────────────────────────────────────────────────────────────────────────
def test_no_quote_at_0920_does_not_blind_the_kept_trades():
    a, b = SYMS[:2]                                                                 # a: kept, its stop reached at 09:22
    ses = {a: path({0: 100, 5: 97, 6: 95, 7: 99, 374: 99}), b: LOSE}
    with world(ses, {a: 4.0, b: 4.0}) as w:
        run(A.enter())
        w.t = at(9, 20)
        w.no_quote = {b}                                                            # quoted never: retried to 09:29:50
        assert run(A.exit()) == {"closed": 1, "open": 0, "kept": 1}
        by = {t["symbol"]: t for t in performance.trades}
        assert by[a]["note"].startswith("trailing stop") and by[a]["t"][11:16] == "09:22"
        assert by[b]["exit_kind"] == "late_exit" and by[b]["t"][11:19] >= "09:29:50"
        assert A.deviations == {"late_exit": 1}


def test_an_owed_exit_is_tried_again_until_there_is_a_quote():
    a = SYMS[0]
    with world({a: WIN}, {a: 4.0}) as w:
        play(w, last=(10, 15))
        w.no_quote, m = {a}, 615
        while "stop_hit" not in A.positions()[0].meta:
            w.t = at(m // 60, m % 60, 10)
            run(A.check_trail())
            m += 1
        hit = A.positions()[0].meta["stop_hit"]
        for m in range(m, m + 4):
            w.t = at(m // 60, m % 60, 10)
            assert run(A.check_trail()) == {"closed": 0, "open": 1}
        w.no_quote = set()
        w.t = at(m // 60, m % 60, 40)
        assert run(A.check_trail()) == {"closed": 1, "open": 0}
        t, = performance.trades
        assert t["exit_kind"] == "late_exit" and t["note"].startswith("trailing stop") and m - hit > 3 and A.deviations == {"late_exit": 1}


def test_without_bars_the_last_price_guards_the_last_known_stop():
    a = SYMS[0]
    with world({a: WIN}, {a: 4.0}) as w:
        play(w, last=(10, 10))
        stop = A.positions()[0].meta["stop_px"]
        w.no_bars, m = {a}, 610
        while A.positions():
            assert w.px(a) < stop
            w.t = at(m // 60, m % 60, 10)
            run(A.check_trail())
            m += 1
        t, = performance.trades
        assert t["exit"] >= stop and t["stop_px"] == stop and t["exit_kind"] == "normal" and not A.deviations


def test_another_agents_opposite_trade_in_the_same_stock():
    """The paper account keeps one row per stock and product: 300 bought by another agent hide part of auc_fade's short."""
    a, other = SYMS[0], ALL_AGENTS["bld_promoted"]
    for trail in (2.0, 0.0):
        with world({a: WIN}, {a: 4.0}, trail=trail) as w, patch.object(other, "_positions", {}):
            run(A.enter())
            qty = A.positions()[0].qty
            oid = kite_client.paper_fill_at(a, "NSE", "BUY", 300, "MIS", 100.0, "VAL-BLD-IN", "AUCTION")
            other._open(PlannedTrade(a, 1, 300, 100.0, "09:15", "15:15", 0.0), "MIS", "NSE", 100.0, oid, overnight=True)
            assert row(a) == 300 - qty
            w.t = at(9, 20)
            r = run(A.exit())
            if trail:
                assert r == {"closed": 0, "open": 1, "kept": 1}
                w.t = at(9, 40, 10)
                assert run(A.check_trail()) == {"closed": 0, "open": 1}
                assert kite_client.squareoff_all_positions(hold=overnight_hold_qty()) == [] and row(a) == 300 - qty
                w.t = at(15, 15)
                run(A.trail_exit())
            t, = performance.trades
            assert t["note"].startswith("15:15 exit" if trail else "09:20 exit") and not A.deviations
            assert row(a) == 300 and [p.qty for p in other.positions()] == [300]


def test_a_flat_row_is_still_booked_as_squared_off():
    a = SYMS[0]
    with world({a: WIN}, {a: 4.0}) as w:
        play(w, last=(9, 30))
        kite_client.squareoff_all_positions()                                       # without the list of held quantities
        w.t = at(9, 30, 10)
        run(A.check_trail())
        t, = performance.trades
        assert t["note"].startswith("flattened_by_squareoff") and A.deviations == {"flattened_by_squareoff": 1}


def test_no_real_order_ever():
    a = SYMS[0]
    with world({a: WIN}, {a: 4.0}) as w:
        play(w, last=(10, 20))
        n = len(kite_client._paper_orders)
        settings.trading_mode = "LIVE"
        w.t = at(11, 0, 10)                                                         # the stop is long reached
        with patch.object(kite_client, "_place_once", side_effect=AssertionError("a real order"), create=True):
            assert run(A.check_trail()) == {"closed": 0, "open": 1}
        settings.trading_mode = "PAPER"
        assert len(kite_client._paper_orders) == n and "PAPER only" in A.state.errors[-1]


# ── a restart ────────────────────────────────────────────────────────────────────────────────────────────────────
def _restart(w, *when):
    assert PB.save(force=True)
    _wipe()
    w.t = at(*when)
    out = PB.restore()
    assert out["restored"], out
    return out


def test_a_kept_trade_survives_a_restart_even_with_the_setting_off():
    a = SYMS[0]
    px = RB24.walk(*WIN, -1, 5, "RUN", .02)
    for later in (2.0, 0.0):
        with world({a: WIN}, {a: 4.0}) as w:
            play(w, last=(9, 40))
            _restart(w, 9, 50, 30)
            settings.validated_auction_trail_pct = later
            assert len(A.trailing()) == 1 and row(a) < 0
            assert run(A.catch_up())["trail"] == {"closed": 0, "open": 1}
            m = 591
            while A.positions():
                w.t = at(m // 60, m % 60, 10)
                run(A.check_trail())
                m += 1
            t, = performance.trades
            assert (t["exit"], t["exit_kind"]) == (px[1], "normal") and t["version"] == A.VERSION and not A.deviations


def test_a_restart_decides_what_0920_would_have_decided():
    a, b, c = SYMS[:3]
    ses = {a: WIN, b: LOSE, c: path({0: 100, 5: 97, 10: 94, 20: 99, 374: 99})}      # c: a winner whose stop was reached at 09:32
    with world(ses, dict.fromkeys(ses, 4.0)) as w:
        run(A.enter())
        _restart(w, 9, 50, 30)                                                       # down from 09:15 to 09:50
        out = run(A.catch_up())
        assert out["exit"] == {"closed": 1, "open": 2, "kept": 2} and out["trail"] == {"closed": 1, "open": 1}
        by = {t["symbol"]: t for t in performance.trades}
        assert by[b]["note"] == "late exit" and by[c]["note"].startswith("trailing stop") and set(by) == {b, c}
        assert by[c]["exit_kind"] == by[b]["exit_kind"] == "late_exit" and by[c]["px_0920"] == ses[c][0][5]
        p, = A.positions()
        assert p.symbol == a and p.meta["trail"] == 2.0


def test_without_bars_a_late_decision_uses_the_quote():
    a, b = SYMS[:2]
    with world({a: WIN, b: LOSE}, {a: 4.0, b: 4.0}) as w:
        run(A.enter())
        w.no_bars = {a, b}
        _restart(w, 9, 24, 30)
        assert run(A.catch_up())["exit"] == {"closed": 1, "open": 1, "kept": 1}
        assert A.trailing()[0].symbol == a and performance.trades[0]["symbol"] == b


def test_yesterdays_trade_is_closed_never_kept():
    a = SYMS[0]
    with world({a: WIN}, {a: 4.0}) as w:
        play(w, last=(10, 0))
        assert A.trailing()
        w.t = at(9, 20, day=date(2026, 11, 16))
        assert not A.trailing() and run(A.exit()) == {"closed": 1, "open": 0}
        assert not A.positions() and row(a) == 0
    with world({a: WIN}, {a: 4.0}) as w:                                            # the process was down over the night
        play(w, last=(10, 0))
        assert PB.save(force=True)
        _wipe()
        w.t = at(9, 5, day=date(2026, 11, 16))
        PB.restore()
        run(A.catch_up())
        assert not A.positions() and len(performance.trades) == 1 and row(a) == 0


# ── the quote, the timetable, the dashboard ──────────────────────────────────────────────────────────────────────
def test_quotes_carry_the_days_high_and_low():
    raw = {"NSE:ABB": {"last_price": 99.0, "ohlc": {"open": 104.0, "high": 105.0, "low": 98.5, "close": 100.0}},
           "NSE:X": {"last_price": 5.0}}
    with patch.object(kite_client, "quote_kite", return_value=raw):
        q = VD.quotes(["ABB", "X"])
    assert (q["ABB"]["high"], q["ABB"]["low"], q["ABB"]["open"], q["ABB"]["ltp"]) == (105.0, 98.5, 104.0, 99.0)
    assert (q["X"]["high"], q["X"]["low"]) == (0.0, 0.0)
    with patch.object(kite_client, "quote_kite", side_effect=RuntimeError("down")):
        assert VD.quotes(["ABB"]) == {}


def test_the_timetable():
    jobs = {}

    class Sched:
        def add_job(self, fn, trigger, **kw):
            jobs[kw.get("id")] = (fn, trigger, kw)

        def start(self):
            pass

    s = PS.PlatformScheduler()
    s._sched = Sched()
    s.start()
    _fn, trig, kw = jobs["validated_auc_trail"]
    assert (trig, kw["hour"], kw["minute"], kw["second"]) == ("cron", "9-15", "*", 10) and kw["misfire_grace_time"] == 40
    kw = jobs["validated_auc_trail_exit"][2]
    assert (kw["hour"], kw["minute"], kw["second"], kw["misfire_grace_time"]) == (15, 15, 0, 300)
    assert (jobs["validated_auc_exit"][2]["hour"], jobs["validated_auc_exit"][2]["minute"]) == (9, 20)
    calls = []

    async def called(name, what, *_a, **_k):
        calls.append((name, what))

    with patch.object(s, "_validated_call", called), patch.object(PS, "_trading_today", return_value=True):
        for held, want in (([], []), ([1], [("auc_fade", "check_trail"), ("auc_fade", "trail_exit")])):
            calls.clear()
            with patch.object(A, "trailing", return_value=held):
                run(s._validated_auc_trail())
                run(s._validated_auc_trail_exit())
            assert calls == want
        calls.clear()
        with patch.object(A, "trailing", return_value=[1]), patch.object(PS, "_trading_today", return_value=False):
            run(s._validated_auc_trail())
            run(s._validated_auc_trail_exit())
        assert calls == []


def test_the_dashboard_shows_the_stop():
    a = SYMS[0]
    jobs = [{"id": i, "next_run": "x"} for i in ("validated_auc_exit", "validated_auc_trail", "validated_auc_trail_exit")]
    with world({a: WIN}, {a: 4.0}) as w:
        play(w, last=(9, 40))
        card = api_v2._card("auc_fade", A, jobs)
        assert card["trailing_stop"]["pct"] == 2.0 and card["trailing_stop"]["held"] == 1 and card["lab_id"] == A.LAB_ID
        assert [j["id"] for j in card["next_jobs"]] == ["validated_auc_exit", "validated_auc_trail_exit"]
        p = next(p for p in api_v2.v2_positions()["positions"] if p["strategy"] == "auc_fade")
        assert p["trailing_stop"] == A.positions()[0].meta["stop_px"] and p["product"] == "MIS" and p["overnight"]
        json.dumps([card, p], default=str)
        settings.validated_auction_trail_pct = 0.0
        card = api_v2._card("auc_fade", A, jobs)
        assert card["trailing_stop"]["pct"] == 0.0 and [j["id"] for j in card["next_jobs"]] == ["validated_auc_exit"]
        assert api_v2._card("gap_close", ALL_AGENTS["gap_close"], jobs)["trailing_stop"] is None
    src = Path(__file__).resolve().parent / "frontend/src"
    names = {"pages/Trades.tsx": r"p\?\.trailing_stop", "pages/Strategies.tsx": r"p\?\.meta\?\.trail\b.*stop_px",
             "pages/Overview.tsx": r"validated_auc_trail_exit: '"}
    for f, want in names.items():                                                   # the names the pages read
        assert re.search(want, (src / f).read_text()), f


def test_every_minute_asks_only_for_the_kept_stocks():
    a, b = SYMS[:2]
    with world({a: WIN, b: LOSE}, {a: 4.0, b: 4.0}) as w:
        play(w, last=(9, 31))
        assert {s for s, _t in w.asked} == {a} and len(w.asked) == 10                 # 09:21 .. 09:30, one request each
