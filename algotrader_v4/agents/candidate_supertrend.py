"""
agents/candidate_supertrend.py — SELL_ST_30 (stratlab/regular_intraday_tf.py, REGULAR_OPTIONS.md section 5) as a PAPER
candidate agent.

NOT PROVEN: of the 92 indicator / timeframe variants of the multi-timeframe study (real 1-minute NIFTY option prices
2021-26) it is the only one that passed the screen, its FINAL look and the "not the same bet" rule (351 trade days,
+Rs 2.23 L, PF 1.22; FINAL +Rs 84 k PF 1.26; correlation ~0 with the expiry-day straddles), but its first discovery half
made only ~Rs 7 k, 2022 lost Rs 1.0 L and DSR is 0. Added at the owner's request (18 Dec 2026) to measure it in paper;
PAPER only, off unless VALIDATED_ST30_SELL_ENABLED=true.

The tested rule (functions imported from the study, never copied):
  bars    NIFTY 50 30-minute bars aligned at 09:15 from the 1-minute index (the previous session's bars first, for the
          indicator warm-up); Supertrend(10, 3) direction; the state carries the last direction
  event   a COMPLETED 30-minute bar where the direction flips (09:45 ... 14:45 bar closes; the 14:45 bar is the last that enters)
  trade   at the event: buy back the open leg, then SELL the ATM PE (flip up) / CE (flip down) of the nearest listed
          NIFTY expiry at the next minute's open; no entry after 14:45
  stop    30 % per leg (bought back once the leg trades at >= entry x 1.3; bar high or open, as the engine)
  exit    the next event, the stop, or 15:15
  size    regular_opt_engine.units "sell": lots = max(1, floor(Rs 5 L / (12 % x spot x lot))), <= 1,800 units

Paper execution: decisions at :45:20 / :15:20 (the just-completed 1-minute bars from Kite historical); entries are
marketable LIMITs at the bid; stops checked every minute on the completed bars since entry and the live quote and
filled at the ask; a leg left open (process down) is bought back at the next chance (deviation missed_exit), or
settled at intrinsic when it expired.
"""
from __future__ import annotations

import asyncio
from datetime import date, datetime, time as dtime, timedelta
from typing import Optional

import numpy as np
from loguru import logger

import validated_data as VD
from agents.validated_base import (ValidatedAgent, PlannedTrade, ValidatedPosition, fingerprint, paper_marketable,
                                   serialized)
from agents import candidate_straddle as CS
from config import settings
from ist_clock import now_ist, is_trading_day
from stratlab import regular_opt_engine as ROE
from stratlab import regular_options as RO
from stratlab import regular_intraday_tf as RIT

LAB_ID = "SELL_ST_30"
SIG, TF, MODE = RIT.VARIANTS[LAB_ID]                 # ("ST", 30, "sell")
STOP = RIT.SELL_STOP                                 # 0.30
OPEN_M = 9 * 60 + 15
ENTRY_LAST_T = dtime(14, 45)                         # RIT.ENTRY_LAST
EXIT_T = dtime(15, 15)                               # RIT.EXIT_T
CLOSE_T = dtime(15, 30)
UNDERLYING = "NIFTY"
SPOT_QUOTE = "NIFTY 50"

LAB_FINGERPRINT = fingerprint(RIT.tf_bars, RIT.raw_signal, RIT.events, RIT.trade_day, RO.supertrend, ROE.simulate,
                              ROE.units, ROE.atm,
                              consts={"LAB_ID": LAB_ID, "SIG": SIG, "TF": TF, "STOP": STOP, "WARM": RIT.WARM[SIG],
                                      "ENTRY_LAST": RIT.ENTRY_LAST, "EXIT_T": RIT.EXIT_T,
                                      "SELL_MARGIN_RS": ROE.SELL_MARGIN_RS, "NAKED_MARGIN_PCT": ROE.NAKED_MARGIN_PCT,
                                      "MAX_UNITS": ROE.MAX_UNITS["NIFTY"]})


# ── pure decision functions (the parity test drives these against the study) ─────────────────────────────────────
def spot_arrays(rows: list, day: date, upto: int = ROE.NMIN) -> dict:
    """Kite 1-minute rows of NIFTY 50 -> the engine's spot dict (o/h/l/c over the 375 session minutes), minutes
    < upto only (the bars still forming are left out)."""
    out = {k: np.full(ROE.NMIN, np.nan) for k in "ohlc"}
    for r in rows or []:
        ts = r["date"] if not isinstance(r["date"], str) else datetime.fromisoformat(r["date"])
        if ts.date() != day:
            continue
        m = ts.hour * 60 + ts.minute - OPEN_M
        if 0 <= m < min(upto, ROE.NMIN):
            for k, col in (("o", "open"), ("h", "high"), ("l", "low"), ("c", "close")):
                out[k][m] = float(r.get(col) or np.nan)
    return out


