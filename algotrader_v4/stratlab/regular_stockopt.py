"""
stratlab/regular_stockopt.py - regular batch 13: single-STOCK options (owner's request 24 Dec 2026: find more like the SENSEX
straddles). Every option study before this one used index options only. Research only: nothing here trades.

DATA    Hugging Face thetrademarkk/india-index-options-1m, stocks_options/ (not committed): 1-minute bars of the monthly stock
        options, Jul 2021 .. Mar 2024 and Sep 2025 .. Jul 2026 (nothing between). The stocks with at least 30 monthly files.
        Checked before the rules ran on a sample of 13 files: ATM bars in about 350 of 375 minutes for most, some files with few
        strikes. No stock prices are in the source: the forward F is read from the options (strike + call - put at the strike
        with the smallest |call - put|, both traded in the last 5 minutes).
PRE-REGISTERED (fixed in this file and committed before any result was computed; do not tune to results).
  A stock-session is used from the day after the previous monthly expiry to the file's own expiry. All decisions use bars before
  the entry minute. The ATM strike is F's strike. Every day a rule takes at most 10 stocks: those with the highest option
  turnover (volume x close, all strikes) in the PREVIOUS session (the gap rules: the largest |gap|). "Trade" = the whole day's
  basket.
    S_0920 / S_1030 / S_1200 / S_1430   sell the ATM straddle, 30 / 30 / 40 / 40 % leg stops, out 15:15, every session
    W_0920 / W_1030 / W_1200            the same in the last 5 sessions before and including expiry
    X_1030 / X_1200                     the same on the expiry day only
    ON_STR       sell the ATM straddle 15:15, buy back 09:20 the next session, no stop, never over expiry
    GAP_STR      F at 09:20 at least 2 % from the last F of the previous session: sell the straddle, 30 % leg stops, out 15:15
    GAP_FADE     at least 3 %: buy the ATM option AGAINST the gap at 09:20, out 15:15, no stop
  => N_STUDY = 12; N = 350,877 + 12 = 350,889.
FILLS   bar open +- max(Rs 0.05, 1.5 %) (stock options are wider than index options); both legs need a bar in the entry minute;
        a stop fills at max(level, bar open) + the haircut; an exit without a bar uses the last close; costs per leg "option".
SIZE    Rs 5 L of margin a straddle at 20 % of the stock's value a leg; Rs 1 L of premium for a purchase. Fractional lots (the
        source has no lot sizes): a real order is 1 lot of about the same value.
JUDGE   regular_options.judge on the days with data: DISCOVERY = first 70 %, net > 0 in both halves, PF >= 1.15, >= 150 days (100
        for the W and gap rules, 25 for X: monthly); one FINAL look: net > 0, PF >= 1.10; half the years positive; FINAL net > 0
        with the haircut doubled and without its 3 best days.
ADD     a passer correlated < 0.70 (daily net) with every better passer (highest FINAL PF first).
KNOWN LIMITS: today's larger F&O stocks (survivorship); no quotes, only trades; expiry-week margins on stock options are higher
than assumed; stock options settle by DELIVERY, so nothing may be held through expiry; a gap of 17 months in the data.

    python -m stratlab.regular_stockopt <stock option dir> [--out report.json] [--jobs 4]
"""
from __future__ import annotations

import json
import math
import multiprocessing as mp
import os
import sys
from collections import defaultdict

import numpy as np

import costs
from . import regular_batch2 as B2
from . import regular_opt_engine as E
from . import regular_options as RO

N_LAB = 350877
NM, M = E.NMIN, E.mins
OUT, ON_OUT, FRESH, TOP = M("15:15"), M("09:20"), 5, 10
MARGIN, MARGIN_PCT, PREMIUM, HAIR = 500_000.0, 0.20, 100_000.0, 0.015
STR = {"S_0920": ("all", "09:20", 0.3), "S_1030": ("all", "10:30", 0.3), "S_1200": ("all", "12:00", 0.4),
       "S_1430": ("all", "14:30", 0.4), "W_0920": ("week", "09:20", 0.3), "W_1030": ("week", "10:30", 0.3),
       "W_1200": ("week", "12:00", 0.4), "X_1030": ("exp", "10:30", 0.3), "X_1200": ("exp", "12:00", 0.4)}
