"""
agents/candidate_panicbuy.py - buys the largest fallers the morning after a market panic (rule PANIC_WEAK of stratlab/regular_batch52.py,
stratlab/REGULAR_BATCH52.md) as a PAPER candidate agent, key `panic_buy`. Owner, 1 Jan 2027: yes to building it in paper, switched off.

DID NOT PASS its study: 878 trades in 41 panics 2013-2026, +0.89 % a trade over really holding the 500 shares, PF 1.27, but the first half of
the early years loses (PF 1.03 there, 1.15 needed). Most of the plain +3.3 % a trade is the market's own rebound; the worst panic went on
falling and lost 24 %. About three panics a year. PAPER only, off by default.

  list     the 500 most traded shares of the month: value of the 126 sessions before the month, 250 of the last 260 sessions traded
  signal   yesterday the list's average close-to-close move was -3 % or worse; the 20 largest fallers, largest first
  buy      at the opening (09:15:05, at the ask), Rs 1 lakh each, 20 places in all; a share already held is not bought again
  sell     at the opening 10 sessions later, at the bid. No stop, no target. No buyer (locked at its lower limit): the next chance
  late     no price by 09:25 on the entry day = not bought

Prices come from the data layer's NSE daily file (nse/delivery.csv.gz, EQ series), company shares from the weekly equity list without the
ETFs, renamed shares from NSE's list of symbol changes. Yesterday missing = `no_data:nse_stale` and no trade.
A split or bonus while a share is held: on its ex-date the quantity grows and the buying price falls by opening / last close, which is how
the study's prices remove it.
"""
from __future__ import annotations

import asyncio
from datetime import date, datetime, time as dtime, timedelta
from typing import Optional

import numpy as np
from loguru import logger

import pead_data as PD
import validated_data as VD
from agents.validated_base import PlannedTrade, ValidatedAgent, ValidatedPosition, fingerprint, paper_fill_at, paper_marketable, serialized
from config import settings
from ist_clock import is_trading_day, now_ist  # noqa: F401  (ValidatedAgent._now reads the clock from the agent's module)
from stratlab import regular_batch25 as B25
from stratlab import regular_batch52 as B52
from stratlab import regular_momrot_pit as P

NOTIONAL, TOP, HOLD, PANIC = 100_000, B52.TOP, B52.RULES["PANIC_WEAK"][2], B52.PANIC
SESSIONS = P.WARM + 25                                            # the list's history plus the longest month
ENTRY_T, ENTRY_DEADLINE, CLOSE_T, RETRY_S = dtime(9, 15, 5), dtime(9, 25), dtime(15, 30), 10.0
LAB_FINGERPRINT = fingerprint(B52.signals, P.the_list, consts={"RULE": B52.RULES["PANIC_WEAK"], "TOP": TOP, "PANIC": PANIC, "RANKS": B25.RANKS,
                                                               "WARM": P.WARM, "BAND": P.BAND})


def fallers(days: list[date], sessions: list[dict], today: date) -> dict:
    """days / sessions: the last sessions before today, oldest first, each {company: (open, close, traded value Rs)}.
    -> {"mean": the list's average move of the last session, "list": how many shares moved, "picks": [(company, move)]}, as the study."""
    names = sorted(set().union(*sessions))
    row = {s: i for i, s in enumerate(names)}
    o, c, v = (np.full((len(names), len(days)), np.nan) for _ in range(3))
    for j, sess in enumerate(sessions):
        for s, x in sess.items():
            if x[0] > 0 and x[1] > 0:
                o[row[s], j], c[row[s], j], v[row[s], j] = x
    a = next((j for j, d in enumerate(days) if (d.year, d.month) == (today.year, today.month)), len(days))    # the month's first session
    if a < P.WARM:
        raise ValueError(f"{a} sessions before the month, {P.WARM} needed")
    m = np.array(P.the_list(c, v, a, 0, B25.RANKS), int)
    with np.errstate(invalid="ignore"):
        gap = o[m, -1] / c[m, -2]
        cut = (gap < 1 - P.BAND) | (gap > 1 / (1 - P.BAND))                                # a split or bonus: the study removes the gap
        r = np.where(cut, c[m, -1] / o[m, -1], c[m, -1] / c[m, -2]) - 1
    ok = np.isfinite(r)
    mean = float(r[ok].mean()) if ok.any() else 0.0
    picks = sorted((float(x), names[i]) for i, x in zip(m[ok], r[ok]))[:TOP] if mean <= PANIC else []
    return {"mean": mean, "list": int(ok.sum()), "picks": [(s, x) for x, s in picks]}


