"""
stratlab/regular_batch6.py - an EIGHTH set of "regular" strategies (owner's request 23 Dec 2026: "Find more regular
agent in entire git hub and implement here"): rules found in public GitHub repositories that no earlier batch tested.
Research only: nothing here trades, and no agent reads it. "Entire GitHub" cannot be covered; this is what a web survey
turned up that our data can test.

SOURCES (rules only; no published result is used as evidence):
  [Y] Yash141414/Portfolio - NIFTY weekly option rules by days to expiry, frozen and then tested on a holdout. The author
      reports that the combined book FAILED its holdout and that one rule was positive in every period: the
      day-before-expiry fade credit spread. That rule was picked after seeing Jan 2023 - Oct 2026, which overlaps our
      data, so OUR FINAL WINDOW IS NOT CLEAN for it (years before 2023 are the independent part; read by_year).
  [K] KalyaniDD/the-overnight-divide - the overnight / intraday "tug of war" (Lou, Polk, Skouras 2019).
  [D] Dhirajdas18/pca-stat-arb - PCA-residual reversal on NSE stocks (the author: does not survive futures costs).
  [A] asavinov/awesome-systematic-trading - catalogue: short-term reversal, 12-month cycle, betting against beta, momentum
      and reversal combined with volatility.

PRE-REGISTERED (fixed in this file and committed before any result was computed; do not tune to results).

A. OPTIONS (NIFTY and BANKNIFTY; data, fills, costs and sizing of regular_opt_engine: real 1-minute bars, front expiry;
   day types: "exp" expiry session, "t1" the session before it, "far" every other session with front-expiry data).
   s = the index close of the minute before the entry; ref PC = the previous session's index close, OP = today's 09:15
   open; dirn = sign(s - ref), 0 = no trade; FADE uses -dirn, WITH uses +dirn. Bullish credit spread = sell the PE,
   buy a lower PE; bearish = sell the CE, buy a higher CE; widths in strikes (50 NIFTY, 100 BANKNIFTY).
  FCS_T1        FADE PC at 10:30: ATM credit spread 5 strikes wide, no stop, out 15:15                [Y]    (t1)
  FCS_T1_S100   FCS_T1 closed when its loss reaches 100 % of the credit (closes, next open)                   (t1)
  FCS_OP12      FADE OP at 10:00: ATM credit spread 5 strikes wide, no stop, out 12:00                [Y]    (exp)
  FCS_OP15      FCS_OP12 held to 15:15                                                                       (exp)
  WCS_FAR       WITH PC at 09:30: credit spread short 2 strikes OTM, 3 wide, no stop, out 12:00       [Y]    (far)
  FBUY_T1       FADE PC at 10:20: buy the ATM option, no stop, out 15:15                              [Y]    (t1)
  FDS_OP12      FADE OP at 10:00: ATM debit spread 6 strikes wide, no stop, out 12:00                 [Y]    (exp)
  Credit spreads: Rs 1 lakh maximum loss; bought option / debit spread: Rs 1 lakh of premium of the long leg.
  => 7 per index, 14 trials.

B. STOCKS, ONE DAY (daily bars of batch 5: 97 NIFTY-100 names; Rs 1 lakh a trade; +-0.05 % a side; raw net).
   on(t) = open / previous close - 1, id(t) = close / open - 1; moves over 20 % excluded (corporate action).
  TOW_DAY    [K] score = mean over n in (20, 60, 120, 250) of z(mean id) - z(mean on), z across stocks, data up to
             yesterday; long the 5 highest, short the 5 lowest; open -> close, MIS
  TOW_NIGHT  [K] the same score negated (high past overnight, low past intraday), data up to yesterday; long the 5
             highest; today's close -> tomorrow's open, CNC delivery costs (no overnight shorts in cash)
  PDR        previous-day reversal: long yesterday's 5 worst, short its 5 best by close-to-close return; open -> close, MIS
  OVR2       two-step overreaction: yesterday's |return| >= 3 % AND today's gap in the SAME direction, 1 % <= |gap| <= 8 %:
             fade it; at most 10 a day, largest |return + gap| first; open -> close, MIS

C. STOCKS, WEEK / MONTH (CNC longs, Rs 1 lakh each, 10 names, signal on the close of the last session of the ISO week /
   calendar month, entry at the next open, exit at the open after the next signal; judged on EXCESS over the
   equal-weight 97 for the same opens)
  STR_W      [A] the 10 lowest 5-session returns                                                              (week)
  PCAR_W     [D] the 10 lowest 5-session residuals / residual sd: correlation PCA on 252 daily returns, 4 factors   (week)
  SEAS12     [A] the 10 highest mean same-calendar-month returns of NEXT month in all earlier years (>= 3)     (month)
  LOWBETA    [A] the 10 lowest 252-session betas to the equal-weight basket                                    (month)
  MOMREVV    [A] among the more volatile half (252-session sd), the third with the highest 126-session return skipping
             21, then its 10 lowest 21-session returns                                                          (month)

N_STUDY = 14 + 4 + 5 = 23.
judge   regular_options.judge: DISCOVERY = the first 70 % of the sessions, net > 0 in both halves, PF >= 1.15, >= 150
        trades; ONE FINAL look (last 30 %) for screen passers only, net > 0 and PF >= 1.10; DSR at N = N_LAB + 23,
        N_LAB = 327,000 (the builder's global N of 23 Dec 2026, 326,568, plus the regular batches, rounded up).
add     screen AND FINAL AND half the calendar years positive AND daily-net correlation < 0.70 with every agent of the same
        kind already built (options: regular_batch4.refs + its three passers; one-day stocks: GF3_8); an
        unavailable correlation fails. For [Y] rules also: net > 0 over the years before 2023.

    cd algotrader_v4
    python -m stratlab.regular_batch6 opt <option data dir> NIFTY|BANKNIFTY --out f.json
    python -m stratlab.regular_batch6 stk <yahoo json dir> --out f.json
"""
from __future__ import annotations

