"""
stratlab/regular_batch16.py - regular batch 16 (owner's request 25 Dec 2026: "Find more regular strategies"): new listings, one-day
crashes and surges, small-company gaps, and the stage-2 breakout on a fair list. Research only: nothing here trades.

DATA    NSE's official equity files 2012-01 .. 2026-12-14 as regular_momrot_pit reads them (vanished companies included, renames
        followed, splits removed); lists rebuilt each month from data known then (rank by six months' traded value). NIFTY 50: Yahoo.
PRE-REGISTERED (fixed in this file and committed before any result was computed; do not tune to results). Rs 1 lakh a trade.
A. SMALL COMPANIES, ranks 201-400, price >= Rs 50, 0.15 % slippage a side, open -> close, MIS, at most 10 a day, largest gap first
     SG_3_8      fade a gap of 3-8 %
     SG_3_8_DN   only gap-downs (long): a short can be locked in an upper circuit
     SG_8_15_DN  gap-downs of 8-15 %
B. ONE-DAY SHOCK, ranks 1-200, 0.10 % a side, at most 10 a day, largest move first; move = close / previous close - 1, |move| <= 40 %
     CR_DAY      fell >= 7 %: buy the next open, sell that close (MIS)      CR_5   the same held 5 sessions, to an open (CNC)
     SU_DAY      rose >= 7 %: short the next open, cover that close (MIS)   SU_5   buy the next open, hold 5 sessions (CNC)
C. NEW LISTINGS: the first day a company appears in ANY series, in EQ, traded value >= Rs 50 crore; 0.15 % a side, CNC
     IPO_GO      listing-day close > open: buy the next open, hold 5 sessions
     IPO_DIP     listing-day close < open: buy the next open, hold 20 sessions
     IPO_BRK     the first close above the listing-day HIGH in sessions 2-25: buy the next open; out at the open after a close below
                 the lowest close of the 10 sessions before, or after 60 sessions
D. TREND: WEIN_PIT   regular_batch2 WEINSTEIN unchanged (traded value for volume) on names in ranks 1-200 at the signal, 0.10 %, CNC
   => N_STUDY = 11.  A missing exit bar: the first open within 20 sessions, else HALF the last close.
JUDGE   A, CR_DAY, SU_DAY: raw net. The rest: excess over NIFTY 50 for the same money and opens. regular_options.judge: DISCOVERY =
        first 70 %, both halves > 0, PF >= 1.15, >= 150 trades; one FINAL look. DSR at N = 350,925 + 11.
ADD     screen; FINAL net > 0, PF >= 1.10; half the years positive; FINAL > 0 with doubled slippage, without its 3 best trades and in
        raw net; A also daily-net correlation < 0.70 with regular_gap_pit's MID_3_8.
KNOWN LIMITS  NIFTY 50 is not a like-for-like benchmark for smaller names; circuits are not modelled (a buyer at a frozen lower
        circuit is filled, a seller there is not); dividends and small bonuses are not adjusted.

    cd algotrader_v4
    python -m stratlab.regular_batch16 <dir of bhavcopy zips> <NSEI.json> <regular_gap_pit report.json> [--out report.json]
"""
from __future__ import annotations

import csv
import io
import json
import os
import sys
import zipfile

import numpy as np

from . import regular_batch2 as B2
from . import regular_batch8 as B8
from . import regular_batch14 as B14
from . import regular_batch15 as B15
from . import regular_momrot_pit as P
from . import regular_options as RO
from . import regular_swing as RS

N_LAB = 350925
VARIANTS = ("SG_3_8", "SG_3_8_DN", "SG_8_15_DN", "CR_DAY", "CR_5", "SU_DAY", "SU_5", "IPO_GO", "IPO_DIP", "IPO_BRK", "WEIN_PIT")
N_STUDY = len(VARIANTS)
RAW = {"SG_3_8", "SG_3_8_DN", "SG_8_15_DN", "CR_DAY", "SU_DAY"}
IPO_VALUE, FIRST = 50e7, 20


