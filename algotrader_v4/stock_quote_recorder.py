"""
stock_quote_recorder.py - records the real bid / ask of stock options (owner's request 24 Dec 2026).

WHY: every rule of stratlab/regular_stockopt.py lost at an ASSUMED 1.5 % of slippage a fill; the source had trades, not quotes.
One of them (REGULAR_STOCKOPT.md: selling straddles in the last five sessions before expiry) would break even near 0.8 %. This
job measures the real number, so that a new test can be set up, or the idea dropped.

WHAT: every 5 minutes from 09:20 to 15:15 on a trading day, for each of STOCKS, the call and put of the nearest listed expiry at
the three listed strikes nearest the stock's price: best bid / ask, the average price of selling / buying ONE lot through the
five visible levels, volume and open interest -> <root>/<yyyymmdd>.csv (about 0.5 MB a day). At 15:32 one log line sums up all days.

SAFETY: off by default (STOCK_QUOTE_RECORDER_ENABLED). Reads instruments and quotes (two quote requests a run); never places an
order, never touches an agent, a position or the risk settings. Stops writing at MAX_MB.
ROOT: "<dir of PERFORMANCE_FILE>/stock_quotes" (the Railway volume), else ./data/stock_quotes.
"""
from __future__ import annotations

import csv
import os
import time
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path
from statistics import median

from loguru import logger

from config import settings

# eight most often picked in the study's 2026 baskets, and the two largest stocks it lacked history for
STOCKS = ("SBIN", "ICICIBANK", "INFY", "MARUTI", "TCS", "AXISBANK", "BEL", "BHARTIARTL", "RELIANCE", "HDFCBANK")
STRIKES = 3
MAX_MB = 200
LAST_SESSIONS = 4                 # the study's "last five sessions": 0 .. 4 sessions after today up to expiry
COLS = ("ts", "stock", "spot", "expiry", "left", "strike", "type", "lot", "atm", "bid", "ask", "sell1", "buy1", "ltp", "volume",
        "oi")


def enabled() -> bool:
    return bool(getattr(settings, "stock_quote_recorder_enabled", False))


def default_root() -> Path:
    perf = os.getenv("PERFORMANCE_FILE")
    return (Path(perf).parent if perf else Path(__file__).resolve().parent / "data") / "stock_quotes"


def _date(x) -> date:
    return x.date() if isinstance(x, datetime) else x if isinstance(x, date) else date.fromisoformat(str(x)[:10])


def pick(instruments: list[dict], stock: str, spot: float, day: date) -> list[dict]:
    """CE + PE at the STRIKES listed strikes nearest `spot`, nearest expiry >= day; the first two rows are the ATM strike."""
    rows = [r for r in instruments if r.get("name") == stock and r.get("instrument_type") in ("CE", "PE")
            and r.get("expiry") and _date(r["expiry"]) >= day]
    if not rows or spot <= 0:
        return []
    exp = min(_date(r["expiry"]) for r in rows)
    by = defaultdict(dict)
    for r in rows:
        if _date(r["expiry"]) == exp:
            by[float(r["strike"])][r["instrument_type"]] = r
    ks = sorted((k for k, v in by.items() if len(v) == 2), key=lambda k: (abs(k - spot), k))[:STRIKES]
    return [{**by[k][t], "expiry": exp, "atm": int(i == 0)} for i, k in enumerate(ks) for t in ("CE", "PE")]


def lot_price(levels: list[dict], lot: int) -> float:
    """Average price of trading one lot through the visible levels; 0.0 when they hold less than a lot."""
    left = lot
    paid = 0.0
    for x in levels or []:
        p, q = float(x.get("price") or 0), int(x.get("quantity") or 0)
        if p <= 0 or q <= 0:
            continue
        n = min(left, q)
        paid += n * p
        left -= n
        if left == 0:
            return round(paid / lot, 4)
    return 0.0


def sessions_left(day: date, exp: date, is_td) -> int:
    n, d = 0, day
    while d < exp:
        d += timedelta(days=1)
        n += bool(is_td(d))
    return n


def _used(root: Path) -> int:
    return sum(f.stat().st_size for f in root.glob("*.csv")) if root.exists() else 0


