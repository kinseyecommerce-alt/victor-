"""
agents/validated_auction.py — AUC-FADE (opening-auction fade) as a live PAPER agent, exactly as the lab tested it.

Lab: stratlab/auction.py (rules in its docstring), CONFIRMED by the pre-registered protocol on 3 years of NIFTY-100
minute bars (dd/auction_final/summary.txt). Variant AUC-FADE-3PCT by default (settings.validated_auction_variant
switches to 2PCT; never both): 3PCT is the only one still positive at 5 bps/side stress on FINAL.

    prev_close  close of the last 1-minute bar of the symbol's previous VALID session (>= 200 bars) — from
                validated_data (Kite historical minute candles through the same summarize_sessions as the parity
                test), not Kite's ohlc.close
    auction_px  the official open (Kite quote ohlc.open at 09:15:05) = the 09:15 bar's open
    signal      stratlab.auction.auction_rule (imported, not copied), ranked as stratlab.auction.select ranks:
                largest |gap| first, ties by symbol, at most MAX_PER_DAY; qty = max(1, int(NOTIONAL // auction_px))
    entry       a pre-open MIS order filled at the auction price (kite_client.paper_fill_at, fill_kind AUCTION)
    exit        09:20:00, a marketable LIMIT at the quote touch (bid for a long's SELL, ask for a short's BUY)
    no stop, no target, no other filter

Trailing stop (29 Dec 2026, settings.validated_auction_trail_pct: 0 = off, the rule above; 2 = on, only with 2PCT):
version RUN_2 of stratlab/regular_batch24.py (REGULAR_BATCH24.md: the only one of 72 trailing exits that passed, still
not proven). At 09:20 a trade whose price is better than its stop stays open, every other trade leaves as before. The
stop = 2 % behind the best price since 09:15, never worse than the entry price; it only moves in the trade's favour. A
completed 1-minute bar that reached it = out at the quote touch in the next minute (check_trail, every minute at :10;
the study: the next bar's open); the rest leaves at 15:15:00 (trail_exit). The walk is the study's own code
(trail_walk). With it on the agent has its own LAB_ID and VERSION, so its record starts afresh.

Not executable with real money as tested: the signal reads the FINAL auction price, known only after pre-open
order entry closes (a random moment between 09:08 and 09:10 since 7 Sep 2026; market orders only until 09:05). The
paper record measures whether the effect persists; forward_test.py's "AUC-FADE-3PCT/live" rule (09:06:45 indicative
price) measures the executable variant, preopen_recorder.py which of these trades a limit order sent before 09:08 would
have made. See live_readiness().

Documented divergences from the lab (measured by the parity test, not hidden):
  * the lab drops a candidate whose 09:20..09:29 exit bar is missing (and a day whose session ends up < 200 bars)
    BEFORE ranking — look-ahead the live agent cannot have
  * corporate-action ex-dates (split / bonus / demerger ...) are skipped: the lab's adjusted data has no such gap.
    A live-only data-integrity guard (stratlab.auction has no CA rule), counted under its own skip key
    "corporate_action" and listed in LAB_EXPECTATION["live_only_guards"]
"""
from __future__ import annotations

import asyncio
import hashlib
import inspect
from dataclasses import dataclass
from datetime import date, datetime, time
from typing import Iterable, Optional

import numpy as np
from loguru import logger

import stratlab.auction as A
import stratlab.regular_batch24 as RB24
import validated_data
from agents.validated_base import (EX_DATE_GUARD, PlannedTrade, ValidatedAgent, fingerprint, paper_fill_at,
                                   paper_marketable, paper_row, payout_only, plan_side, serialized, touch_of, touch_text)
from config import settings
from ist_clock import is_trading_day, now_ist  # noqa: F401  (now_ist: module-level clock the tests patch)

ENTRY_T = time(9, 15)
ENTRY_DEADLINE = time(9, 16)            # last moment an entry decision may be made (the fill is the official open)
EXIT_T = time(9, 20)
EXIT_LAST_RETRY = time(9, 29, 50)       # the lab falls back to the first bar before 09:30
ENTRY_RETRY_S = (15, 15, 15)            # 09:15:05 → +15 s, +30 s, +45 s for missing opens
EXIT_RETRY_S = 10
LOOSEST_GAP = min(sp.params["min_gap"] for sp in A.SPECS)     # the lab's candidates_for threshold
MIN_GAP = {"3PCT": 0.03, "2PCT": 0.02}
ENTRY_TAG, EXIT_TAG = "VAL-AUC-IN", "VAL-AUC-OUT"
# the trailing stop (stratlab/REGULAR_BATCH24.md): the one distance that passed, in % of the best price
TRAIL_PCT, TRAIL_VERSION = 2.0, "RUN_2"
TRAIL_FROM, TRAIL_END = time(9, 21), time(15, 15)       # its first check; the last exit
TRAIL_LAST_RETRY = time(15, 24, 50)
TRAIL_LATE_MIN = 2                       # an exit this many minutes behind its own minute is still on time
HOLD_MIN = RB24.SHARES["auc_fade"][2]    # 09:15 -> 09:20

