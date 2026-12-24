"""
stratlab/regular_batch9.py - regular batch 9 (owner's request 24 Dec 2026: "Find more regular strategies"): NIFTY option
selling HELD OVERNIGHT OR FOR SEVERAL DAYS, on REAL 1-minute option prices. Research only: nothing here trades.

WHY: every earlier regular option study (regular_options, _options2, batch 2 / 3 / 4 / 6) closes the same day. Multi-day
structures were tested only on MODELLED prices (options_vrp, options_r3), which overstate the credit of far strikes
(STRANGLE_REALPRICE.md).

DATA    regular_opt_engine's: NIFTY index and front-expiry option 1-minute bars (Hugging Face, not committed), India VIX
        daily closes (Yahoo). A session needs >= 300 index bars. A cycle = the sessions up to and including one expiry;
        "Kn" = the session n sessions before the expiry session. A cycle whose expiry session is missing is skipped.
PRE-REGISTERED (fixed in this file and committed before any result was computed; do not tune to results).
  s = index close of the bar before the entry minute; sd = s x VIX/100 x sqrt(calendar days to expiry / 365), VIX = the last
  close before the entry day. Short strikes: first strike at or beyond s +- z x sd; wings the same with their own z.
  A. overnight: sold 15:15, bought back 09:20 the next session (same expiry), no stop
     ON_STR_T1 / ON_STG_T1    ATM straddle / 1 sd strangle, only the night before expiry
     ON_STR_ALL / ON_STG_ALL  the same on every night inside the cycle
     ON_STR_WKD               ATM straddle, only when the next session is >= 3 calendar days later
  B. IC_K1 .. IC_K4       iron condor (short 1 sd, long 1.5 sd), entry 10:20, held to 15:15 on expiry, no stop
  C. ICT_K1 .. ICT_K4     the same, closed at a profit of 50 % of the credit
  D. NK_K1 .. NK_K4       naked 1 sd strangle, entry 10:20, held to 15:15 on expiry, closed at a loss of 100 % of the credit
  E. CSTR_K2 / CSTR_K4    credit spread with the trend (previous close vs its 20-session mean: above = sell puts, below = sell
                          calls), short 0.5 sd, long 1 sd, 10:20, to 15:15 on expiry
  F. IFLY_K1 / IFLY_K2    iron fly (short ATM, long 1.5 sd), 10:20, to 15:15 on expiry
  => N_STUDY = 21.
FILLS   every leg must have a bar at the entry minute, else no trade; bar open +- max(Rs 0.05, 1 %); stops / targets are
        checked on 1-minute CLOSES (all legs, last known price) and filled at the next bar's open; costs per leg "option"; the
        sizes are the engine's (Rs 5 L margin naked, Rs 1 L of maximum loss defined risk, at most 1,800 units a leg).
JUDGE   regular_options.judge: DISCOVERY = first 70 % of the sessions, net > 0 in both halves, PF >= 1.15, >= 150 trades; one
        FINAL look for screen passers. DSR at N = 350,793 (batch 8's N) + 21.
ADD     screen; FINAL net > 0 and PF >= 1.10; half the years positive; in FINAL also net > 0 with the haircut doubled and net
        > 0 without its 3 best trades; and correlation of net per expiry cycle < 0.70 with each reference: R_NAKED (1 sd naked
        strangle, 10:20 on the cycle's first session, to expiry: the vrp_naked / vrp_winged / opt_ic2510 bet), R_FRI (1 sd
        strangle + 400-point wings, 15:00 on the last session of the week, to expiry: opt_wcfri's bet), R_EXP (09:20 expiry-day
        straddle, 50 % leg stops: the expiry agents' bet). Of passers correlated >= 0.70 with EACH OTHER only the one with the
        highest FINAL PF is an add.
KNOWN LIMITS: about 260 cycles; the last-traded price can be stale in far strikes; the references use this file's strike rule,
not the agents' exact deltas; margin is the lab's 12 % estimate; one market era (2021-05 to 2026-07).

    cd algotrader_v4
    python -m stratlab.regular_batch9 <hf data dir> <vix yahoo.json> [--out report.json] [--jobs 3]
"""
from __future__ import annotations

import bisect
import json
import math
import multiprocessing as mp
import os
import sys
from datetime import date

import numpy as np

import costs
from . import regular_adaptive as A
from . import regular_batch2 as B2
from . import regular_opt_engine as E
from . import regular_options as RO

N_LAB = 350793
NM, STEP = E.NMIN, 50
M = E.mins
FINAL_PF, CORR_MAX = 1.10, 0.70
IN, ON_IN, ON_OUT, OUT = M("10:20"), M("15:15"), M("09:20"), M("15:15")

