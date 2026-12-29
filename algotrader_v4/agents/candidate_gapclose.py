"""
agents/candidate_gapclose.py - GF3_8 "gap fade to the close" (stratlab/regular_batch5.py, REGULAR_BATCH5.md) as a
PAPER candidate agent, key `gap_close` (owner's request 23 Dec 2026: "find like auc fade more" -> "Yes build").

Rule (regular_batch5 GF3_8, pre-registered; 2013-2026 daily bars of the 97 NIFTY-100 stocks: 3,303 trades, +Rs 20 L
at Rs 1 L per trade, PF 1.55, FINAL PF 1.43, 14 of 14 calendar years positive; DSR 0 -> NOT PROVEN):
    gap g       the 09:15 call-auction print (Kite quote ohlc.open at 09:15:05) / the previous session's close - 1
    signal      3 % <= |g| <= 8 % (|g| > 20 % never: regular_batch5.MAX_GAP)
    side        FADE: short a gap up, buy a gap down, at the auction price (MIS)
    ranking     largest |g| first, ties by symbol, at most regular_batch5.PER_DAY (10) a day
    size        Rs 1 lakh per trade (whole shares) x VALIDATED_GAP_CLOSE_NOTIONAL_SCALE x the global scale
    exit        15:15:00 at the quote touch (the study exits at the official close: a known gap, reported)
    no stop, no target

It is auc_fade's bet (same gaps, same auction price) held to the close instead of five minutes, so the two agents
add up in a stock both trade. Shares auc_fade's code: inputs, quote retries, corporate-action guard, stale-store
refusal, SEBI check, paper fills (`AuctionFadeAgent`); only the selection, the size, the exit time and the settings
differ. Positions are held out of the 15:15 square-off (overnight=True) so the agent's own 15:15 exit books them
(no race with the square-off); a missed exit is closed at restart (catch_up / _on_stale_restore).

Documented divergences from the study:
  * prev_close = the last 1-minute close of the previous valid session (validated_data, as auc_fade), the study's
    daily close is NSE's official close (closing auction); they differ by a few basis points
  * exit 15:15 at the touch vs the official close
  * corporate-action ex-dates skipped (the study's adjusted bars have no such gap); stale store -> no entries
"""
from __future__ import annotations

import asyncio
import hashlib
import inspect
from datetime import datetime, time
from typing import Iterable, Optional

from loguru import logger

import stratlab.regular_batch5 as RB5
import validated_data
from agents.validated_auction import AuctionFadeAgent, AuctionInput, apply_gross_cap
from agents.validated_base import (EX_DATE_GUARD, PlannedTrade, paper_fill_at, paper_marketable, paper_row, serialized,
                                   touch_of, touch_text)
from config import settings
from ist_clock import is_trading_day, now_ist  # noqa: F401  (now_ist: module-level clock the tests patch)

LO, HI = 0.03, 0.08                       # GF3_8
NOTIONAL = 100_000.0                      # the study's Rs 1 lakh per trade (regular_swing.Book rs)
ENTRY_T = time(9, 15)
ENTRY_DEADLINE = time(9, 16)
EXIT_T = time(15, 15)
EXIT_LAST_RETRY = time(15, 24, 50)
EXIT_RETRY_S = 10
ENTRY_TAG, EXIT_TAG = "VAL-GFC-IN", "VAL-GFC-OUT"

LAB_EXPECTATION = {
    "study": "stratlab/REGULAR_BATCH5.md (GF3_8)",
    "ALL": {"trades": 3303, "net": 2_000_000, "pf": 1.55, "win_pct": 56.0, "years_positive": "14/14"},
    "FINAL": {"net": 399_000, "pf": 1.43},
    "per_trade_rs": 100_000,
    "dsr": 0.0,
    "live_only_guards": {
        "corporate_action": "skip a symbol with a price-adjusting corporate action today (skip 'corporate_action')",
        "store_stale": "no entries when the session store misses the previous trading day (skip "
                       "'no_data:store_stale')", "ex_date": EX_DATE_GUARD},
    "known_gaps": ["exit 15:15 at the touch vs the official close", "prev_close = last 1-minute close vs the "
                   "official close"],
}


def _fingerprint() -> str:
    src = inspect.getsource(RB5.plan) + inspect.getsource(RB5.run_variant) + inspect.getsource(RB5.gaps)
    return hashlib.sha1((src + repr((RB5.MAX_GAP, RB5.PER_DAY, LO, HI, NOTIONAL))).encode()).hexdigest()


LAB_FINGERPRINT = _fingerprint()