import json
import sys

import numpy as np

from . import regular_batch2 as B
from . import regular_batch4 as B4
from . import regular_batch5 as B5
from . import regular_opt_engine as E
from . import regular_options as RO
from . import regular_options2 as R2
from . import regular_swing as RS

N_LAB, N_STUDY = 327000, 23
FINAL_PF, CORR_MAX = 1.10, 0.70
M = E.mins


# ===================================================================================================== A. OPTIONS
def direction(d, t, ref):
    r = d.prev_close if ref == "PC" else float(d.spot["o"][0])
    s = E.spot_at(d, t)
    return int(np.sign(s - r)) if s == s and r == r and r > 0 else 0


def vertical(d, t, out, dirn, otm, width, credit, stop=None):
    """dirn +1 bullish / -1 bearish. Credit: PE spread when bullish; debit: CE spread when bullish; width 0 = one leg."""
    if not dirn:
        return None
    st, k0 = E.STEP[d.sym], E.atm(d, t)
    typ = ("PE" if dirn > 0 else "CE") if credit else ("CE" if dirn > 0 else "PE")
    away = 1 if typ == "CE" else -1
    side = -1 if credit else 1
    k1 = k0 + away * otm * st
    legs = [E.Leg(k1, typ, side)]
    if width:
        legs.append(E.Leg(k1 + away * width * st, typ, -side))
    return E.Plan(t, out, legs, sizing="defined" if credit else "buy", comb_stop=stop)


# id: (day type, ref, fade, entry, exit, otm, width, credit, stop)
OPT = {"FCS_T1": ("t1", "PC", 1, "10:30", "15:15", 0, 5, True, None),
       "FCS_T1_S100": ("t1", "PC", 1, "10:30", "15:15", 0, 5, True, 1.0),
       "FCS_OP12": ("exp", "OP", 1, "10:00", "12:00", 0, 5, True, None),
       "FCS_OP15": ("exp", "OP", 1, "10:00", "15:15", 0, 5, True, None),
       "WCS_FAR": ("far", "PC", 0, "09:30", "12:00", 2, 3, True, None),
       "FBUY_T1": ("t1", "PC", 1, "10:20", "15:15", 0, 0, False, None),
       "FDS_OP12": ("exp", "OP", 1, "10:00", "12:00", 0, 6, False, None)}


