"""
stratlab/regular_batch15.py - regular batch 15 (owner's request 24 Dec 2026: "Find more regular strategies"): the best-known swing
and short-term STOCK rules on MID-SIZE COMPANIES. Research only: nothing here trades.

WHY: batches 2 / 6 and regular_swing ran these rules on 97 NIFTY-100 names, where most failed against simply holding the same
stocks. Momentum and reversal are usually reported to be stronger in smaller companies, and that was not tested.

PRE-REGISTERED (fixed in this file and committed before any result was computed; do not tune to results).
DATA    regular_batch14's 105 names of builder_universe.NIFTY200_SNAPSHOT outside the NIFTY-100 data + NIFTY 50, Yahoo daily bars
        2012-01 .. 2026-12-14. Rs 1 lakh a trade, 0.10 % slippage a side (double the earlier studies'), full costs.
RULES   the earlier studies' own functions, unchanged:
  regular_swing     TURTLE55  GUPPY  HIGH52  NIFTYSHOP  RSI2  MOMROT  BTST
  regular_batch2    MINERVINI  VCP  WEINSTEIN  CRSI
  regular_batch6    STR_W  SEAS12  LOWBETA  MOMREVV (excess)  OVR2  PDR  TOW_DAY  TOW_NIGHT (raw net)
  => N_STUDY = 19.
  Only two things differ: a moving average needs >= 95 % of its bars (the earlier helper counts bars before a listing as zero,
  harmless for the old names, wrong for recent listings), and no trade is counted in a stock's first 260 sessions.
JUDGE   regular_options.judge: DISCOVERY = first 70 % of the sessions, both halves > 0, PF >= 1.15, >= 150 trades; one FINAL look
        for screen passers. Swing / week / month rules on EXCESS = net minus the same money in the equal-weight mid-size names
        over the same days; one-day and overnight rules on raw net. DSR at N = 350,904 (batch 14's N) + 19.
ADD     screen; FINAL net > 0 and PF >= 1.10; half the years positive; FINAL net > 0 with the slippage doubled and without
        its 5 best trades; for the excess rules also FINAL raw net > 0; daily-net correlation < 0.70 with batch 14's MG3_8 (the
        mid-size gap fade) and, among passers, with a passer of higher FINAL PF.
KNOWN LIMITS  SURVIVORSHIP is stronger here than for the NIFTY 100: a name is in today's NIFTY 200 often BECAUSE it rose. The
        equal-weight benchmark removes the average of that, not the part a trend rule can pick up (it buys what kept rising), so
        a pass of a trend rule must be read with doubt; reversal rules are favoured too (no name that never recovered).

    cd algotrader_v4
    python -m stratlab.regular_batch15 <yahoo dir with mid/> <NSEI.json> [--out report.json]
"""
from __future__ import annotations

import json
import os
import sys

import numpy as np

from . import regular_batch2 as B2
from . import regular_batch6 as B6
from . import regular_batch8 as B8
from . import regular_batch14 as B14
from . import regular_options as RO
from . import regular_swing as RS

N_LAB = 350904
SLIP, HIST = 0.0010, 260
SWING = ("TURTLE55", "GUPPY", "HIGH52", "NIFTYSHOP", "RSI2", "MOMROT", "BTST")
SWING2 = ("MINERVINI", "VCP", "WEINSTEIN", "CRSI")
PERIOD = ("STR_W", "SEAS12", "LOWBETA", "MOMREVV")
DAY = ("OVR2", "PDR", "TOW_DAY", "TOW_NIGHT")
VARIANTS = SWING + SWING2 + PERIOD + DAY
N_STUDY = len(VARIANTS)
FINAL_PF, CORR_MAX = 1.10, 0.70


def sma(x, n):
    """Mean of the finite values of the last n columns; NaN with fewer than 95 % of them."""
    ok = np.isfinite(x)
    pad = np.zeros(x.shape[:-1] + (1,))
    s = np.concatenate([pad, np.cumsum(np.where(ok, x, 0.0), axis=-1)], axis=-1)
    k = np.concatenate([pad, np.cumsum(ok, axis=-1)], axis=-1)
    out = np.full(x.shape, np.nan)
    if x.shape[-1] >= n:
        s, k = s[..., n:] - s[..., :-n], k[..., n:] - k[..., :-n]
        out[..., n - 1:] = np.where(k >= 0.95 * n, s / np.maximum(k, 1), np.nan)
    return out


