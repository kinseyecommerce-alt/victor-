"""
stratlab/regular_batch24.py - regular batch 24 (owner's question 29 Dec 2026: "what's the issue to implement trailing Stop automated
to grab profit"): does a TRAILING STOP earn more than the exit each strategy the app trades has now? Research only: nothing here
trades, and no agent reads it.

QUESTION  same entries, sizes and time limits; only the exit changes. Every version is compared with the strategy's present exit on the
          same days.
DATA (none of it committed)
  shares   Hugging Face xxparthparekhxx/indian-stock-market-minute-data (MIT): 1-minute bars 3 Jan 2022 .. 13 Nov 2026, adjusted for
           splits and bonuses, and its daily India VIX; today's NIFTY 200 list; the exchange's list of splits and bonuses; the broker's
           list of shares it allows for intraday. Checked before any result: 1,200 sessions, no share missing; the 09:15 open is the daily
           file's open in 95 % of the trades; in the others (Vedanta, HPCL, Tata Steel, IOC .. until Sep 2024) the source has also taken one
           large 2024 dividend off the earlier prices, so percentages there are too large by a 23rd in the median, a ninth at most
  options  regular_opt_engine's 1-minute bars (Hugging Face): NIFTY 24 May 2021 .. 2 Jul 2026, SENSEX Aug 2023 .. 2 Jul 2026
PRE-REGISTERED (fixed in this file and committed before any result was computed; do not tune to results).
A. SHARES (gap g = 09:15 open / the last close of the calendar's previous session - 1; both sessions with >= 200 bars; fade = against g)
  auc_fade     97 NIFTY 100 shares, 2 % < |g| <= 20 %, the 10 largest a day, in at the 09:15 open, out at the 09:20 open; Rs 50 L
  gap_half     today's NIFTY 200 and those 97, 2-8 %, 10 a day, target half the gap, else out at the 09:30 open; Rs 5 L
  gap_close    the 97, 3-8 %, 10 a day, out at the 15:15 open; Rs 1 L
  split_short  short at the 09:15 open on each of the five sessions after a split or bonus (factor 1.5, 2, 3, 4, 5, 10; Rs 5 crore
               traded on its first session; allowed for intraday today), out at the 15:15 open; Rs 1 L
  Fills +-0.05 % a side (split_short 0.15 %), costs equity_mis.
  versions     TRAIL_x  a stop x behind the best price since entry, from the start
               LOCK_x   no stop until the trade is x in profit, then the same stop, never worse than the entry price
               RUN_x    (auc_fade, gap_half) a trade in profit at its normal exit, and not already behind the stop, is kept to 15:15
                        with LOCK's stop x behind the best price
               x = 0.5 / 1 % (TRAIL, LOCK) and 1 / 2 % (RUN) for the two opening-minutes rules, 1 / 2 / 3 % for the two all-day rules
  The stop moves only after a 1-minute bar is complete. A bar that reaches it closes the trade at the NEXT bar's open (the app looks once
  a minute). Inside one bar the stop counts before the target.
B. OPTIONS SOLD AND CLOSED THE SAME DAY: the study function behind each live agent, unchanged (expiry days; opt_st30_sell every day)
  NIFTY opt_straddle_exp / _cost / _re / _late / _comb / _1030 / _1200, opt_prem10, opt_jade_exp, opt_icwide_exp, opt_st30_sell;
  SENSEX opt_sensex_1030 / _1200
  versions     LOCK_30  after a profit of 30 % of the premium received, close when 15 % of the premium is given back from the best
               LOCK_50  the same at 50 % and 20 %       (minute closes, filled at the next open: the engine's `trail`)
               LEG      every sold leg's own stop falls point for point with the leg's lowest close (the engine's `trail_1to1`); only
                        the ten rules with a stop per leg (opt_straddle_cost: after the first stop the other leg's stop is its entry
                        price, as now, and falls from there)
C. OPTIONS HELD TO EXPIRY (NIFTY; batch 9's cycles, strikes by sd, fills and sizes; out 15:15 on expiry day)
  opt_strangle_k2 / _k3 (naked, stop at a loss of 100 % of the credit), vrp_naked, vrp_winged (wings 400 points further), opt_ic2510
  (short 0.6745 sd, long 1.2816 sd), opt_wcfri (vrp_winged's legs, 15:00 on the week's last session); versions LOCK_30, LOCK_50
  => N_STUDY = 24 + 36 + 12 = 72.
JUDGE   d = the version's net - the present exit's net, per day. DISCOVERY = the first 70 % of the group's sessions: d > 0 in both halves
        and t(d) >= 2.5 over the days with a trade. FINAL (last 30 %), looked at only for those: d > 0 and the version's own net > 0. And
        d > 0 over all years with worse fills (shares: every trailing exit another 0.10 % worse; options: the haircut doubled for both).
        A strategy takes at most one version: of its passers the one with the largest discovery gain.
REPORT  (not judged) profit factor, worst day, largest drawdown, gain by year. Shares also: the stop filled at its own price; entries at
        the 09:16 open and 0.3 % / 0.5 % worse than the opening price; how much open profit the trades give back; how often the open was
        the day's best price.
KNOWN LIMITS  today's index members (survivorship); dividends look like gaps; the strategies were found on these same years, only the
        comparison of exits is new; a real stop order can slip more than the next bar's open; batch 9's strikes, not the agents' exact
        deltas. Not tested: attn_on (sold at the next open, the market is shut in between), ban_short (batch 21 already looked at stops on
        this history: not again), pead_h60 (its events are not in the data), the builder (its rules are tested with trailing exits).

    cd algotrader_v4
    python -m stratlab.regular_batch24 prepare <source dir> <work dir> [--jobs 4]     # selects the share trades, computes no result
    python -m stratlab.regular_batch24 run <source dir> <work dir> [--out report.json] [--jobs 4]
    source dir: min/*.parquet, day.parquet, nifty200.csv, mis.json, nse_corporate_actions.csv, opt/index, opt/options
"""
from __future__ import annotations

