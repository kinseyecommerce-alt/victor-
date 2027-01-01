"""
agents/candidate_splitshort.py - SP_D1_5 "short after a split" (stratlab/regular_split_short.py, REGULAR_BATCH17.md) as a
PAPER candidate agent, key `split_short` (owner's request 25 Dec 2026: "Yes build the split short agent").

Rule (regular_split_short SP_D1_5; NSE daily files 2013-2026, 2,273 trades, +Rs 13.8 L at Rs 1 L a trade, PF 1.68; FINAL
+Rs 8.2 L, PF 1.84; on the shares Zerodha allows for intraday today FINAL +Rs 5.6 L, PF 1.66). NOT PROVEN: the idea was found
in the same years it was tested on, the profit sits in small companies and is gone in the 400 largest at doubled slippage.
    event       open of a session / close of the session before within 7 % of 1/2, 1/3, 1/4, 1/5, 1/10 or 2/3 (a split or
                bonus) and Rs 5 crore or more traded that session, EQ series
    trade       on each of the five sessions after it: SHORT near the open, cover before the close (MIS), Rs 1 lakh
    no stop, no target

Events come from the builder data layer's NSE daily file (nse/delivery.csv.gz, 23:05 / 05:30 jobs), read with the study's own
arithmetic (`split_events`, parity test). The previous trading day must be in it, else no trades (`no_data:nse_stale`).

Stricter than the study, on purpose (the point of the paper run is to see whether these shorts can really be done):
  * the entry is the quote's BID a few seconds after 09:15, never the opening price; no bid = no trade (`no_bid`)
  * a share with no seller at the entry is locked at its upper limit: not shorted (`locked_upper`)
  * only shares on Zerodha's public intraday list with leverage (`not_mis`); no list = no trades (`no_data:mis_list`)
  * a share another agent already holds intraday is left alone (one broker row per share: `held_by_other_agent`)
  * one position per share; exit 15:15 at the ASK (the study: the official close). No ask: retried to 15:24:50, then booked at
    the last price and counted as a deviation - a real account would settle that short in the auction, at a worse price
"""
from __future__ import annotations

import asyncio
import hashlib
import inspect
from datetime import date, time
from typing import Optional

import numpy as np
from loguru import logger

import stratlab.regular_batch17 as RB17
import stratlab.regular_split_short as RSS
import validated_data
from agents.candidate_gapclose import GapCloseAgent
from agents.validated_auction import apply_gross_cap
from agents.validated_base import PlannedTrade, paper_marketable, paper_row, serialized
from config import settings
from ist_clock import is_trading_day, now_ist  # noqa: F401  (now_ist: module-level clock the tests patch)

NOTIONAL = 100_000.0                      # the study's Rs 1 lakh per trade
FIRST, LAST = RSS.VARIANTS["SP_D1_5"][:2]  # sessions after the event: 1 .. 5
MIN_VALUE = 5 * RB17.CRORE
TOL = 0.07
ENTRY_T, ENTRY_DEADLINE = time(9, 15), time(9, 17)
ENTRY_TAG = "VAL-SPS-IN"
MIS_URL = "https://api.kite.trade/margins/equity"      # public, no login

LAB_EXPECTATION = {
    "study": "stratlab/REGULAR_BATCH17.md (SP_D1_5)",
    "ALL": {"trades": 2273, "net": 1_382_000, "pf": 1.68},
    "FINAL": {"trades": 1082, "net": 815_000, "pf": 1.84},
    "FINAL_mis_allowed_today": {"trades": 942, "net": 560_000, "pf": 1.66},
    "per_trade_rs": 100_000,
    "dsr": 0.0,
    "known_gaps": ["entry at the bid after 09:15 vs the official open", "exit 15:15 at the ask vs the official close",
                   "a short locked at the upper limit is booked at the last price"],
}


def _fingerprint() -> str:
    return hashlib.sha1((inspect.getsource(RSS.run) + repr((RSS.VARIANTS["SP_D1_5"], RB17.RATIOS.round(9).tolist(), RB17.CRORE,
                                                            TOL, NOTIONAL))).encode()).hexdigest()


LAB_FINGERPRINT = _fingerprint()


