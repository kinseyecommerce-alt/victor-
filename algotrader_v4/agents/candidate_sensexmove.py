"""
agents/candidate_sensexmove.py - buys ONE SENSEX option on expiry day once the index makes a sudden move (rule I_H of
stratlab/regular_batch38.py, stratlab/REGULAR_BATCH38.md) as a PAPER candidate agent. Owner's request 1 Jan 2027 ("Create a
new rule for this type of moving and trade"), made after they were told that none of the 25 rules of that study passed.

FAILED ITS STUDY: 66 trades on 144 expiry days 2023-08..2026-07, at Rs 1 lakh a trade +Rs 7.8 L (PF 1.23), but -Rs 11.2 L without
its three best trades, negative in the first half, 27 % winners, 13 losses in a row, and the same rule loses on NIFTY. It is
here to be measured at a small size, PAPER only, off unless VALIDATED_SENSEX_MOVE_ENABLED is true.

  day     SENSEX expiry day only
  signal  the first completed minute bar 11:30 .. 14:45 whose close is >= 0.25 % away from the close 15 bars before
          (the study's own sig_i on the index's 1-minute bars of the day)
  trade   buy the call (up) / put (down) 0.25 % out of the money, at the ask, in the minute after the signal bar; once a day
  size    as many lots as VALIDATED_SENSEX_MOVE_PREMIUM (Rs 10,000) pays for, at most 1,000 units; one lot dearer = no trade
  exit    15:15 at the bid. No stop and no target: the premium paid is the most a trade can lose (plus charges)
"""
from __future__ import annotations

import asyncio
from datetime import date, datetime, time as dtime, timedelta
from typing import Optional

import numpy as np
from loguru import logger

import agents.candidate_sensex as SXA
import validated_data as VD
from agents.validated_base import PlannedTrade, ValidatedPosition, fingerprint, paper_marketable, serialized
from ist_clock import is_trading_day, now_ist  # noqa: F401  (ValidatedAgent._now reads the clock from the agent's module)
from stratlab import regular_batch38 as B38

E = B38.E
LATE_MAX = 3                      # minutes after the study's entry minute in which a signal may still be traded
LAB_FINGERPRINT = fingerprint(B38.sig_i, B38.otm, consts={"FIRST": B38.FIRST, "LAST": B38.LAST, "MOVE": B38.MOVE, "OUT": B38.OUT,
                                                          "MOVE_BARS": B38.MOVE_BARS, "OTM": B38.OTM, "STEP": SXA.STEP})


def signal(closes: dict[int, float]) -> Optional[tuple[int, int, str]]:
    """(signal bar, strike, "CE" / "PE") of the study's rule on the bars known so far ({bars since 09:15: close}), or None."""
    c = np.full(E.NMIN, np.nan)
    for m, x in closes.items():
        if 0 <= m < E.NMIN and x > 0:
            c[m] = x
    return B38.sig_i(E.Day("SENSEX", "", "", 0, {"c": c}, {}))