VARIANTS = (*STR, "ON_STR", "GAP_STR", "GAP_FADE")
N_STUDY = len(VARIANTS)
MIN_DAYS = {"W": 100, "X": 25, "G": 100}
GAP_STR, GAP_FADE = 0.02, 0.03
FINAL_PF, CORR_MAX = 1.10, 0.70


def hair(p, mult=1):
    return mult * max(0.05, HAIR * p)


def fresh(c):
    """Last close of each (strike, minute) at most FRESH minutes old, else nan."""
    ix = np.where(np.isfinite(c), np.arange(c.shape[1]), -10 ** 6)
    np.maximum.accumulate(ix, axis=1, out=ix)
    ok = np.arange(c.shape[1]) - ix < FRESH
    return np.where(ok, np.take_along_axis(c, np.maximum(ix, 0), axis=1), np.nan)


def atm(ks, fc, fp, m):
    """(strike index, forward) from closes before minute m; None when no strike has both legs fresh."""
    x = np.abs(fc[:, m - 1] - fp[:, m - 1])
    if not np.isfinite(x).any():
        return None
    i = int(np.nanargmin(x))
    f = float(ks[i] + fc[i, m - 1] - fp[i, m - 1])
    return (i, f) if abs(f / ks[i] - 1) < 0.03 else None              # a chain without a near strike is not ATM


def leg_exit(o, h, c, m0, m1, level):
    """Raw exit price of a leg held from minute m0 to m1; a short leg's stop at `level` on highs, None = no stop."""
    if level is not None:
        w = np.flatnonzero(h[m0:m1] >= level)
        if len(w):
            b = o[m0 + w[0]] if w[0] else level
            return max(level, b) if np.isfinite(b) else level
    if np.isfinite(o[m1]):
        return float(o[m1])
    w = np.flatnonzero(np.isfinite(c[m0:m1]))
    return float(c[m0 + w[-1]]) if len(w) else float(o[m0])


def book(legs, f):
    """legs: [(side, entry, exit)] raw prices -> {net, net_2x, gross}."""
    if legs[0][0] < 0:
        q = MARGIN / (len(legs) * MARGIN_PCT * f)
    else:
        q = PREMIUM / legs[0][1]
    r = {}
    for name, mult in (("net", 1), ("net_2x", 2)):
        g = k = 0.0
        for sd, a, b in legs:
            a, b = max(a + sd * hair(a, mult), 0.0), max(b - sd * hair(b, mult), 0.0)
            buy, sell = (a, b) if sd > 0 else (b, a)
            g += (sell - buy) * q
            k += costs.round_trip_cost(buy * q, sell * q, "option")
        r[name] = g - k
        if mult == 1:
            r["gross"] = g
    return r


def straddle(day, ks, m0, stop):
    p = atm(ks, day["fc"], day["fp"], m0)
    if p is None:
        return None
    i, f = p
    legs = []
    for t in ("CE", "PE"):
        a = day[t]
        e = a["o"][i, m0]
        if not np.isfinite(e) or e <= 0:
            return None
        legs.append((-1, float(e), leg_exit(a["o"][i], a["h"][i], a["c"][i], m0, OUT, e * (1 + stop))))
    return book(legs, f)


def last_f(ks, day):
    for m in range(NM, NM - 30, -1):
        p = atm(ks, day["fc"], day["fp"], m)
        if p:
            return p[1]
    return None