import bisect
import csv
import json
import math
import multiprocessing as mp
import os
import sys
import tempfile
from contextlib import contextmanager
from dataclasses import replace
from datetime import date, timedelta

import numpy as np

import costs
from . import regular_batch2 as B2
from . import regular_batch4 as B4
from . import regular_batch9 as B9
from . import regular_intraday_tf as RIT
from . import regular_opt_engine as E
from . import regular_options as RO
from . import regular_options2 as R2
from . import regular_sensex as SX

N_LAB = 351027
OPEN_T, NM, MIN_BARS, LAST = 555, 375, 200, 360          # 09:15; minutes a session; a session's least bars; 15:15
T_MIN, CROSS_X = 2.5, 0.0010
FACTORS, TOL, VALUE, AFTER = (1.5, 2, 3, 4, 5, 10), 0.07, 5e7, 5
PER_DAY = 10

# strategy: (least gap, largest gap, minutes held, Rs a trade, slippage a side)
SHARES = {"auc_fade": (0.02, 0.20, 5, 5_000_000.0, 0.0005), "gap_half": (0.02, 0.08, 15, 500_000.0, 0.0005),
          "gap_close": (0.03, 0.08, LAST, 100_000.0, 0.0005), "split_short": (None, None, LAST, 100_000.0, 0.0015)}
_FAST = (("TRAIL", .005), ("TRAIL", .01), ("LOCK", .005), ("LOCK", .01), ("RUN", .01), ("RUN", .02))
_SLOW = tuple((k, x) for k in ("TRAIL", "LOCK") for x in (.01, .02, .03))
SH_VERSIONS = {s: {f"{k}_{x * 100:g}": (k, x) for k, x in (_FAST if s in ("auc_fade", "gap_half") else _SLOW)} for s in SHARES}
LOCKS = {"LOCK_30": (0.30, 0.15), "LOCK_50": (0.50, 0.20)}


def _b4(name):
    return lambda d: B4.run_one(name, d, {})


# strategy: (days, study function, has a stop per leg)
DAY_RULES = {
    "NIFTY": {"opt_straddle_exp": ("exp", RO.s_str("09:20", 0.50), True), "opt_straddle_cost": ("exp", RO.s_strcost(0.50), True),
              "opt_straddle_re": ("exp", RO.s_strre1230, True), "opt_straddle_late": ("exp", R2.EXP["STR1430_SL40"], True),
              "opt_straddle_comb": ("exp", R2.EXP["STRCOMBSL30"], False), "opt_straddle_1030": ("exp", _b4("STR1030_SL30"), True),
              "opt_straddle_1200": ("exp", _b4("STR1200_SL40"), True), "opt_prem10": ("exp", _b4("PREM10_SL100"), True),
              "opt_jade_exp": ("exp", B2.strat("JADE"), False), "opt_icwide_exp": ("exp", B2.strat("IC_WIDE"), False),
              "opt_st30_sell": ("all", lambda d: RIT.trade_day(d, "ST", 30, "sell"), True)},
    "SENSEX": {"opt_sensex_1030": ("exp", SX.A_RULES["A_1030"], True), "opt_sensex_1200": ("exp", SX.A_RULES["A_1200"], True)}}
