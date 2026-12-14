"""
stratlab/regular_options.py - the "regular" NIFTY / BANKNIFTY intraday OPTION strategies found in public Indian
GitHub repositories (survey 14 Dec 2026), tested on REAL 1-minute option prices with stratlab/regular_opt_engine.py.
Research only: nothing here trades, and no agent reads it.

PRE-REGISTERED (fixed in this file before any result was computed; do not tune to results). Parameters are the ones
the repositories use; where they disagree, the most common value (or the 2-3 common values, each a variant).

Symbols NIFTY (weekly expiries) and BANKNIFTY (monthly expiries only in the data: its sessions are the last ~8 of
each month). Days: "all" (every session with front-expiry data) and "exp" (expiry day only), for every strategy
except the two expiry-only ones. Times are IST bar starts. ATM = the index close of the bar before the entry minute,
rounded to the strike step (50 / 100). Premium targets: BANKNIFTY Rs 50, NIFTY Rs 25 (BANKNIFTY's Rs 50 scaled by
the indices' ratio, ~0.45). Sizing: selling Rs 5 L margin, buying Rs 1 L premium, defined risk Rs 1 L max loss.

  STR_<t>_SL<s>     ATM short straddle at t in {09:20, 10:00, 11:00, 12:20}, per-leg stop s in {25, 30, 50} %,
                    exit 15:15                                                                   (12 variants)
  STRCOST_SL<s>     09:20 straddle, per-leg stop s in {25, 50} %, after the first stop the other leg's stop moves to
                    its entry price ("SL to cost"), exit 15:15                                   (2)
  STRDOW            09:20 straddle, per-leg stop by weekday Mon..Fri 20/30/40/40/20 %, exit 15:15 (1)
  STRTRAIL          11:00 straddle, 30 % stop trailing 1:1 with each leg's lowest close, exit 14:30 (1)
  STRRE1230         09:20 straddle 25 %; if BOTH legs are stopped before 12:30, a fresh ATM straddle at 12:30,
                    25 %; exit 15:06                                                             (1)
  STRRE2            09:30 straddle 30 %; each time both legs are stopped, a fresh ATM straddle at the next minute,
                    at most 2 re-entries, no entry after 14:30; exit 15:15                       (1)
  STRANGLE_PREM     09:20 sell the CE and the PE (OTM) whose 09:19 close is nearest the premium target, per-leg
                    stop 50 %, exit 15:20                                                        (1)
  STRCOMBTRAIL      09:20 straddle, no leg stop; close all when the summed premium >= 1.30 x its lowest close
                    since entry, exit 15:15                                                      (1)
  ROLLING           09:45 ATM straddle, no leg stop; re-centre (close and sell a new ATM straddle at the next
                    minute) when the index closes 0.5 % from the strike, at most 5 rolls, exit 15:15 (1)
  IRONFLY           09:30 ATM straddle + long wings at ATM +- the straddle premium (rounded out to a strike),
                    close at 35 % of the credit, exit 15:15, defined-risk sizing                 (1)
  ORB_BUY           range = 09:15-09:29 index high / low (needs >= 20 NIFTY / 50 BANKNIFTY points); the first 5-min
                    bar (09:30-09:34, ...) closing beyond it, up to the bar ending 11:59, buys the ATM CE (up) / PE
                    (down) at the next minute's open; exit when an index close is back at the range's other end or
                    reaches the breakout level +- 1.5 x the range; exit 15:15                    (1)
  PDHL              09:20: index inside yesterday's range -> ATM straddle; above yesterday's high AND today's open ->
                    sell the ATM PE only; below yesterday's low AND today's open -> the ATM CE only; 30 % per-leg
                    stop, exit 15:15                                                             (1)
  ST_SELL           5-min Supertrend(10, 3) on the index (yesterday's and today's 5-min bars up to 09:19): at 09:20
                    sell the PE (uptrend) / CE (downtrend) at the strike nearest the Supertrend line (OTM side only),
                    stop 50 %, exit 14:50                                                        (1)
  EXP_LATE_LONG     expiry day only: 14:50 buy the OTM CE and OTM PE priced nearest Rs 12.5 within Rs 5-20, stop
                    50 % per leg, exit 15:25                                                     (1)
  RATIO13           expiry day only: 09:20 buy 1 ATM CE + 1 ATM PE, sell 3 x the OTM CE / PE whose premium is
                    nearest a third of the ATM leg's; no stop; exit 15:10                        (1)
  => 25 strategies x {all, exp} + 2 expiry-only = 52 variants per symbol, 104 in all.

  judge   lab protocol (stratlab/protocol.py): DISCOVERY = the first 70 % of the symbol's sessions, net > 0 in both
          halves, PF >= 1.15, >= 150 trades; FINAL (last 30 %) only for screen passers: net > 0, PF >= 1.05. PROVEN
          only with DSR >= 0.95 on daily P&L at N = N_LAB + 104 (N_LAB >= every trial the lab and the builder have
          run, 110,000). The DSR at N = 104 (this study alone) is reported for information only.

    cd algotrader_v4
    python -m stratlab.regular_options <data dir> [--sym NIFTY|BANKNIFTY] [--out report.json]
"""
from __future__ import annotations

