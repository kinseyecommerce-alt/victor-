"""
agents/candidate_expiryweek.py - holds ONE NIFTY future for the week after the monthly expiry (rule EXPIRY_WEEK of
stratlab/regular_batch33.py, stratlab/REGULAR_BATCH33.md) as a PAPER candidate agent. Owner's request 1 Jan 2027.

DID NOT PASS: on the unseen years 2005-2011 83 trades, +0.75 % a trade after costs and an ordinary week, t 1.62 (2.0 needed); on
2013-2026, the years that gave the idea, +0.70 %. The study used the 50 most traded shares in place of NIFTY. One trade a month
with the full market risk and no stop: falls of 6 to 12 % in the week are in the record. PAPER only, off by default.

  day    the NIFTY monthly expiry day: the day the near NIFTY future expires (instrument master; moved by a holiday = the moved day)
  buy    the NEXT month's NIFTY future at the opening (09:15:05, at the ask), VALIDATED_EXPIRY_WEEK_LOTS lots (1)
  sell   at the opening 7 calendar days later (a holiday: the next session), at the bid. No stop, no target, no filter
  late   no price by 09:25 on the entry day = no trade; an exit that was missed is made up at the next chance (late_exit). A future
         that reached its own expiry unsold settles at NIFTY's closing average
"""
from __future__ import annotations

import asyncio
from datetime import date, datetime, time as dtime, timedelta
from typing import Optional

from loguru import logger

import agents.candidate_straddle as CS
import validated_data as VD
from agents.validated_base import (PlannedTrade, ValidatedAgent, ValidatedPosition, fingerprint, paper_fill_at, paper_marketable,
                                   serialized)
from config import settings
from ist_clock import is_trading_day, now_ist  # noqa: F401  (ValidatedAgent._now reads the clock from the agent's module)
from stratlab import regular_batch33 as B33

HOLD_DAYS = 7                                                     # calendar days, as the study
ENTRY_T, ENTRY_DEADLINE, CLOSE_T = dtime(9, 15, 5), dtime(9, 25), dtime(15, 30)
RETRY_S = 10.0
LAB_FINGERPRINT = fingerprint(B33.trades, B33.verdict, consts={"COST": B33.COST, "HOLD_DAYS": HOLD_DAYS})


def exit_day(entry: date) -> date:
    """The session of the exit: 7 calendar days after the entry, the next session when that day is a holiday."""
    d = entry + timedelta(days=HOLD_DAYS)
    while not is_trading_day(d):
        d += timedelta(days=1)
    return d


def contracts(today: date) -> tuple[bool, Optional[dict]]:
    """(does the near NIFTY future expire today?, the next month's contract) from the instrument master."""
    import options_resolver as ORS
    rows = sorted((r for r in ORS._instruments() if r.get("name") == "NIFTY" and r.get("instrument_type") == "FUT"
                   and str(r.get("segment", "")).endswith("FUT") and r.get("expiry") and r["expiry"] >= today),
                  key=lambda r: r["expiry"])
    if not rows:
        raise RuntimeError("no NIFTY future in the instrument master")
    later = [r for r in rows if r["expiry"] > today]
    return rows[0]["expiry"] == today, later[0] if later else None