def listings(path):
    """{isin or symbol: (series, high)} of every series of the day."""
    z = zipfile.ZipFile(path)
    out = {}
    for r in csv.DictReader(io.TextIOWrapper(z.open(z.namelist()[0]), "utf-8", errors="replace")):
        old = "SYMBOL" in r
        if (r["ISIN"] or "").startswith("INE"):
            s = (r["SERIES"] if old else r["SctySrs"] or "").strip()
            h = float(r["HIGH" if old else "HghPric"] or 0)
            for k in (r["ISIN"].strip(), "S:" + r["SYMBOL" if old else "TckrSymb"].strip()):
                if k not in out or s == "EQ":
                    out[k] = (s, h)
    return out


def ipos(days, rows, all_of, O):
    """[(company index, listing day index, listing-day high / open)]: never seen before in any series, by symbol or ISIN."""
    seen, sym, isn, n, out = set(), {}, {}, 0, []
    for j, d in enumerate(days):
        al = all_of(d)
        for s, i, o, c, _pc, v in rows[d]:
            if o <= 0 or c <= 0:
                continue
            k = sym.get(s, isn.get(i))
            if k is None:
                k, n = n, n + 1
                if j >= FIRST and i not in seen and "S:" + s not in seen and v >= IPO_VALUE:
                    out.append((k, j, al[i][1] / o))
            sym[s] = isn[i] = k
        seen.update(al)
    return out


def run(days, names, O, C, V, new, NO):
    T, res = len(days), {v: [] for v in VARIANTS}

    def add(v, i, a, b, side, slip, day=False):
        """Entry at open a; exit at close a (day) or at open b."""
        p0 = O[i, a] if a < T else np.nan
        if not np.isfinite(p0) or b >= T:
            return
        p1 = C[i, a] if day else P.exit_price(O, C, i, b)[0]
        t = B14.book(days, names[i], a, float(p0), a if day else b, float(p1), side, slip, "equity_mis" if day else "equity_cnc", 1e5)
        if t is None:
            return
        if v not in RAW:
            k = (NO[b] / NO[a] - 1) * p0 * t["qty"]
            t.update(net_raw=t["net"], net=round(t["net"] - k, 2), net_2x=round(t["net_2x"] - k, 2))
        res[v].append(t)

    big, small, month = set(), set(), None
    member = np.zeros(C.shape, bool)
    with np.errstate(invalid="ignore", divide="ignore"):
        for j in range(P.WARM, T):
            if days[j][:7] != month:
                month = days[j][:7]
                big, small = (np.array(P.the_list(C, V, j, lo, hi), int) for lo, hi in ((0, 200), (200, 400)))
            member[big, j] = True
            g = O[small, j] / C[small, j - 1] - 1
            o0 = O[small, j]
            for v, lo, hi, dn in (("SG_3_8", .03, .08, 0), ("SG_3_8_DN", .03, .08, 1), ("SG_8_15_DN", .08, .15, 1)):
                ok = (np.abs(g) >= lo) & (np.abs(g) <= hi) & (RAWPX[small, j] >= 50 if RAWPX is not None else o0 >= 50)
                if dn:
                    ok &= g < 0
                for x in sorted(np.nonzero(ok)[0], key=lambda x: (-abs(g[x]), names[small[x]]))[:10]:
                    add(v, small[x], j, j, -1 if g[x] > 0 else 1, 0.0015, day=True)
            if j + 1 < T:
                m = C[big, j] / C[big, j - 1] - 1
                for sg, one, five in ((-1, "CR_DAY", "CR_5"), (1, "SU_DAY", "SU_5")):
                    ok = (sg * m >= 0.07) & (np.abs(m) <= 0.40)
                    for x in sorted(np.nonzero(ok)[0], key=lambda x: (-abs(m[x]), names[big[x]]))[:10]:
                        add(one, big[x], j + 1, j + 1, -sg, 0.0010, day=True)
                        add(five, big[x], j + 1, j + 6, 1, 0.0010)
    for i, j, hi in new:
        if j < P.WARM:
            continue
        up = C[i, j] > O[i, j]
        if up:
            add("IPO_GO", i, j + 1, j + 6, 1, 0.0015)
        elif C[i, j] < O[i, j]:
            add("IPO_DIP", i, j + 1, j + 21, 1, 0.0015)
        H = O[i, j] * hi
        s = next((k for k in range(j + 1, min(T - 1, j + 25)) if C[i, k] > H), None)
        if s is not None:
            k = s + 1
            while k < T - 1 and k - s < 60 and not C[i, k] < np.nanmin(np.append(C[i, max(j, k - 10):k], np.inf)):
                k += 1
            add("IPO_BRK", i, s + 1, k + 1, 1, 0.0015)
    keep = RS.sma
    RS.sma = B15.sma
    try:
        sig, ex, mh, stop = B2.swing_signals("WEINSTEIN", {"o": O, "h": C, "l": C, "c": C, "v": V})
    finally:
        RS.sma = keep

    class Book:
        def close(self, i, j0, _p0, j1, _p1):
            add("WEIN_PIT", i, j0, j1, 1, 0.0010)
    bk = Book()
    bk.trades = None
    B2._walk(bk, sig & member, np.ones(T, bool), {"o": O, "l": C}, ex, mh, stop)
    for ts in res.values():
        ts.sort(key=lambda t: (t["j0"], t["symbol"]))
    return res