# lab expectation (dd/auction_final/summary.txt, 2.1 bps/side slippage, 2026-11 costs)
LAB_EXPECTATIONS = {
    "3PCT": {"DISC": {"trades": 510, "net_bps": 46.63, "pf": 1.88, "win_pct": 61.0},
             "FINAL": {"trades": 252, "net_bps": 19.84, "pf": 1.32, "win_pct": 56.7},
             "FINAL_stress_5bps": {"net_bps": 14.06, "pf": 1.22}},
    "2PCT": {"DISC": {"trades": 1090, "net_bps": 23.69, "pf": 1.43, "win_pct": 56.4},
             "FINAL": {"trades": 525, "net_bps": 4.27, "pf": 1.08, "win_pct": 53.7},
             "FINAL_stress_5bps": {"net_bps": -1.52, "pf": 0.97}},
    # 2PCT with the trailing stop: 1-minute bars of 1,200 sessions 2022-26, 5 bps/side; the present 09:20 exit on the
    # same trades: DISC 19.0 bps PF 1.34, FINAL 0.8 bps PF 1.01
    "2PCT-RUN_2": {"DISC": {"trades": 1954, "net_bps": 29.39, "pf": 1.49, "win_pct": 40.7},
                   "FINAL": {"trades": 672, "net_bps": 11.58, "pf": 1.18, "win_pct": 37.5},
                   "entry_0.3pct_worse": {"net_bps": -5.19, "note": "every entry 0.3 % worse than the open: a loss"},
                   "study": "stratlab/REGULAR_BATCH24.md", "dsr": 0.0},
}
LIVE_ONLY_GUARDS = {
    "corporate_action": "skip a symbol with a split / bonus / demerger / consolidation / capital reduction ex-date "
                        "today (Kite quote vs an unadjusted stored close); not in stratlab.auction — counted under "
                        "skip key 'corporate_action'",
    "store_stale": "no entries when the session store misses the previous trading day (skip 'no_data:store_stale')",
    "ex_date": EX_DATE_GUARD,
}
for _v in LAB_EXPECTATIONS.values():
    _v["live_only_guards"] = LIVE_ONLY_GUARDS
READINESS_MIN_TRADES = 150
READINESS_MIN_PF = 1.15


async def _sleep(s: float) -> None:          # tests replace it
    await asyncio.sleep(s)


def _fingerprint() -> str:
    src = "".join(inspect.getsource(f) for f in (A.auction_rule, A.select, A.settle, A.session_features))
    consts = repr((A.AUCTION_T, A.EXIT_T, A.EXIT_LATEST, A.MAX_ABS_GAP, A.MAX_PER_DAY, A.NOTIONAL, A.FILL_MODEL,
                   sorted((sp.id, sorted(sp.params.items())) for sp in A.SPECS)))
    return hashlib.sha1((src + consts).encode()).hexdigest()


LAB_FINGERPRINT = _fingerprint()
TRAIL_FINGERPRINT = fingerprint(RB24.first_open, RB24.lock, RB24._phase, RB24.walk, consts={
    "open": RB24.OPEN_T, "minutes": RB24.NM, "last": RB24.LAST, "share": RB24.SHARES["auc_fade"],
    "version": RB24.SH_VERSIONS["auc_fade"][TRAIL_VERSION]})


def day_minutes(symbol: str, day: date) -> Optional[dict]:      # tests replace it
    from agents import builder_promoted as BP
    return BP.day_minutes(symbol, day)


