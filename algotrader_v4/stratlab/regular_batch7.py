"""
stratlab/regular_batch7.py - REGULAR BATCH 7: the testable rules of public "Claude trading skills" (owner's request
23 Dec 2026: "can we add trading skills to this app, find GitHub"). Research only: nothing here trades.

SOURCE  github.com/tradermonty/claude-trading-skills (MIT, read 23 Dec 2026, commit 0135577): 87 skills written for US
        stocks with paid US data feeds; most are screeners, calendars or review checklists. Only the RULES of the skills
        with a concrete daily-bar entry are taken (no code, no published result): stockbee-momentum-burst-screener,
        stockbee-exhaustion-hammer-screener, parabolic-short-trade-planner (its daily screen), ibd-distribution-day-
        monitor. Where a skill leaves a number open (its scores are weighted checklists), the value below is fixed here.
        Not testable on our data: earnings / PEAD skills (no earnings dates here; pead_h60 already trades PEAD), 5-minute
        triggers, 13F / COT / breadth feeds, failed-rally-screener (no exit rule), VCP / CANSLIM / pairs / relative
        strength (already in the builder grammar).

PRE-REGISTERED (fixed in this file and committed before any result was computed; do not tune to results).
DATA    Yahoo daily bars of the 97 NIFTY-100 stocks + NIFTY 50, 2012-01 .. 2026-12-14 (regular_swing.load); first 260
        sessions warm-up. Rs 1 lakh a trade, 5 bps slippage a side, full costs. One position per symbol and variant;
        at most 5 new entries a day (largest signal first, ties by symbol).
        r = close / previous close - 1; loc = (close - low) / (high - low); range = high - low.
A. MOMENTUM BURST (long, CNC costs; signal on the close of day t, entry at the next open, stop = day t's low: a later
   open at or below it exits at that open, a low touching it exits at the stop; an entry open at or below it = no trade)
   trigger 4 %: r >= 4 %, volume > yesterday's volume.   quality: loc >= 0.75, yesterday's range <= the mean range of
   the 10 sessions before t or yesterday closed down, close[t-1] / close[t-4] - 1 <= 8 %.
   MB4_H3 / MB4_H5     the trigger; exit at the close of the 3rd / 5th session held
   MB4Q_H3 / MB4Q_H5   trigger + quality
   MB4Q_UP_H5          MB4Q_H5 only while NIFTY 50's close is above its 50-session mean
   MBRX_H3             range expansion: range > each of the 3 previous ranges, close > open, |r[t-1]| < 2 %, loc >= 0.75,
                       volume > yesterday's; exit 3rd session
B. EXHAUSTION HAMMER (long, CNC costs; entry at the close of day t - live: just before the close; stop = day t's low)
   close > its 200-session mean; pullback = 1 - close / the highest high of the 20 sessions before t in 5 % .. 20 %;
   lower wick >= 2 x body and >= 50 % of the range; loc >= 0.6; undercut: low < the lowest low of the 5 sessions before t
   and close above it.
   EH_H3 / EH_H5       all of it; exit at the close of the 3rd / 5th session after t
   EH_NOUC_H3          without the undercut condition
C. PARABOLIC SHORT (short the next session open -> close, MIS costs; NIFTY-100 names rarely meet the skill's US levels
   of +30 % / +25 %, so two scaled levels)
   PS15_DAY            close / close[t-5] - 1 >= 15 %, close >= 12 % above its 20-session mean, 3 green candles in a row,
                       volume >= 1.5 x its 20-session mean
   PS10_DAY            the same at 10 % / 8 %
D. DISTRIBUTION DAYS (NIFTY 50, Rs 1 lakh at futures costs; needs NIFTY volume: sessions with zero volume never count)
   distribution day: NIFTY r <= -0.2 % on volume above yesterday's; it stays active 25 sessions unless a later high is
   5 % above its close. HIGH = 5+ active, or 3+ within 15 sessions, or 2+ within 5.
   DD_SHORT5 / DD_SHORT10   the close on which HIGH starts (not HIGH the day before): short the next open, cover at the
                       close of the 5th / 10th session; one position at a time
   => N_STUDY = 13.
JUDGE   regular_options.judge (DISCOVERY = first 70 % of sessions, both halves > 0, PF >= 1.15, >= 150 trades; one FINAL
        look for screen passers, net > 0 and PF >= 1.10), half the calendar years positive, daily-net correlation < 0.70
        with GF3_8 for the one-day rules; DSR at N = 327,041 (batch 6's 327,023 + open_scalp's 18) + 13.
KNOWN LIMITS  today's index members (survivorship, favours longs); Yahoo volume; the hammer's entry at the close.

    cd algotrader_v4
    python -m stratlab.regular_batch7 <yahoo json dir> --out f.json
"""
from __future__ import annotations

