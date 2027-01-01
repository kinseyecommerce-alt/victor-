"""
stratlab/regular_batch40.py - regular batch 40: shares around the ex-dates of large dividends, rights issues, buybacks and demergers
(owner, 1 Jan 2027: "Let's find a good idea for shares"). Research only: nothing here trades, no agent reads it.

WHY       `split_short` (shares sold intraday on the five sessions after a split or bonus) is one of the few share rules that passed. Its
          explanation, holders come for the entitlement and leave after the ex-date, must hold for other entitlements too, and the
          buying should be seen just before the date. No study looked at the sessions AFTER any other ex-date; before it, only
          splits / bonuses and dividends were tested (not repeated here).
HONESTY   the idea comes from a result on these same years, FINAL included: a pass is no independent proof.
DATA      batch 25's (not committed): the exchange's daily files 2012 -> Dec 2026 and its corporate-actions feed.
EVENT     the first session e of the share on or after the ex-date (at most 7 calendar days later), by the words of the action:
  div       dividends of at least 2 % of the last printed close before e (all amounts of the action added)
  rights    a rights issue        buyback   a buyback by tender (the feed's record dates)        demerger  a demerger or scheme of arrangement
          Left out: a split or bonus of the share within 5 sessions before or on e. An action of two kinds counts in the first that
          fits in the order demerger, buyback, rights, div. Shares in the ordinary series; traded value of e (shorts) / of the
          session before the entry (buys) at least Rs 5 crore.
PRE-REGISTERED (fixed in this file and committed before any result was computed; do not tune to results). Rs 1 lakh a trade.
     DIV_S, RIGHTS_S, BUYBACK_S, DEMERGER_S   short at the open of each of the five sessions after e, covered at that close (MIS):
                                  exactly split_short's rule (SP_D1_5)
     BUYBACK_RUN, RIGHTS_RUN      buy at the open of e-3, sell at the close of e-1 (delivery); no buy when locked at the upper band.
                                  The date is public by then (a record date needs three or more working days' notice)
  => N_STUDY = 6.
FILLS     0.15 % slippage a side (also doubled), the costs of costs.py.
JUDGE     regular_batch14.assess: DISCOVERY = first 70 %, net > 0 in both halves, PF >= 1.15, >= 150 trades (day) / 60 (held); one FINAL
          look: net > 0, PF >= 1.10, half the years positive, > 0 at doubled slippage and without its 3 best trades. Buys are judged by
          their excess over really holding the 500 most traded shares from the same open to the same close.  PROVEN: DSR >= 0.95.
          For every rule also: each entry 0.3 % and 0.5 % worse than the open, and for a screen passer how much comes from opens that
          were the day's best price. To be worth building the result must stay positive with entries 0.3 % worse.
KNOWN LIMITS  whether a broker allows the intraday short of a share at the time is not known; up to five trades of one event are not
          independent; an upper band can trap a short.

    cd algotrader_v4
    python -m stratlab.regular_batch40 check|run <dir of daily zips> <dir with ca/> [--out report.json]
"""
from __future__ import annotations

import bisect
import datetime as dt
import json
import multiprocessing as mp
import os
import re
import sys
from collections import Counter

import numpy as np

from . import regular_batch2 as B2
from . import regular_batch14 as B14
from . import regular_batch17 as B17
from . import regular_batch25 as B25
from . import regular_momrot_pit as P
from . import regular_options as RO

N_LAB = 351290
RULES = {"DIV_S": ("div", "short"), "RIGHTS_S": ("rights", "short"), "BUYBACK_S": ("buyback", "short"),
         "DEMERGER_S": ("demerger", "short"), "BUYBACK_RUN": ("buyback", "run"), "RIGHTS_RUN": ("rights", "run")}
N_STUDY = len(RULES)
MIN_DIV, CRORE, SLIP, LATE = 0.02, 1e7, 0.0015, 7
WORSE = (0.003, 0.005)
KINDS = (("demerger", re.compile(r"demerg|sc?heme of (arrangement|amalgamation and arr)")), ("buyback", re.compile(r"buy ?-?back")),
         ("rights", re.compile(r"\brights\b")), ("div", re.compile(r"dividend")))
BONUS = re.compile(r"bonus (issue )?\d|^bonus|split|sub-? ?division")
AMOUNT = re.compile(r"\br[es]\.? ?(\d+(?:\.\d+)?)")


def kind_of(text):
    """(kind or None, rupees of dividend, split or bonus) of one action."""
    x = " ".join((text or "").lower().split())
    if BONUS.search(x):
        return None, 0.0, True
    k = next((k for k, p in KINDS if p.search(x)), None)
    return k, sum(float(a) for a in AMOUNT.findall(x)) if k == "div" else 0.0, False


def actions(rows, sym, isn):
    """({(company, kind): {ex-date ordinal: rupees}}, {(company, ordinal)} of splits and bonuses)."""
    ev, cut = {}, set()
    for x in rows:
        t = B25.minute(x.get("exDate"))
        i = sym.get((x.get("symbol") or "").strip(), isn.get((x.get("isin") or "").strip()))
        if t is None or i is None:
            continue
        k, rs, split = kind_of(x.get("subject"))
        d = t // B25.DAY_T
        if split:
            cut.add((i, d))
        elif k:
            e = ev.setdefault((i, k), {})
            e[d] = max(e.get(d, 0.0), rs)                          # the same action is listed again when its wording is revised
    return ev, cut


