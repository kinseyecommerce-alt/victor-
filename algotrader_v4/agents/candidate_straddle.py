"""
agents/candidate_straddle.py — STRADDLE920-sl50-expiry (stratlab/straddle920.py) as a PAPER candidate agent.

NOT PROVEN (stratlab/STRADDLE920.md): on real 1-minute NIFTY option prices 2021-26 the expiry-day straddle with a 50 %
per-leg stop passed the lab screen and its FINAL look (259 trades, +Rs 1.55 L at 1 lot, PF 1.51) but its Deflated
Sharpe Ratio is 0.01 at the lab's N (0.70-0.82 even at N = 12). Added at the owner's request (10 Dec 2026) to measure
it in paper; PAPER only, off unless VALIDATED_STRADDLE_EXP_ENABLED=true.

The tested rule (constants imported from the study, never copied):
  day     NIFTY weekly expiry day only (Kite's nearest listed NIFTY option expiry == today)
  09:20   ATM = NIFTY 50 at 09:20 (lab: the close of the bar starting 09:19) rounded to the 50-point grid;
          SELL the ATM CE and the ATM PE of today's expiry (both legs or nothing)
  stop    per leg: bought back once the leg trades at >= entry x 1.5 (lab: a 1-minute bar HIGH >= the 09:20 open x 1.5,
          filled at max(level, bar open)); the other leg keeps running
  15:15   every open leg is bought back
  size    lots = max(1, floor(Rs 5 L / (2 legs x 12 % x spot x lot))), <= 1,800 units per leg (straddle920.units_for
          with Kite's lot size) — 1 lot at today's NIFTY level

Paper execution (the differences from the backtest are the live-only part of the rule, listed in LAB_EXPECTATION):
entries are marketable LIMITs at the bid; the stop is checked every minute from 09:21 on the leg's quote (LTP or ask
>= level) AND on the completed 1-minute bars since entry (Kite historical: a bar high >= level counts even when the
quote has come back); a triggered stop buys at the current ask (later than the lab's fill — recorded as
`stop_fill_lag` deviation minutes). Positions are NRML and listed as held overnight so the 15:15 broker square-off
leaves them to this agent's own 15:15 exit. A leg still open after 15:30 (the process was down) is settled at
intrinsic against the mean of NIFTY's 15:00-15:29 minute closes, deviation `missed_exit`.
"""
from __future__ import annotations

import asyncio
from datetime import date, datetime, time as dtime, timedelta
from typing import Optional

from loguru import logger

import validated_data as VD
from agents.validated_base import (ValidatedAgent, PlannedTrade, ValidatedPosition, fingerprint, paper_marketable,
                                   serialized)
from config import settings
from ist_clock import now_ist, is_trading_day
from stratlab import straddle920 as S

