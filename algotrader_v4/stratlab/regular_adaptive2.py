"""
stratlab/regular_adaptive2.py - second MARKET-ADAPTIVE study: the regime gates most common in public Indian algo
repositories (GitHub survey 14 Dec 2026, rules only, no published result used) applied to the fixed option variants of
stratlab/regular_options.py, and the intraday NOISE-BAND breakout (Zarattini-Aziz-Barbon, "Beat the Market") on the
NIFTY / BANKNIFTY index as a futures trade. Research only: nothing here trades.

Every decision uses only information available before it is taken (previous VIX closes, previous sessions' bars,
earlier trades). PRE-REGISTERED (fixed before any result was computed; do not tune to results), per symbol:

A. gates on every fixed variant v (its trade log from regular_options), "pct" = rank of the value among the previous
   252 values (fewer than 100 earlier values: no trade):
   VHF_<v>   VIX high and falling: previous VIX close pct >= 2/3 AND previous close < the close before it
   VLO_<v>   VIX low: previous VIX close pct <= 1/3
   CPRN_<v>  narrow CPR (trend day expected): previous session's CPR width pct <= 1/3
             (P = (H+L+C)/3, BC = (H+L)/2, TC = 2P - BC, width = |TC - BC| / P, from the index's own 1-minute bars)
   CPRW_<v>  wide CPR (range day expected): width pct >= 2/3
   VT12_<v>  walk-forward VIX regime gate: VIX tercile of the previous close (as WFREG of regular_adaptive); skip the
             session when v's trades of the previous 12 calendar months in the same tercile number >= 20 and their
             net is < 0; before 12 months of history exist: no trade
B. noise-band breakout on the index (a proxy for the near-month future: no basis, futures costs):
   sigma_m  = mean over the previous 14 sessions of |close at minute m / that session's 09:15 open - 1|
   upper_m  = max(open, previous close) x (1 + sigma_m), lower_m = min(open, previous close) x (1 - sigma_m)
   decision minutes from 10:00 every 30 (NB30) or 60 (NB60) minutes up to 15:00, on the close of the bar BEFORE the
   decision minute; filled at the decision minute's bar open +/- 0.01 %: flat -> long above upper / short below
   lower; long -> exit (and reverse if below lower) when close < upper; short likewise; every position exits at the
   15:25 bar open. Sizes: _1L = one lot; _VT = units for a daily risk of Rs 50,000 = Rs 25 lakh x 2 % /
   (spot x the previous 14 sessions' std of daily close-to-close returns), whole lots, at most MAX_UNITS.
   => NB30_1L, NB30_VT, NB60_1L, NB60_VT.

judge: stratlab/regular_options.judge (DISCOVERY 70 % / both halves / PF 1.15 / 150 trades, one FINAL look) with
DSR at N = N_LAB + every variant of regular_options, regular_adaptive and this study (both symbols).

    cd algotrader_v4
    python -m stratlab.regular_adaptive2 <regular_options trades json> <vix json> <data dir> [--out report.json]
"""
from __future__ import annotations

import bisect
import json
import math
import os
import sys
from datetime import date

import numpy as np

import costs
from . import regular_adaptive as A
from . import regular_opt_engine as E
from . import regular_options as R

PCT_N, PCT_MIN = 252, 100
VT_MIN_TRADES = 20
NB_SIGMA_N = 14
NB_SLIP = 0.0001
NB_EXIT = E.mins("15:25")
NB_RISK_RS = 2500000.0 * 0.02
GATES = ("VHF", "VLO", "CPRN", "CPRW", "VT12")
NB_VARIANTS = ("NB30_1L", "NB30_VT", "NB60_1L", "NB60_VT")


def pct_rank(hist: list, x: float):
    if len(hist) < PCT_MIN:
        return None
    s = sorted(hist[-PCT_N:])
    return bisect.bisect_left(s, x) / len(s)