class ExpiryWeekAgent(ValidatedAgent):
    name = "fut_expiry_week"
    product = "NRML"
    SETTING = "expiry_week"                  # settings.validated_expiry_week_enabled / _lots / _dd_kill
    COST_KIND = "future"
    LAB_ID = "EXPIRY_WEEK"
    VERSION = "EXPIRY_WEEK/v1"
    LAB_FINGERPRINT = LAB_FINGERPRINT
    POWERED_MIN_TRADES = 26                  # one trade a month
    LAB_EXPECTATION = {"UNSEEN_2005_2011": {"n": 83, "up": 64, "net_pct": 0.97, "net_over_ordinary_week_pct": 0.75, "t": 1.62,
                                            "worst_pct": -12.2},
                       "IDEA_2013_2026": {"n": 167, "up": 115, "net_pct": 0.87, "net_over_ordinary_week_pct": 0.70,
                                          "worst_pct": -5.9},
                       "screen": False, "dsr": None, "proven": False,
                       "study": "stratlab/regular_batch33.py EXPIRY_WEEK, stratlab/REGULAR_BATCH33.md",
                       "live_only_guards": ["the NIFTY future of the next month (lab: the 50 most traded shares)",
                                            "bought at the ask and sold at the bid at 09:15:05 (lab: the opening price, 5 bps a side)",
                                            "no price by 09:25 = no trade"]}
    NEXT_JOBS = {"entry": "09:15:05 on the NIFTY monthly expiry day", "exit": "09:15:05 seven days later", "stops": "none"}

    def _lots(self) -> int:
        return max(0, int(self._setting("lots", 1) or 0))

    def daily_loss_limit(self) -> float:
        return 0.0                           # one trade a month; the drawdown kill is its limit

    def dd_limit(self) -> float:
        return super().dd_limit() * self._lots()

    def _ledger_extra(self, pos: ValidatedPosition, exit_px: float) -> dict:
        return {k: pos.meta.get(k) for k in ("entry_day", "exit_due", "expiry", "lot")}

    async def _quote(self, symbol: str, side: str, until: dtime) -> dict:
        """The future's quote once it can be traded ({} when there is none by `until`)."""
        while True:
            x = (await asyncio.to_thread(VD.quotes, [f"NFO:{symbol}"]) or {}).get(symbol) or {}
            if float(x.get("ask" if side == "BUY" else "bid") or 0) > 0 and float(x.get("ltp") or 0) > 0:
                return x
            if (self._now() + timedelta(seconds=RETRY_S)).time().replace(tzinfo=None) >= until:
                return {}
            await asyncio.sleep(RETRY_S)

    # ── entry ──
    @serialized
    async def enter(self, late: bool = False) -> dict:
        now = self._now()
        today, t = now.date(), now.time().replace(tzinfo=None)
        out = {"day": today.isoformat(), "opened": [], "reason": ""}

        def stop(reason: str, done: bool = True, log: bool = True) -> dict:
            out["reason"] = reason
            if log:
                self._skip("*", reason)
            if done:
                self.mark_done("entry")
            return out

        quiet = ("kill_switch" if not self._setting("enabled", False) else "not_trading_day" if not is_trading_day(today) else
                 "already_entered" if self.done_today("entry") else "too_early" if t < dtime(9, 15) else "")
        if quiet:
            return stop(quiet, done=False, log=False)
        try:
            expires, c = await asyncio.to_thread(contracts, today)
        except Exception as exc:
            self._error("contract lookup", exc)
            return stop("no_contract", done=False)               # a restart before 09:25 asks again
        if not expires:
            return stop("not_monthly_expiry_day", log=False)
        if t >= ENTRY_DEADLINE:
            return stop("entry_window_missed")
        block = self.entry_block_reason()
        if block:
            return stop(block, done=False)
        if self.positions():
            return stop("position_open")
        lot = int((c or {}).get("lot_size") or 0)
        if not c or lot <= 0:
            return stop("no_contract")
        sym, qty = c["tradingsymbol"], self.alloc_lots(self._lots()) * lot
        if qty <= 0:
            return stop("allocator_zero")
        x = await self._quote(sym, "BUY", ENTRY_DEADLINE)
        if not x:
            return stop("no_data:future_quote")
        ask = float(x["ask"])
        from sebi_compliance import sebi_compliance
        ok, _algo, reason = sebi_compliance.pre_order_check(
            strategy=self.name, symbol=sym, exchange="NFO", transaction_type="BUY", quantity=qty, order_type="LIMIT",
            price_at_signal=ask, signal_source=self.LAB_ID, regime="n/a", is_future=True)
        if not ok:
            return stop(f"sebi: {reason}")
        block = self.entry_block_reason()                        # the quote may have taken minutes
        if block:
            return stop(block, done=False)
        try:
            oid, fill = paper_marketable(sym, "NFO", "BUY", qty, "NRML", x, "VAL-EXW-IN")
        except Exception as exc:
            self._error(f"entry {sym}", exc)
            return stop("order_failed")
        sebi_compliance.record_order_id(self.name, sym, oid)
        if late or self._now().time().replace(tzinfo=None) >= dtime(9, 16):
            self._deviation("late_entry", sym, f"bought at {self._now().strftime('%H:%M:%S')}")
        due = exit_day(today)
        pt = PlannedTrade(symbol=sym, side=1, qty=qty, entry_ref=float(x.get("open") or 0) or float(x["ltp"]), entry_t="09:15",
                          exit_t="09:15", key=0.0)
        self._open(pt, "NRML", "NFO", fill, oid, overnight=True,
                   meta={"entry_day": today.isoformat(), "exit_due": due.isoformat(), "expiry": c["expiry"].isoformat(), "lot": lot})
        self.mark_done("entry")
        out["opened"] = [sym]
        logger.info("[{}] bought {} {} @ {:.2f} (contract value Rs {:,.0f}), to be sold at the opening of {}", self.name, qty, sym, fill,
                    qty * fill, due)
        return out

    # ── exit ──
    @serialized
    async def exit_due(self) -> list[str]:
        """Sell what is due: at the opening of its exit day, or at the first chance after it."""
        now = self._now()
        today, t = now.date(), now.time().replace(tzinfo=None)
        done = []
        if not is_trading_day(today) or not dtime(9, 15) <= t < CLOSE_T:
            return done
        for p in [p for p in self.positions() if p.meta["exit_due"] <= today.isoformat() <= p.meta["expiry"]]:
            if settings.trading_mode != "PAPER":
                self._skip(p.symbol, "live_mode_refused", stage="exit")
                continue
            x = await self._quote(p.symbol, "SELL", ENTRY_DEADLINE if t < ENTRY_DEADLINE else t)          # after 09:25: one look
            if not x:
                self._skip(p.symbol, "no_data:exit_quote", stage="exit")
                continue
            if not self._still_open(p):
                continue
            late = today.isoformat() > p.meta["exit_due"] or self._now().time().replace(tzinfo=None) >= dtime(9, 16)
            try:
                _oid, fill = paper_marketable(p.symbol, "NFO", "SELL", p.qty, "NRML", x, "VAL-EXW-OUT")
            except Exception as exc:
                self._error(f"exit {p.symbol}", exc)
                continue
            if late:
                self._deviation("late_exit", p.symbol, f"due {p.meta['exit_due']}")
            self._close(p, fill, "opening one week after the monthly expiry", kind="late_exit" if late else "normal")
            done.append(p.symbol)
        return done

    @serialized
    async def settle_due(self, now: Optional[datetime] = None) -> list[str]:
        """The settle job (15:01 .. 16:51, every ten minutes): an exit still owed today is made up; a future past its own expiry settles."""
        now = now or self._now()
        today, t = now.date(), now.time().replace(tzinfo=None)
        out = await self.exit_due()
        for p in self.positions():
            exp = date.fromisoformat(p.meta["expiry"])
            if not (exp < today or (exp == today and t >= CLOSE_T)):
                continue
            try:
                s = await asyncio.to_thread(CS.nifty_settle_close, exp)
            except Exception as exc:
                self._error("settle closes", exc)
                s = None
            if s is None:
                self._skip(p.symbol, "no_data:settle_closes", stage="settle")
                continue
            if not self._still_open(p):
                continue
            paper_fill_at(p.symbol, "NFO", "SELL", p.qty, "NRML", s, "VAL-EXW-SET", "SETTLEMENT")
            self._deviation("missed_exit", p.symbol, f"settled at NIFTY {s:.2f}")
            self._close(p, s, f"settled at expiry (NIFTY {s:.2f})", kind="missed_exit")
            out.append(p.symbol)
        return out

    async def mark(self) -> dict:
        return {}                            # the paper broker's row carries the mark (status: unrealised)

    @serialized
    async def catch_up(self, now: Optional[datetime] = None) -> dict:
        now = now or self._now()
        self.auto_start(now.date())
        out = {"closed": await self.settle_due(now)}
        if is_trading_day(now.date()) and ENTRY_T <= now.time().replace(tzinfo=None) < ENTRY_DEADLINE:
            out["entry"] = await self.enter(late=True)
        return out

    def live_readiness(self) -> dict:
        return {"candidate": True, "proven": False, "trades": len(self.ledger_rows()), "target_trades": self.POWERED_MIN_TRADES,
                "why_not": "its study did not pass (t 1.62, 2.0 needed); one trade a month; paper measurement only"}

    def get_status(self) -> dict:
        st = super().get_status()
        st.update({"lots": self._lots(), "stop": None, "next_jobs": dict(self.NEXT_JOBS)})
        return st
