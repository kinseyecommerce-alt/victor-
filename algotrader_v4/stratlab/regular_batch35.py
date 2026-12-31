"""
stratlab/regular_batch35.py - regular batch 35 (owner, 31 Dec 2026: "Find more in whole internet"): shares picked by the companies' own yearly
accounts: cheap, high return on capital, growing profit, profit backed by cash. Research only: nothing here trades, no agent reads it.

SOURCES   value (Basu 1977), return on equity (Haugen and Baker 1996; Novy-Marx 2013 for its relative), Greenblatt's "magic formula" (2005),
          profit growth, accruals (Sloan 1996). A study of 2002-2025 on NSE shares reports +0.8 % a month before costs for the best against
          the worst fifth by Piotroski's nine-point score. The lab could not test any of them before: it had no accounts.
DATA      the exchange's structured filings of the results to 31 March (stratlab/events_fetch.py lists them), one document a company and year,
          2018-2026, with the minute they became public. A document of a bank, a finance company or an insurer is not used. The consolidated
          accounts if the exchange has them, else the company's own; a change over the year only between two documents of the same kind.
          Balance sheets start in March 2023 and cash flows in March 2021, so Piotroski's score has two years only and is NOT tested.
CHECK     profit / (paid-up capital / face value) must lie between half and twice the reported earnings a share (same sign), else the document
          is dropped (wrong units, empty forms, a split in the year).
KNOWN     the newest accounts published before midnight of the day before the session, not older than those of the year before.
VALUE M   market value = number of shares x printed close of the last session up to the filing, moved with the adjusted close to session j-1.
WHEN      the first session of January, April, July and October; LIST (batch 25: ranks 1-500 by traded value) shares with accounts.
RULES     20 shares each, Rs 1 lakh a trade, in at the opening of that session, out at the opening 55 sessions later (a quarter has 59 or more)
     VALUE_HI     highest profit / M: buy                         VALUE_LO_S   lowest profit / M: short the future (F&O shares only)
     ROE_HI       highest profit / (paid-up capital + reserves), reserves > 0: buy
     MAGIC        smallest sum of the ranks by profit / M and by that return, both above zero: buy
     GROWTH_HI    highest (profit - profit of the year before) / M: buy
     GROWTH_LO_S  lowest of the same: short the future (F&O shares only)
     CASH_HI      highest (operating cash flow - profit) / M, profit > 0: buy (first signals July 2021)
   => N_STUDY = 7.
FILLS, LOCKS, COSTS, JUDGE, ADD, OPEN   batches 25 and 34: 0.15 % slippage a side for buys, 0.10 % for shorts; delivery or futures costs; buys by
          their excess over the equal-weight LIST; DISCOVERY 70 % of the sessions since the first signal, one FINAL look, DSR at the global N.
PRE-REGISTERED: fixed in this file and committed before any result was computed; do not tune to results.
YARDSTICK changed on 31 Dec 2026 after the freeze and before the first run (the documents were still being downloaded), see REGULAR_BATCH36.md:
          a buy is compared with really holding the LIST's shares from the same opening to the same opening (the old daily index was 0.25 % too
          high over 55 sessions), and a short is judged with NIFTY futures bought for the same money (regular_batch36.pair), not alone.
KNOWN LIMITS  about eight years, one new set of accounts a year; companies whose symbol changed and is unknown to the price panel are missing;
          a restated filing is ignored (the first one counts); a split between 31 March and the filing gives a wrong M; dividends not added.

    cd algotrader_v4
    python -m stratlab.regular_batch35 check <bhavcopy zips> <dir with ann/ bm/ ca/ oi/> <dir with plan.json and doc/>      # counts, no result
    python -m stratlab.regular_batch35 run   <the same three> [--out report.json]
"""
from __future__ import annotations

import gzip
import json
import os
import re
import sys
from collections import Counter

import numpy as np

from . import regular_batch17 as B17
from . import regular_batch25 as B25
from . import regular_batch34 as B34
from . import regular_batch36 as B36
from . import regular_momrot_pit as P

N_LAB = 351174
HOLD, TOP = 55, 20
RULES = {"VALUE_HI": ("value_hi", 1, HOLD, False), "VALUE_LO_S": ("value_lo_fno", -1, HOLD, True), "ROE_HI": ("roe_hi", 1, HOLD, False),
         "MAGIC": ("magic", 1, HOLD, False), "GROWTH_HI": ("growth_hi", 1, HOLD, False),
         "GROWTH_LO_S": ("growth_lo_fno", -1, HOLD, True), "CASH_HI": ("cash_hi", 1, HOLD, False)}
