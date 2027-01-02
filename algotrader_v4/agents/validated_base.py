"""
agents/validated_base.py — base for the agents that trade a lab-validated rule (pre-registered stratlab protocol:
DISCOVERY H1/H2 screen + one FINAL look) as PAPER agents.

Parity first: the agent applies exactly the lab rule and nothing else. Its rule functions and constants are imported
from the lab module (never copied); LAB_FINGERPRINT pins them, so any change to the lab code forces a VERSION bump.
The legacy guards (trade gate, debate, MTF, Kelly, allocator, risk_manager limits, order_guard, pruning, trailing
stops) are not applied: none of them was part of the tested rule. SEBI pre-order checks are. Per-agent overlays
(daily loss stop, drawdown kill, kill switch) only ever block ENTRIES; positions always exit by their rule.

Driven by platform_scheduler jobs (scheduled = True), never by the tick engine. PAPER only: in LIVE every job is
refused and kite_client.paper_fill_at raises.
"""
from __future__ import annotations

import asyncio
import functools
import hashlib
import inspect
import sys
from dataclasses import dataclass, field, asdict
from datetime import date, datetime
from typing import Optional

from loguru import logger

from agents.base_agent import BaseAgent
from config import settings
from ist_clock import now_ist

DAY_LOG_MAX = 500


@dataclass
class ValidatedPosition:
    oid: str                 # entry order id (ledger order_id → paper_book reconciliation)
    agent: str
    symbol: str
    exchange: str
    product: str             # "MIS" | "CNC" | "NRML"
    side: str                # "BUY" | "SELL" (opening side)
    qty: int
    entry_px: float          # fill
    entry_ref: float         # the price the rule saw
    opened: str              # ISO IST datetime
    overnight: bool = False  # True: attention CNC, strangle legs
    group: str = ""          # strangle structure id
    meta: dict = field(default_factory=dict)

    @property
    def sign(self) -> int:
        return 1 if self.side == "BUY" else -1


@dataclass(frozen=True)
class PlannedTrade:
    symbol: str
    side: int                # +1 BUY, -1 SELL
    qty: int
    entry_ref: float
    entry_t: str
    exit_t: str
    key: float               # ranking key (|gap| / ratio)


def fingerprint(*objs, consts: Optional[dict] = None) -> str:
    """sha1 of the lab functions' source plus the constants: a lab change shows up as a new fingerprint."""
    h = hashlib.sha1()
    for o in objs:
        h.update(inspect.getsource(o).encode())
    for k in sorted(consts or {}):
        h.update(f"{k}={consts[k]!r}".encode())
    return h.hexdigest()[:16]


def serialized(fn):
    """One stage of an agent at a time. The scheduled job and the restart catch_up (or two overlapping jobs) call
    the same coroutines; each reads its done-marker / open positions before its first await and books after it, so
    two concurrent runs would both pass the check and double every order. Re-entrant within one task (catch_up →
    enter, decide_and_enter → settle_due)."""
    @functools.wraps(fn)
    async def wrapper(self, *args, **kwargs):
        task = asyncio.current_task()
        if task is not None and self._stage_owner is task:
            return await fn(self, *args, **kwargs)
        async with self._stage_lock():
            self._stage_owner = task
            try:
                return await fn(self, *args, **kwargs)
            finally:
                self._stage_owner = None
    wrapper.serialized = True
    return wrapper


# ── order helpers (PAPER) ─────────────────────────────────────────────────────
_TAG_AGENT = (("VAL-AUC", "auc_fade"), ("VAL-ATTN", "attn_on"), ("VAL-VRP", "vrp_winged"), ("VAL-PEAD", "pead_h60"),
              ("VAL-VRN", "vrp_naked"), ("VAL-IC", "opt_ic2510"), ("VAL-WCF", "opt_wcfri"),
              ("VAL-BLD", "bld_promoted"), ("VAL-STX", "opt_straddle_exp"),
              ("VAL-STC", "opt_straddle_cost"), ("VAL-STR", "opt_straddle_re"),
              ("VAL-STL", "opt_straddle_late"), ("VAL-STM", "opt_straddle_comb"),
              ("VAL-ST30", "opt_st30_sell"), ("VAL-JDL", "opt_jade_exp"), ("VAL-ICW", "opt_icwide_exp"),
              ("VAL-S10", "opt_straddle_1030"), ("VAL-S12", "opt_straddle_1200"), ("VAL-P10", "opt_prem10"),
              ("VAL-GFC", "gap_close"), ("VAL-GFH", "gap_half"),
              ("VAL-NK2", "opt_strangle_k2"), ("VAL-NK3", "opt_strangle_k3"),
              ("VAL-X10", "opt_sensex_1030"), ("VAL-X12", "opt_sensex_1200"), ("VAL-XMV", "opt_sensex_move"),
              ("VAL-SPS", "split_short"), ("VAL-BAN", "ban_short"),
              ("VAL-RTS", "rights_short"), ("VAL-IPO", "ipo_short"), ("VAL-EXW", "fut_expiry_week"),
              ("VAL-SVN", "opt_settle_nifty"), ("VAL-SVX", "opt_settle_sensex"), ("VAL-PAN", "panic_buy"),
              ("VAL-N50", "next50_gold"))
