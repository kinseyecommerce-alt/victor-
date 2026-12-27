"""
index_quote_recorder.py - records the real bid / ask of NIFTY options (owner's request 27 Dec 2026).

WHY: every option rule of the regular studies was tested with an ASSUMED cost of 1 % of the option's price on every
fill, at least Rs 0.05 (stratlab/regular_opt_engine.haircut). Nobody measured it. In those tests it is the largest
cost, about twice all taxes and brokerage for the typical rule, and it alone decides the every-day option-selling
rules: 1 of 25 makes money with it, 22 would at a quarter of it. This job measures the real number.

WHAT: every minute from 09:15 to 15:29 on a trading day, at second 50 (no agent job starts at that second): the call
and the put of NIFTY's nearest listed expiry at the STRIKES (33) listed strikes nearest the index: best bid / ask and
their quantities, the average price of selling / buying ONE lot and BIG_LOTS (10) lots through the five visible
levels, last price, volume, open interest -> <root>/<yyyymmdd>.csv (about 2.7 MB a day). After the close (15:33) each
finished day is summed into <root>/digest.json, its file is gzipped (0.6 MB or less) and one log line gives the cost
of one fill over all days.

THE NUMBER: cost of ONE fill in % of the option's price = (buy1 - sell1) / (buy1 + sell1) x 100: half the gap between
buying and selling one lot, against the middle. Cells: day type (expiry = the contract expires today, other) / time
(open before 09:30, mid, late from 15:00) / price band of the middle (PRICE_BANDS), and the at-the-money strike on its
own. Only quotes from 09:19 to 15:25, the minutes the rules trade in.

PLANNED USE, written before the first quote was recorded so that the number cannot be picked afterwards: once 30
sessions with 6 expiry days are recorded, a re-test of the option rules ALREADY tested (no new rule, the same judge)
may replace the 1 % by the MEAN cost of the quote's cell (day type / time / price band; a cell with fewer than 2,000
quotes keeps the 1 %), with the cell's 90th percentile as the stress run. Once, only when the owner asks for it, and
every re-tested rule is a new trial in the lab's count N.
LIMITS of the number: it is the cost of crossing the visible book with one lot at second 50 of a minute. It says
nothing about a stop order in a fast market, and it covers NIFTY only (not BANKNIFTY, SENSEX or stock options).

SAFETY: off by default (INDEX_QUOTE_RECORDER_ENABLED). Reads instruments and quotes (one quote request a run, two on
the first run of a day; after a failed run the next BACKOFF runs are skipped); never places an order, never touches
an agent, a position or the risk settings. Stops writing at MAX_MB (100 MB: about 150 sessions).
ROOT: "<dir of PERFORMANCE_FILE>/index_quotes" (the Railway volume), else ./data/index_quotes.
"""
from __future__ import annotations

import csv
import gzip
import json
import os
import threading
import time
from collections import defaultdict
from datetime import date
from pathlib import Path

from loguru import logger

from config import settings
from stock_quote_recorder import _date, lot_price, sessions_left

UNDERLYING, SPOT = "NIFTY", "NSE:NIFTY 50"
STRIKES = 33                      # the at-the-money strike and 16 listed strikes on each side
BIG_LOTS = 10
MAX_MB = 100
BACKOFF = 5                       # runs skipped after a failed one
MAX_DIGEST = 3                    # finished days summed and gzipped per summary run (normally one)
SUM_FROM, SUM_TO = "09:19:00", "15:26:00"
PRICE_BANDS = ((5.0, "<5"), (20.0, "5-20"), (50.0, "20-50"), (100.0, "50-100"), (200.0, "100-200"), (float("inf"), "200+"))
TICK = 0.05
LAB_MIN, LAB_PCT = 0.05, 0.01     # regular_opt_engine.haircut: max(0.05, 1 % of the price) on every fill
READY_SESSIONS, READY_EXPIRIES, READY_QUOTES = 30, 6, 2000
COLS = ("ts", "spot", "expiry", "left", "strike", "type", "lot", "atm", "bid", "ask", "bq", "aq", "sell1", "buy1", "sellN",
        "buyN", "ltp", "volume", "oi")

_lock = threading.Lock()
_state: dict = {}                 # day, expiry, chain, spot, left of the running day; wait = runs still to skip


def enabled() -> bool:
    return bool(getattr(settings, "index_quote_recorder_enabled", False))


def default_root() -> Path:
    perf = os.getenv("PERFORMANCE_FILE")
    return (Path(perf).parent if perf else Path(__file__).resolve().parent / "data") / "index_quotes"