def events(days, A, raw, ev, cut):
    """{kind: [(e, company)]}."""
    nums, O, out, done = [dt.date.fromisoformat(d).toordinal() for d in days], A["o"], {k: [] for k, _p in KINDS}, set()

    def session(i, d):
        j = bisect.bisect_left(nums, d)
        while j < len(nums) and nums[j] <= d + LATE:
            if np.isfinite(O[i, j]):
                return j
            j += 1
        return None
    splits = {(i, session(i, d)) for i, d in cut}
    for (i, k), by in sorted(ev.items(), key=lambda x: [n for n, _p in KINDS].index(x[0][1])):
        for d, rs in sorted(by.items()):
            e = session(i, d)
            if e is None or e < P.WARM or (i, e) in done or any((i, j) in splits for j in range(e - 5, e + 1)):
                continue
            if k == "div":
                w = [raw[j].get(i) for j in range(e - 1, e - 6, -1) if raw[j].get(i)]
                if not w or rs < MIN_DIV * w[0]:
                    continue
            done.add((i, e))
            out[k].append((e, i))
    return {k: sorted(v) for k, v in out.items()}


def run(days, names, A, lists, ev, worse=0.0):
    """{rule: trades}; every entry `worse` (a fraction) away from the open."""
    O, C, V, T = A["o"], A["c"], A["v"], len(days)
    up, _down = B25.locks(A)
    res, memo = {v: [] for v in RULES}, {}

    def held(a, b):
        if (a, b) not in memo:
            m = lists[days[a][:7]]
            r = C[m, b] / O[m, a] - 1
            memo[a, b] = float(np.mean(r[np.isfinite(r)]))
        return memo[a, b]
    for v, (k, way) in RULES.items():
        for e, i in ev[k]:
            if way == "short":
                todo = [(j, j, -1) for j in range(e + 1, min(e + 5, T - 1) + 1)] if V[i, e] >= 5 * CRORE else []
            else:
                todo = [(e - 3, e - 1, 1)] if V[i, e - 4] >= 5 * CRORE and not up[i, e - 3] else []
            for a, b, side in todo:
                if not (np.isfinite(O[i, a]) and np.isfinite(C[i, b])):
                    continue
                t = B14.book(days, names[i], a, float(O[i, a]) * (1 + side * worse), b, float(C[i, b]), side, SLIP,
                             "equity_mis" if side < 0 else "equity_cnc", 1e5)
                if t is None:
                    continue
                t["co"], t["event"] = int(i), e
                if side > 0:
                    x = held(a, b) * O[i, a] * t["qty"]
                    t.update(net_raw=t["net"], net=round(t["net"] - x, 2), net_2x=round(t["net_2x"] - x, 2))
                res[v].append(t)
    for ts in res.values():
        ts.sort(key=lambda t: (t["j0"], t["symbol"]))
    return res


def assess(tr, sess):
    RO.N_LAB, RO.N_STUDY = N_LAB, N_STUDY
    old, vs, res = RO.P.SCREEN_MIN_TRADES, B2._var_sr(tr, sess), []
    try:
        for v, ts in tr.items():
            RO.P.SCREEN_MIN_TRADES = {**old, "intraday": 150 if RULES[v][1] == "short" else 60}
            res += B14.assess({v: ts}, sess, vs, lambda _ts: {})
    finally:
        RO.P.SCREEN_MIN_TRADES = old
    return res


def _read(a):
    return B17.read(a)


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    out = None
    if "--out" in argv:
        i = argv.index("--out")
        out = argv[i + 1]
        del argv[i:i + 2]
    step, folder, feeds = argv
    days = sorted(f[:-4] for f in os.listdir(folder) if f.endswith(".zip"))
    close = []
    with mp.Pool(4) as pool:
        it = iter(pool.imap(_read, [os.path.join(folder, d + ".zip") for d in days], chunksize=8))

        def rows(_d):
            r = next(it)
            close.append([(sys.intern(x[0]), x[6]) for x in r if x[2] == "EQ"])
            return r
        names, A, _G, sym, isn, _X = B25.prices(days, rows)
    raw = [{sym[s]: c for s, c in x if s in sym} for x in close]
    n = [len(x) for x in close]
    acts, cut = actions((x for f in B25._files(os.path.join(feeds, "ca")) for x in B25.rows_of(f)), sym, isn)
    ev = events(days, A, raw, acts, cut)
    lists = B25.month_lists(days, A)
    tr = run(days, names, A, lists, ev)
    sess = days[P.WARM:]
    print("days", len(days), days[0], days[-1], "shares a day least / most", min(n), max(n), "actions", dict(Counter(
        k for (_i, k), by in acts.items() for _ in by)), "splits", len(cut), "events", {k: len(v) for k, v in ev.items()},
        "trades", {v: len(t) for v, t in tr.items()}, flush=True)
    if step == "check":                                                          # counts only, no result
        return 0
    res, split = assess(tr, sess), sess[int(len(sess) * RO.P.DISCOVERY_FRAC)]
    bad = {w: run(days, names, A, lists, ev, w) for w in WORSE}
    for r in res:
        v = r["id"]
        r["worse"] = {str(w): round(sum(t["net"] for t in b[v])) for w, b in bad.items()}
        if "net_raw" in (tr[v] or [{}])[0]:
            r["raw"] = round(sum(t["net_raw"] for t in tr[v]))
        if r["screen"]:
            r["final_worse"] = {str(w): round(sum(t["net"] for t in b[v] if t["entry_date"] >= split)) for w, b in bad.items()}
            r["open_check"] = B25.open_check(tr[v], A, split)
            r["events"] = len({(t["co"], t["event"]) for t in tr[v]})
        print(json.dumps(r, default=str))
    if out:
        with open(out, "w") as f:
            json.dump({"sessions": [sess[0], sess[-1], len(sess), split], "results": res, "trades": tr}, f, default=str)
    return 0


if __name__ == "__main__":
    sys.exit(main())