N_STUDY = len(RULES)
EVENTS = ("value_hi", "value_lo_fno", "roe_hi", "magic", "growth_hi", "growth_lo_fno", "cash_hi")
NOT_USED = ("BANKING", "NBFC", "_LI_", "_GI_")
FACT = re.compile(r"<[\w-]+:(\w+)\s[^>]*?contextRef=\"(FourD|OneD)\"[^>]*>([^<]*)<")
FIELDS = {"ProfitLossForPeriod": "profit", "PaidUpValueOfEquityShareCapital": "capital", "FaceValueOfEquityShareCapital": "face",
          "BasicEarningsLossPerShareFromContinuingAndDiscontinuedOperations": "eps", "ReserveExcludingRevaluationReserves": "reserves",
          "CashFlowsFromUsedInOperatingActivities": "cash"}


def facts(text):
    """{field: number} of the year (context FourD); the cash flow may stand under the quarter (2021). None if the CHECK fails."""
    out, quarter = {}, {}
    for k, ctx, v in FACT.findall(text):
        k = FIELDS.get(k)
        if k:
            try:
                (out if ctx == "FourD" else quarter).setdefault(k, float(v))
            except ValueError:
                pass
    if "cash" not in out and "cash" in quarter:
        out["cash"] = quarter["cash"]
    if any(not out.get(k) for k in ("profit", "capital", "face", "eps")) or out["capital"] < 0 or out["face"] < 0:
        return None
    out["shares"] = out["capital"] / out["face"]
    return out if 0.5 <= out["profit"] / out["shares"] / out["eps"] <= 2 else None


def accounts(plan, text_of):
    """({name: [(minute, year, facts, facts of the year before or None)] in time order}, counts). plan: [name, year, consolidated, minute, url]."""
    docs, n = {}, Counter()
    for name, fy, cons, t, url in plan:
        file = url.split("/")[-1]
        if any(k in file for k in NOT_USED):
            continue
        text = text_of(file)
        n["asked"] += 1
        f = facts(text) if text else None
        n["no document" if not text else "failed the check" if f is None else "used"] += 1
        if f:
            docs[name, fy, bool(cons)] = (t, f)
    out = {}
    for name, fy in sorted({k[:2] for k in docs}):
        best = None
        for cons in (True, False):                              # consolidated first; a pair of years of one kind before a single year
            now, before = docs.get((name, fy, cons)), docs.get((name, fy - 1, cons))
            if now and (best is None or (best[3] is None and before)):
                best = (now[0], fy, now[1], before[1] if before else None)
        out.setdefault(name, []).append(best)
    return {k: sorted(v, key=lambda r: r[0]) for k, v in out.items()}, n


def firsts(days):
    """The first session of every January, April, July and October."""
    return [j for j in range(1, len(days)) if days[j][:7] != days[j - 1][:7] and days[j][5:7] in ("01", "04", "07", "10")]


def measures(acc, i, j, z, C, days, printed):
    """(profit / M, return, growth / M, (cash - profit) / M) of company i for session j; None where unknown."""
    known = [r for r in acc if r[0] < z[j]]
    if not known:
        return None
    t, fy, f, before = max(known, key=lambda r: r[1])
    y = int(days[j][:4])
    if fy < y - 1:
        return None
    e = int(np.searchsorted(z, t, side="right")) - 1            # the last session up to the day of the filing
    raw = printed(days[e]).get(i) if e >= 0 else None
    if not raw or not np.isfinite(C[i, e]) or not np.isfinite(C[i, j - 1]):
        return None
    m = f["shares"] * raw * C[i, j - 1] / C[i, e]
    own = f["capital"] + f.get("reserves", 0.0)
    return (f["profit"] / m, f["profit"] / own if f.get("reserves", 0.0) > 0 else None,
            (f["profit"] - before["profit"]) / m if before else None,
            (f["cash"] - f["profit"]) / m if f.get("cash") and f["profit"] > 0 else None)


def events(days, names, A, lists, fno, acc, printed):
    """{event: {j: [(company, rank key)]}}, the best first; {j: shares with accounts}."""
    C, z, out, n = A["c"], B25.day0(days), {e: {} for e in EVENTS}, {}
    for j in firsts(days):
        if j < P.WARM:
            continue
        rows = {}
        for i in lists[days[j][:7]]:
            x = measures(acc.get(names[int(i)], ()), int(i), j, z, C, days, printed)
            if x:
                rows[int(i)] = x
        if not rows:
            continue
        n[days[j]] = len(rows)
        top = lambda pairs: sorted(((i, (float(k), names[i])) for i, k in pairs), key=lambda q: q[1])[:TOP]
        out["value_hi"][j] = top((i, -x[0]) for i, x in rows.items() if x[0] > 0)
        out["value_lo_fno"][j] = top((i, x[0]) for i, x in rows.items() if i in fno[j])
        out["roe_hi"][j] = top((i, -x[1]) for i, x in rows.items() if x[1] is not None and x[1] > 0)
        both = [i for i, x in rows.items() if x[0] > 0 and x[1] is not None and x[1] > 0]
        rank = {i: 0 for i in both}
        for q in (0, 1):
            for r, i in enumerate(sorted(both, key=lambda i: (-rows[i][q], names[i]))):
                rank[i] += r
        out["magic"][j] = top(rank.items())
        out["growth_hi"][j] = top((i, -x[2]) for i, x in rows.items() if x[2] is not None and x[2] > 0)
        out["growth_lo_fno"][j] = top((i, x[2]) for i, x in rows.items() if x[2] is not None and x[2] < 0 and i in fno[j])
        out["cash_hi"][j] = top((i, -x[3]) for i, x in rows.items() if x[3] is not None and x[3] > 0)
    return out, n


