"""
agents/candidate_rightsshort.py - RIGHTS_S "short after a rights issue" (stratlab/regular_batch40.py, REGULAR_BATCH40.md) as a
PAPER candidate agent, key `rights_short` (owner, 1 Jan 2027: yes to building it for paper trading, switched off, Rs 1 lakh a trade).

Rule (regular_batch40 RIGHTS_S; NSE daily files 2013-2026, 594 trades of 120 rights issues, +Rs 2.32 L at Rs 1 L a trade, PF 1.46).
NOT PROVEN, and it did NOT pass its own study: FINAL is +Rs 0.94 L but -Rs 0.07 L at doubled slippage or with every entry 0.3 %
worse than the open, and 87 % of the profit sits in the 14 % of trades whose open was the day's best price. The paper run at the
bid (`fill_vs_open_bps` in each position) is the test of that; nothing else can decide it.
    event       the first session e of the share on or after the ex-date of a rights issue (at most 7 days later), EQ series,
                Rs 5 crore or more traded on e; not when a split or bonus fell on e or the 5 sessions before, nor when a
                demerger or buyback of the share has the same session
    trade       on each of the five sessions after e: SHORT near the open, cover before the close (MIS), no stop, no target

Ex-dates come from the data layer's stored copy of the exchange's corporate-actions feed (flow/raw/ca, the rows the study read) and
are worded by the study's own `kind_of`; prices from nse/delivery.csv.gz. The previous trading day missing = `no_data:nse_stale`,
a feed older than FEED_DAYS = `no_data:ca_stale`; no trades either way. No request is made for either.
Entry at the BID, exit 15:15 at the ASK, intraday list, locked and already-held shares: split_short's code, unchanged.
"""
from __future__ import annotations

import asyncio
import bisect
import hashlib
import inspect
import json
from datetime import date, timedelta

import stratlab.regular_batch40 as RB40
import validated_data
from agents import candidate_splitshort as SPS
from config import settings
from ist_clock import is_trading_day, now_ist  # noqa: F401  (now_ist: module-level clock the tests patch)

DAYS = 5                                   # sessions after e that are traded
MIN_VALUE = 5 * RB40.CRORE
SESSIONS = 18                              # the 10 sessions the rule looks at and the 7 days an ex-date may lie before its session
FEED_DAYS = 5

LAB_EXPECTATION = {
    "study": "stratlab/REGULAR_BATCH40.md (RIGHTS_S)",
    "ALL": {"trades": 594, "net": 232_099, "pf": 1.46},
    "FINAL": {"trades": 339, "net": 94_375, "pf": 1.29},
    "FINAL_entry_0.3pct_worse": {"trades": 339, "net": -6_861, "pf": 0.98},
    "per_trade_rs": 100_000,
    "dsr": 0.0,
    "known_gaps": ["the study itself failed at doubled slippage", "entry at the bid after 09:15 vs the official open",
                   "exit 15:15 at the ask vs the official close", "a short locked at the upper limit is booked at the last price"],
}


def _fingerprint() -> str:
    return hashlib.sha1("".join(map(inspect.getsource, (RB40.kind_of, RB40.actions, RB40.events, RB40.run))).encode() + repr(
        (RB40.RULES["RIGHTS_S"], [(k, p.pattern) for k, p in RB40.KINDS], RB40.BONUS.pattern, RB40.LATE, RB40.CRORE,
         SPS.NOTIONAL)).encode()).hexdigest()


LAB_FINGERPRINT = _fingerprint()


def rights_events(days: list[date], sessions: list[dict], rows) -> dict[str, dict]:
    """days / sessions: the last SESSIONS sessions before today, oldest first, each {symbol: (open, close, traded value Rs)}; rows: the
    feed's rows. -> {symbol: {"day": sessions since e (1 = today is the first one after it), "ex_date", "value"}}; newest e wins."""
    nums, n = [d.toordinal() for d in days], len(days)
    syms = set().union(*sessions) if sessions else set()
    ev, cut = RB40.actions(rows, {s: s for s in syms}, {})

    def session(s, d):
        if d < nums[0]:
            return None                                    # its session may lie before the stored ones
        j = bisect.bisect_left(nums, d)
        while j < n and nums[j] <= d + RB40.LATE:
            if s in sessions[j]:
                return j
            j += 1
        return None
    splits = {(s, session(s, d)) for s, d in cut}
    first = {(s, session(s, d)) for (s, k), by in ev.items() if k in ("demerger", "buyback") for d in by}
    out: dict[str, dict] = {}
    for (s, k), by in ev.items():
        for d in sorted(by) if k == "rights" else ():
            e = session(s, d)
            if e is None or e < n - DAYS or (s, e) in first or any((s, j) in splits for j in range(e - 5, e + 1)):
                continue
            v = sessions[e][s][2]
            if v >= MIN_VALUE and (s not in out or n - e < out[s]["day"]):
                out[s] = {"day": n - e, "ex_date": date.fromordinal(d).isoformat(), "value": round(float(v))}
    return out


