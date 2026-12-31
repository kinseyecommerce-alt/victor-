"""
stratlab/regular_batch37.py - regular batch 37 (owner, 31 Dec 2026: "Re test same way all till now finded regular strategies"): every named
share rule of the earlier studies that holds for days, on the companies of the time and against really holding them. Research only.

WHY     regular_swing and batches 2, 3, 6, 7 ran these rules on 97 of TODAY's large companies; batch 16 compared with NIFTY 50.
DATA    the NSE daily files of regular_batch25 (splits removed). LIST = the 500 most traded shares, rebuilt monthly from the past only.
RULES   the earlier studies' own functions, unchanged; a trade counts when the share was on the LIST and traded on the signal day (for the
        ranked rules: the ranking itself is made inside the LIST).
  walk    DARVAS SMA44 TURTLE20 TURTLE55 GUPPY UTBOT HIGH52 RSI2 BTST V20 (swing), MINERVINI VCP WEINSTEIN CRSI (2),
          IBS DBL7 ICHI STD BBSQ HOLYG MACD_D (3); each also _MKT: new entries only with NIFTY above its 200-session mean        42
  ranked  NIFTYSHOP MOMROT DUALMOM, each also _MKT                                                                                6
  period  STR_W PCAR_W SEAS12 LOWBETA MOMREVV (6)                                                                                 5
  short   MB4_H3 MB4_H5 MB4Q_H3 MB4Q_H5 MB4Q_UP_H5 MBRX_H3 EH_H3 EH_H5 EH_NOUC_H3 (7)                                              9
  shock   CR_5 SU_5 IPO_GO IPO_DIP IPO_BRK (16, its own lists)                                                                    5
   => N_STUDY = 67.
FILLS   0.15 % slippage a side, delivery costs, Rs 1 lakh a trade, no limit on positions. NIFTY = the fund NIFTYBEES.
        MISSING SESSIONS: signals and stops see the last close, an exit gets the next real open (a trade-for-trade open counts); a share that
        never opens again is sold at HALF its last close. SMA44's stop above the entry price: out at the entry price.
JUDGE   excess over holding the entry month's LIST with equal money from the same price to the same price. DISCOVERY = first 70 % of the
        sessions, both halves > 0, PF >= 1.15, >= 60 trades (protocol's number for held trades); one FINAL look. DSR at the global N.
ADD     as batch 14 (FINAL > 0, PF >= 1.10, half the years, doubled slippage, without its 3 best trades), FINAL plain net > 0, and
        PORTFOLIO: 20 equal slots, a random pick when signals exceed free slots, median of 15 draws: FINAL growth above the fund's and LIST's.
SEEN    the same years with other shares (above). FINAL is not unseen: a pass is a reason for a paper trial, never a proof.
NOT RUN batch 21's held rules (their ban files are gone) and the one-day, pair, ETF and option rules (no market held, or a fair comparison).
PRE-REGISTERED: fixed in this file and committed before any result was computed; do not tune to results.
REPAIR  after the first run (31 Dec 2026): V20 / V20_MKT showed PF 19. regular_swing's V20 never books a position that misses its target (its
        loop ends 250 sessions after the green run, so "250 sessions after the entry" is never reached): every loser was left out, in the first
        study too. v20() below is the registered rule with that exit; `--only V20` ran it once, 2 more trials (N_LAB 351255). The other 65
        results are the first run's.

    cd algotrader_v4
    python -m stratlab.regular_batch37 <bhavcopy zips> [--out report.json] [--jobs 3]
"""
from __future__ import annotations

import json
import multiprocessing as mp
import os
import random
import sys

import numpy as np

from . import regular_batch2 as B2
from . import regular_batch3 as B3
from . import regular_batch6 as B6
from . import regular_batch7 as B7
from . import regular_batch14 as B14
from . import regular_batch15 as B15
from . import regular_batch16 as B16
from . import regular_batch17 as B17
from . import regular_batch25 as B25
from . import regular_batch36 as B36
from . import regular_momrot_pit as P
from . import regular_options as RO
from . import regular_swing as RS