def trail_walk(bars: Optional[dict], side: int, p0: float, pct: float, now_min: int) -> Optional[dict]:
    """RUN_2 on the day's COMPLETED 1-minute bars (those of the minutes before `now_min`, minutes after midnight), with
    the study's own functions: {keep: the 09:20 price (`px`, the open of the first bar from 09:20 on) is better than the
    stop; best, stop: the best price and the stop after the last bar; hit: the minute whose bar reached the stop, or
    None; last: the last bar's minute}. The study sells at the open of the bar after `hit`. None = no bar since 09:20."""
    n = min(now_min - RB24.OPEN_T, RB24.LAST)
    if not bars or n <= HOLD_MIN:
        return None
    m = np.asarray(bars["tt"], np.int64) - RB24.OPEN_T
    ok = (m >= 0) & (m < n)
    if not (m[ok] >= HOLD_MIN).any():
        return None
    o, h, l, c = (np.full(RB24.NM, np.nan) for _ in range(4))
    for a, k in ((o, "o"), (h, "h"), (l, "l"), (c, "c")):
        a[m[ok]] = np.asarray(bars[k], float)[ok]
    x = pct / 100
    best = RB24._phase(o, h, l, c, side, p0, 0, HOLD_MIN, None, p0, None, x, None)[4]
    stop, px = RB24.lock(best, p0, side, x), RB24.first_open(o, c, HOLD_MIN)
    _px, _own, k, why, last_best = RB24._phase(o, h, l, c, side, p0, HOLD_MIN, n, stop, best, "RUN", x, None)
    return {"px": float(px), "keep": bool(side * (px - stop) > 0), "best": float(last_best),
            "stop": float(RB24.lock(last_best, p0, side, x)), "hit": RB24.OPEN_T + int(k) if why == "stop" else None,
            "last": RB24.OPEN_T + int(m[ok].max())}


@dataclass(frozen=True)
class AuctionInput:
    symbol: str
    prev_close: float
    auction_px: float


