"""
agents/candidate_banshort.py - BANIN_S "short a share on its first day on the F&O ban list" (stratlab/regular_batch21.py,
REGULAR_BATCH21.md) as a PAPER candidate agent, key `ban_short` (owner's request 27 Dec 2026: "Yes build both agents").

Rule (regular_batch21 BANIN_S; NSE daily files and the exchange's daily ban files 2013-2026: 1,919 trades, +Rs 9.94 L at
Rs 1 L a trade, PF 1.52; FINAL 648 trades +Rs 2.66 L, PF 1.56, +Rs 1.38 L at doubled slippage; 9 of 14 years positive, 2025
and 2026 slightly negative; DSR 0 -> NOT PROVEN):
    event       the share is on the exchange's F&O ban list for today and was not on the list for the session before (both
                files there, each carrying its own date); it traded in the EQ series on the session before
    trade       SHORT near the open, cover before the close (MIS), Rs 1 lakh
    ranking     the larger traded value of the session before first, then the name; at most 10 a day
    no stop, no target (the study's worst trade lost Rs 58,034 on Rs 1 lakh, 17 May 2018)

A share goes on the list when its F&O open interest passes 95 % of the market-wide limit; nobody may then ADD F&O positions
in it, the cash market trades as usual. The exchange publishes a session's list the evening before, so the 08:55 preflight
knows it: today's file is one request to the exchange's archive, the session before comes from the data layer's stored copy
(nse/raw_part/ban, the 23:05 job) or a second request. The previous trading day must be in the data layer's NSE daily file
(nse/delivery.csv.gz), else no trades (`no_data:nse_stale`); a list that is missing or carries another date means no trades
(`no_data:ban_list`), as in the study.

The study's picks of the day are `ban_entries` + `ban_picks` (parity test against regular_batch21.run, fingerprint pinned;
on the real files 2013-2026 they are the study's 1,919 trades, share for share and day for day).
The study books the entry at the official opening price, which nobody can count on getting: it earns about 0.5 % a trade,
its FINAL profit is gone when every entry is 0.5 % worse than the open, and the 218 trades that opened at the day's high
hold three quarters of the profit (REGULAR_BATCH21.md, "Does the profit need the opening price?").
The paper run exists to see what is left when the trade is done the way a real account would have to do it, so the agent is
stricter than the study, on purpose:
  * the short is sold at the quote's BID a few seconds after 09:15, never at the opening price (`fill_vs_open_bps` in the
    position: how far the fill was from the open); no buyer = no trade (`no_bid`)
  * a share with no seller is locked at its upper limit and could not be bought back: not shorted (`locked_upper`)
  * only shares on Zerodha's public intraday list with leverage (`not_mis`); no list = no trades (`no_data:mis_list`)
  * a share another agent already holds intraday is left alone (one broker row per share: `held_by_other_agent`)
  * exit 15:15 at the ASK (the study: the official close). No seller: retried to 15:24:50, then booked at the last price
    and counted as a `late_exit` deviation - a real short would be settled in the exchange's auction, at a worse price
These guards only ever drop one of the study's picks (its place is not given to another share); they never bring in a share
the study would not have traded. Other divergences from the study:
  * a list symbol is matched to yesterday's price row by its NAME; the study follows a company through a renamed symbol
  * a share with no opening price by 09:15:05 is left out; the study takes its first price of the day whenever it came
"""
from __future__ import annotations

import asyncio
import hashlib
import inspect
import time as _time
from datetime import date, time
from typing import Optional

from loguru import logger

import stratlab.regular_batch21 as RB21
import validated_data
from agents.candidate_gapclose import GapCloseAgent
from agents.candidate_splitshort import mis_list
from agents.validated_auction import apply_gross_cap
from agents.validated_base import PlannedTrade, paper_marketable, paper_row, serialized
from config import settings
from ist_clock import is_trading_day, now_ist  # noqa: F401  (now_ist: module-level clock the tests patch)