def buy_qty(ask: float, lot: int, premium: float) -> int:
    """Units that `premium` rupees buy, in whole lots, one un-sliced order at most; 0 when one lot costs more."""
    lots = int(float(premium) // (float(ask) * int(lot)))
    return min(lots, SXA.MAX_UNITS // int(lot)) * int(lot)


class SensexMoveAgent(SXA.SensexStraddleAgent):
    name = "opt_sensex_move"
    SETTING = "sensex_move"
    LAB_ID = "SENSEX_I_H"
    VERSION = "SENSEX_I_H/v1"
    LAB_FINGERPRINT = LAB_FINGERPRINT
    TAG = "VAL-XMV"
    GID_PREFIX = "XMV"
    STOP = None
    ENTRY_T, ENTRY_DEADLINE, EXIT_T = dtime(11, 31), dtime(14, 50), dtime(15, 15)
    WHY_NOT = "its study failed the first screen: the profit comes from 3 of 66 trades; paper measurement only"
    NEXT_JOBS = {"entry": "twice a minute 11:31-14:49 on a SENSEX expiry day, once a day", "stops": "none (bought option)",
                 "exit": "15:15:00", "settle": "after 15:30 only if the option is still held"}
    LAB_EXPECTATION = {"ALL": {"n": 66, "net": 778623, "pf": 1.23, "win_rate": 0.27, "net_without_3_best": -1115900,
                               "worst_trade": -100634, "max_drawdown": -857931, "trade_rs": 100000},
                       "screen": False, "dsr": 0.0, "proven": False,
                       "study": "stratlab/regular_batch38.py I_H on SENSEX, stratlab/REGULAR_BATCH38.md", "data": SXA.DATA,
                       "live_only_guards": ["Rs 10,000 a trade (lab: Rs 1 lakh)", "bought at the ask, sold at the bid (lab: bar open "
                                            "+- max(0.05, 1 %))", "a signal seen more than 3 minutes late is not traded",
                                            "an option left past 15:30 settles at intrinsic (missed_exit)"]}

    def _ledger_extra(self, pos: ValidatedPosition, exit_px: float) -> dict:
        return {**super()._ledger_extra(pos, exit_px), "signal_at": pos.meta.get("signal_at")}

    def _index_closes(self, now: datetime) -> dict[int, float]:
        """Today's completed 1-minute closes of SENSEX from 11:00 on, {bars since 09:15: close}."""
        from kite_client import kite_client
        try:
            tok = int(kite_client.get_instrument_tokens(["SENSEX"], "BSE").get("SENSEX") or 0)
        except Exception:
            tok = 0
        day = now.date()
        rows = kite_client.historical_data(tok or SXA.SENSEX_TOKEN, datetime.combine(day, dtime(11, 0)),
                                           datetime.combine(day, now.time().replace(tzinfo=None)), "minute") or []
        out = {}
        for r in rows:
            ts = r["date"] if not isinstance(r["date"], str) else datetime.fromisoformat(r["date"])
            m = ts.hour * 60 + ts.minute
            if ts.date() == day and m < now.hour * 60 + now.minute:           # never the bar still forming
                out[m - 555] = float(r.get("close") or 0)
        return out

    def _once(self, reason: str, out: dict) -> dict:
        """A reason that repeats every minute goes to the log once a day."""
        out["reason"] = reason
        seen = self.day_state().setdefault("said", [])
        if reason not in seen:
            seen.append(reason)
            self._skip("*", reason)
        return out

    @serialized
    async def decide_and_enter(self, late: bool = False) -> dict:
        now = self._now()
        today, t = now.date(), now.time().replace(tzinfo=None)
        out = {"day": today.isoformat(), "opened": [], "reason": ""}

        def done(reason: str, log: bool = True) -> dict:
            out["reason"] = reason
            if log:
                self._skip("*", reason)
            self.mark_done("entry")
            return out

        quiet = ("kill_switch" if not self._setting("enabled", False) else "not_trading_day" if not is_trading_day(today) else
                 "already_entered" if self.done_today("entry") else "too_early" if t < self.ENTRY_T else "")
        if quiet:
            out["reason"] = quiet
            return out
        try:
            expiry = await asyncio.to_thread(self._expiry_today, today)
        except Exception as exc:
            self._error("expiry lookup", exc)
            return done("no_contract")
        if not expiry:
            self._log("entry", "*", "info", self.NOT_DAY)
            return done(self.NOT_DAY, log=False)
        if t >= self.ENTRY_DEADLINE:
            return done("no_signal")
        try:
            closes = await asyncio.to_thread(self._index_closes, now)
        except Exception as exc:
            logger.warning("[{}] index bars: {}", self.name, exc)
            closes = {}
        if not closes:
            return self._once("no_data:index_bars", out)
        hit = signal(closes)
        if hit is None:
            out["reason"] = "waiting"
            return out
        m, k, opt = hit
        at = f"{(m + 555) // 60:02d}:{(m + 555) % 60:02d}"
        lag = now.hour * 60 + now.minute - 555 - (m + 1)
        if lag > LATE_MAX:
            return done(f"signal_missed: {at}")
        block = self.entry_block_reason()
        if block:
            return self._once(block, out)                                    # tried again until the signal is too old
        reason = await self._buy(today, now, m, at, k, opt, closes[m], out)
        if reason.startswith("no_data"):
            return self._once(reason, out)
        if reason:
            return done(reason)
        if lag:
            self._deviation("late_entry", out["opened"][0], f"{lag} min after the signal's entry minute")
        self.mark_done("entry")
        return out

    async def _buy(self, today: date, now: datetime, m: int, at: str, k: int, opt: str, spot: float, out: dict) -> str:
        """Buy the signal's option; '' on success, else the skip reason."""
        import options_resolver as ORS
        from sebi_compliance import sebi_compliance
        c = ORS.resolve_exact(self.UNDERLYING, today, k, opt)
        if c is None:
            return "no_contract"
        sym = c.tradingsymbol
        x = (await asyncio.to_thread(VD.quotes, [f"{self.EXCHANGE}:{sym}"]) or {}).get(sym) or {}
        bid, ask = float(x.get("bid") or 0), float(x.get("ask") or 0)
        if not (bid > 0 and ask > 0):
            return "no_data:leg_quote"
        lot = int(c.lot_size or 0) or self._default_lot(today)
        qty = buy_qty(ask, lot, float(self._setting("premium", 0.0) or 0.0))
        if qty <= 0:
            return "too_dear"
        qty = self.alloc_lots(qty // lot) * lot
        if qty <= 0:
            return "allocator_zero"
        ok, _algo, reason = sebi_compliance.pre_order_check(
            strategy=self.name, symbol=sym, exchange=self.EXCHANGE, transaction_type="BUY", quantity=qty, order_type="LIMIT",
            price_at_signal=ask, signal_source=self.LAB_ID, regime="n/a")
        if not ok:
            return f"sebi: {reason}"
        try:
            oid, fill = paper_marketable(sym, self.EXCHANGE, "BUY", qty, "NRML", x, f"{self.TAG}-B")
        except Exception as exc:
            self._error(f"entry {sym}", exc)
            return "order_failed"
        sebi_compliance.record_order_id(self.name, sym, oid)
        gid = f"{self.GID_PREFIX}-{today.strftime('%Y%m%d')}"
        self.structures[gid] = {"gid": gid, "spot": spot, "strike": k, "opt": opt, "lot": lot, "qty": qty, "signal_at": at,
                                "status": "open"}
        ref = float(x.get("ltp") or 0) or (bid + ask) / 2.0
        entry_t = (datetime.combine(today, dtime(9, 15)) + timedelta(minutes=m + 1)).strftime("%H:%M")
        pt = PlannedTrade(symbol=sym, side=1, qty=qty, entry_ref=round(ref, 4), entry_t=entry_t,
                          exit_t=self.EXIT_T.strftime("%H:%M"), key=k)
        self._open(pt, "NRML", self.EXCHANGE, fill, oid, overnight=True, group=gid,
                   meta={"opt": opt, "strike": k, "expiry": c.expiry.isoformat(), "spot": spot, "signal_at": at, "stop_px": None})
        out.update(opened=[sym], gid=gid)
        logger.info("[{}] {}: SENSEX moved to {:.2f} in 15 minutes ({} bar): bought {} {} @ {:.2f} = Rs {:,.0f}", self.name, gid,
                    spot, at, qty, sym, fill, qty * fill)
        return ""

    async def check_stops(self) -> list[str]:
        return []                            # the premium is the limit; the study's rule has no stop
