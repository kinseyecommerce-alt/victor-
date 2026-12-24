"""
stratlab/regular_batch8.py - regular batch 8 (owner's request 24 Dec 2026: "Yes", to "more variants of what is already
working: gap fades at other sizes and exit times"): a FOLLOW-UP of regular_batch5's opening-auction gap family on
the same daily bars. Research only: nothing here trades, and no agent reads it.

Data, fills and costs are regular_batch5's (97 NIFTY-100 stocks + NIFTY 50, Yahoo chart JSON, split-adjusted, not
committed; entry at the official open = the 09:15 auction print -/+ 0.05 %; Rs 1 lakh per trade; at most 10 trades
a day and variant, largest |gap| first, ties by symbol; |gap| > 20 % excluded). Exit times inside the day cannot be
tested on daily bars (the 1-minute stock bars are on the production server only): this batch covers gap SIZES, SIDES,
FILTERS, STOPS / TARGETS and the OVERNIGHT hold; intraday exit times are left to a server study.

PRE-REGISTERED (fixed in this file and committed before any result was computed; do not tune to results).
  gap g = open / previous close - 1; gN = NIFTY 50's gap; FADE = short a gap up, long a gap down; MIS, exit at the
  day's close +/- 0.05 % unless stated; a STOP is assumed hit first whenever the day's range reaches it (worst case);
  a TARGET is filled at its price only when the range reaches it and the variant has no stop.

  GF2_3        fade, 2 % <= |g| < 3 % (the band below gap_close's 3 %, which gap_half holds only 15 minutes)
  GF8_15       fade, 8 % < |g| <= 15 % (the band above gap_close's 8 %)
  GF3_8_DN     GF3_8, gap-downs only (long)
  GF3_8_UP     GF3_8, gap-ups only (short)
  GF3_8_SL2    GF3_8 with a 2 % stop from the entry
  GF3_8_SL3    GF3_8 with a 3 % stop from the entry
  GF3_8_HALF   GF3_8 with a target at half the gap (entry -> half way back to the previous close), else the close
  GF3_8_TOP3   GF3_8, only the 3 largest |g| a day
  GF3_8_QUIET  GF3_8 only when |gN| <= 0.3 % (a stock-specific gap)
  GF3_8_WITH   GF3_8 only when the stock's gap has NIFTY's sign and |gN| >= 0.5 % (a market-wide gap)
  GFI3_8       idiosyncratic fade: gi = g - gN, 3 % <= |gi| <= 8 %, side against gi, ranked by |gi|
  GFD3_8_ON    LONG gap-downs 3 % <= |g| <= 8 % bought at the open and sold at the NEXT session's open (delivery,
               costs equity_cnc; no trade when the next bar is missing)
  => N_STUDY = 12 variants. Reference (not a trial, reported): GF3_8 exactly as in regular_batch5.

judge: regular_options.judge on raw net, DISCOVERY 70 % of the sessions (both halves > 0, PF >= 1.15, >= 150 trades),
FINAL net > 0 and PF >= 1.10, half the calendar years positive; DSR at N = N_LAB + N_STUDY, N_LAB = 350,781 (the
builder's count after the night of 23 Dec, which includes the earlier regular studies).
SAME-BET RULE (as OPEN_SCALP): for every variant the correlation of its daily net with GF3_8's daily net over all
sessions is reported. A variant that passes every gate with correlation >= 0.70 is "passes, same bet as gap_close"
and is NOT an ADD unless it is a strict subset or stop / target version of GF3_8 whose FINAL PF and FINAL net are
BOTH higher than GF3_8's (then it is reported as "a better gap_close", a change to the existing agent, the owner's
decision). ADD = passes every gate and correlation < 0.70.
KNOWN LIMITS: the FINAL window was already looked at for this family by regular_batch5, the opening-minutes study and
the builder, so it is not a clean window; survivorship (today's members); the official close is not the 15:15 exit;
daily bars cannot order a stop and a target inside the day.

    cd algotrader_v4
    python -m stratlab.regular_batch8 <yahoo json dir> [--out report.json]
"""
from __future__ import annotations

import json
import sys

import numpy as np

from . import regular_batch2 as B
from . import regular_batch5 as B5
from . import regular_options as RO
from . import regular_swing as RS

N_LAB = 350781
VARIANTS = ("GF2_3", "GF8_15", "GF3_8_DN", "GF3_8_UP", "GF3_8_SL2", "GF3_8_SL3", "GF3_8_HALF", "GF3_8_TOP3",
            "GF3_8_QUIET", "GF3_8_WITH", "GFI3_8", "GFD3_8_ON")
N_STUDY = len(VARIANTS)
REF = "GF3_8"
SUBSETS = ("GF3_8_DN", "GF3_8_UP", "GF3_8_SL2", "GF3_8_SL3", "GF3_8_HALF", "GF3_8_TOP3", "GF3_8_QUIET",
           "GF3_8_WITH")
SAME_BET = 0.70
FINAL_PF = 1.10