def stock_month(args):
    """One monthly file -> [(variant, day, stock, rank value, trade)]."""
    path, start = args
    import pandas as pd
    sym, exp = path.split(os.sep)[-2], os.path.basename(path)[:-8]
    df = pd.read_parquet(path, columns=["timestamp", "open", "high", "close", "volume", "trading_day", "strike", "option_type"])
    df = df[df.trading_day <= exp].drop_duplicates(subset=["timestamp", "strike", "option_type"])
    m = E.minute_of(df.timestamp)
    ok = (m >= 0) & (m < NM)
    df, m = df[ok].copy(), m[ok]
    df["m"] = m
    ks = np.array(sorted(df.strike.unique()), float)
    if not len(ks):
        return []
    at, days, seq = {k: i for i, k in enumerate(ks)}, {}, []
    for d, g in df.groupby("trading_day"):
        x = {"turn": float((g.volume * g.close).sum())}
        for t in ("CE", "PE"):
            q = g[g.option_type == t]
            i, j = q.strike.map(at).to_numpy(int), q.m.to_numpy(int)
            x[t] = {}
            for k, col in (("o", "open"), ("h", "high"), ("c", "close")):
                z = np.full((len(ks), NM), np.nan)
                z[i, j] = q[col].to_numpy(float)
                x[t][k] = z
        x["fc"], x["fp"] = fresh(x["CE"]["c"]), fresh(x["PE"]["c"])
        days[d] = x
        seq.append(d)
    out = []
    for n, d in enumerate(seq):
        if d <= start or n == 0:
            continue
        x, y, left = days[d], days[seq[n - 1]], len(seq) - 1 - n
        for v, (when, t, stop) in STR.items():
            if when == "week" and left > 4 or when == "exp" and d != exp:
                continue
            r = straddle(x, ks, M(t), stop)
            if r:
                out.append((v, d, sym, y["turn"], r))
        p, f0 = atm(ks, x["fc"], x["fp"], ON_OUT), last_f(ks, y)
        if p and f0:
            g = p[1] / f0 - 1
            if GAP_STR <= abs(g) < 0.2:                                  # 20 % or more: a corporate action
                r = straddle(x, ks, ON_OUT, 0.3)
                if r:
                    out.append(("GAP_STR", d, sym, abs(g), r))
            if GAP_FADE <= abs(g) < 0.2:
                a, i = x["PE" if g > 0 else "CE"], p[0]
                e = a["o"][i, ON_OUT]
                if np.isfinite(e) and e > 0:
                    z = leg_exit(a["o"][i], a["h"][i], a["c"][i], ON_OUT, OUT, None)
                    out.append(("GAP_FADE", d, sym, abs(g), book([(1, float(e), z)], p[1])))
        if left > 0:
            p, nx = atm(ks, x["fc"], x["fp"], OUT), days[seq[n + 1]]
            if p:
                legs = []
                for t in ("CE", "PE"):
                    a, b, i = x[t], nx[t], p[0]
                    e = a["o"][i, OUT]
                    w = b["o"][i, ON_OUT:ON_OUT + 30]
                    w = w[np.isfinite(w)]                                 # the first bar from 09:20 on, at most 30 minutes late
                    if np.isfinite(e) and e > 0:
                        z = float(w[0]) if len(w) else leg_exit(a["o"][i], a["h"][i], a["c"][i], OUT, NM - 1, None)
                        legs.append((-1, float(e), z))
                if len(legs) == 2:
                    out.append(("ON_STR", d, sym, y["turn"], book(legs, p[1])))
    return out


def baskets(rows):
    """[(variant, day, stock, rank, trade)] -> {variant: [one trade per day: the TOP highest ranked stocks]}."""
    by = defaultdict(list)
    for v, d, s, k, r in rows:
        by[v, d].append((-k, s, r))
    tr = {v: [] for v in VARIANTS}
    for (v, d), xs in sorted(by.items(), key=lambda z: z[0][1]):
        xs = sorted(xs, key=lambda z: z[:2])[:TOP]
        t = {k: round(math.fsum(r[k] for _k, _s, r in xs), 2) for k in ("net", "net_2x", "gross")}
        tr[v].append({"entry_date": d, "exit_date": d, "stocks": [s for _k, s, _r in xs], **t})
    return tr


