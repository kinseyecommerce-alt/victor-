"""
stratlab/regular_momrot_pit.py - MOMROT on the companies that were mid-size AT THE TIME. Research only: nothing here trades.

WHY: regular batch 15's one passer, MOMROT (each month buy the 10 stocks with the best 12-month return, last month skipped), was
measured on TODAY's NIFTY 200 members. A stock is often a member because it rose, which is what the rule buys: survivorship.
This test rebuilds the list every month from NSE's own daily files, including companies that later fell, merged or vanished.

PRE-REGISTERED (fixed in this file and committed before any result was computed; do not tune to results).
DATA    NSE equity bhavcopies 2012-01 .. 2026-12-14 (series EQ, ISIN INE...: funds are out). A company is followed through a changed
        symbol (same ISIN) or a changed ISIN (same symbol). Prices are raw: an open more than 20 % away from the previous close
        can only be a split / bonus / demerger (the pre-open band is 20 %), so that overnight return is set to zero.
LIST    on the last session before a month: companies with >= 250 bars in the last 260 sessions, ranked by mean traded value of
        the last 126 sessions.  PIT_MID = ranks 101-200;  PIT_ALL = ranks 1-200.  => N_STUDY = 2.
RULE    regular_swing MOMROT: momentum = close 21 sessions before that session / close 252 before; buy the top 10 at the open of the
        month's first session, Rs 1 lakh each, sell at the open of the next month's first session (no bar that day: the
        first open within 20 sessions; none: HALF the last close). 0.10 % slippage a side, CNC costs.
JUDGE   as batch 15: EXCESS over the equal-weight list held for the same days; screen, FINAL PF >= 1.10, half the years, FINAL with
        doubled slippage, without the 5 best trades, and raw net, all > 0. DSR at N = 350,923 + 2. The rule is worth an agent
        only if PIT_MID passes.
KNOWN LIMITS  traded value stands in for market value; the 1:5 and smaller bonuses and dividends are not adjusted (both sides).

    cd algotrader_v4
    python -m stratlab.regular_momrot_pit <dir of YYYY-MM-DD.zip bhavcopies> [--out report.json]
"""
from __future__ import annotations

import csv
import io
import json
import os
import sys
import zipfile

import numpy as np

from . import regular_batch2 as B2
from . import regular_batch14 as B14
from . import regular_batch15 as B15
from . import regular_options as RO

N_LAB, N_STUDY = 350923, 2
LISTS = {"PIT_MID": (100, 200), "PIT_ALL": (0, 200)}
WARM, TOP, BAND = 260, 10, 0.20


def read(path):
    """[(symbol, isin, open, close, previous close, traded value)] of one day's EQ shares."""
    z = zipfile.ZipFile(path)
    out = []
    for r in csv.DictReader(io.TextIOWrapper(z.open(z.namelist()[0]), "utf-8", errors="replace")):
        old = "SYMBOL" in r
        if (r["SERIES"] if old else r["SctySrs"] or "").strip() != "EQ" or not (r["ISIN"] or "").startswith("INE"):
            continue
        k = ("SYMBOL", "OPEN", "CLOSE", "PREVCLOSE", "TOTTRDVAL") if old else ("TckrSymb", "OpnPric", "ClsPric", "PrvsClsgPric",
                                                                             "TtlTrfVal")
        out.append((r[k[0]].strip(), r["ISIN"].strip(), *(float(r[x] or 0) for x in k[1:])))
    return out


