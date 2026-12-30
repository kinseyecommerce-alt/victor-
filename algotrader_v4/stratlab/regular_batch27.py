"""
stratlab/regular_batch27.py - regular batch 27 (owner, 30 Dec 2026, a day the three NIFTY option sellers that are held to expiry
stood Rs 3 lakh under water: "Why we have with out stop trailing Stop working?" -> "yes" to testing a loss limit): does a LOSS
LIMIT help the option structures the app holds to expiry without any stop? Research only: nothing here trades, no agent reads it.

QUESTION  same entries, strikes and sizes; only one thing is added: the whole structure is closed when its loss reaches x times
          the credit it received. Each version is compared with the strategy's present exit (hold to expiry) on the same cycles.
          This is NOT batch 24's trailing stop (LOCK_30 / LOCK_50 followed a profit; they failed and are not re-tested): a loss
          limit never touches a trade that is in profit. It is the rule `opt_strangle_k2` / `_k3` already trade (x = 1).
DATA      regular_opt_engine's NIFTY index and front-expiry option 1-minute bars (Hugging Face, not committed), 24 May 2021 ..
          2 Jul 2026, and the daily India VIX of batch 24's source. Cycles, strikes, entries and sizes are batch 24's HOLD_RULES
          rows, unchanged (regular_batch24.legs_of, regular_batch9.jobs_of / walk / size).
PRE-REGISTERED (fixed in this file and committed before any result was computed; do not tune to results).
  strategies  vrp_naked   10:20 on the cycle's first session: sell the 1 sd strangle, no wings; Rs 5 L of margin
              vrp_winged  the same strangle with its wings; Rs 1 L of maximum loss
              opt_ic2510  the 25-delta / 10-delta iron condor of that minute; Rs 1 L of maximum loss
              opt_wcfri   15:00 on the last session of the week before the expiry: the winged strangle; Rs 1 L of maximum loss
              all held to 15:15 of the expiry day in the study (the app settles them at the expiry level)
  versions    STOP_1 / STOP_2 / STOP_3: once a COMPLETED 1-minute bar's closes put the structure's loss at >= 1 / 2 / 3 times the
              credit received, every leg is closed at the NEXT bar's open (a leg without that bar: its last known close). The
              minute axis runs over all sessions of the cycle, so a loss that appears overnight is closed at the next session's
              first bar, at whatever price is there: a loss limit cannot cap a gap.
  fills       every fill 1 % of the price (at least Rs 0.05) worse, costs `option`, as every option study; `worse` = 2 %;
              `raw` = before that assumed slippage (costs still taken)
  12 trials: N = 351,123 + 12 = 351,135.
JUDGING (two questions, each with its own frozen rule; DISCOVERY = the entries in the first 70 % of the sessions, then ONE FINAL look)
  A. Does it EARN more? (batch 24's rule) gain = version - present exit, per entry day. Screen: gain > 0 in both halves of
     DISCOVERY and t >= 2.5 on the discovery entries. FINAL, only for those: gain > 0, the version's own net > 0, and the gain
     over the whole sample stays > 0 at the worse fills.
  B. Is it a GUARD worth its price? On DISCOVERY all three: the worst trade's loss is at least 30 % smaller; the largest drawdown
     of the running sum of the trades is at least 20 % smaller; and the version's net is not more than 20 % of |the present
     exit's net| below it. FINAL, only for those: the worst trade and the drawdown are not larger than the present exit's, and
     over the whole sample at the worse fills the net is still within those 20 %.
  Taken for a strategy: a version that passes A, else one that passes B; of several the one with the larger discovery net.
  Whatever the result, nothing is PROVEN (DSR at N = 351,135) and nothing is switched on by this file.
REPORTED for every version whatever it does: how many trades it stopped, how many of the stopped ones the present exit would
  have ended better (the stop sold a loss that came back), the largest loss of a stopped trade in credits (what a gap did to the
  limit), net / profit factor / worst trade / drawdown / the calendar years, and the results at the worse fills and before the
  assumed slippage.
"""
import json
import math
import multiprocessing as mp
import os
import sys
from datetime import date

import numpy as np

from . import regular_batch9 as B9
from . import regular_batch24 as B24
from . import regular_opt_engine as E

