"""
stratlab/regular_batch45.py - regular batch 45: quick option trades (owner, 1 Jan 2027: "Find more scalping strategies").
Research only: nothing here trades, no agent reads it.

WHY     Momentum, volume, VWAP and gap scalps on shares (OPEN_SCALP.md, batches 10, 38, 39) and option tape scalps (batch 19) are
        done. Two quick option trades with a reason of their own were never tested:
        1. THE SETTLEMENT AVERAGE. Index options settle at the average of the index over 15:00 - 15:30, not at its last price. After
           15:10 a growing part of that average is already fixed. Who prices an option by the index of the moment misprices it.
        2. A SHORT HOLD OF A SOLD STRADDLE. The first minutes carry the night's uncertainty, midday carries little movement. Earlier
           studies sold straddles for hours or days (09:16 to 15:15 on expiry day), never for 15 to 60 minutes.
DATA    regular_opt_engine's: NIFTY May 2021 -> Jul 2026, SENSEX Aug 2023 -> Jul 2026, real 1-minute option prices, front expiry.
PRE-REGISTERED (fixed in this file and committed before any result was computed; do not tune to results).
  SETTLEMENT, expiry sessions (batch 38's days). Entry minute t = 15:10 or 15:20. Known: the 1-minute index closes of 15:00 .. t-1
     (k of 30), spot = the last of them, v = standard deviation of the 60 last 1-minute log returns. Settlement ~ normal with
     mean (sum of the k closes + (30 - k) spot) / 30 and deviation spot v sqrt(n (n+1) (2n+1) / 6) / 30, n = 30 - k.
     fair = the option's expected pay-off under it. Options: strikes within 1 % of spot with a close in minute t-1.
       SELL_t  the option with the largest (close - fair)     BUY_t  the option with the largest (fair - close)
     only if that gap is at least 0.01 % of the index (NIFTY about 2.5, SENSEX about 8 points) plus the 1 % fill haircut (Rs 0.05 at
     least). In at the OPEN of minute t, settled at the intrinsic value against the mean of the 15:00 .. 15:29 closes; the entry
     order's costs, and the exercise tax on a bought option that ends in the money. Size: one short leg's Rs 5 L margin, both sides.
  SHORT HOLD, every session that is NOT the expiry day: sell the at-the-money straddle (strike from the last complete minute), no stop:
       OPEN15  09:16 -> 09:31      OPEN30  09:16 -> 09:46      NOON60  12:00 -> 13:00      Size: the engine's Rs 5 L margin.
  => 7 rules on NIFTY and on SENSEX: N_STUDY = 14.
FILLS   the engine's: bar open -+ max(Rs 0.05, 1 %) a side, also with none and with 3 x; costs per leg "option".
JUDGE, PASSES  batch 38's: DISCOVERY = first 70 %, both halves > 0, PF >= 1.15, at least 40 (settlement) / 150 (short hold) trades; one
  FINAL look; FINAL > 0 and PF >= 1.10, also at 3 x slippage and without its 3 best trades; half the years positive; the same rule > 0
  on the other index. PROVEN additionally DSR >= 0.95 at N = 351,332 + 14.

    cd algotrader_v4
    python -m stratlab.regular_batch45 check|run <hf data dir> [--out report.json]
"""
from __future__ import annotations

import json
import math
import multiprocessing as mp
import sys

import numpy as np

import costs

from . import regular_batch38 as B38

N_LAB = 351332
E, M = B38.E, B38.M
T0, T1, NEAR, GAP, VOLBARS = M("15:00"), M("15:30"), 0.01, 0.0001, 60
SET = {f"{s}_{t.replace(':', '')}": (M(t), side) for t in ("15:10", "15:20") for s, side in (("SELL", -1), ("BUY", 1))}
HOLD = {"OPEN15": ("09:16", "09:31"), "OPEN30": ("09:16", "09:46"), "NOON60": ("12:00", "13:00")}
N_STUDY = 2 * (len(SET) + len(HOLD))


def outlook(c, t):
    """(mean, deviation) of the settlement average, from the index closes before minute t; None when one is missing."""
    known, back = c[T0:t], c[t - VOLBARS - 1:t]
    if not np.isfinite(known).all() or np.isfinite(back).sum() < VOLBARS - 5:
        return None
    back = back[np.isfinite(back)]
    n, spot, v = T1 - t, c[t - 1], float(np.std(np.diff(np.log(back))))
    return float((known.sum() + n * spot) / (T1 - T0)), float(spot * v * math.sqrt(n * (n + 1) * (2 * n + 1) / 6) / (T1 - T0))


def fair(mean, dev, k, typ):
    x = (mean - k) * (1 if typ == "CE" else -1)
    if dev <= 0:
        return max(0.0, x)
    z = x / dev
    return x * 0.5 * (1 + math.erf(z / math.sqrt(2))) + dev * math.exp(-z * z / 2) / math.sqrt(2 * math.pi)