def load_days(today: date):
    """(days, sessions) for fallers(), or the reason there is none."""
    import builder_data as BD
    f = BD.DeliveryFile(BD.Builder().root / "nse")
    days = [d for d in f.days() if d < BD.ymd(today)][-SESSIONS:]
    last = VD.previous_trading_day(today)
    if len(days) < SESSIONS or days[-2:] != [BD.ymd(VD.previous_trading_day(last)), BD.ymd(last)]:
        return "no_data:nse_stale"
    st = PD.load_state()
    before = (st.get("symbolchange_fetched"), (st.get("equity") or {}).get("fetched"))
    renamed = {str(o): str(n) for d, o, n in sorted(PD.ensure_symbol_changes(st, today)) if int(d) >= days[0] and int(d) <= days[-1]}
    equity = PD.equity_symbols(st, today)
    if (st.get("symbolchange_fetched"), (st.get("equity") or {}).get("fetched")) != before:
        PD.save_state(st)
    if not equity:
        return "no_data:equity_list"

    def name(s: str) -> str:
        for _ in range(5):
            if s not in renamed:
                break
            s = renamed[s]
        return s
    out = []
    for d in days:
        df = f.read_day(d)
        sess: dict = {}
        for s, o, c, t in zip(df["symbol"], df["open"], df["close"], df["turnover_lacs"]):
            n = name(s)
            if n in equity and (n not in sess or s == n):
                sess[n] = (float(o), float(c), float(t) * 1e5)
        out.append(sess)
    return [BD.to_date(d) for d in days], out


def exit_day(entry: date) -> date:
    """The session HOLD sessions after the entry."""
    d, n = entry, 0
    while n < HOLD:
        d += timedelta(days=1)
        n += is_trading_day(d)
    return d