# ── pure parts ───────────────────────────────────────────────────────────────────────────────────────────────────
def chain_of(instruments: list[dict], name: str, day: date):
    """(expiry, [(strike, call, put), ...] ascending) of the nearest listed expiry >= day; (None, []) without one."""
    rows = [r for r in instruments if r.get("name") == name and r.get("instrument_type") in ("CE", "PE")
            and r.get("expiry") and _date(r["expiry"]) >= day]
    if not rows:
        return None, []
    exp = min(_date(r["expiry"]) for r in rows)
    by = defaultdict(dict)
    for r in rows:
        if _date(r["expiry"]) == exp:
            by[float(r["strike"])][r["instrument_type"]] = r
    return exp, [(k, v["CE"], v["PE"]) for k, v in sorted(by.items()) if len(v) == 2]


def pick(chain: list, spot: float, n: int = STRIKES) -> list:
    """The n strikes of `chain` nearest `spot` (ties: the lower strike), ascending."""
    return sorted(sorted(chain, key=lambda x: (abs(x[0] - spot), x[0]))[:n]) if spot > 0 else []


def band_of(px: float) -> str:
    return next(name for top, name in PRICE_BANDS if px < top)


def time_of(ts: str) -> str:
    return "open" if ts < "09:30" else "late" if ts >= "15:00" else "mid"


def _bin(c: float) -> str:
    """The histogram key of a cost in %: steps of 0.01 below 0.5, 0.05 below 2, 0.5 below 20, then one last bin."""
    step = 0.01 if c < 0.5 else 0.05 if c < 2 else 0.5
    return "20" if c >= 20 else f"{round(round(c / step) * step, 2):g}"


def _cells(left: int, ts: str, mid: float, atm: bool) -> list[str]:
    head = f"{'expiry' if left == 0 else 'other'}/{time_of(ts)}"
    return [f"{head}/{band_of(mid)}"] + ([f"{head}/atm"] if atm else [])


def digest_rows(rows) -> dict:
    """One day's rows (dicts of COLS) -> {"left", "rows", "cells": {cell: {"n", "no_lot", "s", "h", "lab", "t1", "nb",
    "sb"}}}: quotes, quotes whose visible levels cannot fill a lot on both sides (not in the sums), sum and histogram
    of the one-lot cost in %, sum of the lab's assumed cost in % for the same quotes, quotes one tick wide, and count
    and sum of the BIG_LOTS cost."""
    out, n, left = {}, 0, None
    for r in rows:
        try:
            ts, lf, atm = str(r["ts"]), int(r["left"]), int(r["atm"]) == 1
            s, b, sn, bn = float(r["sell1"]), float(r["buy1"]), float(r["sellN"]), float(r["buyN"])
            bid, ask = float(r["bid"]), float(r["ask"])
        except (TypeError, ValueError, KeyError):                      # a line cut short by a restart
            continue
        n += 1
        left = lf if left is None else left
        if not SUM_FROM <= ts < SUM_TO:
            continue
        ok = s > 0 and b >= s
        mid = (s + b) / 2 if ok else (bid + ask) / 2 if bid > 0 and ask >= bid else 0.0
        if mid <= 0:
            continue                                                   # no two-sided market at all: not a quote
        for key in _cells(lf, ts, mid, atm):
            c = out.setdefault(key, {"n": 0, "no_lot": 0, "s": 0.0, "h": {}, "lab": 0.0, "t1": 0, "nb": 0, "sb": 0.0})
            c["n"] += 1
            if not ok:
                c["no_lot"] += 1
                continue
            cost = 100 * (b - s) / (b + s)
            c["s"] += cost
            c["h"][_bin(cost)] = c["h"].get(_bin(cost), 0) + 1
            c["lab"] += 100 * max(LAB_MIN, LAB_PCT * mid) / mid
            c["t1"] += b - s <= TICK + 1e-9
            if sn > 0 and bn >= sn:
                c["nb"] += 1
                c["sb"] += 100 * (bn - sn) / (bn + sn)
    for c in out.values():
        c.update(s=round(c["s"], 4), lab=round(c["lab"], 4), sb=round(c["sb"], 4))
    return {"left": left, "rows": n, "cells": out}


def _pct(h: dict, q: float):
    """The q-quantile of a histogram {bin: count} (the bin's own value)."""
    tot = sum(h.values())
    if not tot:
        return None
    need, run = q * (tot - 1), 0
    for k in sorted(h, key=float):
        run += h[k]
        if run > need:
            return float(k)
    return None


