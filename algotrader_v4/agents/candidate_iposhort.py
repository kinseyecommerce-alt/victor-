"""
agents/candidate_iposhort.py - A90_S "short around the end of the anchors' 90-day lock-in" (stratlab/regular_batch44.py,
REGULAR_BATCH44.md) as a PAPER candidate agent, key `ipo_short` (owner, 1 Jan 2027: yes to building it for paper trading, Rs 1 lakh a trade).

Rule (regular_batch44 A90_S; NSE daily files Aug 2022 - Dec 2026, 744 trades of 259 listings, +Rs 3.02 L at Rs 1 L a trade, PF 1.44;
FINAL 339 trades +Rs 1.10 L, PF 1.35). It passed its frozen tests and is NOT PROVEN (DSR 0.06). The profit needs the opening price:
one minute after the open the gross edge falls from 0.78 % to 0.56 % a trade, 0.36 % since September 2025, and costs take 0.38 %.
    event       a share whose first day on the exchange was in the EQ series with Rs 50 crore or more traded. Allotment = 2 sessions
                before the listing (3 before December 2023); R = the first session on or after allotment + 90 days
    trade       on each of the sessions R-1, R, R+1: SHORT near the open, cover before the close (MIS), no stop, no target; only when
                the last five sessions' mean traded value is Rs 5 crore or more

Listing dates: the exchange's list of equities (EQUITY_L.csv, one request a morning, only while switched on); first-day and recent traded
values: the data layer's nse/delivery.csv.gz. No list = `no_data:listings`, the previous trading day missing = `no_data:nse_stale`.
Entry at the BID, exit 15:15 at the ASK, intraday list, locked and already-held shares: split_short's code, unchanged. A share the
broker does not allow for intraday is logged as `not_mis`: how often that happens is one of the two things this paper run is for, the other is
`fill_vs_open_bps`.
Divergence: a company renamed since its listing, or listed here after trading elsewhere (SME platform), can differ from the study's list.
"""
from __future__ import annotations

import asyncio
import csv
import hashlib
import inspect
import io
from datetime import date, datetime, timedelta
from typing import Callable, Optional

import stratlab.regular_batch44 as RB44
import validated_data
from agents import candidate_splitshort as SPS
from config import settings
from ist_clock import is_trading_day, next_trading_day, now_ist  # noqa: F401  (now_ist: module-level clock the tests patch)

SINCE = date(2022, 4, 10)                  # listings from here on have the 90-day half
LOCK_DAYS, LOOKBACK = 90, 5
NEAR = (80, 125)                           # calendar days since the listing outside which today cannot be R-1 .. R+1

LAB_EXPECTATION = {
    "study": "stratlab/REGULAR_BATCH44.md (A90_S)",
    "ALL": {"trades": 744, "net": 301_522, "pf": 1.44},
    "FINAL": {"trades": 339, "net": 109_761, "pf": 1.35},
    "ALL_entry_worse_than_the_open": {"0.3 %": 79_216, "0.5 %": -68_988},
    "per_trade_rs": 100_000,
    "dsr": 0.0644,
    "known_gaps": ["entry at the bid after 09:15 vs the official open", "exit 15:15 at the ask vs the official close",
                   "the broker may not allow intraday shorts in young listings", "the allotment date is estimated",
                   "a short locked at the upper limit is booked at the last price"],
}


def _fingerprint() -> str:
    return hashlib.sha1("".join(map(inspect.getsource, (RB44.ends, RB44.signals, RB44.shorts))).encode() + repr(
        (RB44.LIQUID, RB44.B16.IPO_VALUE, RB44.SLIP, SPS.NOTIONAL)).encode()).hexdigest()


LAB_FINGERPRINT = _fingerprint()


def lock_offset(listed: date, today: date, prev: Callable[[date], date], nxt: Callable[[date], date]) -> Optional[int]:
    """-1 / 0 / 1 when today is the session before / of / after the end of the 90 days, else None; prev / nxt = the trading calendar."""
    if listed < SINCE or not NEAR[0] <= (today - listed).days <= NEAR[1]:
        return None
    a = listed
    for _ in range(2 if listed >= date(2023, 12, 1) else 3):
        a = prev(a)
    end = a + timedelta(LOCK_DAYS)
    y = prev(today)
    if today >= end:
        return 0 if y < end else 1 if prev(y) < end else None
    return -1 if nxt(today) >= end else None


def listing_dates(raw: bytes) -> dict[str, date]:
    """{symbol: date of listing} of EQUITY_L.csv."""
    out = {}
    for r in csv.DictReader(io.StringIO(raw.decode("latin-1")), skipinitialspace=True):
        try:
            out[r["SYMBOL"].strip().upper()] = datetime.strptime(r["DATE OF LISTING"].strip(), "%d-%b-%Y").date()
        except (KeyError, ValueError, AttributeError):
            continue
    return out