def evaluate(tr, cal):
    RO.N_LAB, RO.N_STUDY = N_LAB, N_STUDY
    vs, old, res = B2._var_sr(tr, cal), RO.P.SCREEN_MIN_TRADES, []
    cut = cal[int(len(cal) * RO.P.DISCOVERY_FRAC)]
    try:
        for v in VARIANTS:
            RO.P.SCREEN_MIN_TRADES = {**old, "intraday": MIN_DAYS.get(v[0], 150)}
            ts = tr[v]
            r = RO.judge(v, ts, cal, vs)
            r["years_ok"], r["passes"], r["gross"] = B2.year_ok(ts), False, round(sum(t["gross"] for t in ts))
            r["positions"] = sum(len(t["stocks"]) for t in ts)
            if r["screen"]:
                fin = [t for t in ts if t["entry_date"] >= cut]
                r["final_2x"] = round(sum(t["net_2x"] for t in fin))
                r["final_no_best3"] = round(sum(sorted(t["net"] for t in fin)[:-3]))
                r["passes"] = bool(r["final"]["net"] > 0 and r["final"]["pf"] >= FINAL_PF and r["years_ok"]
                                   and r["final_2x"] > 0 and r["final_no_best3"] > 0)
            r["proven"] = bool(r["proven"] and r["passes"])
            res.append(r)
    finally:
        RO.P.SCREEN_MIN_TRADES = old
    add = []
    for r in sorted((r for r in res if r["passes"]), key=lambda r: -r["final"]["pf"]):
        if all((B2_corr(tr[r["id"]], tr[k], cal) or 0) < CORR_MAX for k in add):
            add.append(r["id"])
    return {"n_trials": N_LAB + N_STUDY, "days": len(cal), "first": cal[0], "last": cal[-1], "final_from": cut,
            "passes": [r["id"] for r in res if r["passes"]], "add": add, "results": res}


def B2_corr(a, b, cal):
    from . import regular_options2 as R2
    return R2.corr(a, b, cal)


def files(root):
    out = []
    for s in sorted(os.listdir(root)):
        fs = sorted(f for f in os.listdir(os.path.join(root, s)) if f.endswith(".parquet"))
        for i, f in enumerate(fs):
            # the previous monthly expiry when it is the file before (else: 31 days back at most)
            from datetime import date, timedelta
            e = date.fromisoformat(f[:-8])
            p = fs[i - 1][:-8] if i else ""
            out.append((os.path.join(root, s, f), max(p, (e - timedelta(days=31)).isoformat())))
    return out


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    opt = {}
    for k in ("--out", "--jobs"):
        if k in argv:
            i = argv.index(k)
            opt[k] = argv[i + 1]
            del argv[i:i + 2]
    js, rows = files(argv[0]), []
    with mp.Pool(int(opt.get("--jobs", 4))) as pool:
        for r in pool.imap_unordered(stock_month, js, chunksize=4):
            rows.extend(r)
    cal, tr = sorted({r[1] for r in rows}), baskets(rows)
    rep = evaluate(tr, cal)
    rep["files"], rep["stocks"] = len(js), len({r[2] for r in rows})
    if "--out" in opt:
        with open(opt["--out"], "w") as f:
            json.dump({"report": rep, "trades": tr}, f, default=str)
    print({k: v for k, v in rep.items() if k != "results"})
    for r in rep["results"]:
        print(r["id"], "days", r["trades"], "pos", r["positions"], "net", round(r["net"]), "gross", r["gross"], "pf", r["pf"],
              "disc", r["disc"], "screen", r["screen"], "final", r["final"], "2x", r.get("final_2x"), "nb3",
              r.get("final_no_best3"), "worst", r["worst_day"], "yrs", r["by_year"], "PASS" if r["passes"] else "", "dsr",
              r["dsr"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
