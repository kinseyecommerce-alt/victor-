"""
stratlab/regular_batch32.py - regular batch 32 (owner, 31 Dec 2026: "And find future strategies also"): two well-known stock-futures ideas
no earlier study tested. Research only: nothing here trades, and no agent reads it.

ALREADY TESTED, not repeated: calendar spreads and futures carry (README, rounds 5 and 7), the basis as a signal (r4_oi_basis), open
interest and crowding (batches 21, 23), index-futures trend and intraday rules (round 7, batch 2), a futures cover (batch 29).
ROLL      Brokers publish "rollover" every month: the share of the open interest that was already moved to later months the day before the
          expiry. High rollover after a rise is read as "longs carry on", after a fall as "shorts carry on".
  data      the exchange's F&O file of the session BEFORE each monthly expiry, 2012-2026, all shares with futures; prices: batch 25's daily panel
  roll      open interest of all later months / of all months of that share, minus its own average of the last three expiries
  move      the share's close that day / its close on the day before the previous expiry - 1
  ROLL_UP   roll in the top third of all shares that month AND move in the top third: buy the next month's future
  ROLL_DN   roll in the top third AND move in the bottom third: sell the next month's future
            10 a month at most, the largest roll first; in at the opening price of the expiry day (the figures are out the evening before)
     ROLL_UP_5, ROLL_UP_20, ROLL_DN_5_S, ROLL_DN_20_S     out at the opening price 5 / 20 sessions later
  money     Rs 1 lakh a trade, 0.10 % slippage a side, futures costs, the share's price for the future's. Buys are judged by their excess
            over the equal-weight list of batch 25, shorts by their own money. Verdict: batch 25's (DISCOVERY 70 %, one FINAL look, DSR).
CASH_CARRY  buy the share, sell its future of the same quantity, wait for the expiry, where both prices meet: the profit is the difference on
          the entry day less costs, whatever the share does. Entry when that profit is worth 12 % a year or more on the money tied up
          (the share + 20 % margin); the first such day of a share's contract; near and next month.
  prices    official closes of the same day (both the average of the last half hour). 100 contracts traded at least. The daily
            files on hand: about 85 % of the days since February 2022, today's 97 larger companies.
  costs     delivery both ways, futures one round trip, 0.05 % slippage on share in, share out and future in (none at expiry).
  passes    when over the last three years the money earned >= 7 % a year (a bank deposit) on Rs 1 crore that may only sit in such trades, idle
            money earning nothing, AND 12 or more such trades came a year. No forecast, so no DISCOVERY / FINAL; it counts as one trial.
   => N_STUDY = 5.
PRE-REGISTERED: fixed in this file and committed before any result was computed; do not tune to results.
KNOWN LIMITS  a stock future is a lot of Rs 5-10 lakh: Rs 1 lakh a trade is a yardstick; the opening price of a future differs from the share's;
          dividends are left out (in CASH_CARRY they come on top, and the future is cheaper by them); two closes are not two orders.

    cd algotrader_v4
    python -m stratlab.regular_batch32 check <bhavcopy zips> <dir with ann/ bm/ ca/ oi/> <eves.txt> <eve files> <daily futures files[,more]>
    python -m stratlab.regular_batch32 run   <the same five> [--out report.json]
"""
from __future__ import annotations

import csv
import datetime as dt
import gzip
import json
import os
import sys

import numpy as np

import costs
from . import regular_batch14 as B14
from . import regular_batch17 as B17
from . import regular_batch2 as B2
from . import regular_batch21 as B21
from . import regular_batch25 as B25
from . import regular_batch30 as B30
from . import regular_batch31 as B31
from . import regular_momrot_pit as P

N_LAB, N_STUDY = 351161, 5
RULES = {"ROLL_UP_5": ("up", 1, 5), "ROLL_UP_20": ("up", 1, 20), "ROLL_DN_5_S": ("dn", -1, 5), "ROLL_DN_20_S": ("dn", -1, 20)}
PER_MONTH, SLIP, PAST = 10, 0.0010, 3
YIELD, MARGIN, MIN_CONTRACTS, CASH, DEPOSIT, CC_SLIP = 0.12, 0.20, 100, 1e7, 0.07, 0.0005


