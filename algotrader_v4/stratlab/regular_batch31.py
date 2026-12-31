"""
stratlab/regular_batch31.py - regular batch 31 (owner, 31 Dec 2026: "Find more shares strategies it's very low only 7"): shares bought
or sold after company filings of kinds no earlier study used. Research only: nothing here trades, and no agent reads it.

NEW       batch 25 traded large one-day MOVES (with and without news) and order wins; batches 26 and 28 split other trades by news. Here
          the filing itself is the signal, whatever the price did, and the kinds are new: buybacks, share sales to institutions, issues
          to chosen investors, exits of the top managers and auditors, investor meetings, rating changes.
DATA      batch 25's (none of it committed): the exchange's daily files 2012-2026 and its feeds of announcements, board meetings,
          corporate actions and F&O lists; loaded by regular_batch25.load.
LIST      ranks 1-500 by the value traded in the last 126 sessions, rebuilt monthly from the past only (as batch 25).
EVENT     a filing after 09:00 of session j-1 and before 09:00 of j, the FIRST of its class of that company in 60 days, share in the
          LIST, no results filing in the same hours. Classes, by the kind's name and the text (read without prices before the freeze):
  buyback   a buyback of the company's own shares (kinds "Buyback", "Public Announcement - Buyback of Shares")
  qip       a sale of new shares to institutions (kind "Qualified Institutional Placement")
  pref      shares or warrants issued to chosen investors, often the owners (kinds of preferential issues and warrants)
  exit      the chief executive, managing director, finance chief or statutory auditor leaves (the text names the office)
  meet      notice of a meeting with analysts or investors that has nothing to do with results: no results in the 10 sessions before,
            and no board meeting for results within the next 20 days that was already called at the time; no recording, transcript
            or link of a meeting that is over
  rate_up / rate_dn  a filing on credit ratings whose text says upgraded / downgraded
PRE-REGISTERED (fixed in this file and committed before any result was computed; do not tune to results). Rs 1 lakh a trade, in at the
opening price of j, "hold h" = out at the opening price of j+h. The direction is the one of the literature.
     BUYBACK_5, BUYBACK_20   buy (positive announcements in India, IIM-A and others)
     QIP_5, QIP_20           buy (institutions paid that price; the literature is mixed)
     PREF_5, PREF_20         buy (owners and chosen investors put money in)
     EXIT_5_S                short the future, F&O shares only (bad news travels slowly)
     MEET_5, MEET_20         buy (the price drifts up before investor meetings)
     RATEUP_20               buy
   => N_STUDY = 10. A class with fewer than 150 discovery trades cannot pass the screen; it is a trial all the same.
FILLS, LOCKS, SLOTS, JUDGE, ADD, OPEN   as batch 25, by its own code: 0.15 % slippage a side for buys, 0.10 % for shorts; delivery
          costs, futures costs for shorts on the cash price; 20 positions a rule, one a company, the larger traded value first; held
          buys are judged by their excess over the equal-weight LIST; DISCOVERY 70 %, one FINAL look, DSR at the global N; the standing
          opening-price check for every rule that passes the screen.
KNOWN LIMITS  most rating filings do not say the direction, and many filings of the last years only say "has informed the Exchange
          about ...": such rating filings are left out. Dividends are not added. A buy needs the opening price.

    cd algotrader_v4
    python -m stratlab.regular_batch31 check <dir of bhavcopy zips> <dir with ann/ bm/ ca/ oi/>      # counts, no result
    python -m stratlab.regular_batch31 run   <the same two> [--out report.json]
"""
from __future__ import annotations

import json
import os
import re
import sys
from collections import Counter

import numpy as np

from . import regular_batch14 as B14
from . import regular_batch17 as B17
from . import regular_batch2 as B2
from . import regular_batch25 as B25
from . import regular_momrot_pit as P
from . import regular_options as RO

N_LAB = 351151
RULES = {"BUYBACK_5": ("buyback", 1, 5, False), "BUYBACK_20": ("buyback", 1, 20, False),
         "QIP_5": ("qip", 1, 5, False), "QIP_20": ("qip", 1, 20, False),
         "PREF_5": ("pref", 1, 5, False), "PREF_20": ("pref", 1, 20, False),
         "EXIT_5_S": ("exit", -1, 5, True),
         "MEET_5": ("meet", 1, 5, False), "MEET_20": ("meet", 1, 20, False),
         "RATEUP_20": ("rate_up", 1, 20, False)}
