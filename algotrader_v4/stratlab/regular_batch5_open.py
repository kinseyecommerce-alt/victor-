"""
stratlab/regular_batch5_open.py - does a gap fade's profit need the exact opening price? (28 Dec 2026)

A DIAGNOSTIC on rules that regular_batch5 already tested (GF3_8, the live `gap_close` agent's rule, with GF2_5 and
GF1_3 next to it). No rule is tested, tuned or added here and nothing trades on it: the study's own trades are read
again, on the same daily bars, and two things are measured.

Why: the study enters AT the day's official open (the 09:15 auction print). The paper agents decide a few seconds
AFTER that print (the gap is only known once it exists), so a real order would trade at the market's price of that
moment. On a day when the open was the best price of the day for the trade, that later price can only be worse.

  1. OPEN = BEST: the trades whose open was the day's best entry price (a long: within 0.1 % of the day's low; a
     short: within 0.1 % of the day's high) - their share of the trades and of the profit.
  2. WORSE ENTRY: every entry moved against the trade by 0.1 / 0.2 / 0.3 / 0.5 % of the opening price (exit and costs
     unchanged): net, profit factor, the FINAL window (the study's own cut) and the calendar years still positive.

    cd algotrader_v4
    python -m stratlab.regular_batch5_open <yahoo json dir>
"""
from __future__ import annotations

import json
import sys

from . import protocol as P
from . import regular_batch5 as B5
from . import regular_swing as RS

BEST_TOL = 0.001                              # "the open was the day's best price": within 0.1 %
WORSE = (0.001, 0.002, 0.003, 0.005)          # entries moved against the trade by this share of the opening price
VARIANTS = ("GF3_8", "GF2_5", "GF1_3")


def stats(nets) -> dict:
    nets = [float(x) for x in nets]
    gp = sum(x for x in nets if x > 0)
    gl = -sum(x for x in nets if x < 0)
    return {"trades": len(nets), "net": round(sum(nets), 2), "pf": round(gp / gl, 3) if gl > 0 else None,
            "avg": round(sum(nets) / len(nets), 2) if nets else None}


def open_check(trades: list, o, h, l, row_of: dict, cut: str) -> dict:
    """trades: regular_batch5.run_variant rows (symbol, j0, side, qty, net, entry_date); o / h / l: the study's price
    panel (symbols x sessions); row_of: symbol -> row; cut: first FINAL session (ISO date)."""
    best, rest, worse = [], [], {x: [] for x in WORSE}
    for t in trades:
        i, j, s = row_of[t["symbol"]], t["j0"], int(t["side"])
        op = float(o[i, j])
        edge = float(l[i, j]) if s == 1 else float(h[i, j])        # the day's best entry price for this side
        (best if abs(op / edge - 1) <= BEST_TOL else rest).append(t)
        for x in WORSE:
            worse[x].append((t["entry_date"], float(t["net"]) - op * t["qty"] * x))
    net_all = sum(float(t["net"]) for t in trades)
    out = {"all": stats(t["net"] for t in trades),
           "final": stats(t["net"] for t in trades if t["entry_date"] >= cut),
           "open_best": {**stats(t["net"] for t in best),
                         "share_of_trades": round(len(best) / len(trades), 4) if trades else None,
                         "share_of_net": round(sum(float(t["net"]) for t in best) / net_all, 4) if net_all else None},
           "open_not_best": stats(t["net"] for t in rest), "worse_entry": {}}
    for x, rows in worse.items():
        years: dict = {}
        for d, n in rows:
            years[d[:4]] = years.get(d[:4], 0.0) + n
        out["worse_entry"][f"{x:.1%}"] = {
            "all": stats(n for _d, n in rows), "final": stats(n for d, n in rows if d >= cut),
            "years_positive": sum(v > 0 for v in years.values()), "years": len(years)}
    return out


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    days, syms, A, N = RS.load(argv[0])
    sessions = days[RS.WARM:]
    cut = sessions[int(len(sessions) * P.DISCOVERY_FRAC)]
    row_of = {s: i for i, s in enumerate(syms)}
    rep = {"sessions": len(sessions), "first": sessions[0], "last": sessions[-1], "final_from": cut,
           "best_tol": BEST_TOL, "variants": {}}
    for vid in VARIANTS:
        rep["variants"][vid] = open_check(B5.run_variant(vid, days, syms, A, N), A["o"], A["h"], A["l"], row_of, cut)
    print(json.dumps(rep, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