def split_events(sessions: list[dict]) -> dict[str, dict]:
    """sessions: the last LAST + 1 sessions before today, oldest first, each {symbol: (open, close, traded value Rs)}.
    -> {symbol: {"day": sessions since the event (today = 1 right after it), "ratio", "value"}}; the newest event wins."""
    out: dict[str, dict] = {}
    n = len(sessions)
    for k in range(LAST, FIRST - 1, -1):                  # the event was k sessions ago
        if n - k - 1 < 0:
            continue
        ex, prev = sessions[n - k], sessions[n - k - 1]
        for s, (o, _c, v) in ex.items():
            pc = prev.get(s, (0, 0, 0))[1]
            if not (o > 0 and pc > 0 and v >= MIN_VALUE):
                continue
            g = o / pc
            if g < 0.8 and float(np.min(np.abs(g / RB17.RATIOS - 1))) <= TOL:
                out[s] = {"day": k, "ratio": round(g, 4), "value": round(float(v))}
    return out


def load_sessions(today: date) -> Optional[list[dict]]:
    """The last LAST + 1 sessions of the stored NSE file; None when the previous trading day is not in it."""
    import builder_data as BD
    f = BD.DeliveryFile(BD.Builder().root / "nse")
    days = [d for d in f.days() if d < BD.ymd(today)][-(LAST + 1):]
    if len(days) < LAST + 1 or days[-1] != BD.ymd(validated_data.previous_trading_day(today)):
        return None
    out = []
    for d in days:
        df = f.read_day(d)
        out.append({s: (float(o), float(c), float(t) * 1e5) for s, o, c, t in
                    zip(df["symbol"], df["open"], df["close"], df["turnover_lacs"]) if o > 0 and c > 0})
    return out


def mis_list() -> set[str]:
    """Shares Zerodha gives intraday leverage today (its public list); empty on any failure."""
    try:
        import requests
        r = requests.get(MIS_URL, timeout=15, headers={"User-Agent": "Mozilla/5.0"})
        r.raise_for_status()
        return {str(x["tradingsymbol"]) for x in r.json() if float(x.get("mis_multiplier") or 0) > 1}
    except Exception as exc:
        logger.warning("[split_short] Zerodha's intraday list is unavailable: {}", exc)
        return set()