N_STUDY = len(RULES)
CLASSES = ("buyback", "qip", "pref", "exit", "meet", "rate_up", "rate_dn")
FIRST = 60 * B25.DAY_T
QUIET, AHEAD = 10, 20 * B25.DAY_T

LEAVES = re.compile(r"resign|cessation|ceased|step(s|ped)? down|relinquish")
OFFICE = re.compile(r"chief executive|\bceo\b|managing director|chief financial|\bcfo\b|statutory auditor")
OVER = re.compile(r"record|transcript|outcome|audio|video|link|concluded|\bheld on\b")
UP, DOWN = re.compile(r"upgrad|improved|revised upward"), re.compile(r"downgrad|revised downward|lowered")


def class_of(kind, text):
    """The class of one filing by its kind and text, or None."""
    k, x = " ".join(kind.lower().split()), " ".join((text or "").lower().split())
    if k in ("buyback", "buy back", "public announcement - buyback of shares"):
        return "buyback"
    if k.startswith("qualified institutional"):
        return "qip"
    if re.match(r"(preferential (issue|allotment)|issue of warrants|warrants)", k):
        return "pref"
    if k == "resignation of statutory auditor" or k == "resignation of chief financial officer":
        return "exit"
    if (k.startswith(("resignation", "cessation", "change in director")) and LEAVES.search(k + " " + x) and OFFICE.search(x)
            and "company secretary" not in x):
        return "exit"
    if k.startswith(("analysts", "schedule of analysts")):
        return None if OVER.search(x) else "meet"
    if k.startswith("credit rating"):
        a, b = bool(UP.search(x)), bool(DOWN.search(x))
        return "rate_up" if a and not b else "rate_dn" if b and not a else None
    return None


def filings(folder):
    """(symbol, ISIN, minute, class, False) of every filing of a class, at the time it was published."""
    for f in B25._files(folder):
        for r in B25.rows_of(f):
            c = class_of(r.get("desc") or "", r.get("attchmntText"))
            t = B25.minute(r.get("an_dt")) if c else None
            if t is not None:
                yield (r.get("symbol") or "").strip(), (r.get("sm_isin") or "").strip(), max(t, B25.minute(r.get("exchdisstime")) or t), c, False


def called(folder):
    """(symbol, ISIN, minute of the notice, minute of 00:00 of the day) of every board meeting called for results."""
    for f in B25._files(folder):
        for x in B25.rows_of(f):
            t, day = B25.minute(x.get("bm_timestamp")), B25.minute(x.get("bm_date"))
            if t is not None and day is not None and B25.BOARD_R.search(f"{x.get('bm_purpose') or ''} {x.get('bm_desc') or ''}"):
                yield (x.get("bm_symbol") or "").strip(), (x.get("sm_isin") or "").strip(), t, day


def events(days, names, A, lists, mine, book, soon):
    """{class: {j: [(company, rank key)]}}; mine: Book of the classes, book: batch 25's, soon: {company: [(notice, meeting day)]}."""
    z = B25.day0(days) + B25.OPEN_T
    inlist = {m: set(int(i) for i in v) for m, v in lists.items()}
    out = {c: {} for c in CLASSES}
    for c in CLASSES:
        for i, t in mine.of(c):
            j = int(np.searchsorted(z, t, side="right"))                             # the first session whose 09:00 comes after it
            if not P.WARM <= j < len(days) or t < z[j - 1] or i not in inlist[days[j][:7]]:
                continue
            if mine.any(c, i, t - FIRST, t) or book.any("R", i, z[j - 1], z[j]):
                continue
            if c == "meet" and (book.any("R", i, z[j - QUIET], z[j])
                                or any(n < z[j] and z[j] - B25.DAY_T <= d <= z[j] + AHEAD for n, d in soon.get(i, ()))):
                continue
            v = float(A["v"][i, j - 1])
            row = (i, (-v if np.isfinite(v) else 0.0, names[i]))
            if row not in out[c].setdefault(j, []):
                out[c][j].append(row)
    return out


def trades(days, names, A, X, lists, ev, fno):
    """regular_batch25.run on this study's rules."""
    old = B25.RULES, B25.VARIANTS
    B25.RULES, B25.VARIANTS = RULES, tuple(RULES)
    try:
        return B25.run(days, names, A, X, lists, ev, fno)
    finally:
        B25.RULES, B25.VARIANTS = old