_NO_STATE_CHECK = ("SETTLEMENT", "RECONCILE", "CORPORATE_ACTION")   # book-keeping fills, not trading decisions


def _agent_of(tag: str) -> Optional[str]:
    """The agent of an order tag: the LONGEST prefix wins ("VAL-ICW-..." is the wide condor's, not "VAL-IC"'s)."""
    t = str(tag or "")
    return max(((p, a) for p, a in _TAG_AGENT if t.startswith(p)), key=lambda x: len(x[0]), default=("", None))[1]


def _increases(symbol: str, product: str, side: str) -> bool:
    """True when an order of `side` would open or enlarge the paper row of (symbol, product)."""
    row = paper_row(symbol, product)
    q = int((row or {}).get("quantity") or 0)
    return q == 0 or (q > 0) == (side == "BUY")


def _state_check(symbol: str, product: str, side: str, tag: str) -> None:
    """Trading-state order guard (trading_state.py): non-ACTIVE refuses orders that open / enlarge a position."""
    import trading_state
    trading_state.check_order(_agent_of(tag), _increases(symbol, product, side))


def _log_fill(tag: str, symbol: str, side: str, qty: int, quote_px: float, fill: float, kind: str) -> None:
    try:
        import drift_monitor
        drift_monitor.record_fill(_agent_of(tag), symbol, side, qty, quote_px, fill, kind)
    except Exception as exc:
        logger.debug("[validated] fill not logged: {}", exc)


def paper_row(symbol: str, product: str) -> Optional[dict]:
    """The paper broker's net row of (symbol, product), or None."""
    from kite_client import kite_client
    return next((p for p in kite_client._paper_positions if p.get("tradingsymbol") == symbol
                 and (p.get("product") or "MIS") == product), None)


CASH_EXCHANGES = ("NSE", "BSE")
TOUCH_MAX_BETTER = 0.01        # a share's touch this much better than its last price is no price (as kite_client._paper_touch)


def order_touch(quote: Optional[dict], side: str, exchange: str = "NSE") -> float:
    """The price a marketable order meets in a quote: the ask for a BUY, the bid for a SELL, the last price without one
    (0.0 = no price at all).

    A share in a call auction is the exception (the opening and the closing session): orders only collect there, so the
    book is crossed (buyers bid above the sellers' offers), its lowest offer sits at the auction's own price limit, about
    3 % under the market, and nobody trades at it - every order gets the auction's one price. From 3 Aug to 4 Dec 2026 the
    closing auction covered attn_on's 15:21 purchases, and they were booked at that offer (ledger_errata.py). So the touch
    of a crossed book, or one more than TOUCH_MAX_BETTER better than the last price, is replaced by the last price: never a
    better price than the market's. A touch WORSE than the last price stays (it is what the order pays), and options keep
    theirs: an option's last trade is often old."""
    q = quote or {}
    bid, ask, ltp = (float(q.get(k) or 0) for k in ("bid", "ask", "ltp"))
    px = ask if side == "BUY" else bid
    if px <= 0 or ltp <= 0 or exchange not in CASH_EXCHANGES:
        return px if px > 0 else ltp
    better = (ltp - px) / ltp if side == "BUY" else (px - ltp) / ltp
    return ltp if better > TOUCH_MAX_BETTER or (better > 0 and bid > ask > 0) else px


def paper_marketable(symbol: str, exchange: str, side: str, qty: int, product: str, quote: dict,
                     tag: str) -> tuple[str, float]:
    """A marketable LIMIT at the quote touch (order_touch: BUY → ask, SELL → bid; the LTP when the touch is 0 or, for a
    share, an auction book's). The paper broker fills it at its own tick touch when it has one, else at this price.
    Returns (order id, fill price)."""
    from kite_client import kite_client
    if settings.trading_mode != "PAPER":
        raise RuntimeError("validated agents are PAPER only")
    q = quote or {}
    px = order_touch(q, side, exchange)
    if px <= 0:
        raise ValueError(f"{symbol}: no price in the quote")
    book = float((q.get("ask") if side == "BUY" else q.get("bid")) or 0)
    if 0 < book != px:
        logger.warning("[validated] {} {}: the book's best {} {:.2f} is no price to trade at (auction book), booked at the "
                       "last price {:.2f}", side, symbol, "offer" if side == "BUY" else "bid", book, px)
    _state_check(symbol, product, side, tag)
    oid = kite_client.place_order(tradingsymbol=symbol, exchange=exchange, transaction_type=side, quantity=qty,
                                  order_type="LIMIT", product=product, price=round(px, 2), tag=tag)
    fill = kite_client.fill_price(oid)
    fill = float(fill if fill else px)
    _log_fill(tag, symbol, side, qty, round(px, 2), fill, "MARKETABLE")
    return oid, fill