def panel(days, rows_of):
    """Adjusted open / close and traded value, companies x days. rows_of(day) -> read()'s rows."""
    sym, isn, names, cells = {}, {}, [], []
    for j, d in enumerate(days):
        for s, i, o, c, _pc, v in rows_of(d):
            if o <= 0 or c <= 0:
                continue
            k = sym.get(s, isn.get(i))
            if k is None:
                k = len(names)
                names.append(s)
            sym[s] = isn[i] = k
            names[k] = s
            cells.append((k, j, o, c, v))
    O, C, V = (np.full((len(names), len(days)), np.nan) for _ in range(3))
    for k, j, o, c, v in cells:
        O[k, j], C[k, j], V[k, j] = o, c, v
    for k in range(len(names)):
        ix = np.nonzero(np.isfinite(C[k]))[0]
        g = O[k, ix[1:]] / C[k, ix[:-1]]
        f = np.where((g < 1 - BAND) | (g > 1 / (1 - BAND)), g, 1.0)
        adj = np.concatenate([[1.0], np.cumprod(f)])
        O[k, ix] /= adj
        C[k, ix] /= adj
    return names, O, C, V


def months(days):
    return [j for j in range(WARM, len(days)) if days[j][:7] != days[j - 1][:7]]


def the_list(C, V, a, lo, hi):
    ok = np.isfinite(C[:, a - WARM:a]).sum(axis=1) >= 250
    ok &= np.isfinite(C[:, a - 1])
    val = np.where(ok, np.nansum(V[:, a - 126:a], axis=1), -1.0)
    ix = np.argsort(-val, kind="stable")
    return [int(i) for i in ix[lo:hi] if val[i] > 0]


def last_before(C, i, j):
    w = np.nonzero(np.isfinite(C[i, max(0, j - 10):j + 1]))[0]
    return C[i, max(0, j - 10) + w[-1]] if len(w) else np.nan


def exit_price(O, C, i, b):
    w = np.nonzero(np.isfinite(O[i, b:b + 21]))[0]
    if len(w):
        return float(O[i, b + w[0]]), bool(w[0])
    return 0.5 * float(C[i, np.nonzero(np.isfinite(C[i, :b]))[0][-1]]), True


def run(days, names, O, C, V, lo, hi):
    tr, odd, firsts = [], 0, months(days)
    for a, b in zip(firsts, firsts[1:]):
        L = [i for i in the_list(C, V, a, lo, hi) if np.isfinite(O[i, a])]
        x = {i: exit_price(O, C, i, b) for i in L}
        bench = float(np.mean([x[i][0] / O[i, a] - 1 for i in L]))
        mom = {i: last_before(C, i, a - 22) / last_before(C, i, a - 253) - 1 for i in L}
        for i in sorted((i for i in L if np.isfinite(mom[i])), key=lambda i: (-mom[i], names[i]))[:TOP]:
            t = B14.book(days, names[i], a, float(O[i, a]), b, x[i][0], 1, B15.SLIP, "equity_cnc", 1e5)
            if t is None:
                continue
            odd += x[i][1]
            k = bench * O[i, a] * t["qty"]
            t.update(net_raw=t["net"], net=round(t["net"] - k, 2), net_2x=round(t["net_2x"] - k, 2))
            tr.append(t)
    return tr, odd


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    out = None
    if "--out" in argv:
        i = argv.index("--out")
        out = argv[i + 1]
        del argv[i:i + 2]
    days = sorted(f[:-4] for f in os.listdir(argv[0]) if f.endswith(".zip"))
    names, O, C, V = panel(days, lambda d: read(os.path.join(argv[0], d + ".zip")))
    sess = days[WARM:]
    RO.N_LAB, RO.N_STUDY = N_LAB, N_STUDY
    tr, odd = {}, {}
    for v, (lo, hi) in LISTS.items():
        tr[v], odd[v] = run(days, names, O, C, V, lo, hi)
    res, _ = B15.assess(tr, sess, np.zeros(len(sess)))
    for r in res:
        r["screen"], r["passes"] = bool(r["screen"]), bool(r["passes"])
    rep = {"n_trials": N_LAB + N_STUDY, "companies": len(names), "sessions": [sess[0], sess[-1], len(sess), sess[int(len(sess) * .7)]],
           "late_or_missing_exits": odd, "results": res}
    print(json.dumps(rep, indent=1, default=str))
    if out:
        with open(out, "w") as f:
            json.dump({"report": rep, "trades": tr}, f, default=str)
    return 0


if __name__ == "__main__":
    sys.exit(main())
