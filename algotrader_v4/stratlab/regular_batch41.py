"""
stratlab/regular_batch41.py - regular batch 41: buy the PULLBACK after an option's first big jump on expiry day (owner, 1 Jan 2027:
"Also try this", with two charts of the SENSEX 81500 call of 31 Dec 2026: 92 -> 660, back to about 262, then 595 before the
close). Research only: nothing here trades, no agent reads it.

WHY     batch 38 bought DURING the jump and lost. Whether the first fall-back is the better entry was not tested.
HONESTY the idea comes from one afternoon chosen because it worked; that day is not in the data.
DATA    batch 38's option part: expiry sessions of SENSEX (Aug 2023 -> 2026) and NIFTY (May 2021 -> 2026), 1-minute bars.
PRE-REGISTERED (fixed in this file and committed before any result was computed; do not tune to results).
  jump      from 11:30: an option closes at >= 3 x its lowest close L of the 60 bars before; L between batch 38's FLOOR (Rs 5 / Rs 2)
            and 0.25 % of the index (about Rs 200 / Rs 60). H = its highest close since. A close at or below L ends the jump (a new
            one can start).
  pullback  the first close at or below the middle (L + H) / 2
  entries   D  at once
            T  the first 15-minute candle (09:15 grid) ending after the pullback bar that closes above its own open ("it turns")
            R  the first such candle that closes back above the middle ("it takes the zone back")
            One purchase a day, the first signal 11:30 .. 14:45 (several options in one minute: the strike nearest the index), at the
            open of the next minute.
  exits     _H held to 15:15      _S sold at half the price paid, or at the next open once it is back at H
  => 6 rules on SENSEX and on NIFTY: N_STUDY = 12.
FILLS, JUDGE, PASSES   batch 38's, unchanged: Rs 1 lakh of premium, 1 % haircut (also none and 3 x), costs per leg; DISCOVERY = first
  70 %: both halves > 0, PF >= 1.15, >= 40 (SENSEX) / 100 (NIFTY) trades; one FINAL look; FINAL > 0 at 3 x slippage and without its
  3 best trades; the same rule > 0 on the other index. PROVEN additionally DSR >= 0.95 at N = 351,296 + 12.

    cd algotrader_v4
    python -m stratlab.regular_batch41 check|run <hf data dir> [--out report.json]
"""
from __future__ import annotations

import json
import multiprocessing as mp
import sys

import numpy as np

from . import regular_batch38 as B38

N_LAB = 351296
E, M = B38.E, B38.M
LOOK, TIMES, CHEAP, BACK = 60, 3.0, 0.0025, 0.5
FIRST, LAST, OUT = B38.FIRST, B38.LAST, B38.OUT
WAYS = "DTR"
RULES = [f"{w}_{x}" for w in WAYS for x in "HS"]
N_STUDY = 2 * len(RULES)


def signals(a, spot, sym):
    """{way: (signal bar, H)} of one option's minute bars, each way's first one. Only bars up to the signal bar are read."""
    o, c, out = a["o"], a["c"], {}
    low = high = dip = None
    for m in range(FIRST, LAST + 1):
        x = c[m]
        if not np.isfinite(x):
            continue
        if low is not None and x <= low:
            low = high = dip = None
        if low is None:
            w = c[m - LOOK:m]
            if np.isfinite(w).any():
                j = int(np.nanargmin(w))
                if B38.FLOOR[sym] <= w[j] <= CHEAP * spot["c"][m - LOOK + j] and x >= TIMES * w[j]:
                    low, high = float(w[j]), float(x)
            continue
        high = max(high, float(x))
        mid = low + BACK * (high - low)
        if dip is None:
            if x <= mid:
                dip = m
                out.setdefault("D", (m, high))
            continue
        if m % 15 == 14:
            first = o[m - 14:m + 1]
            first = first[np.isfinite(first)]
            if len(first) and x > first[0]:
                out.setdefault("T", (m, high))
                if x > mid:
                    out.setdefault("R", (m, high))
        if len(out) == len(WAYS):
            break
    return out


def day_signals(d):
    """{way: (signal bar, strike, type, H)} of the session."""
    best = {}
    for (k, t), a in d.chain.items():
        for w, (m, h) in signals(a, d.spot, d.sym).items():
            x = (m, abs(k - d.spot["c"][m]), k, t, h)
            if w not in best or x < best[w]:
                best[w] = x
    return {w: (m, k, t, h) for w, (m, _n, k, t, h) in best.items()}


def trade(s, stop):
    def run(d):
        m, k, t, h = s
        px = d.chain[(k, t)]["c"][m]
        return E.simulate(d, E.Plan(m + 1, OUT, [E.Leg(k, t, 1, stop=0.5 if stop else None)], sizing="buy",
                                    comb_target=float(h / px - 1) if stop else None))
    return run


def work(a):
    data_dir, sym, part, parts = a
    cal, out = [], {v: [] for v in RULES}
    for d in B38.days(data_dir, sym, part, parts):
        cal.append(d.day)
        for w, s in day_signals(d).items():
            for x in "HS":
                if x == "S" and s[3] <= d.chain[s[1:3]]["c"][s[0]]:
                    continue                                          # the turning candle already stands at the old high
                t = B38.one(trade(s, x == "S"), d)
                if t:
                    out[f"{w}_{x}"].append({**t, "signal": s[0], "high": s[3]})
    return f"{sym} opt", cal, out


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    out = None
    if "--out" in argv:
        i = argv.index("--out")
        out = argv[i + 1]
        del argv[i:i + 2]
    step, data_dir = argv
    got = {f"{s} opt": ([], {v: [] for v in RULES}) for s in B38.FLOOR}
    with mp.Pool(4) as pool:
        for sym, cal, tr in pool.imap_unordered(work, [(data_dir, s, i, 4) for s in B38.FLOOR for i in range(4)]):
            got[sym][0].extend(cal)
            for v, ts in tr.items():
                got[sym][1][v].extend(ts)
    for sym, (cal, tr) in got.items():
        cal.sort()
        for ts in tr.values():
            ts.sort(key=lambda t: t["entry_date"])
        print(sym, "expiry sessions", len(cal), cal[0], cal[-1], "trades", {v: len(t) for v, t in tr.items()})
    if step == "check":                                                # counts only, no result
        return 0
    was = B38.N_LAB, B38.N_STUDY
    B38.N_LAB, B38.N_STUDY = N_LAB, N_STUDY
    try:
        res = B38.evaluate(got)
    finally:
        B38.N_LAB, B38.N_STUDY = was
    for k, r in res.items():
        print(k, "n", r["trades"], "win", r["win_rate"], "net", round(r["net"]), "pf", r["pf"], "cuts", r["cuts"], "nb3", r["no_best3"],
              "disc", r["disc"], "screen", r["screen"], "final", r["final"], "f3x", r.get("final_3x"), "yrs", r["by_year"],
              "PASS" if r["passes"] else "", "dsr", r["dsr"])
    if out:
        with open(out, "w") as f:
            json.dump({"results": res, "trades": {s: g[1] for s, g in got.items()}}, f, default=str)
    return 0


if __name__ == "__main__":
    sys.exit(main())