N_LAB = 351123
STOPS = {"STOP_1": 1.0, "STOP_2": 2.0, "STOP_3": 3.0}
RULES = {s: B24.HOLD_RULES[s] for s in ("vrp_naked", "vrp_winged", "opt_ic2510", "opt_wcfri")}
N_STUDY = len(RULES) * len(STOPS)
NM = B24.NM
T_MIN, WORST_CUT, DD_CUT, PRICE = 2.5, 0.30, 0.20, 0.20
assert all(r[3] is None for r in RULES.values()), "the present exit of every strategy here has no stop"


def trade(O, C, side, i0, i1, legs, px, d0):
    """One structure under the present exit and every loss limit -> {version: {...}}, None when it cannot be entered."""
    got = {}
    for v, stop in (("now", None), *STOPS.items()):
        w = B9.walk(O, C, side, i0, i1, stop)
        if w is None or -float(np.dot(side, w[0])) <= 0:
            return None
        q = B9.size(legs, w[0], px, d0)
        credit = -float(np.dot(side, w[0])) * q
        net = B24.option_net(side, w[0], w[1], q)
        got[v] = {"net": net, "worse": B24.option_net(side, w[0], w[1], q, 2), "raw": B24.option_net(side, w[0], w[1], q, 0),
                  "stopped": bool(w[2] < i1), "credit": round(credit, 2), "out": int(w[2])}
    return got


def _cycle(a):
    """Every RULES trade of one expiry (batch 9's job tuple; batch 24's `_cycle` with the loss limits instead of its trails)."""
    data_dir, expiry, days, spot_c, _spot_o, vix, _trend, week_last = a
    import pandas as pd
    f = pd.read_parquet(os.path.join(data_dir, "options", "NIFTY", expiry + ".parquet"),
                        columns=["timestamp", "open", "close", "trading_day", "strike", "option_type"])
    f = f[f.trading_day.isin(days)].drop_duplicates(subset=["timestamp", "strike", "option_type"])
    m = E.minute_of(f.timestamp)
    di = f.trading_day.map({d: i for i, d in enumerate(days)}).to_numpy()
    ok = (m >= 0) & (m < NM)
    f, at = f[ok], (di * NM + m)[ok]
    grp = f.groupby(["strike", "option_type"]).indices
    op, cl = f["open"].to_numpy(float), f["close"].to_numpy(float)
    L, out = len(days) - 1, []
    weeks = [i for i in range(L) if week_last[i]]
    for s, (when, hhmm, kind, _stop) in RULES.items():
        i = (0 if L else -1) if when == "first" else (weeks[-1] if weeks else -1)
        m0 = E.mins(hhmm)
        if i < 0 or not np.isfinite(spot_c[i][m0 - 1]) or vix[i] is None:
            continue
        px, d0 = float(spot_c[i][m0 - 1]), date.fromisoformat(days[i])
        legs = B24.legs_of(kind, px, px * vix[i] / 100 * math.sqrt((date.fromisoformat(expiry) - d0).days / 365))
        if any((k, t) not in grp for k, t, _sg in legs):
            continue
        O, C = np.full((2, len(legs), NM * len(days)), np.nan)
        for j, (k, t, _sg) in enumerate(legs):
            O[j, at[grp[k, t]]], C[j, at[grp[k, t]]] = op[grp[k, t]], cl[grp[k, t]]
        got = trade(O, C, np.array([x[2] for x in legs], float), i * NM + m0, L * NM + B9.OUT, legs, px, d0)
        if got is not None:
            out.append((s, "NIFTY", days[i], got))
    return out


# --------------------------------------------------------------------------------------------------------------------------- the judge
def drawdown(x):
    eq = np.concatenate([[0.0], np.cumsum(x)])
    return float((np.maximum.accumulate(eq) - eq).max())


def shape(rows, v, key="net"):
    x = [g[v][key] for *_r, g in sorted(rows, key=lambda r: r[2])]
    up, dn = sum(z for z in x if z > 0), -sum(z for z in x if z < 0)
    return {"trades": len(x), "net": round(sum(x)), "pf": round(up / dn, 2) if dn else None,
            "win": round(sum(z > 0 for z in x) / len(x), 3) if x else None, "worst": round(min(x)) if x else 0,
            "drawdown": round(drawdown(x))}


def within(net_v, net_now):
    return net_v >= net_now - PRICE * abs(net_now)