N_LAB, SLIP, RS_TRADE, MIN_TRADES, SLOTS, DRAWS = 351188, 0.0015, 1e5, 60, 20, 15
SWING = ("DARVAS", "SMA44", "TURTLE20", "TURTLE55", "GUPPY", "UTBOT", "HIGH52", "RSI2", "BTST", "V20")
TWO, THREE = ("MINERVINI", "VCP", "WEINSTEIN", "CRSI"), B3.SWING_RULES
RANKED = ("NIFTYSHOP", "MOMROT", "DUALMOM")
PERIOD = tuple(B6.PERIOD)
SHORT = B7.VARIANTS[:9]
SHOCK = ("CR_5", "SU_5", "IPO_GO", "IPO_DIP", "IPO_BRK")
JOBS = tuple(r + s for r in SWING + TWO + THREE + RANKED for s in ("", "_MKT")) + PERIOD + ("SHORT", "SHOCK")
N_STUDY = 2 * len(SWING + TWO + THREE + RANKED) + len(PERIOD + SHORT + SHOCK)


class Raw:
    """regular_swing.Book without money: the engines' fills as (share, entry day, price, exit day, price)."""
    def __init__(self, days, syms, A, kind="", rs=0):
        self.trades = []

    def close(self, i, j0, p0, j1, p1, side=1, qty=None):
        self.trades.append((int(i), int(j0), float(p0), int(j1), float(p1)))


def fill(A, X):
    """({o h l c v} without holes from a share's first session on, mask of the real EQ sessions): MISSING SESSIONS above."""
    real, F = np.isfinite(A["o"]) & np.isfinite(A["c"]), {k: A[k].copy() for k in "ohlcv"}
    T = real.shape[1]
    for i in range(real.shape[0]):
        be = np.isfinite(X[i]) & ~real[i]
        for k in "ohlc":
            F[k][i, be] = X[i, be]
        there = real[i] | be
        ix = np.nonzero(there)[0]
        if not len(ix):
            continue
        F["v"][i, ix[0]:] = np.where(real[i, ix[0]:], F["v"][i, ix[0]:], 0.0)
        for a, b in zip(ix, list(ix[1:]) + [T]):
            if b == a + 1:
                continue
            c = F["c"][i, a]
            if b == T:
                nxt = c if T - a <= 21 else 0.5 * c
                c = nxt
            else:
                nxt = F["o"][i, b]
            F["o"][i, a + 1:b] = nxt
            for k in "hlc":
                F[k][i, a + 1:b] = c
    return F, real


def member(days, lists, S):
    out = np.zeros((S, len(days)), bool)
    for j, d in enumerate(days):
        if d[:7] in lists and j >= P.WARM:
            out[lists[d[:7]], j] = True
    return out


def ranked(rule, days, F, ok, mkt):
    """The three rules that rank all shares each day or month, ranked inside ok[:, signal day]."""
    o, h, c, T, out = F["o"], F["h"], F["c"], len(days), []
    if rule == "NIFTYSHOP":
        with np.errstate(invalid="ignore", divide="ignore"):
            ratio, held = np.where(ok, c / RS.sma(c, 20), np.inf), {}
        ratio[~np.isfinite(ratio)] = np.inf
        for j in range(P.WARM, T - 1):
            for i in list(held):
                j0, p0 = held[i]
                if j > j0 and h[i, j] >= p0 * 1.0628:
                    out.append((i, j0, p0, j, max(float(o[i, j]), p0 * 1.0628)))
                    del held[i]
                elif j - j0 >= 250:
                    out.append((i, j0, p0, j, float(o[i, j])))
                    del held[i]
            if len(held) >= 20 or not mkt[j + 1]:
                continue
            r = ratio[:, j].copy()
            r[list(held)] = np.inf
            i = int(np.argmin(r))
            if r[i] < 1:
                held[i] = (j + 1, float(o[i, j + 1]))
        return out
    firsts = [j for j in range(P.WARM, T) if days[j][:7] != days[j - 1][:7]]
    for a, b in zip(firsts, firsts[1:]):
        if not mkt[a]:
            continue
        with np.errstate(invalid="ignore", divide="ignore"):
            mom, ab = c[:, a - 22] / c[:, a - 253] - 1, c[:, a - 1] / c[:, a - 253] - 1
        good = ok[:, a - 1] & np.isfinite(mom)
        if rule == "DUALMOM":
            good &= ab > B2.RF_12M
        mom = np.where(good, mom, -np.inf)
        out += [(int(i), a, float(o[i, a]), b, float(o[i, b])) for i in np.argsort(-mom, kind="stable")[:10] if mom[i] > -np.inf]
    return out


