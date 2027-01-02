"""
stratlab/regular_batch53.py - regular batch 53 (owner, 1 Jan 2027: "Find more in futures also"): published futures ideas no earlier study had. Research only.

SOURCES   Ariel 1990 (the day before a holiday); Lucca and Moench 2015 (the day before the US Federal Reserve decides); "turnaround Tuesday"
          (a practitioner rule); Hameed and Mian 2015 and Da, Liu and Schaumburg 2014 (reversal against the company's own industry).
CHECKED   not in the notes, catalogues or batches 1-52. Near them: large Friday moves reversed on Monday and BANKNIFTY against NIFTY (builder),
          turn of the month, overnight NIFTY (batch 50), the week after the expiry (batch 33), plain reversal and pairs of shares.
RULES     NIFTY future, 1 position, bought at the close of session a, sold at the close of session b
  HOL_PRE     a = the session before the last one before a weekday holiday, b = that last one
  HOL_OVER    a = the last session before a weekday holiday, b = the next session
  FOMC_PRE    b = the session on the date of a scheduled Fed decision (it comes at 23:30 or 00:30 in India), a = the session before
  FOMC_POST   a = that session, b = the next one
  TURN_TUE    a = a Monday session that closed below the session before, b = the next session
  PANIC_NF    the morning after a day on which batch 52's LIST fell 3 % or more on average: in at that opening, out at the opening 10 sessions
              on, one at a time. The idea comes out of batch 52's own result: its years are NOT unseen
          stock futures: F&O shares with an industry label (batch 52's labels), industries of 3 or more, return minus the industry's mean;
          buy the 10 lowest, sell the 10 highest, same money each, opening to opening
  INDREV_W    5-session return, renewed on the first session of each week
  INDREV_M    21-session return, renewed on the first session of each month
   => N_STUDY = 8: N = 351,384 + 8 = 351,392.
PRICES    NIFTY = the NIFTY 50 fund (NIFTYBEES) of the exchange's daily files, as in batches 36-52; stock futures = the shares' prices. A bought
          future pays CARRY = 7 % a year for the calendar days held (its premium over the index); in INDREV both sides cancel.
COSTS     costs.py "future" charges; slippage a side: NIFTY 0.02 %, stock futures 0.05 %.
JUDGE     one observation = one trade (INDREV: one period, return on the money of one side). EXCESS = net minus NIFTY's ordinary move of the same
          number of sessions (average of all sessions of that part), less the carry (INDREV: nothing to subtract). DISCOVERY = first 70 % of the
          sessions: 60 or more trades, net > 0, EXCESS > 0 in both halves, t of the excess >= 2, PF of the net >= 1.15. Then one FINAL look:
          net > 0 and excess > 0.
REPAIR    after the first run (commit ef6632f holds the file as it ran): PANIC_NF showed -21 % in ten sessions of 2016, which never happened.
          The fund's printed OPENING prices are often wrong. Only PANIC_NF uses them; it now takes stratlab/nifty_open.py. No rule changed.
PRE-REGISTERED: fixed in this file and committed before any result was computed; do not tune to results.

    cd algotrader_v4
    python -m stratlab.regular_batch53 check|run <bhavcopy zips> <dir with ann/ bm/ ca/ oi/> [--out report.json]      # check: counts only
"""
from __future__ import annotations

import json
import os
import sys
from datetime import date, timedelta

import numpy as np

import costs

from . import nifty_open
from . import regular_batch25 as B25
from . import regular_batch33 as B33
from . import regular_batch52 as B52
from . import regular_momrot_pit as P

N_LAB, HOLD, SIDE, CARRY, SLIP_N, SLIP_S = 351384, 10, 10, 0.07, 0.0002, 0.0005
RULES = ("HOL_PRE", "HOL_OVER", "FOMC_PRE", "FOMC_POST", "TURN_TUE", "PANIC_NF", "INDREV_W", "INDREV_M")
N_STUDY = len(RULES)
FOMC = """20120125 20120313 20120425 20120620 20120801 20120913 20121024 20121212 20130130 20130320 20130501 20130619 20130731 20130918 20131030
20131218 20140129 20140319 20140430 20140618 20140730 20140917 20141029 20141217 20150128 20150318 20150429 20150617 20150729 20150917
20151028 20151216 20160127 20160316 20160427 20160615 20160727 20160921 20161102 20161214 20170201 20170315 20170503 20170614 20170726
20170920 20171101 20171213 20180131 20180321 20180502 20180613 20180801 20180926 20181108 20181219 20190130 20190320 20190501 20190619
20190731 20190918 20191030 20191211 20200129 20200429 20200610 20200729 20200916 20201105 20201216 20210127 20210317 20210428 20210616
20210728 20210922 20211103 20211215 20220126 20220316 20220504 20220615 20220727 20220921 20221102 20221214 20230201 20230322 20230503
20230614 20230726 20230920 20231101 20231213 20240131 20240320 20240501 20240612 20240731 20240918 20241107 20241218 20250129 20250319
20250507 20250618 20250730 20250917 20251029 20251210 20260128 20260318 20260429 20260617 20260729 20260916 20261028 20261209""".split()                       # the scheduled meetings' last days, federalreserve.gov; 3 and 15 March 2020 were unscheduled


