"""
price_check.py - every share price booked on the last trading day against the exchange's own daily file, each morning.

A share can't have been bought or sold outside the day's lowest and highest price, whatever a quote said at the time. Nobody
compared the two for five weeks: attn_on's purchases of 20 Nov to 3 Dec 2026 were booked 2.4 to 4.2 % under the official close
(ledger_errata.py), four of them under the day's low, and the profit that made was taken for the strategy's.

Checked: exits and entries of the ledger, entries of the positions still open; shares only (the exchange's file has no options).
Named: a price outside the day's low and high (paper slippage and rounding allowed), which can't be, and a trade opened from
15:10 on more than 2 % from the official close, which a fast market can do now and then and an auction book's price always does.
A check only: it orders, corrects and blocks nothing. One `[price-check]` log line a trading day (06:50 IST, platform_scheduler),
an ERROR (= an owner alert when alerts are on) when there is a price to name.
"""
from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Iterable, Optional

from loguru import logger

from config import settings
from validated_data import previous_trading_day

LATE_FROM, NEAR_CLOSE = "15:10", 0.02
SHARES = ("MIS", "CNC")
OWN_DAY = re.compile(r"(?:on |\()(20\d\d)(\d\d)(\d\d)\)?$")      # "...: time on 20261216", "catastrophe stop (20261223)"


def day_prices(day: date) -> Optional[dict]:
    """{symbol: (low, high, official close)} from the data layer's copy of the exchange's daily file (EQ series), None
    without a file of that day."""
    import builder_data as BD
    df = BD.DeliveryFile(BD.Builder().root / "nse").read_day(BD.ymd(day))
    return None if df is None else {s: (float(lo), float(hi), float(c)) for s, lo, hi, c in
                                    zip(df["symbol"], df["low"], df["high"], df["close"])}


def booked(day: date, rows: Iterable[dict], positions: Iterable = ()) -> list[tuple]:
    """[(agent, symbol, "entry" / "exit", price, "HH:MM", day of the price)] of the share trades booked on `day`. The builder
    books a several-day trade the morning after, at the price of the session its rule ended in, and names that session in the
    note: such an exit is that day's price. A row without `opened` (booked before 29 Dec 2026) has only its exit checked; a row
    booked before 09:00 without a day in its note is left out."""
    d, out = day.isoformat(), []
    for r in rows:
        if r.get("exchange") != "NSE" or r.get("product") not in SHARES:
            continue
        t, opened, own = str(r.get("t") or ""), str(r.get("opened") or ""), OWN_DAY.search(str(r.get("note") or ""))
        if t[:10] == d and r.get("exit") and (own or t[11:16] >= "09:00"):
            out.append((r.get("strategy"), r.get("symbol"), "exit", float(r["exit"]), t[11:16], date(*map(int, own.groups())) if own else day))
        if opened[:10] == d and r.get("entry"):
            out.append((r.get("strategy"), r.get("symbol"), "entry", float(r["entry"]), opened[11:16], day))
    for p in positions:
        if p.exchange == "NSE" and p.product in SHARES and str(p.opened)[:10] == d:
            out.append((p.agent, p.symbol, "entry", float(p.entry_px), str(p.opened)[11:16], day))
    return out


def looks_wrong(prices: Iterable[tuple], files: dict, slip_bps: float) -> list[str]:
    """The prices to name, each with its reason. files = {day: day_prices(day)}; a price without a row in its day's file is not judged."""
    tol, bad = (slip_bps + 1) / 1e4, []
    for agent, sym, what, px, at, day in prices:
        lo, hi, close = (files.get(day) or {}).get(sym) or (None,) * 3
        if lo is None:
            continue
        why = ""
        if px < lo * (1 - tol) - 0.01 or px > hi * (1 + tol) + 0.01:
            why = f"the range of {day} was {lo:.2f} - {hi:.2f}"
        elif what == "entry" and at >= LATE_FROM and close > 0 and abs(px / close - 1) > NEAR_CLOSE:
            why = f"{100 * (px / close - 1):+.1f} % from the official close {close:.2f}"
        if why:
            bad.append(f"{agent} {sym} {what} {px:.2f} at {at} ({why})")
    return bad


def run(today: date, rows: Optional[Iterable[dict]] = None, positions: Optional[Iterable] = None) -> dict:
    """The check of yesterday, when yesterday was a trading day (else {}: its session was checked before)."""
    day = previous_trading_day(today)
    if day != today - timedelta(days=1):
        return {}
    if rows is None:
        from performance import performance
        rows = list(performance.trades)
    if positions is None:
        from agents.strategy_agents import ALL_AGENTS
        positions = [p for a in ALL_AGENTS.values() if hasattr(a, "positions") for p in a.positions()]
    prices = booked(day, rows, positions)
    files = {d: day_prices(d) for d in {day, *(p[-1] for p in prices)}}
    if files[day] is None:
        logger.warning("[price-check] {}: {} booked share prices not checked, the exchange's daily file is not there", day, len(prices))
        return {"day": day.isoformat(), "prices": len(prices), "bad": None}
    bad = looks_wrong(prices, files, float(settings.paper_slippage_bps or 0))
    unknown = sum(p[1] not in (files[p[-1]] or {}) for p in prices)
    more = f" ({unknown} not in the file)" if unknown else ""
    if bad:
        logger.error("[price-check] {}: {} of {} booked share prices look wrong{}: {}", day, len(bad), len(prices), more, "; ".join(bad[:15]))
    else:
        logger.info("[price-check] {}: {} booked share prices compared with the exchange's daily file, none looks wrong{}", day, len(prices), more)
    return {"day": day.isoformat(), "prices": len(prices), "bad": bad, "unknown": unknown}