def v20(days, F, ok, mkt):
    """regular_swing's V20 with the exit it forgot: the open 250 sessions after the entry when the target was never touched."""
    o, h, l, c, T, out = F["o"], F["h"], F["l"], F["c"], len(days), []
    with np.errstate(invalid="ignore"):
        green, high = c > o, c > RS.sma(c, 200)
    for i in np.nonzero(ok.any(axis=1))[0]:
        j = P.WARM
        while j < T - 1:
            if not green[i, j]:
                j += 1
                continue
            k = j
            while k + 1 < T and green[i, k + 1]:
                k += 1
            O, C = float(o[i, j]), float(c[i, k])
            m = next((m for m in range(k + 1, min(T, k + 251)) if l[i, m] <= O and mkt[m]), None) if C / O >= 1.20 and high[i, k] else None
            if m is None or h[i, m] >= C:                                # no dip, or dip and target on one day: no trade, as in the first study
                j = k + 1 if m is None else m + 1
                continue
            x = next((x for x in range(m + 1, min(T, m + 251)) if h[i, x] >= C), None)
            b = x if x is not None else m + 250
            if b < T and ok[i, m]:
                out.append((int(i), m, min(float(o[i, m]), O), b, max(float(o[i, b]), C) if x is not None else float(o[i, b])))
            j = b + 1
    return out


def period(rule, days, syms, F, ok):
    cc = B6.day_parts(F)[2]
    rb, out = [j for j in B6.rebalances(days, B6.PERIOD[rule]) if j >= P.WARM], []
    for a, b in zip(rb, rb[1:]):
        if b + 1 >= len(days):
            break
        m = np.nonzero(ok[:, a])[0]
        x = B6.period_score(rule, days, cc[m], a)
        for i in B6.ranked(x, [syms[k] for k in m], np.ones(len(m), bool))[:10]:
            out.append((int(m[i]), a + 1, float(F["o"][m[i], a + 1]), b + 1, float(F["o"][m[i], b + 1])))
    return out


def fills(job, days, syms, F, N, ok):
    """{rule: [(share, day, price, day, price)]} of one job; ok = on the LIST, traded that day and the next."""
    keep = RS.sma, RS.Book
    RS.sma, RS.Book = B15.sma, Raw
    try:
        rule, mkt = (job[:-4], True) if job.endswith("_MKT") else (job, False)
        if rule == "V20":
            return {job: v20(days, F, ok, B2.market_ok(N, len(days), mkt))}
        if rule in RANKED:
            return {job: ranked(rule, days, F, ok, B2.market_ok(N, len(days), mkt))}
        if rule in PERIOD:
            return {job: period(rule, days, syms, F, ok)}
        if rule == "SHORT":
            sig, out = B7.signals(F, N), {}
            for v in SHORT:
                sg, key = sig[v.rsplit("_", 1)[0]]
                out[v] = B7.run_long(sg & ok, key, int(v.rsplit("_H", 1)[1]), v.startswith("EH"), days, syms, F)
            return out
        run = RS.run_rule if rule in SWING else B2.run_swing_rule if rule in TWO else B3.run_swing_rule
        ts = run(rule, days, syms, F, N, mkt)
        if rule == "SMA44":
            ts = [(i, a, p, b, p if F["l"][i, a - 1] >= p else q) for i, a, p, b, q in ts]
        back = 0 if rule in ("BTST", "V20") else 1                       # the day whose close (V20: whose range) gives the entry
        return {job: [t for t in ts if ok[t[0], t[1] - back]]}
    finally:
        RS.sma, RS.Book = keep


