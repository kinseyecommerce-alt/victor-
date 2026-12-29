"""
agents/candidate_gaphalf.py - AF2_HALF "gap fade to half the gap" (stratlab/open_scalp.py, OPEN_SCALP.md) as a PAPER
candidate agent, key `gap_half` (owner's request 23 Dec 2026: "Yes build the opening-minutes scalping test"; the one
rule of its 18 that met the frozen add rule).

Rule (open_scalp AF2_HALF, pre-registered; 1-minute bars of the builder's 225 stocks, 2016 -> 22 Dec 2026: 13,156
trades, +Rs 133.9 L at Rs 5 L a trade, PF 1.36; FINAL +Rs 18.2 L, PF 1.15; DSR 0 -> NOT PROVEN, thin margin: FINAL
+Rs 0.3 L at 10 bps a side, +Rs 5.4 L with a late entry):
    gap g       the 09:15 call-auction print (Kite quote ohlc.open at 09:15:05) / the previous session's last close - 1
    signal      2 % <= |g| <= 8 %
    side        FADE: short a gap up, buy a gap down, at the auction price (MIS)
    ranking     largest |g| first, ties by symbol, at most open_scalp.PER_DAY (10) a day
    size        Rs 5 lakh per trade (whole shares) x VALIDATED_GAP_HALF_NOTIONAL_SCALE x the global scale
    target      (auction price + previous close) / 2 = half the gap closed: filled AT the target when a completed
                1-minute bar of 09:15..09:29 traded through it (checked every minute from 09:16:25)
    else        out at 09:30:05 at the quote touch (the study: the 09:30 bar's open)
    no stop

Universe and previous closes are the study's: every stock of the builder's minute store (builder_promoted's
universe_names / prev_closes: a close counts only when that session is the previous trading day with >= 200 bars, so a
stale store means no trades). Fills, SEBI check, corporate-action guard, reconcile and stale-restore are auc_fade's
(`AuctionFadeAgent`). It overlaps auc_fade and gap_close on gaps above 3 % (the study: daily correlation 0.65 with
auc_fade's rule): the agents add up in a stock they all trade.

Documented divergences from the study:
  * the study drops a symbol whose session ends with < 200 bars and needs a 09:30+ bar: look-ahead the agent cannot have
  * the target is booked on completed Kite minute bars, up to a minute after the touch, at the target price (the
    study's own assumption; a real limit order may not fill there)
  * time exit at the 09:30:05 quote touch vs the 09:30 bar's open; quantity from the auction price (the study: after
    slippage)
  * corporate-action ex-dates skipped (the store's bars are unadjusted)
"""
from __future__ import annotations

import asyncio
import hashlib
import inspect
from datetime import date, datetime, time
from typing import Iterable, Optional

import numpy as np
from loguru import logger

import stratlab.open_scalp as OS
import validated_data
from agents.validated_auction import AuctionFadeAgent, AuctionInput, apply_gross_cap
from agents.validated_base import (EX_DATE_GUARD, PlannedTrade, paper_fill_at, paper_marketable, paper_row, serialized,
                                   touch_of, touch_text)
from config import settings
from ist_clock import is_trading_day, now_ist  # noqa: F401  (now_ist: module-level clock the tests patch)

LAB_VARIANT = "AF2_HALF"
LO, HI = 0.02, 0.08
NOTIONAL = OS.TRADE_RS                    # the study's Rs 5 lakh per trade
HOLD_MIN = OS.VARIANTS[LAB_VARIANT][2]    # 15 minutes
OPEN_MIN = OS.OPEN_T                      # 09:15 as minutes after midnight
ENTRY_T = time(9, 15)
ENTRY_DEADLINE = time(9, 17)              # the fill is the auction print; the store read of 225 names takes seconds
EXIT_T = time(9, 30)
EXIT_LAST_RETRY = time(9, 39, 50)
EXIT_RETRY_S = 10
ENTRY_TAG, EXIT_TAG = "VAL-GFH-IN", "VAL-GFH-OUT"

