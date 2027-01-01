"""
stratlab/regular_batch42.py - regular batch 42: the pullback after an expiry-day jump, built differently (owner, 1 Jan 2027, after
batch 41 failed: "It's my idea you can optimize to your idea"). Research only: nothing here trades, no agent reads it.

WHY     batch 41's purchases lost to two things: the option's own decay on expiry day and a profit that hung on three trades. These are
        four other CONSTRUCTIONS of the idea, not other numbers for the old rules (its depth, candle, hours and jump stay as they are).
HONESTY batch 41's results on the SAME days were known when these were chosen, its FINAL window for one rule included: a pass here is
        weaker evidence than usual and would only justify a paper trial.
DATA    batch 41's: expiry sessions of SENSEX (Aug 2023 -> May 2026) and NIFTY (May 2021 -> May 2026), 1-minute bars.
PRE-REGISTERED (fixed in this file and committed before any result was computed; do not tune to results). One trade a day.
  SPR_H     batch 41's T signal (first 15-minute candle closing up after the half-way pullback): buy that option AND sell the same type
            0.5 % of the index further out, held to 15:15. Sized like a purchase, so the sold option only lowers the cost
  TRD_H/S   the T signal, only in the day's direction: at the signal the index is beyond its 09:15 open and beyond the mean of the
            day's closes so far, on the option's side. Exits batch 41's: held / half price or back at the old high
  IDX_H/S   the jump and the pullback read on the INDEX: a move >= 0.25 % over 15 bars (batch 38's I) from A; its extreme close X; a close
            at least half-way back from X to A (at A or beyond: void); then the first 15-minute candle closing in the move's direction.
            Buy the option 0.25 % IN the money. _H held; _S out when the index closes at A, or at X + (X - A)
  FAD_H     the other side: batch 41's D signal (the pullback itself): sell that option, buy the same type 0.5 % further out, Rs 1 lakh of
            maximum loss, held to 15:15
  => 6 rules on SENSEX and on NIFTY: N_STUDY = 12.
FILLS, JUDGE, PASSES   batch 41's, unchanged. PROVEN additionally DSR >= 0.95 at N = 351,308 + 12.

    cd algotrader_v4
    python -m stratlab.regular_batch42 check|run <hf data dir> [--out report.json]
"""
from __future__ import annotations

import json
import multiprocessing as mp
import sys

import numpy as np

from . import regular_batch38 as B38
from . import regular_batch41 as B41

N_LAB = 351308
E, OUT = B38.E, B38.OUT
WING, ITM = 0.005, 0.0025
RULES = ["SPR_H", "TRD_H", "TRD_S", "IDX_H", "IDX_S", "FAD_H"]
N_STUDY = 2 * len(RULES)


def wing(d, m, k, t):
    """The strike 0.5 % of the index further out of the money than k."""
    st = E.STEP[d.sym]
    return int(k + (1 if t == "CE" else -1) * max(1, round(WING * d.spot["c"][m] / st)) * st)


def with_trend(d, m, t):
    """The index stands beyond its open and beyond the mean of the day's closes, on the option's side, at the close of bar m."""
    side, c = (1 if t == "CE" else -1), d.spot["c"]
    return bool(side * (c[m] - d.spot["o"][0]) > 0 and side * (c[m] - np.nanmean(c[:m + 1])) > 0)


def option_signals(d):
    """{way: (bar, strike, type, high)}: batch 41's D and T of the day, and TRD = the first T that goes with the trend."""
    best = {}
    for (k, t), a in d.chain.items():
        s = B41.signals(a, d.spot, d.sym)
        for w, (m, h) in s.items():
            for name in (w, "TRD") if w == "T" and with_trend(d, m, t) else (w,):
                x = (m, abs(k - d.spot["c"][m]), k, t, h)
                if name not in best or x < best[name]:
                    best[name] = x
    return {w: (m, k, t, h) for w, (m, _n, k, t, h) in best.items()}


def index_signal(d):
    """(signal bar, side, A, X) of the first jump, pullback and turn of the index, or None. Reads only bars up to the signal bar."""
    o, c = d.spot["o"], d.spot["c"]
    a = x = None
    side, back = 0, False
    for m in range(B41.FIRST, B41.LAST + 1):
        v = c[m]
        if not np.isfinite(v):
            continue
        if side and side * (v - a) <= 0:
            side, back = 0, False
        if not side:
            r = c[m - B38.MOVE_BARS]
            if np.isfinite(r) and abs(v / r - 1) >= B38.MOVE:
                side, a, x, back = (1 if v > r else -1), float(r), float(v), False
            continue
        if side * (v - x) > 0:
            x = float(v)
        if not back:
            back = side * (v - (a + x) / 2) <= 0
            continue
        if m % 15 == 14:
            f = o[m - 14:m + 1]
            f = f[np.isfinite(f)]
            if len(f) and side * (v - f[0]) > 0:
                return m, side, a, x
    return None


def plans(d):
    """{rule: Plan} of the session."""
    s, out = option_signals(d), {}
    buy = lambda m, legs, **k: E.Plan(m + 1, OUT, legs, sizing="buy", **k)
    if "T" in s:
        m, k, t, _h = s["T"]
        out["SPR_H"] = buy(m, [E.Leg(k, t, 1), E.Leg(wing(d, m, k, t), t, -1)])
    if "TRD" in s:
        m, k, t, h = s["TRD"]
        px = d.chain[(k, t)]["c"][m]
        out["TRD_H"] = buy(m, [E.Leg(k, t, 1)])
        if h > px:
            out["TRD_S"] = buy(m, [E.Leg(k, t, 1, stop=0.5)], comb_target=float(h / px - 1))
    if "D" in s:
        m, k, t, _h = s["D"]
        out["FAD_H"] = E.Plan(m + 1, OUT, [E.Leg(k, t, -1), E.Leg(wing(d, m, k, t), t, 1)], sizing="defined")
    i = index_signal(d)
    if i:
        m, side, a, x = i
        st = E.STEP[d.sym]
        leg = (int(round(d.spot["c"][m] * (1 - side * ITM) / st) * st), "CE" if side > 0 else "PE", 1)
        out["IDX_H"] = buy(m, [E.Leg(*leg)])
        out["IDX_S"] = buy(m, [E.Leg(*leg)], spot_levels=(a, 2 * x - a), spot_dir=side)
    return out


def work(a):
    data_dir, sym, part, parts = a
    cal, out = [], {v: [] for v in RULES}
    for d in B38.days(data_dir, sym, part, parts):
        cal.append(d.day)
        for v, p in plans(d).items():
            t = B38.one(lambda x, p=p: E.simulate(x, p), d)
            if t:
                out[v].append({**t, "signal": p.entry - 1})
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
              "worst", r["worst_day"], "disc", r["disc"], "screen", r["screen"], "final", r["final"], "f3x", r.get("final_3x"), "fnb3",
              r.get("final_no_best3"), "yrs", r["by_year"], "PASS" if r["passes"] else "", "dsr", r["dsr"])
    if out:
        with open(out, "w") as f:
            json.dump({"results": res, "trades": {s: g[1] for s, g in got.items()}}, f, default=str)
    return 0


if __name__ == "__main__":
    sys.exit(main())