VARIANTS = {"ON_STR_T1": ("night", "t1", 0.0), "ON_STG_T1": ("night", "t1", 1.0), "ON_STR_ALL": ("night", "all", 0.0),
            "ON_STG_ALL": ("night", "all", 1.0), "ON_STR_WKD": ("night", "wkd", 0.0),
            **{f"IC_K{k}": ("hold", k, "ic", None, None) for k in (1, 2, 3, 4)},
            **{f"ICT_K{k}": ("hold", k, "ic", None, 0.5) for k in (1, 2, 3, 4)},
            **{f"NK_K{k}": ("hold", k, "naked", 1.0, None) for k in (1, 2, 3, 4)},
            **{f"CSTR_K{k}": ("hold", k, "trend", None, None) for k in (2, 4)},
            **{f"IFLY_K{k}": ("hold", k, "fly", None, None) for k in (1, 2)}}
N_STUDY = len(VARIANTS)
REFS = ("R_NAKED", "R_FRI", "R_EXP")


def up(x):
    return int(math.ceil(x / STEP - 1e-9) * STEP)


def down(x):
    return int(math.floor(x / STEP + 1e-9) * STEP)


def legs_of(kind, s, sd, trend=0):
    """[(strike, type, side)]; kind: a strangle's z (float), "ic", "naked", "fly", "trend", "fri"."""
    k0 = int(round(s / STEP) * STEP)
    if kind == 0.0:
        return [(k0, "CE", -1), (k0, "PE", -1)]
    if kind in (1.0, "naked"):
        return [(up(s + sd), "CE", -1), (down(s - sd), "PE", -1)]
    if kind == "fri":
        c, p = up(s + sd), down(s - sd)
        return [(c, "CE", -1), (p, "PE", -1), (c + 400, "CE", 1), (p - 400, "PE", 1)]
    if kind in ("ic", "fly"):
        c, p = (up(s + sd), down(s - sd)) if kind == "ic" else (k0, k0)
        return [(c, "CE", -1), (p, "PE", -1), (max(up(s + 1.5 * sd), c + STEP), "CE", 1),
                (min(down(s - 1.5 * sd), p - STEP), "PE", 1)]
    if kind == "trend":
        if trend > 0:
            p = down(s - 0.5 * sd)
            return [(p, "PE", -1), (min(down(s - sd), p - STEP), "PE", 1)]
        if trend < 0:
            c = up(s + 0.5 * sd)
            return [(c, "CE", -1), (max(up(s + sd), c + STEP), "CE", 1)]
    return []