LAB_EXPECTATION = {
    "study": "stratlab/OPEN_SCALP.md (AF2_HALF)",
    "ALL": {"trades": 13156, "net": 13_389_623, "pf": 1.36},
    "FINAL": {"trades": 3595, "net": 1_819_608, "pf": 1.154},
    "FINAL_stress": {"net_10bps": 26_857, "net_without_best_5_days": 1_193_622, "net_late_entry": 535_268},
    "corr_auc_fade": 0.645,
    "per_trade_rs": 500_000,
    "dsr": 0.0,
    "live_only_guards": {
        "corporate_action": "skip a symbol with a price-adjusting corporate action today (skip 'corporate_action')",
        "store_stale": "no previous close for a symbol whose stored last session is not the previous trading day; "
                       "none at all -> skip 'no_data:store_stale'", "ex_date": EX_DATE_GUARD},
    "known_gaps": ["target booked at the target price on completed minute bars", "time exit at the 09:30:05 touch vs "
                   "the 09:30 bar's open", "the study drops sessions that end with < 200 bars (look-ahead)"],
}


def _fingerprint() -> str:
    src = inspect.getsource(OS.symbol_trades) + inspect.getsource(OS.pick) + inspect.getsource(OS.book)
    consts = repr((OS.VARIANTS[LAB_VARIANT], OS.MAX_GAP, OS.PER_DAY, OS.TRADE_RS, OS.SLIP, OS.OPEN_T, OS.MIN_BARS,
                   OS.EPS, LO, HI))
    return hashlib.sha1((src + consts).encode()).hexdigest()


LAB_FINGERPRINT = _fingerprint()


# ── data (module level: tests patch these) ────────────────────────────────────
def universe() -> list[str]:
    """Every stock of the builder's minute store (the study's symbols); validated_data.UNIVERSE without the store."""
    from agents import builder_promoted as BP
    return BP.universe_names({"universe": "NIFTY200"})


def prev_closes(names: list[str], today: date) -> dict[str, float]:
    from agents import builder_promoted as BP
    return BP.prev_closes(names, today)


def day_minutes(symbol: str, day: date) -> Optional[dict]:
    from agents import builder_promoted as BP
    return BP.day_minutes(symbol, day)


# ── the rule (pure) ───────────────────────────────────────────────────────────
def target_of(prev_close: float, auction_px: float) -> float:
    return (float(auction_px) + float(prev_close)) / 2


