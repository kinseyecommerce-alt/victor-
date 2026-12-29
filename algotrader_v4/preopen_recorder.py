"""
preopen_recorder.py - records the expected opening prices before 09:15 and compares, every day, the paper trades booked at
the opening price with the trades real orders sent before the opening would have made (owner's request 29 Dec 2026).

WHY: auc_fade, gap_close, gap_half and the builder's 09:15 gap rules pick their shares by the official opening price and
are booked AT it. That price is the result of the exchange's opening auction: a real order has to be in the book BEFORE
it is known. How many of these trades a real order would get was never measured.

THE SESSION since 7 Sep 2026: orders from 09:00; market orders until 09:05, then limit orders only; order entry closes at
a random moment between 09:08 and 09:10; all trades of the auction at one price by 09:12; normal trading from 09:15. The
last safe moment for an order is therefore just before 09:08:00, as a limit order.

WHAT: on a trading day every 30 seconds from 09:00:20 to 09:13:50 one Kite quote request for the shares of the gap
strategies (the builder store's about 225, which contain the 97) and NIFTY 50: expected opening price (Kite fills
ohlc.open with it before the opening), last price, volume, total buy and sell quantity, best bid and ask
-> <root>/<yyyymmdd>.csv (about 0.5 MB a day, gzipped after the close). `quote_ts` is the quote's own time stamp: a time
when it is from today, else the date with it, and such an OLD quote counts as no price. After the last run one log line
says what was recorded.

THE COMPARISON, 15:34 on the same day -> <root>/<yyyymmdd>.json and `[preopen]` log lines. For each agent of AGENTS, both
sides with the agent's OWN rule, guards and present size:
  paper   its picks at the official opening price (what it books; `as_agent` = the same shares it really planned)
  orders  its picks at the expected prices of the last answer before DECIDE_BY (09:07:55), each sent as a limit order at
          the price where the gap is the rule's smallest one: filled at the official opening price when that price is at
          the limit or better, otherwise not filled and cancelled
Every trade then gets the agent's present exit on the day's 1-minute bars (stratlab/regular_batch24.walk, for auc_fade
with its trailing stop when that is on), 0.05 % slippage a side and all costs. `share` = the order's quantity / the
auction's traded quantity (Kite's day volume after the auction, before 09:15).
The builder's shares are recorded with the rest; its rules are not compared.

PLANNED USE, written before the first price was recorded so that it cannot be chosen afterwards: an agent gets an answer
after READY_SESSIONS (30) counted sessions with READY_TRADES (60) paper trades.
  yes            at least 80 % of the paper trades were also made by the orders, the orders kept at least 70 % of the
                 paper profit, and the middle order was at most 10 % of its auction's quantity
  only smaller   the first two hold, the third does not (the size at which it would is shown)
  no             anything else, also when the paper trades themselves lost money
Only one other order rule may then be worked out on the same files, when the answer is "no" because too many trades were
missed: a limit order at the rule's smallest gap for EVERY share whose expected gap is at least half of it. No answer
switches anything on: a strategy that really sends its orders before 09:08 is a new rule with its own paper record, and
only when the owner asks for it.
LIMITS: it assumes that a limit order at or better than the auction's price is filled completely and that our own order
does not move that price (hence `share`). An unfilled order passes into normal trading at 09:15 until it is cancelled; a
fill in those moments is not counted.

SAFETY: off by default (PREOPEN_RECORDER_ENABLED). Reads quotes and minute bars; never places an order, never touches an
agent, a position or the risk settings. Stops writing at MAX_MB (50 MB: about a year).
ROOT: "<dir of PERFORMANCE_FILE>/preopen" (the Railway volume), else ./data/preopen.
"""
from __future__ import annotations

import csv
import functools
import gzip
import json
import os
import shutil
import threading
import time
from datetime import date, datetime, time as dtime, timedelta
from pathlib import Path
from statistics import median
from typing import Optional

import numpy as np
from loguru import logger

import costs
from config import settings
from index_quote_recorder import _read, _used

