"""
stratlab/regular_batch34.py - regular batch 34 (owner, 31 Dec 2026: "Find more regular strategies for shares in Git hub"): shares bought or
sold by how much retail traders have borrowed to buy them. Research only: nothing here trades, and no agent reads it.

SOURCES   a search of public repositories found mostly what the lab has tested (momentum, quality, low risk, delivery, bulk deals, opening
          ranges). New here is a kind of information, not a formula: the exchange's daily margin-trading report, share by share. Studies of
          other markets (China, Taiwan, the US) find that borrowed buying is followed by more of the same for days, by weak months when it is
          crowded, and that forced selling pushes prices too low. The short-selling report was looked at too: a handful of rows a day, no use.
DATA      one report a week (Wednesday, or the session before), from the first one the exchange still serves; prices: batch 25's daily panel
          and its LIST (ranks 1-500 by the value traded in the last 126 sessions, rebuilt monthly from the past only).
TIMING    a report is revised two sessions later: it is used from the opening of the THIRD session after its day.
MEASURES  of a LIST share, w = the week's report, w-4 = the report four reports earlier:
  F       amount financed (Rs); LEVEL = F / the average value traded a day in the 21 sessions to the report's day
  Q       F / the adjusted close of that day (financed shares, free of splits); INFLOW = (Q(w) - Q(w-4)) x close / that average value
RULES     every week, 10 shares at most by the measure, Rs 1 lakh a trade, in at the opening of the third session, "hold h" = out at the opening
          h sessions later; 20 positions a rule, one a share
     INFLOW_UP_5       largest INFLOW: buy, 5                       INFLOW_UP_20_S    the same: short the future, 20 (F&O shares only)
     INFLOW_DN_20      most negative INFLOW: buy, 20
     LEVEL_LOW_20      lowest LEVEL among shares with F > 0: buy, 20 LEVEL_HIGH_20_S   highest LEVEL: short the future, 20 (F&O only)
     FORCED_5          price 10 % or more below its close five sessions before the report AND Q down 10 % or more since the last report:
                       buy the largest price falls, 5                FORCED_20         the same, 20
   => N_STUDY = 7.
FILLS, LOCKS, COSTS, JUDGE, ADD, OPEN   batch 25's code: 0.15 % slippage a side for buys, 0.10 % for shorts; delivery costs, futures costs for
          shorts on the cash price; held buys by their excess over the equal-weight LIST; DISCOVERY 70 % of the sessions since the first
          signal, one FINAL look, DSR at the global N; the opening-price check for every rule that passes the screen.
PRE-REGISTERED: fixed in this file and committed before any result was computed; do not tune to results.
REPAIR    after the first run (31 Dec 2026): 15 of the 260 archives begin with a folder and were read as empty. Only `read` was changed (it takes
          the csv file of the archive) and the study was run again; the report shows both runs.
KNOWN LIMITS  a few years only; the amounts are what brokers financed under the exchange's scheme, not borrowing elsewhere; the scheme grew six
          times over the period; a short needs a lot of Rs 5-10 lakh; dividends are not added.

    cd algotrader_v4
    python -m stratlab.regular_batch34 check <bhavcopy zips> <dir with ann/ bm/ ca/ oi/> <report zips>      # counts, no result
    python -m stratlab.regular_batch34 run   <the same three> [--out report.json]
"""
from __future__ import annotations

import json
import os
import sys
import zipfile

import numpy as np

from . import regular_batch14 as B14
from . import regular_batch2 as B2
from . import regular_batch25 as B25
from . import regular_momrot_pit as P
from . import regular_options as RO

N_LAB = 351167
RULES = {"INFLOW_UP_5": ("inflow_up", 1, 5, False), "INFLOW_UP_20_S": ("inflow_up_fno", -1, 20, True),
         "INFLOW_DN_20": ("inflow_dn", 1, 20, False), "LEVEL_LOW_20": ("level_low", 1, 20, False),
         "LEVEL_HIGH_20_S": ("level_high_fno", -1, 20, True), "FORCED_5": ("forced", 1, 5, False), "FORCED_20": ("forced", 1, 20, False)}
N_STUDY = len(RULES)
EVENTS = ("inflow_up", "inflow_up_fno", "inflow_dn", "level_low", "level_high_fno", "forced")
A_WEEK, LAG, BACK, FALL = 10, 3, 4, 0.10


def read(path):
    """{symbol: amount financed in Rs} of one report."""
    z, out, on = zipfile.ZipFile(path), {}, False
    for line in z.read(next(n for n in z.namelist() if n.lower().endswith(".csv"))).decode("latin1").splitlines():
        x = line.strip().split(",")
        if x[0] == "Symbol":
            on = True
        elif on and len(x) >= 4 and x[0]:
            try:
                out[x[0].strip()] = float(x[-1]) * 1e5
            except ValueError:
                pass
    return out