def load_day(today: date):
    """{symbol: {"day", "listed", "value"}} of today's shares before the intraday list, or the reason there is none."""
    import builder_data as BD
    import pead_data
    f = BD.DeliveryFile(BD.Builder().root / "nse")
    days = [d for d in f.days() if d < BD.ymd(today)]
    if len(days) < LOOKBACK or days[-1] != BD.ymd(validated_data.previous_trading_day(today)):
        return "no_data:nse_stale"
    status, raw = pead_data._http_get(pead_data.EQUITY_L_URL)
    listed = listing_dates(raw) if status == "ok" else {}
    if len(listed) < 1000:
        return "no_data:listings"
    near = {}
    for s, d in listed.items():
        k = lock_offset(d, today, validated_data.previous_trading_day, next_trading_day)
        if k is not None:
            near[s] = (k, d)
    if not near:
        return {}
    gone = {s for s, (_k, d) in near.items() if BD.ymd(d) not in days}
    if gone:                                                # the listing day itself is not stored: the share cannot be judged
        SPS.logger.warning("[ipo_short] no stored prices of the listing day: {}", ", ".join(sorted(gone)))
        near = {s: x for s, x in near.items() if s not in gone}

    def values(d):
        df = f.read_day(d)
        return {s: float(t) * 1e5 for s, o, c, t in zip(df["symbol"], df["open"], df["close"], df["turnover_lacs"]) if o > 0 and c > 0}
    listing = {d: days.index(BD.ymd(d)) for _k, d in near.values()}
    last, first = [values(d) for d in days[-LOOKBACK:]], {d: values(days[i]) for d, i in listing.items()}
    before = {d: values(days[i - 1]) if i else {} for d, i in listing.items()}      # traded the session before = not a new share
    out = {}
    for s, (k, d) in sorted(near.items()):
        v = [x[s] for x in last if s in x]
        if s not in before[d] and first[d].get(s, 0) >= RB44.B16.IPO_VALUE and v and sum(v) / len(v) >= RB44.LIQUID:
            out[s] = {"day": k, "ex_date": d.isoformat(), "value": round(sum(v) / len(v))}
    return out


class IpoShortAgent(SPS.SplitShortAgent):
    name = "ipo_short"
    ENABLE_SETTING = "validated_ipo_short_enabled"
    SETTING = "ipo_short"
    LAB_FINGERPRINT = LAB_FINGERPRINT
    IN_TAG = "VAL-IPO-IN"
    EXIT_TAG = "VAL-IPO-OUT"
    DAY_KEY = "day_from_lock_end"                  # -1 / 0 / 1; meta "ex_date" = the day of the listing

    @property
    def variant(self) -> str:
        return "A90_S"

    @property
    def LAB_ID(self) -> str:                       # noqa: N802
        return "A90_S"

    @property
    def VERSION(self) -> str:                      # noqa: N802
        return "A90_S/regular_batch44/v1"

    @property
    def LAB_EXPECTATION(self) -> dict:             # noqa: N802
        return LAB_EXPECTATION

    def daily_loss_limit(self) -> float:
        return float(settings.validated_ipo_short_daily_loss_stop) * self._scale()

    def dd_limit(self) -> float:
        return float(settings.validated_ipo_short_dd_kill) * self._scale()

    def max_gross(self) -> float:
        return float(settings.validated_ipo_short_max_gross) * self._scale()

    async def prepare(self) -> dict:
        """Today's shares, kept in the day state ("split_plan", the key split_short's entry reads). Off = nothing is read."""
        ds = self.day_state()
        today = self._today()
        if not self.enabled_by_setting() or not is_trading_day(today):
            return {"prepared": 0, "skipped": "off"}
        if "split_plan" in ds:
            return {"prepared": len(ds["split_plan"])}
        try:
            ev = await asyncio.to_thread(load_day, today)
        except Exception as exc:
            self._error("new listings", exc)
            ev = "no_data:listings"
        if isinstance(ev, str):
            return {"prepared": 0, "skipped": ev}
        ok = await asyncio.to_thread(SPS.mis_list) if ev else set()
        if ev and not ok:
            return {"prepared": 0, "skipped": "no_data:mis_list"}
        for s in sorted(ev):
            if s not in ok:
                self._note("plan", s, "skip", "not_mis")
        ds["split_plan"] = {s: e for s, e in sorted(ev.items()) if s in ok}
        self._save_book()
        SPS.logger.info("[{}] {} share(s) at the end of the 90 days, {} allowed for intraday: {}; not allowed: {}", self.name, len(ev),
                        len(ds["split_plan"]), ", ".join(f"{s} (day {e['day']:+d})" for s, e in ds["split_plan"].items()) or "-",
                        ", ".join(s for s in sorted(ev) if s not in ok) or "-")
        return {"prepared": len(ds["split_plan"])}

    def live_readiness(self) -> dict:
        return {**super().live_readiness(),
                "note": "read-only: a candidate (DSR 0.06) whose profit needs the opening price; the paper run measures the real entry"}