AGENTS = ("auc_fade", "gap_close", "gap_half")
INDEX = "NIFTY 50"
FIRST, END = dtime(9, 0, 10), dtime(9, 14)                 # a failing request can take 50 s: over before the 09:15:05 entries
LAST_RUN = "09:13:40"                                      # an answer from here on is the morning's last: logged
EARLY = "09:05:00"                                         # until here market orders are accepted
DECIDE_FROM, DECIDE_BY = "09:06:00", "09:07:55"            # an answer in between leaves time to send before 09:08:00
MATCHED = "09:12:00"                                       # the auction's trades are done
MIN_PRICED = 0.8                                           # a day counts with expected prices for this share of the names
SLIP = 0.0005                                              # a side, as the study and the paper account (5 bps)
READY_SESSIONS, READY_TRADES = 30, 60
KEEP_TRADES, KEEP_NET, MAX_SHARE = 0.8, 0.7, 0.10
MAX_MB, MAX_NAMES, MAX_DAYS = 50, 499, 3                   # Kite: 500 instruments a request; days worked out per run
COLS = ("ts", "symbol", "expected", "ltp", "volume", "buy_qty", "sell_qty", "bid", "bid_qty", "ask", "ask_qty", "quote_ts")

_lock = threading.Lock()
_state: dict = {}                                          # names of the running day; the last problem logged


def enabled() -> bool:
    return bool(getattr(settings, "preopen_recorder_enabled", False))


def default_root() -> Path:
    perf = os.getenv("PERFORMANCE_FILE")
    return (Path(perf).parent if perf else Path(__file__).resolve().parent / "data") / "preopen"


# ── data (module level: tests replace these) ─────────────────────────────────────────────────────────────────────
def names() -> list[str]:
    """The shares of the gap strategies and the index, at most what one Kite request takes."""
    import validated_data as VD
    from agents.candidate_gaphalf import universe
    return list(dict.fromkeys([*VD.UNIVERSE, *universe()]))[:MAX_NAMES] + [INDEX]


def closes(day: date) -> dict:
    """{agent: {share: previous close}} as each agent reads them at 09:15:05; {} = its store misses that session."""
    import validated_data as VD
    from agents import candidate_gaphalf as GH
    near = {s: pc for s in VD.UNIVERSE if (pc := VD.prev_close(s, day))} if VD.store_current(day) else {}
    return {"auc_fade": near, "gap_close": near, "gap_half": GH.prev_closes(GH.universe(), day)}


def day_minutes(symbol: str, day: date) -> Optional[dict]:
    from agents import builder_promoted as BP
    return BP.day_minutes(symbol, day)


# ── the comparison ───────────────────────────────────────────────────────────────────────────────────────────────
def read_day(path: Path) -> dict:
    """{time of the answer: {symbol: {"expected", "volume", "old"}}} of a recorded file. An old quote's numbers are 0; a
    line cut short by a restart is left out, and so are the two blocks finish() adds (`official`, `previous`)."""
    out: dict = {}
    for r in _read(path):
        try:
            if r["ts"][2] == ":" and r[COLS[-1]]:
                old = len(r[COLS[-1]]) != 8                 # HH:MM:SS = from today
                out.setdefault(r["ts"], {})[r["symbol"]] = {
                    **{k: 0.0 if old else float(r[k]) for k in ("expected", "volume")}, "old": old}
        except (TypeError, ValueError, KeyError, IndexError):
            continue
    return out


def last_run(snaps: dict, lo: str, hi: str = "24") -> Optional[str]:
    return max((t for t in snaps if lo <= t <= hi), default=None)


def prices(snaps: dict, at: Optional[str]) -> dict:
    """{symbol: expected price} of the answer at `at` ({} = None), the ones without a price left out."""
    return {s: r["expected"] for s, r in (snaps.get(at) or {}).items() if r["expected"] > 0}


def official(day: date, today: date, snaps: dict) -> dict:
    """{symbol: official opening price}: one quote request after the close, else (a day worked out later, no answer) the
    recorded price after the auction."""
    import validated_data as VD
    q = VD.quotes(names()) if day == today else {}
    return {**prices(snaps, last_run(snaps, MATCHED)), **{s: float(x["open"]) for s, x in q.items() if x.get("open")}}


