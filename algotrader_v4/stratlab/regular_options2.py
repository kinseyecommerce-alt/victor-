"""
stratlab/regular_options2.py - a SECOND set of "regular" (named, publicly common) NIFTY / BANKNIFTY intraday option
strategies, on REAL 1-minute option prices with stratlab/regular_opt_engine.py (owner's request 18 Dec 2026: "create
more like these regular strategies"). Research only: nothing here trades, and no agent reads it.

PRE-REGISTERED (fixed in this file and committed before any result was computed; do not tune to results).
The first study (stratlab/regular_options.py, REGULAR_OPTIONS.md) found ONE working family: the NIFTY expiry-day
short straddle (STRCOST_SL50-exp, STRRE1230-exp, now PAPER candidate agents). This set tests the common mechanics
the first one did NOT: profit targets, a combined-premium stop, a profit-lock trail, a spot-move stop, other entry
times (09:16, 13:30, 14:30), a distance-based strangle, an iron condor, the expiry-afternoon "gamma blast" option
buy, and the SESSION BEFORE EXPIRY ("t1") as a new day type. Fills, costs and sizing are the engine's (bar open +-
max(Rs 0.05, 1 %), full NSE costs, Rs 5 L margin selling / Rs 1 L premium buying / Rs 1 L max loss defined risk).

  expiry day ("exp", dte == 0):
  STRTGT50          09:20 ATM straddle, 25 % leg stops, close all at a combined profit >= 50 % of the credit, 15:15
  STRCOMBSL30       09:20 ATM straddle, no leg stops, close all at a combined loss >= 30 % of the credit, 15:15
  STR0916_SL30      09:16 ATM straddle, 30 % leg stops, 15:15
  STR1330_SL30      13:30 ATM straddle, 30 % leg stops, 15:20
  STR1430_SL40      14:30 ATM straddle, 40 % leg stops, 15:20
  STRANGLE1PCT      09:20 sell the CE at the first strike >= spot x 1.01 and the PE at the last strike <= spot x 0.99,
                    50 % leg stops, then the other leg's stop to cost, 15:15
  IC_EXP            09:20 iron condor: short CE / PE at the first strike beyond spot +- 0.5 %, long wings a further
                    spot x 1 % out (rounded out to a strike), defined risk, target 50 % of the credit, stop at a loss
                    of 100 % of the credit, 15:15
  GAMMA_BLAST       range = index high / low of 13:00-13:29; the first 1-minute index close beyond it from 13:30 to
                    14:30 buys the ATM CE (up) / PE (down) at the next minute's open; exit at an index close back at
                    the range's other end or at the breakout level +- 1.5 x the range, else 15:20 (option buying)
  STRSPOT06         09:20 ATM straddle, no leg stops, close all when the index closes 0.6 % from the entry spot, 15:15
  STRPLOCK          09:20 ATM straddle, 30 % leg stops; once the combined profit reaches 30 % of the credit, close
                    when it gives back 15 % of the credit from its best, 15:15
  session before expiry ("t1": the last session before an expiry session, same front expiry), exit the same day:
  STR0920_SL30      09:20 ATM straddle, 30 % leg stops, 15:15
  STRCOST_SL50      09:20 ATM straddle, 50 % leg stops, then the other leg's stop to cost, 15:15
  STRTGT50          as above, on t1
  STRANGLE1PCT      as above, on t1
  => 10 exp + 4 t1 = 14 variants per symbol, 28 in all.

  judge   as stratlab/regular_options.judge (lab protocol: DISCOVERY first 70 %, net > 0 in both halves, PF >= 1.15,
          >= 150 trades; FINAL last 30 % for screen passers only: net > 0, PF >= 1.05; PROVEN only with DSR >= 0.95
          at N = N_LAB + 28, N_LAB = 176,000 >= every trial run so far incl. the builder's N 175,997 on 18 Dec 2026).
  same bet  for every variant: the correlation of its daily net with each candidate agent already trading the
          expiry-day straddle (STRCOST_SL50-exp, STRRE1230-exp, recomputed here). PRE-REGISTERED ADD RULE: a variant
          becomes a PAPER candidate agent only if it passes screen AND FINAL and its daily-net correlation with BOTH
          is < 0.70 (else it is the same bet as an agent already trading, and adding it only stacks the same risk).

    cd algotrader_v4
    python -m stratlab.regular_options2 <data dir> [--sym NIFTY|BANKNIFTY] [--out report.json]
"""
from __future__ import annotations