def money(rule, ts, days, syms, F, lists, real):
    """The fills in rupees; net = excess over holding the LIST between the same prices, net_raw = plain."""
    src, dst, memo, out = "c" if rule.startswith(("BTST", "EH")) else "o", "c" if rule in SHORT else "o", {}, []
    for i, a, p, b, q in ts:
        t = B14.book(days, syms[i], a, p, b, q, 1, SLIP, "equity_cnc", RS_TRADE)
        if t is None:
            continue
        if (a, b) not in memo:
            m = lists[days[a][:7]]
            m = m[real[m, a]]
            memo[a, b] = float(np.mean(F[dst][m, b] / F[src][m, a] - 1))
        k = memo[a, b] * p * t["qty"]
        out.append({**t, "net_raw": t["net"], "net": round(t["net"] - k, 2), "net_2x": round(t["net_2x"] - k, 2)})
    return sorted(out, key=lambda t: (t["j0"], t["symbol"]))


def shock(folder, days, syms, F, lists, real):
    path = lambda d: os.path.join(folder, d + ".zip")
    rows = {d: P.read(path(d)) for d in days}
    names, O, C, V = P.panel(days, rows.get)
    raw = B16.run(days, names, O, C, V, B16.ipos(days, rows, lambda d: B16.listings(path(d)), O), np.ones(len(days)))
    out = {}
    for v in SHOCK:                                                      # B16's fills had 0.10 / 0.15 %: taken off, put on again by money()
        s = 0.0010 if v in ("CR_5", "SU_5") else 0.0015
        own = [t["symbol"] for t in raw[v]]
        out[v] = money(v, [(k, t["j0"], t["entry"] / (1 + s), t["j1"], t["exit"] / (1 - s)) for k, t in enumerate(raw[v])],
                       days, own, F, lists, real)
    return out


def portfolio(ts, a, b, seed=0):
    """Growth of SLOTS equal slots from session a to b (entries from a on), the median of DRAWS random picks."""
    ts, got = [t for t in ts if a <= t["j0"] and t["j1"] <= b], []
    for n in range(DRAWS):
        rnd = random.Random(seed + n)
        order = sorted(ts, key=lambda t: (t["j0"], rnd.random()))
        cash, eq, open_ = 1.0, 1.0, []
        for t in order:
            for x in [x for x in open_ if x[0] <= t["j0"]]:
                cash += x[1]
                eq += x[1] - x[2]
                open_.remove(x)
            stake = min(eq / SLOTS, cash)
            if len(open_) < SLOTS and stake > 1e-9 and t["symbol"] not in [x[3] for x in open_]:
                cash -= stake
                open_.append((t["j1"], stake * (1 + t["net_raw"] / (t["entry"] * t["qty"])), stake, t["symbol"]))
        got.append(cash + sum(x[1] for x in open_))
    return float(np.median(got))


def list_growth(days, F, lists, real, a, b):
    firsts, g = [a] + [j for j in range(a + 1, b) if days[j][:7] != days[j - 1][:7]] + [b], 1.0
    for x, y in zip(firsts, firsts[1:]):
        m = lists[days[x][:7]]
        m = m[real[m, x]]
        g *= float(np.mean(F["o"][m, y] / F["o"][m, x]))
    return g


G = {}


def work(job):
    if job == "SHOCK":
        return shock(G["folder"], G["days"], G["syms"], G["F"], G["lists"], G["real"])
    got = fills(job, G["days"], G["syms"], G["F"], G["N"], G["ok"])
    return {v: money(v, ts, G["days"], G["syms"], G["F"], G["lists"], G["real"]) for v, ts in got.items()}


