"""
stratlab/regular_batch44.py - regular batch 44: the end of the lock-in after an IPO (owner's yes, 1 Jan 2027). Research only: nothing
here trades, no agent reads it.

WHY     on a day known in advance many shares may be sold for the first time. Forced or likely sellers are the one kind of share rule that came
        near passing here (splits, ban list, rights). A regulator's study of 242 issues of 2022-2025 reports pressure at the 30-day end
        when anchors sell much, little at the 90-day end.
DATA    batch 25's exchange daily files; the new listings are regular_batch16.ipos: first day in ANY series, in EQ, traded value >= Rs 50 crore.
DATES   the lock-in counts from the ALLOTMENT, which no free file holds: taken as 2 sessions before the listing (listings from December
        2023, when listing three days after the close became the rule), 3 before that. It can be wrong by a day or two: hence windows.
        R = the first session on or after allotment +
          A30   30 days: anchors, all years (from April 2022 half of their shares)
          A90   90 days: the anchors' other half, listings from 10 April 2022
          PRE   6 months for listings from 20 August 2021, one year before: holders from before the IPO who are not promoters
PRE-REGISTERED (fixed in this file and committed before any result was computed; do not tune to results). Rs 1 lakh a trade; a share needs a
mean traded value of Rs 5 crore in the 5 sessions before the trade.
  <A30|A90|PRE>_S   on each of the sessions R-1, R, R+1: short at the open, cover at the close (most of these shares have no future, so a
                    short cannot be kept overnight). 0.15 % slippage a side, intraday costs, plain net
  <A30|A90|PRE>_B   the other side of the pressure: buy the open of session R+3, out at the open 20 sessions later. 0.15 %, delivery costs, judged
                    by the excess over holding regular_batch37's LIST from the same open to the same open
  => N_STUDY = 6.
JUDGE   sessions from the rule's own first trade; DISCOVERY = first 70 %: both halves > 0, PF >= 1.15, >= 150 trades (S) / 60 (B); one FINAL
        look: > 0, PF >= 1.10, half the years, doubled slippage, without its 3 best trades; B also plain net > 0 and a 20-slot portfolio above
        LIST and fund. S: the share of the profit from opens that were the day's high, and the result 0.3 / 0.5 % worse, are reported, and a pass
        must stay positive at 0.3 %. PROVEN only with DSR >= 0.95 at N = 351,326 + 6.
LIMITS  a short in an upper circuit cannot be covered (not modelled); demerged companies listed straight into EQ count as IPOs.

    cd algotrader_v4
    python -m stratlab.regular_batch44 check|run <dir of daily zips> [--out report.json]
"""
from __future__ import annotations

import json
import multiprocessing as mp
import os
import sys
from bisect import bisect_left
from datetime import date, timedelta

import numpy as np

from . import regular_batch2 as B2
from . import regular_batch14 as B14
from . import regular_batch16 as B16
from . import regular_batch17 as B17
from . import regular_batch25 as B25
from . import regular_batch37 as B37
from . import regular_momrot_pit as P
from . import regular_options as RO

N_LAB, SLIP, HOLD, LIQUID = 351326, 0.0015, 20, 5e7
RULES = ("A30_S", "A90_S", "PRE_S", "A30_B", "A90_B", "PRE_B")
N_STUDY = len(RULES)