def size(legs, px, s, d):
    """The engine's sizing: maximum loss Rs 1 L with wings, else Rs 5 L of margin."""
    lot = E.lot_size("NIFTY", d)
    if any(sd > 0 for _k, _t, sd in legs):
        credit = -sum(sd * p for (_k, _t, sd), p in zip(legs, px))
        width = max(abs(next(k2 for k2, t2, s2 in legs if t2 == t and s2 > 0) - k) for k, t, sd in legs if sd < 0)
        lots = int(E.DEFINED_RISK_RS // max((width - credit) * lot, 1e-9))
    else:
        lots = int(E.SELL_MARGIN_RS // (len(legs) * E.NAKED_MARGIN_PCT * s * lot))
    return min(max(1, lots) * lot, (E.MAX_UNITS["NIFTY"] // lot) * lot)


def walk(o, c, side, i0, i1, stop=None, target=None, leg_stop=None, h=None):
    """o, c: (legs x T) open / close on the cycle's minute axis. -> (entry prices, exit prices, exit index) before haircuts,
    None without an entry bar. Stops / targets on closes, filled at the next bar's open (missing: the last known close)."""
    n = len(side)
    ent = o[:, i0]
    if not np.isfinite(ent).all():
        return None
    cl = c[:, i0:i1].copy()
    cl[:, 0] = np.where(np.isfinite(cl[:, 0]), cl[:, 0], ent)
    ix = np.where(np.isfinite(cl), np.arange(cl.shape[1]), 0)
    np.maximum.accumulate(ix, axis=1, out=ix)
    last = np.take_along_axis(cl, ix, axis=1)
    out = np.full(n, np.nan)
    x = i1
    if leg_stop is not None:                                      # R_EXP only: per-leg stops on highs, independent legs
        for j in range(n):
            lv = ent[j] * (1 + leg_stop)
            hit = np.flatnonzero(h[j, i0:i1] >= lv)
            if len(hit):
                b = o[j, i0 + hit[0]]
                out[j] = max(lv, b) if np.isfinite(b) else lv
    elif stop is not None or target is not None:
        credit = -float(np.dot(side, ent))
        pnl = side @ (last - ent[:, None])
        bad = np.zeros(cl.shape[1], bool)
        if stop is not None:
            bad |= pnl <= -stop * credit
        if target is not None:
            bad |= pnl >= target * credit
        w = np.flatnonzero(bad)
        if len(w):
            x = min(i1, i0 + int(w[0]) + 1)
    for j in range(n):
        if not np.isfinite(out[j]):
            out[j] = o[j, x] if np.isfinite(o[j, x]) else last[j, x - i0 - 1]
    return ent, out, x


def cycle(args):
    """Every trade of one expiry cycle: {variant or reference: [trade]}."""
    data_dir, expiry, days, spot_c, spot_o, vix, sma_side, week_last = args
    import pandas as pd
    res = {v: [] for v in (*VARIANTS, *REFS)}
    f = pd.read_parquet(os.path.join(data_dir, "options", "NIFTY", expiry + ".parquet"),
                        columns=["timestamp", "open", "high", "close", "trading_day", "strike", "option_type"])
    f = f[f.trading_day.isin(days)].drop_duplicates(subset=["timestamp", "strike", "option_type"])
    m = E.minute_of(f.timestamp)
    di = f.trading_day.map({d: i for i, d in enumerate(days)}).to_numpy()
    ok = (m >= 0) & (m < NM)
    f, pos = f[ok], (di * NM + m)[ok]
    T = NM * len(days)
    grp = f.groupby(["strike", "option_type"]).indices
    op, hi, cl = (f[k].to_numpy(float) for k in ("open", "high", "close"))
    cache = {}

    def leg(k, t):
        if (k, t) not in cache:
            i = grp.get((k, t))
            if i is None:
                cache[k, t] = None
            else:
                a = np.full((3, T), np.nan)
                a[0, pos[i]], a[1, pos[i]], a[2, pos[i]] = op[i], hi[i], cl[i]
                cache[k, t] = a
        return cache[k, t]

    def trade(vid, a, b, m0, m1, kind, stop=None, target=None, leg_stop=None):
        s = spot_c[a][m0 - 1]
        v = vix[a]
        if not np.isfinite(s) or v is None:
            return
        d0 = date.fromisoformat(days[a])
        sd = s * v / 100 * math.sqrt(max((date.fromisoformat(expiry) - d0).days, 0) / 365)
        legs = legs_of(kind, s, sd, sma_side[a])
        arr = [leg(k, t) for k, t, _s in legs]
        if not legs or any(x is None for x in arr):
            return
        side = np.array([x[2] for x in legs], float)
        o, h, c = (np.stack([x[i] for x in arr]) for i in range(3))
        w = walk(o, c, side, a * NM + m0, b * NM + m1, stop, target, leg_stop, h)
        if w is None or -float(np.dot(side, w[0])) <= 0:
            return
        ent, out, x = w
        q = size(legs, ent, s, d0)
        t = {"entry_date": days[a], "exit_date": days[x // NM], "expiry": expiry, "qty": q, "legs": legs,
             "credit": round(-float(np.dot(side, ent)), 2)}
        for name, mult in (("", 1), ("_2x", 2)):
            gross = cost = 0.0
            for sg, p0, p1 in zip(side, ent, out):
                e, z = p0 + sg * mult * E.haircut(p0), p1 - sg * mult * E.haircut(p1)
                e, z = max(e, 0.0), max(z, 0.0)
                buy, sell = (e, z) if sg > 0 else (z, e)
                gross += (sell - buy) * q
                cost += costs.round_trip_cost(buy * q, sell * q, "option")
            t["net" + name] = round(gross - cost, 2)
            if mult == 1:
                t["gross"], t["cost"] = round(gross, 2), round(cost, 2)
        res[vid].append(t)

    L = len(days) - 1
    for vid, spec in VARIANTS.items():
        if spec[0] == "night":
            for a in range(L):
                gap = (date.fromisoformat(days[a + 1]) - date.fromisoformat(days[a])).days
                if (spec[1] == "t1" and a != L - 1) or (spec[1] == "wkd" and gap < 3):
                    continue
                trade(vid, a, a + 1, ON_IN, ON_OUT, spec[2])
        elif L - spec[1] >= 0:
            trade(vid, L - spec[1], L, IN, OUT, spec[2], spec[3], spec[4])
    if L >= 1:
        trade("R_NAKED", 0, L, IN, OUT, "naked")
    wl = [a for a in range(L) if week_last[a]]
    if wl:
        trade("R_FRI", wl[-1], L, M("15:00"), OUT, "fri")
    trade("R_EXP", L, L, ON_OUT, OUT, 0.0, leg_stop=0.5)
    return res


def jobs_of(data_dir, vix_path):
    import pandas as pd
    ix = pd.read_parquet(os.path.join(data_dir, "index", "NIFTY.parquet")).drop_duplicates(subset=["timestamp"])
    ix["m"] = E.minute_of(ix.timestamp)
    spot = {d: E._arrays(g) for d, g in ix.groupby("trading_day")}
    sess = sorted(d for d, a in spot.items() if np.isfinite(a["c"]).sum() >= 300)
    close = [float(spot[d]["c"][np.isfinite(spot[d]["c"])][-1]) for d in sess]
    vx = A.load_vix(vix_path)
    vd = sorted(vx)
    at = {d: i for i, d in enumerate(sess)}
    exps = sorted(f[:-8] for f in os.listdir(os.path.join(data_dir, "options", "NIFTY")) if f.endswith(".parquet"))
    wk = [date.fromisoformat(d).isocalendar()[:2] for d in sess]
    out, prev = [], ""
    for e in exps:
        days = [d for d in sess if prev < d <= e]
        prev = e
        if not days or days[-1] != e:
            continue
        v, tr, last = [], [], []
        for d in days:
            i, j = at[d], bisect.bisect_left(vd, d)
            v.append(vx[vd[j - 1]] if j else None)
            tr.append(0 if i < 20 else (1 if close[i - 1] > sum(close[i - 20:i]) / 20 else -1))
            last.append(i + 1 < len(sess) and wk[i + 1] != wk[i])
        out.append((data_dir, e, days, [spot[d]["c"] for d in days], [spot[d]["o"] for d in days], v, tr, last))
    return sess, out


def cyc_net(ts):
    d = {}
    for t in ts:
        d[t["expiry"]] = d.get(t["expiry"], 0.0) + t["net"]
    return d


def corr(a, b, cycles):
    x, y = cyc_net(a), cyc_net(b)
    x, y = (np.array([z.get(c, 0.0) for c in cycles]) for z in (x, y))
    return None if x.std() == 0 or y.std() == 0 else round(float(np.corrcoef(x, y)[0, 1]), 3)


def evaluate(sess, cycles, tr):
    RO.N_LAB, RO.N_STUDY = N_LAB, N_STUDY
    cut = sess[int(len(sess) * RO.P.DISCOVERY_FRAC)]
    vs = B2._var_sr({v: tr[v] for v in VARIANTS}, sess)
    res = []
    for v in VARIANTS:
        ts = tr[v]
        r = RO.judge(v, ts, sess, vs)
        r["years_ok"], r["gross"] = B2.year_ok(ts), round(sum(t["gross"] for t in ts), 2)
        r["corr"] = {k: corr(ts, tr[k], cycles) for k in REFS}
        r["passes"] = False
        if r["screen"]:
            fin = [t for t in ts if t["entry_date"] >= cut]
            r["final_2x"] = round(sum(t["net_2x"] for t in fin), 2)
            r["final_no_best3"] = round(sum(sorted(t["net"] for t in fin)[:-3]), 2)
            r["passes"] = bool(r["final"]["net"] > 0 and r["final"]["pf"] >= FINAL_PF and r["years_ok"]
                               and r["final_2x"] > 0 and r["final_no_best3"] > 0)
        cs = list(r["corr"].values())
        r["same_bet"] = any(x is None for x in cs) or max(cs) >= CORR_MAX
        res.append(r)
    add = []
    for r in sorted((r for r in res if r["passes"] and not r["same_bet"]), key=lambda r: -r["final"]["pf"]):
        if all((corr(tr[r["id"]], tr[k], cycles) or 0) < CORR_MAX for k in add):
            add.append(r["id"])
    return {"n_trials": N_LAB + N_STUDY, "sessions": len(sess), "first": sess[0], "last": sess[-1], "cycles": len(cycles),
            "final_from": cut, "results": res, "add": add,
            "same_bet_passers": [r["id"] for r in res if r["passes"] and r["same_bet"]],
            "refs": {k: {"trades": len(tr[k]), "net": round(sum(t["net"] for t in tr[k])), "pf": round(E.pf(tr[k]), 3)}
                     for k in REFS if tr[k]}}


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    opt = {}
    for k in ("--out", "--jobs"):
        if k in argv:
            i = argv.index(k)
            opt[k] = argv[i + 1]
            del argv[i:i + 2]
    sess, jobs = jobs_of(argv[0], argv[1])
    tr = {v: [] for v in (*VARIANTS, *REFS)}
    with mp.Pool(int(opt.get("--jobs", 3))) as pool:
        for r in pool.imap(cycle, jobs, chunksize=4):
            for v, ts in r.items():
                tr[v].extend(ts)
    rep = evaluate(sess, [j[1] for j in jobs], tr)
    print(json.dumps(rep, indent=1, default=str))
    if "--out" in opt:
        with open(opt["--out"], "w") as f:
            json.dump({"report": rep, "trades": tr}, f, default=str)
    return 0


if __name__ == "__main__":
    sys.exit(main())