def snapshot(now=None, kite=None, root=None, is_td=None, pause: float = 1.2) -> dict:
    """One run -> {"skipped": why} or {"rows": n, "stocks": n}."""
    if not enabled():
        return {"skipped": "STOCK_QUOTE_RECORDER_ENABLED is off"}
    import ist_clock
    now, is_td = now or ist_clock.now_ist(), is_td or ist_clock.is_trading_day
    now = now.replace(tzinfo=None)
    if not is_td(now.date()) or not (9, 15) <= (now.hour, now.minute) < (15, 30):
        return {"skipped": "market closed"}
    if kite is None:
        from kite_client import kite_client as kite
    if not kite.has_session():
        return {"skipped": "no Kite session"}
    root = Path(root) if root is not None else default_root()
    if _used(root) >= MAX_MB << 20:
        return {"skipped": f"{MAX_MB} MB used"}
    ins = kite.get_instruments("NFO") or []
    spots = kite.quote_kite([f"NSE:{s}" for s in STOCKS]) or {}
    want = {}
    for s in STOCKS:
        px = float((spots.get(f"NSE:{s}") or {}).get("last_price") or 0)
        for r in pick(ins, s, px, now.date()):
            want[f"NFO:{r['tradingsymbol']}"] = (s, px, r)
    if not want:
        return {"skipped": "no contracts or no stock prices"}
    time.sleep(pause)                                                  # Kite: one quote request a second
    q, out, left = kite.quote_kite(list(want)) or {}, [], {}
    for key, (s, px, r) in want.items():
        x = q.get(key)
        if not x:
            continue
        dp, lot, exp = x.get("depth") or {}, int(r.get("lot_size") or 0), r["expiry"]
        b, a = dp.get("buy") or [], dp.get("sell") or []
        if exp not in left:
            left[exp] = sessions_left(now.date(), exp, is_td)
        out.append((now.isoformat(timespec="seconds"), s, px, exp.isoformat(), left[exp], float(r["strike"]),
                    r["instrument_type"], lot, r["atm"], float((b[:1] or [{}])[0].get("price") or 0),
                    float((a[:1] or [{}])[0].get("price") or 0), lot_price(b, lot) if lot else 0.0,
                    lot_price(a, lot) if lot else 0.0, float(x.get("last_price") or 0), int(x.get("volume") or 0),
                    int(x.get("oi") or 0)))
    if not out:
        return {"skipped": "no option quotes"}
    root.mkdir(parents=True, exist_ok=True)
    f = root / f"{now:%Y%m%d}.csv"
    new = not f.exists()
    with open(f, "a", newline="") as fh:
        w = csv.writer(fh)
        if new:
            w.writerow(COLS)
        w.writerows(out)
    return {"rows": len(out), "stocks": len({r[1] for r in out})}


def summary(root=None) -> dict:
    """The ATM contracts' cost of ONE fill in % of the mid price (one lot, average of selling and buying): median and 90th
    percentile over all recorded quotes, for all sessions and for the last five before expiry; "no_lot" = the share of quotes
    whose visible levels cannot fill a lot on both sides (they are not in the medians)."""
    root = Path(root) if root is not None else default_root()
    files = sorted(root.glob("*.csv")) if root.exists() else []
    got, miss, by = {"all": [], "last5": []}, {"all": 0, "last5": 0}, defaultdict(list)
    for f in files:
        with open(f, newline="") as fh:
            for r in csv.DictReader(fh):
                try:
                    if int(r["atm"]) != 1:
                        continue
                    late, s, b = int(r["left"]) <= LAST_SESSIONS, float(r["sell1"]), float(r["buy1"])
                except (TypeError, ValueError, KeyError):              # a line cut short by a restart
                    continue
                ks = ("all", "last5") if late else ("all",)
                if s <= 0 or b < s:
                    for k in ks:
                        miss[k] += 1
                    continue
                c = 100 * (b - s) / (b + s)
                for k in ks:
                    got[k].append(c)
                by[r["stock"]].append(c)
    out = {"days": len(files), "stocks": {s: round(median(v), 2) for s, v in sorted(by.items())}}
    for k, v in got.items():
        n = len(v)
        out[k] = {"quotes": n + miss[k], "median": round(median(v), 2) if n else None,
                  "p90": round(sorted(v)[int(0.9 * (n - 1))], 2) if n else None,
                  "no_lot": round(miss[k] / (n + miss[k]), 3) if n + miss[k] else None}
    return out


def run_snapshot() -> None:
    """Scheduler entry point: never raises."""
    try:
        r = snapshot()
        if "skipped" in r and r["skipped"] != "market closed":
            logger.info("[stock-quotes] skipped: {}", r["skipped"])
    except Exception as exc:
        logger.warning("[stock-quotes] snapshot failed: {}", exc)


def run_summary() -> None:
    if not enabled():
        return
    try:
        logger.info("[stock-quotes] cost of one fill, % of the option price: {}", summary())
    except Exception as exc:
        logger.warning("[stock-quotes] summary failed: {}", exc)