# strategy: (first session = "first" / "week" / sessions before expiry, minute, legs, stop as a multiple of the credit)
HOLD_RULES = {"opt_strangle_k2": (2, "10:20", "naked", 1.0), "opt_strangle_k3": (3, "10:20", "naked", 1.0),
              "vrp_naked": ("first", "10:20", "naked", None), "vrp_winged": ("first", "10:20", "fri", None),
              "opt_ic2510": ("first", "10:20", "ic2510", None), "opt_wcfri": ("week", "15:00", "fri", None)}
Z25, Z10 = 0.6745, 1.2816


def versions(s):
    if s in SHARES:
        return list(SH_VERSIONS[s])
    leg = s not in HOLD_RULES and next(r[s][2] for r in DAY_RULES.values() if s in r)
    return list(LOCKS) + ["LEG"] * bool(leg)


STRATEGIES = (*SHARES, *DAY_RULES["NIFTY"], *DAY_RULES["SENSEX"], *HOLD_RULES)
N_STUDY = sum(len(versions(s)) for s in STRATEGIES)


# ---------------------------------------------------------------------------------------------------------------- A. shares: the walk
def first_open(o, c, k):
    """The open of the first bar at or after minute k; without one the last close before it."""
    j = np.flatnonzero(np.isfinite(o[k:]))
    if len(j):
        return float(o[k + j[0]])
    j = np.flatnonzero(np.isfinite(c[:k]))
    return float(c[j[-1]]) if len(j) else float("nan")


def lock(best, p0, side, x):
    """x behind the best price, never worse than the entry price."""
    s = best * (1 - side * x)
    return max(s, p0) if side > 0 else min(s, p0)


def _phase(o, h, l, c, side, p0, k0, k1, stop, best, kind, x, target):
    """Bars k0 .. k1-1 with the stop `stop` (None = none yet) -> (exit, the stop's own price, minute, reason, best price)."""
    fav, adv = (h, l) if side > 0 else (l, h)
    for k in range(k0, k1):
        if not np.isfinite(c[k]):
            continue
        if stop is not None and side * (adv[k] - stop) <= 0:
            return first_open(o, c, k + 1), float(o[k] if side * (o[k] - stop) <= 0 else stop), k, "stop", best
        if side * (fav[k] - best) > 0:
            best = float(fav[k])
        if target is not None and side * (fav[k] - target) >= 0:
            return target, target, k, "target", best
        if kind == "TRAIL":
            stop = best * (1 - side * x)
        elif kind == "RUN" or (kind == "LOCK" and side * (best / p0 - 1) >= x):
            stop = lock(best, p0, side, x)
    px = first_open(o, c, k1)
    return px, px, k1, "time", best


def walk(o, h, l, c, side, hold, kind=None, x=0.0, target=None, i0=0, worse=0.0):
    """One share trade on a session's minute arrays -> (entry, exit, the stop's own price, exit minute, reason) or None.
    kind None = the present exit; worse = the entry this fraction worse than the bar's open (a report)."""
    p0 = float(o[i0]) * (1 + side * worse)
    if not np.isfinite(p0) or (target is not None and side * (target - p0) <= 0):
        return None
    stop = p0 * (1 - side * x) if kind == "TRAIL" else None
    px, own, k, why, best = _phase(o, h, l, c, side, p0, i0, hold, stop, p0, None if kind == "RUN" else kind, x, target)
    if kind == "RUN" and side * (px - p0) > 0:
        s = lock(best, p0, side, x)
        if why == "target" or side * (px - s) > 0:               # at the time exit a price already behind the stop is simply sold
            px, own, k, why, _b = _phase(o, h, l, c, side, p0, k + (why == "target"), LAST, s, best, "RUN", x, None)
    return (p0, px, own, k, why) if np.isfinite(px) else None