import json
import math
import sys

import numpy as np

from . import regular_opt_engine as E
from . import regular_options as RO

N_LAB = 176000
CORR_MAX = 0.70
M = E.mins


def _straddle(d, t, sl):
    return RO.straddle(d, t, sl)


def _run(d, plan):
    return E.simulate(d, plan)


def s_strtgt50(d):
    return _run(d, E.Plan(M("09:20"), M("15:15"), _straddle(d, M("09:20"), 0.25), comb_target=0.50))


def s_strcombsl30(d):
    return _run(d, E.Plan(M("09:20"), M("15:15"), _straddle(d, M("09:20"), None), comb_stop=0.30))


def s_str(t, sl, ex):
    return lambda d: _run(d, E.Plan(M(t), M(ex), _straddle(d, M(t), sl)))


def _strangle_pct(d, t, pct):
    st = E.STEP[d.sym]
    s = E.spot_at(d, t)
    kc = int(math.ceil(s * (1 + pct) / st) * st)
    kp = int(math.floor(s * (1 - pct) / st) * st)
    return kc, kp


def s_strangle1pct(d):
    t = M("09:20")
    kc, kp = _strangle_pct(d, t, 0.01)
    return _run(d, E.Plan(t, M("15:15"), [E.Leg(kc, "CE", -1, stop=0.5), E.Leg(kp, "PE", -1, stop=0.5)],
                          sl_to_cost=True))


def s_ic_exp(d):
    t = M("09:20")
    st = E.STEP[d.sym]
    s = E.spot_at(d, t)
    kc, kp = _strangle_pct(d, t, 0.005)
    w = int(math.ceil(s * 0.01 / st) * st)
    legs = [E.Leg(kc, "CE", -1), E.Leg(kp, "PE", -1), E.Leg(kc + w, "CE", 1), E.Leg(kp - w, "PE", 1)]
    return _run(d, E.Plan(t, M("15:15"), legs, sizing="defined", comb_target=0.50, comb_stop=1.00))


def s_gamma_blast(d):
    a, b = M("13:00"), M("13:30")
    hi, lo = np.nanmax(d.spot["h"][a:b]), np.nanmin(d.spot["l"][a:b])
    if not (hi == hi and lo == lo) or hi <= lo:
        return None
    rng = hi - lo
    for m in range(b, M("14:30") + 1):
        c = d.spot["c"][m]
        if not c == c:
            continue
        side = 1 if c > hi else (-1 if c < lo else 0)
        if not side:
            continue
        t = m + 1
        k = E.atm(d, t)
        lvl, stop = (hi, lo) if side > 0 else (lo, hi)
        return _run(d, E.Plan(t, M("15:20"), [E.Leg(k, "CE" if side > 0 else "PE", 1)], sizing="buy",
                              spot_dir=side, spot_levels=(stop, lvl + side * 1.5 * rng)))
    return None


def s_strspot06(d):
    t = M("09:20")
    return _run(d, E.Plan(t, M("15:15"), _straddle(d, t, None), spot_band=(E.spot_at(d, t), 0.006)))


def s_strplock(d):
    return _run(d, E.Plan(M("09:20"), M("15:15"), _straddle(d, M("09:20"), 0.30), trail=(0.30, 0.15)))


def s_strcost50(d):
    return _run(d, E.Plan(M("09:20"), M("15:15"), _straddle(d, M("09:20"), 0.50), sl_to_cost=True))


EXP = {"STRTGT50": s_strtgt50, "STRCOMBSL30": s_strcombsl30, "STR0916_SL30": s_str("09:16", 0.30, "15:15"),
       "STR1330_SL30": s_str("13:30", 0.30, "15:20"), "STR1430_SL40": s_str("14:30", 0.40, "15:20"),
       "STRANGLE1PCT": s_strangle1pct, "IC_EXP": s_ic_exp, "GAMMA_BLAST": s_gamma_blast, "STRSPOT06": s_strspot06,
       "STRPLOCK": s_strplock}
T1 = {"STR0920_SL30": s_str("09:20", 0.30, "15:15"), "STRCOST_SL50": s_strcost50, "STRTGT50": s_strtgt50,
      "STRANGLE1PCT": s_strangle1pct}