class SplitShortAgent(GapCloseAgent):
    name = "split_short"
    ENABLE_SETTING = "validated_split_short_enabled"
    SETTING = "split_short"
    LAB_FINGERPRINT = LAB_FINGERPRINT
    EXIT_TAG = "VAL-SPS-OUT"
    IN_TAG = ENTRY_TAG
    DAY_KEY = "day_after_split"                    # a position's meta: which session after the event

    @property
    def variant(self) -> str:
        return "SP_D1_5"

    @property
    def LAB_ID(self) -> str:                       # noqa: N802
        return "SP_D1_5"

    @property
    def VERSION(self) -> str:                      # noqa: N802
        return "SP_D1_5/regular_split_short/v1"

    @property
    def LAB_EXPECTATION(self) -> dict:             # noqa: N802
        return LAB_EXPECTATION

    def daily_loss_limit(self) -> float:
        return float(settings.validated_split_short_daily_loss_stop) * self._scale()

    def dd_limit(self) -> float:
        return float(settings.validated_split_short_dd_kill) * self._scale()

    def max_gross(self) -> float:
        return float(settings.validated_split_short_max_gross) * self._scale()

    def _exit_quote_ok(self, p, qs: dict) -> bool:
        return float(qs.get("ask") or 0) > 0       # a buy needs a seller: no fill at the last price of a locked share

    # ── the day's list (08:55 preflight; again at the entry when that failed) ─
    async def prepare(self) -> dict:
        """Today's shares, kept in the day state. Reads and one public request only when the agent is switched on."""
        ds = self.day_state()
        today = self._today()
        if not self.enabled_by_setting() or not is_trading_day(today):
            return {"prepared": 0, "skipped": "off"}
        if "split_plan" in ds:
            return {"prepared": len(ds["split_plan"])}
        try:
            sess = await asyncio.to_thread(load_sessions, today)
        except Exception as exc:
            self._error("NSE daily file", exc)
            sess = None
        if sess is None:
            return {"prepared": 0, "skipped": "no_data:nse_stale"}
        ev = split_events(sess)
        ok = await asyncio.to_thread(mis_list) if ev else set()
        if ev and not ok:
            return {"prepared": 0, "skipped": "no_data:mis_list"}
        for s in sorted(ev):
            if s not in ok:
                self._note("plan", s, "skip", "not_mis")
        ds["split_plan"] = {s: e for s, e in sorted(ev.items()) if s in ok}
        self._save_book()
        logger.info("[{}] {} share(s) split in the last {} sessions, {} allowed for intraday: {}", self.name, len(ev), LAST,
                    len(ds["split_plan"]), ", ".join(f"{s} (day {e['day']})" for s, e in ds["split_plan"].items()) or "-")
        return {"prepared": len(ds["split_plan"])}

    # ── entry (09:15:05, last in validated_open; own quotes) ─────────────────
    @serialized
    async def enter(self, q: Optional[dict] = None) -> dict:
        ds = self.day_state()

        def stop(why: str, done: bool = True) -> dict:
            self._note("entry", "*", "skip", why)
            if done:
                ds["entry_done"] = True
                self._save_book()
            return {"entered": 0, "skipped": why}

        reason = self.entry_block_reason()
        if reason:
            return stop(reason, done=False)
        if ds.get("entry_done"):
            return stop("already_entered", done=False)
        if self._now().time() >= ENTRY_DEADLINE:
            return stop("entry_window_missed")
        r = await self.prepare()
        if r.get("skipped"):
            return stop(r["skipped"])
        ev = ds["split_plan"]
        ds["entry_done"] = True
        if not ev:
            return stop("no_signal")
        if not q:
            q = await asyncio.to_thread(validated_data.quotes, sorted(ev))
        if not q:
            return stop("quote_failed")
        if self._now().time() >= ENTRY_DEADLINE:
            return stop("entry_window_missed")
        plan, size = [], NOTIONAL * self._scale() * self.alloc_scale()
        for s in sorted(ev):
            qs = q.get(s) or {}
            bid, ask, op = (float(qs.get(k) or 0) for k in ("bid", "ask", "open"))
            why = "no_quote" if not qs else "no_open" if op <= 0 else "no_bid" if bid <= 0 else "locked_upper" if ask <= 0 \
                else "held_by_other_agent" if int((paper_row(s, "MIS") or {}).get("quantity") or 0) \
                else "price_above_size" if size < bid else None
            if why:
                self._note("entry", s, "skip", why)
                continue
            plan.append(PlannedTrade(s, -1, int(size // bid), op, "09:15", "15:15", float(ev[s]["day"])))
        plan, f = apply_gross_cap(plan, self.max_gross())
        if f is not None:
            self._note("entry", "*", "info", f"cap_scaled x{f:.3f}")
        ds["planned"] = [[p.symbol, p.side, p.qty] for p in plan]

        from sebi_compliance import sebi_compliance
        n = 0
        for p in plan:
            try:
                ok, _algo, why = sebi_compliance.pre_order_check(
                    strategy=self.name, symbol=p.symbol, exchange="NSE", transaction_type="SELL", quantity=p.qty,
                    order_type="LIMIT", price_at_signal=p.entry_ref, signal_source=f"candidate:{self.LAB_ID}", regime="n/a")
                if not ok:
                    self._note("entry", p.symbol, "skip", f"sebi: {why}")
                    continue
                oid, fill = paper_marketable(p.symbol, "NSE", "SELL", p.qty, "MIS", q[p.symbol], self.IN_TAG)
                sebi_compliance.record_order_id(self.name, p.symbol, oid)
                self._open(p, "MIS", "NSE", fill, oid, overnight=True,          # out of the square-off: own 15:15 exit
                           meta={self.DAY_KEY: int(p.key), **{k: ev[p.symbol][k] for k in ("ratio", "ex_date") if k in ev[p.symbol]},
                                 "open_px": p.entry_ref, "fill_vs_open_bps": round((fill / p.entry_ref - 1) * 1e4, 1)})
                self._note("entry", p.symbol, "entered", f"SELL x{p.qty} @ {fill} (open {p.entry_ref}), day {int(p.key)}")
                n += 1
            except Exception as exc:
                self.state.errors.append(f"entry {p.symbol}: {exc}"[:200])
                self._note("entry", p.symbol, "skip", f"order_error: {str(exc)[:80]}")
        ds["entered"] = n
        self._save_book()
        logger.info("[{}] {} entries: {} of {} planned", self.name, self.LAB_ID, n, len(plan))
        return {"entered": n, "planned": len(plan)}

    def live_readiness(self) -> dict:
        return {**super().live_readiness(),
                "note": "read-only: a candidate (DSR 0) whose idea came from its own test data; paper fills at the bid / ask"}

    def get_status(self) -> dict:
        st = super().get_status()
        for k in ("min_gap", "max_gap"):
            st.pop(k, None)
        st["next_jobs"] = {"list": "08:55", "entry": "09:15:05", "exit": "15:15:00"}
        return st