def plan(vid, g, gN):
    ag = np.abs(g)
    fade, key = -np.sign(g), ag
    with np.errstate(invalid="ignore"):
        b38 = (ag >= 0.03) & (ag <= 0.08)
        if vid == "GF2_3":
            sig = (ag >= 0.02) & (ag < 0.03)
        elif vid == "GF8_15":
            sig = (ag > 0.08) & (ag <= 0.15)
        elif vid in ("GF3_8_DN", "GFD3_8_ON"):
            sig = b38 & (g < 0)
        elif vid == "GF3_8_UP":
            sig = b38 & (g > 0)
        elif vid in ("GF3_8_SL2", "GF3_8_SL3", "GF3_8_HALF", "GF3_8_TOP3"):
            sig = b38
        elif vid == "GF3_8_QUIET":
            sig = b38 & (np.abs(gN) <= 0.003)[None, :]
        elif vid == "GF3_8_WITH":
            sig = b38 & (np.abs(gN) >= 0.005)[None, :] & (np.sign(g) == np.sign(gN)[None, :])
        elif vid == "GFI3_8":
            gi = g - gN[None, :]
            sig = (np.abs(gi) >= 0.03) & (np.abs(gi) <= 0.08)
            fade, key = -np.sign(gi), np.abs(gi)
        else:
            raise ValueError(vid)
    return np.nan_to_num(sig, nan=0).astype(bool) & np.isfinite(g), fade, key


def run_variant(vid, days, syms, A, N):
    o, h, l, c = (A[k] for k in "ohlc")
    g, gN, pc = B5.gaps(A, N)
    sig, side, key = plan(vid, g, gN)
    per = 3 if vid == "GF3_8_TOP3" else B5.PER_DAY
    overnight = vid == "GFD3_8_ON"
    bk = RS.Book(days, syms, A, kind="equity_cnc" if overnight else "equity_mis")
    stop_pct = {"GF3_8_SL2": 0.02, "GF3_8_SL3": 0.03}.get(vid)
    T = len(days)
    for j in range(RS.WARM, T):
        idx = [i for i in np.nonzero(sig[:, j])[0] if np.isfinite(c[i, j]) and np.isfinite(h[i, j])]
        idx.sort(key=lambda i: (-key[i, j], syms[i]))
        for i in idx[:per]:
            s = int(side[i, j])
            p0, p1, j1 = o[i, j], c[i, j], j
            if overnight:
                if j + 1 >= T or not np.isfinite(o[i, j + 1]):
                    continue
                p1, j1 = o[i, j + 1], j + 1
            elif stop_pct:
                stop = p0 * (1 - s * stop_pct)
                if (s == -1 and h[i, j] >= stop) or (s == 1 and l[i, j] <= stop):
                    p1 = stop
            elif vid == "GF3_8_HALF":
                tgt = (p0 + pc[i, j]) / 2
                if l[i, j] <= tgt <= h[i, j]:
                    p1 = tgt
            n0 = len(bk.trades)
            bk.close(i, j, p0, j1, p1, side=s)
            if len(bk.trades) > n0:
                bk.trades[-1]["side"] = s
    return bk.trades


def daily(trades, sessions):
    ix = {d: k for k, d in enumerate(sessions)}
    x = np.zeros(len(sessions))
    for t in trades:
        k = ix.get(t["entry_date"])
        if k is not None:
            x[k] += t["net"]
    return x


def corr(a, b):
    if a.std() == 0 or b.std() == 0:
        return 0.0
    return round(float(np.corrcoef(a, b)[0, 1]), 3)


def verdict(r, ref):
    if not r["screen"]:
        return "fails the screen"
    if not (r["final_ok"] and r["final"]["pf"] >= FINAL_PF):
        return "fails FINAL"
    if not r["years_ok"]:
        return "fails the years check"
    if r["corr_ref"] < SAME_BET:
        return "ADD"
    better = (r["id"] in SUBSETS and isinstance(ref["final"], dict) and r["final"]["pf"] > ref["final"]["pf"]
              and r["final"]["net"] > ref["final"]["net"])
    return "passes, a better gap_close" if better else "passes, same bet as gap_close"


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    out = None
    if "--out" in argv:
        i = argv.index("--out")
        out = argv[i + 1]
        del argv[i:i + 2]
    days, syms, A, N = RS.load(argv[0])
    sessions = days[RS.WARM:]
    trades = {vid: run_variant(vid, days, syms, A, N) for vid in VARIANTS}
    ref_tr = B5.run_variant(REF, days, syms, A, N)
    RO.N_LAB, RO.N_STUDY = N_LAB, N_STUDY
    vs = B._var_sr(trades, sessions)
    dref = daily(ref_tr, sessions)
    ref = RO.judge(REF, ref_tr, sessions, vs)
    ref["years_ok"] = B.year_ok(ref_tr)
    res = []
    for vid in VARIANTS:
        r = RO.judge(vid, trades[vid], sessions, vs)
        r["years_ok"] = B.year_ok(trades[vid])
        r["corr_ref"] = corr(daily(trades[vid], sessions), dref)
        r["avg_net"] = round(r["net"] / max(1, r["trades"]), 2)
        r["gross"] = round(sum(t["gross"] for t in trades[vid]), 2)
        r["verdict"] = verdict(r, ref)
        r["add"] = r["verdict"] == "ADD"
        res.append(r)
    rep = {"n_trials": N_LAB + N_STUDY, "sessions": len(sessions), "first": sessions[0], "last": sessions[-1],
           "symbols": len(syms), "var_sr": vs, "reference": ref, "results": res,
           "add": [r["id"] for r in res if r["add"]], "proven": [r["id"] for r in res if r["proven"]]}
    print(json.dumps(rep, indent=1, default=str))
    if out:
        with open(out, "w") as f:
            json.dump({"report": rep, "trades": {r["id"]: trades[r["id"]] for r in res if r["screen"]}}, f,
                      default=str)
    return 0


if __name__ == "__main__":
    sys.exit(main())