import json
import sys

import numpy as np

from . import regular_batch2 as B
from . import regular_batch5 as B5
from . import regular_batch6 as B6
from . import regular_swing as RS

N_LAB, N_STUDY = 327041, 13
PER_DAY = 5
VARIANTS = ("MB4_H3", "MB4_H5", "MB4Q_H3", "MB4Q_H5", "MB4Q_UP_H5", "MBRX_H3", "EH_H3", "EH_H5", "EH_NOUC_H3",
            "PS15_DAY", "PS10_DAY", "DD_SHORT5", "DD_SHORT10")
DAY_RULES = ("PS15_DAY", "PS10_DAY")


def prev_max(x, n):
    """Highest value of the n sessions BEFORE each day."""
    return RS.shift(RS.rolling(x, n, np.nanmax))


def prev_min(x, n):
    return RS.shift(RS.rolling(x, n, np.nanmin))


def signals(A, N):
    """{name: (bool S x T, ranking key S x T)}; every value at day t reads bars up to t only."""
    o, h, l, c, v = (A[k] for k in "ohlcv")
    sh = RS.shift
    with np.errstate(invalid="ignore", divide="ignore"):
        r = c / sh(c) - 1
        rng = h - l
        loc = (c - l) / rng
        vup = v > sh(v)
        mb4 = (r >= 0.04) & vup
        narrow = sh(rng) <= sh(RS.sma(rng, 10))
        qual = (loc >= 0.75) & (narrow | (sh(r) < 0)) & (sh(c) / sh(c, 4) - 1 <= 0.08)
        nup = (N["c"] > RS.sma(N["c"], 50))                      # known at the close of t
        rx = (rng > sh(rng)) & (rng > sh(rng, 2)) & (rng > sh(rng, 3)) & (c > o) & (np.abs(sh(r)) < 0.02) \
            & (loc >= 0.75) & vup
        body = np.abs(c - o)
        wick = np.minimum(o, c) - l
        pull = 1 - c / prev_max(h, 20)
        ll5 = prev_min(l, 5)
        eh = (c > RS.sma(c, 200)) & (pull >= 0.05) & (pull <= 0.20) & (wick >= 2 * body) & (wick >= 0.5 * rng) \
            & (loc >= 0.6) & (rng > 0)
        uc = (l < ll5) & (c > ll5)
        green3 = (c > o) & (sh(c) > sh(o)) & (sh(c, 2) > sh(o, 2))
        r5, ext, vr = c / sh(c, 5) - 1, c / RS.sma(c, 20) - 1, v / RS.sma(v, 20)
        ps = lambda a, b: (r5 >= a) & (ext >= b) & green3 & (vr >= 1.5)
        wr = wick / rng
    return {"MB4": (mb4, r), "MB4Q": (mb4 & qual, r), "MB4Q_UP": (mb4 & qual & nup[None, :], r), "MBRX": (rx, r),
            "EH": (eh & uc, wr), "EH_NOUC": (eh, wr), "PS15": (ps(0.15, 0.12), r5), "PS10": (ps(0.10, 0.08), r5)}


def run_long(sig, key, hold, at_close, days, syms, A):
    """Signal on the close of t. at_close: entry at that close, held to the close of t + hold; else entry at the open
    of t + 1, held to the close of t + hold. Stop = low of t."""
    o, h, l, c = (A[k] for k in "ohlc")
    S, T = c.shape
    bk = RS.Book(days, syms, A, kind="equity_cnc")
    busy = np.full(S, -1)                                        # last day index the symbol is held
    for j in range(RS.WARM, T - 1):
        idx = sorted(np.nonzero(sig[:, j] & np.isfinite(key[:, j]))[0], key=lambda i: (-key[i, j], syms[i]))
        n = 0
        for i in idx:
            if n >= PER_DAY:
                break
            if busy[i] >= j:
                continue
            stop = l[i, j]
            j0, p0 = (j, c[i, j]) if at_close else (j + 1, o[i, j + 1])
            if not (np.isfinite(p0) and np.isfinite(stop)) or (not at_close and p0 <= stop):
                continue
            last = min(T - 1, j + hold)
            j1 = p1 = None
            for k in range(j + 1, last + 1):
                if not np.isfinite(c[i, k]):
                    continue
                if k > j0 and o[i, k] <= stop:
                    j1, p1 = k, o[i, k]
                elif l[i, k] <= stop:
                    j1, p1 = k, stop
                elif k == last:
                    j1, p1 = k, c[i, k]
                if j1 is not None:
                    break
            if j1 is None:                                       # no bar until the time exit: last traded close
                ks = [k for k in range(j + 1, last + 1) if np.isfinite(c[i, k])]
                if not ks:
                    continue
                j1, p1 = ks[-1], c[i, ks[-1]]
            bk.close(i, j0, p0, j1, p1, side=1)
            busy[i] = j1
            n += 1
    return bk.trades