VARIANTS = {**{f"{k}-exp": (f, "exp") for k, f in EXP.items()}, **{f"{k}-t1": (f, "t1") for k, f in T1.items()}}
N_STUDY = 2 * len(VARIANTS)
# the agents already trading the expiry-day straddle (recomputed with the first study's own functions)
REF = {"STRCOST_SL50-exp": RO.s_strcost(0.50), "STRRE1230-exp": RO.s_strre1230}


def run(data_dir: str, sym: str):
    days = list(E.iter_days(data_dir, sym))
    sessions = [d.day for d in days]
    exp_days = {d.day for d in days if d.dte == 0}
    # the session before an expiry by the INDEX calendar (the expiry day's own history), not by adjacency in the
    # option files: a missing option file must not make an earlier session the "t1" one
    prev_sess = {d.day: (str(d.hist[-1][0])[:10] if d.hist else None) for d in days if d.day in exp_days}
    t1 = {days[i].day for i in range(len(days) - 1)
          if days[i + 1].day in exp_days and days[i].dte > 0 and days[i].expiry == days[i + 1].expiry
          and prev_sess.get(days[i + 1].day) == days[i].day}
    trades = {v: [] for v in VARIANTS}
    ref = {v: [] for v in REF}
    for d in days:
        kind = "exp" if d.day in exp_days else ("t1" if d.day in t1 else None)
        if kind is None:
            continue
        for vid, (fn, k) in VARIANTS.items():
            if k != kind:
                continue
            try:
                r = fn(d)
            except (KeyError, IndexError, ValueError, TypeError):
                r = None
            if r is not None:
                r["variant"] = vid
                trades[vid].append(r)
        if kind == "exp":
            for vid, fn in REF.items():
                try:
                    r = fn(d)
                except (KeyError, IndexError, ValueError, TypeError):
                    r = None
                if r is not None:
                    ref[vid].append(r)
    return sessions, trades, ref


def corr(a, b, sessions):
    da, db = {}, {}
    for t in a:
        da[t["entry_date"]] = da.get(t["entry_date"], 0.0) + t["net"]
    for t in b:
        db[t["entry_date"]] = db.get(t["entry_date"], 0.0) + t["net"]
    xs = np.array([da.get(s, 0.0) for s in sessions])
    ys = np.array([db.get(s, 0.0) for s in sessions])
    if xs.std() == 0 or ys.std() == 0:
        return None
    return round(float(np.corrcoef(xs, ys)[0, 1]), 3)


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
    RO.N_LAB, RO.N_STUDY = N_LAB, N_STUDY           # the shared judge reads these
    rep = {"n_trials": N_LAB + N_STUDY, "symbols": {}}
    alltr = {}
    for sym in syms:
        sessions, trades, ref = run(argv[0], sym)
        srs = []
        for vid in VARIANTS:
            _xs, mu, sd = RO._daily_sr(trades[vid], sessions)
            srs.append(mu / sd if sd else 0.0)
        m = sum(srs) / len(srs)
        var_sr = max(sum((x - m) ** 2 for x in srs) / (len(srs) - 1), 1e-6)
        res = []
        for v in VARIANTS:
            r = RO.judge(v, trades[v], sessions, var_sr)
            r["corr"] = {k: corr(trades[v], ref[k], sessions) for k in REF}
            cs = list(r["corr"].values())
            # an unavailable correlation is not evidence of a different bet: the add gate stays unmet
            r["same_bet"] = any(c is None for c in cs) or max(cs) >= CORR_MAX
            r["add"] = bool(r["screen"] and r["final_ok"] and not r["same_bet"])
            res.append(r)
        rep["symbols"][sym] = {"sessions": len(sessions), "first": sessions[0], "last": sessions[-1],
                               "var_sr": var_sr, "results": res,
                               "ref": {k: {"trades": len(t), "net": round(sum(x["net"] for x in t), 2)}
                                       for k, t in ref.items()},
                               "add": [r["id"] for r in res if r["add"]],
                               "proven": [r["id"] for r in res if r["proven"]]}
        alltr[sym] = trades
    print(json.dumps(rep, indent=1, default=str))
    if out:
        with open(out, "w") as f:
            json.dump({"report": rep, "trades": alltr}, f, default=str)
    return 0


if __name__ == "__main__":
    sys.exit(main())
