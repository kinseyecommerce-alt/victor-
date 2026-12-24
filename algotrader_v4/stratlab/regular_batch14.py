"""
stratlab/regular_batch14.py - regular batch 14 (owner's request 24 Dec 2026: "Find more strategies in same nse Market all types
of trading"): kinds of trading on the NSE that no earlier batch tested. Research only: nothing here trades.

PRE-REGISTERED (fixed in this file and committed before any result was computed; do not tune to results).
A. MID-SIZE COMPANIES, the opening-gap fade (batches 5 / 8 used NIFTY-100 names; gap_half holds 15 minutes only). The 105 names
   of builder_universe.NIFTY200_SNAPSHOT outside the batch 5 data; fade at the official open, exit at the day's close, MIS,
   Rs 1 lakh, 0.10 % slippage a side (double batch 5's), at most 10 a day, largest |gap| first; |gap| > 20 % excluded.
     MG2_3 2-3 %   MG3_8 3-8 %   MG8_15 8-15 %   MG3_8_SL3 = MG3_8 with a 3 % stop (assumed hit whenever the range reaches it)
B. INCOME TRADES on NIFTY weekly options (real 1-minute prices, regular_batch9's engine, fills and sizes): sold at 10:20 on the
   first session after an expiry, bought back 15:15 on the next expiry day, no stop. sd as in batch 9.
     CC_SD1 / CC_SD05    covered call: the CALL 1 / 0.5 sd above. Only the option leg is judged = the gain over just holding
                         the index fund
     CSP_SD1 / CSP_SD05  cash-secured put: the PUT 1 / 0.5 sd below
     CSP_TR              CSP_SD05 only while the previous close is above its 20-session mean
C. ETFs (NSE-listed, Yahoo daily bars; Rs 1 lakh, CNC, 0.10 % a side; signals on the close, fills at the next open; judged on
   EXCESS over NIFTYBEES held over the same days, because holding it is the alternative; an ETF joins after 130 bars)
     ETF_SHOP   the popular Indian "ETF shop": every session buy the ETF furthest below its 20-session mean that is not already
                held; sell after a close 6 % above the entry, or 250 sessions
     ETF_MOM    first session of a month: hold the 2 ETFs with the best 126-session return (only if > 0) for the month
     ETF_RSI2   RSI(2) < 10 and close > its 126-session mean; exit close > its 5-session mean or 10 sessions
D. PAIRS: 18 fixed same-industry pairs (PAIRS below), Rs 5 lakh a leg, futures costs, 0.05 % a side and leg; r = log(A / B)
     PAIR_60 / PAIR_20   z of r over 60 / 20 sessions; |z| >= 2 at the close: fade at the next open; out at the open after
                         |z| <= 0.5, a changed sign, or 20 sessions; one position a pair
     PAIR_DAY            |r - yesterday's r| >= 2 %: fade from the next open to that day's close
     no entry when either share moved more than 20 % on one of the last 60 sessions (corporate action)
   => N_STUDY = 15.  Lot sizes are ignored in D and the ETFs' real spreads are unknown (0.10 % is an assumption).
JUDGE   regular_options.judge: DISCOVERY = first 70 % of the sessions, net > 0 in both halves, PF >= 1.15, >= 150 trades; one
        FINAL look for screen passers. DSR at N = 350,889 (batch 13's N) + 15.
ADD     screen; FINAL net > 0 and PF >= 1.10; half the years positive; in FINAL also net > 0 with the slippage doubled and
        net > 0 without its 3 best trades; and correlation < 0.70 with the live bet it resembles (A: GF3_8's daily net =
        gap_close; B: batch 9's R_NAKED / R_FRI / R_EXP per expiry cycle). Of passers correlated >= 0.70 with EACH OTHER only
        the one with the highest FINAL PF is an add.
KNOWN LIMITS  today's index members (survivorship: favours longs, and gap-down buying most of all); Yahoo opens of thinly
        traded names (every passer of A must be checked against NSE's own prices); the final windows were seen by relatives.

    cd algotrader_v4
    python -m stratlab.regular_batch14 <yahoo dir of batch 5> <yahoo dir with mid/ etf/ NSEBANK.json> <hf dir> <vix.json>
                                       [--out report.json] [--jobs 3]
"""
from __future__ import annotations