import json
import math
import sys

import numpy as np

from . import protocol as P
from . import regular_opt_engine as E
from . import trials as TR

N_LAB = 110000
DSR_MIN = 0.95
PREM_TARGET = {"NIFTY": 25.0, "BANKNIFTY": 50.0}
ORB_MIN = {"NIFTY": 20.0, "BANKNIFTY": 50.0}
DOW_SL = {0: 0.20, 1: 0.30, 2: 0.40, 3: 0.40, 4: 0.20}
M = E.mins


def straddle(day, t, sl, trail=False):
    k = E.atm(day, t)
    return [E.Leg(k, "CE", -1, stop=sl, trail_1to1=trail), E.Leg(k, "PE", -1, stop=sl, trail_1to1=trail)]


def _run(day, plan):
    return E.simulate(day, plan)


def _merge(parts):
    """Several sequential trades of one strategy on one day -> one trade row (net summed)."""
    parts = [p for p in parts if p]
    if not parts:
        return None
    out = dict(parts[0])
    for k in ("net", "gross", "cost"):
        out[k] = round(sum(p[k] for p in parts), 2)
    out["n_sub"] = len(parts)
    out["reason"] = "+".join(p["reason"] for p in parts)
    return out


# ------------------------------------------------------------------------------------------------- strategies
def s_str(t, sl):
    return lambda d: _run(d, E.Plan(M(t), M("15:15"), straddle(d, M(t), sl)))


def s_strcost(sl):
    return lambda d: _run(d, E.Plan(M("09:20"), M("15:15"), straddle(d, M("09:20"), sl), sl_to_cost=True))


def s_strdow(d):
    sl = DOW_SL.get(d.weekday)
    return None if sl is None else _run(d, E.Plan(M("09:20"), M("15:15"), straddle(d, M("09:20"), sl)))


def s_strtrail(d):
    return _run(d, E.Plan(M("11:00"), M("14:30"), straddle(d, M("11:00"), 0.30, trail=True)))


def s_strre1230(d):
    a = _run(d, E.Plan(M("09:20"), M("15:06"), straddle(d, M("09:20"), 0.25)))
    if a is None:
        return None
    parts = [a]
    if a["reason"] == "leg_stop" and a["exit_m"] < M("12:30"):
        parts.append(_run(d, E.Plan(M("12:30"), M("15:06"), straddle(d, M("12:30"), 0.25))))
    return _merge(parts)


def s_strre2(d):
    t, parts = M("09:30"), []
    for _ in range(3):
        r = _run(d, E.Plan(t, M("15:15"), straddle(d, t, 0.30)))
        if r is None:
            break
        parts.append(r)
        if r["reason"] != "leg_stop" or r["exit_m"] >= M("15:15"):
            break
        t = r["exit_m"] + 1
        if t > M("14:30"):
            break
    return _merge(parts)


def s_strangle_prem(d):
    t = M("09:20")
    k0 = E.atm(d, t)
    ce = E.by_premium(d, "CE", t, PREM_TARGET[d.sym], side_k=k0 + E.STEP[d.sym])
    pe = E.by_premium(d, "PE", t, PREM_TARGET[d.sym], side_k=k0 - E.STEP[d.sym])
    if ce is None or pe is None:
        return None
    return _run(d, E.Plan(t, M("15:20"), [E.Leg(ce, "CE", -1, stop=0.5), E.Leg(pe, "PE", -1, stop=0.5)]))


def s_strcombtrail(d):
    return _run(d, E.Plan(M("09:20"), M("15:15"), straddle(d, M("09:20"), None), prem_trail=0.30))