def money(p0, px, side, rs, slip, extra=0.0):
    """Net rupees of one intraday share trade; None when the size buys no share."""
    e, z = p0 * (1 + side * slip), px * (1 - side * (slip + extra))
    q = int(rs // e)
    if q < 1:
        return None
    buy, sell = (e, z) if side > 0 else (z, e)
    return float(side * (z - e) * q - costs.round_trip_cost(buy * q, sell * q, "equity_mis"))


def iso(d):
    return f"{d // 10000}-{d // 100 % 100:02d}-{d % 100:02d}"


def share_day(a):
    """Every version of one share trade -> (strategy, symbol, day, {version: {net, worse, own, late, in03, in05}}) or None."""
    (s, _key, sym, day, side, pc), (o, h, l, c) = a
    _lo, _hi, hold, rs, slip = SHARES[s]
    target = (o[0] + pc) / 2 if s == "gap_half" else None
    out = {}
    for v, (kind, x) in {"now": (None, 0.0), **SH_VERSIONS[s]}.items():
        w = walk(o, h, l, c, side, hold, kind, x, target)
        n = None if w is None else money(w[0], w[1], side, rs, slip)
        if n is None:
            return None
        out[v] = {"net": n, "worse": money(w[0], w[1], side, rs, slip, CROSS_X if w[4] == "stop" else 0.0),
                  "own": money(w[0], w[2], side, rs, slip)}
        for name, kw in (("late", {"i0": 1}), ("in03", {"worse": 0.003}), ("in05", {"worse": 0.005})):
            z = walk(o, h, l, c, side, hold, kind, x, target, **kw)
            out[v][name] = None if z is None else money(z[0], z[1], side, rs, slip)
    fav = np.nanmax(h[:hold]) if side > 0 else np.nanmin(l[:hold])
    adv = np.nanmin(l) if side > 0 else np.nanmax(h)
    px = walk(o, h, l, c, side, hold, None, 0.0, target)[1]
    out["now"].update(best=float(side * (fav / o[0] - 1)), kept=float(side * (px / o[0] - 1)), open_best=bool(abs(adv / o[0] - 1) <= .001))
    return s, sym, iso(day), out


# ----------------------------------------------------------------------------------------------------- A. shares: selecting the trades
def sessions_of(minute, cols):
    """IST minutes since the epoch and columns -> (days yyyymmdd, bars, last close, {o,h,l,c,v: D x 375}) or None."""
    day, m = minute // 1440, minute % 1440 - OPEN_T
    ok = (m >= 0) & (m < NM)
    day, m = day[ok], m[ok]
    if not len(day):
        return None
    days, row = np.unique(day, return_inverse=True)
    out = {}
    for k, a in cols.items():
        out[k] = np.full((len(days), NM), np.nan)
        out[k][row, m] = np.asarray(a, float)[ok]
    fin = np.isfinite(out["c"])
    last = NM - 1 - fin[:, ::-1].argmax(axis=1)
    ymd = [int((date(1970, 1, 1) + timedelta(days=int(d))).strftime("%Y%m%d")) for d in days]
    return ymd, fin.sum(axis=1), out["c"][np.arange(len(days)), last], out


def gap_rows(sym, s, prev_day, in97):
    """[(strategy, |gap|, symbol, day, side, previous close, row)] of the three gap rules in one share."""
    days, n, last, b = s
    good, out = np.flatnonzero(n >= MIN_BARS), []
    for p, i in zip(good[:-1], good[1:]):
        o0, pc = b["o"][i, 0], last[p]
        if prev_day.get(days[i]) != days[p] or not (np.isfinite(o0) and pc > 0):
            continue
        g = o0 / pc - 1
        for name in ("auc_fade", "gap_half", "gap_close"):
            lo, hi = SHARES[name][:2]
            above = abs(g) > lo + 1e-9 if name == "auc_fade" else abs(g) >= lo - 1e-12
            if above and abs(g) <= hi + 1e-12 and (in97 or name == "gap_half"):
                out.append((name, float(abs(g)), sym, days[i], -1 if g > 0 else 1, float(pc), int(i)))
    return out


def split_rows(sym, s, cal, events):
    """The five sessions after every split or bonus [(ex-date, factor)] of one share."""
    days, _n, last, b = s
    at, out = {d: i for i, d in enumerate(days)}, {}
    for ex, f in events:
        j = bisect.bisect_left(cal, ex)
        if not 0 < j < len(cal) or cal[j] not in at or cal[j - 1] not in at:
            continue
        i = at[cal[j]]
        g = first_open(b["o"][i], b["c"][i], 0) / last[at[cal[j - 1]]]                # the source may or may not be adjusted yet
        if not min(abs(g - 1), abs(g * f - 1)) <= TOL or not np.nansum(b["c"][i] * b["v"][i]) >= VALUE:
            continue
        for d in cal[j + 1:j + 1 + AFTER]:
            if d in at and np.isfinite(b["o"][at[d], 0]):
                out[d] = ("split_short", 0.0, sym, d, -1, float("nan"), at[d])
    return list(out.values())


def split_events(path):
    """{symbol: [(ex-date yyyymmdd, factor)]} from the exchange's corporate-action list (a split and a bonus on one day multiply)."""
    f, tot, out = {}, {}, {}
    with open(path, encoding="utf-8", errors="replace") as fh:
        for r in csv.DictReader(fh):
            if r["ACTION_TYPE"] in ("split", "bonus") and r["SERIES"] == "EQ" and r["SHARE_FACTOR"] and r["EX_DATE"]:
                f[r["SYMBOL"], int(r["EX_DATE"].replace("-", "")), r["ACTION_TYPE"]] = float(r["SHARE_FACTOR"])
    for (s, d, _t), x in f.items():
        tot[s, d] = tot.get((s, d), 1.0) * x
    for (s, d), x in sorted(tot.items()):
        if min(abs(x / y - 1) for y in FACTORS) < 0.01:
            out.setdefault(s, []).append((d, x))
    return out


def group_index(src):
    """[(shard path, row group, first symbol, last symbol)] of the minute files, from their footers."""
    import pyarrow.parquet as pq
    out = []
    for f in sorted(os.listdir(os.path.join(src, "min"))):
        if f.endswith(".parquet"):
            p = os.path.join(src, "min", f)
            md = pq.ParquetFile(p).metadata
            st = [md.row_group(i).column(0).statistics for i in range(md.num_row_groups)]
            out += [(p, i, x.min, x.max) for i, x in enumerate(st)]
    return out


def read_symbol(index, sym, cache):
    """One share's sessions; cache keeps the last row groups read (symbols are sorted in the files)."""
    import pyarrow.compute as pc
    import pyarrow.parquet as pq
    names = {"o": "open", "h": "high", "l": "low", "c": "close", "v": "volume"}
    parts = []
    for p, i, a, b in index:
        if a <= sym <= b:
            if (p, i) not in cache:
                while len(cache) > 1:
                    cache.pop(next(iter(cache)))
                cache[p, i] = pq.ParquetFile(p).read_row_group(i, columns=["symbol", "timestamp", *names.values()])
            parts.append(cache[p, i].filter(pc.equal(cache[p, i]["symbol"], sym)))
    if not sum(len(t) for t in parts):
        return None
    m = np.concatenate([t["timestamp"].to_numpy().astype("datetime64[m]").astype(np.int64) for t in parts]) + 330
    return sessions_of(m, {k: np.concatenate([t[n].to_numpy() for t in parts]) for k, n in names.items()})


def _select(a):
    index, names, prev_day, cal, set97, set200, events = a
    cache, rows, bars, seen = {}, [], [], []
    for sym in names:
        s = read_symbol(index, sym, cache)
        if s is None:
            continue
        seen.append(sym)
        got = gap_rows(sym, s, prev_day, sym in set97) if sym in set200 else []
        got += split_rows(sym, s, cal, events.get(sym, []))
        rows += [r[:6] for r in got]
        bars += [np.stack([s[3][k][r[6]] for k in "ohlc"]) for r in got]
    return seen, rows, np.array(bars) if bars else np.zeros((0, 4, NM))


def top_a_day(rows):
    """Indices kept: the PER_DAY largest gaps of every strategy and day (ties by symbol); every split_short."""
    n, keep = {}, []
    for i in sorted(range(len(rows)), key=lambda i: (rows[i][0], rows[i][3], -rows[i][1], rows[i][2])):
        k = (rows[i][0], rows[i][3])
        n[k] = n.get(k, 0) + 1
        if rows[i][0] == "split_short" or n[k] <= PER_DAY:
            keep.append(i)
    return keep


def prepare(src, work, jobs=4):
    """Selects the share trades and stores their minute bars. No result is computed here."""
    from validated_data import UNIVERSE
    index = group_index(src)
    days, n = read_symbol(index, "NIFTY", {})[:2]
    cal = [d for d, k in zip(days, n) if k >= MIN_BARS]
    prev_day = dict(zip(cal[1:], cal[:-1]))
    set97 = set(UNIVERSE)
    set200 = set97 | {r["Symbol"] for r in csv.DictReader(open(os.path.join(src, "nifty200.csv")))}
    mis = {str(x["tradingsymbol"]) for x in json.load(open(os.path.join(src, "mis.json"))) if float(x.get("mis_multiplier") or 0) > 1}
    events = {s: [e for e in v if cal[0] < e[0] <= cal[-1]] for s, v in
              split_events(os.path.join(src, "nse_corporate_actions.csv")).items() if s in mis}
    events = {s: v for s, v in events.items() if v}
    names = sorted(set200 | set(events))
    size = math.ceil(len(names) / (jobs * 4))
    with mp.Pool(jobs) as pool:
        got = pool.map(_select, [(index, names[i:i + size], prev_day, cal, set97, set200, events) for i in range(0, len(names), size)], 1)
    seen, rows = {s for g in got for s in g[0]}, [r for g in got for r in g[1]]
    keep = top_a_day(rows)
    bars, rows = np.concatenate([g[2] for g in got])[keep], [rows[i] for i in keep]
    os.makedirs(work, exist_ok=True)
    np.save(os.path.join(work, "bars.npy"), bars)
    json.dump({"cal": cal, "rows": rows}, open(os.path.join(work, "rows.json"), "w"))
    rep = {"sessions": len(cal), "first": cal[0], "last": cal[-1], "gap shares not in the data": sorted(set200 - seen),
           "split shares": len(events), "not in the data": len(set(events) - seen), "split or bonus events": sum(map(len, events.values())),
           "trades": {s: sum(r[0] == s for r in rows) for s in SHARES}}
    print(json.dumps(rep, indent=1))
    return rep


# ---------------------------------------------------------------------------------------------------------------- B. options, same day
@contextmanager
def overlay(version):
    """The engine's own trailing features switched on in every plan the study functions send to it."""
    real = E.simulate

    def sim(day, plan):
        if version in LOCKS:
            return real(day, replace(plan, trail=LOCKS[version]))
        return real(day, replace(plan, legs=[replace(g, trail_1to1=True) if g.side < 0 and g.stop is not None else g for g in plan.legs]))
    if version != "now":
        E.simulate = sim
    try:
        yield
    finally:
        E.simulate = real


def option_days(data_dir, sym, expiries, before):
    """regular_opt_engine.iter_days over a run of consecutive expiries only (before = the expiry in front of them)."""
    with tempfile.TemporaryDirectory() as t:
        os.makedirs(os.path.join(t, "options", sym))
        os.symlink(os.path.join(os.path.abspath(data_dir), "index"), os.path.join(t, "index"))
        for e in expiries:
            os.symlink(os.path.join(os.path.abspath(data_dir), "options", sym, e + ".parquet"), os.path.join(t, "options", sym, e + ".parquet"))
        for d in E.iter_days(t, sym, SX.CHAIN[sym]):
            if d.day > before:
                yield d


def _options(a):
    data_dir, sym, expiries, before = a
    sess, out = [], []
    for d in option_days(data_dir, sym, expiries, before):
        if sym == "SENSEX" and (np.isfinite(d.spot["c"]).sum() < 300 or not np.isfinite(d.spot["o"][0])):
            continue                                                                             # as regular_sensex.work
        sess.append(d.day)
        for s, (when, fn, _leg) in DAY_RULES[sym].items():
            if when == "exp" and d.dte:
                continue
            got = {}
            for v in ("now", *versions(s)):
                try:
                    with overlay(v):
                        t = SX.two(fn, d)
                except (KeyError, IndexError, ValueError, TypeError):
                    t = None
                got[v] = t and {"net": t["net"], "worse": t["net_2x"]}
            if all(got.values()):
                out.append((s, sym, d.day, got))
    return sess, out


# --------------------------------------------------------------------------------------------------------------- C. options, to expiry
def legs_of(kind, s, sd):
    if kind != "ic2510":
        return B9.legs_of(kind, s, sd)
    c, p = B9.up(s + Z25 * sd), B9.down(s - Z25 * sd)
    return [(c, "CE", -1), (p, "PE", -1), (max(B9.up(s + Z10 * sd), c + B9.STEP), "CE", 1), (min(B9.down(s - Z10 * sd), p - B9.STEP), "PE", 1)]


def hold_walk(o, c, side, i0, i1, stop=None, trail=None):
    """batch 9's walk, closed earlier when the trailing rule (profit, give-back, as fractions of the credit) says so."""
    w = B9.walk(o, c, side, i0, i1, stop)
    if w is None or trail is None:
        return w
    ent, _out, x = w
    credit = -float(np.dot(side, ent))
    cl = c[:, i0:x].copy()
    cl[:, 0] = np.where(np.isfinite(cl[:, 0]), cl[:, 0], ent)
    ix = np.where(np.isfinite(cl), np.arange(cl.shape[1]), 0)
    np.maximum.accumulate(ix, axis=1, out=ix)
    last = np.take_along_axis(cl, ix, axis=1)
    pnl = side @ (last - ent[:, None])
    best = np.maximum.accumulate(np.maximum(pnl, 0.0))
    hit = np.flatnonzero((best >= trail[0] * credit) & (pnl <= best - trail[1] * credit))
    if not len(hit) or i0 + int(hit[0]) + 1 >= x:
        return w
    y = i0 + int(hit[0]) + 1
    return ent, np.where(np.isfinite(o[:, y]), o[:, y], last[:, y - i0 - 1]), y


def option_net(side, ent, out, q, mult=1):
    net = 0.0
    for sg, p0, p1 in zip(side, ent, out):
        e, z = max(p0 + sg * mult * E.haircut(p0), 0.0), max(p1 - sg * mult * E.haircut(p1), 0.0)
        buy, sell = (e, z) if sg > 0 else (z, e)
        net += (sell - buy) * q - costs.round_trip_cost(buy * q, sell * q, "option")
    return round(float(net), 2)


def _cycle(a):
    """Every HOLD_RULES trade of one expiry (batch 9's job tuple)."""
    data_dir, expiry, days, spot_c, _spot_o, vix, _trend, week_last = a
    import pandas as pd
    f = pd.read_parquet(os.path.join(data_dir, "options", "NIFTY", expiry + ".parquet"),
                        columns=["timestamp", "open", "close", "trading_day", "strike", "option_type"])
    f = f[f.trading_day.isin(days)].drop_duplicates(subset=["timestamp", "strike", "option_type"])
    m = E.minute_of(f.timestamp)
    di = f.trading_day.map({d: i for i, d in enumerate(days)}).to_numpy()
    ok = (m >= 0) & (m < NM)
    f, at = f[ok], (di * NM + m)[ok]
    grp = f.groupby(["strike", "option_type"]).indices
    op, cl = f["open"].to_numpy(float), f["close"].to_numpy(float)
    L, out = len(days) - 1, []
    weeks = [i for i in range(L) if week_last[i]]
    for s, (when, hhmm, kind, stop) in HOLD_RULES.items():
        i = (0 if L else -1) if when == "first" else (weeks[-1] if weeks else -1) if when == "week" else L - when
        m0 = E.mins(hhmm)
        if i < 0 or not np.isfinite(spot_c[i][m0 - 1]) or vix[i] is None:
            continue
        px, d0 = float(spot_c[i][m0 - 1]), date.fromisoformat(days[i])
        legs = legs_of(kind, px, px * vix[i] / 100 * math.sqrt((date.fromisoformat(expiry) - d0).days / 365))
        if any((k, t) not in grp for k, t, _sg in legs):
            continue
        O, C = np.full((2, len(legs), NM * len(days)), np.nan)
        for j, (k, t, _sg) in enumerate(legs):
            O[j, at[grp[k, t]]], C[j, at[grp[k, t]]] = op[grp[k, t]], cl[grp[k, t]]
        side, got = np.array([x[2] for x in legs], float), {}
        for v in ("now", *LOCKS):
            w = hold_walk(O, C, side, i * NM + m0, L * NM + B9.OUT, stop, LOCKS.get(v))
            if w is None or -float(np.dot(side, w[0])) <= 0:
                break
            q = B9.size(legs, w[0], px, d0)
            got[v] = {"net": option_net(side, w[0], w[1], q), "worse": option_net(side, w[0], w[1], q, 2)}
        if len(got) == 1 + len(LOCKS):
            out.append((s, "NIFTY", days[i], got))
    return out


# --------------------------------------------------------------------------------------------------------------------------- the judge
def by_day(rows, version, key):
    d = {}
    for _s, _sym, day, got in rows:
        if got[version].get(key) is not None:
            d[day] = d.get(day, 0.0) + got[version][key]
    return d


def difference(rows, version, key):
    a, b = by_day(rows, version, key), by_day(rows, "now", key)
    return {k: a[k] - b[k] for k in sorted(set(a) & set(b))}


def shape(rows, version):
    """Net, profit factor and win rate of the trades; worst day and largest drawdown of the daily results."""
    x, d = [g[version]["net"] for *_r, g in rows], by_day(rows, version, "net")
    up, dn = sum(v for v in x if v > 0), -sum(v for v in x if v < 0)
    eq = np.concatenate([[0.0], np.cumsum([d[k] for k in sorted(d)])])
    return {"trades": len(x), "net": round(sum(x)), "pf": round(up / dn, 2) if dn else None, "win": round(sum(v > 0 for v in x) / len(x), 3),
            "worst_day": round(min(d.values())), "drawdown": round(float((np.maximum.accumulate(eq) - eq).max()))}


def judge(rows, version, sess):
    """One version against the present exit on one strategy's rows."""
    mid, cut = sess[int(len(sess) * 0.35)], sess[int(len(sess) * 0.70)]
    d = difference(rows, version, "net")
    h1, h2 = sum(x for k, x in d.items() if k < mid), sum(x for k, x in d.items() if mid <= k < cut)
    disc = np.array([x for k, x in d.items() if k < cut])
    sd = disc.std(ddof=1) if len(disc) > 1 else 0.0
    t = float(disc.mean() / (sd / math.sqrt(len(disc)))) if sd > 0 else 0.0
    screen = bool(h1 > 0 and h2 > 0 and t >= T_MIN)
    worse, years = sum(difference(rows, version, "worse").values()), {}
    for k, x in d.items():
        years[k[:4]] = years.get(k[:4], 0.0) + x
    r = {"gain": round(sum(d.values())), "h1": round(h1), "h2": round(h2), "t": round(t, 2), "screen": screen, "gain_worse": round(worse),
         "changed": int(sum(g[version]["net"] != g["now"]["net"] for *_r, g in rows)), "years": {k: round(v) for k, v in years.items()},
         **shape(rows, version), "passes": False}
    if screen:                                                       # FINAL: one look, only for these
        fin = sum(x for k, x in d.items() if k >= cut)
        own = sum(x for k, x in by_day(rows, version, "net").items() if k >= cut)
        r.update(final_gain=round(fin), final_net=round(own), passes=bool(fin > 0 and own > 0 and worse > 0))
    for k in ("own", "late", "in03", "in05"):
        if k in rows[0][3][version]:
            r[f"gain_{k}"] = round(sum(difference(rows, version, k).values()))
    return r


def evaluate(rows, sessions):
    """rows: [(strategy, symbol, day, {version: result})]; sessions: {strategy: [day]}."""
    rep = {}
    for s in STRATEGIES:
        rs = [r for r in rows if r[0] == s]
        if not rs:
            continue
        now = shape(rs, "now")
        if s in SHARES:
            g = [r[3]["now"] for r in rs]
            now.update(best_open_profit_pct=round(100 * float(np.mean([x["best"] for x in g])), 2),
                       kept_pct=round(100 * float(np.mean([x["kept"] for x in g])), 2),
                       open_was_best=round(float(np.mean([x["open_best"] for x in g])), 3),
                       net_open_was_best=round(sum(x["net"] for x in g if x["open_best"])),
                       **{f"net_{k}": round(sum(x[k] for x in g if x[k] is not None)) for k in ("late", "in03", "in05")})
        vs = {v: judge(rs, v, sessions[s]) for v in versions(s)}
        ok = [v for v in vs if vs[v]["passes"]]
        rep[s] = {"now": now, "versions": vs, "take": max(ok, key=lambda v: vs[v]["h1"] + vs[v]["h2"]) if ok else None}
    return {"n_trials": N_LAB + N_STUDY, "take": {s: r["take"] for s, r in rep.items() if r["take"]}, "strategies": rep}


def vix_json(src, work):
    """The source's daily India VIX in the form regular_adaptive.load_vix reads."""
    import pandas as pd
    d = pd.read_parquet(os.path.join(src, "day.parquet"), columns=["symbol", "timestamp", "close"], filters=[("symbol", "=", "INDIA VIX")])
    path = os.path.join(work, "vix.json")
    json.dump({"chart": {"result": [{"timestamp": [int(t.timestamp()) for t in d.timestamp],
                                     "indicators": {"quote": [{"close": [float(x) for x in d.close]}]}}]}}, open(path, "w"))
    return path


def run(src, work, jobs=4):
    meta = json.load(open(os.path.join(work, "rows.json")))
    bars, opt = np.load(os.path.join(work, "bars.npy")), os.path.join(src, "opt")
    parts, sess = [], {}
    for sym in DAY_RULES:
        ex = sorted(f[:-8] for f in os.listdir(os.path.join(opt, "options", sym)) if f.endswith(".parquet"))
        size = math.ceil(len(ex) / (jobs * 3))
        parts += [(opt, sym, ex[i:i + size], ex[i - 1] if i else "") for i in range(0, len(ex), size)]
    sess9, cycles = B9.jobs_of(opt, vix_json(src, work))
    with mp.Pool(jobs) as pool:
        got_c = pool.map_async(_cycle, cycles, 4)
        got_o = pool.map_async(_options, parts, 1)
        got_s = pool.map_async(share_day, zip(meta["rows"], bars), 50)
        rows = [r for r in got_s.get() if r is not None] + [r for g in got_c.get() for r in g]
        for a, (days, out) in zip(parts, got_o.get()):
            sess.setdefault(a[1], []).extend(days)
            rows += out
    cal = [iso(d) for d in meta["cal"]]
    per = {**{s: cal for s in SHARES}, **{s: sess[y] for y, r in DAY_RULES.items() for s in r}, **{s: sess9 for s in HOLD_RULES}}
    rep = evaluate(rows, per)
    rep["sessions"] = {s: [per[s][0], per[s][int(len(per[s]) * 0.7)], per[s][-1], len(per[s])] for s in
                       ("auc_fade", "opt_straddle_exp", "opt_sensex_1030", "vrp_naked")}
    return rep, rows


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    opt = {}
    for k in ("--out", "--jobs"):
        if k in argv:
            i = argv.index(k)
            opt[k] = argv[i + 1]
            del argv[i:i + 2]
    step, src, work = argv
    jobs = int(opt.get("--jobs", 4))
    if step == "prepare":
        prepare(src, work, jobs)
        return 0
    rep, rows = run(src, work, jobs)
    print(json.dumps(rep, indent=1))
    if "--out" in opt:
        json.dump({"report": rep, "rows": rows}, open(opt["--out"], "w"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
