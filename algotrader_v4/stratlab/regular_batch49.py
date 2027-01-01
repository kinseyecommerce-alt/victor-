"""
stratlab/regular_batch49.py - regular batch 49 (owner, 31 Dec 2026, after a fall put three NIFTY option sellers under water at once; promised for
1 Jan 2027): ONE option position per expiry instead of THREE on the same days. Research only: nothing here trades, no agent reads it.

QUESTION  vrp_winged and opt_ic2510 open in the same minute and opt_wcfri joins them days later: three bets that NIFTY stays calm until the same
          expiry. Is one of them better, with a third of the money or with all of it?
DATA      batch 27's: NIFTY index and front-expiry option 1-minute bars, 24 May 2021 .. 2 Jul 2026, daily India VIX; its entries, strikes, sizes
          (Rs 1 lakh of maximum loss a position) and fills, with the loss limits the app uses since 30 Dec 2026: 2 / 1 / 3 credits.
SEEN      batch 27 printed each strategy's own result over these years (+4.9, +8.2, +3.9 lakh). New here: how their losses fall together,
          and the two rules that take turns. No year is unseen; a pass is a reason for a paper trial, never a proof.
PRE-REGISTERED (fixed in this file and committed before any result was computed; do not tune to results).
  `now`     all three, one unit each. One row an expiry, the sum of its positions. Only expiries in which `now` opens at least two are judged.
  ONLY_W / ONLY_I / ONLY_F    only vrp_winged / opt_ic2510 / opt_wcfri
  TURN_W / TURN_I             vrp_winged / opt_ic2510 first; opt_wcfri only when the first one is already closed by its loss limit (or never opened)
  => N_STUDY = 5: N = 351,362 + 5 = 351,367.
JUDGING   DISCOVERY = expiries in the first 70 % of the sessions, then one FINAL look for those that pass it.
  A. SAME MONEY (three units in the one position): net above `now` in both halves of DISCOVERY, deepest fall and worst expiry not larger.
     FINAL the same, and net above `now` over all at the worse fills.
  B. LESS MONEY (one unit): worst expiry at least 30 % and deepest fall at least 20 % smaller, net at most 20 % lower (batch 27's guard).
     FINAL: worst expiry and deepest fall not larger; over all at the worse fills net within the 20 %.
REPORTED  how often all three lose together, the correlation of their results per expiry, years, results before the assumed slippage.

    cd algotrader_v4
    python -m stratlab.regular_batch49 <hf data dir> <vix.json> [--out report.json]
"""
from __future__ import annotations

import json
import multiprocessing as mp
import sys

import numpy as np

from . import regular_batch9 as B9
from . import regular_batch24 as B24
from . import regular_batch27 as B27
from . import regular_opt_engine as E

N_LAB, N_STUDY = 351362, 5
LIVE = {"vrp_winged": "STOP_2", "opt_ic2510": "STOP_1", "opt_wcfri": "STOP_3"}
W, I, F = LIVE
VERSIONS = {"ONLY_W": (W,), "ONLY_I": (I,), "ONLY_F": (F,), "TURN_W": (W, F), "TURN_I": (I, F)}
KEYS, UNITS, NM = ("net", "worse", "raw"), 3, B24.NM
F_BAR = E.mins(B24.HOLD_RULES[F][1])


def one(job):
    """One expiry: {strategy: {net, worse, raw, out, at}} with the app's loss limits; out / at = last / first bar on the cycle's axis."""
    days, got = job[2], {}
    for s, _y, day, g in B27._cycle(job):
        if s in LIVE:
            v = g[LIVE[s]]
            got[s] = {**{k: v[k] for k in KEYS}, "stopped": v["stopped"], "out": v["out"],
                      "at": days.index(day) * NM + E.mins(B24.HOLD_RULES[s][1])}
    return job[1], days[0], got


def version(got, names, k):
    """Rs of one version in one expiry, one unit a position."""
    if len(names) == 1:
        return got[names[0]][k] if names[0] in got else 0.0
    first, then = (got.get(n) for n in names)
    x = first[k] if first else 0.0
    if then and (first is None or (first["stopped"] and first["out"] <= then["at"])):
        x += then[k]
    return x