def paper_fill_at(symbol: str, exchange: str, side: str, qty: int, product: str, price: float, tag: str,
                  fill_kind: str) -> tuple[str, float]:
    from kite_client import kite_client
    if fill_kind not in _NO_STATE_CHECK:
        _state_check(symbol, product, side, tag)
    oid = kite_client.paper_fill_at(symbol, exchange, side, qty, product, price, tag, fill_kind)
    fill = kite_client.fill_price(oid)                 # after the paper stress slippage (exact for book-keeping)
    fill = float(price) if fill is None else float(fill)
    _log_fill(tag, symbol, side, qty, float(price), fill, fill_kind)
    return oid, fill


def touch_of(quote: Optional[dict], side: str, open_px: float) -> dict:
    """An entry booked AT the opening price (fill kind AUCTION) is decided seconds after that price printed, and one
    booked at its entry bar's open (BAR_OPEN, the builder's all-day rules) a minute or two after it, so a real order
    would trade at the market's touch of that moment instead. This measures the difference from a quote of that moment:
    `touch_px` = the ask for a BUY / the bid for a SELL, `touch_cost_bps` = how much WORSE than the booked opening price
    that is for the trade (negative = better), `ltp_px` = the last traded price. {} when the quote has no touch or no
    opening price, or when its book is crossed (still the opening auction's: order_touch). A measurement only: nothing
    reads it to decide, size or fill a trade."""
    try:
        q = quote or {}
        bid, ask = float(q.get("bid") or 0), float(q.get("ask") or 0)
        px = ask if side == "BUY" else bid
        op = float(open_px or 0)
        ltp = float(q.get("ltp") or 0)
    except Exception:                                 # a measurement must never break the entry it rides on
        return {}
    inf = float("inf")
    if not (0 < px < inf and 0 < op < inf) or bid > ask > 0:           # the first test is also false for NaN
        return {}
    out = {"touch_px": round(px, 2), "touch_cost_bps": round((px / op - 1) * 1e4 * (1 if side == "BUY" else -1), 1)}
    if 0 < ltp < inf:
        out["ltp_px"] = round(ltp, 2)
    return out


def touch_text(t: dict) -> str:
    """touch_of's result for an entry's log line ("" when there is none)."""
    if not t:
        return ""
    return f" | touch {t['touch_px']} ({t['touch_cost_bps']:+.1f} bps vs the open)"


EX_DATE_GUARD = ("only with VALIDATED_EX_DATE_GUARD (default off): no entry when the gap is only the dividend or rights "
                 "value paid out that morning, or on a buyback's record date (skip 'ex_date')")


def plan_side(planned: tuple) -> int:
    """The side of a one-share plan as the agents' plan functions return it ((trades, skip reasons)); 0 = no trade."""
    return planned[0][0].side if planned[0] else 0


def payout_only(symbol: str, day: date, prev_close: float, price: float, side_at) -> Optional[str]:
    """Why an opening gap is no trade on an ex-date, or None. On the morning a share goes ex-dividend (or ex-rights) its
    price drops by the payout without any news, and a gap measured from last evening's close counts that drop: GAIL
    opened 2.95 % lower on 22 Dec 2026, its Rs 5 ex-dividend morning - 0.28 % without the dividend - and auc_fade bought
    Rs 50 lakh of it. `side_at(previous close)` = the agent's OWN rule for this opening price against that close (+1 buy,
    -1 sell, 0 no trade); the entry is refused when the rule answers differently once the payout is taken out of the
    close. Only with settings.validated_ex_date_guard. Like the corporate-action guard it takes the share out of the
    day's list (never puts one in) and touches no price, size or exit."""
    if not getattr(settings, "validated_ex_date_guard", False):
        return None
    side = side_at(prev_close)
    if not side:
        return None
    import validated_data
    paid = validated_data.entitlement(symbol, day, prev_close)
    if paid is None:
        return "ex_date: a payout today without a stated amount"
    if not 0 < paid < prev_close or side_at(prev_close - paid) == side:
        return None
    return (f"ex_date: Rs {paid:.2f} a share paid out today, gap {(price / prev_close - 1) * 100:+.2f}% is "
            f"{(price / (prev_close - paid) - 1) * 100:+.2f}% without it")