def run_short_day(sig, key, days, syms, A):
    o, c = A["o"], A["c"]
    bk = RS.Book(days, syms, A, kind="equity_mis")
    for j in range(RS.WARM, c.shape[1] - 1):
        ok = sig[:, j] & np.isfinite(key[:, j]) & np.isfinite(o[:, j + 1]) & np.isfinite(c[:, j + 1])
        for i in sorted(np.nonzero(ok)[0], key=lambda i: (-key[i, j], syms[i]))[:PER_DAY]:
            B6._add(bk, i, j + 1, o[i, j + 1], j + 1, c[i, j + 1], -1)
    return bk.trades


def dd_high(N):
    """Per session: is the distribution-day state HIGH at the close (reads bars up to that session only)."""
    c, h, v = N["c"], N["h"], N["v"]
    T = len(c)
    out = np.zeros(T, bool)
    active = []                                                  # (day index, close)
    for j in range(1, T):
        active = [(k, p) for k, p in active if j - k <= 25 and not h[j] >= p * 1.05]
        if v[j] > 0 and v[j - 1] > 0 and v[j] > v[j - 1] and c[j] / c[j - 1] - 1 <= -0.002:
            active.append((j, c[j]))
        age = [j - k for k, _p in active]
        out[j] = len(age) >= 5 or sum(a <= 15 for a in age) >= 3 or sum(a <= 5 for a in age) >= 2
    return out


def run_dd(hold, days, N):
    hi = dd_high(N)
    bk = RS.Book(days, ["NIFTY"], None, kind="future")
    j, T = RS.WARM, len(days)
    while j < T - 1:
        if hi[j] and not hi[j - 1]:
            j1 = min(T - 1, j + hold)
            bk.close(None, j + 1, N["o"][j + 1], j1, N["c"][j1], side=-1)
            j = j1
        j += 1
    return bk.trades


def run_all(days, syms, A, N):
    sg = signals(A, N)
    out = {}
    for v in VARIANTS:
        name, tail = v.rsplit("_", 1)
        if name.startswith("DD"):
            out[v] = run_dd(int(v[8:]), days, N)
        elif v in DAY_RULES:
            out[v] = run_short_day(*sg[name], days, syms, A)
        else:
            out[v] = run_long(*sg[name], int(tail[1:]), name.startswith("EH"), days, syms, A)
    return out


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    out = argv[argv.index("--out") + 1]
    days, syms, A, N = RS.load(argv[0])
    sessions = days[RS.WARM:]
    trades = run_all(days, syms, A, N)
    gf = B5.run_variant("GF3_8", days, syms, A, N)
    refs = {v: {"GF3_8": gf} for v in DAY_RULES}
    B6.N_LAB, B6.N_STUDY = N_LAB, N_STUDY
    vs = B._var_sr(trades, sessions)
    res = B6.finish(trades, sessions, vs, refs)
    rep = {"n_trials": N_LAB + N_STUDY, "sessions": len(sessions), "first": sessions[0], "last": sessions[-1],
           "var_sr": vs, "results": res, "add": [r["id"] for r in res if r["add"]]}
    with open(out, "w") as f:
        json.dump({"report": rep, "trades": {r["id"]: trades[r["id"]] for r in res if r["screen"]}}, f, default=str)
    for r in res:
        print(json.dumps({k: r[k] for k in ("id", "trades", "gross", "net", "pf", "disc", "screen", "final", "years_ok",
                                            "same_bet", "add", "dsr", "worst_day", "by_year")}, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
