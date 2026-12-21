"""
stratlab/regular_batch4.py - a SIXTH set of "regular" option strategies (owner's request 21 Dec 2026: "Find More
strategies and test"), aimed at the only effect the five earlier studies kept finding: SELLING NIFTY / BANKNIFTY
options on the EXPIRY DAY (and the session before it). It fills the gaps those studies left: strike distance (0.5 %
strangles, far-OTM Rs 10 premium), iron flies with fixed wings, entry times not yet tested (10:30 .. 14:00), the VIX
level and the opening gap as filters, and a late re-entry after a stopped morning straddle. Research only: nothing
here trades, and no agent reads it.

PRE-REGISTERED (fixed in this file and committed before any result was computed; do not tune to results).
Data, engine, fills, costs, sizing and the day types are those of regular_options2 (real 1-minute index and front-
expiry option bars; "exp" = an expiry session, "t1" = the session before it by the index calendar; fills at the bar
open +- max(Rs 0.05, 1 %), full NSE option costs, Rs 5 L margin selling / Rs 1 L maximum loss for defined risk; s =
the index close of the bar before the entry minute; "x % OTM" = the first strike >= s x (1 + x) for the CE / the last
strike <= s x (1 - x) for the PE; per-leg stops on the bar high, combined stops / targets on closes, next open).

  STRG05_SL50     09:20 sell the 0.5 % OTM CE and PE, 50 % per-leg stops, out 15:15                        (exp, t1)
  STRG05_COMB30   09:20 the same strangle, no leg stop; all out when the loss reaches 30 % of the credit     (exp)
  PREM10          09:20 sell the OTM CE and PE whose 09:19 close is nearest Rs 10 (NIFTY) / Rs 20 (BANKNIFTY),
                  no stop, out 15:15                                                                       (exp, t1)
  PREM10_SL100    PREM10 with 100 % per-leg stops (a leg out when its price doubles)                           (exp)
  IFLY1           09:20 iron fly: sell the ATM CE and PE, buy the 1 % OTM CE and PE; defined risk; no stop;
                  out 15:20                                                                                   (exp)
  IFLY1_SL50      IFLY1 with all out at a loss of 50 % of the credit                                         (exp)
  STR1030_SL30    ATM straddle sold at 10:30, 30 % per-leg stops, out 15:15                                   (exp)
  STR1130_SL30    ... at 11:30, 30 % stops, out 15:15                                                          (exp)
  STR1200_SL40    ... at 12:00, 40 % stops, out 15:20                                                          (exp)
  STR1400_SL40    ... at 14:00, 40 % stops, out 15:20                                                          (exp)
  STR_RE1430      09:20 ATM straddle, 50 % stops, out 15:15; when BOTH legs were stopped before 14:00, sell a
                  fresh ATM straddle at 14:30 with 40 % stops, out 15:20                                       (exp)
  market-adaptive (decided only from data before the entry):
  STR_VIXHI       09:20 ATM straddle, 50 % stops, out 15:15, only when India VIX's last close before the day is >=
                  the median of the 252 VIX closes before that one (>= 100 needed)                             (exp)
  STR_VIXLO       the same, only when it is below that median                                                  (exp)
  STR_QGAP        the same straddle, only when |09:15 open / previous close - 1| < 0.3 %                       (exp)
  => 14 expiry-day + 2 t1 = 16 variants per index, 32 trials. N_STUDY = 32.

Not re-tested (regular_options / regular_options2 / regular_batch2 / regular_batch3): 09:16 / 09:20 / 10:00 / 11:00 /
12:20 / 13:30 / 14:30 straddles with 25 / 30 / 40 / 50 % stops, cost stops, day-of-week stops, trailing, re-entries at
12:30, rolling, combined 30 % stop, 50 % target, profit lock, 1 % strangles, Rs 25 premium strangles, the premium-wing
iron fly, iron condors (premium, 0.5 / 1 %, 1 / 2 % wide), jade lizard, ratio spreads, broken-wing butterfly, hedged
straddle, 13:30 strangle, VIX-change brake.

  judge   regular_options.judge (lab protocol): DISCOVERY = the first 70 % of the sessions, net > 0 in both halves,
          PF >= 1.15, >= 150 trade-days (BANKNIFTY's ~61 monthly expiries cannot reach it: reported only); FINAL (last
          30 %) only for screen passers: net > 0, PF >= 1.05; PROVEN only with DSR >= 0.95 at N = N_LAB + 32,
          N_LAB = 210,092 (regular_batch3's N).
  add     a PAPER candidate agent only for: screen AND FINAL AND net > 0 in at least half of the calendar years AND
          daily-net correlation < 0.70 with EACH option agent trading or enabled (opt_straddle_exp = STR0920 SL50,
          opt_straddle_cost = STRCOST_SL50, opt_straddle_re = STRRE1230, opt_straddle_late = STR1430_SL40,
          opt_straddle_comb = STRCOMBSL30, opt_jade_exp = JADE, opt_icwide_exp = IC_WIDE, opt_st30_sell = SELL_ST_30;
          an unavailable correlation fails).

    cd algotrader_v4
    python -m stratlab.regular_batch4 <option data dir> <vix yahoo json> [--sym NIFTY|BANKNIFTY] [--out f.json]
"""
from __future__ import annotations

