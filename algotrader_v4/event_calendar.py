"""
event_calendar.py
Guards against trading into earnings, ex-dividend, bonus, splits, and key economic events.
Reduces position size or blocks entry when a significant event is imminent.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, date, timedelta
from typing import Optional

from loguru import logger

from nse_http import nse_client


# ── RBI MPC announcement dates ────────────────────────────────────────────────
# Full FY2025-26 calendar — add future dates as published by RBI.
RBI_DATES: list[str] = [
    "2025-06-04",
    "2025-08-06",
    "2025-10-08",
    "2025-12-05",
    "2026-02-06",
    "2026-04-08",
]

# ── Risk classification ───────────────────────────────────────────────────────
# Ordered from most- to least-critical; first match wins.
_RISK_THRESHOLDS: list[tuple[str, float, float]] = [
    # (risk_level, hours_threshold, size_factor)
    ("CRITICAL", 1.0,   0.0),
    ("HIGH",     4.0,   0.3),
    ("MEDIUM",  24.0,   0.6),
    ("LOW",     48.0,  0.85),
]
_SAFE_RESULT: dict = {
    "risk_level":   "NONE",
    "event_type":   "",
    "hours_until":  float("inf"),
    "size_factor":  1.0,
    "description":  "",
}

# ── Module-level cache ────────────────────────────────────────────────────────
# symbol → list of event dicts: {"event_type": str, "dt": datetime, "description": str}
_event_cache: dict[str, list] = {}
# "MARKET" key holds broad macro events (RBI, budget, etc.) not tied to a single symbol.
_MARKET_KEY = "__MARKET__"
# Price-adjusting corporate actions (split / bonus / demerger / consolidation / capital reduction) by symbol:
# [(ex_date, purpose)], rebuilt on every successful NSE corporate-actions fetch. Kept apart from _event_cache
# (whose CORPORATE_ACTION filter drops consolidations and capital reductions) so that the validated agents can
# exclude a symbol on its ex-date as the lab's adjusted data did (validated_data.price_adjusting_actions).
_price_actions: dict[str, list] = {}
# What a holder of last evening's share keeps apart from this morning's share, by symbol: [(ex_date, "dividend", Rs a
# share | None)], [(ex_date, "rights", (a, b, issue price) | None)] and [(ex_date, "buyback", None)] (None: the exchange's
# text states no amount; a buyback's value depends on how many shares are tendered, known only weeks later).
# Rebuilt with _price_actions. The share's price drops by that much on its ex-date without any news: see entitlement().
_entitlements: dict[str, list] = {}
_loaded_at: Optional[datetime] = None          # IST time of the last successful corporate-actions fetch
_PRICE_ADJUSTING = ("split", "bonus", "demerger", "consolidat", "reduction of capital")


def price_adjusting_actions(symbol: str, d) -> list[str]:
    """Purposes of the price-adjusting corporate actions of `symbol` with ex-date `d` (a date)."""
    return [p for ex, p in _price_actions.get((symbol or "").upper(), []) if ex == d]


def entitlement(symbol: str, d, prev_close: float) -> Optional[float]:
    """Rs a share that leave the price of `symbol` on the morning of `d` because it is the ex-date: cash dividends, plus
    the value of a rights issue (a new for b held at an issue price: prev_close minus the theoretical ex-rights price).
    0.0 = no payout known for that day; None = one is listed but the exchange's text states no amount (always so for a
    buyback)."""
    total = 0.0
    for ex, kind, x in _entitlements.get((symbol or "").upper(), []):
        if ex != d:
            continue
        if x is None:
            return None
        if kind == "dividend":
            total += float(x)
        else:
            a, b, issue = x
            total += max(0.0, a * (float(prev_close) - issue) / (a + b))
    return total


def entitlements_text(d) -> str:
    """The payouts of the ex-date `d` for the log: "IOC Rs 3.00, ABB rights 1:4 @ 50.00, ITC ?" (? = no amount stated)."""
    out = []
    for s in sorted(_entitlements):
        for ex, kind, x in _entitlements[s]:
            if ex == d:
                out.append(f"{s} buyback" if kind == "buyback" else f"{s} ?" if x is None
                           else f"{s} Rs {x:.2f}" if kind == "dividend"
                           else f"{s} rights {x[0]}:{x[1]} @ {x[2]:.2f}")
    return ", ".join(out)


def ca_calendar_loaded() -> bool:
    return _loaded_at is not None


# ── Public API ────────────────────────────────────────────────────────────────

def get_event_risk(symbol: str, current_time: Optional[datetime] = None) -> dict:
    """
    Return an event-risk assessment for *symbol* at *current_time*.

    Never blocks on I/O — reads only the in-process cache.
    Falls back to NONE risk on any error so trading is never blocked
    by a calendar-data issue.
    """
    try:
        now = current_time or datetime.now()
        events = _event_cache.get(symbol, []) + _event_cache.get(_MARKET_KEY, [])
        if not events:
            return dict(_SAFE_RESULT)

        # Find the soonest upcoming event
        min_hours: float = float("inf")
        worst_event: Optional[dict] = None
        for ev in events:
            dt: datetime = ev["dt"]
            delta_hours = (dt - now).total_seconds() / 3600.0
            if -1.0 <= delta_hours < min_hours:   # allow 1h past (event day, pre-open)
                min_hours = delta_hours
                worst_event = ev

        if worst_event is None:
            return dict(_SAFE_RESULT)

        hours = min_hours
        risk_level, size_factor = "NONE", 1.0

        # Results *today* are treated as HIGH regardless of exact time
        if worst_event.get("results_today"):
            risk_level, size_factor = "HIGH", 0.3
        else:
            for level, threshold, factor in _RISK_THRESHOLDS:
                if hours < threshold:
                    risk_level, size_factor = level, factor
                    break

        return {
            "risk_level":  risk_level,
            "event_type":  worst_event.get("event_type", ""),
            "hours_until": round(hours, 2),
            "size_factor": size_factor,
            "description": worst_event.get("description", ""),
        }
    except Exception as exc:
        logger.debug("[events] get_event_risk error {}: {}", symbol, exc)
        return dict(_SAFE_RESULT)



def has_results_today(symbol: str) -> bool:
    """Return True if *symbol* has earnings / annual results scheduled for today."""
    today = date.today()
    for ev in _event_cache.get(symbol, []):
        if ev.get("results_today") and ev["dt"].date() == today:
            return True
    return False


async def refresh_calendar() -> None:
    """
    Fetch NSE corporate actions (next 7 days) and the NSE event calendar,
    then rebuild *_event_cache*.

    Designed to be called once daily at 09:05 AM IST via the platform scheduler.
    Never raises — all errors are caught and logged so the system keeps running.
    """
    logger.info("[events] refreshing event calendar...")
    try:
        await asyncio.gather(
            _fetch_corporate_actions(),
            _fetch_event_calendar(),
            return_exceptions=True,
        )
        _inject_rbi_dates()
        logger.info(
            "[events] calendar loaded — {} symbols cached",
            sum(1 for k in _event_cache if k != _MARKET_KEY),
        )
        from ist_clock import now_ist
        logger.info("[events] ex-dividend / ex-rights today: {}", entitlements_text(now_ist().date())[:1500] or "none")
    except Exception as exc:
        logger.warning("[events] refresh_calendar top-level error: {}", exc)


# ── Internal helpers ──────────────────────────────────────────────────────────

async def _fetch_corporate_actions() -> None:
    today    = date.today()
    to_date  = today + timedelta(days=7)
    from_str = today.strftime("%d-%m-%Y")
    to_str   = to_date.strftime("%d-%m-%Y")

    url = (
        "https://www.nseindia.com/api/corporates-corporateActions"
        f"?index=equities&from_date={from_str}&to_date={to_str}"
    )

    data = None
    try:
        data = await nse_client.get(url)
    except Exception as exc:
        logger.warning("[events] corporate actions fetch error: {}", exc)
    if not data or not isinstance(data, list):
        # NSE's site often refuses this client from a cloud address. The builder data layer stores the SAME feed
        # (quarterly windows, the open ones re-fetched on every archive run): use its copy when it is recent.
        data = _stored_corporate_actions(today, to_date)
        if data is None:
            logger.debug("[events] corporate actions: empty or non-list response, no recent stored copy")
            return
        logger.info("[events] corporate actions from the data layer's stored copy ({} rows in the window)", len(data))
    try:
        _parse_corporate_actions(data)
    except Exception as exc:
        logger.warning("[events] corporate actions parse error: {}", exc)


CA_COPY_MAX_AGE_DAYS = 3        # a stored copy fetched longer ago than this does not count as a loaded calendar


def _stored_corporate_actions(today: date, to_date: date, root=None) -> Optional[list]:
    """The rows of the builder data layer's stored corporate-action feed with an ex-date in [today, to_date], or None
    when there is no copy of every quarter the window touches fetched within CA_COPY_MAX_AGE_DAYS. Read-only."""
    try:
        import gzip
        import json
        import builder_data as BD
        b = BD.Builder(root) if root is not None else BD.Builder()
        windows = (b.state() or {}).get("windows") or {}
        oldest = int((today - timedelta(days=CA_COPY_MAX_AGE_DAYS)).strftime("%Y%m%d"))
        rows: list = []
        for _s, _e, tag in BD.Builder.quarters(today, to_date):
            rec = windows.get(f"ca:{tag}") or {}
            path = b.flow / "raw" / "ca" / f"{tag}.json.gz"
            if rec.get("status") != "ok" or int(rec.get("at", 0)) < oldest or not path.exists():
                return None
            part = json.loads(gzip.decompress(path.read_bytes()))
            if not isinstance(part, list):
                return None
            rows.extend(part)
        out = []
        for r in rows:
            dt = _parse_dmy((r.get("exDate") or "").strip())
            if dt is not None and today <= dt.date() <= to_date:
                out.append(r)
        return out
    except Exception as exc:
        logger.debug("[events] stored corporate actions unavailable: {}", exc)
        return None


def _parse_entitlements(data: list) -> dict[str, list]:
    """The cash dividends, rights issues and buybacks of the feed, read by the lab's own parser
    (builder_data.lab_ca_parser)."""
    from builder_data import lab_ca_parser
    parse = lab_ca_parser()
    out: dict[str, list] = {}
    seen = set()
    for item in data:
        sym = (item.get("symbol") or "").strip().upper()
        subject = " ".join((item.get("purpose") or item.get("subject") or "").split())
        dt = _parse_dmy((item.get("exDate") or "").strip())
        if not sym or dt is None or (item.get("series") or "EQ") not in ("EQ", "BE", "BZ"):
            continue
        ex = dt.date()
        if (sym, ex, subject) in seen:                    # the stored copy may list one row twice
            continue
        seen.add((sym, ex, subject))
        for c in parse(subject):
            if c["kind"] == "dividend":
                amount = c.get("dividend")
                out.setdefault(sym, []).append((ex, "dividend", float(amount) if amount else None))
            elif c["kind"] == "rights":
                terms = None
                try:
                    if c.get("ratio_a") and c.get("ratio_b") and c.get("rights_premium") is not None:
                        terms = (int(c["ratio_a"]), int(c["ratio_b"]),
                                 float(c["rights_premium"]) + float(item.get("faceVal")))
                except (TypeError, ValueError):           # no face value: the issue price is not known
                    terms = None
                out.setdefault(sym, []).append((ex, "rights", terms))
            elif c["kind"] == "buyback":                     # a tender offer above the market: the right to it leaves too
                out.setdefault(sym, []).append((ex, "buyback", None))
    return out


def _parse_corporate_actions(data: list) -> None:
    """Parse the NSE corporate-actions response and insert events into the cache."""
    global _price_actions, _entitlements, _loaded_at
    pa: dict[str, list] = {}
    for item in data:
        sym = (item.get("symbol") or "").strip().upper()
        purpose = (item.get("purpose") or item.get("subject") or "").strip()
        dt = _parse_dmy((item.get("exDate") or "").strip())
        if sym and dt is not None and any(k in purpose.lower() for k in _PRICE_ADJUSTING):
            pa.setdefault(sym, []).append((dt.date(), purpose))
    _price_actions = pa
    try:
        _entitlements = _parse_entitlements(data)
    except Exception as exc:                              # never in the way of the split / bonus list above
        _entitlements = {}
        logger.warning("[events] dividends and rights not readable: {}", exc)
    try:
        from ist_clock import now_ist
        _loaded_at = now_ist()
    except Exception:
        _loaded_at = datetime.now()
    today_date = date.today()
    for item in data:
        symbol  = (item.get("symbol") or "").strip().upper()
        purpose = (item.get("purpose") or item.get("subject") or "").strip()
        ex_date_str = (item.get("exDate") or "").strip()
        if not symbol or not purpose:
            continue

        event_dt = _parse_dmy(ex_date_str)
        if event_dt is None:
            continue

        # Classify event importance
        purpose_lower = purpose.lower()
        is_results = any(kw in purpose_lower for kw in (
            "annual results", "quarterly results", "financial results",
            "board meeting", "earnings",
        ))
        is_corporate = any(kw in purpose_lower for kw in (
            "dividend", "bonus", "split", "rights", "buyback", "demerger",
            "consolidat", "reduction of capital",
        ))
        if not (is_results or is_corporate):
            continue

        results_today = is_results and event_dt.date() == today_date

        ev = {
            "event_type":    "RESULTS" if is_results else "CORPORATE_ACTION",
            "dt":            event_dt,
            "description":   f"{purpose} (ex-date {ex_date_str})",
            "results_today": results_today,
        }
        _event_cache.setdefault(symbol, []).append(ev)


async def _fetch_event_calendar() -> None:
    url = "https://www.nseindia.com/api/event-calendar"
    try:
        data = await nse_client.get(url)
        if not data or not isinstance(data, list):
            logger.debug("[events] event-calendar: empty or non-list response")
            return
        _parse_event_calendar(data)
    except Exception as exc:
        logger.warning("[events] event-calendar fetch error: {}", exc)


def _parse_event_calendar(data: list) -> None:
    """Parse the NSE event-calendar response."""
    today_date = date.today()
    for item in data:
        symbol  = (item.get("symbol") or "").strip().upper()
        purpose = (item.get("purpose") or "").strip()
        date_str = (item.get("date") or "").strip()
        if not symbol or not purpose:
            continue

        event_dt = _parse_iso_or_dmy(date_str)
        if event_dt is None:
            continue

        purpose_lower = purpose.lower()
        is_results = any(kw in purpose_lower for kw in (
            "results", "earnings", "financial", "board meeting",
        ))
        if not is_results:
            continue

        results_today = event_dt.date() == today_date

        ev = {
            "event_type":    "RESULTS",
            "dt":            event_dt,
            "description":   f"{purpose} ({date_str})",
            "results_today": results_today,
        }
        _event_cache.setdefault(symbol, []).append(ev)


def _inject_rbi_dates() -> None:
    """Add hard-coded RBI MPC dates as MARKET-wide HIGH-risk events."""
    macro_events: list[dict] = _event_cache.get(_MARKET_KEY, [])
    # Clear stale RBI entries before re-injecting
    macro_events = [e for e in macro_events if e.get("event_type") != "RBI_MPC"]

    today = date.today()
    for date_str in RBI_DATES:
        try:
            ev_date = datetime.strptime(date_str, "%Y-%m-%d")
            if ev_date.date() >= today:
                macro_events.append({
                    "event_type":    "RBI_MPC",
                    "dt":            ev_date,
                    "description":   f"RBI MPC policy announcement ({date_str})",
                    "results_today": ev_date.date() == today,
                })
        except ValueError:
            logger.debug("[events] bad RBI date: {}", date_str)

    _event_cache[_MARKET_KEY] = macro_events


# ── Date parsing utilities ────────────────────────────────────────────────────

def _parse_dmy(s: str) -> Optional[datetime]:
    """Parse an NSE ex-date: DD-Mon-YYYY (what the corporate-actions feed sends, e.g. 03-Jan-2012) or DD-MM-YYYY.
    Returns None on failure."""
    for fmt in ("%d-%b-%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(s.strip(), fmt)
        except (ValueError, AttributeError):
            continue
    return None


def _parse_iso_or_dmy(s: str) -> Optional[datetime]:
    """Try ISO YYYY-MM-DD first, then DD-MM-YYYY."""
    if not s:
        return None
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(s.strip(), fmt)
        except ValueError:
            continue
    return None


__all__ = ["get_event_risk", "has_results_today", "refresh_calendar", "RBI_DATES"]