class PanicBuyAgent(ValidatedAgent):
    name = "panic_buy"
    product = "CNC"
    SETTING = "panic_buy"                    # settings.validated_panic_buy_enabled / _dd_kill
    COST_KIND = "equity_cnc"
    LAB_ID = "PANIC_WEAK"
    VERSION = "PANIC_WEAK/v1"
    LAB_FINGERPRINT = LAB_FINGERPRINT
    POWERED_MIN_TRADES = 200                 # ten panics
    LAB_EXPECTATION = {"ALL": {"trades": 878, "panics": 41, "panics_up": 29, "over_the_list_pct": 0.89, "plain_pct": 3.30, "pf": 1.27,
                               "worst_panic_pct": -24.4},
                       "DISCOVERY": {"trades": 559, "over_the_list_pct_halves": "first half below zero", "pf": 1.03},
                       "screen": False, "dsr": 0.0, "proven": False, "per_trade_rs": NOTIONAL,
                       "study": "stratlab/regular_batch52.py PANIC_WEAK, stratlab/REGULAR_BATCH52.md",
                       "live_only_guards": ["bought at the ask and sold at the bid at 09:15:05 (lab: the opening price, 0.15 % a side)",
                                            "company shares = today's equity list without the ETFs (lab: INE ISINs of the day's file)",
                                            "no price by 09:25 = not bought"]}
    NEXT_JOBS = {"list": "08:55", "entry": "09:15:05 after a day on which the 500 shares fell 3 % on average",
                 "exit": "09:15:05 ten sessions later", "stops": "none"}

    def daily_loss_limit(self) -> float:
        return 0.0                           # held for ten sessions; the drawdown kill is its limit

    def _ledger_extra(self, pos: ValidatedPosition, exit_px: float) -> dict:
        return {k: pos.meta.get(k) for k in ("entry_day", "exit_due", "fall", "fill_vs_open_bps")}

    # ── 08:55: was yesterday a panic? (again at the entry when that failed) ──
    async def prepare(self) -> dict:
        ds, today = self.day_state(), self._now().date()
        if not self.enabled_by_setting() and not self.positions() or not is_trading_day(today):
            return {"skipped": "off"}
        if "panic" in ds:
            return ds["panic"]
        try:
            x = await asyncio.to_thread(load_days, today)
            if isinstance(x, str):
                return {"skipped": x}
            r = await asyncio.to_thread(fallers, *x, today)
        except Exception as exc:
            self._error("daily prices", exc)
            return {"skipped": "no_data:daily_prices"}
        ds["panic"] = r
        ds["last_close"] = {p.symbol: x[1][-1][p.symbol][1] for p in self.positions() if p.symbol in x[1][-1]}
        self._save_book()
        logger.info("[{}] the {} most traded shares moved {:+.2f} % yesterday: {}", self.name, r["list"], 100 * r["mean"],
                    "panic, to buy: " + ", ".join(s for s, _ in r["picks"]) if r["picks"] else "no panic")
        return r

    async def _quotes(self, symbols: list[str]) -> dict:
        return await asyncio.to_thread(VD.quotes, [f"NSE:{s}" for s in symbols]) or {} if symbols else {}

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
        r = await self.prepare()
        if r.get("skipped"):
            return stop(r["skipped"], done=t >= ENTRY_DEADLINE)      # a restart before 09:25 asks again
        if not r["picks"]:
            return stop("no_panic", log=False)
        if self._now().time().replace(tzinfo=None) >= ENTRY_DEADLINE:
            return stop("entry_window_missed")
        block = self.entry_block_reason()
        if block:
            return stop(block, done=False)
        held = {p.symbol for p in self.positions()}
        want = [(s, x) for s, x in r["picks"] if s not in held]
        from sebi_compliance import sebi_compliance
        while want:
            q, missing = await self._quotes([s for s, _ in want]), []
            for s, fall in want:
                if len(self.positions()) >= TOP:
                    self._skip(s, "no_free_place")
                    continue
                x = q.get(s) or {}
                ask, op = float(x.get("ask") or 0), float(x.get("open") or 0)
                if ask <= 0 or op <= 0 or float(x.get("ltp") or 0) <= 0:          # not open yet, or nobody sells
                    missing.append((s, fall))
                    continue
                qty = int(NOTIONAL * self._scale() * self.alloc_scale() / ask)
                if qty <= 0:
                    self._skip(s, "qty_zero")
                    continue
                ok, _algo, why = sebi_compliance.pre_order_check(
                    strategy=self.name, symbol=s, exchange="NSE", transaction_type="BUY", quantity=qty, order_type="LIMIT",
                    price_at_signal=ask, signal_source=f"validated:{self.LAB_ID}", regime="n/a")
                if not ok:
                    self._skip(s, f"sebi: {why}")
                    continue
                try:
                    oid, fill = paper_marketable(s, "NSE", "BUY", qty, "CNC", x, "VAL-PAN-IN")
                except Exception as exc:
                    self._error(f"entry {s}", exc)
                    continue
                sebi_compliance.record_order_id(self.name, s, oid)
                if late or self._now().time().replace(tzinfo=None) >= dtime(9, 16):
                    self._deviation("late_entry", s, f"bought at {self._now().strftime('%H:%M:%S')}")
                self._open(PlannedTrade(symbol=s, side=1, qty=qty, entry_ref=op, entry_t="09:15", exit_t="09:15", key=fall), "CNC", "NSE", fill,
                           oid, overnight=True, meta={"entry_day": today.isoformat(), "exit_due": exit_day(today).isoformat(),
                                                      "fall": round(fall, 4), "fill_vs_open_bps": round((fill / op - 1) * 1e4, 1)})
                out["opened"].append(s)
            want = missing
            if want:
                if (self._now() + timedelta(seconds=RETRY_S)).time().replace(tzinfo=None) >= ENTRY_DEADLINE:
                    for s, _ in want:
                        self._skip(s, "no_offer")
                    break
                await asyncio.sleep(RETRY_S)
                block = self.entry_block_reason()                    # the wait may have taken minutes
                if block:
                    return stop(block, done=False)
        self.mark_done("entry")
        logger.info("[{}] bought {} of {} shares after a fall of {:.2f} %", self.name, len(out["opened"]), len(r["picks"]), 100 * r["mean"])
        return out

    # ── splits and exits ──
    def _adjust(self, p: ValidatedPosition, x: dict, today: date) -> bool:
        """The ex-date of a split or bonus: more shares at a lower buying price. -> False: not to be sold yet (its last close is unknown)."""
        if p.meta.get("adjusted") == today.isoformat() or p.meta["entry_day"] == today.isoformat() \
                or not VD.price_adjusting_actions(p.symbol, today):
            return True
        pc, op = float((self.day_state().get("last_close") or {}).get(p.symbol) or 0), float(x.get("open") or 0)
        if pc <= 0 or op <= 0:
            self._skip(p.symbol, "no_data:split_ratio", stage="exit")
            return False
        p.meta["adjusted"] = today.isoformat()
        g = op / pc
        if 1 - P.BAND <= g <= 1 / (1 - P.BAND):
            self._deviation("small_corporate_action", p.symbol, f"opening / last close {g:.3f}: not adjusted, as in the study")
        elif int(round(p.qty / g)) > p.qty:
            qty = int(round(p.qty / g))
            paper_fill_at(p.symbol, "NSE", "BUY", qty - p.qty, "CNC", 0.0, "VAL-PAN-CA", "CORPORATE_ACTION")
            self._deviation("corporate_action_adjusted", p.symbol, f"opening / last close {g:.3f}: {p.qty} -> {qty} shares")
            p.entry_px, p.entry_ref, p.qty = round(p.entry_px * p.qty / qty, 4), round(p.entry_ref * p.qty / qty, 4), qty
        self._save_book(force=True)
        return True

    @serialized
    async def exit_due(self) -> list[str]:
        """Splits of today first, then what is due leaves: at the opening of its exit day, or at the first chance after it."""
        now, done = self._now(), []
        today, t = now.date(), now.time().replace(tzinfo=None)
        if not self.positions() or not is_trading_day(today) or not dtime(9, 15) <= t < CLOSE_T:
            return done
        if settings.trading_mode != "PAPER":
            self._skip("*", "live_mode_refused", stage="exit")
            return done
        act = [p for p in self.positions() if p.meta["exit_due"] <= today.isoformat() or VD.price_adjusting_actions(p.symbol, today)]
        if not act:
            return done
        await self.prepare()                                         # the last closes, for a split
        while act:
            q, again = await self._quotes([p.symbol for p in act]), []
            for p in act:
                x = q.get(p.symbol) or {}
                if float(x.get("open") or 0) <= 0 or float(x.get("ltp") or 0) <= 0:
                    again.append(p)
                    continue
                if not self._still_open(p) or not self._adjust(p, x, today) or p.meta["exit_due"] > today.isoformat():
                    continue
                if float(x.get("bid") or 0) <= 0:                     # nobody buys: locked at the lower limit
                    again.append(p)
                    continue
                late = today.isoformat() > p.meta["exit_due"] or self._now().time().replace(tzinfo=None) >= dtime(9, 16)
                try:
                    _oid, fill = paper_marketable(p.symbol, "NSE", "SELL", p.qty, "CNC", x, "VAL-PAN-OUT")
                except Exception as exc:
                    self._error(f"exit {p.symbol}", exc)
                    continue
                if late:
                    self._deviation("late_exit", p.symbol, f"due {p.meta['exit_due']}")
                self._close(p, fill, f"opening {HOLD} sessions after the buy", kind="late_exit" if late else "normal")
                done.append(p.symbol)
            act = again
            if act:
                if (self._now() + timedelta(seconds=RETRY_S)).time().replace(tzinfo=None) >= dtime(9, 16):       # the later jobs look again
                    for p in act:
                        self._skip(p.symbol, "no_buyer", stage="exit")
                    break
                await asyncio.sleep(RETRY_S)
        return done

    @serialized
    async def catch_up(self, now: Optional[datetime] = None) -> dict:
        now = now or self._now()
        self.auto_start(now.date())
        out: dict = {"closed": await self.exit_due()}
        if is_trading_day(now.date()) and ENTRY_T <= now.time().replace(tzinfo=None) < ENTRY_DEADLINE:
            out["entry"] = await self.enter(late=True)
        return out

    def live_readiness(self) -> dict:
        return {"candidate": True, "proven": False, "trades": len(self.ledger_rows()), "target_trades": self.POWERED_MIN_TRADES,
                "why_not": "its study did not pass; about three panics a year, and one that goes on falling can cost a quarter of the money"}

    def get_status(self) -> dict:
        st = super().get_status()
        st.update({"yesterday": self.day_state().get("panic"), "stop": None, "next_jobs": dict(self.NEXT_JOBS)})
        return st