def opt_plan(vid, d):
    _k, ref, fade, t, out, otm, w, credit, stop = OPT[vid]
    dirn = direction(d, M(t), ref)
    return vertical(d, M(t), M(out), -dirn if fade else dirn, otm, w, credit, stop)


def opt_refs():
    rf = dict(B4.refs())
    for k in ("STR1030_SL30", "STR1200_SL40", "PREM10_SL100"):
        rf[f"{k}-exp"] = ("exp", lambda d, k=k: B4.run_one(k, d, {"vix": None}))
    return rf


def run_opt(data_dir, sym):
    days = list(E.iter_days(data_dir, sym))
    exp = {d.day for d in days if d.dte == 0}
    prev = {d.day: (str(d.hist[-1][0])[:10] if d.hist else None) for d in days if d.day in exp}
    t1 = {a.day for a, b in zip(days, days[1:])
          if b.day in exp and a.dte > 0 and a.expiry == b.expiry and prev.get(b.day) == a.day}
    rf = opt_refs()
    trades, ref = {v: [] for v in OPT}, {k: [] for k in rf}
    miss = {v: 0 for v in OPT}
    for d in days:
        kind = "exp" if d.day in exp else ("t1" if d.day in t1 else "far")
        for vid, spec in OPT.items():
            if spec[0] != kind:
                continue
            p = opt_plan(vid, d)
            r = E.simulate(d, p) if p else None
            if r is None:
                miss[vid] += 1
            else:
                trades[vid].append(r)
        for k, (dk, fn) in rf.items():
            if dk == "exp" and kind != "exp":
                continue
            try:
                r = fn(d)
            except (KeyError, IndexError, ValueError, TypeError):
                r = None
            if r is not None:
                ref[k].append(r)
    return [d.day for d in days], trades, ref, miss


# ====================================================================================================== B / C. STOCKS
def _z(x):
    return (x - np.nanmean(x, axis=0)) / np.nanstd(x, axis=0)


def day_parts(A):
    o, c = A["o"], A["c"]
    pc = RS.shift(c)
    with np.errstate(invalid="ignore", divide="ignore"):
        on, idr, cc = o / pc - 1, c / o - 1, c / pc - 1
    for x in (on, idr, cc):
        x[~np.isfinite(x) | (np.abs(x) > 0.20)] = np.nan
    return on, idr, cc


def mean_n(x, n):
    """Mean of the last n columns, NaN with fewer than 80 % observations."""
    ok = np.isfinite(x)
    cs = np.cumsum(np.where(ok, x, 0.0), axis=1)
    cn = np.cumsum(ok, axis=1)
    s, k = cs.copy(), cn.copy()
    s[:, n:] -= cs[:, :-n]
    k[:, n:] -= cn[:, :-n]
    out = np.full_like(x, np.nan)
    good = k >= 0.8 * n
    out[good] = s[good] / k[good]
    out[:, :n - 1] = np.nan
    return out


def tow_score(on, idr):
    with np.errstate(invalid="ignore", divide="ignore"):
        parts = [_z(mean_n(idr, n)) - _z(mean_n(on, n)) for n in (20, 60, 120, 250)]
    return RS.shift(sum(parts) / len(parts))


def ranked(x, syms, ok):
    return sorted((i for i in np.nonzero(np.isfinite(x) & ok)[0]), key=lambda i: (x[i], syms[i]))


def _add(bk, i, j0, p0, j1, p1, side):
    n = len(bk.trades)
    bk.close(i, j0, p0, j1, p1, side=side)
    if len(bk.trades) > n:
        bk.trades[-1]["side"] = side


