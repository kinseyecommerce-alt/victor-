"""
agents/candidate_settle.py - trades the SETTLEMENT AVERAGE of the index at 15:20 on expiry day (rules SELL_1520 / BUY_1520 of
stratlab/regular_batch45.py, stratlab/REGULAR_BATCH45.md) as PAPER candidate agents, one for NIFTY, one for SENSEX. Owner's
request 1 Jan 2027 ("Yes" to the 3:20 PM expiry-day strategy in paper, about Rs 5 lakh margin a trade).

NOT PROVEN: the rules passed the study's tests on both indices, DSR 0 at the lab's N. The study's data end in May 2026 and no data of
the settlement rule in force since 7 Dec 2026 is tested. PAPER only, off unless VALIDATED_SETTLE_NIFTY_ENABLED /
VALIDATED_SETTLE_SENSEX_ENABLED is true.

  why     index options settle at the average of the index over 15:00 - 15:30. At 15:20 two thirds of it are fixed
  day     the index's own option expiry day only
  15:20   fair value of every option within 1 % of spot: the study's normal model on the known 1-minute closes since 15:00, the spot
          and the last hour's volatility
  sell    the option whose price is furthest above its fair value     buy   the one furthest below it
          each only if the gap is at least 0.01 % of the index plus the 1 % (Rs 0.05) fill allowance; at most one of each
  size    one short leg's Rs 5 L margin for both sides (at least 1 lot)
  exit    none: held to the settlement, no stop. A sold option has no fixed largest loss
"""
from __future__ import annotations

import asyncio
from datetime import date, datetime, time as dtime
from typing import Optional

import numpy as np
from loguru import logger

import agents.candidate_sensex as SXA
import agents.candidate_straddle as CS
import validated_data as VD
from agents.validated_base import PlannedTrade, ValidatedPosition, fingerprint, paper_marketable, serialized
from ist_clock import is_trading_day, now_ist  # noqa: F401  (ValidatedAgent._now reads the clock from the agent's module)
from stratlab import regular_batch45 as B45

E = B45.E
T = B45.M("15:20")                                   # bars since 09:15
SIDES = (("SELL", -1), ("BUY", 1))
LAB_FINGERPRINT = fingerprint(B45.outlook, B45.fair, B45.pick, B45.settled, E.units, E.haircut,
                              consts={"T0": B45.T0, "T1": B45.T1, "T": T, "NEAR": B45.NEAR, "GAP": B45.GAP, "VOLBARS": B45.VOLBARS,
                                      "SELL_MARGIN_RS": E.SELL_MARGIN_RS, "NAKED_MARGIN_PCT": E.NAKED_MARGIN_PCT})


def outlook(closes: dict[int, float], t: int, spot: float) -> Optional[tuple[float, float]]:
    """The study's (mean, deviation) of the settlement average from the closes before minute t ({bars since 09:15: close}), with the
    rest of the window expected at the live `spot` instead of the last close (the same number when they are equal)."""
    c = np.full(E.NMIN, np.nan)
    for m, x in closes.items():
        if 0 <= m < t and x > 0:
            c[m] = x
    o = B45.outlook(c, t)
    return o and (o[0] + (B45.T1 - t) * (float(spot) - c[t - 1]) / (B45.T1 - B45.T0), o[1])


def choose(o: tuple[float, float], spot: float, prices: dict, side: int) -> Optional[tuple]:
    """(strike, "CE" / "PE", price, fair value) of the most mispriced option in the direction of `side` (1 buy, -1 sell), or None: the
    study's pick on {(strike, type): last price}."""
    best = None
    for (k, typ), px in prices.items():
        if px <= 0 or abs(k / spot - 1) > B45.NEAR:
            continue
        f = B45.fair(*o, k, typ)
        edge = side * (f - px) - max(0.05, 0.01 * px) - B45.GAP * spot
        if edge >= 0 and (best is None or edge > best[0]):
            best = (edge, k, typ, float(px), f)
    return best[1:] if best else None