def series(rows, v, k="net"):
    return np.array([sum(p[k] for p in g.values()) if v == "now" else version(g, VERSIONS[v], k) for _e, _d, g in rows])


def shape(x):
    up, dn = x[x > 0].sum(), -x[x < 0].sum()
    return {"net": round(float(x.sum())), "pf": round(float(up / dn), 2) if dn else None, "win": round(float((x > 0).mean()), 2),
            "worst": round(float(x.min())), "fall": round(B27.drawdown(x))}


def judge(rows, v, mid, cut):
    day = np.array([d for _e, d, _g in rows])
    D, h1, h2, fin = day < cut, day < mid, (day >= mid) & (day < cut), day >= cut
    x, n = series(rows, v), series(rows, "now")
    less = lambda a, b: a["fall"] <= b["fall"] and a["worst"] >= b["worst"]
    d1, d3, dn = shape(x[D]), shape(UNITS * x[D]), shape(n[D])
    r = {"one": shape(x), "three": shape(UNITS * x), "gain_h": [round(float((UNITS * x - n)[h].sum())) for h in (h1, h2)],
         "worse": round(float(series(rows, v, "worse").sum())), "raw": round(float(series(rows, v, "raw").sum())), "disc_one": d1, "disc_three": d3,
         "years": {y: round(float(x[[d[:4] == y for d in day]].sum())) for y in sorted({d[:4] for d in day})}}
    nw = float(series(rows, "now", "worse").sum())
    a = bool(min(r["gain_h"]) > 0 and less(d3, dn))
    b = bool(d1["worst"] >= (1 - B27.WORST_CUT) * dn["worst"] and d1["fall"] <= (1 - B27.DD_CUT) * dn["fall"] and B27.within(d1["net"], dn["net"]))
    r["screen"] = {"same_money": a, "less_money": b}
    r["passes"] = []
    if a or b:
        fn, f1, f3 = shape(n[fin]), shape(x[fin]), shape(UNITS * x[fin])
        r["final"] = {"now": fn, "one": f1, "three": f3}
        if a and f3["net"] > fn["net"] and less(f3, fn) and UNITS * r["worse"] > nw:
            r["passes"].append("same_money")
        if b and less(f1, fn) and B27.within(r["worse"], nw):
            r["passes"].append("less_money")
    return r


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    out = None
    if "--out" in argv:
        i = argv.index("--out")
        out = argv[i + 1]
        del argv[i:i + 2]
    sess, cycles = B9.jobs_of(*argv)
    with mp.Pool(3) as pool:
        rows = sorted(pool.map(one, cycles, 4))
    rows = [r for r in rows if len(r[2]) >= 2]
    mid, cut = sess[int(len(sess) * 0.35)], sess[int(len(sess) * 0.70)]
    print("expiries", len(cycles), "with two or three positions", len(rows), "three", sum(len(g) == 3 for *_r, g in rows), "split", mid, cut)
    n = series(rows, "now")
    full = [g for *_r, g in rows if len(g) == 3]
    M = np.array([[g[s]["net"] for s in LIVE] for g in full])
    rep = {"now": {**shape(n), "disc": shape(n[[d < cut for _e, d, _g in rows]]), "worse": round(float(series(rows, "now", "worse").sum())),
                   "raw": round(float(series(rows, "now", "raw").sum())),
                   "years": {y: round(float(n[[d[:4] == y for _e, d, _g in rows]].sum())) for y in sorted({d[:4] for _e, d, _g in rows})}},
           "all_three_lose": int((M < 0).all(axis=1).sum()), "correlation": np.round(np.corrcoef(M.T), 2).tolist(),
           "versions": {v: judge(rows, v, mid, cut) for v in VERSIONS}}
    for k, v in {**{k: v for k, v in rep.items() if k != "versions"}, **rep["versions"]}.items():
        print(k, json.dumps(v))
    if out:
        with open(out, "w") as f:
            json.dump({"report": rep, "rows": rows}, f)
    return 0


if __name__ == "__main__":
    sys.exit(main())