def plan_gap_close(inputs: Iterable[AuctionInput], notional: float = NOTIONAL,
                   max_per_day: int = RB5.PER_DAY) -> tuple[list[PlannedTrade], dict[str, str]]:
    """GF3_8's day, as regular_batch5.run_variant selects it: |g| <= MAX_GAP, LO <= |g| <= HI, largest |g| first
    (ties by symbol), at most max_per_day; side = -sign(g); qty = max(1, int(notional // auction_px))."""
    skips: dict[str, str] = {}
    cands = []
    for x in inputs:
        if not (x.prev_close > 0 and x.auction_px > 0):
            skips[x.symbol] = "no_data"
            continue
        g = x.auction_px / x.prev_close - 1
        if abs(g) > RB5.MAX_GAP or not (LO <= abs(g) <= HI):
            skips[x.symbol] = "no_signal"
            continue
        cands.append((abs(g), x.symbol, -1 if g > 0 else 1, x.auction_px, g))
    cands.sort(key=lambda c: (-c[0], c[1]))
    plan = [PlannedTrade(sym, side, max(1, int(notional // px)), px, "09:15", "15:15", g)
            for _a, sym, side, px, g in cands[:max_per_day]]
    for _a, sym, *_ in cands[max_per_day:]:
        skips[sym] = "not_top10"
    return plan, skips


class GapCloseAgent(AuctionFadeAgent):
    name = "gap_close"
    product = "MIS"
    ENABLE_SETTING = "validated_gap_close_enabled"
    SETTING = "gap_close"
    FLATTEN_CLOSED_ON_RESTORE = True
    EXIT_TAG = EXIT_TAG
    LAB_FINGERPRINT = LAB_FINGERPRINT

    @property
    def variant(self) -> str:
        return "GF3_8"

    @property
    def LAB_ID(self) -> str:                       # noqa: N802
        return "GF3_8"

    @property
    def VERSION(self) -> str:                      # noqa: N802
        return "GF3_8/regular_batch5/v1"

    @property
    def LAB_EXPECTATION(self) -> dict:             # noqa: N802
        return LAB_EXPECTATION

    @property
    def min_gap(self) -> float:
        return LO

    def daily_loss_limit(self) -> float:
        return float(settings.validated_gap_close_daily_loss_stop) * self._scale()

    def dd_limit(self) -> float:
        return float(settings.validated_gap_close_dd_kill) * self._scale()

    def _plan_one(self, x: AuctionInput) -> tuple:
        return plan_gap_close([x])

    # ── entry (09:15:05, with auc_fade's quote) ──────────────────────────────
    @serialized
    async def enter(self, q: Optional[dict] = None) -> dict:
        ds = self.day_state()
        today = self._today()
        reason = self.entry_block_reason()
        if reason:
            self._note("entry", "*", "skip", reason)
            return {"entered": 0, "skipped": reason}
        if ds.get("entry_done"):
            self._note("entry", "*", "skip", "already_entered")
            return {"entered": 0, "skipped": "already_entered"}
        if self._now().time() >= ENTRY_DEADLINE:
            self._note("entry", "*", "skip", "entry_window_missed")
            ds["entry_done"] = True
            return {"entered": 0, "skipped": "entry_window_missed"}
        if not validated_data.store_current(today):
            self._note("entry", "*", "skip", "no_data:store_stale")
            ds["entry_done"] = True
            self._save_book()
            return {"entered": 0, "skipped": "no_data:store_stale"}
        if not q:
            q = await asyncio.to_thread(validated_data.quotes, validated_data.UNIVERSE)
        ds["entry_done"] = True
        if not q:
            self._note("entry", "*", "skip", "quote_failed")
            self._save_book()
            return {"entered": 0, "skipped": "quote_failed"}
        inputs = []
        for s in validated_data.UNIVERSE:
            pc = validated_data.prev_close(s, today)
            ap = float((q.get(s) or {}).get("open") or 0.0)
            if not pc or ap <= 0:
                continue
            ca = validated_data.price_adjusting_actions(s, today)
            if ca:
                self._note("entry", s, "skip", f"corporate_action: {'; '.join(ca)[:80]}")
                continue
            why = self._payout_only(s, today, float(pc), ap)
            if why:
                self._note("entry", s, "skip", why)
                continue
            inputs.append(AuctionInput(s, float(pc), ap))
        plan, skips = plan_gap_close(inputs, NOTIONAL * self._scale() * self.alloc_scale())
        for s, why in skips.items():
            self._note("entry", s, "skip", why, log=(why != "no_signal"))
        plan, f = apply_gross_cap(plan, float(settings.validated_gap_close_max_gross) * self._scale())
        if f is not None:
            self._note("entry", "*", "info", f"cap_scaled x{f:.3f}")
            ds["cap_scaled"] = round(f, 4)
        ds["planned"] = [[p.symbol, p.side, p.qty] for p in plan]

        from sebi_compliance import sebi_compliance
        n = 0
        for p in plan:
            side = "BUY" if p.side > 0 else "SELL"
            try:
                ok, _algo, why = sebi_compliance.pre_order_check(
                    strategy=self.name, symbol=p.symbol, exchange="NSE", transaction_type=side, quantity=p.qty,
                    order_type="MARKET", price_at_signal=p.entry_ref, signal_source=f"candidate:{self.LAB_ID}",
                    regime="n/a")
                if not ok:
                    self._note("entry", p.symbol, "skip", f"sebi: {why}")
                    continue
                oid, fill = paper_fill_at(p.symbol, "NSE", side, p.qty, "MIS", p.entry_ref, ENTRY_TAG, "AUCTION")
                sebi_compliance.record_order_id(self.name, p.symbol, oid)
                touch = touch_of(q.get(p.symbol), side, p.entry_ref)    # what a real order sent now would pay
                self._open(p, "MIS", "NSE", fill, oid, overnight=True,
                           meta={"gap": round(float(p.key), 6), "rank": n + 1, **touch})
                self._note("entry", p.symbol, "entered",
                           f"{side} x{p.qty} @ {p.entry_ref} gap {p.key * 100:+.2f}%{touch_text(touch)}")
                n += 1
            except Exception as exc:
                self.state.errors.append(f"entry {p.symbol}: {exc}"[:200])
                self._note("entry", p.symbol, "skip", f"order_error: {str(exc)[:80]}")
        ds["entered"] = n
        self._save_book()
        logger.info("[{}] {} entries: {} of {} planned", self.name, self.LAB_ID, n, len(plan))
        return {"entered": n, "planned": len(plan)}

    def _exit_quote_ok(self, p, qs: dict) -> bool:
        return any(float(qs.get(k) or 0) > 0 for k in ("ltp", "bid", "ask"))

    # ── exit (15:15:00) ──────────────────────────────────────────────────────
    @serialized
    async def exit(self, late: bool = False) -> dict:
        from kite_client import kite_client
        closed = 0
        while True:
            self.reconcile()
            open_ = self.positions()
            if not open_:
                break
            q = await asyncio.to_thread(validated_data.quotes, sorted({p.symbol for p in open_}))
            for p in open_:
                if not self._still_open(p):
                    continue
                qs = q.get(p.symbol) or {}
                if not self._exit_quote_ok(p, qs):
                    continue
                try:
                    oid, fill = paper_marketable(p.symbol, p.exchange, "SELL" if p.sign > 0 else "BUY", p.qty,
                                                 p.product, qs, self.EXIT_TAG)
                except Exception as exc:
                    self.state.errors.append(f"exit {p.symbol}: {exc}"[:200])
                    logger.error("[{}] exit {} failed: {}", self.name, p.symbol, exc)
                    continue
                if late:
                    self._deviation("late_exit", p.symbol)
                self._close(p, fill, "late exit" if late else "15:15 exit", kind="late_exit" if late else "normal")
                closed += 1
            if not self.positions():
                break
            if self._now().time() >= EXIT_LAST_RETRY:
                for p in self.positions():
                    if not self._still_open(p):
                        continue
                    row = paper_row(p.symbol, p.product) or {}
                    px = float((q.get(p.symbol) or {}).get("ltp") or 0) or float(row.get("last_price") or 0) \
                        or p.entry_px
                    kite_client.paper_fill_at(p.symbol, p.exchange, "SELL" if p.sign > 0 else "BUY", p.qty,
                                              p.product, px, tag=self.EXIT_TAG, fill_kind="RECONCILE")
                    self._deviation("late_exit", p.symbol, "no quote until 15:24:50")
                    self._close(p, px, "late exit (no quote)", kind="late_exit")
                    closed += 1
                break
            await _sleep(EXIT_RETRY_S)
        self.day_state()["exit_done"] = True
        self._save_book()
        return {"closed": closed, "open": len(self.positions())}

    @serialized
    async def catch_up(self, now: Optional[datetime] = None) -> dict:
        now = now or self._now()
        today, t = now.date(), now.time().replace(tzinfo=None)
        out: dict = {}
        self.auto_start(today)
        self.reconcile()
        if is_trading_day(today) and ENTRY_T <= t < ENTRY_DEADLINE and not self.day_state().get("entry_done"):
            out["enter"] = await self.enter()
        if self.positions() and (t >= EXIT_T or any(p.opened[:10] < today.isoformat() for p in self.positions())):
            out["exit"] = await self.exit(late=True)
        return out

    def parity_audit(self, day=None) -> dict:
        return {"skipped": "no minute-bar audit for a daily-bar study"}

    def live_readiness(self) -> dict:
        own = self.live_stats()
        ok = bool(own["trades"] and own["trades"] >= 150 and (own["net"] or 0) > 0 and (own["pf"] or 0) >= 1.15)
        return {"criteria": ">= 150 paper trades, net > 0, PF >= 1.15", "paper": {**own, "met": ok}, "ready": False,
                "note": "read-only: a candidate (DSR 0), the tested auction-print entry is not executable live"}

    def get_status(self) -> dict:
        st = super().get_status()
        st["min_gap"], st["max_gap"] = LO, HI
        st.pop("forward_test_today", None)
        st["next_jobs"] = {"entry": "09:15:05", "exit": "15:15:00"}
        return st


async def _sleep(s: float) -> None:          # tests replace it
    await asyncio.sleep(s)
