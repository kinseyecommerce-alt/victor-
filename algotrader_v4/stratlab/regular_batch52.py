"""
stratlab/regular_batch52.py - regular batch 52 (owner, 1 Jan 2027: "Also find more strategies in shares also we missed lot"): published share ideas
that no earlier study had: long-term losers, illiquid shares, the company's industry, and the days after a market panic. Research only.

SOURCES   De Bondt and Thaler 1985 (long-term reversal); Amihud 2002 (illiquidity premium); Moskowitz and Grinblatt 1999 (industry momentum);
          Hou 2007 (large companies lead the small ones of their industry); buying after sharp falls of the market.
DATA      the NSE daily files of batch 25 (splits removed), LIST = the 500 most traded shares of the month, built from the past only. Industry = the
          label in the exchange's board-meeting notices: one label a company. Newer companies mostly have none (437 of 500 labelled in
          2013, 262 in 2026), so the two IND rules are judged against holding the LIST's LABELLED shares only, never the whole LIST.
CHECKED   not in the notes, the catalogues or batches 1-51. Near them: sector INDEX rotation (failed), SEAS12, LOWBETA, STR_W, one-share shocks.
RULES     buys, 20 shares each, Rs 1 lakh a trade; known at the close of session j-1, in at the opening of j, out at the opening `hold` sessions on
  LOSER3Y     first session of a quarter: the lowest return from 756 to 21 sessions back                                       hold 55
  ILLIQ       the same day: the highest mean of |daily move| / traded value over 252 sessions                                  hold 55
  IND_MOM     first session of a month: the 3 industries (5 or more shares) with the best mean 126-session return, their most traded   hold 20
  IND_LAG     first session of a week: in industries of 6 or more, leaders = the third with the most traded value; the other shares by
              the leaders' mean 5-session return minus their own, highest first, above zero                                     hold 5
  PANIC_WEAK / PANIC_STRONG   the LIST's mean close-to-close move of j-1 is -3 % or worse: its largest / smallest fallers       hold 10
   => N_STUDY = 6: N = 351,378 + 6 = 351,384.
FILLS, LOCKS, COSTS   batch 25: 0.15 % slippage a side, delivery costs, no buy at an upper lock, 20 places a rule.
JUDGE     excess over REALLY HOLDING the list named above from the same opening to the same opening (regular_batch35.fair). DISCOVERY = first 70 % of
          the sessions, both halves > 0, PF >= 1.15, >= 60 trades; one FINAL look; the further conditions of batch 14; FINAL plain net > 0;
          PORTFOLIO: 20 equal slots must grow more in FINAL than the NIFTY fund and the LIST (regular_batch37). Opening-price check reported.
          The years are not unseen for the shares as such: a pass is a reason for a paper trial, never a proof.
PRE-REGISTERED: fixed in this file and committed before any result was computed; do not tune to results.

    cd algotrader_v4
    python -m stratlab.regular_batch52 check|run <bhavcopy zips> <dir with ann/ bm/ ca/ oi/> [--out report.json]      # check: counts only
"""
from __future__ import annotations

import gzip
import json
import os
import sys
import warnings
from collections import Counter
from datetime import date

import numpy as np

from . import regular_batch17 as B17
from . import regular_batch25 as B25
from . import regular_batch34 as B34
from . import regular_batch35 as B35
from . import regular_batch36 as B36
from . import regular_batch37 as B37
from . import regular_momrot_pit as P
from . import regular_options as RO

N_LAB, TOP, PANIC = 351378, 20, -0.03
RULES = {"LOSER3Y": ("loser", 1, 55, False), "ILLIQ": ("illiq", 1, 55, False), "IND_MOM": ("ind_mom", 1, 20, False),
         "IND_LAG": ("ind_lag", 1, 5, False), "PANIC_WEAK": ("weak", 1, 10, False), "PANIC_STRONG": ("strong", 1, 10, False)}
N_STUDY = len(RULES)


def industries(folder, sym):
    """{company row: industry}"""
    c = {}
    for f in sorted(os.listdir(folder)):
        for x in json.loads(gzip.open(os.path.join(folder, f)).read()):
            k, s = (x.get("sm_indusrty") or "").strip(), (x.get("bm_symbol") or "").strip()
            if k not in ("", "-", "Miscellaneous") and s in sym:
                c.setdefault(sym[s], Counter())[k] += 1
    return {i: v.most_common(1)[0][0] for i, v in c.items()}