def summarise(digest: dict) -> dict:
    """All days of a digest {day: digest_rows()} -> {"days", "expiry_days", "first", "last", "ready", "cells": {cell:
    {"quotes", "mean", "median", "p90", "lab", "one_tick", "no_lot", "big", "usable"}}}: costs of one fill in % of the
    option's price (lab = what the tests assumed for the same quotes, big = the mean for BIG_LOTS lots, None when the
    visible levels never held them); `ready` / `usable` = the planned use's minimum history / quotes are there."""
    days = sorted(d for d, v in digest.items() if isinstance(v, dict) and v.get("rows"))
    tot: dict = {}
    for d in days:
        for key, c in (digest[d].get("cells") or {}).items():
            t = tot.setdefault(key, {"n": 0, "no_lot": 0, "s": 0.0, "h": {}, "lab": 0.0, "t1": 0, "nb": 0, "sb": 0.0})
            for k in ("n", "no_lot", "s", "lab", "t1", "nb", "sb"):
                t[k] += c.get(k, 0)
            for b, m in (c.get("h") or {}).items():
                t["h"][b] = t["h"].get(b, 0) + m
    cells = {}
    for key in sorted(tot):
        t = tot[key]
        m = t["n"] - t["no_lot"]
        cells[key] = {"quotes": t["n"], "mean": round(t["s"] / m, 3) if m else None, "median": _pct(t["h"], 0.5),
                      "p90": _pct(t["h"], 0.9), "lab": round(t["lab"] / m, 3) if m else None,
                      "one_tick": round(t["t1"] / m, 3) if m else None,
                      "no_lot": round(t["no_lot"] / t["n"], 3) if t["n"] else None,
                      "big": round(t["sb"] / t["nb"], 3) if t["nb"] else None, "usable": m >= READY_QUOTES}
    exp = sum(1 for d in days if digest[d].get("left") == 0)
    return {"days": len(days), "expiry_days": exp, "first": days[0] if days else None, "last": days[-1] if days else None,
            "ready": len(days) >= READY_SESSIONS and exp >= READY_EXPIRIES, "cells": cells}


def log_line(s: dict) -> dict:
    """The summary, short enough for one log line: cell -> [quotes, mean, median, p90, lab]."""
    return {**{k: s[k] for k in ("days", "expiry_days", "first", "last", "ready")},
            "cells [quotes, mean %, median %, p90 %, lab %]": {
                k: [c["quotes"], c["mean"], c["median"], c["p90"], c["lab"]] for k, c in s["cells"].items()}}


# ── files ────────────────────────────────────────────────────────────────────────────────────────────────────────
def _used(root: Path) -> int:
    return sum(f.stat().st_size for f in root.iterdir() if f.is_file()) if root.exists() else 0


def _read(path: Path):
    with (gzip.open(path, "rt", newline="") if path.suffix == ".gz" else open(path, newline="")) as fh:
        yield from csv.DictReader(fh)


def load_digest(root: Path) -> dict:
    try:
        d = json.loads((root / "digest.json").read_text())
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def _save_digest(root: Path, digest: dict) -> None:
    tmp = root / "digest.json.tmp"
    tmp.write_text(json.dumps(digest, separators=(",", ":"), sort_keys=True))
    os.replace(tmp, root / "digest.json")


def finish_days(root: Path, today: date, closed: bool, limit: int = MAX_DIGEST) -> list[str]:
    """Sum every finished day that is not in the digest yet (a day is finished when it is before `today`, or `today`
    once the market closed) and gzip its file; at most `limit` days a call, oldest first. Returns the days done."""
    if not root.exists():
        return []
    digest, done = load_digest(root), []
    last = today.strftime("%Y%m%d")
    files = {}
    for f in sorted(root.glob("*.csv")) + sorted(root.glob("*.csv.gz")):
        files[f.name[:8]] = f if f.suffix == ".csv" else files.get(f.name[:8], f)     # the open file wins
    for day in sorted(files):
        f = files[day]
        if len(done) >= limit or day > last or (day == last and not closed):
            continue
        key = f"{day[:4]}-{day[4:6]}-{day[6:]}"
        if key in digest and f.suffix == ".gz":
            continue
        digest[key] = digest_rows(_read(f))
        _save_digest(root, digest)
        if f.suffix == ".csv":
            tmp = root / (f.name + ".gz.tmp")
            with open(f, "rb") as src, gzip.open(tmp, "wb", compresslevel=6) as dst:
                while chunk := src.read(1 << 20):
                    dst.write(chunk)
            os.replace(tmp, root / (f.name + ".gz"))
            f.unlink()
        done.append(key)
    return done


