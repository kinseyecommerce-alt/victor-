"""
ledger_errata.py - corrections of paper trades that were booked at a wrong price: found by rule, made once, never hidden.

closing-auction-2026 (found 29 Dec 2026, when every booked price was compared with the exchange's own daily files)
  From 3 Aug to 4 Dec 2026 normal trading in the F&O shares stopped at 15:15 and the closing auction ran until 15:35; since
  7 Dec normal trading runs to 15:30. attn_on buys at 15:21 at the quote's best offer. In a call auction that offer is no
  price: orders only collect, the lowest one sits at the auction's price limit about 3 % under the market, and every order
  gets the auction's one price - the official close. The paper broker filled the purchases at the offer, 2.4 to 4.2 % under
  the official close, four of them under the day's low, and the next morning's sale turned the difference into profit.
  Right entry = the official close of the purchase day + the paper slippage of the time (5 bps), same quantity, same exit;
  gross, costs and net follow. New purchases cannot repeat it: validated_base.order_touch.

A corrected row keeps every booked value as `<field>_booked` and carries `erratum`; performance.correct keeps the file as it
was. The official closes come from the builder data layer's copy of the exchange's daily files; a row whose close is not
there stays as it is, is named in the log and is tried again at the next start.
"""
from __future__ import annotations

from datetime import date
from typing import Callable, Optional

from loguru import logger

import price_check
from costs import round_trip_cost
from performance import slippage_bps
from validated_data import previous_trading_day

CLOSING_AUCTION = "closing-auction-2026"
AUCTION_FROM, AUCTION_TO = date(2026, 8, 3), date(2026, 12, 4)       # sessions whose closing auction covered 15:21
SLIPPAGE = 0.0005
NOTE = "price corrected: bought at the closing auction's price, not at its lowest offer"


def bought_in_the_auction(row: dict) -> Optional[date]:
    """The purchase day of an attn_on row bought during a closing auction, else None. The agent sells at the next session's
    open, so the purchase day is the session before the exit; a sale missed for a day or more (another exit kind) says
    nothing about it and is left out."""
    if row.get("strategy") != "attn_on" or row.get("side") != "BUY" or row.get("exit_kind") != "normal":
        return None
    day = previous_trading_day(date.fromisoformat(str(row["t"])[:10]))
    return day if AUCTION_FROM <= day <= AUCTION_TO else None


def closing_auction_changes(rows: list[dict], close_of: Callable[[str, date], Optional[float]]) -> tuple[dict, list]:
    """({order id: the right values}, [rows without an official close]) for the rows not yet corrected. Pure."""
    changes, missing = {}, []
    for r in rows:
        day = None if r.get("erratum") or not r.get("oid") else bought_in_the_auction(r)
        if day is None:
            continue
        close = float(close_of(r["symbol"], day) or 0)
        if not close > 0:
            missing.append(f"{r['symbol']} {day}")
            continue
        entry, qty, out = round(close * (1 + SLIPPAGE), 2), float(r["qty"]), float(r["exit"])
        gross = round((out - entry) * qty, 2)
        cost = {k: round_trip_cost(entry * qty, out * qty, k) for k in ("equity_cnc", "future")}
        booked = cost[r.get("cost_kind") or "equity_cnc"]
        changes[r["oid"]] = {"entry": entry, "signal": round(close, 2), "slip_bps": slippage_bps(close, entry, "BUY"),
                             "gross": gross, "cost": booked, "net": round(gross - booked, 2),
                             "cost_cnc": cost["equity_cnc"], "cost_lab_future": cost["future"],
                             "note": "; ".join(x for x in (NOTE, r.get("note")) if x)}
    return changes, missing


def official_close() -> Callable[[str, date], Optional[float]]:
    """(symbol, day) -> the official close in the data layer's copy of the exchange's daily file, None when it has none."""
    days = {}

    def close(symbol: str, day: date) -> Optional[float]:
        if day not in days:
            days[day] = price_check.day_prices(day) or {}
        return days[day].get(symbol, (None,))[-1]

    return close


def apply(ledger=None, close_of: Optional[Callable] = None) -> dict:
    """Make every correction still owed (platform_scheduler, once after a start). Reads the daily file only when a row needs
    it. Returns {"corrected", "net_booked", "net", "missing"}."""
    if ledger is None:
        from performance import performance as ledger
    rows = [r for r in list(ledger.trades) if not r.get("erratum") and bought_in_the_auction(r)]
    out = {"corrected": 0, "net_booked": 0.0, "net": 0.0, "missing": []}
    if not rows:
        return out
    changes, out["missing"] = closing_auction_changes(rows, close_of or official_close())
    done = ledger.correct(CLOSING_AUCTION, changes)
    out.update(corrected=len(done), net_booked=round(sum(r["net_booked"] for r in done), 2),
               net=round(sum(r["net"] for r in done), 2))
    if done:
        logger.warning("[errata] {}: {} attn_on trade(s) corrected from the auction book's offer to the official close: net "
                       "Rs {:+,.2f} -> Rs {:+,.2f}", CLOSING_AUCTION, len(done), out["net_booked"], out["net"])
    if out["missing"]:
        logger.error("[errata] {}: {} trade(s) not corrected, no official close: {}", CLOSING_AUCTION, len(out["missing"]),
                     ", ".join(out["missing"]))
    return out