def run(vid, days, syms, A, N, slip):
    """Trades of one rule at one slippage (net already in excess where the rule is judged on it)."""
    keep = RS.sma, RS.SLIP
    RS.sma, RS.SLIP = sma, slip
    try:
        if vid in SWING:
            tr = RS.excess(RS.run_rule(vid, days, syms, A, N, False), A, vid)
        elif vid in SWING2:
            tr = RS.excess(B2.run_swing_rule(vid, days, syms, A, N, False), A, vid)
        elif vid in PERIOD:
            tr = RS.excess(B6.run_period_rule(vid, days, syms, A), A, vid)
        else:
            tr = B6.run_day_rule(vid, days, syms, A)
    finally:
        RS.sma, RS.SLIP = keep
    first = {s: int(np.argmax(np.isfinite(A["c"][i]))) for i, s in enumerate(syms)}
    return [t for t in tr if t["j0"] - first[t["symbol"]] >= HIST]


def both(vid, days, syms, A, N):
    a, b = (run(vid, days, syms, A, N, k * SLIP) for k in (1, 2))
    x2 = {(t["symbol"], t["j0"], t["j1"]): t["net"] for t in b}
    for t in a:                                  # the doubled slippage can only drop a trade by whole-share rounding
        t["net_2x"] = x2.get((t["symbol"], t["j0"], t["j1"]), t["net"] - 2 * SLIP * RS.POS_RS)
    return a


def assess(tr, sess, ref):
    cut = sess[int(len(sess) * RO.P.DISCOVERY_FRAC)]
    vs = B2._var_sr(tr, sess)
    out = []
    for v, ts in tr.items():
        r = RO.judge(v, ts, sess, vs)
        r["years_ok"], r["raw"] = B2.year_ok(ts), round(sum(t.get("net_raw", t["net"]) for t in ts))
        r["corr_mg"], r["passes"] = B8.corr(B8.daily(ts, sess), ref), False
        if r["screen"]:
            fin = [t for t in ts if t["entry_date"] >= cut]
            r["final_2x"] = round(sum(t["net_2x"] for t in fin))
            r["final_no_best5"] = round(sum(sorted(t["net"] for t in fin)[:-5]))
            r["final_raw"] = round(sum(t.get("net_raw", t["net"]) for t in fin))
            r["passes"] = bool(r["final"]["net"] > 0 and r["final"]["pf"] >= FINAL_PF and r["years_ok"] and r["final_2x"] > 0
                               and r["final_no_best5"] > 0 and r["final_raw"] > 0)
        out.append(r)
    add = []
    for r in sorted((r for r in out if r["passes"] and r["corr_mg"] < CORR_MAX), key=lambda r: -r["final"]["pf"]):
        if all(B8.corr(B8.daily(tr[r["id"]], sess), B8.daily(tr[k], sess)) < CORR_MAX for k in add):
            add.append(r["id"])
    return out, add


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    out = None
    if "--out" in argv:
        i = argv.index("--out")
        out = argv[i + 1]
        del argv[i:i + 2]
    days, syms, A, N = B14.load_with_index(os.path.join(argv[0], "mid"), argv[1])
    sess = days[RS.WARM:]
    RO.N_LAB, RO.N_STUDY = N_LAB, N_STUDY
    tr = {v: both(v, days, syms, A, N) for v in VARIANTS}
    ref = B8.daily(B14.run_mid(days, syms, A, N)["MG3_8"], sess)
    res, add = assess(tr, sess, ref)
    rep = {"n_trials": N_LAB + N_STUDY, "names": len(syms), "sessions": [sess[0], sess[-1], len(sess), sess[int(len(sess) * 0.7)]],
           "results": res, "add": add}
    print(json.dumps(rep, indent=1, default=str))
    if out:
        with open(out, "w") as f:
            json.dump({"report": rep, "trades": tr}, f, default=str)
    return 0


if __name__ == "__main__":
    sys.exit(main())