def auction_volume(snaps: dict) -> dict:
    """{symbol: the auction's traded quantity}: the day's volume after the auction. A number that never moved since the
    first run is not today's and is left out."""
    after = last_run(snaps, MATCHED)
    first = snaps.get(min(snaps, default="")) or {}
    return {s: r["volume"] for s, r in (snaps.get(after) or {}).items()
            if r["volume"] > 0 and r["volume"] != (first.get(s) or {}).get("volume")}


def distance(seen: dict, opens: dict) -> Optional[float]:
    """The middle share's distance between the expected and the official opening price, in %."""
    d = [abs(seen[s] / opens[s] - 1) * 100 for s in opens if s in seen and s != INDEX]
    return round(median(d), 3) if d else None


def seen_line(d: dict) -> str:
    """How good the expected prices of a compared day (or of the running morning) were."""
    return (f"{d['runs']} answers; at {d['at']} expected prices for {d['priced']} of {d['shares']} names ({d['old']} quotes "
            f"not from today), the middle share {d['distance']} % from its opening price (just before 09:05: "
            f"{d['distance_early']} %)")


def quality(snaps: dict, opens: dict) -> dict:
    at, shares = last_run(snaps, DECIDE_FROM, DECIDE_BY), {s for r in snaps.values() for s in r} - {INDEX}
    seen = prices(snaps, at)
    return {"runs": len(snaps), "at": at, "shares": len(shares), "priced": len(shares & seen.keys()),
            "old": sum(r["old"] for s, r in (snaps.get(at) or {}).items() if s != INDEX),
            "distance": distance(seen, opens), "distance_early": distance(prices(snaps, last_run(snaps, "09:00", EARLY)), opens)}


def picks(name: str, pcs: dict, at: dict, day: date) -> list:
    """The agent's own trades at these prices: its rule, its guards and its present size, as its 09:15:05 entry."""
    import validated_data as VD
    from agents import candidate_gapclose as GC, candidate_gaphalf as GH, validated_auction as VA
    from agents.strategy_agents import ALL_AGENTS
    from agents.validated_base import plan_side
    a, x = ALL_AGENTS[name], []
    for s, pc in pcs.items():
        i = VA.AuctionInput(s, float(pc), float(at.get(s) or 0))
        if i.auction_px > 0 and plan_side(a._plan_one(i)) and not VD.price_adjusting_actions(s, day) \
                and not a._payout_only(s, day, i.prev_close, i.auction_px):
            x.append(i)
    size = a._scale() * a.alloc_scale()
    if name == "auc_fade":
        plan, _why = VA.plan_auction(x, a.min_gap, VA.A.NOTIONAL * size)
    else:
        plan, _why = GC.plan_gap_close(x, GC.NOTIONAL * size) if name == "gap_close" else GH.plan_gap_half(x, GH.NOTIONAL * size)
    return VA.apply_gross_cap(plan, float(a._setting("max_gross")) * a._scale())[0]


def result(name: str, side: int, qty: int, pc: float, p0: float, bars: Optional[dict], trail: float) -> Optional[float]:
    """Net rupees of one trade entered at the official opening price p0 with the agent's present exit; None without bars."""
    from stratlab import regular_batch24 as RB24
    if not bars:
        return None
    m = np.asarray(bars["tt"], np.int64) - RB24.OPEN_T
    ok = (m >= 0) & (m < RB24.NM)
    ohlc = np.full((4, RB24.NM), np.nan)
    for row, k in zip(ohlc, "ohlc"):
        row[m[ok]] = np.asarray(bars[k], float)[ok]
    ohlc[0][0] = p0
    w = RB24.walk(*ohlc, side, RB24.SHARES[name][2], "RUN" if trail else None, trail / 100,
                  (p0 + pc) / 2 if name == "gap_half" else None)
    if w is None:
        return None
    entry, out = p0 * (1 + side * SLIP), w[1] * (1 - side * SLIP)
    buy, sell = (entry, out) if side > 0 else (out, entry)
    return round(side * (out - entry) * qty - costs.round_trip_cost(buy * qty, sell * qty, "equity_mis"), 2)