def pick(d, t, side):
    """(strike, type, close, fair) of the most mispriced option in the rule's direction, or None."""
    c = d.spot["c"]
    o = outlook(c, t)
    if o is None:
        return None
    best = None
    for (k, typ), a in d.chain.items():
        px = a["c"][t - 1]
        if abs(k / c[t - 1] - 1) > NEAR or not np.isfinite(px) or not np.isfinite(a["o"][t]):
            continue
        f = fair(*o, k, typ)
        edge = side * (f - px) - max(0.05, 0.01 * px) - GAP * c[t - 1]
        if edge >= 0 and (best is None or edge > best[0]):
            best = (edge, k, typ, float(px), f)
    return best[1:] if best else None


def settled(t, side):
    def run(d):
        p = pick(d, t, side)
        end = d.spot["c"][T0:T1]
        if p is None or np.isfinite(end).sum() < 28:
            return None
        k, typ, px, f = p
        final = float(np.nanmean(end))
        pay = max(0.0, (final - k) * (1 if typ == "CE" else -1))
        o = float(d.chain[(k, typ)]["o"][t])
        fill = o + side * E.haircut(o)
        q = E.units(d, E.Plan(t, T1 - 1, [E.Leg(k, typ, -1)]), [o])
        cost = costs.round_trip_cost(*((fill * q, 0.0) if side > 0 else (0.0, fill * q)), "option")
        cost += costs.exercise_stt(pay * q) if side > 0 else 0.0
        return {"symbol": d.sym, "entry_date": d.day, "exit_date": d.day, "net": round(side * (pay - fill) * q - cost, 2),
                "gross": round(side * (pay - o) * q, 2), "cost": round(cost, 2), "qty": q, "legs": [(k, typ, side)],
                "px": px, "fair": round(f, 2), "open": o, "pay": round(pay, 2), "settle": round(final, 2)}
    return run


def held(a, b):
    def run(d):
        k = E.atm(d, M(a))
        return E.simulate(d, E.Plan(M(a), M(b), [E.Leg(k, "CE", -1), E.Leg(k, "PE", -1)]))
    return run


def work(a):
    data_dir, sym, kind = a
    rules = {v: settled(*x) for v, x in SET.items()} if kind == "set" else {v: held(*x) for v, x in HOLD.items()}
    cal, out, last = [], {v: [] for v in rules}, []
    for d in (B38.days(data_dir, sym) if kind == "set" else E.iter_days(data_dir, sym, width=6)):
        if kind == "hold" and (d.dte == 0 or np.isfinite(d.spot["c"]).sum() < 300):
            continue
        cal.append(str(d.day))
        if kind == "set":
            last.append(int(np.isfinite(d.spot["c"][T0:T1]).sum()))
        for v, fn in rules.items():
            t = B38.one(fn, d)
            if t:
                out[v].append(t)
    return f"{sym} {kind}", cal, out, last


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    out = None
    if "--out" in argv:
        i = argv.index("--out")
        out = argv[i + 1]
        del argv[i:i + 2]
    step, data_dir = argv
    got = {}
    with mp.Pool(4) as pool:
        for key, cal, tr, last in pool.imap_unordered(work, [(data_dir, s, k) for k in ("hold", "set") for s in ("NIFTY", "SENSEX")]):
            got[key] = (cal, tr)
            print(key, "sessions", len(cal), cal[0], cal[-1], "trades", {v: len(t) for v, t in tr.items()},
                  "fewest index minutes after 15:00", min(last, default=None))
    if step == "check":                                                # counts only, no result
        return 0
    was = B38.N_LAB, B38.N_STUDY, B38.MIN_DISC, B38.OTHER
    B38.N_LAB, B38.N_STUDY = N_LAB, N_STUDY
    B38.MIN_DISC = {k: 40 if k.endswith("set") else 150 for k in got}
    B38.OTHER = {f"{a} {k}": f"{b} {k}" for k in ("set", "hold") for a, b in (("NIFTY", "SENSEX"), ("SENSEX", "NIFTY"))}
    try:
        res = B38.evaluate(got)
    finally:
        B38.N_LAB, B38.N_STUDY, B38.MIN_DISC, B38.OTHER = was
    for k, r in sorted(res.items()):
        print(k, "n", r["trades"], "win", r["win_rate"], "net", round(r["net"]), "pf", r["pf"], "cuts", r["cuts"], "nb3", r["no_best3"],
              "disc", r["disc"], "screen", r["screen"], "final", r["final"], "f3x", r.get("final_3x"), "yrs", r["by_year"],
              "PASS" if r["passes"] else "", "dsr", r["dsr"])
    if out:
        with open(out, "w") as f:
            json.dump({"results": res, "trades": {s: g[1] for s, g in got.items()}}, f, default=str)
    return 0


if __name__ == "__main__":
    sys.exit(main())