def plan_auction(inputs: Iterable[AuctionInput], min_gap: float, notional: float = A.NOTIONAL,
                 max_per_day: int = A.MAX_PER_DAY) -> tuple[list[PlannedTrade], dict[str, str]]:
    """The day's trades, exactly as the lab selects them: auction_rule at the lab's loosest threshold, then
    min_gap < |gap| <= MAX_ABS_GAP (stratlab.auction.select), largest |gap| first (ties by symbol), at most
    max_per_day; qty = max(1, int(notional // auction_px)); fade the gap. Returns (plan, {symbol: skip reason})."""
    skips: dict[str, str] = {}
    cands = []
    for x in inputs:
        sig = A.auction_rule(x.prev_close, x.auction_px, LOOSEST_GAP, A.MAX_ABS_GAP)
        if sig is None or not (min_gap < abs(sig[1]) <= A.MAX_ABS_GAP):
            skips[x.symbol] = "no_signal"
            continue
        cands.append((abs(sig[1]), x.symbol, sig[0], x.auction_px))
    cands.sort(key=lambda c: (-c[0], c[1]))
    plan = [PlannedTrade(sym, side, max(1, int(notional // px)), px, "09:15", "09:20", g)
            for g, sym, side, px in cands[:max_per_day]]
    for _g, sym, _s, _p in cands[max_per_day:]:
        skips[sym] = "not_top10"
    return plan, skips


def apply_gross_cap(plan: list[PlannedTrade], cap: float) -> tuple[list[PlannedTrade], Optional[float]]:
    """Scale every quantity by cap / gross when the plan's gross exceeds `cap` (never drops a name)."""
    gross = sum(p.qty * p.entry_ref for p in plan)
    if gross <= cap or gross <= 0:
        return plan, None
    f = cap / gross
    return [PlannedTrade(p.symbol, p.side, max(1, int(p.qty * f)), p.entry_ref, p.entry_t, p.exit_t, p.key)
            for p in plan], f


class AuctionFadeAgent(ValidatedAgent):
    name = "auc_fade"
    product = "MIS"
    COST_KIND = None               # ledger trade_cost NSE MIS → equity_mis, the lab's cost kind
    ENABLE_SETTING = "validated_auction_enabled"
    SETTING = "auction"
    FLATTEN_CLOSED_ON_RESTORE = True

    @property
    def variant(self) -> str:
        v = str(getattr(settings, "validated_auction_variant", "3PCT"))
        return v if v in MIN_GAP else "3PCT"

    @property
    def trail(self) -> float:
        """The trailing stop of the winners at 09:20 in % of the best price, 0.0 = off. Only the tested version: the
        setting must be 2 and the variant 2PCT, anything else is off (get_status says so)."""
        on = self.variant == "2PCT" and float(getattr(settings, "validated_auction_trail_pct", 0.0) or 0.0) == TRAIL_PCT
        return TRAIL_PCT if on else 0.0

    @property
    def base_id(self) -> str:                      # the rule with the 09:20 exit, the one forward_test.py follows
        return f"AUC-FADE-{self.variant}"

    @property
    def LAB_ID(self) -> str:                       # noqa: N802 (interface name)
        return f"{self.base_id}-{TRAIL_VERSION}" if self.trail else self.base_id

    @property
    def LAB_FINGERPRINT(self) -> str:              # noqa: N802
        return f"{LAB_FINGERPRINT}+{TRAIL_FINGERPRINT}" if self.trail else LAB_FINGERPRINT

    @property
    def VERSION(self) -> str:                      # noqa: N802
        return f"{self.LAB_ID}/{A.FILL_MODEL}/v1"

    @property
    def LAB_EXPECTATION(self) -> dict:             # noqa: N802
        return LAB_EXPECTATIONS[f"{self.variant}-{TRAIL_VERSION}" if self.trail else self.variant]

    @property
    def min_gap(self) -> float:
        return MIN_GAP[self.variant]

    def daily_loss_limit(self) -> float:
        return float(settings.validated_auction_daily_loss_stop) * self._scale()

    def dd_limit(self) -> float:
        return float(settings.validated_auction_dd_kill) * self._scale()

    # ── entry (09:15:05) ─────────────────────────────────────────────────────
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
            # the gap must be measured against the previous valid session's close; a store that missed its refresh
            # would hand back an older close (a rule the lab never tested)
            self._note("entry", "*", "skip", "no_data:store_stale")
            ds["entry_done"] = True
            self._save_book()
            return {"entered": 0, "skipped": "no_data:store_stale"}

        pcs = {s: validated_data.prev_close(s, today) for s in validated_data.UNIVERSE}
        attempt = 0
        while True:
            if not q:
                q = await asyncio.to_thread(validated_data.quotes, validated_data.UNIVERSE)
            missing = [s for s in validated_data.UNIVERSE
                       if pcs.get(s) and not float((q.get(s) or {}).get("open") or 0) > 0] if q else []
            if q and not missing:
                break
            if attempt >= len(ENTRY_RETRY_S) or self._now().time() >= ENTRY_DEADLINE:
                break
            logger.info("[{}] {} — retry in {} s", self.name,
                        "quote batch failed" if not q else f"{len(missing)} opens missing", ENTRY_RETRY_S[attempt])
            await _sleep(ENTRY_RETRY_S[attempt])
            attempt += 1
            q = None
        ds["entry_done"] = True
        if not q:
            self._note("entry", "*", "skip", "quote_failed")
            self._save_book()
            return {"entered": 0, "skipped": "quote_failed"}

        inputs = []
        for s in validated_data.UNIVERSE:
            pc = pcs.get(s)
            if not pc:
                self._note("entry", s, "skip", "no_data:prev_close")
                continue
            ap = float((q.get(s) or {}).get("open") or 0.0)
            if ap <= 0:
                self._note("entry", s, "skip", "no_data:open")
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
        if not validated_data.ca_calendar_loaded():
            ds["ca_calendar_unavailable"] = True
            self._note("entry", "*", "info", "ca_calendar_unavailable (proceeding, flagged)")

        notional = A.NOTIONAL * self._scale() * self.alloc_scale()
        plan, skips = plan_auction(inputs, self.min_gap, notional)
        for s, why in skips.items():
            self._note("entry", s, "skip", why, log=(why != "no_signal"))
        plan, f = apply_gross_cap(plan, float(settings.validated_auction_max_gross) * self._scale())
        if f is not None:
            self._note("entry", "*", "info", f"cap_scaled ×{f:.3f}")
            ds["cap_scaled"] = round(f, 4)
        ds["candidates"] = sorted(
            [{"symbol": x.symbol, "prev_close": x.prev_close, "auction_px": x.auction_px,
              "gap_pct": round((x.auction_px / x.prev_close - 1) * 100, 3)} for x in inputs],
            key=lambda c: -abs(c["gap_pct"]))[:20]
        ds["planned"] = [[p.symbol, p.side, p.qty] for p in plan]

        from sebi_compliance import sebi_compliance
        from kite_client import kite_client
        n = 0
        for p in plan:
            side = "BUY" if p.side > 0 else "SELL"
            try:
                ok, _algo, why = sebi_compliance.pre_order_check(
                    strategy=self.name, symbol=p.symbol, exchange="NSE", transaction_type=side, quantity=p.qty,
                    order_type="MARKET", price_at_signal=p.entry_ref, signal_source=f"validated:{self.LAB_ID}",
                    regime="n/a")
                if not ok:
                    self._note("entry", p.symbol, "skip", f"sebi: {why}")
                    continue
                oid, fill = paper_fill_at(p.symbol, "NSE", side, p.qty, "MIS", p.entry_ref, ENTRY_TAG, "AUCTION")
                sebi_compliance.record_order_id(self.name, p.symbol, oid)
                gap = p.entry_ref / next(x.prev_close for x in inputs if x.symbol == p.symbol) - 1
                touch = touch_of(q.get(p.symbol), side, p.entry_ref)    # what a real order sent now would pay
                self._open(p, "MIS", "NSE", fill, oid, meta={"gap": round(gap, 6), "rank": n + 1, **touch})
                self._note("entry", p.symbol, "entered",
                           f"{side} x{p.qty} @ {p.entry_ref} gap {gap * 100:+.2f}%{touch_text(touch)}")
                n += 1
            except Exception as exc:
                self.state.errors.append(f"entry {p.symbol}: {exc}"[:200])
                self._note("entry", p.symbol, "skip", f"order_error: {str(exc)[:80]}")
        ds["entered"] = n
        self._save_book()
        logger.info("[{}] {} entries: {} of {} planned", self.name, self.LAB_ID, n, len(plan))
        return {"entered": n, "planned": len(plan)}

    def _plan_one(self, x: AuctionInput) -> tuple:
        """This agent's own selection on one share (payout_only asks it twice)."""
        return plan_auction([x], self.min_gap)

    def _payout_only(self, s: str, day: date, pc: float, px: float) -> Optional[str]:
        return payout_only(s, day, pc, px, lambda c: plan_side(self._plan_one(AuctionInput(s, c, px))))

    # ── exit (09:20:00) ──────────────────────────────────────────────────────
    def reconcile(self) -> list[str]:
        """Positions whose MIS row is already flat at the broker (e.g. the 15:15 square-off flattened it):
        booked at the row's last price, counted as a deviation."""
        out = []
        for p in self.positions():
            row = paper_row(p.symbol, p.product)
            net = int((row or {}).get("quantity") or 0)
            if net * p.sign >= p.qty or (net - self._others(p)) * p.sign >= p.qty:
                continue
            px = float((row or {}).get("last_price") or 0.0) or p.entry_px
            self._deviation("flattened_by_squareoff", p.symbol)
            self._close(p, px, "flattened_by_squareoff", kind="reconcile")
            out.append(p.symbol)
        return out

    def _others(self, p) -> int:
        """The signed quantity the OTHER agents hold in this position's row: the paper account keeps one net row per
        stock and product, so another agent's opposite trade there makes the row smaller than this position."""
        from agents.strategy_agents import ALL_AGENTS
        return sum(o.sign * o.qty for a in ALL_AGENTS.values() if a.name != self.name for o in a.positions()
                   if (o.symbol, o.product) == (p.symbol, p.product))

    def _exit_order(self, p, qs: dict) -> Optional[float]:
        """The exit order at the quote touch -> its fill. None: no usable quote, or the order failed (tried again)."""
        if not any(float(qs.get(k) or 0) > 0 for k in ("ltp", "bid", "ask")):
            return None
        try:
            return paper_marketable(p.symbol, p.exchange, "SELL" if p.sign > 0 else "BUY", p.qty, p.product, qs,
                                    EXIT_TAG)[1]
        except Exception as exc:
            self.state.errors.append(f"exit {p.symbol}: {exc}"[:200])
            logger.error("[{}] exit {} failed: {}", self.name, p.symbol, exc)
            return None

    async def _leave(self, due, note: str, last: time, late: bool, keep=None) -> tuple[int, int]:
        """Close the positions `due()` lists at the quote touch; symbols without a usable quote are retried every 10 s
        until `last`, then exited at their last price (late_exit). keep: asked for each position first; True = it
        stays open. Returns (closed, kept)."""
        from kite_client import kite_client
        closed = kept = 0
        minute = self._now().minute
        while True:
            self.reconcile()
            open_ = due()
            if not open_:
                break
            q = await asyncio.to_thread(validated_data.quotes, sorted({p.symbol for p in open_}))
            for p in open_:
                qs = q.get(p.symbol) or {}
                if keep is not None and await keep(p, qs):
                    kept += 1
                    continue
                if not self._still_open(p):
                    continue
                fill = self._exit_order(p, qs)
                if fill is None:
                    continue
                if late:
                    self._deviation("late_exit", p.symbol)
                self._close(p, fill, "late exit" if late else note, kind="late_exit" if late else "normal")
                closed += 1
            if not due():
                break
            if self._now().time() >= last:
                for p in due():                       # no usable quote until `last`: exit at the last price
                    if not self._still_open(p):
                        continue
                    row = paper_row(p.symbol, p.product) or {}
                    px = float((q.get(p.symbol) or {}).get("ltp") or 0) or float(row.get("last_price") or 0) \
                        or p.entry_px
                    kite_client.paper_fill_at(p.symbol, p.exchange, "SELL" if p.sign > 0 else "BUY", p.qty,
                                              p.product, px, tag=EXIT_TAG, fill_kind="RECONCILE")
                    self._deviation("late_exit", p.symbol, f"no quote until {last}")
                    self._close(p, px, "late exit (no quote)", kind="late_exit")
                    closed += 1
                break
            await _sleep(EXIT_RETRY_S)
            if keep is not None and self._now().minute != minute:
                minute = self._now().minute           # this loop holds the stage lock: the kept trades' stops meanwhile
                await self.check_trail()
        return closed, kept

    @serialized
    async def exit(self, late: bool = False) -> dict:
        """09:20:00: close every open position at the quote touch, except the winners the trailing stop keeps."""
        closed, kept = await self._leave(lambda: [p for p in self.positions() if not self._trailing(p)], "09:20 exit",
                                         EXIT_LAST_RETRY, late, self._keep if self.trail else None)
        self.day_state()["exit_done"] = True
        self._save_book()
        return {"closed": closed, "open": len(self.positions()), **({"kept": kept} if kept else {})}

    # ── the trailing stop of the winners (09:20 .. 15:15, only with validated_auction_trail_pct = 2) ─────────────
    def _trailing(self, p) -> bool:
        return bool((p.meta or {}).get("trail")) and p.opened[:10] == self._today().isoformat()

    def trailing(self) -> list:
        """Today's positions that the trailing stop keeps past 09:20, whatever the setting says by now."""
        return [p for p in self.positions() if self._trailing(p)]

    async def _bars(self, symbol: str) -> Optional[dict]:
        try:
            return await asyncio.to_thread(day_minutes, symbol, self._today())
        except Exception as exc:
            logger.warning("[{}] minute bars {}: {}", self.name, symbol, exc)
            return None

    async def _keep(self, p, qs: dict) -> bool:
        """The 09:20 decision: the trade stays open when its price is better than its stop. In the 09:20 minute that is
        the quote's last price against the best price of the day so far; later (a quote that came late, a restart) the
        study's own test on the completed bars, and the quote again while Kite has no bars."""
        t = self._now().time()
        if p.opened[:10] != self._today().isoformat() or t >= TRAIL_END:
            return False
        w = None if t < TRAIL_FROM else trail_walk(await self._bars(p.symbol), p.sign, p.entry_ref, self.trail,
                                                   t.hour * 60 + t.minute)
        if w is not None:
            keep, px, best, stop, touch = w["keep"], w["px"], w["best"], w["stop"], w["px"]
        else:
            px = float(qs.get("ltp") or 0)
            seen = (p.entry_ref, px, float(qs.get("high" if p.sign > 0 else "low") or 0) or px)
            best = max(seen) if p.sign > 0 else min(seen)
            stop = RB24.lock(best, p.entry_ref, p.sign, self.trail / 100)
            keep = px > 0 and p.sign * (px - stop) > 0
            touch = float(qs.get("bid" if p.sign > 0 else "ask") or 0) or px
        if not keep:
            return False
        from kite_client import kite_client
        p.overnight = True                            # past its 09:20 exit: the 15:15 square-off leaves it to this agent
        p.meta.update(trail=self.trail, best_px=round(best, 2), stop_px=round(stop, 2),
                      px_0920=kite_client._paper_slip(touch, "SELL" if p.sign > 0 else "BUY"))
        self._note("exit", p.symbol, "kept", f"{p.side} x{p.qty} @ {p.entry_ref}, now {px:.2f}: stays open, stop "
                   f"{stop:.2f} ({self.trail:g} % behind {best:.2f}, never worse than the entry), out by 15:15")
        self._save_book()
        return True

    @serialized
    async def check_trail(self) -> dict:
        """Every minute 09:21 .. 15:14 while a winner is held past 09:20: the day's completed bars are walked afresh as the
        study walks them, so a check that was missed changes nothing but the time of the exit. A bar that reached the
        stop = out at the quote touch; without a usable quote it stays owed and is tried again a minute later. Without
        current bars the last price is compared with the last known stop."""
        t = self._now().time()
        if t < TRAIL_FROM or not self.trailing():
            return {"closed": 0}
        if t >= TRAIL_END:                            # the 15:15:00 exit was missed
            return await self.trail_exit(late=True)
        self.reconcile()
        now_min, run, blind = t.hour * 60 + t.minute, self.trailing(), set()
        for p in run:
            w = trail_walk(await self._bars(p.symbol), p.sign, p.entry_ref, float(p.meta["trail"]), now_min)
            if w is None or (w["hit"] is None and now_min - w["last"] > 1 + TRAIL_LATE_MIN):
                blind.add(p.oid)
            if w is not None:
                p.meta.update(best_px=round(w["best"], 2), stop_px=round(w["stop"], 2))
                if w["hit"] is not None:
                    p.meta["stop_hit"] = w["hit"]
        due = [p for p in run if "stop_hit" in p.meta or p.oid in blind]
        q = await asyncio.to_thread(validated_data.quotes, sorted({p.symbol for p in due})) if due else {}
        closed = 0
        for p in due:
            qs = q.get(p.symbol) or {}
            if "stop_hit" not in p.meta:
                ltp = float(qs.get("ltp") or 0)
                if ltp <= 0 or p.sign * (ltp - p.meta["stop_px"]) > 0:
                    continue
                p.meta["stop_hit"] = now_min - 1
            fill = self._exit_order(p, qs) if self._still_open(p) else None
            if fill is None:
                continue
            hit = int(p.meta["stop_hit"])
            late = now_min - hit > 1 + TRAIL_LATE_MIN
            if late:
                self._deviation("late_exit", p.symbol, f"stop reached at {hit // 60:02d}:{hit % 60:02d}")
            self._close(p, fill, "trailing stop", kind="late_exit" if late else "normal")
            closed += 1
        self._save_book()
        return {"closed": closed, "open": len(self.positions())}

    @serialized
    async def trail_exit(self, late: bool = False) -> dict:
        """15:15:00: what the trailing stop still holds leaves at the quote touch (retried until 15:24:50)."""
        closed, _kept = await self._leave(self.trailing, "15:15 exit", TRAIL_LAST_RETRY, late)
        self._save_book()
        return {"closed": closed, "open": len(self.positions())}

    @staticmethod
    def _trail_gain(p, exit_px: float) -> Optional[float]:
        """Rupees a kept trade's exit made more than its 09:20 exit would have (the costs are nearly the same)."""
        ref = float((p.meta or {}).get("px_0920") or 0)
        return round((float(exit_px) - ref) * p.qty * p.sign, 2) if ref > 0 else None

    def _ledger_extra(self, pos, exit_px: float) -> dict:
        m = pos.meta or {}
        if not m.get("trail"):
            return super()._ledger_extra(pos, exit_px)
        return {"trail_pct": m["trail"], "px_0920": m.get("px_0920"), "best_px": m.get("best_px"),
                "stop_px": m.get("stop_px"), "trail_gain_rs": self._trail_gain(pos, exit_px)}

    def _close(self, pos, exit_px: float, note: str, kind: str = "normal") -> float:
        gain = self._trail_gain(pos, exit_px)
        return super()._close(pos, exit_px, note if gain is None else f"{note}, Rs {gain:+,.0f} against 09:20", kind)

    # ── restart catch-up ─────────────────────────────────────────────────────
    @serialized
    async def catch_up(self, now: Optional[datetime] = None) -> dict:
        now = now or self._now()
        today, t = now.date(), now.time().replace(tzinfo=None)
        out: dict = {}
        self.auto_start(today)                 # the 08:55 preflight for a process started later (not after a Stop)
        self.reconcile()
        if is_trading_day(today) and ENTRY_T <= t < ENTRY_DEADLINE and not self.day_state().get("entry_done"):
            out["enter"] = await self.enter()
        rest = [p for p in self.positions() if not self._trailing(p)]
        if rest and (t >= EXIT_T or any(p.opened[:10] < today.isoformat() for p in rest)):
            out["exit"] = await self.exit(late=True)
        if self.trailing():
            out["trail"] = await self.check_trail()
        return out

    def _on_stale_restore(self, positions) -> None:
        """An earlier session's snapshot still holds auction positions (the process was down through 09:20 and
        the 15:15 square-off): close each at the snapshot's last price, once."""
        from kite_client import kite_client
        for p in positions:
            row = paper_row(p.symbol, p.product) or {}
            px = float(row.get("last_price") or 0.0) or p.entry_px
            if int(row.get("quantity") or 0) * p.sign >= p.qty:
                kite_client.paper_fill_at(p.symbol, p.exchange, "SELL" if p.sign > 0 else "BUY", p.qty, p.product,
                                          px, tag=EXIT_TAG, fill_kind="RECONCILE")
            self._deviation("missed_exit", p.symbol, p.opened[:10])
            self._close(p, px, f"missed_exit {p.opened[:10]}", kind="missed_exit")

    # ── 15:40 parity audit ───────────────────────────────────────────────────
    def parity_audit(self, day: Optional[date] = None) -> dict:
        """Re-plan today from the stored minute bars (09:15 bar open, prev_close) and compare with the trades
        decided from quotes: differences measure quote-open vs bar-open drift."""
        day = day or self._today()
        ds = self.day_state()
        inputs = []
        for s in validated_data.UNIVERSE:
            ss = validated_data.session_on(s, day)
            pc = validated_data.prev_close(s, day)
            if not ss or not pc or ss.first_t != A.AUCTION_T:
                continue
            if validated_data.price_adjusting_actions(s, day) or self._payout_only(s, day, pc, ss.first_open):
                continue
            inputs.append(AuctionInput(s, pc, ss.first_open))
        plan, _ = plan_auction(inputs, self.min_gap, A.NOTIONAL * self._scale() * self.alloc_scale())
        bars = sorted((p.symbol, p.side) for p in plan)
        live = sorted((s, side) for s, side, _q in ds.get("planned") or [])
        res = {"day": day.isoformat(), "bars": bars, "live": live, "match": bars == live}
        if not res["match"]:
            self._deviation("parity_mismatch", "*", f"bars {bars} vs live {live}"[:150])
        ds["parity_audit"] = res
        self._save_book()
        return res

    # ── status ───────────────────────────────────────────────────────────────
    def live_readiness(self) -> dict:
        """Read-only. Fixed before any live result was seen (spec §0): >= 150 paper trades with net > 0 and
        PF >= 1.15, AND forward_test's indicative-price rule (the only executable one) meeting the same bar."""
        own = self.live_stats()
        fwd = {}
        try:
            import forward_test
            fwd = forward_test.status()["summary"].get(f"{self.base_id}/live") or {}
        except Exception:
            pass

        def ok(n, net, pf):
            return bool(n and n >= READINESS_MIN_TRADES and (net or 0) > 0 and (pf or 0) >= READINESS_MIN_PF)
        a = ok(own["trades"], own["net"], own["pf"])
        b = ok(fwd.get("trades"), fwd.get("net"), fwd.get("profit_factor"))
        return {"criteria": f">= {READINESS_MIN_TRADES} trades, net > 0, PF >= {READINESS_MIN_PF} on paper fills AND "
                            f"forward_test {self.base_id}/live (indicative price) meeting the same bar",
                "paper": {**own, "met": a},
                "forward_live_rule": {"trades": fwd.get("trades"), "net": fwd.get("net"),
                                      "pf": fwd.get("profit_factor"), "met": b},
                "ready": a and b and not self.trail,
                "note": "read-only: nothing here switches to LIVE; the tested final-price rule is not executable"
                        + ("; the forward test follows the 09:20 exit, not the trailing stop" if self.trail else "")}

    def get_status(self) -> dict:
        st = super().get_status()
        st["variant"] = self.variant
        st["min_gap"] = self.min_gap
        st["candidates_today"] = self._day.get("candidates", [])
        try:
            import forward_test
            t = (forward_test.status().get("today") or {}).get("trades") or {}
            v = t.get(self.base_id) or {}
            st["forward_test_today"] = {r: [(x["symbol"], x["side"], x["net"]) for x in v.get(r, [])]
                                        for r in ("final", "live")}
        except Exception:
            st["forward_test_today"] = None
        st["next_jobs"] = {"entry": "09:15:05", "exit": "09:20:00", "parity_audit": "15:40"}
        if self.variant in MIN_GAP:                   # this agent, not the ones built on it
            want = float(getattr(settings, "validated_auction_trail_pct", 0.0) or 0.0)
            st["trailing_stop"] = {"pct": self.trail, "held": len(self.trailing()), "text": (
                f"on: a trade in profit at 09:20 stays open, stop {TRAIL_PCT:g} % behind its best price, out by 15:15"
                if self.trail else "off: every trade leaves at 09:20" + (
                    f" (VALIDATED_AUCTION_TRAIL_PCT={want:g} is ignored: only {TRAIL_PCT:g} with the 2PCT variant was "
                    f"tested)" if want else ""))}
        return st