import bisect
import json
import sys

import numpy as np

from . import regular_adaptive as A
from . import regular_batch2 as B2
from . import regular_batch3 as B3
from . import regular_intraday_tf as RIT
from . import regular_opt_engine as E
from . import regular_options as RO
from . import regular_options2 as R2

N_LAB = 210092
CORR_MAX = 0.70
M = E.mins
T0 = M("09:20")
TX = M("15:15")
TX2 = M("15:20")
PREM_FAR = {"NIFTY": 10.0, "BANKNIFTY": 20.0}
VIX_N, VIX_MIN = 252, 100
QGAP = 0.003


def _run(d, plan):
    return None if plan is None else E.simulate(d, plan)


def p_strg05(d, stop=0.5, comb=None):
    kc, kp = B2._pct_strikes(d, T0, 0.005)
    legs = [E.Leg(kc, "CE", -1, stop=stop), E.Leg(kp, "PE", -1, stop=stop)]
    return E.Plan(T0, TX, legs, comb_stop=comb)


def p_prem10(d, stop=None):
    st = E.STEP[d.sym]
    k0 = E.atm(d, T0)
    ce = E.by_premium(d, "CE", T0, PREM_FAR[d.sym], side_k=k0 + st)
    pe = E.by_premium(d, "PE", T0, PREM_FAR[d.sym], side_k=k0 - st)
    if ce is None or pe is None:
        return None
    return E.Plan(T0, TX, [E.Leg(ce, "CE", -1, stop=stop), E.Leg(pe, "PE", -1, stop=stop)])


def p_ifly1(d, comb=None):
    k0 = E.atm(d, T0)
    lc, lp = B2._pct_strikes(d, T0, 0.01)
    legs = [E.Leg(k0, "CE", -1), E.Leg(k0, "PE", -1), E.Leg(lc, "CE", 1), E.Leg(lp, "PE", 1)]
    return E.Plan(T0, TX2, legs, sizing="defined", comb_stop=comb)


def p_str(t, sl, out):
    return lambda d: E.Plan(M(t), M(out), RO.straddle(d, M(t), sl))


def s_str_re1430(d):
    a = _run(d, E.Plan(T0, TX, RO.straddle(d, T0, 0.50)))
    if a is None:
        return None
    parts = [a]
    if a["reason"] == "leg_stop" and a["exit_m"] < M("14:00"):
        parts.append(_run(d, E.Plan(M("14:30"), TX2, RO.straddle(d, M("14:30"), 0.40))))
    return RO._merge(parts)


def vix_side(vix_days, vix, day):
    """+1 = the last VIX close before `day` >= the median of the VIX_N closes before it, -1 below, 0 unknown."""
    i = bisect.bisect_left(vix_days, day)
    if i - 1 < VIX_MIN:
        return 0
    last = vix[vix_days[i - 1]]
    hist = [vix[x] for x in vix_days[max(0, i - 1 - VIX_N):i - 1]]
    return 1 if last >= float(np.median(hist)) else -1


def p_str_filtered(d, ctx, want):
    if want == "qgap":
        g = B3.gap(d)
        if not (d.prev_close == d.prev_close) or abs(g) >= QGAP:
            return None
    elif ctx.get("vix") != want:
        return None
    return E.Plan(T0, TX, RO.straddle(d, T0, 0.50))


PLANS = {
    "STRG05_SL50": lambda d, c: p_strg05(d),
    "STRG05_COMB30": lambda d, c: p_strg05(d, stop=None, comb=0.30),
    "PREM10": lambda d, c: p_prem10(d),
    "PREM10_SL100": lambda d, c: p_prem10(d, stop=1.0),
    "IFLY1": lambda d, c: p_ifly1(d),
    "IFLY1_SL50": lambda d, c: p_ifly1(d, comb=0.50),
    "STR1030_SL30": lambda d, c: p_str("10:30", 0.30, "15:15")(d),
    "STR1130_SL30": lambda d, c: p_str("11:30", 0.30, "15:15")(d),
    "STR1200_SL40": lambda d, c: p_str("12:00", 0.40, "15:20")(d),
    "STR1400_SL40": lambda d, c: p_str("14:00", 0.40, "15:20")(d),
    "STR_VIXHI": lambda d, c: p_str_filtered(d, c, 1),
    "STR_VIXLO": lambda d, c: p_str_filtered(d, c, -1),
    "STR_QGAP": lambda d, c: p_str_filtered(d, c, "qgap"),
}
SPECIAL = {"STR_RE1430": s_str_re1430}