def s_rolling(d):
    t, parts = M("09:45"), []
    for _ in range(6):                                    # the first straddle + at most 5 rolls
        k = E.atm(d, t)
        r = _run(d, E.Plan(t, M("15:15"), straddle(d, t, None), spot_band=(k, 0.005)))
        if r is None:
            break
        parts.append(r)
        if r["reason"] != "roll":
            break
        t = r["exit_m"] + 1
        if t >= M("15:15"):
            break
    return _merge(parts)


def s_ironfly(d):
    t = M("09:30")
    k = E.atm(d, t)
    ce, pe = d.leg(k, "CE"), d.leg(k, "PE")
    if ce is None or pe is None or np.isnan(ce["c"][t - 1]) or np.isnan(pe["c"][t - 1]):
        return None
    st = E.STEP[d.sym]
    w = math.ceil((ce["c"][t - 1] + pe["c"][t - 1]) / st) * st
    legs = [E.Leg(k, "CE", -1), E.Leg(k, "PE", -1), E.Leg(k + w, "CE", 1), E.Leg(k - w, "PE", 1)]
    return _run(d, E.Plan(t, M("15:15"), legs, sizing="defined", comb_target=0.35))


def s_orb_buy(d):
    hi, lo = np.nanmax(d.spot["h"][:15]), np.nanmin(d.spot["l"][:15])
    if not (hi == hi and lo == lo) or hi - lo < ORB_MIN[d.sym]:
        return None
    rng = hi - lo
    for end in range(19, M("12:00"), 5):                # 5-min bars 09:30-09:34 (minute 15..19), ...
        c = d.spot["c"][end]
        if not c == c:
            continue
        side = 1 if c > hi else (-1 if c < lo else 0)
        if not side:
            continue
        t = end + 1
        k = E.atm(d, t)
        typ = "CE" if side > 0 else "PE"
        lvl = hi if side > 0 else lo
        stop = lo if side > 0 else hi
        return _run(d, E.Plan(t, M("15:15"), [E.Leg(k, typ, 1)], sizing="buy", spot_dir=side,
                              spot_levels=(stop, lvl + side * 1.5 * rng)))
    return None


def s_pdhl(d):
    if not d.hist:
        return None
    t = M("09:20")
    _, _o, ph, pl, _c = d.hist[-1]
    s = E.spot_at(d, t)
    op = d.spot["o"][0]
    k = E.atm(d, t)
    if pl <= s <= ph:
        legs = straddle(d, t, 0.30)
    elif s > ph and s > op:
        legs = [E.Leg(k, "PE", -1, stop=0.30)]
    elif s < pl and s < op:
        legs = [E.Leg(k, "CE", -1, stop=0.30)]
    else:
        return None
    return _run(d, E.Plan(t, M("15:15"), legs))


def supertrend(h, l, c, n=10, mult=3.0):
    """Supertrend direction (+1 / -1) and line per bar; Wilder ATR; NaN until n bars."""
    tr = np.maximum(h - l, np.maximum(abs(h - np.roll(c, 1)), abs(l - np.roll(c, 1))))
    tr[0] = h[0] - l[0]
    atr = np.full(len(c), np.nan)
    if len(c) < n:
        return None, None
    atr[n - 1] = tr[:n].mean()
    for i in range(n, len(c)):
        atr[i] = (atr[i - 1] * (n - 1) + tr[i]) / n
    mid = (h + l) / 2
    ub, lb = mid + mult * atr, mid - mult * atr
    fub, flb = ub.copy(), lb.copy()
    d = np.ones(len(c))
    line = np.full(len(c), np.nan)
    for i in range(n, len(c)):
        fub[i] = ub[i] if ub[i] < fub[i - 1] or c[i - 1] > fub[i - 1] else fub[i - 1]
        flb[i] = lb[i] if lb[i] > flb[i - 1] or c[i - 1] < flb[i - 1] else flb[i - 1]
        d[i] = 1 if c[i] > fub[i - 1] else (-1 if c[i] < flb[i - 1] else d[i - 1])
        line[i] = flb[i] if d[i] > 0 else fub[i]
    return d, line


def five_min(spot, upto=None):
    """5-minute bars (h, l, c) from 1-minute arrays, complete bars only, up to minute index `upto` (exclusive)."""
    end = E.NMIN if upto is None else upto
    hs, ls, cs = [], [], []
    for s in range(0, end - 4, 5):
        h, l, c = spot["h"][s:s + 5], spot["l"][s:s + 5], spot["c"][s:s + 5]
        if np.isnan(c).all():
            continue
        hs.append(np.nanmax(h))
        ls.append(np.nanmin(l))
        cs.append(c[~np.isnan(c)][-1])
    return np.array(hs), np.array(ls), np.array(cs)