def load_day(today: date):
    """(days, sessions, feed rows) for rights_events, or the reason there is none."""
    import builder_data as BD
    b = BD.Builder()
    f = BD.DeliveryFile(b.root / "nse")
    days = [d for d in f.days() if d < BD.ymd(today)][-SESSIONS:]
    if len(days) < SESSIONS or days[-1] != BD.ymd(validated_data.previous_trading_day(today)):
        return "no_data:nse_stale"
    sess = []
    for d in days:
        df = f.read_day(d)
        sess.append({s: (float(o), float(c), float(t) * 1e5) for s, o, c, t in
                     zip(df["symbol"], df["open"], df["close"], df["turnover_lacs"]) if o > 0 and c > 0})
    first = BD.to_date(days[0])
    tags = [t for _s, _e, t in b.quarters(first, today)]
    try:
        win = json.loads(b.state_path.read_text())["windows"]
        rec = win.get(f"ca:{tags[-1]}") or {}
        if rec.get("status") != "ok" or int(rec["at"]) < BD.ymd(today - timedelta(days=FEED_DAYS)):
            return "no_data:ca_stale"
        rows = [x for t in tags for x in RB40.B25.rows_of(b.flow / "raw" / "ca" / f"{t}.json.gz")]
    except (OSError, ValueError, KeyError):
        return "no_data:ca_stale"
    return [BD.to_date(d) for d in days], sess, rows


class RightsShortAgent(SPS.SplitShortAgent):
    name = "rights_short"
    ENABLE_SETTING = "validated_rights_short_enabled"
    SETTING = "rights_short"
    LAB_FINGERPRINT = LAB_FINGERPRINT
    IN_TAG = "VAL-RTS-IN"
    EXIT_TAG = "VAL-RTS-OUT"
    DAY_KEY = "day_after_ex"

    @property
    def variant(self) -> str:
        return "RIGHTS_S"

    @property
    def LAB_ID(self) -> str:                       # noqa: N802
        return "RIGHTS_S"

    @property
    def VERSION(self) -> str:                      # noqa: N802
        return "RIGHTS_S/regular_batch40/v1"

    @property
    def LAB_EXPECTATION(self) -> dict:             # noqa: N802
        return LAB_EXPECTATION

    def daily_loss_limit(self) -> float:
        return float(settings.validated_rights_short_daily_loss_stop) * self._scale()

    def dd_limit(self) -> float:
        return float(settings.validated_rights_short_dd_kill) * self._scale()

    def max_gross(self) -> float:
        return float(settings.validated_rights_short_max_gross) * self._scale()

    async def prepare(self) -> dict:
        """Today's shares, kept in the day state ("split_plan", the key split_short's entry reads). Off = nothing is read."""
        ds = self.day_state()
        today = self._today()
        if not self.enabled_by_setting() or not is_trading_day(today):
            return {"prepared": 0, "skipped": "off"}
        if "split_plan" in ds:
            return {"prepared": len(ds["split_plan"])}
        try:
            got = await asyncio.to_thread(load_day, today)
        except Exception as exc:
            self._error("rights issues", exc)
            got = "no_data:nse_stale"
        if isinstance(got, str):
            return {"prepared": 0, "skipped": got}
        ev = rights_events(*got)
        ok = await asyncio.to_thread(SPS.mis_list) if ev else set()
        if ev and not ok:
            return {"prepared": 0, "skipped": "no_data:mis_list"}
        for s in sorted(ev):
            if s not in ok:
                self._note("plan", s, "skip", "not_mis")
        ds["split_plan"] = {s: e for s, e in sorted(ev.items()) if s in ok}
        self._save_book()
        SPS.logger.info("[{}] {} share(s) after a rights issue, {} allowed for intraday: {}", self.name, len(ev), len(ds["split_plan"]),
                        ", ".join(f"{s} (day {e['day']})" for s, e in ds["split_plan"].items()) or "-")
        return {"prepared": len(ds["split_plan"])}

    def live_readiness(self) -> dict:
        return {**super().live_readiness(),
                "note": "read-only: a candidate (DSR 0) that failed its study at doubled slippage; the paper run measures its entry price"}