def read_oi(path):
    """{symbol: (open interest of the nearest month, of all months)} and the nearest expiry of the file."""
    rows = {}
    with gzip.open(path, "rt") as f:
        for r in csv.DictReader(f):
            rows.setdefault(r["symbol"], {})[r["expiry"]] = float(r["oi"] or 0)
    near = min((e for v in rows.values() for e in v), default=None)
    return {s: (v.get(near, 0.0), sum(v.values())) for s, v in rows.items() if sum(v.values()) > 0}, near


def signals(eves, days, C, sym, oi_of):
    """{j: {"up"/"dn": [company, ...]}}: j = the session of the expiry; eves = [(day before, expiry day)] in order."""
    at, past, last, out = {d: j for j, d in enumerate(days)}, {}, None, {}
    for eve, exp in eves:
        got = oi_of(eve)
        if not got or got[1] != exp:                                           # no file, or its nearest contract does not expire that day
            last = None
            continue
        j, rows = at[exp], []
        for s, (near, total) in got[0].items():
            i = sym.get(s)
            if i is None:
                continue
            r, h = 1 - near / total, past.setdefault(i, [])
            if last is not None and len(h) >= PAST and np.isfinite(C[i, j - 1]) and np.isfinite(C[i, last]):
                rows.append((i, r - float(np.mean(h[-PAST:])), float(C[i, j - 1] / C[i, last] - 1)))
            h.append(r)
        last = j - 1
        if len(rows) >= 30:
            a = np.array(rows)
            hi, top, low = np.quantile(a[:, 1], 2 / 3), np.quantile(a[:, 2], 2 / 3), np.quantile(a[:, 2], 1 / 3)
            pick = lambda ok: [int(x[0]) for x in sorted((x for x in rows if x[1] >= hi and ok(x[2])), key=lambda x: (-x[1], x[0]))][:PER_MONTH]
            out[j] = {"up": pick(lambda m: m >= top), "dn": pick(lambda m: m <= low)}
    return out


def trades(days, names, A, X, lists, sig):
    O, C, T, ix = A["o"], A["c"], len(days), B17.bench(days, A["o"], lists)
    out = {v: [] for v in RULES}
    for v, (e, side, hold) in RULES.items():
        for j, who in sorted(sig.items()):
            if j < P.WARM or j + hold >= T:
                continue
            for i in who[e]:
                if not np.isfinite(O[i, j]):
                    continue
                b, p1 = B21.leave(np.where(np.isfinite(O), O, X), C, i, j + hold, side)
                t = B14.book(days, names[i], j, float(O[i, j]), b, p1, side, SLIP, "future", 1e5)
                if t is None:
                    continue
                t["co"], t["gone"] = i, bool(not np.isfinite(O[i, b]) and not np.isfinite(X[i, b]))
                if side > 0:
                    k = (ix[b] / ix[j] - 1) * O[i, j] * t["qty"]
                    t.update(net_raw=t["net"], net=round(t["net"] - k, 2), net_2x=round(t["net_2x"] - k, 2))
                out[v].append(t)
    return out


def carry_profit(s0, f0):
    """Profit of one share bought and one future sold, held to the expiry at the share's unchanged price, after all costs."""
    q = 1000
    a, z, f = s0 * (1 + CC_SLIP), s0 * (1 - CC_SLIP), f0 * (1 - CC_SLIP)
    fee = costs.round_trip_cost(a * q, z * q, "equity_cnc") + costs.round_trip_cost(s0 * q, f * q, "future")
    return (z - a + f - s0) - fee / q