def s_st_sell(d):
    if d.prev_spot is None:
        return None
    t = M("09:20")
    a = five_min(d.prev_spot)
    b = five_min(d.spot, t)
    h, l, c = (np.concatenate([x, y]) for x, y in zip(a, b))
    dirn, line = supertrend(h, l, c)
    if dirn is None or not line[-1] == line[-1]:
        return None
    st = E.STEP[d.sym]
    k = int(round(line[-1] / st) * st)
    s = E.spot_at(d, t)
    if dirn[-1] > 0:
        if k >= s:
            return None
        legs = [E.Leg(k, "PE", -1, stop=0.5)]
    else:
        if k <= s:
            return None
        legs = [E.Leg(k, "CE", -1, stop=0.5)]
    return _run(d, E.Plan(t, M("14:50"), legs))


def s_exp_late_long(d):
    t = M("14:50")
    k0 = E.atm(d, t)
    legs = []
    for typ, side_k in (("CE", k0 + E.STEP[d.sym]), ("PE", k0 - E.STEP[d.sym])):
        k = E.by_premium(d, typ, t, 12.5, side_k=side_k)
        if k is None:
            return None
        px = d.leg(k, typ)["c"][t - 1]
        if not 5.0 <= px <= 20.0:
            return None
        legs.append(E.Leg(k, typ, 1, stop=0.5))
    return _run(d, E.Plan(t, M("15:25"), legs, sizing="buy"))


def s_ratio13(d):
    t = M("09:20")
    k = E.atm(d, t)
    ce, pe = d.leg(k, "CE"), d.leg(k, "PE")
    if ce is None or pe is None or np.isnan(ce["c"][t - 1]) or np.isnan(pe["c"][t - 1]):
        return None
    st = E.STEP[d.sym]
    kc = E.by_premium(d, "CE", t, ce["c"][t - 1] / 3, side_k=k + st)
    kp = E.by_premium(d, "PE", t, pe["c"][t - 1] / 3, side_k=k - st)
    if kc is None or kp is None:
        return None
    legs = [E.Leg(k, "CE", 1), E.Leg(k, "PE", 1), E.Leg(kc, "CE", -1, ratio=3), E.Leg(kp, "PE", -1, ratio=3)]
    return _run(d, E.Plan(t, M("15:10"), legs))


BASE = {}
for _t in ("09:20", "10:00", "11:00", "12:20"):
    for _s in (0.25, 0.30, 0.50):
        BASE[f"STR_{_t.replace(':', '')}_SL{int(_s * 100)}"] = s_str(_t, _s)
for _s in (0.25, 0.50):
    BASE[f"STRCOST_SL{int(_s * 100)}"] = s_strcost(_s)
BASE.update({"STRDOW": s_strdow, "STRTRAIL": s_strtrail, "STRRE1230": s_strre1230, "STRRE2": s_strre2,
             "STRANGLE_PREM": s_strangle_prem, "STRCOMBTRAIL": s_strcombtrail, "ROLLING": s_rolling,
             "IRONFLY": s_ironfly, "ORB_BUY": s_orb_buy, "PDHL": s_pdhl, "ST_SELL": s_st_sell})
EXPIRY_ONLY = {"EXP_LATE_LONG": s_exp_late_long, "RATIO13": s_ratio13}


def variants():
    out = {}
    for name, fn in BASE.items():
        out[f"{name}-all"] = (fn, "all")
        out[f"{name}-exp"] = (fn, "exp")
    for name, fn in EXPIRY_ONLY.items():
        out[f"{name}-exp"] = (fn, "exp")
    return out


VARIANTS = variants()
N_STUDY = 2 * len(VARIANTS)                         # both symbols


# ------------------------------------------------------------------------------------------------- run / judge
def run(data_dir: str, sym: str):
    trades = {v: [] for v in VARIANTS}
    sessions = []
    for d in E.iter_days(data_dir, sym):
        sessions.append(d.day)
        for vid, (fn, days) in VARIANTS.items():
            if days == "exp" and d.dte != 0:
                continue
            try:
                r = fn(d)
            except (KeyError, IndexError, ValueError):
                r = None
            if r is not None:
                r["variant"] = vid
                trades[vid].append(r)
    return sessions, trades