def judge(rows, v, sess):
    """One loss limit against the present exit on one strategy's rows (entry day = the row's day)."""
    rows = sorted(rows, key=lambda r: r[2])
    mid, cut = sess[int(len(sess) * 0.35)], sess[int(len(sess) * 0.70)]
    d = {day: g[v]["net"] - g["now"]["net"] for _s, _y, day, g in rows}
    h1, h2 = sum(x for k, x in d.items() if k < mid), sum(x for k, x in d.items() if mid <= k < cut)
    disc = np.array([x for k, x in d.items() if k < cut])
    sd = disc.std(ddof=1) if len(disc) > 1 else 0.0
    t = float(disc.mean() / (sd / math.sqrt(len(disc)))) if sd > 0 else 0.0
    D, F = [r for r in rows if r[2] < cut], [r for r in rows if r[2] >= cut]
    dv, dn = shape(D, v), shape(D, "now")
    stopped = [g for *_r, g in rows if g[v]["stopped"]]
    years = {}
    for k, x in d.items():
        years[k[:4]] = years.get(k[:4], 0.0) + x
    r = {**shape(rows, v), "gain": round(sum(d.values())), "h1": round(h1), "h2": round(h2), "t": round(t, 2),
         "net_worse": round(sum(g[v]["worse"] for *_r, g in rows)), "net_raw": round(sum(g[v]["raw"] for *_r, g in rows)),
         "gain_worse": round(sum(g[v]["worse"] - g["now"]["worse"] for *_r, g in rows)),
         "stopped": len(stopped), "stopped_too_early": int(sum(g["now"]["net"] > g[v]["net"] for g in stopped)),
         "worst_stop_in_credits": round(max((-g[v]["net"] / g[v]["credit"] for g in stopped), default=0.0), 2),
         "years": {k: round(x) for k, x in years.items()}, "discovery": dv,
         "earn_screen": bool(h1 > 0 and h2 > 0 and t >= T_MIN),
         "guard_screen": bool(dn["worst"] < 0 and dv["worst"] >= (1 - WORST_CUT) * dn["worst"]
                              and dv["drawdown"] <= (1 - DD_CUT) * dn["drawdown"] and within(dv["net"], dn["net"])),
         "earns": False, "guards": False}
    if r["earn_screen"] or r["guard_screen"]:                        # FINAL: one look, only for these
        fv, fn = shape(F, v), shape(F, "now")
        r["final"] = {"version": fv, "now": fn, "gain": fv["net"] - fn["net"]}
        if r["earn_screen"]:
            r["earns"] = bool(fv["net"] > fn["net"] and fv["net"] > 0 and r["gain_worse"] > 0)
        if r["guard_screen"]:
            r["guards"] = bool(fv["worst"] >= fn["worst"] and fv["drawdown"] <= fn["drawdown"]
                               and within(r["net_worse"], sum(g["now"]["worse"] for *_r, g in rows)))
    return r


def evaluate(rows, sess):
    rep = {}
    for s in RULES:
        rs = [r for r in rows if r[0] == s]
        if not rs:
            continue
        vs = {v: judge(rs, v, sess) for v in STOPS}
        ok = [v for v in vs if vs[v]["earns"]] or [v for v in vs if vs[v]["guards"]]
        now = shape(rs, "now")
        now.update(net_worse=round(sum(g["now"]["worse"] for *_r, g in rs)), net_raw=round(sum(g["now"]["raw"] for *_r, g in rs)),
                   discovery=shape([r for r in rs if r[2] < sess[int(len(sess) * 0.70)]], "now"))
        rep[s] = {"now": now, "versions": vs, "take": max(ok, key=lambda v: vs[v]["discovery"]["net"]) if ok else None}
    return {"n_trials": N_LAB + N_STUDY, "sessions": [sess[0], sess[int(len(sess) * 0.70)], sess[-1], len(sess)],
            "take": {s: r["take"] for s, r in rep.items() if r["take"]}, "strategies": rep}


def run(opt_dir, vix_path, jobs=4):
    sess, cycles = B9.jobs_of(opt_dir, vix_path)
    with mp.Pool(jobs) as pool:
        rows = [r for g in pool.map(_cycle, cycles, 4) for r in g]
    return evaluate(rows, sess), rows


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    opt = {}
    for k in ("--out", "--jobs"):
        if k in argv:
            i = argv.index(k)
            opt[k] = argv[i + 1]
            del argv[i:i + 2]
    opt_dir, vix_path = argv
    rep, rows = run(opt_dir, vix_path, int(opt.get("--jobs", 4)))
    print(json.dumps(rep, indent=1))
    if "--out" in opt:
        json.dump({"report": rep, "rows": rows}, open(opt["--out"], "w"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
