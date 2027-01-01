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


def stop_level(entry_ref: float, stop: float = STOP) -> float:
    return round(float(entry_ref) * (1.0 + float(stop)), 4)


def stop_trigger(bars: list[tuple[int, float, float]], level: float, quote_px: float = 0.0,
                 start: int = S.ENTRY, end: int = S.EXIT) -> Optional[int]:
    """The minute of the first bar (bars: (minute of day, open, high), minutes >= start (09:20) and < end (15:15))
    whose high or open reached `level`, or -1 when only the live quote did, else None. The lab's sim_leg (and
    regular_opt_engine.simulate) stop on the same bar."""
    for m, o, h in sorted(bars):
        if m < start or m >= end:
            continue
        if max(float(h), float(o)) >= level:
            return int(m)
    if quote_px and float(quote_px) >= level:
        return -1
    return None


def stop_events(legs: list[dict], end: int, now_m: int, sl_to_cost: bool) -> list[tuple[int, int, float]]:
    """One stop check over the open legs of a straddle -> [(leg index, trigger minute or -1 (quote only), level)].

    legs: dicts {bars, level, start, ref, quote, quote_ltp, cost}; quote = max(LTP, ask) for a normal level, the LTP
    alone once the level is the cost level; bars as stop_trigger's, start = the first bar the level applies
    to, ref = the entry price (the cost level), cost = the level is already the cost level. Every leg is checked at its
    current level; with sl_to_cost only the EARLIEST trigger (and any leg stopped on that same bar) stops at the old
    level, and every surviving leg's level becomes its entry price from the next bar on (legs are updated in place),
    then is checked again - regular_opt_engine.simulate's order (a bar's stops first, then the move). A quote-only
    trigger counts as minute now_m."""
    def q(lg):        # a cost level sits at the entry LTP: the ask (half a spread above) would trigger it at once
        if now_m < lg["start"]:
            return 0.0    # the level applies from `start` on (a cost move from a quote-only stop: the next minute)
        return lg.get("quote_ltp", 0.0) if lg.get("cost") else lg.get("quote", 0.0)

    trig = [stop_trigger(lg["bars"], lg["level"], q(lg), lg["start"], end) for lg in legs]
    eff = [None if t is None else (now_m if t < 0 else t) for t in trig]
    hits = [i for i, e in enumerate(eff) if e is not None]
    if not hits:
        return []
    if not sl_to_cost:
        return [(i, trig[i], legs[i]["level"]) for i in hits]
    first = min(eff[i] for i in hits)
    out = [(i, trig[i], legs[i]["level"]) for i in hits if eff[i] == first]
    done = {i for i, _, _ in out}
    for i, lg in enumerate(legs):
        if i in done or lg.get("cost"):
            continue
        lg.update(level=round(float(lg["ref"]), 4), start=first + 1, cost=True)
        t = stop_trigger(lg["bars"], lg["level"], q(lg), lg["start"], end)
        if t is not None:
            out.append((i, t, lg["level"]))
    return out


def comb_trigger(closes: list[list[tuple[int, float]]], refs: list[float], x: float, start: int, end: int,
                 quote_sum: float = 0.0) -> Optional[int]:
    """Combined stop of a short straddle (regular_opt_engine.simulate comb_stop): the first completed bar minute m
    (start <= m < end) at whose close the legs' summed price (each leg's last close, the entry price before its first
    bar) is >= (1 + x) x the summed entry prices -> m; -1 when only the live LTP sum is; else None. The engine then
    closes every leg at the next bar's open."""
    level = (1.0 + float(x)) * sum(float(r) for r in refs)
    maps = [dict(cs) for cs in closes]
    last = [float(r) for r in refs]
    for m in sorted({m for mp in maps for m in mp if start <= m < end}):
        for i, mp in enumerate(maps):
            if float(mp.get(m) or 0) > 0:
                last[i] = float(mp[m])
        if sum(last) >= level:
            return int(m)
    if quote_sum and float(quote_sum) >= level:
        return -1
    return None


def leg_bars(symbol: str, day: date, end_t: dtime = EXIT_T, closes: bool = False,
             exchange: str = "NFO") -> list[tuple]:
    """Today's completed 1-minute bars of an option leg as (minute of day, open, high) (closes=True: (minute, close));
    [] if unavailable."""
    from kite_client import kite_client
    try:
        tok = int(kite_client.get_instrument_tokens([symbol], exchange).get(symbol) or 0)
    except Exception:
        tok = 0
    if not tok:
        return []
    now = now_ist()
    rows = kite_client.historical_data(tok, datetime.combine(day, ENTRY_T), datetime.combine(day, end_t),
                                       "minute") or []
    out = []
    for r in rows:
        ts = r["date"] if not isinstance(r["date"], str) else datetime.fromisoformat(r["date"])
        if ts.date() != day:
            continue
        m = ts.hour * 60 + ts.minute
        if now.date() == day and m >= now.hour * 60 + now.minute:
            continue                                  # the bar still forming
        out.append((m, float(r.get("close") or 0)) if closes else
                   (m, float(r.get("open") or 0), float(r.get("high") or 0)))
    return out