def events(days, names, A, lists, fno, sym, reports):
    """{event: {j: [(company, rank key)]}}; reports: [(day, {symbol: amount})] in order."""
    C, V, at, T = A["c"], A["v"], {d: j for j, d in enumerate(days)}, len(days)
    out, past = {e: {} for e in EVENTS}, []
    for day, rep in reports:
        e = at.get(day)
        if e is None:
            continue
        F = np.zeros(len(names))
        for s, f in rep.items():
            if s in sym:
                F[sym[s]] += f
        with np.errstate(invalid="ignore", divide="ignore"):
            Q = F / C[:, e]
        past.append(Q)
        j = e + LAG
        if j >= T or e < P.WARM:
            continue
        m = lists[days[j][:7]]
        v = V[m, e - 20:e + 1]
        mean = np.where(np.isfinite(v), v, 0).mean(axis=1)
        rows = {k: [] for k in EVENTS}
        for i, a in zip(m, mean):
            i = int(i)
            if not a > 0 or not np.isfinite(C[i, e]):
                continue
            level, f = F[i] / a, i in fno[j]
            if F[i] > 0:
                rows["level_low"].append((i, (level, names[i])))
                if f:
                    rows["level_high_fno"].append((i, (-level, names[i])))
            if len(past) > BACK and np.isfinite(past[-1 - BACK][i]) and (F[i] > 0 or past[-1 - BACK][i] > 0):
                flow = (Q[i] - past[-1 - BACK][i]) * C[i, e] / a
                if flow > 0:
                    rows["inflow_up"].append((i, (-flow, names[i])))
                    if f:
                        rows["inflow_up_fno"].append((i, (-flow, names[i])))
                elif flow < 0:
                    rows["inflow_dn"].append((i, (flow, names[i])))
            if len(past) > 1 and past[-2][i] > 0 and Q[i] <= (1 - FALL) * past[-2][i]:
                r = C[i, e] / C[i, e - 5] - 1
                if r <= -FALL:
                    rows["forced"].append((i, (r, names[i])))
        for k, x in rows.items():
            out[k][j] = sorted(x, key=lambda q: q[1])[:A_WEEK]
    return out


def trades(days, names, A, X, lists, ev, fno):
    """regular_batch25.run on this study's rules."""
    old = B25.RULES, B25.VARIANTS
    B25.RULES, B25.VARIANTS = RULES, tuple(RULES)
    try:
        return B25.run(days, names, A, X, lists, ev, fno)
    finally:
        B25.RULES, B25.VARIANTS = old


def assess(sess, A, sym, tr, prices):
    """Batch 25's verdict on the sessions of this study."""
    RO.N_LAB, RO.N_STUDY = N_LAB, N_STUDY
    cut = sess[int(len(sess) * RO.P.DISCOVERY_FRAC)]
    raw = lambda ts: round(sum(t.get("net_raw", t["net"]) for t in ts))
    res = [B14.assess({v: ts}, sess, B2._var_sr(tr, sess), lambda _ts: {})[0] for v, ts in tr.items()]
    for r in res:
        ts = tr[r["id"]]
        r["raw"], r["screen"] = raw(ts), bool(r["screen"])
        r["gone"] = [sum(t["gone"] for t in ts), raw([t for t in ts if t["gone"]])]
        if r["screen"]:
            r["final_raw"] = raw([t for t in ts if t["entry_date"] >= cut])
            r["passes"] = bool(r["passes"] and r["final_raw"] > 0)
            r["open_check"] = B25.open_check(ts, A, cut)
            r["average_entry"] = B25.average_entry(ts, sym, lambda d: B25.quantities(os.path.join(prices, d + ".zip")), cut)
    return res, cut


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    out = None
    if "--out" in argv:
        i = argv.index("--out")
        out = argv[i + 1]
        del argv[i:i + 2]
    step, prices, feeds, folder = argv
    days, names, A, _G, X, sym, _book, _ex, fno = B25.load(prices, feeds)
    lists = B25.month_lists(days, A)
    reports = [(f[:-4], read(os.path.join(folder, f))) for f in sorted(os.listdir(folder)) if f.endswith(".zip")]
    ev = events(days, names, A, lists, fno, sym, reports)
    first = min(j for by in ev.values() for j, x in by.items() if x)
    sess = days[first:]
    counts = {"reports": [len(reports), reports[0][0], reports[-1][0]], "crore_financed": [round(sum(r.values()) / 1e7) for _d, r in reports[::52]],
              "shares_in_a_report": [len(reports[0][1]), len(reports[-1][1])], "events": {k: sum(len(x) for x in v.values()) for k, v in ev.items()}}
    if step == "check":
        print(json.dumps(counts, indent=1))
        return 0
    tr = trades(days, names, A, X, lists, ev, fno)
    res, cut = assess(sess, A, sym, tr, prices)
    rep = {"n_trials": N_LAB + N_STUDY, "sessions": [sess[0], cut, sess[-1], len(sess)], "counts": counts, "results": res,
           "add": [r["id"] for r in res if r["passes"]]}
    print(json.dumps(rep, indent=1, default=str))
    if out:
        with open(out, "w") as f:
            json.dump({"report": rep, "trades": tr}, f, default=str)
    return 0


if __name__ == "__main__":
    sys.exit(main())