def load_index(data_dir: str, sym: str):
    """-> (days, {day: (open, high, low, close)}, {day: close array by minute (NaN where missing)}, {day: open})"""
    import pandas as pd
    ix = pd.read_parquet(os.path.join(data_dir, "index", f"{sym}.parquet")).drop_duplicates(subset=["timestamp"])
    ix = ix.sort_values("timestamp")
    ts = pd.to_datetime(ix.timestamp)
    m = ((ts.dt.hour * 60 + ts.dt.minute) - (9 * 60 + 15)).to_numpy()
    ix = ix.assign(m=m)
    ix = ix[(ix.m >= 0) & (ix.m < E.NMIN)]
    daily, mins_c, mins_o = {}, {}, {}
    for d, g in ix.groupby("trading_day"):
        d = str(d)[:10]
        c = np.full(E.NMIN, np.nan)
        o = np.full(E.NMIN, np.nan)
        c[g.m.to_numpy()] = g.close.to_numpy()
        o[g.m.to_numpy()] = g.open.to_numpy()
        if np.isnan(o[0]) or np.isnan(c).sum() > 60:
            continue
        daily[d] = (float(o[0]), float(g.high.max()), float(g.low.min()), float(g.close.iloc[-1]))
        mins_c[d], mins_o[d] = c, o
    return sorted(daily), daily, mins_c, mins_o


def gates(trades: dict, sessions: list, vix: dict, days: list, daily: dict) -> dict:
    vdays = sorted(vix)
    vprev, vprev2, vpct = {}, {}, {}
    for s in sessions:
        i = bisect.bisect_left(vdays, s)
        if i >= 2:
            vprev[s], vprev2[s] = vix[vdays[i - 1]], vix[vdays[i - 2]]
            vpct[s] = pct_rank([vix[d] for d in vdays[:i - 1]], vix[vdays[i - 1]])
    width = {}
    for d in days:
        o, h, l, c = daily[d]
        p = (h + l + c) / 3
        bc = (h + l) / 2
        width[d] = abs((2 * p - bc) - bc) / p
    wpct = {}
    for s in sessions:
        i = bisect.bisect_left(days, s)
        if i >= 1:
            wpct[s] = pct_rank([width[d] for d in days[:i - 1]], width[days[i - 1]])
    terc = {}
    for s in sessions:
        p = vpct.get(s)
        if p is not None:
            terc[s] = 0 if p < 1 / 3 else (2 if p >= 2 / 3 else 1)
    out = {}
    first = sessions[0]
    for v in R.VARIANTS:
        tl = sorted(trades.get(v, []), key=lambda t: t["entry_date"])
        g = {k: [] for k in GATES}
        for t in tl:
            s = t["entry_date"]
            p, w = vpct.get(s), wpct.get(s)
            if p is not None and p >= 2 / 3 and vprev[s] < vprev2[s]:
                g["VHF"].append(t)
            if p is not None and p <= 1 / 3:
                g["VLO"].append(t)
            if w is not None and w <= 1 / 3:
                g["CPRN"].append(t)
            if w is not None and w >= 2 / 3:
                g["CPRW"].append(t)
            lo = A.months_back(s, 12)
            if lo >= first and s in terc:
                same = [x["net"] for x in tl if lo <= x["entry_date"] < s and terc.get(x["entry_date"]) == terc[s]]
                if not (len(same) >= VT_MIN_TRADES and sum(same) < 0):
                    g["VT12"].append(t)
        for k in GATES:
            out[f"{k}_{v}"] = g[k]
    return out