def _daily_sr(trades, sessions):
    daily = {}
    for t in trades:
        daily[t["entry_date"]] = daily.get(t["entry_date"], 0.0) + t["net"]
    xs = [daily.get(s, 0.0) for s in sessions]
    mu = sum(xs) / len(xs)
    sd = math.sqrt(sum((x - mu) ** 2 for x in xs) / (len(xs) - 1))
    return xs, mu, sd


def judge(vid, trades, sessions, var_sr):
    n = len(sessions)
    cut = sessions[int(n * P.DISCOVERY_FRAC)]
    mid = sessions[int(n * P.DISCOVERY_FRAC / 2)]
    disc = [t for t in trades if t["entry_date"] < cut]
    h1 = [t for t in disc if t["entry_date"] < mid]
    h2 = [t for t in disc if t["entry_date"] >= mid]
    fin = [t for t in trades if t["entry_date"] >= cut]
    net = lambda ts: round(sum(t["net"] for t in ts), 2)
    screen = (net(h1) > 0 and net(h2) > 0 and E.pf(disc) >= P.SCREEN_MIN_PF
              and len(disc) >= P.SCREEN_MIN_TRADES["intraday"])
    final_ok = (net(fin) > 0 and E.pf(fin) >= P.FINAL_MIN_PF) if screen else None
    xs, mu, sd = _daily_sr(trades, sessions)
    sr = mu / sd if sd > 0 else 0.0
    sk = sum((x - mu) ** 3 for x in xs) / len(xs) / sd ** 3 if sd > 0 else 0.0
    ku = sum((x - mu) ** 4 for x in xs) / len(xs) / sd ** 4 if sd > 0 else 3.0
    ds = TR.dsr(sr, len(xs), sk, ku, N_LAB + N_STUDY, var_sr)
    ds_study = TR.dsr(sr, len(xs), sk, ku, N_STUDY, var_sr)
    f = lambda x: None if x != x else round(x, 4)
    return {"id": vid, "trades": len(trades), "net": net(trades), "pf": round(E.pf(trades), 3),
            "disc": {"trades": len(disc), "net": net(disc), "pf": round(E.pf(disc), 3), "h1": net(h1), "h2": net(h2)},
            "screen": screen,
            "final": ({"trades": len(fin), "net": net(fin), "pf": round(E.pf(fin), 3)} if screen
                      else "not looked at (screen failed)"),
            "final_ok": final_ok, "sr_daily": round(sr, 4), "dsr": f(ds["dsr"]), "dsr_study_only": f(ds_study["dsr"]),
            "win_rate": round(sum(t["net"] > 0 for t in trades) / max(1, len(trades)), 3),
            "worst_day": round(min((t["net"] for t in trades), default=0.0), 2),
            "proven": bool(screen and final_ok and ds["dsr"] == ds["dsr"] and ds["dsr"] >= DSR_MIN),
            "by_year": {y: net([t for t in trades if t["entry_date"][:4] == y])
                        for y in sorted({t["entry_date"][:4] for t in trades})}}


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    out, syms = None, ["NIFTY", "BANKNIFTY"]
    if "--out" in argv:
        i = argv.index("--out")
        out = argv[i + 1]
        del argv[i:i + 2]
    if "--sym" in argv:
        i = argv.index("--sym")
        syms = [argv[i + 1]]
        del argv[i:i + 2]
    rep = {"n_trials": N_LAB + N_STUDY, "symbols": {}}
    alltr = {}
    for sym in syms:
        sessions, trades = run(argv[0], sym)
        srs = []
        for vid in VARIANTS:
            xs, mu, sd = _daily_sr(trades[vid], sessions)
            srs.append(mu / sd if sd else 0.0)
        m = sum(srs) / len(srs)
        var_sr = max(sum((x - m) ** 2 for x in srs) / (len(srs) - 1), 1e-6)
        res = [judge(v, trades[v], sessions, var_sr) for v in VARIANTS]
        rep["symbols"][sym] = {"sessions": len(sessions), "first": sessions[0], "last": sessions[-1],
                               "var_sr": var_sr, "results": res, "proven": [r["id"] for r in res if r["proven"]]}
        alltr[sym] = trades
    print(json.dumps(rep, indent=1, default=str))
    if out:
        with open(out, "w") as f:
            json.dump({"report": rep, "trades": alltr}, f, default=str)
    return 0


if __name__ == "__main__":
    sys.exit(main())