def plan_gap_half(inputs: Iterable[AuctionInput], notional: float = NOTIONAL,
                  max_per_day: int = OS.PER_DAY) -> tuple[list[PlannedTrade], dict[str, str]]:
    """AF2_HALF's day, as open_scalp.symbol_trades + pick select it: LO <= |g| <= HI (the study's EPS), largest |g|
    first (ties by symbol), at most max_per_day; side = -sign(g); qty = max(1, int(notional // auction_px))."""
    skips: dict[str, str] = {}
    cands = []
    for x in inputs:
        if not (x.prev_close > 0 and x.auction_px > 0):
            skips[x.symbol] = "no_data"
            continue
        g = x.auction_px / x.prev_close - 1
        if abs(g) > OS.MAX_GAP or not (LO - OS.EPS <= abs(g) <= HI + OS.EPS):
            skips[x.symbol] = "no_signal"
            continue
        cands.append((abs(g), x.symbol, -1 if g > 0 else 1, x.auction_px, g))
    cands.sort(key=lambda c: (-c[0], c[1]))
    plan = [PlannedTrade(sym, side, max(1, int(notional // px)), px, "09:15", "09:30", g)
            for _a, sym, side, px, g in cands[:max_per_day]]
    for _a, sym, *_ in cands[max_per_day:]:
        skips[sym] = "not_top10"
    return plan, skips


def target_hit(bars: Optional[dict], side: int, target: float, now_min: int) -> bool:
    """True when a COMPLETED bar (start minute < now_min) of the first HOLD_MIN minutes traded through the target:
    high >= target for a long, low <= target for a short (open_scalp's HALF rule)."""
    if bars is None:
        return False
    tt = np.asarray(bars["tt"], np.int64)
    k = (tt >= OPEN_MIN) & (tt < min(int(now_min), OPEN_MIN + HOLD_MIN))
    if not k.any():
        return False
    if side > 0:
        return bool((np.asarray(bars["h"], float)[k] >= target).any())
    return bool((np.asarray(bars["l"], float)[k] <= target).any())


class GapHalfAgent(AuctionFadeAgent):
    name = "gap_half"
    product = "MIS"
    ENABLE_SETTING = "validated_gap_half_enabled"
    SETTING = "gap_half"
    FLATTEN_CLOSED_ON_RESTORE = True
    LAB_FINGERPRINT = LAB_FINGERPRINT

    @property
    def variant(self) -> str:
        return LAB_VARIANT

    @property
    def LAB_ID(self) -> str:                       # noqa: N802
        return LAB_VARIANT

    @property
    def VERSION(self) -> str:                      # noqa: N802
        return f"{LAB_VARIANT}/open_scalp/v1"

    @property
    def LAB_EXPECTATION(self) -> dict:             # noqa: N802
        return LAB_EXPECTATION

    @property
    def min_gap(self) -> float:
        return LO

    def daily_loss_limit(self) -> float:
        return float(settings.validated_gap_half_daily_loss_stop) * self._scale()

    def dd_limit(self) -> float:
        return float(settings.validated_gap_half_dd_kill) * self._scale()

    def _plan_one(self, x: AuctionInput) -> tuple:
        return plan_gap_half([x])

    # ── entry (09:15:05, own quotes: the builder store's universe) ───────────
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
        ds["entry_done"] = True
        names = await asyncio.to_thread(universe)
        pcs = await asyncio.to_thread(prev_closes, names, today)
        if not pcs:
            self._note("entry", "*", "skip", "no_data:store_stale")
            self._save_book()
            return {"entered": 0, "skipped": "no_data:store_stale"}
        if self._now().time() >= ENTRY_DEADLINE:
            self._note("entry", "*", "skip", "entry_window_missed")
            self._save_book()
            return {"entered": 0, "skipped": "entry_window_missed"}
        if not q:
            q = await asyncio.to_thread(validated_data.quotes, [s for s in names if s in pcs])
        if not q:
            self._note("entry", "*", "skip", "quote_failed")
            self._save_book()
            return {"entered": 0, "skipped": "quote_failed"}
        inputs = []
        for s in names:
            pc = pcs.get(s)
            ap = float((q.get(s) or {}).get("open") or 0.0)
            if not pc or ap <= 0:
                continue
            g = ap / pc - 1
            if not (LO - OS.EPS <= abs(g) <= HI + OS.EPS):
                continue                               # the calendar is read only for names with a signal
            ca = validated_data.price_adjusting_actions(s, today)
            if ca:
                self._note("entry", s, "skip", f"corporate_action: {'; '.join(ca)[:80]}")
                continue
            why = self._payout_only(s, today, float(pc), ap)
            if why:
                self._note("entry", s, "skip", why)
                continue
            inputs.append(AuctionInput(s, float(pc), ap))
        plan, skips = plan_gap_half(inputs, NOTIONAL * self._scale() * self.alloc_scale())
        for s, why in skips.items():
            self._note("entry", s, "skip", why, log=(why != "no_signal"))
        plan, f = apply_gross_cap(plan, float(settings.validated_gap_half_max_gross) * self._scale())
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
                tgt = target_of(pcs[p.symbol], p.entry_ref)
                touch = touch_of(q.get(p.symbol), side, p.entry_ref)    # what a real order sent now would pay
                self._open(p, "MIS", "NSE", fill, oid,
                           meta={"gap": round(float(p.key), 6), "rank": n + 1, "target": round(tgt, 4), **touch})
                self._note("entry", p.symbol, "entered",
                           f"{side} x{p.qty} @ {p.entry_ref} gap {p.key * 100:+.2f}% target {tgt:.2f}"
                           f"{touch_text(touch)}")
                n += 1
            except Exception as exc:
                self.state.errors.append(f"entry {p.symbol}: {exc}"[:200])
                self._note("entry", p.symbol, "skip", f"order_error: {str(exc)[:80]}")
        ds["entered"] = n
        self._save_book()
        logger.info("[{}] {} entries: {} of {} planned", self.name, self.LAB_ID, n, len(plan))
        return {"entered": n, "planned": len(plan)}

    # ── target (every minute 09:16:25 .. 09:29:25, and once more before the time exit) ──
    async def _book_targets(self, now_min: int) -> int:
        today = self._today()
        done = 0
        for p in list(self.positions()):
            tgt = float(p.meta.get("target") or 0)
            if tgt <= 0 or p.opened[:10] != today.isoformat() or not self._still_open(p):
                continue
            try:
                bars = await asyncio.to_thread(day_minutes, p.symbol, today)
            except Exception as exc:
                logger.warning("[{}] minute bars {}: {}", self.name, p.symbol, exc)
                continue
            if not target_hit(bars, p.sign, tgt, now_min) or not self._still_open(p):
                continue
            try:
                _oid, fill = paper_fill_at(p.symbol, p.exchange, "SELL" if p.sign > 0 else "BUY", p.qty, p.product,
                                           round(tgt, 2), EXIT_TAG, "CLOSE")
            except Exception as exc:
                self.state.errors.append(f"target {p.symbol}: {exc}"[:200])
                logger.error("[{}] target exit {} failed: {}", self.name, p.symbol, exc)
                continue
            self._close(p, fill, "target (half the gap)")
            done += 1
        return done

    @serialized
    async def check_targets(self, now: Optional[datetime] = None) -> dict:
        now = now or self._now()
        if not self.positions() or now.time().replace(tzinfo=None) >= EXIT_T:
            return {"closed": 0}
        n = await self._book_targets(now.hour * 60 + now.minute)
        if n:
            self._save_book()
        return {"closed": n, "open": len(self.positions())}

    # ── time exit (09:30:05) ─────────────────────────────────────────────────
    @serialized
    async def exit(self, late: bool = False) -> dict:
        from kite_client import kite_client
        closed = 0
        if late:
            self.reconcile()
        if self.positions():
            closed += await self._book_targets(OPEN_MIN + HOLD_MIN)       # the 09:29 bar, before the time exit
        while True:
            open_ = self.positions()
            if not open_:
                break
            q = await asyncio.to_thread(validated_data.quotes, sorted({p.symbol for p in open_}))
            for p in open_:
                if not self._still_open(p):
                    continue
                qs = q.get(p.symbol) or {}
                if not (float(qs.get("ltp") or 0) > 0 or float(qs.get("bid") or 0) > 0
                        or float(qs.get("ask") or 0) > 0):
                    continue
                try:
                    oid, fill = paper_marketable(p.symbol, p.exchange, "SELL" if p.sign > 0 else "BUY", p.qty,
                                                 p.product, qs, EXIT_TAG)
                except Exception as exc:
                    self.state.errors.append(f"exit {p.symbol}: {exc}"[:200])
                    logger.error("[{}] exit {} failed: {}", self.name, p.symbol, exc)
                    continue
                if late:
                    self._deviation("late_exit", p.symbol)
                self._close(p, fill, "late exit" if late else "09:30 exit", kind="late_exit" if late else "normal")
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
                                              p.product, px, tag=EXIT_TAG, fill_kind="RECONCILE")
                    self._deviation("late_exit", p.symbol, "no quote until 09:39:50")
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
        if is_trading_day(today) and ENTRY_T <= t < ENTRY_DEADLINE and not self.day_state().get("entry_done"):
            out["enter"] = await self.enter()
        if self.positions() and (t >= EXIT_T or any(p.opened[:10] < today.isoformat() for p in self.positions())):
            out["exit"] = await self.exit(late=True)
        elif self.positions():
            out["targets"] = await self.check_targets(now)
        return out

    def parity_audit(self, day=None) -> dict:
        return {"skipped": "the study's universe is the builder's minute store, not the session store"}

    def live_readiness(self) -> dict:
        own = self.live_stats()
        ok = bool(own["trades"] and own["trades"] >= 150 and (own["net"] or 0) > 0 and (own["pf"] or 0) >= 1.15)
        return {"criteria": ">= 150 paper trades, net > 0, PF >= 1.15", "paper": {**own, "met": ok}, "ready": False,
                "note": "read-only: a candidate (DSR 0), the tested auction-print entry is not executable live"}

    def get_status(self) -> dict:
        st = super().get_status()
        st["min_gap"], st["max_gap"] = LO, HI
        st.pop("forward_test_today", None)
        st["next_jobs"] = {"entry": "09:15:05", "targets": "09:16:25 .. 09:29:25", "exit": "09:30:05"}
        return st


async def _sleep(s: float) -> None:          # tests replace it
    await asyncio.sleep(s)