import json
import multiprocessing as mp
import os
import shutil
import sys
import tempfile

import numpy as np

import costs
from . import regular_batch2 as B2
from . import regular_batch5 as B5
from . import regular_batch8 as B8
from . import regular_batch9 as B9
from . import regular_options as RO
from . import regular_swing as RS

N_LAB = 350889
MID = {"MG2_3": (0.02, 0.03, None), "MG3_8": (0.03, 0.08, None), "MG8_15": (0.08, 0.15, None),
       "MG3_8_SL3": (0.03, 0.08, 0.03)}
OPT = {"CC_SD1": ("CE", 1.0, False), "CC_SD05": ("CE", 0.5, False), "CSP_SD1": ("PE", 1.0, False),
       "CSP_SD05": ("PE", 0.5, False), "CSP_TR": ("PE", 0.5, True)}
ETF = ("ETF_SHOP", "ETF_MOM", "ETF_RSI2")
PAIR = ("PAIR_60", "PAIR_20", "PAIR_DAY")
N_STUDY = len(MID) + len(OPT) + len(ETF) + len(PAIR)
PAIRS = (("HDFCBANK", "ICICIBANK"), ("KOTAKBANK", "AXISBANK"), ("SBIN", "BANKBARODA"), ("TCS", "INFY"), ("HCLTECH", "WIPRO"),
         ("BAJFINANCE", "BAJAJFINSV"), ("TATASTEEL", "JSWSTEEL"), ("HINDALCO", "VEDL"), ("BPCL", "IOC"), ("SUNPHARMA", "CIPLA"),
         ("DRREDDY", "LUPIN"), ("ULTRACEMCO", "AMBUJACEM"), ("MARUTI", "M&M"), ("HEROMOTOCO", "BAJAJ-AUTO"),
         ("NTPC", "POWERGRID"), ("BRITANNIA", "NESTLEIND"), ("DABUR", "COLPAL"), ("NSEI", "NSEBANK"))
SLIP_A = SLIP_C = 0.0010
SLIP_D = 0.0005
FINAL_PF, CORR_MAX = 1.10, 0.70