def charge(move, slip):
    """Charges and slippage of one bought-and-sold (or sold-and-bought) future, as a part of its value."""
    return costs.round_trip_cost(1e6, 1e6 * (1 + move), "future") / 1e6 + slip * (2 + move)


def adjusted(days, rows):
    """{day: (open, close)} in the units of the first day (the factor rule of regular_batch36.fund_opens)."""
    out, k, last = {}, 1.0, None
    for d in days:
        r = rows.get(d)
        if not r or min(r) <= 0:
            continue
        o, c, p = r
        if last and not 0.8 < c / last < 1.25:
            k *= last / (p if not 0.8 < p / last < 1.25 else o)
        out[d], last = (o * k, c * k), c
    return out


def holidays(a: str, b: str) -> bool:
    """A weekday without a session between two sessions?"""
    d, e = date.fromisoformat(a) + timedelta(days=1), date.fromisoformat(b)
    while d < e:
        if d.weekday() < 5:
            return True
        d += timedelta(days=1)
    return False


def windows(days, px, panics):
    """{rule: [(session in, session out, "c" or "o")]} of the six NIFTY rules; panics = the sessions AFTER a panic."""
    T, w = len(days), {r: [] for r in RULES[:6]}
    fed = {f"{x[:4]}-{x[4:6]}-{x[6:]}" for x in FOMC}
    for j in range(P.WARM, T - 1):
        if holidays(days[j], days[j + 1]):
            w["HOL_PRE"].append((j - 1, j, "c"))
            w["HOL_OVER"].append((j, j + 1, "c"))
        if days[j] in fed:
            w["FOMC_PRE"].append((j - 1, j, "c"))
            w["FOMC_POST"].append((j, j + 1, "c"))
        if date.fromisoformat(days[j]).weekday() == 0 and days[j] in px and days[j - 1] in px and px[days[j]][1] < px[days[j - 1]][1]:
            w["TURN_TUE"].append((j, j + 1, "c"))
    free = 0
    for j in sorted(panics):
        if j >= free and j + HOLD < T:
            w["PANIC_NF"].append((j, j + HOLD, "o"))
            free = j + HOLD
    return {r: [(a, b, k) for a, b, k in v if days[a] in px and days[b] in px] for r, v in w.items()}


def nifty(days, px, w):
    """[(session in, session out, net, sessions, carry)]"""
    out = []
    for a, b, k in w:
        i = 0 if k == "o" else 1
        m = px[days[b]][i] / px[days[a]][i] - 1
        c = CARRY * (date.fromisoformat(days[b]) - date.fromisoformat(days[a])).days / 365
        out.append((a, b, m - c - charge(m, SLIP_N), b - a, c))
    return out


def reversal(days, A, fno, ind, step):
    """[(session in, session out, net of the 10 bought and 10 sold, 0, 0)]; step "W" or "M"."""
    O, C, T, back = A["o"], A["c"], len(days), 5 if step == "W" else 21
    key = (lambda d: date.fromisoformat(d).isocalendar()[:2]) if step == "W" else (lambda d: d[:7])
    first, out = [j for j in range(P.WARM, T) if key(days[j]) != key(days[j - 1])], []
    for a, b in zip(first, first[1:]):
        groups = {}
        for i in sorted(fno[a - 1]):
            if int(i) in ind and np.isfinite(C[i, a - 1]) and np.isfinite(C[i, a - 1 - back]) and np.isfinite(O[i, a]):
                groups.setdefault(ind[int(i)], []).append((int(i), C[i, a - 1] / C[i, a - 1 - back] - 1))
        r = sorted((x - np.mean([y for _, y in g]), i) for g in groups.values() if len(g) >= 3 for i, x in g)
        if len(r) < 4 * SIDE:
            continue
        net = []
        for side, pick in ((1, r[:SIDE]), (-1, r[-SIDE:])):
            for _x, i in pick:
                end = O[i, b] if np.isfinite(O[i, b]) else C[i, np.nonzero(np.isfinite(C[i, :b]))[0][-1]]
                m = float(end / O[i, a] - 1)
                net.append(side * m - charge(m, SLIP_S))
        out.append((a, b, sum(net) / SIDE, 0, 0.0))
    return out