def signals(days, A, lists, ind):
    """{event: {j: [(company, rank key)]}}, the smallest key first; only closes and volumes up to session j-1."""
    C, V, ev = A["c"], A["v"], {k: {} for k in ("loser", "illiq", "ind_mom", "ind_lag", "weak", "strong")}
    with np.errstate(invalid="ignore", divide="ignore"):
        move = np.abs(C[:, 1:] / C[:, :-1] - 1)                                            # move[:, k] = session k+1
        val = C * V
    week = [date.fromisoformat(d).isocalendar()[:2] for d in days]
    best = lambda m, key, ok: sorted(((int(i), float(k)) for i, k, o in zip(m, key, ok) if o and np.isfinite(k)), key=lambda r: (r[1], r[0]))
    for j in range(P.WARM, len(days)):
        month, m = days[j][:7] != days[j - 1][:7], lists[days[j][:7]]
        with np.errstate(invalid="ignore", divide="ignore"), warnings.catch_warnings():
            warnings.simplefilter("ignore")
            if month and days[j][5:7] in ("01", "04", "07", "10"):
                if j > 756:
                    r = C[m, j - 21] / C[m, j - 756] - 1
                    ev["loser"][j] = best(m, r, np.isfinite(r))[:TOP]
                if j > 253:
                    q = np.where(val[m, j - 252:j] > 0, move[m, j - 253:j - 1] / val[m, j - 252:j], np.nan)
                    ev["illiq"][j] = best(m, -np.nanmean(q, axis=1), np.isfinite(q).sum(axis=1) >= 200)[:TOP]
            lab = np.array([ind.get(int(i), "") for i in m])
            size = np.nanmedian(val[m, max(j - 63, 0):j], axis=1)
            if month and j > 126:
                r, got = C[m, j - 1] / C[m, j - 127] - 1, {}
                for k in set(lab) - {""}:
                    w = (lab == k) & np.isfinite(r)
                    if w.sum() >= 5:
                        got[k] = float(r[w].mean())
                top = sorted(got, key=lambda k: (-got[k], k))[:3]
                ev["ind_mom"][j] = best(m, -size, np.isin(lab, top) & np.isfinite(r))[:TOP]
            if week[j] != week[j - 1]:
                r, key = C[m, j - 1] / C[m, j - 6] - 1, np.full(len(m), np.nan)
                for k in set(lab) - {""}:
                    w = np.nonzero((lab == k) & np.isfinite(r) & np.isfinite(size))[0]
                    if len(w) < 6:
                        continue
                    w = w[np.argsort(-size[w], kind="stable")]
                    n = len(w) // 3
                    key[w[n:]] = r[w[n:]] - r[w[:n]].mean()
                ev["ind_lag"][j] = best(m, key, key < 0)[:TOP]
            r = C[m, j - 1] / C[m, j - 2] - 1
            if np.nanmean(r) <= PANIC:
                ev["weak"][j], ev["strong"][j] = best(m, r, np.isfinite(r))[:TOP], best(m, -r, np.isfinite(r))[:TOP]
    return ev


def trades(days, names, A, X, lists, ev, fno):
    old = B25.RULES, B25.VARIANTS, B25.SLOTS
    B25.RULES, B25.VARIANTS, B25.SLOTS = RULES, tuple(RULES), {**B25.SLOTS, 55: TOP, 20: TOP, 10: TOP, 5: TOP}
    try:
        return B25.run(days, names, A, X, lists, ev, fno)
    finally:
        B25.RULES, B25.VARIANTS, B25.SLOTS = old


def labelled(lists, ind):
    return {k: np.array([i for i in v if int(i) in ind], int) for k, v in lists.items()}


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    out = None
    if "--out" in argv:
        i = argv.index("--out")
        out = argv[i + 1]
        del argv[i:i + 2]
    step, prices, feeds = argv
    days, names, A, _G, X, sym, _book, _ex, fno = B25.load(prices, feeds)
    lists = B25.month_lists(days, A)
    ind = industries(os.path.join(feeds, "bm"), sym)
    some, ev = labelled(lists, ind), signals(days, A, lists, ind)
    print(json.dumps({"sessions": [days[0], days[-1], len(days)], "labelled": len(ind), "industries": len(set(ind.values())),
                      "labelled_on_list": {k: len(some[k]) for k in sorted(lists) if k.endswith("-01")},
                      "signal_days": {k: [len(v), sum(map(len, v.values())), min(v, default=None)] for k, v in ev.items()},
                      "panic_years": dict(Counter(days[j - 1][:4] for j in ev["weak"]))}))
    if step == "check":
        return 0
    opens = B36.fund_opens(days, lambda d: B36.fund_row(os.path.join(prices, d + ".zip")))
    raw, tr = trades(days, names, A, X, lists, ev, fno), {}
    for v, ts in raw.items():
        tr.update(B35.fair({v: ts}, days, A, X, some if v.startswith("IND") else lists, opens))
    sess = days[P.WARM:]
    old, keep = (B34.N_LAB, B34.N_STUDY), RO.P.SCREEN_MIN_TRADES
    B34.N_LAB, B34.N_STUDY, RO.P.SCREEN_MIN_TRADES = N_LAB, N_STUDY, {**keep, "intraday": 60}
    try:
        res, cut = B34.assess(sess, A, sym, tr, prices)
    finally:
        (B34.N_LAB, B34.N_STUDY), RO.P.SCREEN_MIN_TRADES = old, keep
    if any(r["screen"] for r in res):
        F, real = B37.fill(A, X)
        a, b = days.index(cut), max(j for j, d in enumerate(days) if d in opens)
        base = {"fund": opens[days[b]] / opens[next(d for d in days[a:] if d in opens)], "list": B37.list_growth(days, F, lists, real, a, b)}
        for r in res:
            if r["screen"]:
                r["final_growth"] = {**base, "rule": B37.portfolio(tr[r["id"]], a, b)}
                r["passes"] = bool(r["passes"] and r["final_growth"]["rule"] > max(base.values()))
    for r in res:
        ts = tr[r["id"]]
        money = sum(t["entry"] * t["qty"] for t in ts) or 1.0
        r["edge_%"], r["plain_%"] = round(100 * sum(t["net"] for t in ts) / money, 2), round(100 * sum(t["net_raw"] for t in ts) / money, 2)
        print(json.dumps(r, default=str))
    if out:
        with open(out, "w") as f:
            json.dump({"cut": cut, "results": res, "trades": tr}, f, default=str)
    return 0


if __name__ == "__main__":
    sys.exit(main())