def flip_at(prev_spot: Optional[dict], spot: dict, n_done: int) -> int:
    """Direction of the Supertrend flip on today's 30-minute bar n_done - 1 (just completed): +1 / -1, or 0 when that
    bar is no event. Uses only bars <= that bar (the study's indicator and state are causal), so it equals
    regular_intraday_tf.events at minute n_done x 30."""
    if n_done < 1:
        return 0
    t = [a[:n_done] for a in RIT.tf_bars(spot, TF)]
    if prev_spot is not None:
        p = RIT.tf_bars(prev_spot, TF)
        o, h, l, c = (np.concatenate([a, b]) for a, b in zip(p, t))
        off = len(p[0])
    else:
        (o, h, l, c), off = t, 0
    if len(c) - off < n_done or np.isnan(c[off:]).all():
        return 0
    r = RIT.raw_signal(SIG, o, h, l, c, off)
    st = np.zeros(len(c))
    for i in range(len(c)):
        st[i] = r[i] if r[i] != 0 else (st[i - 1] if i else 0.0)
    i = off + n_done - 1
    if i < max(off, 1) or i < RIT.WARM[SIG] or c[i] != c[i]:
        return 0
    return int(st[i]) if st[i] != 0 and st[i] != st[i - 1] else 0


def sell_qty(spot: float, lot: int) -> int:
    """regular_opt_engine.units "sell" for one short leg with Kite's lot size."""
    per_lot = ROE.NAKED_MARGIN_PCT * float(spot) * int(lot)
    lots = max(1, int(ROE.SELL_MARGIN_RS // per_lot))
    return min(lots * int(lot), (ROE.MAX_UNITS["NIFTY"] // int(lot)) * int(lot))


def nifty_minutes(day: date, upto: int = ROE.NMIN) -> dict:
    from kite_client import kite_client
    rows = kite_client.historical_data(CS.NIFTY_50_TOKEN, datetime.combine(day, dtime(9, 15)),
                                       datetime.combine(day, CLOSE_T), "minute") or []
    return spot_arrays(rows, day, upto)


PREV_MIN_BARS = 200                         # the lab's valid-session rule (>= 200 one-minute bars)


def prev_session(day: date) -> date:
    d = day - timedelta(days=1)
    while not is_trading_day(d):
        d -= timedelta(days=1)
    return d


class SupertrendSellAgent(ValidatedAgent):
    name = "opt_st30_sell"
    product = "NRML"
    SETTING = "st30_sell"                    # settings.validated_st30_sell_enabled / _dd_kill
    COST_KIND = None
    POWERED_MIN_TRADES = 100                 # counted in trade days
    LAB_ID = LAB_ID
    VERSION = f"{LAB_ID}/v1"
    LAB_FINGERPRINT = LAB_FINGERPRINT
    TAG = "VAL-ST30"
    WHY_NOT = "passed the screen, FINAL and the same-bet rule on real 1-minute prices but DSR 0 at the lab's N and a " \
              "weak first half; paper measurement only"
    LAB_EXPECTATION = {
        "ALL": {"trade_days": 351, "net": 223000, "pf": 1.22},
        "FINAL": {"net": 84000, "pf": 1.26},
        "discovery_halves": [7000, 132000], "bad_years": {"2022": -100000, "2025": -17000},
        "corr_with": {"opt_straddle_cost": 0.01, "opt_straddle_re": 0.02},
        "dsr": 0.0, "proven": False,
        "study": "stratlab/regular_intraday_tf.py SELL_ST_30, stratlab/REGULAR_OPTIONS.md section 5",
        "data": "Hugging Face thetrademarkk/india-index-options-1m, 2021-05..2026-07 (CC-BY-NC, research only)",
        "live_only_guards": ["the 30-minute bar is read from Kite's 1-minute history 20 s after it completes",
                             "entry at the bid (lab: the next minute's open less max(0.05, 1 %))",
                             "stop checked once a minute; filled at the current ask (lab: max(level, bar open))",
                             "a leg left open by a restart is bought back at the next chance (missed_exit)"],
    }
    NEXT_JOBS = {"decide": "every 30 min at :45:20 / :15:20 from 09:45 to 14:45, retried at :46 / :16 when not decided "
                           "(exit-only at a 15:15 flip: none)",
                 "stops": "every minute while a leg is open", "exit": "15:15:00",
                 "settle": "after 15:30 only if an expired leg is still open"}

    def __init__(self) -> None:
        super().__init__()
        self._prev: dict[str, dict] = {}     # previous session's minutes, keyed by today's date

    def daily_loss_limit(self) -> float:
        return 0.0                           # the drawdown kill is its limit

    def _ledger_extra(self, pos: ValidatedPosition, exit_px: float) -> dict:
        return {"opt": pos.meta.get("opt"), "strike": pos.meta.get("strike"), "expiry": pos.meta.get("expiry"),
                "stop_px": pos.meta.get("stop_px"), "spot": pos.meta.get("spot"), "flip": pos.meta.get("flip")}

    def _prev_spot(self, today: date) -> Optional[dict]:
        """The previous session's NIFTY minutes (the indicator's warm-up), cached for the day only once they are
        complete enough (PREV_MIN_BARS closes): a failed / empty Kite response is never cached (its NaN would seed
        the recursive ATR and silence every later flip of the day), so the next decision fetches again."""
        k = today.isoformat()
        if k not in self._prev:
            got = nifty_minutes(prev_session(today))
            if int(np.isfinite(np.asarray(got["c"], float)).sum()) < PREV_MIN_BARS:
                return None
            self._prev = {k: got}
        return self._prev[k]

    def _buy_back(self, pos: ValidatedPosition, quote: dict, note: str, kind: str = "normal") -> Optional[float]:
        if not self._still_open(pos):
            return None
        x = quote or {}
        if not (float(x.get("ask") or 0) > 0 or float(x.get("ltp") or 0) > 0):
            self._skip(pos.symbol, "no_data:exit_quote", stage="exit")
            return None
        try:
            _oid, fill = paper_marketable(pos.symbol, "NFO", "BUY", pos.qty, "NRML", x, f"{self.TAG}-X")
        except Exception as exc:
            self._error(f"exit {pos.symbol}", exc)
            return None
        return self._close(pos, fill, note, kind=kind)

    async def _quotes(self, syms: list[str]) -> dict:
        return await asyncio.to_thread(VD.quotes, [f"NFO:{s}" for s in syms]) or {}

    # ── the 30-minute decision ──
    @serialized
    async def decide(self, late: bool = False) -> dict:
        now = self._now()
        today, t = now.date(), now.time().replace(tzinfo=None)
        out = {"day": today.isoformat(), "flip": 0, "closed": [], "opened": [], "reason": ""}
        if not is_trading_day(today) or t < dtime(9, 45) or t >= EXIT_T:
            return out
        n_done = (now.hour * 60 + now.minute - OPEN_M) // TF
        late = late or (now.hour * 60 + now.minute - OPEN_M) % TF != 0      # the :16 / :46 retry
        stage = f"bar{n_done}"
        if self.done_today(stage):
            out["reason"] = "already_decided"
            return out
        m = n_done * TF                                       # the event's minute (engine index)
        try:
            spot = await asyncio.to_thread(nifty_minutes, today, m)
            prev = await asyncio.to_thread(self._prev_spot, today)
        except Exception as exc:
            self._error("index minutes", exc)
            out["reason"] = "no_data:index_minutes"
            return out
        if prev is None:                                      # warm-up unavailable: not decided, retried later
            self._skip("*", "no_data:prev_session")
            out["reason"] = "no_data:prev_session"
            return out
        if np.isnan(spot["c"][max(0, m - TF):m]).all():
            self._skip("*", "no_data:index_minutes")
            out["reason"] = "no_data:index_minutes"
            return out
        flip = flip_at(prev, spot, n_done)
        self.mark_done(stage)
        out["flip"] = flip
        if not flip:
            self._log("entry", "*", "info", f"no flip on the {OPEN_M // 60 + (OPEN_M % 60 + m) // 60:02d}:"
                                            f"{(OPEN_M + m) % 60:02d} bar")
            return out
        if late:
            self._deviation("late_entry", "*", f"decision at {t.strftime('%H:%M:%S')}")
        # the event exits the open leg first (the engine's exit = the next event's minute)
        legs = self.positions()
        if legs:
            q = await self._quotes([p.symbol for p in legs])
            for p in legs:
                note = f"Supertrend flip {'up' if flip > 0 else 'down'}"
                if self._buy_back(p, q.get(p.symbol) or {}, note) is not None:
                    out["closed"].append(p.symbol)
                elif self._still_open(p):
                    # no quote / order failed: this bar is already decided, so the stops job retries the exit
                    # every minute until it fills (never left to the next flip or 15:15)
                    p.meta["flip_exit"] = note
                    self._deviation("flip_exit_pending", p.symbol, "buy-back failed at the flip: retried every minute")
                    self._save_book()
        if (OPEN_M + m) > ENTRY_LAST_T.hour * 60 + ENTRY_LAST_T.minute:
            out["reason"] = "after_14_45"
            return out
        block = self.entry_block_reason()
        if block:
            self._skip("*", block)
            out["reason"] = block
            return out
        if self.positions():
            self._skip("*", "position_open")
            out["reason"] = "position_open"
            return out
        reason = await self._sell(today, flip, m, out)
        if reason:
            self._skip("*", reason)
            out["reason"] = reason
        return out

    async def _sell(self, today: date, flip: int, m: int, out: dict) -> str:
        q = await asyncio.to_thread(VD.quotes, [f"NSE:{SPOT_QUOTE}"])
        spot = float((q.get(SPOT_QUOTE) or {}).get("ltp") or 0)
        if spot <= 0:
            return "no_data:spot"
        import options_resolver as ORS
        listed = ORS.listed_expiries(UNDERLYING, today, skip_today=False)
        if not listed:
            return "no_contract"
        expiry = listed[0]
        k = CS.atm_strike(spot)
        opt = "PE" if flip > 0 else "CE"
        c = ORS.resolve_exact(UNDERLYING, expiry, k, opt)
        if c is None:
            return "no_contract"
        lot = int(c.lot_size or 0) or ROE.lot_size("NIFTY", today)
        qty = self.alloc_lots(sell_qty(spot, lot) // lot) * lot
        if qty <= 0:
            return "allocator_zero"
        lq = await self._quotes([c.tradingsymbol])
        x = lq.get(c.tradingsymbol) or {}
        if not (float(x.get("bid") or 0) > 0 and float(x.get("ask") or 0) > 0):
            return "no_data:leg_quote"
        from sebi_compliance import sebi_compliance
        ok, _algo, reason = sebi_compliance.pre_order_check(
            strategy=self.name, symbol=c.tradingsymbol, exchange="NFO", transaction_type="SELL", quantity=qty,
            order_type="LIMIT", price_at_signal=float(x["bid"]), signal_source=self.LAB_ID, regime="n/a")
        if not ok:
            return f"sebi: {reason}"
        ref = float(x.get("ltp") or 0) or (float(x["bid"]) + float(x["ask"])) / 2.0
        try:
            oid, fill = paper_marketable(c.tradingsymbol, "NFO", "SELL", qty, "NRML", x, f"{self.TAG}-S")
        except Exception as exc:
            self._error(f"entry {c.tradingsymbol}", exc)
            return "order_failed"
        sebi_compliance.record_order_id(self.name, c.tradingsymbol, oid)
        t = dtime((OPEN_M + m) // 60, (OPEN_M + m) % 60)
        pt = PlannedTrade(symbol=c.tradingsymbol, side=-1, qty=qty, entry_ref=round(ref, 4),
                          entry_t=t.strftime("%H:%M"), exit_t=EXIT_T.strftime("%H:%M"), key=k)
        pos = self._open(pt, "NRML", "NFO", fill, oid, overnight=True,
                         meta={"opt": opt, "strike": k, "expiry": expiry.isoformat(), "spot": spot, "flip": flip,
                               "day": today.isoformat(), "stop_px": CS.stop_level(ref, STOP),
                               "stop_from": OPEN_M + m})
        out["opened"] = [pos.symbol]
        logger.info("[{}] Supertrend flip {}: sold {} x{} @ {:.2f} stop {} (spot {:.2f})", self.name,
                    "up" if flip > 0 else "down", pos.symbol, qty, pos.entry_px, pos.meta["stop_px"], spot)
        return ""

    # ── the 30 % stop (every minute) ──
    @serialized
    async def check_stops(self) -> list[str]:
        now = self._now()
        today, t = now.date(), now.time().replace(tzinfo=None)
        legs = [p for p in self.positions() if p.meta.get("day") == today.isoformat()]
        if not legs or t >= EXIT_T:
            return []
        now_m = now.hour * 60 + now.minute
        end = EXIT_T.hour * 60 + EXIT_T.minute
        q = await self._quotes([p.symbol for p in legs])
        hit = []
        for p in legs:
            if p.meta.get("flip_exit"):              # a flip exit that failed earlier: retry it first
                if self._buy_back(p, q.get(p.symbol) or {}, f"{p.meta['flip_exit']} (retried)") is not None:
                    hit.append(p.symbol)
                continue
            try:
                bars = await asyncio.to_thread(CS.leg_bars, p.symbol, today, EXIT_T)
            except Exception as exc:
                self._error(f"bars {p.symbol}", exc)
                bars = []
            x = q.get(p.symbol) or {}
            m = CS.stop_trigger(bars, float(p.meta["stop_px"]),
                                max(float(x.get("ltp") or 0), float(x.get("ask") or 0)),
                                int(p.meta["stop_from"]), end)
            if m is None:
                continue
            if m >= 0 and now_m - m > 1:
                self._deviation("stop_fill_lag", p.symbol, f"{now_m - m} min after the triggering bar")
            if self._buy_back(p, x, f"stop {STOP:.0%} @ level {float(p.meta['stop_px']):.2f}") is not None:
                hit.append(p.symbol)
        return hit

    # ── 15:15 exit; legs left from an earlier session ──
    @serialized
    async def exit_due(self) -> list[str]:
        now = self._now()
        today, t = now.date(), now.time().replace(tzinfo=None)
        out = list(await self._settle(now))
        stale = [p for p in self.positions() if p.meta.get("day", "") < today.isoformat()
                 and p.meta.get("expiry", "") >= today.isoformat()]
        due = [p for p in self.positions() if p.meta.get("day") == today.isoformat()] if t >= EXIT_T else []
        if not (stale or due) or t >= CLOSE_T or t < dtime(9, 15):
            return out
        q = await self._quotes([p.symbol for p in stale + due])
        for p in stale:
            self._deviation("missed_exit", p.symbol, "left open by an earlier session")
            if self._buy_back(p, q.get(p.symbol) or {}, "missed exit: bought back", kind="missed_exit") is not None:
                out.append(p.symbol)
        for p in due:
            if self._buy_back(p, q.get(p.symbol) or {}, "15:15 exit") is not None:
                out.append(p.symbol)
        return out

    async def _settle(self, now: datetime) -> list[str]:
        today, t = now.date(), now.time().replace(tzinfo=None)
        due = [p for p in self.positions() if p.meta.get("expiry", "9999") < today.isoformat()
               or (p.meta.get("expiry") == today.isoformat() and t >= CLOSE_T)]
        out = []
        from kite_client import kite_client
        for p in due:
            day = date.fromisoformat(p.meta["expiry"])
            try:
                s = await asyncio.to_thread(CS.nifty_settle_close, day)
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

    @serialized
    async def settle_due(self, now: Optional[datetime] = None) -> list[str]:
        return await self._settle(now or self._now())

    async def mark(self) -> dict:
        return {}

    # ── restart catch-up ──
    async def catch_up(self, now: Optional[datetime] = None) -> dict:
        now = now or self._now()
        self.auto_start(now.date())
        t = now.time().replace(tzinfo=None)
        out = {"exit": await self.exit_due()}
        if is_trading_day(now.date()) and dtime(9, 45) <= t < EXIT_T:
            out["stops"] = await self.check_stops()
            n_done = (now.hour * 60 + now.minute - OPEN_M) // TF
            if (now.hour * 60 + now.minute - OPEN_M) % TF <= 2:        # still inside the decision minute(s)
                out["decide"] = await self.decide(late=True)
            elif n_done >= 1:
                self._log("entry", "*", "info", "restart between bars: the next 30-minute bar decides")
        return out

    def live_readiness(self) -> dict:
        rows = self.ledger_rows()
        days = sorted({str(r.get("t", ""))[:10] for r in rows})
        return {"candidate": True, "proven": False, "days_traded": len(days), "target_days": self.POWERED_MIN_TRADES,
                "why_not": self.WHY_NOT}

    def get_status(self) -> dict:
        st = super().get_status()
        st.update({"signal": f"Supertrend(10, 3) on {TF}-minute NIFTY bars", "stop": STOP,
                   "next_jobs": dict(self.NEXT_JOBS)})
        return st