def judge(rows, days, px, cut):
    """The DISCOVERY screen, and the FINAL look when it is passed."""
    have = [j for j in range(P.WARM, len(days)) if days[j] in px]
    step = lambda lo, hi: float(np.mean([px[days[b]][1] / px[days[a]][1] - 1 for a, b in zip(have, have[1:]) if lo <= a < hi]))  # noqa: E731
    base = {"disc": step(0, cut), "final": step(cut, len(days))}

    def part(name, lo, hi):
        rs = [(a, n, n - (base[name] * s - c)) for a, _b, n, s, c in rows if lo <= a < hi]
        if len(rs) < 3:
            return {"trades": len(rs)}
        n, x, mid = np.array([r[1] for r in rs]), np.array([r[2] for r in rs]), (lo + hi) / 2
        half = [x[[r[0] < mid for r in rs]], x[[r[0] >= mid for r in rs]]]
        return {"trades": len(rs), "net_%": round(100 * n.mean(), 3), "excess_%": round(100 * x.mean(), 3), "t": round(B33.tstat(x), 2),
                "halves_%": [round(100 * float(h.mean()), 3) if len(h) else None for h in half],
                "pf": round(float(n[n > 0].sum() / max(-n[n < 0].sum(), 1e-9)), 3), "up_%": round(100 * float((n > 0).mean())),
                "worst_%": round(100 * float(n.min()), 2), "ok_halves": bool(all(len(h) and h.mean() > 0 for h in half))}
    d = part("disc", P.WARM, cut)
    d_ok = d["trades"] >= 60 and d["net_%"] > 0 and d["ok_halves"] and d["t"] >= 2 and d["pf"] >= 1.15
    out = {"disc": d, "screen": bool(d_ok), "final": "not looked at (screen failed)", "passes": False}
    if d_ok:
        out["final"] = f = part("final", cut, len(days))
        out["passes"] = bool(f["trades"] and f["net_%"] > 0 and f["excess_%"] > 0)
    return out


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    out = None
    if "--out" in argv:
        i = argv.index("--out")
        out = argv[i + 1]
        del argv[i:i + 2]
    step, prices, feeds = argv
    days, _names, A, _G, _X, sym, _book, _ex, fno = B25.load(prices, feeds)
    lists = B25.month_lists(days, A)
    px = nifty_open.levels(days, prices)                   # REPAIR, see the head; was: adjusted(days, {d: B36.fund_row(...)})
    panics = []
    for j in range(P.WARM, len(days)):
        m = lists[days[j][:7]]
        with np.errstate(invalid="ignore"):
            if np.nanmean(A["c"][m, j - 1] / A["c"][m, j - 2] - 1) <= B52.PANIC:
                panics.append(j)
    ind, w = B52.industries(os.path.join(feeds, "bm"), sym), windows(days, px, panics)
    cut = P.WARM + int(0.7 * (len(days) - P.WARM))
    rows = {r: nifty(days, px, v) for r, v in w.items()}
    for r, s in (("INDREV_W", "W"), ("INDREV_M", "M")):
        rows[r] = reversal(days, A, fno, ind, s)
    print(json.dumps({"sessions": [days[0], days[-1], len(days)], "fund_days": len(px), "cut": days[cut], "fomc": len(FOMC),
                      "trades": {r: [len(v), sum(x[0] < cut for x in v), days[v[0][0]], days[v[-1][1]]] for r, v in rows.items()}}))
    if step == "check":
        return 0
    res = {r: judge(rows[r], days, px, cut) for r in RULES}
    for r in RULES:
        print(r, json.dumps(res[r]))
    if out:
        with open(out, "w") as f:
            json.dump({"cut": days[cut], "results": res, "rows": {r: [(days[a], days[b], round(n, 6)) for a, b, n, *_ in v] for r, v in rows.items()}}, f)
    return 0


if __name__ == "__main__":
    sys.exit(main())