def compare(day: date, snaps: dict, opens: dict, pcs_of: dict) -> dict:
    """One recorded day -> what <yyyymmdd>.json holds (module text)."""
    from agents.strategy_agents import ALL_AGENTS
    out = {**quality(snaps, opens), "counted": False, "agents": {}}
    if not opens or not out["priced"] or out["priced"] < MIN_PRICED * out["shares"]:
        out["why"] = "no official opening prices" if not opens else "too few expected prices before 09:08"
        return out
    seen = prices(snaps, out["at"])
    out["counted"], volume = True, auction_volume(snaps)
    bars = functools.lru_cache(maxsize=None)(lambda s: day_minutes(s, day))
    for name in AGENTS:
        a, pcs = ALL_AGENTS[name], pcs_of.get(name)
        if not pcs:                                        # its previous closes were missing: it could not trade either
            continue
        trail = float(getattr(a, "trail", 0.0) or 0.0) if name == "auc_fade" else 0.0
        both: dict = {"trail": trail}
        for kind, px in (("paper", opens), ("orders", seen)):
            both[kind] = []
            for p in picks(name, pcs, px, day):
                pc, p0 = float(pcs[p.symbol]), opens.get(p.symbol, 0.0)
                limit = pc * (1 - p.side * a.min_gap)
                r = {"s": p.symbol, "side": p.side, "qty": p.qty, "gap": round((p.entry_ref / pc - 1) * 100, 3),
                     "open_gap": round((p0 / pc - 1) * 100, 3) if p0 else None,
                     "filled": kind == "paper" or bool(p0 and p.side * (p0 - limit) <= 0)}
                if r["filled"]:
                    r["net"] = result(name, p.side, p.qty, pc, p0, bars(p.symbol), trail)
                    r["share"] = round(p.qty / volume[p.symbol], 4) if volume.get(p.symbol) else None
                both[kind].append(r)
        mine = a._day.get("planned") if a._day.get("date") == day.isoformat() else None
        both["as_agent"] = None if mine is None else ({(s, side) for s, side, _q in mine}
                                                      == {(r["s"], r["side"]) for r in both["paper"]})
        out["agents"][name] = both
    return out


def _made(a: dict, kind: str) -> dict:
    """{(share, side): trade} of one agent's day, the unfilled orders left out."""
    return {(r["s"], r["side"]): r for r in a[kind] if r["filled"]}


# ── all days ─────────────────────────────────────────────────────────────────────────────────────────────────────
def answer(sessions: int, paper: list, made: list, same: int, share: Optional[float]) -> str:
    """The planned use's answer for one agent (module text)."""
    if sessions < READY_SESSIONS or len(paper) < READY_TRADES:
        return f"waiting: {sessions} of {READY_SESSIONS} sessions, {len(paper)} of {READY_TRADES} trades"
    p, o = (sum(r["net"] or 0 for r in x) for x in (paper, made))
    if p <= 0:
        return "no: the paper trades themselves lost money"
    if same < KEEP_TRADES * len(paper):
        return f"no: the orders made only {same} of {len(paper)} paper trades"
    if o < KEEP_NET * p:
        return f"no: the orders kept only {o / p:.0%} of the paper profit"
    if share is None:
        return "open: the auction's quantity is not known"
    return "yes" if share <= MAX_SHARE else f"only smaller: at about {MAX_SHARE / share:.0%} of today's size"


def summarise(days: dict) -> dict:
    """{day: compare()} -> per agent the paper trades against the orders over all counted days, and the answer so far."""
    ok = [days[d] for d in sorted(days) if days[d].get("counted")]
    out = {"days": len(days), "counted": len(ok), "first": min(days, default=None), "last": max(days, default=None), "agents": {}}
    for name in AGENTS:
        mine = [d["agents"][name] for d in ok if name in d["agents"]]
        paper, made = ([r for a in mine for r in _made(a, k).values()] for k in ("paper", "orders"))
        same = sum(len(_made(a, "paper").keys() & _made(a, "orders").keys()) for a in mine)
        shares = [r["share"] for r in made if r.get("share")]
        share = round(median(shares), 4) if shares else None
        out["agents"][name] = {
            "sessions": len(mine), "paper_trades": len(paper), "paper_net": round(sum(r["net"] or 0 for r in paper), 2),
            "orders_sent": sum(len(a["orders"]) for a in mine), "orders_filled": len(made), "same_trades": same,
            "orders_net": round(sum(r["net"] or 0 for r in made), 2), "share_of_auction": share,
            "answer": answer(len(mine), paper, made, same, share)}
    return out


