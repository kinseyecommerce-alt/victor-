"""
stratlab/regular_gap_pit.py - the opening-gap fades on the companies that were large / mid-size AT THE TIME (NSE's own files).
Research only: nothing here trades.

WHY: regular_momrot_pit.py showed that a list of today's members can create a whole result. gap_close's rule (GF3_8, batch 5) and
batch 14's two passers (MG3_8_SL3, MG8_15) were measured on such lists. This is a robustness check of rules already counted,
not new trials: nothing can be ADDED by it, only confirmed or withdrawn.

FIXED BEFORE ANY RESULT: rules, costs, 10 trades a day, judge = regular_batch14's; lists = regular_momrot_pit.the_list, rebuilt on
the first session of each month from data up to the session before. LARGE = ranks 1-100 (0.05 % a side, as batch 5), MID = ranks
101-200 (0.10 %). Open, high, low, close, previous close = NSE's official file; the gap needs a bar on the previous session.
  LARGE_GF3_8 (gap_close)   MID_3_8   MID_3_8_SL3   MID_8_15
CONFIRMED = screen passes, FINAL net > 0 with PF >= 1.10, and FINAL net > 0 with doubled slippage; else WITHDRAWN.

    cd algotrader_v4
    python -m stratlab.regular_gap_pit <dir of YYYY-MM-DD.zip bhavcopies> [--out report.json]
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
from . import regular_momrot_pit as P
from . import regular_options as RO

RULES = {"LARGE_GF3_8": (0, 100, 0.03, 0.08, None, 0.0005), "MID_3_8": (100, 200, 0.03, 0.08, None, 0.0010),
         "MID_3_8_SL3": (100, 200, 0.03, 0.08, 0.03, 0.0010), "MID_8_15": (100, 200, 0.08, 0.15, None, 0.0010)}


def high_low(path):
    z = zipfile.ZipFile(path)
    out = {}
    for r in csv.DictReader(io.TextIOWrapper(z.open(z.namelist()[0]), "utf-8", errors="replace")):
        old = "SYMBOL" in r
        if (r["SERIES"] if old else r["SctySrs"] or "").strip() == "EQ":
            out[r["SYMBOL" if old else "TckrSymb"].strip()] = (float(r["HIGH" if old else "HghPric"] or 0),
                                                              float(r["LOW" if old else "LwPric"] or 0))
    return out


def trades(days, rows_of, hl_of, C, V, names):
    """names: company index by latest symbol; the day's own symbols are matched through its ISIN / symbol as in P.panel."""
    res = {v: [] for v in RULES}
    sym, isn, n, last = {}, {}, 0, {}
    lists, month = {}, None
    for j, d in enumerate(days):
        rows = {}
        for s, i, o, c, _pc, _v in rows_of(d):
            if o <= 0 or c <= 0:
                continue
            k = sym.get(s, isn.get(i))
            if k is None:
                k, n = n, n + 1
            sym[s] = isn[i] = k
            rows[k] = (s, o, c)
        if j >= P.WARM:
            if d[:7] != month:
                month = d[:7]
                lists = {(lo, hi): set(P.the_list(C, V, j, lo, hi)) for lo, hi in {(r[0], r[1]) for r in RULES.values()}}
            g = {k: r[1] / last[k] - 1 for k, r in rows.items() if k in last}
            hl = None
            for v, (lo, hi, a, b, sl, slip) in RULES.items():
                L = lists[lo, hi]
                ix = [k for k, x in g.items() if k in L and a <= abs(x) <= b and (a < 0.08 or abs(x) > a)]
                for k in sorted(ix, key=lambda k: (-abs(g[k]), names[k]))[:10]:
                    s, p0, p1 = rows[k]
                    side = -1 if g[k] > 0 else 1
                    if sl:
                        hl = hl_of(d) if hl is None else hl
                        st = p0 * (1 - side * sl)
                        if (hl[s][0] >= st) if side < 0 else (hl[s][1] <= st):
                            p1 = st
                    t = B14.book(days, s, j, p0, j, p1, side, slip, "equity_mis", 1e5)
                    if t:
                        res[v].append(t)
        last = {k: r[2] for k, r in rows.items()}
    return res


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    out = None
    if "--out" in argv:
        i = argv.index("--out")
        out = argv[i + 1]
        del argv[i:i + 2]
    days = sorted(f[:-4] for f in os.listdir(argv[0]) if f.endswith(".zip"))
    path = lambda d: os.path.join(argv[0], d + ".zip")
    rows = {d: P.read(path(d)) for d in days}
    names, _O, C, V = P.panel(days, rows.get)
    tr = trades(days, rows.get, lambda d: high_low(path(d)), C, V, names)
    sess = days[P.WARM:]
    RO.N_LAB, RO.N_STUDY = P.N_LAB, P.N_STUDY
    res = B14.assess(tr, sess, B2._var_sr(tr, sess), lambda ts: {})
    for r in res:
        r["confirmed"] = bool(r["screen"] and r["final"]["net"] > 0 and r["final"]["pf"] >= 1.10 and r["final_2x"] > 0)
        r["screen"] = bool(r["screen"])
    rep = {"sessions": [sess[0], sess[-1], len(sess), sess[int(len(sess) * .7)]], "results": res}
    print(json.dumps(rep, indent=1, default=str))
    if out:
        with open(out, "w") as f:
            json.dump({"report": rep, "trades": tr}, f, default=str)
    return 0


if __name__ == "__main__":
    sys.exit(main())