EXP_ONLY = ("STRG05_SL50", "STRG05_COMB30", "PREM10", "PREM10_SL100", "IFLY1", "IFLY1_SL50", "STR1030_SL30",
            "STR1130_SL30", "STR1200_SL40", "STR1400_SL40", "STR_RE1430", "STR_VIXHI", "STR_VIXLO", "STR_QGAP")
T1_TOO = ("STRG05_SL50", "PREM10")
VARIANTS = {**{f"{k}-exp": (k, "exp") for k in EXP_ONLY}, **{f"{k}-t1": (k, "t1") for k in T1_TOO}}
N_STUDY = 2 * len(VARIANTS)


def run_one(name, d, ctx):
    if name in SPECIAL:
        return SPECIAL[name](d)
    return _run(d, PLANS[name](d, ctx))


def refs():
    """Every option agent trading or enabled (their study functions) and the day type it trades."""
    return {"STR0920_SL50-exp": ("exp", RO.s_str("09:20", 0.50)),
            "STRCOST_SL50-exp": ("exp", RO.s_strcost(0.50)),
            "STRRE1230-exp": ("exp", RO.s_strre1230),
            "STR1430_SL40-exp": ("exp", R2.EXP["STR1430_SL40"]),
            "STRCOMBSL30-exp": ("exp", R2.EXP["STRCOMBSL30"]),
            "JADE-exp": ("exp", B2.strat("JADE")),
            "IC_WIDE-exp": ("exp", B2.strat("IC_WIDE")),
            "SELL_ST_30": ("all", lambda d: RIT.trade_day(d, "ST", 30, "sell"))}


def run(data_dir: str, sym: str, vix: dict):
    vix_days = sorted(vix)
    days = list(E.iter_days(data_dir, sym))
    sessions = [d.day for d in days]
    exp_days = {d.day for d in days if d.dte == 0}
    prev_sess = {d.day: (str(d.hist[-1][0])[:10] if d.hist else None) for d in days if d.day in exp_days}
    t1 = {days[i].day for i in range(len(days) - 1)
          if days[i + 1].day in exp_days and days[i].dte > 0 and days[i].expiry == days[i + 1].expiry
          and prev_sess.get(days[i + 1].day) == days[i].day}
    rf = refs()
    trades = {v: [] for v in VARIANTS}
    ref = {k: [] for k in rf}
    for d in days:
        kind = "exp" if d.day in exp_days else ("t1" if d.day in t1 else None)
        ctx = {"vix": vix_side(vix_days, vix, d.day)}
        if kind is not None:
            for vid, (name, k) in VARIANTS.items():
                if k != kind:
                    continue
                try:
                    r = run_one(name, d, ctx)
                except (KeyError, IndexError, ValueError, TypeError):
                    r = None
                if r is not None:
                    r["variant"] = vid
                    trades[vid].append(r)
        for k, (days_kind, fn) in rf.items():
            if days_kind == "exp" and kind != "exp":
                continue
            try:
                r = fn(d)
            except (KeyError, IndexError, ValueError, TypeError):
                r = None
            if r is not None:
                ref[k].append(r)
    return sessions, trades, ref


def judge_all(trades, sessions, refs_):
    RO.N_LAB, RO.N_STUDY = N_LAB, N_STUDY
    vs = B2._var_sr(trades, sessions)
    res = []
    for v, ts in trades.items():
        r = RO.judge(v, ts, sessions, vs)
        r["years_ok"] = B2.year_ok(ts)
        r["subtrades"] = sum(t.get("n_sub", 1) for t in ts)
        r["corr"] = {k: R2.corr(ts, rt, sessions) for k, rt in refs_.items()}
        cs = list(r["corr"].values())
        r["same_bet"] = any(x is None for x in cs) or max(cs) >= CORR_MAX
        r["add"] = bool(r["screen"] and r["final_ok"] and r["years_ok"] and not r["same_bet"])
        res.append(r)
    return vs, res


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
    vix = A.load_vix(argv[1])
    rep = {"n_trials": N_LAB + N_STUDY, "part": "opt", "symbols": {}}
    keep = {}
    for sym in syms:
        sessions, trades, ref = run(argv[0], sym, vix)
        vs, res = judge_all(trades, sessions, ref)
        rep["symbols"][sym] = {"sessions": len(sessions), "first": sessions[0], "last": sessions[-1], "var_sr": vs,
                               "results": res,
                               "ref": {k: {"trades": len(t), "net": round(sum(x["net"] for x in t), 2)}
                                       for k, t in ref.items()},
                               "add": [r["id"] for r in res if r["add"]],
                               "proven": [r["id"] for r in res if r["proven"]],
                               "losers": [r["id"] for r in res if r["net"] <= 0]}
        keep[sym] = {r["id"]: trades[r["id"]] for r in res if r["screen"]}
    print(json.dumps(rep, indent=1, default=str))
    if out:
        with open(out, "w") as f:
            json.dump({"report": rep, "trades": keep}, f, default=str)
    return 0


if __name__ == "__main__":
    sys.exit(main())