def describe(days, A, X, lists, ev, cut):
    """{class: {stage: average move over the LIST in %, without costs, slots or the F&O condition}}."""
    O, C, ix = A["o"], A["c"], B17.bench(days, A["o"], lists)
    later, out = np.where(np.isfinite(O), O, X), {}
    for c, by in ev.items():
        a = []
        for j, rows in by.items():
            if j + 20 >= len(days) or j < 21:
                continue
            m = lists[days[j][:7]]
            with np.errstate(invalid="ignore"):
                night = np.nanmean(O[m, j] / C[m, j - 1]) - 1
                for i, _k in rows:
                    a.append((days[j] >= cut, O[i, j] / C[i, j - 1] - 1 - night, *(later[i, j + h] / O[i, j] - ix[j + h] / ix[j]
                                                                               for h in (1, 5, 20))))
        a = np.array(a, float)
        out[c] = {nm: {"events": len(s), **{q: round(100 * float(np.nanmean(s[:, n])), 3) for n, q in enumerate(("night", "1", "5", "20"), 1)}}
                  for nm, s in (("all", a), ("final", a[a[:, 0] > 0] if len(a) else a)) if len(s)}
    return out


def assess(days, A, X, sym, tr, prices):
    """Batch 25's verdict, rule by rule."""
    sess = days[P.WARM:]
    RO.N_LAB, RO.N_STUDY = N_LAB, N_STUDY
    cut = sess[int(len(sess) * RO.P.DISCOVERY_FRAC)]
    res = [B14.assess({v: ts}, sess, B2._var_sr(tr, sess), lambda _ts: {})[0] for v, ts in tr.items()]
    raw = lambda ts: round(sum(t.get("net_raw", t["net"]) for t in ts))
    for r in res:
        ts = tr[r["id"]]
        r["raw"], r["screen"] = raw(ts), bool(r["screen"])
        r["gone"] = [sum(t["gone"] for t in ts), raw([t for t in ts if t["gone"]])]
        if r["screen"]:
            r["final_raw"] = raw([t for t in ts if t["entry_date"] >= cut])
            r["passes"] = bool(r["passes"] and r["final_raw"] > 0)
            r["open_check"] = B25.open_check(ts, A, cut)
            r["average_entry"] = B25.average_entry(ts, sym, lambda d: B25.quantities(os.path.join(prices, d + ".zip")), cut)
    return res, [sess[0], sess[-1], len(sess), cut]


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    out = None
    if "--out" in argv:
        i = argv.index("--out")
        out = argv[i + 1]
        del argv[i:i + 2]
    step, prices, feeds = argv
    days, names, A, _G, X, sym, book, _ex, fno = B25.load(prices, feeds)
    isn = {}
    rows = list(filings(os.path.join(feeds, "ann")))
    mine, soon = B25.Book(rows, sym, isn), {}
    for s, _i, t, d in called(os.path.join(feeds, "bm")):
        if s in sym:
            soon.setdefault(sym[s], []).append((t, d))
    lists = B25.month_lists(days, A)
    ev = events(days, names, A, lists, mine, book, soon)
    counts = {"filings": {k: v for k, v in mine.counts.items() if k != "*"},
              "events": {c: sum(len(v) for v in by.values()) for c, by in ev.items()},
              "years": {c: dict(sorted(Counter(days[j][:4] for j, v in by.items() for _ in v).items())) for c, by in ev.items()},
              "exit in F&O": sum(i in fno[j] for j, v in ev["exit"].items() for i, _k in v)}
    if step == "check":
        print(json.dumps(counts, indent=1))
        return 0
    tr = trades(days, names, A, X, lists, ev, fno)
    res, span = assess(days, A, X, sym, tr, prices)
    rep = {"n_trials": N_LAB + N_STUDY, "sessions": span, "counts": counts, "describe": describe(days, A, X, lists, ev, span[-1]),
           "results": res, "add": [r["id"] for r in res if r["passes"]]}
    print(json.dumps(rep, indent=1, default=str))
    if out:
        with open(out, "w") as f:
            json.dump({"report": rep, "trades": tr}, f, default=str)
    return 0


if __name__ == "__main__":
    sys.exit(main())