def cash_carry(files, close_of):
    """The first day of each (share, contract) that is worth YIELD a year: rows (day, symbol, expiry, profit in % of the money, yearly)."""
    seen, out, best = set(), [], []
    for day in sorted(files):
        d = f"{day[:4]}-{day[4:6]}-{day[6:]}"
        close, top = close_of(d), None
        for s, cs in files[day].items():
            s0 = close.get(s)
            for e in sorted(cs)[:2]:
                n, r = (dt.date.fromisoformat(e) - dt.date.fromisoformat(d)).days, cs[e]
                if n < 1 or not s0 or r["contracts"] < MIN_CONTRACTS or r["close"] <= 0 or abs(r["close"] / s0 - 1) > 0.1:
                    continue
                m = carry_profit(s0, r["close"]) / (s0 * (1 + MARGIN))
                y = m * 365 / n
                top = y if top is None else max(top, y)
                if y >= YIELD and (s, e) not in seen:
                    seen.add((s, e))
                    out.append({"day": d, "symbol": s, "expiry": e, "days": n, "pct": m, "yearly": y})
        if top is not None:
            best.append((d, top))
    return out, best


def carry_verdict(rows, best, slots=10):
    """Rs 1 crore in `slots` equal parts, best yield of the day first, one trade a part until its expiry."""
    end = max(d for d, _ in best)
    start = f"{int(end[:4]) - 3}{end[4:]}"
    busy, money, n = [], 0.0, 0
    for r in sorted((r for r in rows if r["day"] > start), key=lambda r: (r["day"], -r["yearly"])):
        busy = [b for b in busy if b > r["day"]]
        if len(busy) < slots:
            busy.append(r["expiry"])
            money, n = money + r["pct"] * CASH / slots, n + 1
    return {"from": start, "to": end, "taken": n, "rupees": round(money), "pct_a_year": round(100 * money / CASH / 3, 2),
            "median_best_yield_of_a_day": round(100 * float(np.median([y for d, y in best if d > start])), 2),
            "passes": bool(n >= 36 and money / CASH / 3 >= DEPOSIT)}


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    out = None
    if "--out" in argv:
        i = argv.index("--out")
        out = argv[i + 1]
        del argv[i:i + 2]
    step, prices, feeds, eves, eve_dir, daily = argv
    days, names, A, _G, X, sym, _book, _ex, _fno = B25.load(prices, feeds)
    E = [tuple(x.split()) for x in open(eves).read().split("\n") if x]

    def oi_of(d):
        f = os.path.join(eve_dir, d.replace("-", "") + ".csv.gz")
        return read_oi(f) if os.path.exists(f) else None
    sig = signals(E, days, A["c"], sym, oi_of)
    dirs = daily.split(",")
    counts = {"expiries": len(E), "with signals": len(sig), "up": sum(len(v["up"]) for v in sig.values()), "dn": sum(len(v["dn"]) for v in sig.values()),
              "futures days": len({f[:8] for d in dirs for f in os.listdir(d)})}
    if step == "check":
        print(json.dumps(counts, indent=1))
        return 0
    lists = B25.month_lists(days, A)
    tr = trades(days, names, A, X, lists, sig)
    B31.N_LAB, B31.N_STUDY = N_LAB, N_STUDY
    res, span = B31.assess(days, A, X, sym, tr, prices)
    files = {k: B30.read_futures(dirs, k) for k in sorted({f[:8] for d in dirs for f in os.listdir(d)})}
    close_of = lambda d: {s: c for s, _i, ser, _o, _h, _l, c, *_ in B17.read(os.path.join(prices, d + ".zip")) if ser == "EQ"} \
        if os.path.exists(os.path.join(prices, d + ".zip")) else {}
    rows, best = cash_carry(files, close_of)
    rep = {"n_trials": N_LAB + N_STUDY, "sessions": span, "counts": counts, "results": res, "add": [r["id"] for r in res if r["passes"]],
           "cash_carry": {**carry_verdict(rows, best), "signals": len(rows), "by_year": {y: sum(r["day"][:4] == y for r in rows) for y in sorted({r["day"][:4] for r in rows})}}}
    print(json.dumps(rep, indent=1, default=str))
    if out:
        with open(out, "w") as f:
            json.dump({"report": rep, "trades": tr, "carry": rows}, f, default=str)
    return 0


if __name__ == "__main__":
    sys.exit(main())