def index(days, folder):
    """NIFTY = the fund, {o h l c v} by session."""
    rows = {d: B36.fund_row(os.path.join(folder, d + ".zip")) for d in days}
    op = B36.fund_opens(days, rows.get)
    N = {"o": np.array([op.get(d, np.nan) for d in days])}
    N["c"] = np.array([op[d] / rows[d][0] * rows[d][1] if d in op else np.nan for d in days])
    for k in "oc":
        for j in range(1, len(days)):
            if not np.isfinite(N[k][j]):
                N[k][j] = N["c"][j - 1]
    return {**N, "h": N["c"], "l": N["c"], "v": np.ones(len(days))}


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    opt = {}
    for k in ("--out", "--jobs", "--only"):
        if k in argv:
            i = argv.index(k)
            opt[k] = argv[i + 1]
            del argv[i:i + 2]
    folder = argv[0]
    days = sorted(f[:-4] for f in os.listdir(folder) if f.endswith(".zip"))
    names, A, _g, _sym, _isin, X = B25.prices(days, lambda d: B17.read(os.path.join(folder, d + ".zip")))
    lists = B25.month_lists(days, A)
    rows = np.unique(np.concatenate(list(lists.values())))
    at = {int(k): n for n, k in enumerate(rows)}
    lists = {m: np.array([at[int(k)] for k in v], int) for m, v in lists.items()}
    F, real = fill({k: A[k][rows] for k in "ohlcv"}, X[rows])
    del A, X
    ok = member(days, lists, len(rows)) & real
    ok[:, :-1] &= real[:, 1:]
    G.update(folder=folder, days=days, syms=[names[k] for k in rows], F=F, real=real, ok=ok, lists=lists, N=index(days, folder))
    tr = {}
    with mp.get_context("fork").Pool(int(opt.get("--jobs", 3))) as pool:
        for got in pool.imap_unordered(work, sorted((j for j in JOBS if opt.get("--only", j) == j.replace("_MKT", "")), key=lambda v: v not in ("SHOCK", "PCAR_W", "SHORT")), chunksize=1):
            tr.update(got)
            print(*[f"{v} {len(ts)}" for v, ts in got.items()], file=sys.stderr, flush=True)
    assert len(tr) == (2 if "--only" in opt else N_STUDY)
    sess = days[P.WARM:]
    cut = sess[int(len(sess) * RO.P.DISCOVERY_FRAC)]
    RO.N_LAB, RO.N_STUDY, keep = N_LAB, N_STUDY, RO.P.SCREEN_MIN_TRADES
    RO.P.SCREEN_MIN_TRADES = {**keep, "intraday": MIN_TRADES}
    try:
        res = [B14.assess({v: ts}, sess, B2._var_sr(tr, sess), lambda _t: {})[0] for v, ts in sorted(tr.items())]
    finally:
        RO.P.SCREEN_MIN_TRADES = keep
    a, b = days.index(cut), len(days) - 1
    base = {"fund": G["N"]["o"][b] / G["N"]["o"][a], "list": list_growth(days, F, lists, real, a, b)}
    for r in res:
        ts = tr[r["id"]]
        inv = sum(t["entry"] * t["qty"] for t in ts) or 1.0
        r["raw"], r["edge_%"] = round(sum(t["net_raw"] for t in ts)), round(100 * sum(t["net"] for t in ts) / inv, 3)
        r["screen"], r["passes"] = bool(r["screen"]), bool(r["passes"])
        if r["screen"]:
            r["final_raw"] = round(sum(t["net_raw"] for t in ts if t["entry_date"] >= cut))
            r["final_portfolio"] = round(portfolio(ts, a, b), 3)
            r["passes"] = bool(r["passes"] and r["final_raw"] > 0 and r["final_portfolio"] > max(base.values()))
    rep = {"n_trials": N_LAB + N_STUDY, "sessions": [sess[0], sess[-1], len(sess), cut], "shares": len(rows), "final_growth": base,
           "results": res, "add": [r["id"] for r in res if r["passes"]]}
    print(json.dumps(rep, default=str))
    if "--out" in opt:
        with open(opt["--out"], "w") as f:
            json.dump({"report": rep, "trades": tr}, f, default=str)
    return 0


if __name__ == "__main__":
    sys.exit(main())