# ── the minute job ───────────────────────────────────────────────────────────────────────────────────────────────
def snapshot(now=None, kite=None, root=None, is_td=None, pause: float = 1.2) -> dict:
    """One run -> {"skipped": why} or {"rows": n, "requests": n}."""
    if not enabled():
        return {"skipped": "INDEX_QUOTE_RECORDER_ENABLED is off"}
    import ist_clock
    now, is_td = now or ist_clock.now_ist(), is_td or ist_clock.is_trading_day
    now = now.replace(tzinfo=None)
    if not is_td(now.date()) or not (9, 15) <= (now.hour, now.minute) < (15, 30):
        return {"skipped": "market closed"}
    if not _lock.acquire(blocking=False):
        return {"skipped": "the previous run is still going"}
    try:
        if _state.get("wait", 0) > 0:
            _state["wait"] -= 1
            return {"skipped": "waiting after a failed run"}
        try:
            return _snapshot(now, kite, Path(root) if root is not None else default_root(), is_td, pause)
        except Exception:
            _state["wait"] = BACKOFF
            raise
    finally:
        _lock.release()


def _snapshot(now, kite, root: Path, is_td, pause: float) -> dict:
    if kite is None:
        from kite_client import kite_client as kite
    if not kite.has_session():
        return {"skipped": "no Kite session"}
    if _used(root) >= MAX_MB << 20:
        return {"skipped": f"{MAX_MB} MB used"}
    day, requests = now.date(), 1
    if _state.get("day") != day:                                       # the first run of a day (or after a restart)
        exp, chain = chain_of(kite.get_instruments("NFO") or [], UNDERLYING, day)
        if not chain:
            return {"skipped": "no contracts"}
        spot = float(((kite.quote_kite([SPOT]) or {}).get(SPOT) or {}).get("last_price") or 0)
        if spot <= 0:
            return {"skipped": "no index price"}
        _state.update(day=day, expiry=exp, chain=chain, spot=spot, left=sessions_left(day, exp, is_td))
        requests = 2
        time.sleep(pause)                                              # Kite: one quote request a second
    picks = pick(_state["chain"], _state["spot"])
    want = {f"NFO:{r['tradingsymbol']}": (k, r) for k, ce, pe in picks for r in (ce, pe)}
    q = kite.quote_kite([SPOT, *want]) or {}
    spot = float((q.get(SPOT) or {}).get("last_price") or 0) or _state["spot"]
    _state["spot"] = spot
    atm = min((k for k, _c, _p in picks), key=lambda k: (abs(k - spot), k))
    ts, exp, left, out = now.strftime("%H:%M:%S"), _state["expiry"].isoformat(), _state["left"], []
    for key, (k, r) in want.items():
        x = q.get(key)
        if not x:
            continue
        dp, lot = x.get("depth") or {}, int(r.get("lot_size") or 0)
        b, a = dp.get("buy") or [], dp.get("sell") or []
        b0, a0 = (b[:1] or [{}])[0], (a[:1] or [{}])[0]
        out.append((ts, spot, exp, left, int(k) if k == int(k) else k, r["instrument_type"], lot, int(k == atm),
                    float(b0.get("price") or 0), float(a0.get("price") or 0), int(b0.get("quantity") or 0),
                    int(a0.get("quantity") or 0), lot_price(b, lot) if lot else 0.0, lot_price(a, lot) if lot else 0.0,
                    lot_price(b, lot * BIG_LOTS) if lot else 0.0, lot_price(a, lot * BIG_LOTS) if lot else 0.0,
                    float(x.get("last_price") or 0), int(x.get("volume") or 0), int(x.get("oi") or 0)))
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
    return {"rows": len(out), "requests": requests}


def summary(root=None) -> dict:
    root = Path(root) if root is not None else default_root()
    return summarise(load_digest(root))


def _note(text: str) -> None:
    """Log a skip / failure once: the same text again is silent until something else was logged or a run worked."""
    if _state.get("note") != text:
        _state["note"] = text
        logger.warning("[index-quotes] {}", text)


def run_snapshot() -> None:
    """Scheduler entry point: never raises."""
    try:
        r = snapshot()
        if "rows" in r:
            _state["note"] = None
        elif r["skipped"] not in ("market closed", "waiting after a failed run"):
            _note(f"skipped: {r['skipped']}")
    except Exception as exc:
        _note(f"snapshot failed: {exc}")


def run_summary() -> None:
    if not enabled():
        return
    try:
        import ist_clock
        now = ist_clock.now_ist().replace(tzinfo=None)
        if not ist_clock.is_trading_day(now.date()):
            return
        root = default_root()
        done = finish_days(root, now.date(), (now.hour, now.minute) >= (15, 30))
        logger.info("[index-quotes] days summed {}; cost of one fill, % of the option price: {}", done,
                    log_line(summary(root)))
    except Exception as exc:
        logger.warning("[index-quotes] summary failed: {}", exc)