def run_day_rule(vid, days, syms, A):
    o, c = A["o"], A["c"]
    on, idr, cc = day_parts(A)
    T = len(days)
    night = vid == "TOW_NIGHT"
    bk = RS.Book(days, syms, A, kind="equity_cnc" if night else "equity_mis")
    x = tow_score(on, idr) if vid.startswith("TOW") else RS.shift(cc)
    for j in range(RS.WARM, T - 1 if night else T):
        px = np.isfinite(o[:, j]) & np.isfinite(c[:, j])
        if vid == "OVR2":
            y, g = x[:, j], on[:, j]
            with np.errstate(invalid="ignore"):
                ok = px & (np.abs(y) >= 0.03) & (np.abs(g) >= 0.01) & (np.abs(g) <= 0.08) & (y * g > 0)
            idx = sorted(np.nonzero(ok)[0], key=lambda i: (-abs(y[i] + g[i]), syms[i]))
            for i in idx[:10]:
                _add(bk, i, j, o[i, j], j, c[i, j], -1 if g[i] > 0 else 1)
            continue
        r = ranked(x[:, j], syms, px)
        if len(r) < 20:
            continue
        if night:
            for i in r[:5]:                         # lowest TOW_DAY score = highest negated score
                if np.isfinite(o[i, j + 1]) and np.isfinite(on[i, j + 1]):
                    _add(bk, i, j, c[i, j], j + 1, o[i, j + 1], 1)
            continue
        lo, hi = r[:5], r[-5:]
        longs, shorts = (hi, lo) if vid == "TOW_DAY" else (lo, hi)
        for i in longs:
            _add(bk, i, j, o[i, j], j, c[i, j], 1)
        for i in shorts:
            _add(bk, i, j, o[i, j], j, c[i, j], -1)
    return bk.trades


def rebalances(days, how):
    from datetime import date
    key = (lambda d: d[:7]) if how == "month" else (lambda d: date.fromisoformat(d).isocalendar()[:2])
    return [j for j in range(len(days) - 1) if key(days[j]) != key(days[j + 1])]


def cum(cc, j, n, skip=0):
    w = cc[:, j - n - skip + 1:j - skip + 1]
    out = np.prod(1 + np.nan_to_num(w), axis=1) - 1
    out[np.isfinite(w).mean(axis=1) < 0.8] = np.nan
    return out


def pca_resid(cc, j, k=4, n=252, m=5):
    w = cc[:, j - n + 1:j + 1]
    good = np.isfinite(w).mean(axis=1) >= 0.95
    out = np.full(cc.shape[0], np.nan)
    if good.sum() < 30:
        return out
    x = np.nan_to_num(w[good])
    x = (x - x.mean(axis=1, keepdims=True)) / x.std(axis=1, keepdims=True)
    _w, v = np.linalg.eigh(x @ x.T / n)
    v = v[:, -k:]
    e = x - v @ (v.T @ x)
    out[good] = e[:, -m:].sum(axis=1) / e.std(axis=1)
    return out


def period_score(vid, days, cc, j):
    """Lower = bought."""
    if vid == "STR_W":
        return cum(cc, j, 5)
    if vid == "PCAR_W":
        return pca_resid(cc, j)
    if vid == "SEAS12":
        nxt = int(days[j + 1][5:7])                 # the next session's month (known from the calendar)
        by = {}
        for q in range(1, j + 1):
            if int(days[q][5:7]) == nxt:
                by.setdefault(days[q][:4], []).append(q)
        rows = []
        for qs in by.values():
            r = np.prod(1 + np.nan_to_num(cc[:, qs]), axis=1) - 1
            r[np.isfinite(cc[:, qs]).mean(axis=1) < 0.8] = np.nan
            rows.append(r)
        if len(rows) < 3:
            return np.full(cc.shape[0], np.nan)
        R = np.array(rows)
        n = np.isfinite(R).sum(axis=0)
        return np.where(n >= 3, -np.nansum(R, axis=0) / np.maximum(n, 1), np.nan)
    w = cc[:, j - 251:j + 1]
    full = np.isfinite(w).mean(axis=1) >= 0.8
    if vid == "LOWBETA":
        mk = np.nanmean(w, axis=0)
        ok = np.isfinite(w)
        mm = mk[None, :] * ok
        n = ok.sum(axis=1)
        ww = np.nan_to_num(w)
        cov = (ww * mm).sum(1) / np.maximum(n, 1) - ww.sum(1) * mm.sum(1) / np.maximum(n, 1) ** 2
        return np.where(full, cov / np.var(mk), np.nan)
    if vid == "MOMREVV":
        with np.errstate(invalid="ignore"):
            sd = np.where(full, np.sqrt(np.nanmean(np.nan_to_num(w) ** 2, axis=1)), np.nan)
            mom = cum(cc, j, 126, 21)
            ok = (sd >= np.nanmedian(sd)) & np.isfinite(mom)
            if ok.sum() < 15:
                return np.full(cc.shape[0], np.nan)
            ok &= mom >= np.quantile(mom[ok], 2 / 3)
        return np.where(ok, cum(cc, j, 21), np.nan)
    raise ValueError(vid)