NOTIONAL = 100_000.0                      # the study's Rs 1 lakh per trade
SLOTS = RB21.SLOTS                        # at most 10 a day
ENTRY_T, ENTRY_DEADLINE = time(9, 15), time(9, 17)
ENTRY_TAG, EXIT_TAG = "VAL-BAN-IN", "VAL-BAN-OUT"
BAN_PATH = "/archives/fo/sec_ban/fo_secban_{:%d%m%Y}.csv"
PAUSE_S = 1.5                             # between two requests to the exchange (the data layer's own pause)

LAB_EXPECTATION = {
    "study": "stratlab/REGULAR_BATCH21.md (BANIN_S)",
    "ALL": {"trades": 1919, "net": 994_000, "pf": 1.52, "win_pct": 61.2, "years_positive": "9/14"},
    "FINAL": {"trades": 648, "net": 266_000, "pf": 1.56, "net_at_doubled_slippage": 138_000},
    "FINAL_entry_worse_than_the_open": {"0.3 %": 73_000, "0.5 %": -56_000, "1.0 %": -378_000},
    "opened_at_the_days_high": {"trades": 218, "net": 753_000, "the_other_1701_trades": 241_000},
    "per_trade_rs": 100_000,
    "dsr": 0.0,
    "worst_trade": -58_034,
    "max_drawdown": 186_000,
    "live_only_guards": {
        "not_mis": "only shares on Zerodha's intraday list with leverage",
        "no_bid": "the entry is the bid after 09:15, never the opening price; no bid = no trade",
        "locked_upper": "a share with no seller at the entry is not shorted",
        "held_by_other_agent": "a share another agent holds intraday is left alone",
        "nse_stale": "no trades when the data layer's NSE daily file misses the previous trading day"},
    "known_gaps": ["entry at the bid after 09:15 vs the official open (the study's edge is about 0.5 % a trade)",
                   "exit 15:15 at the ask vs the official close",
                   "a short locked at the upper limit is booked at the last price",
                   "a renamed symbol is not followed; a share with no opening price by 09:15:05 is left out"],
}


def _fingerprint() -> str:
    src = inspect.getsource(RB21.run) + inspect.getsource(RB21.events) + inspect.getsource(RB21.read_ban)
    return hashlib.sha1((src + repr((RB21.RULES["BANIN_S"], RB21.SLOTS, RB21.SLIP, RB21.HEAD.pattern, RB21.ROW.pattern,
                                     RB21.MONTHS, NOTIONAL))).encode()).hexdigest()


LAB_FINGERPRINT = _fingerprint()


def parse_ban(text: str, day: date) -> Optional[list[str]]:
    """regular_batch21.read_ban on a file's text: the symbols on session `day`'s ban list (an empty list: nobody in
    ban); None when the text is not that session's list."""
    lines = text.splitlines()
    m = RB21.HEAD.search(lines[0]) if lines else None
    if not m or m.group(2).lower() not in RB21.MONTHS:
        return None
    if "%s-%02d-%02d" % (m.group(3), RB21.MONTHS.index(m.group(2).lower()) + 1, int(m.group(1))) != day.isoformat():
        return None
    return [x.group(1).upper() for x in map(RB21.ROW.match, lines[1:]) if x]


def ban_entries(today_list, prev_list, prev_rows: dict) -> tuple[list[str], list[str]]:
    """BANIN_S's candidates of a session in the study's order: on today's list, not on the list of the session before, with
    an EQ price row on that session; the larger traded value first, then the name.
    prev_rows: {symbol: traded value Rs} of the session before. -> (ranked symbols, new entries with no price row)."""
    new = set(today_list) - set(prev_list)
    ranked = sorted((s for s in new if s in prev_rows), key=lambda s: (-float(prev_rows[s]), s))
    return ranked, sorted(new - set(ranked))