def lines(key: str, day: dict, total: dict) -> list[str]:
    """The `[preopen]` log lines of one worked-out day."""
    out = [f"{key}: {seen_line(day)}{'' if day['counted'] else ' | not counted: ' + day['why']}"]
    for name, a in day["agents"].items():
        paper, made, t = _made(a, "paper"), _made(a, "orders"), total["agents"][name]
        differ = [f"{word} {', '.join(sorted(s for s, _side in d))}" for word, d in
                  (("missed", paper.keys() - made.keys()), ("extra", made.keys() - paper.keys())) if d]
        out.append(f"{key} {name}: on paper {len(paper)} trades Rs {sum(r['net'] or 0 for r in paper.values()):+,.0f}, with "
                   f"orders before 09:08 {len(a['orders'])} sent / {len(made)} filled Rs "
                   f"{sum(r['net'] or 0 for r in made.values()):+,.0f}{' (' + '; '.join(differ) + ')' if differ else ''}"
                   f"{' | NOT the shares the agent planned' if a['as_agent'] is False else ''} | {t['sessions']} sessions: "
                   f"{t['paper_trades']} trades Rs {t['paper_net']:+,.0f} against {t['orders_filled']} (same "
                   f"{t['same_trades']}) Rs {t['orders_net']:+,.0f}, order / auction quantity "
                   f"{'unknown' if t['share_of_auction'] is None else format(t['share_of_auction'], '.1%')} | {t['answer']}")
    return out


# ── files ────────────────────────────────────────────────────────────────────────────────────────────────────────
def load(root: Path) -> dict:
    """{day: compare()} of every day worked out so far (one file a day: a damaged one costs that day only)."""
    out = {}
    for f in sorted(root.glob("*.json")) if root.exists() else []:
        try:
            out[f"{datetime.strptime(f.stem, '%Y%m%d'):%Y-%m-%d}"] = json.loads(f.read_text())
        except ValueError:
            continue
    return out


def _append(f: Path, rows: list) -> None:
    f.parent.mkdir(parents=True, exist_ok=True)
    new = not f.exists()
    with open(f, "a", newline="") as fh:
        csv.writer(fh).writerows([COLS, *rows] if new else rows)


def finish(root: Path, today: date, closed: bool) -> list[str]:
    """Works out every recorded day that is over (`today` once the market closed; at most MAX_DAYS a call, one that fails
    is logged and tried again on the next). Returns the days done."""
    done = []
    for f in sorted(root.glob("*.csv")) if root.exists() else []:
        day = datetime.strptime(f.stem, "%Y%m%d").date()
        if day > today or (day == today and not closed) or len(done) >= MAX_DAYS:
            continue
        try:
            if _finish_day(f, day, today):
                done.append(day.isoformat())
        except Exception as exc:
            logger.warning("[preopen] {} could not be compared: {}", day, exc)
    return done


def _finish_day(f: Path, day: date, today: date) -> bool:
    """One day's comparison -> <yyyymmdd>.json; its official and previous prices are added to the file, which is gzipped.
    False = the minute bars of a trade are missing today: tried again on the next day, then without them."""
    snaps, pcs = read_day(f), closes(day)
    opens = official(day, today, snaps)
    d = compare(day, snaps, opens, pcs)
    if day == today and any(r["net"] is None for a in d["agents"].values() for k in ("paper", "orders")
                            for r in _made(a, k).values()):
        return False
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, separators=(",", ":")))
    os.replace(tmp, f.with_suffix(".json"))
    prev = {**(pcs.get("auc_fade") or {}), **(pcs.get("gap_half") or {})}
    _append(f, [(k, s, px, *[""] * (len(COLS) - 3)) for k, x in (("official", opens), ("previous", prev)) for s, px in x.items()])
    with open(f, "rb") as src, gzip.open(f.with_name(f.name + ".gz"), "wb", compresslevel=6) as dst:
        shutil.copyfileobj(src, dst)
    f.unlink()
    return True