def noise_band(sym: str, days: list, daily: dict, mc: dict, mo: dict) -> dict:
    out = {v: [] for v in NB_VARIANTS}
    dec = {30: [E.mins("10:00") + 30 * k for k in range(11)], 60: [E.mins("10:00") + 60 * k for k in range(6)]}
    for i in range(NB_SIGMA_N + 1, len(days)):
        d = days[i]
        prev = days[i - NB_SIGMA_N:i]
        mv = np.nanmean(np.vstack([np.abs(mc[x] / daily[x][0] - 1) for x in prev]), axis=0)
        closes = [daily[x][3] for x in days[i - NB_SIGMA_N - 1:i]]
        rets = np.diff(np.log(closes))
        sd = float(np.std(rets, ddof=1))
        o, pc = daily[d][0], daily[days[i - 1]][3]
        up_base, lo_base = max(o, pc), min(o, pc)
        lot = E.lot_size(sym, date.fromisoformat(d))
        for freq in (30, 60):
            trades = []
            pos, ent = 0, None
            for m in dec[freq] + [NB_EXIT]:
                px = mo[d][m]
                if np.isnan(px):
                    continue
                if m == NB_EXIT:
                    if pos:
                        trades.append((ent, (m, px), pos))
                    break
                c = mc[d][m - 1]
                if np.isnan(c) or np.isnan(mv[m - 1]):
                    continue
                up, lo = up_base * (1 + mv[m - 1]), lo_base * (1 - mv[m - 1])
                want = pos
                if pos == 0:
                    want = 1 if c > up else (-1 if c < lo else 0)
                elif pos == 1 and c < up:
                    want = -1 if c < lo else 0
                elif pos == -1 and c > lo:
                    want = 1 if c > up else 0
                if want != pos:
                    if pos:
                        trades.append((ent, (m, px), pos))
                    pos, ent = want, ((m, px) if want else None)
            for size in ("1L", "VT"):
                if size == "1L":
                    u = lot
                else:
                    u = int(NB_RISK_RS / (o * sd) // lot) * lot if sd > 0 else 0
                    u = min(u, E.MAX_UNITS[sym] // lot * lot)
                if u <= 0:
                    continue
                for (em, ep), (xm, xp), side in trades:
                    ef = ep * (1 + side * NB_SLIP)
                    xf = xp * (1 - side * NB_SLIP)
                    gross = side * (xf - ef) * u
                    buy, sell = (ef, xf) if side == 1 else (xf, ef)
                    cost = costs.round_trip_cost(buy * u, sell * u, "future")
                    out[f"NB{freq}_{size}"].append({"symbol": sym, "entry_date": d, "exit_date": d,
                                                    "net": round(gross - cost, 2), "gross": round(gross, 2),
                                                    "cost": round(cost, 2), "qty": u, "side": side,
                                                    "entry_m": em, "exit_m": xm})
    return out


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    out_path = None
    if "--out" in argv:
        i = argv.index("--out")
        out_path = argv[i + 1]
        del argv[i:i + 2]
    tr_path, vix_path, data_dir = argv[:3]
    trades_all = json.load(open(tr_path))["trades"]
    vix = A.load_vix(vix_path)
    n_prev = 2 * len(R.VARIANTS) + 2 * (3 + 2 * len(R.VARIANTS))
    R.N_STUDY = n_prev + 2 * (len(GATES) * len(R.VARIANTS) + len(NB_VARIANTS))
    rep = {"n_trials": R.N_LAB + R.N_STUDY, "symbols": {}}
    keep = {}
    for sym, tr in trades_all.items():
        sessions = sorted({x["entry_date"] for t in tr.values() for x in t})
        days, daily, mc, mo = load_index(data_dir, sym)
        ad = gates(tr, sessions, vix, days, daily)
        ad.update(noise_band(sym, days, daily, mc, mo))
        srs = []
        for v, ts in ad.items():
            xs, mu, sd = R._daily_sr(ts, sessions)
            srs.append(mu / sd if sd else 0.0)
        m = sum(srs) / len(srs)
        var_sr = max(sum((x - m) ** 2 for x in srs) / (len(srs) - 1), 1e-6)
        res = [R.judge(v, ts, sessions, var_sr) for v, ts in ad.items()]
        rep["symbols"][sym] = {"sessions": len(sessions), "results": res,
                               "proven": [r["id"] for r in res if r["proven"]]}
        keep[sym] = ad
    print(json.dumps(rep, indent=1, default=str))
    if out_path:
        with open(out_path, "w") as f:
            json.dump({"report": rep, "trades": keep}, f, default=str)
    return 0


if __name__ == "__main__":
    sys.exit(main())