PERIOD = {"STR_W": "week", "PCAR_W": "week", "SEAS12": "month", "LOWBETA": "month", "MOMREVV": "month"}
DAY_RULES = ("TOW_DAY", "TOW_NIGHT", "PDR", "OVR2")


def run_period_rule(vid, days, syms, A):
    o = A["o"]
    cc = day_parts(A)[2]
    rb = [j for j in rebalances(days, PERIOD[vid]) if j >= RS.WARM]
    bk = RS.Book(days, syms, A)
    for a, b in zip(rb, rb[1:]):
        if b + 1 >= len(days):
            break
        x = period_score(vid, days, cc, a)
        ok = np.isfinite(o[:, a + 1]) & np.isfinite(o[:, b + 1])
        for i in ranked(x, syms, ok)[:10]:
            _add(bk, i, a + 1, o[i, a + 1], b + 1, o[i, b + 1], 1)
    return RS.excess(bk.trades, A, vid)


# =================================================================================================== judge / main
def finish(trades, sessions, var_sr, refs):
    RO.N_LAB, RO.N_STUDY = N_LAB, N_STUDY
    res = []
    for v, ts in trades.items():
        r = RO.judge(v, ts, sessions, var_sr)
        r["years_ok"] = B.year_ok(ts)
        fin = r["final"] if isinstance(r["final"], dict) else None
        r["final_ok"] = bool(fin and fin["net"] > 0 and fin["pf"] >= FINAL_PF)
        r["avg_net"] = round(r["net"] / max(1, r["trades"]), 2)
        r["gross"] = round(sum(t["gross"] for t in ts), 2)
        r["pre2023"] = round(sum(t["net"] for t in ts if t["entry_date"] < "2023"), 2)
        rf = refs.get(v, {})
        r["corr"] = {k: R2.corr(ts, rt, sessions) for k, rt in rf.items()}
        cs = list(r["corr"].values())
        r["same_bet"] = bool(cs) and (any(x is None for x in cs) or max(cs) >= CORR_MAX)
        r["add"] = bool(r["screen"] and r["final_ok"] and r["years_ok"] and not r["same_bet"]
                        and (v not in OPT or r["pre2023"] > 0))
        r["proven"] = bool(r["proven"] and r["final_ok"])
        res.append(r)
    return res


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    out = argv[argv.index("--out") + 1]
    miss = None
    if argv[0] == "opt":
        sessions, trades, ref, miss = run_opt(argv[1], argv[2])
        refs = {v: ref for v in trades}
    else:
        days, syms, A, N = RS.load(argv[1])
        sessions = days[RS.WARM:]
        trades = {v: run_day_rule(v, days, syms, A) for v in DAY_RULES}
        gf = B5.run_variant("GF3_8", days, syms, A, N)
        refs = {v: {"GF3_8": gf} for v in DAY_RULES}
        trades.update({v: run_period_rule(v, days, syms, A) for v in PERIOD})
    vs = B._var_sr(trades, sessions)
    res = finish(trades, sessions, vs, refs)
    rep = {"n_trials": N_LAB + N_STUDY, "part": argv[0], "sym": argv[2] if argv[0] == "opt" else "stocks",
           "sessions": len(sessions), "first": sessions[0], "last": sessions[-1], "var_sr": vs, "no_trade": miss,
           "results": res, "add": [r["id"] for r in res if r["add"]]}
    with open(out, "w") as f:
        json.dump({"report": rep, "trades": {r["id"]: trades[r["id"]] for r in res if r["screen"]}}, f, default=str)
    for r in res:
        print(json.dumps({k: r[k] for k in ("id", "trades", "gross", "net", "pf", "disc", "screen", "final", "years_ok",
                                            "pre2023", "same_bet", "add", "dsr", "worst_day", "by_year")}, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