# ── the jobs ─────────────────────────────────────────────────────────────────────────────────────────────────────
def snapshot(now=None, kite=None, root=None, is_td=None) -> dict:
    """One run -> {"skipped": why} or {"rows": n, "at": time of the answer}."""
    if not enabled():
        return {"skipped": "PREOPEN_RECORDER_ENABLED is off"}
    import ist_clock
    now, is_td = (now or ist_clock.now_ist()).replace(tzinfo=None), is_td or ist_clock.is_trading_day
    if not is_td(now.date()) or not FIRST <= now.time() < END:
        return {"skipped": "not the opening session"}
    if not _lock.acquire(blocking=False):
        return {"skipped": "the previous run is still going"}
    try:
        return _snapshot(now, kite, Path(root) if root is not None else default_root())
    finally:
        _lock.release()


def _snapshot(now: datetime, kite, root: Path) -> dict:
    if kite is None:
        from kite_client import kite_client as kite
    if not kite.has_session():
        return {"skipped": "no Kite session"}
    if _used(root) >= MAX_MB << 20:
        return {"skipped": f"{MAX_MB} MB used"}
    if _state.get("day") != now.date():
        _state.update(day=now.date(), names=names())
    t0 = time.monotonic()
    q = kite.quote_kite([f"NSE:{s}" for s in _state["names"]]) or {}
    if not q:
        return {"skipped": "no quotes"}
    at = (now + timedelta(seconds=time.monotonic() - t0)).strftime("%H:%M:%S")      # when an order could be decided
    rows = []
    for key, x in q.items():
        depth, ts = x.get("depth") or {}, str(x.get("timestamp") or "")
        b, a = ((depth.get(k) or [{}])[0] for k in ("buy", "sell"))
        rows.append((at, key.split(":", 1)[1], (x.get("ohlc") or {}).get("open") or 0, x.get("last_price") or 0,
                     x.get("volume") or 0, x.get("buy_quantity") or 0, x.get("sell_quantity") or 0, b.get("price") or 0,
                     b.get("quantity") or 0, a.get("price") or 0, a.get("quantity") or 0,
                     ts[11:19] if ts[:10] == f"{now:%Y-%m-%d}" else ts[:19] or "none"))
    _append(root / f"{now:%Y%m%d}.csv", rows)
    return {"rows": len(rows), "at": at}


def summary(root=None) -> dict:
    return summarise(load(Path(root) if root is not None else default_root()))


def _note(text: str) -> None:
    """Log a problem once: the same text again is silent until a run worked or something else was logged."""
    if _state.get("note") != text:
        _state["note"] = text
        logger.warning("[preopen] {}", text)


def run_snapshot() -> None:
    """Scheduler entry point: never raises."""
    try:
        r = snapshot()
        if "rows" in r:
            _state["note"] = None
            if r["at"] >= LAST_RUN:
                snaps = read_day(default_root() / f"{_state['day']:%Y%m%d}.csv")
                logger.info("[preopen] recorded: {}", seen_line(quality(snaps, prices(snaps, last_run(snaps, MATCHED)))))
        elif r["skipped"] != "not the opening session":
            _note(f"skipped: {r['skipped']}")
    except Exception as exc:
        _note(f"snapshot failed: {exc}")


def run_summary() -> None:
    """Scheduler entry point after the close: never raises."""
    if not enabled():
        return
    try:
        import ist_clock
        now = ist_clock.now_ist().replace(tzinfo=None)
        if not ist_clock.is_trading_day(now.date()):
            return
        root = default_root()
        done = finish(root, now.date(), now.time() >= dtime(15, 30))
        days = load(root)
        total = summarise(days)
        for key in done:
            for text in lines(key, days[key], total):
                logger.info("[preopen] {}", text)
        if not done:
            logger.warning("[preopen] nothing compared: no recorded opening, or a trade's minute bars are not there yet")
    except Exception as exc:
        logger.warning("[preopen] summary failed: {}", exc)
