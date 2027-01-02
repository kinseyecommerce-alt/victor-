"""
agents/holding_next50gold.py - holds 70 % NIFTY Next 50 fund and 30 % gold fund, brought back to 70 / 30 once a month (rule NEXT50_GOLD of
stratlab/next50_gold.py, stratlab/NEXT50_GOLD.md) as a PAPER agent, key `next50_gold`. Owner, 2 Jan 2027: yes to building it, switched off.

A long-term holding to compare the trading strategies with, NOT a proven edge: funds and weights were chosen after seeing their 15 years.

  first    the first session after it is switched on: Rs 1 crore x scale, 70 / 30
  monthly  on the first session of a month (10:00:05): the fund above its weight is sold down, the other one bought with it
  orders   at most Rs 9 lakh each (the app refuses more than Rs 10 lakh an order); a purchase at the ask, a sale at the bid
  waits    no offer or bid in either fund, or more than 0.5 % between them: 10:20, 11:00, then the next session. What is left of a
           month's orders is kept in the paper book, so a restart or a pause goes on where it stopped
  ends     never by itself. VALIDATED_NEXT50_GOLD_SELL=true sells everything at the next job and buys nothing
  splits   a price that jumps to a whole fraction (1/2, 1/10, 1/100 ...) of the last session's: that many times the units at that part of the
           buying price. Any other jump beyond a third: nothing is traded until a person has looked (`price_jump`)
Switched off while it holds something: the holding stays as it is and is not rebalanced.
"""
from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import date, datetime, time as dtime
from typing import Optional

from loguru import logger

import validated_data as VD
from agents.validated_base import PlannedTrade, ValidatedAgent, ValidatedPosition, fingerprint, paper_fill_at, paper_marketable, serialized
from config import settings
from ist_clock import is_trading_day, now_ist  # noqa: F401  (ValidatedAgent._now reads the clock from the agent's module)
from stratlab import next50_gold as N50

FUNDS, MONEY = tuple(N50.WEIGHTS), N50.MONEY
MAX_ORDER, MAX_SPREAD = 900_000.0, 0.005
START_T, END_T = dtime(10, 0), dtime(15, 15)
LAB_FINGERPRINT = fingerprint(N50.orders, consts={"WEIGHTS": N50.WEIGHTS, "MONEY": MONEY})


