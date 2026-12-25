"""
stratlab/regular_split_short.py - shorting shares intraday after a split or bonus. Research only: nothing here trades.

WHY     regular batch 17's SPLIT_5 (buy after a split) LOST 4.5 % gross in five sessions, in 13 of 14 years. This asks whether that
        fall can be earned by an account that may only short intraday.
HONESTY the idea comes from looking at batch 17's result on these same years, FINAL included. FINAL here is therefore not an
        independent look; a pass needs live paper confirmation before it means anything.
PRE-REGISTERED (fixed in this file and committed before any result of these rules was computed; do not tune to results).
Events and data exactly as batch 17's SPLIT rules, any number a day. Short at the open, cover at that session's close (MIS), Rs 1 lakh,
0.15 % slippage a side, raw net.
     SP_D0      the first split-adjusted session itself      SP_D1   the next session
     SP_D1_5    each of the next five sessions               SP_D1_5_L  the same, only companies in ranks 1-400 by traded value
   => N_STUDY = 4.  JUDGE and ADD as batch 17; DSR at N = 350,946 + 4.
KNOWN LIMITS  an upper circuit can trap a short; the broker must allow MIS in the share (small companies often are not); SP_D1_5
        books up to five trades of one event, so its trades are not independent.

    cd algotrader_v4
    python -m stratlab.regular_split_short <dir of bhavcopy zips> [--out report.json]
"""
from __future__ import annotations

import json
import os
import sys

import numpy as np

from . import regular_batch2 as B2
from . import regular_batch14 as B14
from . import regular_batch17 as B17
from . import regular_momrot_pit as P
from . import regular_options as RO

N_LAB = 350946
VARIANTS = {"SP_D0": (0, 0, 0), "SP_D1": (1, 1, 0), "SP_D1_5": (1, 5, 0), "SP_D1_5_L": (1, 5, 1)}


def run(days, names, A, G):
    O, C, V, T = A["o"], A["c"], A["v"], len(days)
    res, lists = {v: [] for v in VARIANTS}, {}
    with np.errstate(invalid="ignore"):
        for j in range(P.WARM, T):
            if days[j][:7] not in lists:
                lists[days[j][:7]] = set(P.the_list(C, V, j, 0, 400))
            for i in np.nonzero(G[:, j] < 0.8)[0]:
                if np.min(np.abs(G[i, j] / B17.RATIOS - 1)) > 0.07:
                    continue
                for v, (a, b, big) in VARIANTS.items():
                    # the ex-day itself: its own value is not known at the open, so the day before must be liquid
                    val = V[i, j - 1] if v == "SP_D0" else V[i, j]
                    if not val >= 5 * B17.CRORE or (big and i not in lists[days[j][:7]]):
                        continue
                    for k in range(j + a, min(j + b, T - 1) + 1):
                        if np.isfinite(O[i, k]) and np.isfinite(C[i, k]):
                            t = B14.book(days, names[i], k, float(O[i, k]), k, float(C[i, k]), -1, 0.0015, "equity_mis", 1e5)
                            if t:
                                res[v].append(t)
    for ts in res.values():
        ts.sort(key=lambda t: (t["j0"], t["symbol"]))
    return res


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    out = argv[argv.index("--out") + 1] if "--out" in argv else None
    days = sorted(f[:-4] for f in os.listdir(argv[0]) if f.endswith(".zip"))
    names, A, _BE, G = B17.panel(days, lambda d: B17.read(os.path.join(argv[0], d + ".zip")))
    tr, sess = run(days, names, A, G), days[P.WARM:]
    RO.N_LAB, RO.N_STUDY = N_LAB, len(VARIANTS)
    vs = B2._var_sr(tr, sess)
    res = [B14.assess({v: ts}, sess, vs, lambda _ts: {})[0] for v, ts in tr.items()]
    rep = {"n_trials": N_LAB + len(VARIANTS), "sessions": [sess[0], sess[-1], len(sess), sess[int(len(sess) * RO.P.DISCOVERY_FRAC)]],
           "results": res, "add": [r["id"] for r in res if r["passes"]]}
    print(json.dumps(rep, indent=1, default=str))
    if out:
        with open(out, "w") as f:
            json.dump({"report": rep, "trades": tr}, f, default=str)
    return 0


if __name__ == "__main__":
    sys.exit(main())