def trades(days, names, A, X, lists, ev, fno):
    """regular_batch25.run on this study's rules."""
    old = B25.RULES, B25.VARIANTS, B25.SLOTS
    B25.RULES, B25.VARIANTS, B25.SLOTS = RULES, tuple(RULES), {**B25.SLOTS, HOLD: TOP}
    try:
        return B25.run(days, names, A, X, lists, ev, fno)
    finally:
        B25.RULES, B25.VARIANTS, B25.SLOTS = old


def fair(tr, days, A, X, lists, opens):
    """The YARDSTICK paragraph: buys by their excess over holding the LIST, shorts as a pair with NIFTY."""
    O, at, memo = A["o"], {d: j for j, d in enumerate(days)}, {}
    Z = np.where(np.isfinite(O), O, X)
    for j in range(1, Z.shape[1]):
        Z[:, j] = np.where(np.isfinite(Z[:, j]), Z[:, j], Z[:, j - 1])

    def held(a, b):
        if (a, b) not in memo:
            m = lists[days[a][:7]]
            m = m[np.isfinite(O[m, a])]
            memo[a, b] = float(np.mean(Z[m, b] / O[m, a] - 1))
        return memo[a, b]
    out = {}
    for v, ts in tr.items():
        out[v] = []
        for t in ts:
            if t["side"] < 0:
                p = B36.pair(t, opens)
                if p:
                    out[v].append(p)
                continue
            a, b = at[t["entry_date"]], at[t["exit_date"]]
            k = held(a, b) * O[t["co"], a] * t["qty"]
            out[v].append({**t, "net": round(t["net_raw"] - k, 2), "net_2x": round(t["net_2x"] + t["net_raw"] - t["net"] - k, 2)})
    return out


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    out = None
    if "--out" in argv:
        i = argv.index("--out")
        out = argv[i + 1]
        del argv[i:i + 2]
    step, prices, feeds, folder = argv
    days, names, A, _G, X, sym, _book, _ex, fno = B25.load(prices, feeds)
    lists = B25.month_lists(days, A)

    def text_of(file):
        path = os.path.join(folder, "doc", file + ".gz")
        return gzip.decompress(open(path, "rb").read()).decode("utf-8", "replace") if os.path.exists(path) else ""
    acc, n = accounts(json.load(open(os.path.join(folder, "plan.json"))), text_of)
    memo = {}

    def printed(d):
        if d not in memo:
            memo[d] = {sym[r[0]]: r[6] for r in B17.read(os.path.join(prices, d + ".zip")) if r[2] == "EQ" and r[0] in sym}
        return memo[d]
    ev, with_accounts = events(days, names, A, lists, fno, acc, printed)
    counts = {"documents": dict(n), "companies": len(acc), "shares_with_accounts": with_accounts,
              "events": {k: {days[j]: len(x) for j, x in v.items()} for k, v in ev.items()}}
    if step == "check":
        print(json.dumps(counts))
        return 0
    sess = days[min(j for by in ev.values() for j, x in by.items() if x):]
    opens = B36.fund_opens(days, lambda d: B36.fund_row(os.path.join(prices, d + ".zip")))
    tr = fair(trades(days, names, A, X, lists, ev, fno), days, A, X, lists, opens)
    old = B34.N_LAB, B34.N_STUDY
    B34.N_LAB, B34.N_STUDY = N_LAB, N_STUDY
    try:
        res, cut = B34.assess(sess, A, sym, tr, prices)
    finally:
        B34.N_LAB, B34.N_STUDY = old
    rep = {"n_trials": N_LAB + N_STUDY, "sessions": [sess[0], cut, sess[-1], len(sess)], "counts": counts, "results": res,
           "add": [r["id"] for r in res if r["passes"]]}
    print(json.dumps(rep, default=str))
    if out:
        with open(out, "w") as f:
            json.dump({"report": rep, "trades": tr}, f, default=str)
    return 0


if __name__ == "__main__":
    sys.exit(main())