def ends(days, j):
    """{kind: session R} of a share first listed in session j; R may lie beyond the last session (then left out)."""
    d = days[j]
    a = date.fromisoformat(days[j - (2 if d >= "2023-12-01" else 3)])
    span = {"A30": a + timedelta(30)}
    if d >= "2022-04-10":
        span["A90"] = a + timedelta(90)
    m = a.month + (6 if d >= "2021-08-20" else 12)
    y, m = a.year + (m - 1) // 12, (m - 1) % 12 + 1
    last = (date(y + m // 12, m % 12 + 1, 1) - timedelta(1)).day
    span["PRE"] = date(y, m, min(a.day, last))
    got = {k: bisect_left(days, x.isoformat()) for k, x in span.items()}
    return {k: r for k, r in got.items() if r < len(days)}


def signals(days, new, A):
    """{rule: [(share, entry session)]}; new = [(row, listing session)]. Liquidity reads only the sessions before the entry."""
    out, T = {r: [] for r in RULES}, len(days)
    for i, j in new:
        for kind, r in ends(days, j).items():
            for rule, js in ((kind + "_S", (r - 1, r, r + 1)), (kind + "_B", (r + 3,))):
                for a in js:
                    if P.WARM <= a < T and np.isfinite(A["o"][i, a]) and np.isfinite(A["c"][i, a]):
                        v = A["v"][i, max(0, a - 5):a]
                        if np.isfinite(v).any() and np.nanmean(v) >= LIQUID:
                            out[rule].append((i, a))
    return out


def shorts(ev, days, syms, A):
    out = []
    for i, a in ev:
        o, c = float(A["o"][i, a]), float(A["c"][i, a])
        t = B14.book(days, syms[i], a, o, a, c, -1, SLIP, "equity_mis", 1e5)
        if t:
            out.append({**t, "net_raw": t["net"], "best_open": bool(A["h"][i, a] <= o * 1.0001)})
    return sorted(out, key=lambda t: (t["j0"], t["symbol"]))


def _read(path):
    return B17.read(path), P.read(path), B16.listings(path)


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    out = None
    if "--out" in argv:
        i = argv.index("--out")
        out = argv[i + 1]
        del argv[i:i + 2]
    step, folder = argv
    days = sorted(f[:-4] for f in os.listdir(folder) if f.endswith(".zip"))
    rows, al = {}, {}

    def feed():
        with mp.Pool(4) as pool:
            for d, (r, p, a) in zip(days, pool.imap(_read, [os.path.join(folder, d + ".zip") for d in days], chunksize=8)):
                rows[d], al[d] = p, a
                yield r
    it = feed()
    names, A, _g, sym, _isin, X = B25.prices(days, lambda _d: next(it))
    nm, O, *_ = P.panel(days, rows.get)
    found = [(nm[k], j) for k, j, _h in B16.ipos(days, rows, al.get, O)]
    new = [(sym[s], j) for s, j in found if s in sym]
    lists = B25.month_lists(days, A)
    use = np.unique(np.concatenate(list(lists.values()) + [np.array([i for i, _j in new], int)]))
    at = {int(k): n for n, k in enumerate(use)}
    lists = {m: np.array([at[int(k)] for k in v], int) for m, v in lists.items()}
    new = [(at[int(i)], j) for i, j in new]
    A = {k: A[k][use] for k in "ohlcv"}
    F, real = B37.fill(A, X[use])
    syms = [names[k] for k in use]
    ev = signals(days, new, A)
    tr = {}
    for r, x in ev.items():
        if r.endswith("_S"):
            tr[r] = shorts(x, days, syms, A)
        else:
            tr[r] = B37.money("SWING", [(i, a, float(F["o"][i, a]), a + HOLD, float(F["o"][i, a + HOLD])) for i, a in x
                                        if a + HOLD < len(days)], days, syms, F, lists, real)
    print("days", len(days), days[0], days[-1], "listings", len(found), "in the panel", len(new), "trades", {r: len(t) for r, t in tr.items()},
          "first", {r: t[0]["entry_date"] for r, t in tr.items()}, flush=True)
    if step == "check":                                                # counts only, no result
        return 0
    N, res, b = B37.index(days, folder), [], len(days) - 1
    keep = RO.P.SCREEN_MIN_TRADES
    RO.N_LAB, RO.N_STUDY = N_LAB, N_STUDY
    var = B2._var_sr(tr, days[P.WARM:])
    try:
        for r, ts in tr.items():
            sess = days[ts[0]["j0"]:]
            cut = sess[int(len(sess) * RO.P.DISCOVERY_FRAC)]
            RO.P.SCREEN_MIN_TRADES = {**keep, "intraday": 150 if r.endswith("_S") else B37.MIN_TRADES}
            x = B14.assess({r: ts}, sess, var, lambda _t: {})[0]
            money = [t["entry"] * t["qty"] for t in ts]
            x.update(final_from=cut, raw=round(sum(t["net_raw"] for t in ts)), edge=round(100 * sum(t["net"] for t in ts) / sum(money), 3),
                     no_best3=round(sum(sorted(t["net"] for t in ts)[:-3])))
            if r.endswith("_S"):
                x["best_open"] = [sum(t["best_open"] for t in ts), round(sum(t["net"] for t in ts if t["best_open"]))]
                x["worse"] = {k: round(sum(t["net"] for t in ts) - k / 100 * sum(money)) for k in (0.3, 0.5)}
                x["passes"] = bool(x["passes"] and x["worse"][0.3] > 0)
            elif x["screen"]:
                a = days.index(cut)
                base = {"fund": float(N["o"][b] / N["o"][a]), "list": B37.list_growth(days, F, lists, real, a, b)}
                x["final_raw"] = round(sum(t["net_raw"] for t in ts if t["entry_date"] >= cut))
                x["final_portfolio"] = [round(B37.portfolio(ts, a, b), 3), base]
                x["passes"] = bool(x["passes"] and x["final_raw"] > 0 and x["final_portfolio"][0] > max(base.values()))
            res.append(x)
            print(json.dumps(x, default=str))
    finally:
        RO.P.SCREEN_MIN_TRADES = keep
    if out:
        with open(out, "w") as f:
            json.dump({"results": res, "trades": tr}, f, default=str)
    return 0


if __name__ == "__main__":
    sys.exit(main())