class Next50GoldAgent(ValidatedAgent):
    name = "next50_gold"
    product = "CNC"
    SETTING = "next50_gold"                  # settings.validated_next50_gold_enabled / _sell / _dd_kill
    COST_KIND = "etf_cnc"
    LAB_ID = "NEXT50_GOLD"
    VERSION = "NEXT50_GOLD/v1"
    LAB_FINGERPRINT = LAB_FINGERPRINT
    LAB_EXPECTATION = {"ALL": {"years": "2012-2026", "a_year_pct": 14.8, "nifty_a_year_pct": 12.8, "worst_fall_pct": -24.9,
                               "nifty_worst_fall_pct": -36.3, "t_of_the_lead": 0.51, "losing_years": ["2018"]},
                       "screen": False, "dsr": 0.0, "proven": False, "money_rs": MONEY,
                       "study": "stratlab/next50_gold.py, stratlab/NEXT50_GOLD.md (weights chosen after seeing the data)",
                       "live_only_guards": ["orders of at most Rs 9 lakh at the touch at 10:00 (history: closing prices, 0.05 % a side)",
                                            "nothing is traded while the gap between bid and ask is above 0.5 %"]}
    NEXT_JOBS = {"first purchase": "10:00:05 on the first session after it is switched on", "rebalance": "10:00:05, first session of the month",
                 "stops": "none", "exit": "only by VALIDATED_NEXT50_GOLD_SELL"}

    def daily_loss_limit(self) -> float:
        return 0.0

    def _held(self) -> dict:
        out = dict.fromkeys(FUNDS, 0)
        for p in self.positions():
            out[p.symbol] += p.qty
        return out

    def import_book(self, d: dict, closed: set, stale: bool) -> None:
        super().import_book(d, closed, stale)
        from performance import performance
        for p in self.positions():                                   # a part sold right before a crash: in the ledger, not in the book
            for k in range(int(p.meta.get("parts") or 0) + 1, 100):
                if f"{p.oid}-{k}" not in closed or f"{p.oid}-{k}" in self._positions:
                    break
                t = next(t for t in performance.trades if t.get("oid") == f"{p.oid}-{k}")
                n = min(int(t["qty"]), p.qty)
                paper_fill_at(p.symbol, p.exchange, "SELL", n, p.product, float(t["exit"]), "VAL-RECON", "RECONCILE")
                p.qty, p.meta["parts"] = p.qty - n, k
                left = (self.flags.get("plan") or {}).get("left") or {}
                left[p.symbol] = min(0, left.get(p.symbol, 0) + n)
                logger.warning("[{}] {}: {} units were already sold, taken out after the restart", self.name, p.symbol, n)

    # ── splits ──
    def _splits(self, q: dict, today: date) -> bool:
        """-> False when a price cannot be trusted. Compares with the last session this agent saw."""
        last = self.flags.get("last_px") or {}
        recent = last.get("day") and (today - date.fromisoformat(last["day"])).days <= 10
        for s in FUNDS:
            was, now = float(last.get(s) or 0), float(q[s]["ltp"])
            if not recent or was <= 0 or last["day"] == today.isoformat() or 0.75 < now / was < 1.33:
                continue
            f = round(was / now)
            if f < 2 or abs(was / now / f - 1) > 0.05:
                self._skip(s, f"price_jump: {was:.2f} -> {now:.2f}")
                return False
            plan = self.flags.get("plan") or {}
            if s in (plan.get("left") or {}):
                plan["left"][s] *= f
            lots = [p for p in self.positions() if p.symbol == s]
            if lots:
                units = sum(p.qty for p in lots)
                paper_fill_at(s, "NSE", "BUY", units * (f - 1), "CNC", 0.0, "VAL-N50-CA", "CORPORATE_ACTION")
                for p in lots:
                    p.qty, p.entry_px, p.entry_ref = p.qty * f, round(p.entry_px / f, 4), round(p.entry_ref / f, 4)
                self._deviation("corporate_action_adjusted", s, f"1 unit became {f}: {units} -> {units * f}")
        self.flags["last_px"] = {"day": today.isoformat(), **{s: float(q[s]["ltp"]) for s in FUNDS}}
        self._save_book(force=True)
        return True

    # ── orders ──
    def _order(self, s: str, side: str, qty: int, x: dict) -> Optional[tuple]:
        from sebi_compliance import sebi_compliance
        px = float(x["ask"] if side == "BUY" else x["bid"])
        ok, _algo, why = sebi_compliance.pre_order_check(
            strategy=self.name, symbol=s, exchange="NSE", transaction_type=side, quantity=qty, order_type="LIMIT", price_at_signal=px,
            signal_source=f"validated:{self.LAB_ID}", regime="n/a")
        if not ok:
            self._skip(s, f"sebi: {why}")
            return None
        try:
            oid, fill = paper_marketable(s, "NSE", side, qty, "CNC", x, "VAL-N50-IN" if side == "BUY" else "VAL-N50-OUT")
        except Exception as exc:
            self._error(f"{side} {s}", exc)
            return None
        sebi_compliance.record_order_id(self.name, s, oid)
        return oid, fill

    def _sold(self, s: str, qty: int, fill: float, note: str) -> None:
        """Books a sale, the oldest purchase first. A part of a purchase gets an order id of its own: the ledger closes whole ids."""
        for p in sorted((p for p in self.positions() if p.symbol == s), key=lambda p: p.opened):
            if qty <= 0:
                return
            n = min(qty, p.qty)
            qty -= n
            if n < p.qty:
                k = int(p.meta.get("parts") or 0) + 1
                part = replace(p, oid=f"{p.oid}-{k}", qty=n, meta={**p.meta, "part_of": p.oid})
                p.qty, p.meta["parts"] = p.qty - n, k
                self._positions[part.oid] = part
                p = part
            self._close(p, fill, note)

    def _trade(self, s: str, x: dict, left: dict, note: str) -> bool:
        """What is left to do in one fund, in orders of at most MAX_ORDER. -> True when nothing is left."""
        while left[s]:
            side = "BUY" if left[s] > 0 else "SELL"
            px = float(x["ask"] if side == "BUY" else x["bid"])
            qty = min(abs(left[s]), int(MAX_ORDER / px))
            got = self._order(s, side, qty, x) if qty > 0 else None
            if not got:
                return False
            oid, fill = got
            left[s] += -qty if side == "BUY" else qty                 # before the booking, which saves the book
            if side == "BUY":
                self._open(PlannedTrade(symbol=s, side=1, qty=qty, entry_ref=px, entry_t="10:00", exit_t="", key=0.0), "CNC", "NSE", fill, oid,
                           overnight=True, meta={"why": note})
            else:
                self._sold(s, qty, fill, note)
            self._save_book(force=True)
        return True

    @serialized
    async def rebalance(self) -> dict:
        now = self._now()
        today, t = now.date(), now.time().replace(tzinfo=None)
        out = {"day": today.isoformat(), "done": False, "reason": ""}

        def stop(reason: str, log: bool = True) -> dict:
            out["reason"] = reason
            if log:
                self._skip("*", reason)
            return out

        if not self.enabled_by_setting():
            return stop("kill_switch", log=False)
        if not is_trading_day(today) or not START_T <= t < END_T:
            return stop("outside_hours", log=False)
        if settings.trading_mode != "PAPER":
            return stop("live_mode_refused")
        sell = bool(self._setting("sell", False))
        q = await asyncio.to_thread(VD.quotes, [f"NSE:{s}" for s in FUNDS]) or {}
        if any(float((q.get(s) or {}).get(k) or 0) <= 0 for s in FUNDS for k in ("ltp", "bid", "ask")):
            return stop("no_data:quotes")
        if not self._splits(q, today):
            return stop("price_jump", log=False)
        held, month, plan = self._held(), today.isoformat()[:7], self.flags.get("plan") or {}
        kind = "sell" if sell else month
        if sell and not any(held.values()) or plan.get("for") == kind and not any(plan["left"].values()) and not (sell and any(held.values())):
            out["done"] = True
            return stop("nothing_to_do", log=False)
        for s in FUNDS:
            b, a = float(q[s]["bid"]), float(q[s]["ask"])
            if not 0 <= a / b - 1 <= MAX_SPREAD:
                return stop(f"spread: {s} {b:.2f} / {a:.2f}")
        block = self.entry_block_reason()
        if block and not (sell and block in ("drawdown_kill", "disabled", "daily_loss_stop")):
            return stop(block)
        if sell:
            plan = {"for": "sell", "left": {s: -n for s, n in held.items()}}
        elif plan.get("for") != month:
            # a first purchase that was cut short goes on: what is held is no measure of its money yet
            if not (any(held.values()) and plan.get("first") and any(plan["left"].values())):
                px = {s: float(q[s]["ltp"]) for s in FUNDS}
                plan = {"left": N50.orders(held, px, MONEY * self._scale() * self.alloc_scale()), "first": not any(held.values())}
            plan["for"] = month
        self.flags["plan"] = plan
        note = "sold on request" if sell else "first purchase" if plan.get("first") else f"monthly rebalance {month}"
        ok = all([self._trade(s, q[s], plan["left"], note) for s in sorted(FUNDS, key=lambda s: plan["left"][s])])      # the sale first
        self._save_book(force=True)
        out.update(done=ok, held=self._held())
        logger.info("[{}] {}: {} {}", self.name, note, "done," if ok else "NOT finished, goes on at the next job,",
                    ", ".join(f"{s} {n}" for s, n in out["held"].items()))
        return out

    @serialized
    async def catch_up(self, now: Optional[datetime] = None) -> dict:
        self.auto_start((now or self._now()).date())
        return {}                                                    # the three jobs of each session are enough for a holding

    def live_readiness(self) -> dict:
        return {"candidate": True, "proven": False, "trades": len(self.ledger_rows()), "target_trades": self.POWERED_MIN_TRADES,
                "why_not": "a long-term holding for comparison: its lead over NIFTY may be luck (t 0.5), and it fell 25 % in 2020"}

    def get_status(self) -> dict:
        st = super().get_status()
        st.update({"weights": dict(N50.WEIGHTS), "held_units": self._held(), "plan": self.flags.get("plan"), "stop": None,
                   "next_jobs": dict(self.NEXT_JOBS)})
        return st