RAWPX = None                                   # unadjusted opens for the Rs 50 floor (set by main)


def main(argv=None) -> int:
    global RAWPX
    argv = list(sys.argv[1:] if argv is None else argv)
    out = None
    if "--out" in argv:
        i = argv.index("--out")
        out = argv[i + 1]
        del argv[i:i + 2]
    days = sorted(f[:-4] for f in os.listdir(argv[0]) if f.endswith(".zip"))
    path = lambda d: os.path.join(argv[0], d + ".zip")
    rows = {d: P.read(path(d)) for d in days}
    names, O, C, V = P.panel(days, rows.get)
    band, P.BAND = P.BAND, 1e9                                          # no adjustment: raw opens
    RAWPX = P.panel(days, rows.get)[1]
    P.BAND = band
    from datetime import datetime, timedelta, timezone
    r = json.load(open(argv[1]))["chart"]["result"][0]
    ist = timezone(timedelta(hours=5, minutes=30))
    no = {datetime.fromtimestamp(t, ist).date().isoformat(): x for t, x in zip(r["timestamp"], r["indicators"]["quote"][0]["open"])}
    NO = np.array([no.get(d) or np.nan for d in days], float)
    for j in range(1, len(NO)):
        if not np.isfinite(NO[j]):
            NO[j] = NO[j - 1]
    new = ipos(days, rows, lambda d: listings(path(d)), O)
    tr = run(days, names, O, C, V, new, NO)
    sess = days[P.WARM:]
    RO.N_LAB, RO.N_STUDY = N_LAB, N_STUDY
    ref = B8.daily(json.load(open(argv[2]))["trades"]["MID_3_8"], sess)
    vs = B2._var_sr(tr, sess)
    res = [B14.assess({v: ts}, sess, vs, lambda ts, v=v: {"MID_3_8": B8.corr(B8.daily(ts, sess), ref)} if v.startswith("SG") else {})[0]
           for v, ts in tr.items()]
    cut = sess[int(len(sess) * RO.P.DISCOVERY_FRAC)]
    for r in res:
        ts = tr[r["id"]]
        r["raw"] = round(sum(t.get("net_raw", t["net"]) for t in ts))
        r["screen"] = bool(r["screen"])
        if r["screen"]:
            r["final_raw"] = round(sum(t.get("net_raw", t["net"]) for t in ts if t["entry_date"] >= cut))
            r["passes"] = bool(r["passes"] and r["final_raw"] > 0)
    rep = {"n_trials": N_LAB + N_STUDY, "sessions": [sess[0], sess[-1], len(sess), cut], "listings": len(new), "results": res,
           "add": [r["id"] for r in res if r["passes"] and not r["same_bet"]]}
    print(json.dumps(rep, indent=1, default=str))
    if out:
        with open(out, "w") as f:
            json.dump({"report": rep, "trades": tr, "ipos": [(names[i], days[j]) for i, j, _h in new]}, f, default=str)
    return 0


if __name__ == "__main__":
    sys.exit(main())