def nifty_settle_close(day: date, token: int = NIFTY_50_TOKEN) -> Optional[float]:
    """Mean of the index's (default NIFTY 50) 15:00-15:29 minute closes of `day` (the lab's expiry close), or None."""
    from kite_client import kite_client
    rows = kite_client.historical_data(token, datetime.combine(day, dtime(9, 15)),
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
    UNDERLYING = UNDERLYING                  # option name in the instrument master (candidate_sensex.py: SENSEX)
    EXCHANGE = "NFO"                         # the legs' exchange
    SPOT_EXCHANGE, SPOT_QUOTE = "NSE", SPOT_QUOTE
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
    STOP = STOP                              # per-leg stop as a fraction of the entry price
    EXIT_T = EXIT_T                          # every open leg bought back
    SL_TO_COST = False                       # after the first leg's stop, the other leg's stop moves to its entry
    REENTRY_T: Optional[dtime] = None        # a fresh ATM straddle at this time when BOTH legs stopped before it
    REENTRY_DEADLINE: Optional[dtime] = None
    NOT_DAY = "not_expiry_day"               # the info reason on a day this rule does not enter
    WHY_NOT = "DSR 0.01 at the lab's N (needs 0.95); paper measurement only"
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

    # ── the underlying (overridden for SENSEX) ──
    def _atm(self, spot: float) -> int:
        return atm_strike(spot)

    def _qty(self, spot: float, lot: int) -> int:
        return straddle_qty(spot, lot)

    def _default_lot(self, today: date) -> int:
        return S.lot_size(today)             # only when the instrument master has no lot size

    def _settle_close(self, day: date) -> Optional[float]:
        return nifty_settle_close(day)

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
        listed = ORS.listed_expiries(self.UNDERLYING, today, skip_today=False)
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
            self._log("entry", "*", "info", self.NOT_DAY)
            out["reason"] = self.NOT_DAY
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
        gid = f"{self.GID_PREFIX}-{today.strftime('%Y%m%d')}"
        reason = await self._sell_straddle(today, gid, self.ENTRY_T, late, out)
        if reason:
            return skip(reason)
        self.mark_done("entry")
        return out

    async def _sell_straddle(self, today: date, gid: str, entry_t: dtime, late: bool, out: dict) -> str:
        """Sell today's ATM CE + PE (both or nothing) as structure `gid`; '' on success, else the skip reason."""
        q = await asyncio.to_thread(VD.quotes, [f"{self.SPOT_EXCHANGE}:{self.SPOT_QUOTE}"])
        spot = float((q.get(self.SPOT_QUOTE) or {}).get("ltp") or 0)
        if spot <= 0:
            return "no_data:spot"
        k = self._atm(spot)
        picked = await self._pick_legs(today, k, spot)
        if isinstance(picked, str):
            return picked
        ce, pe = picked
        lot = int(ce.lot_size or 0) or self._default_lot(today)
        qty = self.alloc_lots(self._qty(spot, lot) // lot) * lot
        if qty <= 0:
            return "allocator_zero"
        lq = await asyncio.to_thread(VD.quotes, [f"{self.EXCHANGE}:{c.tradingsymbol}" for c in (ce, pe)])
        for c in (ce, pe):
            x = (lq or {}).get(c.tradingsymbol) or {}
            if not (float(x.get("bid") or 0) > 0 and float(x.get("ask") or 0) > 0):
                return "no_data:leg_quote"
        from sebi_compliance import sebi_compliance
        for c in (ce, pe):
            ok, _algo, reason = sebi_compliance.pre_order_check(
                strategy=self.name, symbol=c.tradingsymbol, exchange=self.EXCHANGE, transaction_type="SELL", quantity=qty,
                order_type="LIMIT", price_at_signal=float(lq[c.tradingsymbol]["bid"]), signal_source=self.LAB_ID,
                regime="n/a")
            if not ok:
                return f"sebi: {reason}"
        entry_m = entry_t.hour * 60 + entry_t.minute
        self.structures[gid] = {"gid": gid, "spot": spot, "strike": k, "lot": lot, "qty": qty, "status": "opening",
                                "late": bool(late), "entry_m": entry_m, "stopped": {}}
        filled: list[ValidatedPosition] = []
        for opt, c in (("CE", ce), ("PE", pe)):
            x = lq[c.tradingsymbol]
            ref = float(x.get("ltp") or 0) or (float(x["bid"]) + float(x["ask"])) / 2.0
            try:
                oid, fill = paper_marketable(c.tradingsymbol, self.EXCHANGE, "SELL", qty, "NRML", x, f"{self.TAG}-S")
            except Exception as exc:
                self._error(f"entry {c.tradingsymbol}", exc)
                self._unwind(filled, lq, "partial_structure")
                self.structures[gid]["status"] = "failed"
                return "partial_structure" if filled else "order_failed"
            sebi_compliance.record_order_id(self.name, c.tradingsymbol, oid)
            pt = PlannedTrade(symbol=c.tradingsymbol, side=-1, qty=qty, entry_ref=round(ref, 4),
                              entry_t=entry_t.strftime("%H:%M"), exit_t=self.EXIT_T.strftime("%H:%M"),
                              key=int(round(float(c.strike))))
            filled.append(self._open(pt, "NRML", self.EXCHANGE, fill, oid, overnight=True, group=gid,
                                     meta={"opt": opt, "strike": int(round(float(c.strike))),
                                           "expiry": c.expiry.isoformat(), "spot": spot,
                                           "stop_px": stop_level(ref, self.STOP) if self.STOP is not None else None,
                                           "stop_from": entry_m}))
        self.structures[gid]["status"] = "open"
        out["opened"] = [p.symbol for p in filled]
        out["gid"] = gid
        logger.info("[{}] {} sold (ATM {}) x{} (spot {:.2f}): {}", self.name, gid, k, qty, spot,
                    ", ".join(f"{p.symbol} @ {p.entry_px:.2f} stop {p.meta.get('stop_px')}" for p in filled))
        return ""

    async def _pick_legs(self, today: date, k: int, spot: float = 0.0):
        """The two legs to sell: today's ATM CE + PE (strike k); a str = the skip reason."""
        import options_resolver as ORS
        ce = ORS.resolve_exact(self.UNDERLYING, today, k, "CE")
        pe = ORS.resolve_exact(self.UNDERLYING, today, k, "PE")
        return "no_contract" if ce is None or pe is None else (ce, pe)

    def _buy_back(self, pos: ValidatedPosition, quote: dict, note: str, kind: str = "normal") -> Optional[float]:
        if not self._still_open(pos):
            return None
        try:
            _oid, fill = paper_marketable(pos.symbol, self.EXCHANGE, "BUY" if pos.side == "SELL" else "SELL", pos.qty,
                                          "NRML", quote or {}, f"{self.TAG}-X")
        except Exception as exc:
            self._error(f"exit {pos.symbol}", exc)
            return None
        net = self._close(pos, fill, note, kind=kind)
        self._mark_closed(pos.group)
        return net

    def _mark_closed(self, gid: str) -> None:
        st = self.structures.get(gid)
        if st is not None and st.get("status") == "open" and not self._legs_of(gid):
            st["status"] = "closed"

    def _unwind(self, filled: list[ValidatedPosition], lq: dict, kind: str) -> None:
        if filled:
            logger.critical("[{}] {} — buying back {} filled leg(s)", self.name, kind, len(filled))
        for pos in filled:
            self._deviation(kind, pos.symbol, "unwound")
            self._buy_back(pos, lq.get(pos.symbol) or {}, f"{kind}: unwound", kind=kind)

    # ── per-leg stops (every minute from 09:21 until the exit) ──
    @serialized
    async def check_stops(self) -> list[str]:
        now = self._now()
        today, t = now.date(), now.time().replace(tzinfo=None)
        legs = [p for p in self.positions() if p.meta.get("expiry") == today.isoformat()]
        if not legs or t >= self.EXIT_T or t < self.ENTRY_DEADLINE:
            return []
        now_m = now.hour * 60 + now.minute
        end = self.EXIT_T.hour * 60 + self.EXIT_T.minute
        q = await asyncio.to_thread(VD.quotes, [f"{self.EXCHANGE}:{p.symbol}" for p in legs])
        bars: dict[str, list] = {}
        for p in legs:
            try:
                bars[p.symbol] = await asyncio.to_thread(leg_bars, p.symbol, today, self.EXIT_T, False, self.EXCHANGE)
            except Exception as exc:
                self._error(f"bars {p.symbol}", exc)
                bars[p.symbol] = []

        specs = []
        for p in legs:
            x = (q or {}).get(p.symbol) or {}
            specs.append({"bars": bars[p.symbol], "level": float(p.meta["stop_px"]),
                          "start": int(p.meta.get("stop_from") or S.ENTRY), "ref": float(p.entry_ref),
                          "quote": max(float(x.get("ltp") or 0), float(x.get("ask") or 0)),
                          "quote_ltp": float(x.get("ltp") or 0),
                          "cost": bool(p.meta.get("cost_stop"))})
        events = stop_events(specs, end, now_m, self.SL_TO_COST)
        hit: list[str] = []
        # legs whose level moved to cost in THIS check: their stops depend on the first stop having really filled
        moved = {i for i, sp in enumerate(specs) if sp["cost"] and not legs[i].meta.get("cost_stop")}
        for i, m, _level in events:
            if i not in moved and self._stop_leg(legs[i], q, m, now_m, today):
                hit.append(legs[i].symbol)
        if self.SL_TO_COST and hit:
            for i in sorted(moved):
                p = legs[i]
                if not self._still_open(p):
                    continue
                p.meta.update(stop_px=specs[i]["level"], stop_from=specs[i]["start"], cost_stop=True)
                self._log("exit", p.symbol, "info", f"stop moved to cost {specs[i]['level']:.2f}")
                for j, m, _level in events:
                    if j == i and self._stop_leg(p, q, m, now_m, today):
                        hit.append(p.symbol)
        return hit

    def _stop_leg(self, p: ValidatedPosition, q: dict, m: int, now_m: int, today: date) -> bool:
        x = (q or {}).get(p.symbol) or {}
        if not (float(x.get("ask") or 0) > 0 or float(x.get("ltp") or 0) > 0):
            self._skip(p.symbol, "no_data:stop_quote", stage="exit")
            return False
        if m >= 0:
            lag = now_m - m
            if lag > 1:
                self._deviation("stop_fill_lag", p.symbol, f"{lag} min after the triggering bar")
        level = float(p.meta["stop_px"])
        what = "stop at cost" if p.meta.get("cost_stop") else f"stop {self.STOP:.0%}"
        if self._buy_back(p, x, f"{what} @ level {level:.2f}") is None:
            return False
        st = self.structures.get(p.group)
        if st is not None:
            st.setdefault("stopped", {})[p.symbol] = now_m if m < 0 else m
        return True

    # ── re-entry: a fresh ATM straddle when BOTH legs of today's first straddle stopped before REENTRY_T ──
    @serialized
    async def reenter(self, late: bool = False) -> dict:
        now = self._now()
        today, t = now.date(), now.time().replace(tzinfo=None)
        out = {"day": today.isoformat(), "opened": [], "reason": ""}
        if self.REENTRY_T is None or not is_trading_day(today) or self.done_today("reentry"):
            return out
        if t < self.REENTRY_T:
            return out
        first = self.structures.get(f"{self.GID_PREFIX}-{today.strftime('%Y%m%d')}")
        if not first or first.get("status") not in ("open", "closed"):
            return out
        cut = self.REENTRY_T.hour * 60 + self.REENTRY_T.minute
        stopped = first.get("stopped") or {}
        self.mark_done("reentry")                    # decided once, at REENTRY_T
        if self._legs_of(first["gid"]):
            out["reason"] = "leg_still_open"         # not both legs stopped before REENTRY_T: no re-entry
            self._log("entry", "*", "info", out["reason"])
            return out
        if len(stopped) < 2 or max(stopped.values()) >= cut:
            out["reason"] = "not_both_stopped_before_" + self.REENTRY_T.strftime("%H%M")
            self._log("entry", "*", "info", out["reason"])
            return out
        if t >= self.REENTRY_DEADLINE:
            self._skip("*", "reentry_window_missed")
            out["reason"] = "reentry_window_missed"
            return out
        block = self.entry_block_reason()
        if block:
            self._skip("*", block)
            out["reason"] = block
            return out
        if late or t > (datetime.combine(today, self.REENTRY_T) + timedelta(seconds=45)).time():
            self._deviation("late_entry", "*", f"re-entry at {t.strftime('%H:%M:%S')}")
        reason = await self._sell_straddle(today, first["gid"] + "-R", self.REENTRY_T, late, out)
        if reason:
            self._skip("*", reason)
            out["reason"] = reason
        return out

    # ── 15:15 exit ──
    @serialized
    async def exit_due(self) -> list[str]:
        now = self._now()
        today, t = now.date(), now.time().replace(tzinfo=None)
        if t < self.EXIT_T:
            return []
        legs = [p for p in self.positions() if p.meta.get("expiry") == today.isoformat()]
        if not legs or t >= CLOSE_T:
            return await self.settle_due(now)
        q = await asyncio.to_thread(VD.quotes, [f"{self.EXCHANGE}:{p.symbol}" for p in legs])
        done = []
        for p in legs:
            x = (q or {}).get(p.symbol) or {}
            if not (float(x.get("ask") or 0) > 0 or float(x.get("ltp") or 0) > 0):
                self._skip(p.symbol, "no_data:exit_quote", stage="exit")
                continue
            if self._buy_back(p, x, f"{self.EXIT_T.strftime('%H:%M')} exit") is not None:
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
                s = await asyncio.to_thread(self._settle_close, day)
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
            kite_client.paper_fill_at(p.symbol, self.EXCHANGE, "BUY" if p.side == "SELL" else "SELL", p.qty, "NRML",
                                      intrinsic, tag=f"{self.TAG}-SET", fill_kind="SETTLEMENT")
            self._deviation("missed_exit", p.symbol, f"settled at intrinsic {intrinsic:.2f}")
            self._close(p, intrinsic, f"settled at intrinsic ({self.UNDERLYING} {s:.2f})", kind="missed_exit")
            self._mark_closed(p.group)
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
        if self.EXIT_T <= t < CLOSE_T:
            out["exit"] = await self.exit_due()
        elif t >= self.ENTRY_DEADLINE:
            out["stops"] = await self.check_stops()
            if self.REENTRY_T is not None and self.REENTRY_T <= t < self.REENTRY_DEADLINE:
                out["reentry"] = await self.reenter(late=True)
        return out

    # ── readiness / status ──
    def live_readiness(self) -> dict:
        rows = self.ledger_rows()
        days = sorted({str(r.get("t", ""))[:10] for r in rows})
        return {"candidate": True, "proven": False, "days_traded": len(days), "target_days": self.POWERED_MIN_TRADES,
                "why_not": self.WHY_NOT}

    NEXT_JOBS = {"entry": "09:20:00 on a NIFTY weekly expiry day", "stops": "every minute 09:21-15:14",
                 "exit": "15:15:00", "settle": "after 15:30 only if a leg is still open"}

    def get_status(self) -> dict:
        st = super().get_status()
        st.update({"structures": dict(list(self.structures.items())[-10:]), "stop": self.STOP,
                   "sl_to_cost": self.SL_TO_COST,
                   "reentry": self.REENTRY_T.strftime("%H:%M") if self.REENTRY_T else None,
                   "next_jobs": dict(self.NEXT_JOBS)})
        return st

    def export_book(self) -> dict:
        d = super().export_book()
        d["structures"] = dict(list(self.structures.items())[-20:])
        return d

    def import_book(self, d: dict, closed: set, stale: bool) -> None:
        super().import_book(d, closed, stale)
        self.structures.update((d or {}).get("structures") or {})


# ── regular expiry-day straddles from stratlab/regular_options.py (REGULAR_OPTIONS.md, 14 Dec 2026) ─────────────────
# Owner's request 17 Dec 2026 ("add new regular strategies"): of the 104 regular option variants tested on real
# 1-minute NIFTY option prices, these two passed the screen AND their FINAL look with the best results; DSR 0 at the
# lab's N, so NOT PROVEN — PAPER candidates. Both trade the same expiry day as opt_straddle_exp (same 09:20 ATM
# straddle, sizing Rs 5 L margin = straddle920.units_for = regular_opt_engine.units "sell"); only the stops differ.
from stratlab import regular_opt_engine as ROE        # noqa: E402
from stratlab import regular_options as RO            # noqa: E402

REG_FINGERPRINT = fingerprint(ROE.simulate, ROE.units, ROE.haircut, ROE.atm, RO.straddle, RO.s_strcost,
                              RO.s_strre1230, RO._merge,
                              consts={"SELL_MARGIN_RS": ROE.SELL_MARGIN_RS, "NAKED_MARGIN_PCT": ROE.NAKED_MARGIN_PCT,
                                      "MAX_UNITS": ROE.MAX_UNITS["NIFTY"], "STEP": ROE.STEP["NIFTY"]})


class CostStopStraddleAgent(ExpiryStraddleAgent):
    """STRCOST_SL50-exp: the 09:20 expiry-day ATM straddle, 50 % per-leg stop; after the FIRST leg stops, the other
    leg's stop moves to its entry price ("SL to cost", checked from the next bar); every open leg out at 15:15."""
    name = "opt_straddle_cost"
    SETTING = "straddle_cost"
    LAB_ID = "STRCOST_SL50-exp"
    VERSION = "STRCOST_SL50-exp/v1"
    LAB_FINGERPRINT = REG_FINGERPRINT
    TAG = "VAL-STC"
    GID_PREFIX = "STC"
    STOP = 0.50
    EXIT_T = dtime(15, 15)
    SL_TO_COST = True
    WHY_NOT = "passed the screen and FINAL on real 1-minute prices but DSR 0 at the lab's N; paper measurement only"
    NEXT_JOBS = {"entry": "09:20:00 on a NIFTY weekly expiry day", "stops": "every minute 09:21-15:14 (after the "
                 "first stop the other leg's stop = its entry price)", "exit": "15:15:00",
                 "settle": "after 15:30 only if a leg is still open"}
    LAB_EXPECTATION = {
        "ALL": {"n": 259, "net": 185067, "pf": 1.77, "win_rate": 0.591, "worst_day": -6006},
        "FINAL": {"n": 75, "net": 44558, "pf": 1.54},
        "dsr": 0.0, "proven": False,
        "study": "stratlab/regular_options.py STRCOST_SL50 (exp), stratlab/REGULAR_OPTIONS.md",
        "data": "Hugging Face thetrademarkk/india-index-options-1m, 2021-05..2026-07 (CC-BY-NC, research only)",
        "live_only_guards": ExpiryStraddleAgent.LAB_EXPECTATION["live_only_guards"]
                            + ["the cost stop is checked from the minute after the first stop (as the engine)"],
    }


class ReentryStraddleAgent(ExpiryStraddleAgent):
    """STRRE1230-exp: the 09:20 expiry-day ATM straddle, 25 % per-leg stop, out at 15:06; if BOTH legs stopped
    before 12:30, a fresh ATM straddle at 12:30 (25 % stops, out at 15:06)."""
    name = "opt_straddle_re"
    SETTING = "straddle_re"
    LAB_ID = "STRRE1230-exp"
    VERSION = "STRRE1230-exp/v1"
    LAB_FINGERPRINT = REG_FINGERPRINT
    TAG = "VAL-STR"
    GID_PREFIX = "STR"
    STOP = 0.25
    EXIT_T = dtime(15, 6)
    REENTRY_T = dtime(12, 30)
    REENTRY_DEADLINE = dtime(12, 32)
    WHY_NOT = "passed the screen and FINAL on real 1-minute prices but DSR 0 at the lab's N; paper measurement only"
    NEXT_JOBS = {"entry": "09:20:00 on a NIFTY weekly expiry day", "stops": "every minute 09:21-15:05",
                 "reentry": "12:30:20 when both legs stopped before 12:30", "exit": "15:06:00",
                 "settle": "after 15:30 only if a leg is still open"}
    LAB_EXPECTATION = {
        "ALL": {"n": 259, "net": 186616, "pf": 1.65, "win_rate": 0.587, "worst_day": -9923},
        "FINAL": {"n": 75, "net": 54462, "pf": 1.57},
        "dsr": 0.0, "proven": False,
        "study": "stratlab/regular_options.py STRRE1230 (exp), stratlab/REGULAR_OPTIONS.md",
        "data": "Hugging Face thetrademarkk/india-index-options-1m, 2021-05..2026-07 (CC-BY-NC, research only)",
        "live_only_guards": ExpiryStraddleAgent.LAB_EXPECTATION["live_only_guards"]
                            + ["the 12:30 re-entry is decided at 12:30:20, after that minute's stop check"],
    }


# ── second regular set (stratlab/regular_options2.py, REGULAR_OPTIONS.md section 4, 18 Dec 2026) ─────────────────────
# Owner's request 18 Dec 2026 ("create more like these regular strategies"): of 28 new variants, these two passed the
# screen, their FINAL look and the pre-registered "not the same bet" rule (daily-net correlation < 0.70 with both
# straddle agents above). DSR ~0 at the lab's N (176,028): NOT PROVEN — PAPER candidates, off by default.
from stratlab import regular_options2 as RO2          # noqa: E402

REG2_FINGERPRINT = fingerprint(ROE.simulate, ROE.units, ROE.haircut, ROE.atm, RO.straddle, RO2.s_strcombsl30,
                               RO2.s_str,
                               consts={"SELL_MARGIN_RS": ROE.SELL_MARGIN_RS,
                                       "NAKED_MARGIN_PCT": ROE.NAKED_MARGIN_PCT,
                                       "MAX_UNITS": ROE.MAX_UNITS["NIFTY"], "STEP": ROE.STEP["NIFTY"]})


class LateStraddleAgent(ExpiryStraddleAgent):
    """STR1430_SL40-exp: on a NIFTY expiry day sell the ATM straddle at 14:30, 40 % per-leg stop, every open leg
    bought back at 15:20."""
    name = "opt_straddle_late"
    SETTING = "straddle_late"
    LAB_ID = "STR1430_SL40-exp"
    VERSION = "STR1430_SL40-exp/v1"
    LAB_FINGERPRINT = REG2_FINGERPRINT
    TAG = "VAL-STL"
    GID_PREFIX = "STL"
    ENTRY_T = dtime(14, 30)
    ENTRY_DEADLINE = dtime(14, 31)
    STOP = 0.40
    EXIT_T = dtime(15, 20)
    WHY_NOT = "passed the screen, FINAL and the same-bet rule on real 1-minute prices but DSR ~0 at the lab's N; " \
              "paper measurement only"
    NEXT_JOBS = {"entry": "14:30:00 on a NIFTY weekly expiry day", "stops": "every minute 14:31-15:19",
                 "exit": "15:20:00", "settle": "after 15:30 only if a leg is still open"}
    LAB_EXPECTATION = {
        "ALL": {"n": 259, "net": 55513, "pf": 1.48, "worst_day": -2784},
        "FINAL": {"net": 26231, "pf": 1.95},
        "corr_with": {"opt_straddle_cost": -0.019, "opt_straddle_re": 0.023},
        "dsr": 0.0, "proven": False,
        "study": "stratlab/regular_options2.py STR1430_SL40-exp, stratlab/REGULAR_OPTIONS.md section 4",
        "data": "Hugging Face thetrademarkk/india-index-options-1m, 2021-05..2026-07 (CC-BY-NC, research only)",
        "live_only_guards": ["spot = NIFTY 50 quote at 14:30 (lab: the 14:29 bar close)",
                             "entry at the bid (lab: 14:30 bar open less max(0.05, 1 %))",
                             "stop checked once a minute; filled at the current ask (lab: max(level, bar open))",
                             "a leg left open past 15:30 settles at intrinsic (missed_exit)"],
    }


class CombStopStraddleAgent(ExpiryStraddleAgent):
    """STRCOMBSL30-exp: the 09:20 expiry-day ATM straddle with NO per-leg stop; every leg is bought back once the
    legs' summed price closes a minute at >= 1.3 x the summed entry prices (a combined loss of 30 % of the credit),
    else at 15:15."""
    name = "opt_straddle_comb"
    SETTING = "straddle_comb"
    LAB_ID = "STRCOMBSL30-exp"
    VERSION = "STRCOMBSL30-exp/v1"
    LAB_FINGERPRINT = REG2_FINGERPRINT
    TAG = "VAL-STM"
    GID_PREFIX = "STM"
    STOP = None
    COMB_STOP = 0.30
    EXIT_T = dtime(15, 15)
    WHY_NOT = "passed the screen, FINAL and the same-bet rule on real 1-minute prices but DSR ~0 at the lab's N; " \
              "paper measurement only"
    NEXT_JOBS = {"entry": "09:20:00 on a NIFTY weekly expiry day",
                 "stops": "every minute 09:21-15:14 (combined: legs' summed close >= 1.3 x entry)",
                 "exit": "15:15:00", "settle": "after 15:30 only if a leg is still open"}
    LAB_EXPECTATION = {
        "ALL": {"n": 259, "net": 106467, "pf": 1.23, "worst_day": -7475},
        "FINAL": {"net": 40726, "pf": 1.31},
        "corr_with": {"opt_straddle_cost": 0.313, "opt_straddle_re": 0.141},
        "dsr": 0.0, "proven": False,
        "study": "stratlab/regular_options2.py STRCOMBSL30-exp, stratlab/REGULAR_OPTIONS.md section 4",
        "data": "Hugging Face thetrademarkk/india-index-options-1m, 2021-05..2026-07 (CC-BY-NC, research only)",
        "live_only_guards": ExpiryStraddleAgent.LAB_EXPECTATION["live_only_guards"][:2]
                            + ["the combined stop is checked once a minute on completed 1-minute closes (and the live "
                               "LTP sum); every leg is bought at the current ask (lab: the next bar's open)",
                               "a leg left open past 15:30 settles at intrinsic (missed_exit)"],
    }

    @serialized
    async def check_stops(self) -> list[str]:
        now = self._now()
        today, t = now.date(), now.time().replace(tzinfo=None)
        legs = [p for p in self.positions() if p.meta.get("expiry") == today.isoformat()]
        if not legs or t >= self.EXIT_T or t < self.ENTRY_DEADLINE:
            return []
        now_m = now.hour * 60 + now.minute
        end = self.EXIT_T.hour * 60 + self.EXIT_T.minute
        start = min(int(p.meta.get("stop_from") or ROE.mins("09:20")) for p in legs)
        q = await asyncio.to_thread(VD.quotes, [f"NFO:{p.symbol}" for p in legs])
        closes = []
        for p in legs:
            try:
                closes.append(await asyncio.to_thread(leg_bars, p.symbol, today, self.EXIT_T, True))
            except Exception as exc:
                self._error(f"bars {p.symbol}", exc)
                closes.append([])
        ltps = [float(((q or {}).get(p.symbol) or {}).get("ltp") or 0) for p in legs]
        m = comb_trigger(closes, [float(p.entry_ref) for p in legs], self.COMB_STOP, start, end,
                         sum(ltps) if all(x > 0 for x in ltps) else 0.0)
        if m is None:
            return []
        if m >= 0 and now_m - m > 1:
            self._deviation("stop_fill_lag", "*", f"{now_m - m} min after the triggering bar")
        hit = []
        for p in legs:
            x = (q or {}).get(p.symbol) or {}
            if not (float(x.get("ask") or 0) > 0 or float(x.get("ltp") or 0) > 0):
                self._skip(p.symbol, "no_data:stop_quote", stage="exit")
                continue
            if self._buy_back(p, x, f"combined stop {self.COMB_STOP:.0%} of the credit") is not None:
                hit.append(p.symbol)
        return hit


# ── regular batch 4 (stratlab/regular_batch4.py, REGULAR_BATCH4.md, 21-22 Dec 2026) ──────────────────────────────────
# Owner's request 22 Dec 2026 ("Yes build"): the three NIFTY expiry-day passers of batch 4 (screen, FINAL, half the
# calendar years positive, daily-net correlation < 0.70 with every option agent). DSR ~0 at the lab's N (210,124):
# NOT PROVEN - PAPER candidates, off by default.
from stratlab import regular_batch4 as RB4            # noqa: E402

REG4_FINGERPRINT = fingerprint(ROE.simulate, ROE.units, ROE.haircut, ROE.atm, ROE.by_premium, RO.straddle, RB4.p_str,
                               RB4.p_prem10,
                               consts={"SELL_MARGIN_RS": ROE.SELL_MARGIN_RS,
                                       "NAKED_MARGIN_PCT": ROE.NAKED_MARGIN_PCT,
                                       "MAX_UNITS": ROE.MAX_UNITS["NIFTY"], "STEP": ROE.STEP["NIFTY"],
                                       "PREM_FAR": RB4.PREM_FAR["NIFTY"], "T0": RB4.T0, "TX": RB4.TX,
                                       "TX2": RB4.TX2})
PREM_TARGET = RB4.PREM_FAR["NIFTY"]                  # Rs 10
CHAIN_WIDTH = 16                                     # regular_opt_engine.iter_days: strikes within 16 steps of the open


def premium_pick(prices: dict, typ: str, target: float, side_k: int) -> Optional[int]:
    """regular_opt_engine.by_premium on live prices: the strike of type `typ` on the OTM side of `side_k` (CE >=,
    PE <=) whose price is nearest `target`; strikes scanned in ascending order, the first of a tie wins (the engine's
    chain is grouped by strike, ascending). `prices` = {strike: price}; a strike without a price (<= 0 / NaN) is
    skipped (the engine: no previous close or no entry-bar open)."""
    best, bd = None, float("inf")
    for k in sorted(prices):
        px = prices[k]
        if not (px == px) or px <= 0:
            continue
        if (typ == "CE" and k < side_k) or (typ == "PE" and k > side_k):
            continue
        if abs(px - target) < bd:
            best, bd = k, abs(px - target)
    return best


class Straddle1030Agent(LateStraddleAgent):
    """STR1030_SL30-exp: on a NIFTY expiry day sell the ATM straddle at 10:30, 30 % per-leg stops, every open leg
    bought back at 15:15."""
    name = "opt_straddle_1030"
    SETTING = "straddle_1030"
    LAB_ID = "STR1030_SL30-exp"
    VERSION = "STR1030_SL30-exp/v1"
    LAB_FINGERPRINT = REG4_FINGERPRINT
    TAG = "VAL-S10"
    GID_PREFIX = "S10"
    ENTRY_T = dtime(10, 30)
    ENTRY_DEADLINE = dtime(10, 31)
    STOP = 0.30
    EXIT_T = dtime(15, 15)
    WHY_NOT = "passed the screen, FINAL, half the years and the same-bet rule on real 1-minute prices but DSR ~0 at " \
              "the lab's N; paper measurement only"
    NEXT_JOBS = {"entry": "10:30:00 on a NIFTY weekly expiry day", "stops": "every minute 10:31-15:14",
                 "exit": "15:15:00", "settle": "after 15:30 only if a leg is still open"}
    LAB_EXPECTATION = {
        "ALL": {"n": 259, "net": 172000, "pf": 1.76, "worst_day": -6900},
        "FINAL": {"net": 36400, "pf": 1.55},
        "corr_max": 0.23,
        "dsr": 0.0, "proven": False,
        "study": "stratlab/regular_batch4.py STR1030_SL30-exp, stratlab/REGULAR_BATCH4.md",
        "data": "Hugging Face thetrademarkk/india-index-options-1m, 2021-05..2026-07 (CC-BY-NC, research only)",
        "live_only_guards": ["spot = NIFTY 50 quote at 10:30 (lab: the 10:29 bar close)",
                             "entry at the bid (lab: 10:30 bar open less max(0.05, 1 %))",
                             "stop checked once a minute; filled at the current ask (lab: max(level, bar open))",
                             "a leg left open past 15:30 settles at intrinsic (missed_exit)"],
    }


class Straddle1200Agent(LateStraddleAgent):
    """STR1200_SL40-exp: on a NIFTY expiry day sell the ATM straddle at 12:00, 40 % per-leg stops, every open leg
    bought back at 15:20."""
    name = "opt_straddle_1200"
    SETTING = "straddle_1200"
    LAB_ID = "STR1200_SL40-exp"
    VERSION = "STR1200_SL40-exp/v1"
    LAB_FINGERPRINT = REG4_FINGERPRINT
    TAG = "VAL-S12"
    GID_PREFIX = "S12"
    ENTRY_T = dtime(12, 0)
    ENTRY_DEADLINE = dtime(12, 1)
    STOP = 0.40
    EXIT_T = dtime(15, 20)
    WHY_NOT = Straddle1030Agent.WHY_NOT
    NEXT_JOBS = {"entry": "12:00:00 on a NIFTY weekly expiry day", "stops": "every minute 12:01-15:19",
                 "exit": "15:20:00", "settle": "after 15:30 only if a leg is still open"}
    LAB_EXPECTATION = {
        "ALL": {"n": 259, "net": 102000, "pf": 1.51, "worst_day": -4400},
        "FINAL": {"net": 35300, "pf": 1.64},
        "corr_max": 0.25,
        "dsr": 0.0, "proven": False,
        "study": "stratlab/regular_batch4.py STR1200_SL40-exp, stratlab/REGULAR_BATCH4.md",
        "data": "Hugging Face thetrademarkk/india-index-options-1m, 2021-05..2026-07 (CC-BY-NC, research only)",
        "live_only_guards": ["spot = NIFTY 50 quote at 12:00 (lab: the 11:59 bar close)",
                             "entry at the bid (lab: 12:00 bar open less max(0.05, 1 %))",
                             "stop checked once a minute; filled at the current ask (lab: max(level, bar open))",
                             "a leg left open past 15:30 settles at intrinsic (missed_exit)"],
    }


class Premium10Agent(ExpiryStraddleAgent):
    """PREM10_SL100-exp: on a NIFTY expiry day at 09:20 sell the OTM CE (strike >= ATM + 50) and the OTM PE
    (<= ATM - 50) whose price is nearest Rs 10, each with a 100 % stop (out when its price doubles); every open leg
    bought back at 15:15. Size = the straddle's (Rs 5 L margin at 2 x 12 % of spot per lot)."""
    name = "opt_prem10"
    SETTING = "prem10"
    LAB_ID = "PREM10_SL100-exp"
    VERSION = "PREM10_SL100-exp/v1"
    LAB_FINGERPRINT = REG4_FINGERPRINT
    TAG = "VAL-P10"
    GID_PREFIX = "P10"
    STOP = 1.0
    EXIT_T = dtime(15, 15)
    WHY_NOT = Straddle1030Agent.WHY_NOT
    NEXT_JOBS = {"entry": "09:20:02 on a NIFTY weekly expiry day", "stops": "every minute 09:21-15:14 (100 %)",
                 "exit": "15:15:00", "settle": "after 15:30 only if a leg is still open"}
    LAB_EXPECTATION = {
        "ALL": {"n": 259, "net": 57000, "pf": 1.87, "worst_day": -2900},
        "FINAL": {"net": 23200, "pf": 2.52},
        "corr_max": 0.50,
        "dsr": 0.0, "proven": False,
        "study": "stratlab/regular_batch4.py PREM10_SL100-exp, stratlab/REGULAR_BATCH4.md",
        "data": "Hugging Face thetrademarkk/india-index-options-1m, 2021-05..2026-07 (CC-BY-NC, research only)",
        "live_only_guards": ["ATM = NIFTY 50 quote at 09:20 (lab: the 09:19 bar close)",
                             "strike pick on the legs' LTPs at 09:20 (lab: the 09:19 bar closes), strikes within 16 "
                             "steps of the 09:15 open (lab: the same window), a two-sided quote needed (lab: a 09:20 "
                             "bar)",
                             "entry at the bid (lab: 09:20 bar open less max(0.05, 1 %))",
                             "stop checked once a minute; filled at the current ask (lab: max(level, bar open))",
                             "a leg left open past 15:30 settles at intrinsic (missed_exit)"],
    }

    async def _pick_legs(self, today: date, k: int, spot: float = 0.0):
        import options_resolver as ORS
        step = int(ROE.STEP["NIFTY"])
        q = await asyncio.to_thread(VD.quotes, [f"NSE:{SPOT_QUOTE}"])
        o915 = float((q.get(SPOT_QUOTE) or {}).get("open") or 0)          # the 09:15 open (Kite ohlc.open)
        if o915 <= 0:
            return "no_data:open"
        k0 = round(o915 / step) * step
        lo, hi = k0 - CHAIN_WIDTH * step, k0 + CHAIN_WIDTH * step
        cands = {}
        for typ, ks in (("CE", range(k + step, hi + 1, step)), ("PE", range(lo, k - step + 1, step))):
            for kk in ks:
                c = ORS.resolve_exact(UNDERLYING, today, kk, typ)
                if c is not None:
                    cands[(kk, typ)] = c
        if not cands:
            return "no_contract"
        lq = await asyncio.to_thread(VD.quotes, [f"NFO:{c.tradingsymbol}" for c in cands.values()])
        pick = {}
        for typ in ("CE", "PE"):
            prices = {}
            for (kk, t), c in cands.items():
                x = (lq or {}).get(c.tradingsymbol) or {}
                two_sided = float(x.get("bid") or 0) > 0 and float(x.get("ask") or 0) > 0
                if t == typ and two_sided:
                    prices[kk] = float(x.get("ltp") or 0)
            kk = premium_pick(prices, typ, PREM_TARGET, k + step if typ == "CE" else k - step)
            if kk is None:
                return "no_contract"
            pick[typ] = cands[(kk, typ)]
        return pick["CE"], pick["PE"]
