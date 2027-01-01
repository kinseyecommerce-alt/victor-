"""
stratlab/regular_batch33.py - regular batch 33 (31 Dec 2026): does the market rise in the week after the monthly expiry, on years no study here
has seen? Research only: nothing here trades, and no agent reads it.

WHY       batch 32 (2013-2026) showed all its shares rising about 1.2-1.4 % from the opening of the expiry day to the opening five sessions later.
          It was seen after the run, so it proves nothing on those years. The daily files of 2005-2011 were never downloaded or read before.
RULE      EXPIRY_WEEK (one rule, N_STUDY = 1): buy an index future at the opening of the monthly expiry day, sell at the opening one week later.
  entry   the opening of the last Thursday of the month (the expiry day of those years; a holiday: the session before)
  exit    the opening 7 calendar days later (a holiday: the next session)
  basket  the 50 shares with the largest traded value in the file read last before the entry (the exit day of the month before), equal weights:
          a stand-in for NIFTY, whose opening prices are not in these files. Moves beyond +-30 % are left out (splits, bonuses).
  costs   0.16 % a trade: 0.06 % futures costs and 0.05 % slippage a side
  drift   0.22 % a week is taken off: NIFTY's own average week from Dec 2004 (2,080) to Dec 2011 (4,624). A plain rising market must not pass.
PASSES    when the average after costs AND drift is above 0 with t >= 2.0 over all expiries, and above 0 in 2005-mid 2008 and in mid 2008-2011.
DESCRIBE  after the verdict: the same trade on 2013-2026 (batch 25's panel, today's expiry days, its own drift from all its weeks). These years
          gave the idea; their numbers are no evidence and decide nothing.
PRE-REGISTERED: fixed in this file and committed before any price of 2005-2011 was read; do not tune to results.
KNOWN LIMITS  about 83 trades; the opening prices of shares, not of the future; a stand-in for the index; before Oct 2010 there was no
          opening auction, a first trade can be a small one.

    cd algotrader_v4
    python -m stratlab.regular_batch33 run <dir with the 2005-2011 files> <pairs.txt> [<bhavcopy zips> <feeds> <eves.txt>]
"""
from __future__ import annotations

import csv
import io
import json
import math
import os
import sys
import zipfile

import numpy as np

N_LAB, N_STUDY = 351166, 1
TOP, WILD, COST, DRIFT, T_MIN, MIDDLE = 50, 0.30, 0.0016, 0.0022, 2.0, "2008-07-01"


def read(path):
    """{symbol: (opening price, traded value)} of the ordinary shares of one day."""
    z, out = zipfile.ZipFile(path), {}
    for r in csv.DictReader(io.TextIOWrapper(z.open(z.namelist()[0]), "utf-8", errors="replace")):
        if (r["SERIES"] or "").strip() == "EQ" and float(r["OPEN"] or 0) > 0:
            out[r["SYMBOL"].strip()] = float(r["OPEN"]), float(r["TOTTRDVAL"] or 0)
    return out


def trades(pairs, file_of):
    """[(entry day, exit day, the basket's move, shares)]; the first pair only gives the list of the second."""
    out, before = [], None
    for a, b in pairs:
        x, y = file_of(a), file_of(b)
        if before:
            top = sorted(before, key=lambda s: (-before[s][1], s))[:TOP]
            m = [y[s][0] / x[s][0] - 1 for s in top if s in x and s in y]
            m = [v for v in m if abs(v) <= WILD]
            out.append((a, b, float(np.mean(m)), len(m)))
        before = y
    return out


def tstat(x):
    x = np.asarray(x, float)
    return float(x.mean() / (x.std(ddof=1) / math.sqrt(len(x)))) if len(x) > 2 and x.std(ddof=1) > 0 else 0.0


def verdict(rows, drift=DRIFT):
    net = [(a, m - COST - drift) for a, _b, m, _n in rows]
    h1, h2 = [v for a, v in net if a < MIDDLE], [v for a, v in net if a >= MIDDLE]
    pct = lambda v: round(100 * float(np.mean(v)), 3)
    r = {"trades": len(rows), "move_pct": pct([m for _a, _b, m, _n in rows]), "after_costs_pct": pct([m - COST for _a, _b, m, _n in rows]),
         "after_costs_and_drift_pct": pct([v for _a, v in net]), "t": round(tstat([v for _a, v in net]), 2), "halves_pct": [pct(h1), pct(h2)],
         "up": sum(m > 0 for _a, _b, m, _n in rows), "worst_pct": round(100 * min(m for _a, _b, m, _n in rows), 2)}
    r["passes"] = bool(np.mean([v for _a, v in net]) > 0 and r["t"] >= T_MIN and np.mean(h1) > 0 and np.mean(h2) > 0)
    return r


def later_years(prices, feeds, eves):
    """The same trade on 2013-2026: 50 largest of the month before, five sessions, against every other start day of a week."""
    from . import regular_batch25 as B25
    from . import regular_momrot_pit as P
    days, _names, A, _G, _X, _sym, *_ = B25.load(prices, feeds)
    at, O, V = {d: j for j, d in enumerate(days)}, A["o"], A["v"]
    lists = {}

    def move(j):
        k = days[j][:7]
        if k not in lists:
            lists[k] = np.argsort(-np.nan_to_num(np.nanmean(np.where(np.isfinite(V[:, j - 21:j]), V[:, j - 21:j], 0), axis=1)))[:TOP]
        with np.errstate(invalid="ignore"):
            return float(np.nanmean(O[lists[k], j + 5] / O[lists[k], j] - 1))
    T = len(days) - 5
    js = [at[x.split()[1]] for x in open(eves).read().split("\n") if x]
    hit = {j for j in js if P.WARM <= j < T}
    every = {j: move(j) for j in range(P.WARM, T)}
    base = float(np.mean([v for j, v in every.items() if j not in hit]))
    out = {"other_weeks_pct": round(100 * base, 3)}
    for nm, f in (("2013-2026", lambda d: True), ("to Oct 2022", lambda d: d < "2022-10-21"), ("since Oct 2022", lambda d: d >= "2022-10-21"),
                  ("since Sep 2025", lambda d: d >= "2025-09-01"), *((y, lambda d, y=y: d[:4] == y) for y in sorted({days[j][:4] for j in hit}))):
        m = np.array([every[j] for j in sorted(hit) if f(days[j])])
        out[nm] = {"trades": len(m), "move_pct": round(100 * m.mean(), 3), "after_costs_and_other_weeks_pct": round(100 * (m.mean() - COST - base), 3),
                   "t": round(tstat(m - COST - base), 2), "up": int((m > 0).sum()), "worst_pct": round(100 * m.min(), 2)}
    return out


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    folder, pairs = argv[1:3]
    rows = trades([tuple(x.split()) for x in open(pairs).read().split("\n") if x], lambda d: read(os.path.join(folder, d + ".zip")))
    rep = {"n_trials": N_LAB + N_STUDY, "verdict": verdict(rows), "fewest_shares": min(r[3] for r in rows),
           "by_year": {y: round(100 * float(np.mean([r[2] for r in rows if r[0][:4] == y])), 2) for y in sorted({r[0][:4] for r in rows})}}
    if len(argv) > 3:
        rep["later_years"] = later_years(*argv[3:6])
    print(json.dumps(rep, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