def book(days, sym, j0, p0, j1, p1, side, slip, kind, rs):
    """One leg with the slippage once (net) and doubled (net_2x); None when a share costs more than rs."""
    t = {"symbol": sym, "entry_date": days[j0], "exit_date": days[j1], "j0": j0, "j1": j1, "side": side}
    for name, k in (("", 1), ("_2x", 2)):
        e, x = p0 * (1 + side * slip * k), p1 * (1 - side * slip * k)
        q = int(rs // p0)
        if q <= 0:
            return None
        b, s = (e, x) if side > 0 else (x, e)
        gross = side * (x - e) * q
        t["net" + name] = round(gross - costs.round_trip_cost(b * q, s * q, kind), 2)
        if k == 1:
            t.update(entry=round(e, 4), exit=round(x, 4), qty=q, gross=round(gross, 2))
    return t


# --------------------------------------------------------------------------------------------------- A mid-size gaps
def run_mid(days, syms, A, N, warm=RS.WARM):
    o, h, l, c = (A[k] for k in "ohlc")
    g, _gN, _pc = B5.gaps(A, N)
    res = {v: [] for v in MID}
    for v, (lo, hi, sl) in MID.items():
        with np.errstate(invalid="ignore"):
            sig = (np.abs(g) >= lo) & ((np.abs(g) < hi) if v == "MG2_3" else (np.abs(g) <= hi))
            if v == "MG8_15":
                sig &= np.abs(g) > lo
        for j in range(warm, len(days)):
            ix = [i for i in np.nonzero(sig[:, j])[0] if np.isfinite(c[i, j])]
            for i in sorted(ix, key=lambda i: (-abs(g[i, j]), syms[i]))[:B5.PER_DAY]:
                s, p0, p1 = (-1 if g[i, j] > 0 else 1), o[i, j], c[i, j]
                if sl:
                    st = p0 * (1 - s * sl)
                    if (h[i, j] >= st) if s < 0 else (l[i, j] <= st):
                        p1 = st
                t = book(days, syms[i], j, p0, j, p1, s, SLIP_A, "equity_mis", 1e5)
                if t:
                    res[v].append(t)
    return res


# --------------------------------------------------------------------------------------------------- B income trades
_LEGS = B9.legs_of


def _legs(kind, s, sd, trend=0):
    if kind not in OPT:
        return _LEGS(kind, s, sd, trend)
    typ, z, tr = OPT[kind]
    if tr and trend <= 0:
        return []
    return [(B9.up(s + z * sd), "CE", -1)] if typ == "CE" else [(B9.down(s - z * sd), "PE", -1)]


def opt_cycle(job):
    n = len(job[2]) - 1
    B9.legs_of = _legs
    B9.VARIANTS = {v: ("hold", n, v, None, None) for v in OPT} if n >= 1 else {}
    r = B9.cycle(job)
    return {k: r.get(k, []) for k in (*OPT, *B9.REFS)}


# --------------------------------------------------------------------------------------------------------- C ETFs
def run_etf(days, syms, A, warm=RS.WARM):
    o, c = A["o"], A["c"]
    T, nb = len(days), syms.index("NIFTYBEES")
    res = {v: [] for v in ETF}
    s5, s20, s126 = (RS.sma(c, n) for n in (5, 20, 126))
    rsi = np.stack([RS.rsi2(c[i]) for i in range(len(syms))]) if RS.rsi2(c).shape != c.shape else RS.rsi2(c)
    old = np.cumsum(np.isfinite(c), axis=1) >= 130

    def add(v, i, j0, j1):
        if not (np.isfinite(o[i, j0]) and np.isfinite(o[i, j1]) and np.isfinite(o[nb, j0]) and np.isfinite(o[nb, j1])):
            return
        w = c[i, j0 - 1:j1 + 1]
        w = w[np.isfinite(w)]
        if len(w) > 1 and np.max(np.abs(w[1:] / w[:-1] - 1)) > 0.20:            # an unadjusted unit split
            return
        t = book(days, syms[i], j0, o[i, j0], j1, o[i, j1], 1, SLIP_C, "equity_cnc", 1e5)
        if t:
            b = (o[nb, j1] / o[nb, j0] - 1) * o[i, j0] * t["qty"]
            t.update(net_raw=t["net"], net=round(t["net"] - b, 2), net_2x=round(t["net_2x"] - b, 2))
            res[v].append(t)

    held = {}
    for j in range(warm, T - 1):                                                # j = signal session, fill at j + 1
        for i in [i for i, (j0, p) in held.items() if (np.isfinite(c[i, j]) and c[i, j] >= p * 1.06) or j - j0 >= 249]:
            add("ETF_SHOP", i, held.pop(i)[0], j + 1)
        d = [(c[i, j] / s20[i, j] - 1, i) for i in range(len(syms)) if old[i, j] and i not in held
             and np.isfinite(c[i, j]) and np.isfinite(s20[i, j]) and np.isfinite(o[i, j + 1])]
        if d and min(d)[0] < 0:
            held[min(d)[1]] = (j + 1, o[min(d)[1], j + 1])
    for i, (j0, _p) in held.items():
        if j0 < T - 1:
            add("ETF_SHOP", i, j0, T - 1)
    first = [j for j in range(warm, T) if days[j][:7] != days[j - 1][:7]]
    for a, b in zip(first, first[1:]):
        r = [(c[i, a - 1] / c[i, a - 127] - 1, i) for i in range(len(syms)) if old[i, a - 1]]
        for x, i in sorted((x for x in r if np.isfinite(x[0]) and x[0] > 0), reverse=True)[:2]:
            add("ETF_MOM", i, a, b)
    for i in range(len(syms)):
        j = warm
        while j < T - 2:
            if old[i, j] and rsi[i, j] < 10 and c[i, j] > s126[i, j]:
                k = j + 1
                while k < T - 2 and not c[i, k] > s5[i, k] and k - j < 10:
                    k += 1
                add("ETF_RSI2", i, j + 1, k + 1)
                j = k + 1
            else:
                j += 1
    return res


# --------------------------------------------------------------------------------------------------------- D pairs
def run_pairs(days, P, warm=RS.WARM):
    """P: {symbol: {"o": array, "c": array}} on the calendar `days`."""
    res, T = {v: [] for v in PAIR}, len(days)

    def add(v, a, b, side, j0, p0, j1, p1):
        legs = [book(days, s, j0, x0, j1, x1, sd, SLIP_D, "future", 5e5) for s, x0, x1, sd in
                ((a, p0[0], p1[0], side), (b, p0[1], p1[1], -side)) if np.isfinite(x0) and np.isfinite(x1)]
        if len(legs) == 2 and all(legs):
            res[v].append({"symbol": f"{a}/{b}", "entry_date": days[j0], "exit_date": days[j1], "side": side,
                           **{k: round(legs[0][k] + legs[1][k], 2) for k in ("net", "net_2x", "gross")}})

    for a, b in PAIRS:
        oa, ob, ca, cb = P[a]["o"], P[b]["o"], P[a]["c"], P[b]["c"]
        r = np.log(ca / cb)
        big = np.zeros(T)
        with np.errstate(invalid="ignore"):
            big[1:] = (np.abs(ca[1:] / ca[:-1] - 1) > 0.2) | (np.abs(cb[1:] / cb[:-1] - 1) > 0.2)
        clean = np.array([big[max(0, j - 59):j + 1].sum() == 0 for j in range(T)])
        for v, n in (("PAIR_60", 60), ("PAIR_20", 20)):
            z = np.full(T, np.nan)
            for j in range(n - 1, T):
                w = r[j - n + 1:j + 1]
                if np.isfinite(w).all() and w.std() > 0:
                    z[j] = (w[-1] - w.mean()) / w.std()
            j = warm
            while j < T - 2:
                if clean[j] and abs(z[j]) >= 2:
                    s, k = (-1 if z[j] > 0 else 1), j + 1
                    while k < T - 2 and k - j < 20 and not (np.isfinite(z[k]) and -s * z[k] <= 0.5):
                        k += 1
                    add(v, a, b, s, j + 1, (oa[j + 1], ob[j + 1]), k + 1, (oa[k + 1], ob[k + 1]))
                    j = k + 1
                else:
                    j += 1
        for j in range(warm, T - 1):
            d = r[j] - r[j - 1]
            if clean[j] and abs(d) >= 0.02:
                add("PAIR_DAY", a, b, -1 if d > 0 else 1, j + 1, (oa[j + 1], ob[j + 1]), j + 1, (ca[j + 1], cb[j + 1]))
    return res


# ---------------------------------------------------------------------------------------------------------- judge
def assess(tr, sessions, var_sr, corrs):
    """tr {variant: trades}; corrs(trades) -> {reference: correlation}."""
    cut = sessions[int(len(sessions) * RO.P.DISCOVERY_FRAC)]
    out = []
    for v, ts in tr.items():
        r = RO.judge(v, ts, sessions, var_sr)
        r["years_ok"], r["gross"] = B2.year_ok(ts), round(sum(t["gross"] for t in ts))
        r["net_2x"], r["corr"], r["passes"] = round(sum(t["net_2x"] for t in ts)), corrs(ts), False
        if r["screen"]:
            fin = [t for t in ts if t["entry_date"] >= cut]
            r["final_2x"] = round(sum(t["net_2x"] for t in fin))
            r["final_no_best3"] = round(sum(sorted(t["net"] for t in fin)[:-3]))
            r["passes"] = bool(r["final"]["net"] > 0 and r["final"]["pf"] >= FINAL_PF and r["years_ok"]
                               and r["final_2x"] > 0 and r["final_no_best3"] > 0)
        r["same_bet"] = any(x is None or x >= CORR_MAX for x in r["corr"].values())
        out.append(r)
    return out


def adds(res, tr, corr):
    add = []
    for r in sorted((r for r in res if r["passes"] and not r["same_bet"]), key=lambda r: -r["final"]["pf"]):
        if all((corr(tr[r["id"]], tr[k]) or 0) < CORR_MAX for k in add):
            add.append(r["id"])
    return add


def load_with_index(path, idx_file):
    """RS.load needs NSEI.json in the directory: load through a temporary directory of links."""
    with tempfile.TemporaryDirectory() as d:
        for f in os.listdir(path):
            if f.endswith(".json"):
                os.symlink(os.path.abspath(os.path.join(path, f)), os.path.join(d, f))
        if not os.path.exists(os.path.join(d, "NSEI.json")):
            shutil.copy(idx_file, os.path.join(d, "NSEI.json"))
        return RS.load(d)


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    opt = {}
    for k in ("--out", "--jobs"):
        if k in argv:
            i = argv.index(k)
            opt[k] = argv[i + 1]
            del argv[i:i + 2]
    base, new, hf, vix = argv
    RO.N_LAB, RO.N_STUDY = N_LAB, N_STUDY
    nsei = os.path.join(base, "NSEI.json")
    days, bs, BA, BN = RS.load(base)
    sess = days[RS.WARM:]
    ref = B8.daily(B5.run_variant("GF3_8", days, bs, BA, BN), sess)
    d1, ms, MA, MN = load_with_index(os.path.join(new, "mid"), nsei)
    d2, es, EA, _ = load_with_index(os.path.join(new, "etf"), nsei)
    with tempfile.TemporaryDirectory() as d:
        shutil.copy(os.path.join(new, "NSEBANK.json"), d)
        d3, _b, KA, _ = load_with_index(d, nsei)
    assert days == d1 == d2 == d3
    P = {s: {"o": BA["o"][i], "c": BA["c"][i]} for i, s in enumerate(bs)}
    P["NSEI"], P["NSEBANK"] = {"o": BN["o"], "c": BN["c"]}, {"o": KA["o"][0], "c": KA["c"][0]}
    parts = {"A": run_mid(days, ms, MA, MN), "C": run_etf(days, es, EA), "D": run_pairs(days, P)}
    osess, jobs = B9.jobs_of(hf, vix)
    B = {v: [] for v in (*OPT, *B9.REFS)}
    with mp.Pool(int(opt.get("--jobs", 3))) as pool:
        for r in pool.imap(opt_cycle, jobs, chunksize=4):
            for v, ts in r.items():
                B[v].extend(ts)
    cyc = [j[1] for j in jobs]
    daily = {k: v for x in parts.values() for k, v in x.items()}
    vs = B2._var_sr(daily, sess)
    dcorr = lambda a, b: B8.corr(B8.daily(a, sess), B8.daily(b, sess))
    ccorr = lambda a, b: B9.corr(a, b, cyc)
    ob = {v: B[v] for v in OPT}
    res = {"A": assess(parts["A"], sess, vs, lambda ts: {"GF3_8": B8.corr(B8.daily(ts, sess), ref)}),
           "B": assess(ob, osess, B2._var_sr(ob, osess), lambda ts: {k: ccorr(ts, B[k]) for k in B9.REFS}),
           "C": assess(parts["C"], sess, vs, lambda ts: {}), "D": assess(parts["D"], sess, vs, lambda ts: {})}
    rep = {"n_trials": N_LAB + N_STUDY, "daily": [sess[0], sess[-1], len(sess), sess[int(len(sess) * 0.7)]],
           "options": [osess[0], osess[-1], len(osess), len(cyc)], "mid_names": len(ms), "etfs": es,
           "refs": {k: round(sum(t["net"] for t in B[k])) for k in B9.REFS}, "results": res,
           "add": [x for p in "ACD" for x in adds(res[p], parts[p], dcorr)] + adds(res["B"], ob, ccorr)}
    print(json.dumps(rep, indent=1, default=str))
    if "--out" in opt:
        with open(opt["--out"], "w") as f:
            json.dump({"report": rep, "trades": {**daily, **B}}, f, default=str)
    return 0


if __name__ == "__main__":
    sys.exit(main())