# ── the agent base ────────────────────────────────────────────────────────────
class ValidatedAgent(BaseAgent):
    scheduled = True                  # driven by platform_scheduler jobs, never by tick_engine
    validated_by_replay = True
    strategy_rule_exits = False
    VERSION: str = "validated/v1"
    LAB_ID: str = ""
    LAB_EXPECTATION: dict = {}
    LAB_FINGERPRINT: str = ""
    COST_KIND: Optional[str] = None   # None: performance.trade_cost by exchange/product
    SETTING: str = ""                 # settings.validated_<SETTING>_enabled / _daily_loss_stop / _dd_kill
    ENABLE_SETTING: str = ""          # explicit kill-switch attribute (overrides validated_<SETTING>_enabled)
    FLATTEN_CLOSED_ON_RESTORE = False # import_book: flatten a paper row the ledger already closed (auc_fade)

    def __init__(self) -> None:
        super().__init__()
        self._positions: dict[str, ValidatedPosition] = {}
        self.day_log: list[dict] = []
        self._day_log_day: Optional[str] = None
        self.days_done: dict[str, str] = {}       # stage → ISO date it last ran to completion (entry once a day)
        self.flags: dict[str, str] = {}           # day flags (ca_calendar_unavailable ...) keyed "flag" → date
        self.deviations: dict[str, int] = {}
        self._dd_killed: Optional[dict] = None    # {"at": iso, "dd": x} while the drawdown kill holds
        self._dd_since: str = ""                  # ledger rows before this (a manual re-enable) are not counted
        self._day: dict = {}                      # today's working state ({"date": iso, ...}), persisted same-day
        self._lock: Optional[asyncio.Lock] = None
        self._lock_loop = None
        self._stage_owner = None

    def _stage_lock(self) -> asyncio.Lock:
        """The agent's stage lock, bound to the running event loop (tests run several loops)."""
        loop = asyncio.get_running_loop()
        if self._lock is None or self._lock_loop is not loop:
            self._lock, self._lock_loop = asyncio.Lock(), loop
        return self._lock

    def _still_open(self, pos: "ValidatedPosition") -> bool:
        """Right before an exit / settlement order: the position is still ours to close (never a second fill)."""
        if pos.oid in self._positions:
            return True
        logger.warning("[{}] {} already closed — no second exit order", self.name, pos.symbol)
        return False

    # ── compat aliases (one base for all three agents) ──
    @property
    def _pos(self) -> dict:
        return self._positions

    @property
    def _kill(self) -> Optional[dict]:
        return self._dd_killed

    @_kill.setter
    def _kill(self, v) -> None:
        self._dd_killed = v

    def _today(self) -> date:
        return self._now().date()

    def day_state(self) -> dict:
        """Today's working state; a new day starts a fresh state and a fresh decision log."""
        today = self._today().isoformat()
        if self._day.get("date") != today:
            self._day = {"date": today}
        if self._day_log_day != today:
            self.day_log, self._day_log_day = [], today
        return self._day

    def _note(self, stage: str, symbol: str, outcome: str, reason: str, log: bool = True) -> None:
        """outcome "skip" -> _skip (counted; logged unless log=False); anything else -> logged + day_log."""
        if outcome == "skip":
            self._skip(symbol, reason, stage=stage, log=log)
            return
        if log:
            logger.info("[{}] {} {}: {} — {}", self.name, stage, symbol, outcome, reason)
        self._log(stage, symbol, outcome, reason)

    def filter_watchlist(self, watchlist):
        return []                                 # trades its own lab universe, never the tick watchlist

    # ── clock ──
    def _now(self) -> datetime:
        mod = sys.modules.get(type(self).__module__)
        fn = getattr(mod, "now_ist", None) or now_ist
        return fn()

    # ── BaseAgent hooks that do not apply ──
    def evaluate_tick(self, snap):
        return "HOLD", None

    def should_exit_position(self, position, ind):
        return False, ""

    def start(self, queue=None) -> None:
        self.state.running = True
        logger.info("[{}] ready (scheduled: {})", self.name, self.VERSION)

    def stop(self) -> None:
        self.state.running = False               # no new entries; open positions still exit by their rule
        logger.info("[{}] stopped — no new entries (open positions still exit by rule)", self.name)

    def auto_start(self, today: Optional[date] = None) -> bool:
        """The 08:55 preflight and a restart's catch_up set the agent running on a trading day, unless the operator
        stopped the bot (/bot/stop, persisted until the next /bot/start): a Stop never silently expires."""
        import bot_state
        from ist_clock import is_trading_day
        today = today or self._today()
        if not is_trading_day(today):
            return False
        if bot_state.operator_stopped():
            if self.state.running:
                self.stop()
            logger.info("[{}] not started: the bot was stopped by the operator (start it to resume)", self.name)
            return False
        if not self.state.running:
            self.start()
        return True

    # ── limits ──
    def _setting(self, suffix: str, default=None):
        if suffix == "enabled" and self.ENABLE_SETTING:
            return getattr(settings, self.ENABLE_SETTING, default)
        return getattr(settings, f"validated_{self.SETTING}_{suffix}", default)

    def enabled_by_setting(self) -> bool:
        return bool(self._setting("enabled", True))

    def _scale(self) -> float:
        """Size factor vs the lab's sizing: the global VALIDATED_NOTIONAL_SCALE × this agent's own
        VALIDATED_<X>_NOTIONAL_SCALE (both default 1.0). Quantities, loss stops, drawdown kills and gross caps scale
        with it; the decision (which names, which side, when) never does."""
        g = float(getattr(settings, "validated_notional_scale", 1.0) or 1.0)
        own = float(self._setting("notional_scale", 1.0) or 1.0) if self.SETTING else 1.0
        return g * own

    def alloc_scale(self) -> float:
        """The risk-budget allocator's size factor for this strategy (risk_budget.py): 1.0 = lab sizing (default);
        only scales down unless RISK_BUDGET_ALLOW_UPSCALE. Never raises (falls back to 1.0)."""
        try:
            import risk_budget
            return float(risk_budget.scale(self.name))
        except Exception as exc:
            logger.error("[{}] risk budget unavailable ({}) — lab sizing", self.name, exc)
            return 1.0

    def alloc_lots(self, lots: int) -> int:
        """Lot count after the allocator's factor (floor; 1.0 keeps the tested lots)."""
        f = self.alloc_scale()
        return int(lots) if f == 1.0 else int(lots * f)

    def daily_loss_limit(self) -> float:
        return float(self._setting("daily_loss_stop", 0.0) or 0.0) * self._scale()

    def dd_limit(self) -> float:
        return float(self._setting("dd_kill", 0.0) or 0.0) * self._scale()

    def entry_block_reason(self, approval: bool = True) -> Optional[str]:
        """None when a new entry may go out, else the skip reason. approval=False: a planning step (PEAD's evening
        decision) that places no order — the semi-auto approval is checked at the entry stage only."""
        import bot_state
        if settings.trading_mode != "PAPER":
            return "live_mode_refused"
        if not settings.uses_kite_market_data:
            return "no_kite_data"
        if not getattr(settings, "validated_only", False):
            return "validated_only_off"
        if not self._setting("enabled", True):
            return "kill_switch"
        ts = self._trading_state_block()
        if ts:
            return ts
        enabled = bot_state.is_agent_enabled(self.name)
        if self._dd_killed is not None:
            if not enabled:
                return "drawdown_kill"
            # switched back on by hand after a kill: measure the drawdown from here
            logger.warning("[{}] re-enabled after the drawdown kill ({}) — drawdown measured afresh",
                           self.name, self._dd_killed)
            self._dd_killed = None
            self._dd_since = self._now().isoformat(timespec="seconds")
        if not enabled:
            return "disabled"
        if not self.state.running and (approval or bot_state.operator_stopped()):
            # a planning step (approval=False) places no order: it may run before the 08:55 auto-start (e.g. the
            # PEAD 08:20 retry after a weekend restart); the order stage still requires a running agent, and an
            # operator Stop blocks planning too
            return "stopped"
        lim = self.dd_limit()
        if lim > 0 and self.drawdown() >= lim:
            self._dd_killed = {"at": self._now().isoformat(timespec="seconds"), "dd": round(self.drawdown(), 2)}
            bot_state.set_agent_enabled(self.name, False)
            logger.error("[{}] DRAWDOWN KILL: live drawdown ₹{:,.0f} ≥ ₹{:,.0f} — entries off until re-enabled",
                         self.name, self.drawdown(), lim)
            return "drawdown_kill"
        lim = self.daily_loss_limit()
        if lim > 0 and self.realised_today() <= -lim:
            return "daily_loss_stop"
        return self._approval_block(create=True) if approval else None

    def _trading_state_block(self) -> Optional[str]:
        import trading_state
        return trading_state.entry_block(self.name)

    def _approval_block(self, create: bool) -> Optional[str]:
        import approvals
        return approvals.entry_gate(self.name, create=create, now=self._now())

    # ── logging ──
    def _log(self, stage: str, symbol: str, outcome: str, reason: str = "") -> None:
        now = self._now()
        self.day_state()
        if len(self.day_log) < DAY_LOG_MAX:
            self.day_log.append({"t": now.strftime("%H:%M:%S"), "stage": stage, "symbol": symbol,
                                 "outcome": outcome, "reason": reason})

    def _skip(self, sym: str, reason: str, stage: str = "entry", log: bool = True) -> None:
        """Every candidate / batch that does not become an order says why (counted; logged unless log=False)."""
        key = reason[:40] if reason.startswith("no_data:") else reason.split(":")[0][:40]
        self.state.skip_counts[key] = self.state.skip_counts.get(key, 0) + 1
        if log:
            self.state.last_skip = f"{sym}: {reason}"[:160]
            logger.info("[{}] {} {} skipped — {}", self.name, stage, sym, reason)
        self._log(stage, sym, "skip", reason)

    def _deviation(self, kind: str, symbol: str, detail: str = "") -> None:
        self.deviations[kind] = self.deviations.get(kind, 0) + 1
        logger.warning("[{}] deviation {} {} {}", self.name, kind, symbol, detail)
        self._log("deviation", symbol, kind, detail)

    def _error(self, where: str, exc: Exception) -> None:
        msg = f"{where}: {str(exc)[:200]}"
        self.state.errors.append(msg)
        self.state.errors[:] = self.state.errors[-20:]
        logger.exception("[{}] {}", self.name, msg)

    # ── positions ──
    def positions(self) -> list[ValidatedPosition]:
        return list(self._positions.values())

    def overnight_holdings(self) -> dict[tuple[str, str], int]:
        out: dict[tuple[str, str], int] = {}
        for p in self._positions.values():
            if p.overnight:
                k = (p.symbol, p.product)
                out[k] = out.get(k, 0) + p.qty * (1 if p.side == "BUY" else -1)
        return out

    def _open(self, pt: PlannedTrade, product: str, exchange: str, fill_px: float, oid: str, overnight: bool = False,
              meta: Optional[dict] = None, group: str = "") -> ValidatedPosition:
        pos = ValidatedPosition(oid=str(oid), agent=self.name, symbol=pt.symbol, exchange=exchange, product=product,
                                side="BUY" if pt.side > 0 else "SELL", qty=int(pt.qty), entry_px=float(fill_px),
                                entry_ref=float(pt.entry_ref), opened=self._now().isoformat(timespec="seconds"),
                                overnight=overnight, group=group, meta=dict(meta or {}))
        self._positions[pos.oid] = pos
        self.state.trades_today += 1
        self.state.signals_fired += 1
        self._log("entry", pt.symbol, "open", f"{pos.side} {pos.qty} @ {fill_px:.2f}")
        self._save_book()
        return pos

    def _ledger_extra(self, pos: ValidatedPosition, exit_px: float) -> dict:
        return {}

    def _close(self, pos: ValidatedPosition, exit_px: float, note: str, kind: str = "normal") -> float:
        """The paper exit fill is already done: book the ledger once (with the entry order id), the agent's day P&L,
        and write the paper book now."""
        from performance import performance
        if pos.oid not in self._positions:
            return 0.0
        sign = 1 if pos.side == "BUY" else -1
        pnl = round((float(exit_px) - pos.entry_px) * pos.qty * sign, 2)
        extra = {"lab_id": self.LAB_ID, "exit_kind": kind, "opened": pos.opened, **self._touch_extra(pos),
                 **self._ledger_extra(pos, exit_px)}
        if kind != "normal":
            extra["deviation"] = kind
        row = performance.record_trade(self.name, pos.symbol, pos.side, pos.qty, pos.entry_px, pnl, pos.exchange,
                                       pos.product, exit_price=float(exit_px), note=note,
                                       signal_price=pos.entry_ref, order_id=pos.oid, cost_kind=self.COST_KIND,
                                       charge_risk=False, extra=extra)
        net = float(row.get("net", pnl))
        self._positions.pop(pos.oid, None)
        self.state.pnl_today += net
        self._log("exit", pos.symbol, "closed", f"{note} @ {float(exit_px):.2f} net {net:.2f}")
        try:                                              # the trade's result in the log; never in the way of the save
            tc = extra.get("touch_cost_rs")
            logger.info("[{}] closed {} {} x{}: entry {:.2f} exit {:.2f} net {:+.2f}{} ({})", self.name, pos.symbol,
                        pos.side, pos.qty, pos.entry_px, float(exit_px), net,
                        "" if tc is None else f", {net - tc:+.2f} at the entry touch", str(note)[:80])
        except Exception:
            pass
        self._save_book(force=True)
        return net

    @staticmethod
    def _touch_extra(pos: ValidatedPosition) -> dict:
        """Ledger fields of an entry booked at the opening price whose touch was measured (touch_of): the touch, its
        distance from the open and `touch_cost_rs` = the rupees the same entry would have cost more at the touch
        (negative = less); the trade's net at the touch = net - touch_cost_rs. Costs are not re-computed. Both prices
        are before PAPER_SLIPPAGE_BPS, which the booked fill carries either way."""
        try:
            m = pos.meta or {}
            tp, ref = float(m.get("touch_px") or 0), float(pos.entry_ref or 0)
            if not (0 < tp < float("inf") and ref > 0):
                return {}
            sign = 1 if pos.side == "BUY" else -1
            return {"touch_px": round(tp, 2), "touch_cost_bps": m.get("touch_cost_bps"),
                    "touch_cost_rs": round((tp - ref) * pos.qty * sign, 2)}
        except Exception:                                 # a measurement must never break a close
            return {}

    @staticmethod
    def _save_book(force: bool = False) -> None:
        try:
            import paper_book
            paper_book.save(force=force)
        except Exception as exc:
            logger.debug("[validated] paper book save failed: {}", exc)

    # ── ledger views ──
    def ledger_rows(self) -> list[dict]:
        from performance import performance
        return [t for t in list(performance.trades) if t.get("strategy") == self.name
                and t.get("version") == self.VERSION and str(t.get("t", "")) >= self._dd_since]

    def ledger_total(self) -> dict:
        """Every ledger row under this agent's name, earlier VERSIONs included. `live_stats` and the limits count the
        current version only (a changed rule starts afresh); the money the earlier versions made or lost is still in the
        ledger, and a dashboard total must not lose it."""
        from performance import performance
        rows = [t for t in list(performance.trades) if t.get("strategy") == self.name]
        return {"trades": len(rows), "net": round(sum(float(t.get("net", 0)) for t in rows), 2)}

    def realised_today(self) -> float:
        d = self._now().date().isoformat()
        return round(sum(float(t.get("net", 0)) for t in self.ledger_rows() if str(t.get("t", ""))[:10] == d), 2)

    def drawdown(self) -> float:
        """Current drawdown of the live net P&L (this VERSION) from its running peak (start = 0)."""
        cum = peak = 0.0
        for t in sorted(self.ledger_rows(), key=lambda r: str(r.get("t", ""))):
            cum += float(t.get("net", 0))
            peak = max(peak, cum)
        return round(peak - cum, 2)

    def live_stats(self, rows=None, net_key: str = "net") -> dict:
        rows = self.ledger_rows() if rows is None else rows
        n = len(rows)
        if not n:
            return {"n": 0, "trades": 0, "net": 0.0, "pf": None, "win_pct": None, "net_bps": None}
        nets = [float(r.get(net_key, 0)) for r in rows]
        gp, gl = sum(x for x in nets if x > 0), -sum(x for x in nets if x < 0)
        bps = [x / (float(r.get("entry", 0)) * float(r.get("qty", 0))) * 1e4 for x, r in zip(nets, rows)
               if float(r.get("entry", 0)) * float(r.get("qty", 0)) > 0]
        return {"n": n, "trades": n, "net": round(sum(nets), 2), "pf": round(gp / gl, 2) if gl else None,
                "win_pct": round(100 * sum(x > 0 for x in nets) / n, 1),
                "net_bps": round(sum(bps) / len(bps), 2) if bps else None}

    # ── the powered paper-to-live gate (fixed 22 Nov 2026, before any of these paper results were looked at) ──
    POWERED_MIN_TRADES: int = 100       # per agent; the strangle counts cycles (26)
    POWERED_T: float = 2.33             # one-sided t of the mean net per trade: a zero edge passes ~1 % per look
    POWERED_GROSS_COST: float = 2.0     # kill rule: mean gross per trade >= 2 x mean round-trip cost

    def powered_gate(self, rows=None, net_key: str = "net") -> dict:
        """The statistically powered test every agent must ALSO pass before anything could go live (it never
        switches to LIVE): n >= POWERED_MIN_TRADES, t = mean / (sd / sqrt(n)) of the per-trade net >= POWERED_T, and
        mean gross >= POWERED_GROSS_COST x mean cost. The older bars (150 trades and PF >= 1.15) let a zero-edge
        strategy through about 30 % of the time."""
        import math
        rows = self.ledger_rows() if rows is None else rows
        nets = [float(r.get(net_key, 0) or 0) for r in rows]
        n = len(nets)
        out = {"criteria": f">= {self.POWERED_MIN_TRADES} trades; one-sided t of the mean net per trade >= "
                           f"{self.POWERED_T} (a zero edge passes about 1 % of the time); mean gross >= "
                           f"{self.POWERED_GROSS_COST:g} x mean cost per trade",
               "n": n, "t": None, "mean_net": None, "gross_to_cost": None, "passed": False}
        if n < 2:
            return out
        mean = sum(nets) / n
        sd = math.sqrt(sum((x - mean) ** 2 for x in nets) / (n - 1))
        t = mean / (sd / math.sqrt(n)) if sd > 0 else (math.inf if mean > 0 else 0.0)
        gross = sum(float(r.get("gross", 0) or 0) for r in rows) / n
        cost = sum(float(r.get("cost", 0) or 0) for r in rows) / n
        ratio = gross / cost if cost > 0 else None
        out.update({"t": round(t, 3) if math.isfinite(t) else None, "mean_net": round(mean, 2),
                    "gross_to_cost": round(ratio, 2) if ratio is not None else None})
        out["passed"] = bool(n >= self.POWERED_MIN_TRADES and t >= self.POWERED_T and ratio is not None
                             and ratio >= self.POWERED_GROSS_COST)
        return out

    def readiness(self) -> dict:
        """The agent's own live_readiness() AND the powered gate: ready only when both pass."""
        own = dict(self.live_readiness())
        pg = self.powered_gate()
        own["own_criteria_ready"] = bool(own.get("ready"))
        own["powered_gate"] = pg
        own["ready"] = bool(own.get("ready")) and pg["passed"]
        return own

    # ── persistence (paper_book "validated" block) ──
    def export_book(self) -> dict:
        return {"version": self.VERSION, "positions": [asdict(p) for p in self._positions.values()],
                "days_done": dict(self.days_done), "flags": dict(self.flags), "deviations": dict(self.deviations),
                "day_log_day": self._day_log_day, "day_log": list(self.day_log[-DAY_LOG_MAX:]),
                "day": dict(self._day),
                "dd_killed": self._dd_killed, "dd_since": self._dd_since}

    def import_book(self, d: dict, closed: set, stale: bool) -> None:
        d = d or {}
        restored = []
        for row in d.get("positions") or []:
            try:
                pos = ValidatedPosition(**row)
            except TypeError as exc:
                logger.error("[{}] malformed position in the snapshot ignored: {}", self.name, exc)
                continue
            if pos.oid in self._positions:
                continue
            if pos.oid in closed:                # already in the ledger (closed after the snapshot)
                logger.info("[{}] {} already booked — not restored", self.name, pos.symbol)
                if self.FLATTEN_CLOSED_ON_RESTORE:
                    self._flatten_closed_row(pos)
                continue
            self._positions[pos.oid] = pos
            restored.append(pos)
        self.days_done.update(d.get("days_done") or {})
        self.flags.update(d.get("flags") or {})
        for k, v in (d.get("deviations") or {}).items():
            self.deviations[k] = max(self.deviations.get(k, 0), int(v))
        if d.get("day_log_day") and not stale:
            self._day_log_day, self.day_log = d["day_log_day"], list(d.get("day_log") or [])
        if not stale and (d.get("day") or {}).get("date") == self._today().isoformat():
            self._day = dict(d["day"])
        self._dd_killed = d.get("dd_killed") or self._dd_killed
        self._dd_since = d.get("dd_since") or self._dd_since
        if self._positions:
            logger.warning("[{}] restored {} validated position(s): {}", self.name, len(self._positions),
                           ", ".join(p.symbol for p in self._positions.values()))
        if stale and restored:
            self._on_stale_restore(restored)

    def _flatten_closed_row(self, pos: ValidatedPosition) -> None:
        """The ledger holds the exit but the snapshot (written before it) still has the paper row open."""
        from kite_client import kite_client
        from performance import performance
        row = paper_row(pos.symbol, pos.product)
        q = int((row or {}).get("quantity") or 0)
        if q * pos.sign < pos.qty:
            return
        led = next((t for t in reversed(performance.trades) if t.get("oid") == pos.oid), {})
        px = float(led.get("exit") or row.get("last_price") or pos.entry_px)
        kite_client.paper_fill_at(pos.symbol, pos.exchange, "SELL" if pos.sign > 0 else "BUY", pos.qty, pos.product,
                                  px, tag="VAL-RECON", fill_kind="RECONCILE")
        logger.warning("[{}] {} already in the ledger: paper row flattened at {:.2f}", self.name, pos.symbol, px)

    def _on_stale_restore(self, positions: list[ValidatedPosition]) -> None:
        """Positions restored from an earlier session's snapshot (agent-specific; default keeps them)."""
        return None

    def done_today(self, stage: str) -> bool:
        return self.days_done.get(stage) == self._now().date().isoformat()

    def mark_done(self, stage: str) -> None:
        self.days_done[stage] = self._now().date().isoformat()
        self._save_book(force=True)

    # ── status ──
    def live_readiness(self) -> dict:
        return {}

    def entry_block_reason_readonly(self) -> Optional[str]:
        """entry_block_reason without side effects (a status read must never fire the drawdown kill)."""
        import bot_state
        if settings.trading_mode != "PAPER":
            return "live_mode_refused"
        if not settings.uses_kite_market_data:
            return "no_kite_data"
        if not getattr(settings, "validated_only", False):
            return "validated_only_off"
        if not self._setting("enabled", True):
            return "kill_switch"
        ts = self._trading_state_block()
        if ts:
            return ts
        enabled = bot_state.is_agent_enabled(self.name)
        if self._dd_killed is not None and not enabled:
            return "drawdown_kill"
        if not enabled:
            return "disabled"
        if not self.state.running:
            return "stopped"
        lim = self.dd_limit()
        if lim > 0 and self.drawdown() >= lim:
            return "drawdown_kill"
        lim = self.daily_loss_limit()
        if lim > 0 and self.realised_today() <= -lim:
            return "daily_loss_stop"
        return self._approval_block(create=False)

    def _mark(self, p: ValidatedPosition) -> Optional[float]:
        row = paper_row(p.symbol, p.product)
        px = float((row or {}).get("last_price") or 0.0)
        return round(p.sign * (px - p.entry_px) * p.qty, 2) if px > 0 else None

    def get_status(self) -> dict:
        st = super().get_status()
        block = None
        try:
            block = self.entry_block_reason_readonly()
        except Exception as exc:
            block = f"error: {exc}"
        st.update({
            "lab_id": self.LAB_ID, "version": self.VERSION, "fingerprint": self.LAB_FINGERPRINT,
            "scheduled": True, "validated": True, "entries_blocked": block, "entry_block": block,
            "enabled": self.enabled_by_setting(), "day": dict(self._day), "drawdown_kill": self._dd_killed,
            "positions": [{**asdict(p), "unrealised": self._mark(p)} for p in self._positions.values()],
            "day_log": self.day_log[-100:], "deviations": dict(self.deviations), "flags": dict(self.flags),
            "live": self.live_stats(), "ledger": self.ledger_total(), "lab_expectation": self.LAB_EXPECTATION,
            "realised_today": self.realised_today(), "drawdown": self.drawdown(),
            "limits": {"daily_loss_stop": self.daily_loss_limit(), "dd_kill": self.dd_limit()},
            "size_scale": self._scale(),
            "dd_killed": self._dd_killed, "live_readiness": self.readiness(),
        })
        return st