LAB_ID = "STRADDLE920-sl50-expiry"
VARIANT = next(v for v in S.VARIANTS if v.id == LAB_ID)
STOP = VARIANT.stop                                  # 0.50
UNDERLYING = "NIFTY"
SPOT_QUOTE = "NIFTY 50"
ENTRY_T = dtime(9, 20)
ENTRY_DEADLINE = dtime(9, 21)                        # a catch-up entry is allowed until 09:21:00 only (late_entry)
EXIT_T = dtime(S.EXIT // 60, S.EXIT % 60)            # 15:15
CLOSE_T = dtime(15, 30)
SETTLE_FROM, SETTLE_TO = dtime(15, 0), dtime(15, 29)
NIFTY_50_TOKEN = 256265

LAB_FINGERPRINT = fingerprint(S.sim_leg, S.units_for, S.lot_size, S.haircut,
                              consts={"LAB_ID": LAB_ID, "STOP": STOP, "DAYS": VARIANT.days, "DECIDE": S.DECIDE,
                                      "ENTRY": S.ENTRY, "EXIT": S.EXIT, "STRIKE_STEP": S.STRIKE_STEP,
                                      "MARGIN_RS": S.MARGIN_RS, "MAX_UNITS": S.MAX_UNITS})


# ── pure decision functions (the parity test drives these against the study) ─────────────────────────────────────
def atm_strike(spot: float) -> int:
    return int(round(float(spot) / S.STRIKE_STEP) * S.STRIKE_STEP)


def straddle_qty(spot: float, lot: int) -> int:
    """straddle920.units_for with an explicit lot size (Kite's): Rs 5 L of margin at 2 x 12 % of spot notional per
    lot, at least 1 lot, at most 1,800 units per leg."""
    per_lot = 2 * S.NAKED_MARGIN_PCT * float(spot) * int(lot)
    lots = max(1, int(S.MARGIN_RS // per_lot))
    return min(lots * int(lot), (S.MAX_UNITS // int(lot)) * int(lot))


def stop_level(entry_ref: float) -> float:
    return round(float(entry_ref) * (1.0 + STOP), 4)


def stop_trigger(bars: list[tuple[int, float, float]], level: float, quote_px: float = 0.0) -> Optional[int]:
    """The minute of the first bar (bars: (minute of day, open, high), minutes >= 09:20 and < 15:15) whose high or open
    reached `level`, or -1 when only the live quote did, else None. The lab's sim_leg stops on the same bar."""
    for m, o, h in sorted(bars):
        if m < S.ENTRY or m >= S.EXIT:
            continue
        if max(float(h), float(o)) >= level:
            return int(m)
    if quote_px and float(quote_px) >= level:
        return -1
    return None


def leg_bars(symbol: str, day: date) -> list[tuple[int, float, float]]:
    """Today's completed 1-minute bars of an NFO leg as (minute of day, open, high); [] if unavailable."""
    from kite_client import kite_client
    try:
        tok = int(kite_client.get_instrument_tokens([symbol], "NFO").get(symbol) or 0)
    except Exception:
        tok = 0
    if not tok:
        return []
    now = now_ist()
    rows = kite_client.historical_data(tok, datetime.combine(day, ENTRY_T), datetime.combine(day, EXIT_T),
                                       "minute") or []
    out = []
    for r in rows:
        ts = r["date"] if not isinstance(r["date"], str) else datetime.fromisoformat(r["date"])
        if ts.date() != day:
            continue
        m = ts.hour * 60 + ts.minute
        if now.date() == day and m >= now.hour * 60 + now.minute:
            continue                                  # the bar still forming
        out.append((m, float(r.get("open") or 0), float(r.get("high") or 0)))
    return out


def nifty_settle_close(day: date) -> Optional[float]:
    """Mean of NIFTY 50's 15:00-15:29 minute closes of `day` (the lab's expiry close), or None."""
    from kite_client import kite_client
    rows = kite_client.historical_data(NIFTY_50_TOKEN, datetime.combine(day, dtime(9, 15)),
                                       datetime.combine(day, CLOSE_T), "minute") or []
    xs = []
    for r in rows:
        ts = r["date"] if not isinstance(r["date"], str) else datetime.fromisoformat(r["date"])
        if ts.date() == day and SETTLE_FROM <= ts.time().replace(tzinfo=None) <= SETTLE_TO and float(r.get("close") or 0) > 0:
            xs.append(float(r["close"]))
    return sum(xs) / len(xs) if len(xs) >= 25 else None


class ExpiryStraddleAgent(ValidatedAgent):
    name = "opt_straddle_exp"
    product = "NRML"
    SETTING = "straddle_exp"                 # settings.validated_straddle_exp_enabled / _dd_kill / _daily_loss_stop
    COST_KIND = None                         # NFO option round trip per leg (as the study: costs "option")
    POWERED_MIN_TRADES = 26                  # counted in DAYS (one straddle = one bet)
    LAB_ID = LAB_ID
    VERSION = f"{LAB_ID}/v1"
    LAB_FINGERPRINT = LAB_FINGERPRINT
    TAG = "VAL-STX"
    ENTRY_T = ENTRY_T
    ENTRY_DEADLINE = ENTRY_DEADLINE
    GID_PREFIX = "STX"
    LAB_EXPECTATION = {
        "ALL": {"n": 259, "net": 155000, "pf": 1.51, "net_per_trade": 598, "cost_per_trade": 113},
        "FINAL": {"net": 42000, "pf": 1.41},
        "dsr": 0.01, "proven": False,
        "data": "Hugging Face thetrademarkk/india-index-options-1m, 2021-05..2026-07 (CC-BY-NC, research only)",
        "live_only_guards": ["spot = NIFTY 50 quote at 09:20 (lab: 09:19 bar close)",
                             "entry at the bid (lab: 09:20 bar open less max(0.05, 1 %))",
                             "stop checked once a minute; filled at the current ask (lab: max(level, bar open))",
                             "a leg left open past 15:30 settles at intrinsic (missed_exit)"],
    }

    def __init__(self) -> None:
        super().__init__()
        self.structures: dict[str, dict] = {}

    # ── limits ──
    def daily_loss_limit(self) -> float:
        return 0.0                           # one trade a week; the drawdown kill is its limit

    def _legs_of(self, gid: str) -> list[ValidatedPosition]:
        return [p for p in self.positions() if p.group == gid]

    def _ledger_extra(self, pos: ValidatedPosition, exit_px: float) -> dict:
        return {"group": pos.group, "opt": pos.meta.get("opt"), "strike": pos.meta.get("strike"),
                "expiry": pos.meta.get("expiry"), "stop_px": pos.meta.get("stop_px"),
                "spot": pos.meta.get("spot")}

    def _expiry_today(self, today: date) -> bool:
        import options_resolver as ORS
        listed = ORS.listed_expiries(UNDERLYING, today, skip_today=False)
        return bool(listed) and listed[0] == today

    # ── 09:20 entry ──
    @serialized
    async def decide_and_enter(self, late: bool = False) -> dict:
        now = self._now()
        today, t = now.date(), now.time().replace(tzinfo=None)
        out = {"day": today.isoformat(), "opened": [], "reason": ""}

        def skip(reason, sym="*", mark=True):
            self._skip(sym, reason)
            out["reason"] = reason
            if mark:
                self.mark_done("entry")
            return out

        if not is_trading_day(today):
            return skip("not_trading_day", mark=False)
        if self.done_today("entry"):
            return skip("already_entered", mark=False)
        try:
            expiry = await asyncio.to_thread(self._expiry_today, today)
        except Exception as exc:
            self._error("expiry lookup", exc)
            return skip("no_contract")
        if not expiry:
            self._log("entry", "*", "info", "not_expiry_day")
            out["reason"] = "not_expiry_day"
            self.mark_done("entry")
            return out
        if t >= self.ENTRY_DEADLINE:
            return skip("entry_window_missed")
        if t < (datetime.combine(today, self.ENTRY_T) - timedelta(seconds=30)).time():
            return skip("too_early", mark=False)
        block = self.entry_block_reason()
        if block:
            return skip(block, mark=False)
        if self.positions():
            return skip("position_open")
        if late:
            self._deviation("late_entry", "*", f"entry at {t.strftime('%H:%M:%S')}")
        q = await asyncio.to_thread(VD.quotes, [f"NSE:{SPOT_QUOTE}"])
        spot = float((q.get(SPOT_QUOTE) or {}).get("ltp") or 0)
        if spot <= 0:
            return skip("no_data:spot")
        import options_resolver as ORS
        k = atm_strike(spot)
        ce = ORS.resolve_exact(UNDERLYING, today, k, "CE")
        pe = ORS.resolve_exact(UNDERLYING, today, k, "PE")
        if ce is None or pe is None:
            return skip("no_contract")
        lot = int(ce.lot_size or 0) or S.lot_size(today)
        qty = self.alloc_lots(straddle_qty(spot, lot) // lot) * lot
        if qty <= 0:
            return skip("allocator_zero")
        lq = await asyncio.to_thread(VD.quotes, [f"NFO:{c.tradingsymbol}" for c in (ce, pe)])
        for c in (ce, pe):
            x = (lq or {}).get(c.tradingsymbol) or {}
            if not (float(x.get("bid") or 0) > 0 and float(x.get("ask") or 0) > 0):
                return skip("no_data:leg_quote")
        from sebi_compliance import sebi_compliance
        for c in (ce, pe):
            ok, _algo, reason = sebi_compliance.pre_order_check(
                strategy=self.name, symbol=c.tradingsymbol, exchange="NFO", transaction_type="SELL", quantity=qty,
                order_type="LIMIT", price_at_signal=float(lq[c.tradingsymbol]["bid"]), signal_source=self.LAB_ID,
                regime="n/a")
            if not ok:
                return skip(f"sebi: {reason}")
        gid = f"{self.GID_PREFIX}-{today.strftime('%Y%m%d')}"
        self.structures[gid] = {"gid": gid, "spot": spot, "strike": k, "lot": lot, "qty": qty, "status": "opening",
                                "late": bool(late)}
        filled: list[ValidatedPosition] = []
        for opt, c in (("CE", ce), ("PE", pe)):
            x = lq[c.tradingsymbol]
            ref = float(x.get("ltp") or 0) or (float(x["bid"]) + float(x["ask"])) / 2.0
            try:
                oid, fill = paper_marketable(c.tradingsymbol, "NFO", "SELL", qty, "NRML", x, f"{self.TAG}-S")
            except Exception as exc:
                self._error(f"entry {c.tradingsymbol}", exc)
                self._unwind(filled, lq, "partial_structure")
                return skip("partial_structure" if filled else "order_failed")
            sebi_compliance.record_order_id(self.name, c.tradingsymbol, oid)
            pt = PlannedTrade(symbol=c.tradingsymbol, side=-1, qty=qty, entry_ref=round(ref, 4),
                              entry_t=self.ENTRY_T.strftime("%H:%M"), exit_t=EXIT_T.strftime("%H:%M"), key=k)
            filled.append(self._open(pt, "NRML", "NFO", fill, oid, overnight=True, group=gid,
                                     meta={"opt": opt, "strike": k, "expiry": today.isoformat(), "spot": spot,
                                           "stop_px": stop_level(ref)}))
        self.structures[gid]["status"] = "open"
        self.mark_done("entry")
        out["opened"] = [p.symbol for p in filled]
        out["gid"] = gid
        logger.info("[{}] {} sold ATM {} straddle x{} (spot {:.2f}): {}", self.name, gid, k, qty, spot,
                    ", ".join(f"{p.symbol} @ {p.entry_px:.2f} stop {p.meta['stop_px']}" for p in filled))
        return out

    def _buy_back(self, pos: ValidatedPosition, quote: dict, note: str, kind: str = "normal") -> Optional[float]:
        if not self._still_open(pos):
            return None
        try:
            _oid, fill = paper_marketable(pos.symbol, "NFO", "BUY", pos.qty, "NRML", quote or {}, f"{self.TAG}-X")
        except Exception as exc:
            self._error(f"exit {pos.symbol}", exc)
            return None
        return self._close(pos, fill, note, kind=kind)

    def _unwind(self, filled: list[ValidatedPosition], lq: dict, kind: str) -> None:
        if filled:
            logger.critical("[{}] {} — buying back {} filled leg(s)", self.name, kind, len(filled))
        for pos in filled:
            self._deviation(kind, pos.symbol, "unwound")
            self._buy_back(pos, lq.get(pos.symbol) or {}, f"{kind}: unwound", kind=kind)

    # ── per-leg stops (every minute 09:21-15:14) ──
    @serialized
    async def check_stops(self) -> list[str]:
        now = self._now()
        today, t = now.date(), now.time().replace(tzinfo=None)
        legs = [p for p in self.positions() if p.meta.get("expiry") == today.isoformat()]
        if not legs or t >= EXIT_T or t < ENTRY_DEADLINE:
            return []
        q = await asyncio.to_thread(VD.quotes, [f"NFO:{p.symbol}" for p in legs])
        hit = []
        for p in legs:
            x = (q or {}).get(p.symbol) or {}
            px = max(float(x.get("ltp") or 0), float(x.get("ask") or 0))
            level = float(p.meta["stop_px"])
            try:
                bars = await asyncio.to_thread(leg_bars, p.symbol, today)
            except Exception as exc:
                self._error(f"bars {p.symbol}", exc)
                bars = []
            m = stop_trigger(bars, level, px)
            if m is None:
                continue
            if not (float(x.get("ask") or 0) > 0 or float(x.get("ltp") or 0) > 0):
                self._skip(p.symbol, "no_data:stop_quote", stage="exit")
                continue
            if m >= 0:
                lag = now.hour * 60 + now.minute - m
                if lag > 1:
                    self._deviation("stop_fill_lag", p.symbol, f"{lag} min after the triggering bar")
            net = self._buy_back(p, x, f"stop {STOP:.0%} @ level {level:.2f}")
            if net is not None:
                hit.append(p.symbol)
        return hit

    # ── 15:15 exit ──
    @serialized
    async def exit_due(self) -> list[str]:
        now = self._now()
        today, t = now.date(), now.time().replace(tzinfo=None)
        if t < EXIT_T:
            return []
        legs = [p for p in self.positions() if p.meta.get("expiry") == today.isoformat()]
        if not legs or t >= CLOSE_T:
            return await self.settle_due(now)
        q = await asyncio.to_thread(VD.quotes, [f"NFO:{p.symbol}" for p in legs])
        done = []
        for p in legs:
            x = (q or {}).get(p.symbol) or {}
            if not (float(x.get("ask") or 0) > 0 or float(x.get("ltp") or 0) > 0):
                self._skip(p.symbol, "no_data:exit_quote", stage="exit")
                continue
            if self._buy_back(p, x, "15:15 exit") is not None:
                done.append(p.symbol)
        return done

    # ── a leg left open after the close: intrinsic settlement (the scheduler's option settle job) ──
    @serialized
    async def settle_due(self, now: Optional[datetime] = None) -> list[str]:
        now = now or self._now()
        today, t = now.date(), now.time().replace(tzinfo=None)
        due = [p for p in self.positions()
               if p.meta.get("expiry", "9999") < today.isoformat()
               or (p.meta.get("expiry") == today.isoformat() and t >= CLOSE_T)]
        out = []
        from kite_client import kite_client
        for p in due:
            day = date.fromisoformat(p.meta["expiry"])
            try:
                s = await asyncio.to_thread(nifty_settle_close, day)
            except Exception as exc:
                self._error("settle closes", exc)
                s = None
            if s is None:
                self._skip(p.symbol, "no_data:settle_closes", stage="settle")
                continue
            k = float(p.meta["strike"])
            intrinsic = max(0.0, s - k) if p.meta.get("opt") == "CE" else max(0.0, k - s)
            if not self._still_open(p):
                continue
            kite_client.paper_fill_at(p.symbol, "NFO", "BUY", p.qty, "NRML", intrinsic, tag=f"{self.TAG}-SET",
                                      fill_kind="SETTLEMENT")
            self._deviation("missed_exit", p.symbol, f"settled at intrinsic {intrinsic:.2f}")
            self._close(p, intrinsic, f"settled at intrinsic (NIFTY {s:.2f})", kind="missed_exit")
            out.append(p.symbol)
        return out

    async def mark(self) -> dict:
        return {}                            # the paper broker's rows carry the marks (status: unrealised)

    # ── restart catch-up ──
    @serialized
    async def catch_up(self, now: Optional[datetime] = None) -> dict:
        now = now or self._now()
        self.auto_start(now.date())
        t = now.time().replace(tzinfo=None)
        out = {"settled": await self.settle_due(now)}
        if not is_trading_day(now.date()):
            return out
        if self.ENTRY_T <= t < self.ENTRY_DEADLINE and not self.done_today("entry"):
            out["entry"] = await self.decide_and_enter(late=True)
        if EXIT_T <= t < CLOSE_T:
            out["exit"] = await self.exit_due()
        elif t >= ENTRY_DEADLINE:
            out["stops"] = await self.check_stops()
        return out

    # ── readiness / status ──
    def live_readiness(self) -> dict:
        rows = self.ledger_rows()
        days = sorted({str(r.get("t", ""))[:10] for r in rows})
        return {"candidate": True, "proven": False, "days_traded": len(days), "target_days": self.POWERED_MIN_TRADES,
                "why_not": "DSR 0.01 at the lab's N (needs 0.95); paper measurement only"}

    def get_status(self) -> dict:
        st = super().get_status()
        st.update({"structures": dict(list(self.structures.items())[-10:]), "stop": STOP,
                   "next_jobs": {"entry": "09:20:00 on a NIFTY weekly expiry day", "stops": "every minute 09:21-15:14",
                                 "exit": "15:15:00", "settle": "after 15:30 only if a leg is still open"}})
        return st

    def export_book(self) -> dict:
        d = super().export_book()
        d["structures"] = dict(list(self.structures.items())[-20:])
        return d

    def import_book(self, d: dict, closed: set, stale: bool) -> None:
        super().import_book(d, closed, stale)
        self.structures.update((d or {}).get("structures") or {})