def ban_picks(ranked, opens: dict, slots: int = SLOTS, rs: float = NOTIONAL) -> list[str]:
    """The study's trades of the session: the first `slots` candidates that opened and cost no more than `rs` a share."""
    return [s for s in ranked if float(opens.get(s) or 0) > 0 and int(rs // float(opens[s])) > 0][:slots]


def ban_skip(qs: dict, size: float, held: int, mis: bool = True) -> Optional[str]:
    """Why a pick is not shorted (None = short it at the bid). qs = its quote; size = Rs of the trade; held = another
    agent's intraday quantity in the share."""
    if not qs:
        return "no_quote"
    if not mis:
        return "not_mis"
    bid, ask = float(qs.get("bid") or 0), float(qs.get("ask") or 0)
    if bid <= 0:
        return "no_bid"
    if ask <= 0:
        return "locked_upper"
    if held:
        return "held_by_other_agent"
    return "price_above_size" if size < bid else None


def ban_list(b, day: date, stored: bool) -> Optional[list[str]]:
    """Session `day`'s ban list: the data layer's stored copy (a past session), else one request to the exchange."""
    import builder_data as BD
    if stored:
        p = b.nse / "raw_part" / "ban" / f"{BD.ymd(day)}.csv"
        got = parse_ban(p.read_bytes().decode("latin-1"), day) if p.exists() else None
        if got is not None:
            return got
        _time.sleep(PAUSE_S)
    status, body = BD._requests_get(BD.ARCHIVE + BAN_PATH.format(day))
    if status != "ok":
        logger.warning("[ban_short] the ban list of {} is unavailable: {}", day, status)
        return None
    return parse_ban(body.decode("latin-1"), day)


def load_day(today: date):
    """{"in": {symbol: traded value of the session before, in the study's order}, "lost": [...], "on": n} or the reason
    the day has no trades (a str)."""
    import builder_data as BD
    b = BD.Builder()
    prev = validated_data.previous_trading_day(today)
    if not b.delivery.has(BD.ymd(prev)):
        return "no_data:nse_stale"
    now = ban_list(b, today, False)
    before = ban_list(b, prev, True) if now is not None else None
    if now is None or before is None:
        return "no_data:ban_list"
    rows = {}
    if set(now) - set(before):
        df = b.delivery.read_day(BD.ymd(prev))
        rows = {s: (float(t) * 1e5 if t == t else 0.0) for s, o, c, t in
                zip(df["symbol"], df["open"], df["close"], df["turnover_lacs"]) if o > 0 and c > 0}
    ranked, lost = ban_entries(now, before, rows)
    return {"in": {s: rows[s] for s in ranked}, "lost": lost, "on": len(now)}


class BanShortAgent(GapCloseAgent):
    name = "ban_short"
    ENABLE_SETTING = "validated_ban_short_enabled"
    SETTING = "ban_short"
    LAB_FINGERPRINT = LAB_FINGERPRINT
    EXIT_TAG = EXIT_TAG

    @property
    def variant(self) -> str:
        return "BANIN_S"

    @property
    def LAB_ID(self) -> str:                       # noqa: N802
        return "BANIN_S"

    @property
    def VERSION(self) -> str:                      # noqa: N802
        return "BANIN_S/regular_batch21/v1"

    @property
    def LAB_EXPECTATION(self) -> dict:             # noqa: N802
        return LAB_EXPECTATION

    def daily_loss_limit(self) -> float:
        return float(settings.validated_ban_short_daily_loss_stop) * self._scale()

    def dd_limit(self) -> float:
        return float(settings.validated_ban_short_dd_kill) * self._scale()

    def _exit_quote_ok(self, p, qs: dict) -> bool:
        return float(qs.get("ask") or 0) > 0       # a buy needs a seller: no fill at the last price of a locked share

    # ── the day's list (08:55 preflight; again at the entry when that failed) ─
    async def prepare(self) -> dict:
        """Today's new entries on the ban list, kept in the day state. Reads and requests only when the agent is on."""
        ds = self.day_state()
        today = self._today()
        if not self.enabled_by_setting() or not is_trading_day(today):
            return {"prepared": 0, "skipped": "off"}
        if "ban_plan" in ds:
            return {"prepared": len(ds["ban_plan"])}
        try:
            got = await asyncio.to_thread(load_day, today)
        except Exception as exc:
            self._error("ban list", exc)
            got = "no_data:ban_list"
        if isinstance(got, str):
            return {"prepared": 0, "skipped": got}
        for s in got["lost"]:
            self._note("plan", s, "skip", "no_price_row")
        ok = await asyncio.to_thread(mis_list) if got["in"] else set()
        if got["in"] and not ok:
            return {"prepared": 0, "skipped": "no_data:mis_list"}
        ds["ban_plan"] = {s: {"rank": k + 1, "value": round(v), "mis": s in ok} for k, (s, v) in enumerate(got["in"].items())}
        self._save_book()
        logger.info("[{}] {} share(s) on today's ban list, new today: {}", self.name, got["on"],
                    ", ".join(f"{s}{'' if e['mis'] else ' (not intraday)'}" for s, e in ds["ban_plan"].items()) or "-")
        return {"prepared": len(ds["ban_plan"])}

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
        ev = ds["ban_plan"]
        ds["entry_done"] = True
        if not ev:
            return stop("no_signal")
        if not q:
            q = await asyncio.to_thread(validated_data.quotes, sorted(ev))
        if not q:
            return stop("quote_failed")
        if self._now().time() >= ENTRY_DEADLINE:
            return stop("entry_window_missed")
        ranked = sorted(ev, key=lambda s: ev[s]["rank"])
        opens = {s: float((q.get(s) or {}).get("open") or 0) for s in ranked}
        picks = ban_picks(ranked, opens)                         # the study's trades of today, in its order
        for s in ranked:
            if opens[s] <= 0:
                self._note("entry", s, "skip", "no_open" if q.get(s) else "no_quote")
            elif s not in picks:
                self._note("entry", s, "skip", "price_above_size" if opens[s] > NOTIONAL else "slots_full")
        plan, size = [], NOTIONAL * self._scale() * self.alloc_scale()
        for s in picks:                                          # a guard only drops a pick: its place stays empty
            qs = q[s]
            why = ban_skip(qs, size, int((paper_row(s, "MIS") or {}).get("quantity") or 0), bool(ev[s].get("mis", True)))
            if why:
                self._note("entry", s, "skip", why)
                continue
            plan.append(PlannedTrade(s, -1, int(size // float(qs["bid"])), opens[s], "09:15", "15:15", float(ev[s]["rank"])))
        plan, f = apply_gross_cap(plan, float(settings.validated_ban_short_max_gross) * self._scale())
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
                oid, fill = paper_marketable(p.symbol, "NSE", "SELL", p.qty, "MIS", q[p.symbol], ENTRY_TAG)
                sebi_compliance.record_order_id(self.name, p.symbol, oid)
                self._open(p, "MIS", "NSE", fill, oid, overnight=True,          # out of the square-off: own 15:15 exit
                           meta={"rank": int(p.key), "prev_value": ev[p.symbol]["value"],
                                 "open_px": p.entry_ref, "fill_vs_open_bps": round((fill / p.entry_ref - 1) * 1e4, 1)})
                self._note("entry", p.symbol, "entered", f"SELL x{p.qty} @ {fill} (open {p.entry_ref})")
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
                "note": "read-only: a candidate (DSR 0); the study sells at the opening price, the paper run at the bid"}

    def get_status(self) -> dict:
        st = super().get_status()
        for k in ("min_gap", "max_gap"):
            st.pop(k, None)
        st["next_jobs"] = {"list": "08:55", "entry": "09:15:05", "exit": "15:15:00"}
        return st