def leg_qty(spot: float, lot: int, max_units: int) -> int:
    """regular_opt_engine.units for one short leg: Rs 5 L at 12 % of the notional a lot, at least one lot."""
    lots = max(1, int(E.SELL_MARGIN_RS // (E.NAKED_MARGIN_PCT * float(spot) * int(lot))))
    return min(lots * int(lot), (max_units // int(lot)) * int(lot))


class SettleMixin:
    LAB_FINGERPRINT = LAB_FINGERPRINT
    STOP = None
    ENTRY_T, ENTRY_DEADLINE, EXIT_T = dtime(15, 20), dtime(15, 23), CS.CLOSE_T      # the exit is the settlement
    INDEX_TOKEN = 0
    WHY_NOT = "passed the study's tests, but DSR 0 at the lab's N, small (Rs 600-800 a trade) and untested since the settlement rule " \
              "changed on 7 Dec 2026; paper measurement only"
    NEXT_JOBS = {"entry": "15:20:05 on the index's expiry day (until 15:22 when a price is missing)", "stops": "none",
                 "exit": "none: held to the settlement", "settle": "15:31, at the index's 15:00-15:30 average"}

    def _ledger_extra(self, pos: ValidatedPosition, exit_px: float) -> dict:
        return {**super()._ledger_extra(pos, exit_px), **{k: pos.meta.get(k) for k in ("fair", "touch", "known")}}

    def _qty(self, spot: float, lot: int) -> int:
        return leg_qty(spot, lot, E.MAX_UNITS[self.UNDERLYING])

    def _index_closes(self, now: datetime) -> dict[int, float]:
        """Today's completed 1-minute closes of the index from 14:00 on, {bars since 09:15: close}."""
        from kite_client import kite_client
        day = now.date()
        rows = kite_client.historical_data(self.INDEX_TOKEN, datetime.combine(day, dtime(14, 0)),
                                           datetime.combine(day, now.time().replace(tzinfo=None)), "minute") or []
        out = {}
        for r in rows:
            ts = r["date"] if not isinstance(r["date"], str) else datetime.fromisoformat(r["date"])
            m = ts.hour * 60 + ts.minute
            if ts.date() == day and m < now.hour * 60 + now.minute:           # never the bar still forming
                out[m - 555] = float(r.get("close") or 0)
        return out

    def _chain(self, today: date, spot: float) -> dict:
        """{(strike, type): contract} of today's expiry within 1 % of spot."""
        import options_resolver as ORS
        step = E.STEP[self.UNDERLYING]
        out = {}
        for k in range(int(spot * (1 - B45.NEAR) // step) * step, int(spot * (1 + B45.NEAR)) + step, step):
            for typ in ("CE", "PE"):
                c = ORS.resolve_exact(self.UNDERLYING, today, k, typ)
                if c is not None:
                    out[(k, typ)] = c
        return out

    @serialized
    async def decide_and_enter(self, late: bool = False) -> dict:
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
                 "already_entered" if self.done_today("entry") else "too_early" if t < self.ENTRY_T else "")
        if quiet:
            return stop(quiet, done=False, log=False)
        try:
            expiry = await asyncio.to_thread(self._expiry_today, today)
        except Exception as exc:
            self._error("expiry lookup", exc)
            return stop("no_contract", done=False)                   # asked again until 15:23
        if not expiry:
            self._log("entry", "*", "info", self.NOT_DAY)
            return stop(self.NOT_DAY, log=False)
        if t >= self.ENTRY_DEADLINE:
            return stop("entry_window_missed")
        block = self.entry_block_reason()
        if block:
            return stop(block, done=False)
        if self.positions():
            return stop("position_open")
        try:
            closes = await asyncio.to_thread(self._index_closes, now)
        except Exception as exc:
            logger.warning("[{}] index bars: {}", self.name, exc)
            closes = {}
        m = now.hour * 60 + now.minute - 555
        if not closes.get(m - 1):
            return stop("no_data:index_bars", done=False)
        spot_key = f"{self.SPOT_EXCHANGE}:{self.SPOT_QUOTE}"
        chain = await asyncio.to_thread(self._chain, today, closes[m - 1])
        if not chain:
            return stop("no_contract")
        # the index and its options in ONE request: prices of the same moment
        q = await asyncio.to_thread(VD.quotes, [spot_key] + [f"{self.EXCHANGE}:{c.tradingsymbol}" for c in chain.values()]) or {}
        spot = float((q.get(self.SPOT_QUOTE) or {}).get("ltp") or 0)
        if spot <= 0:
            return stop("no_data:spot", done=False)
        o = outlook(closes, m, spot)
        if o is None:
            return stop("no_data:index_bars", done=False)
        seen = {key: q.get(c.tradingsymbol) or {} for key, c in chain.items()}
        prices = {key: float(x.get("ltp") or 0) for key, x in seen.items()
                  if float(x.get("bid") or 0) > 0 and float(x.get("ask") or 0) > 0}
        if not prices:
            return stop("no_data:leg_quote", done=False)
        gid = f"{self.GID_PREFIX}-{today.strftime('%Y%m%d')}"
        said = []
        for what, side in SIDES:
            p = choose(o, spot, prices, side)
            why = "no_gap" if p is None else self._trade(what, side, p, chain[p[:2]], seen[p[:2]], spot, gid, today, m, out)
            if why:
                said.append(f"{what.lower()}: {why}")
                self._log("entry", "*", "info", said[-1])
        out["reason"] = "; ".join(said)
        if out["opened"]:
            self.structures[gid] = {"gid": gid, "spot": spot, "mean": round(o[0], 2), "dev": round(o[1], 2), "status": "open"}
            if late or m > T:
                self._deviation("late_entry", "*", f"entry at {t.strftime('%H:%M:%S')}")
        self.mark_done("entry")
        logger.info("[{}] {}: index {:.2f}, expected settlement {:.2f} +- {:.2f}: {} {}", self.name, gid, spot, *o, out["opened"] or
                    "nothing traded", out["reason"])
        return out

    def _trade(self, what: str, side: int, p: tuple, c, x: dict, spot: float, gid: str, today: date, m: int, out: dict) -> str:
        """One order at the touch; '' on success, else why not."""
        from sebi_compliance import sebi_compliance
        k, typ, px, f = p
        sym = c.tradingsymbol
        touch = float(x["ask"] if side > 0 else x["bid"])
        if side * (f - touch) < B45.GAP * spot:                       # the study's gap has to be there at the price really on offer
            return f"no_gap_at_the_touch {sym}"
        lot = int(c.lot_size or 0) or self._default_lot(today)
        qty = self.alloc_lots(self._qty(spot, lot) // lot) * lot
        if qty <= 0:
            return "allocator_zero"
        ok, _algo, reason = sebi_compliance.pre_order_check(
            strategy=self.name, symbol=sym, exchange=self.EXCHANGE, transaction_type=what, quantity=qty, order_type="LIMIT",
            price_at_signal=touch, signal_source=self.LAB_ID, regime="n/a")
        if not ok:
            return f"sebi: {reason}"
        try:
            oid, fill = paper_marketable(sym, self.EXCHANGE, what, qty, "NRML", x, f"{self.TAG}-{what[0]}")
        except Exception as exc:
            self._error(f"entry {sym}", exc)
            return "order_failed"
        sebi_compliance.record_order_id(self.name, sym, oid)
        pt = PlannedTrade(symbol=sym, side=side, qty=qty, entry_ref=round(px, 4), entry_t=f"{(m + 555) // 60:02d}:{(m + 555) % 60:02d}",
                          exit_t=self.EXIT_T.strftime("%H:%M"), key=k)
        self._open(pt, "NRML", self.EXCHANGE, fill, oid, overnight=True, group=gid,
                   meta={"opt": typ, "strike": k, "expiry": c.expiry.isoformat(), "spot": spot, "stop_px": None, "fair": round(f, 2),
                         "touch": touch, "known": m - B45.T0})
        out["opened"].append(sym)
        return ""

    async def check_stops(self) -> list[str]:
        return []

    async def exit_due(self) -> list[str]:
        return await self.settle_due()

    @serialized
    async def settle_due(self, now: Optional[datetime] = None) -> list[str]:
        """The rule's exit: after 15:30 each option is booked at its value against the index's 15:00 - 15:30 average."""
        now = now or self._now()
        today, t = now.date().isoformat(), now.time().replace(tzinfo=None)
        out = []
        from kite_client import kite_client
        for p in self.positions():
            exp = p.meta.get("expiry", "9999")
            if not (exp < today or (exp == today and t >= CS.CLOSE_T)):
                continue
            try:
                s = await asyncio.to_thread(self._settle_close, date.fromisoformat(exp))
            except Exception as exc:
                self._error("settle closes", exc)
                s = None
            if s is None:
                self._skip(p.symbol, "no_data:settle_closes", stage="settle")
                continue
            if not self._still_open(p):
                continue
            val = round(max(0.0, (s - float(p.meta["strike"])) * (1 if p.meta["opt"] == "CE" else -1)), 2)
            kite_client.paper_fill_at(p.symbol, self.EXCHANGE, "BUY" if p.side == "SELL" else "SELL", p.qty, "NRML", val,
                                      tag=f"{self.TAG}-SET", fill_kind="SETTLEMENT")
            self._close(p, val, f"settled ({self.UNDERLYING} average {s:.2f})")
            self._mark_closed(p.group)
            out.append(p.symbol)
        return out


def _lab(sell: dict, buy: dict) -> dict:
    return {"SELL": sell, "BUY": buy, "screen": True, "dsr": 0.0, "proven": False,
            "study": "stratlab/regular_batch45.py SELL_1520 / BUY_1520, stratlab/REGULAR_BATCH45.md", "data": SXA.DATA,
            "live_only_guards": ["rest of the average expected at the live index price (lab: the 15:19 close)",
                                 "the gap must also be there at the bid (sell) / ask (buy), and both must exist (lab: bar open -+ 1 %)",
                                 "a missing price is asked for again until 15:22 (late_entry)",
                                 "settled at our own average of the 15:00-15:29 index closes, as the lab"]}


class SettleNiftyAgent(SettleMixin, CS.ExpiryStraddleAgent):
    name = "opt_settle_nifty"
    SETTING = "settle_nifty"
    LAB_ID = "NIFTY_SETTLE_1520"
    VERSION = "NIFTY_SETTLE_1520/v1"
    TAG = "VAL-SVN"
    GID_PREFIX = "SVN"
    INDEX_TOKEN = CS.NIFTY_50_TOKEN
    LAB_EXPECTATION = _lab({"n": 81, "net": 53979, "pf": 10.5, "win_rate": 0.85, "worst_trade": -1030},
                           {"n": 56, "net": 33388, "pf": 6.5, "win_rate": 0.77, "worst_trade": -1067})


class SettleSensexAgent(SettleMixin, SXA.SensexStraddleAgent):
    name = "opt_settle_sensex"
    SETTING = "settle_sensex"
    LAB_ID = "SENSEX_SETTLE_1520"
    VERSION = "SENSEX_SETTLE_1520/v1"
    TAG = "VAL-SVX"
    GID_PREFIX = "SVX"
    INDEX_TOKEN = SXA.SENSEX_TOKEN
    LAB_EXPECTATION = _lab({"n": 74, "net": 57224, "pf": 10.6, "win_rate": 0.80, "worst_trade": -1287},
                           {"n": 73, "net": 51990, "pf": 10.2, "win_rate": 0.81, "worst_trade": -1500})
