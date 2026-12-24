"""
stratlab/regular_sensex.py - regular batch 11: SENSEX weekly options (owner's request 24 Dec 2026, after SENSEX fell ~850
points from its open on an expiry day and no agent traded it). Research only: nothing here trades, no agent reads it.

DATA    regular_opt_engine's source (Hugging Face, not committed): SENSEX index and front-expiry option 1-minute bars,
        Aug 2023 -> 2 Jul 2026, 148 files, 144 with their own expiry session (Fri, then Tue, then Thu). Checked BEFORE any
        rule ran: ATM bars complete on expiry days, closes within 1 % of a second public source on > 98 % of bars. A session
        needs >= 300 index bars. The later months (3 Jul 2026 ->) are not in it; 24 Dec 2026 is NOT in the test.
PRE-REGISTERED (fixed in this file and committed before any result was computed; do not tune to results).
  s = index close of the bar before the entry minute. Strikes on the 100-point grid. x = s / 09:15 open - 1.
  A. the live NIFTY expiry agents' rules unchanged, on SENSEX's expiry day (same functions; percent strikes):
     A_STR50 (09:20 ATM straddle, 50 % leg stops) / A_COST50 / A_RE1230 / A_1030 (30 %) / A_1200 (40 %) / A_1430 (40 %) /
     A_COMB30 / A_ICWIDE (1 % / 2 % condor) / A_JADE (put -1 %, call spread +0.5 %; the call wing 0.4 % wide, NIFTY's 100
     points in percent)
  B. FOLLOW a move on expiry day: at 09:45 / 10:15 / 11:15, when |x| >= 0.4 %, held to 15:15:
     F_CS_t   sell the ATM credit spread against the move (down: sell the call, buy the call 0.8 % away); closed when the
              loss reaches 100 % of the credit
     F_DS_t   buy the ATM option in the move's direction, sell the one 0.8 % further (debit spread), no stop
     F_BUY_t  buy the ATM option in the move's direction, no stop
  C. the 10:15 follow rules on EVERY session with the front expiry: F_CS_1015-all / F_DS_1015-all / F_BUY_1015-all
  D. R_CS_1015: the opposite, sell the ATM credit spread WITH the 10:15 move (a bet that it reverses), expiry day
  => 9 + 9 + 3 + 1 = 22 on SENSEX. The 13 rules of B, C, D are also run unchanged on NIFTY (2021-05 .. 2026-07, 50-point
     grid) as a replication check => N_STUDY = 35.
FILLS   the engine's: bar open +- max(Rs 0.05, 1 %), stops as documented there, costs per leg "option". SIZE the engine's:
        Rs 5 L margin (selling), Rs 1 L of maximum loss (credit spreads, condor), Rs 1 L of premium of the long leg (B's
        purchases); lot 10 before Dec 2024, then 20; at most 1,000 units a leg.
JUDGE   regular_options.judge with the calendar of the rule's own days (expiry sessions for "exp", all for "all"): DISCOVERY =
        first 70 %, net > 0 in both halves, PF >= 1.15; one FINAL look for screen passers. The lab's minimum of 150
        discovery trades is impossible on 144 expiry days: here >= 40 for "exp", 150 for "all". A pass is therefore WEAKER
        evidence than the NIFTY studies' and is labelled "short history".
PASSES  screen; FINAL net > 0 and PF >= 1.10; half the years positive; FINAL net > 0 with the haircut doubled and without its 3
        best trades; B, C, D also net > 0 on NIFTY.
ADD     of passers whose daily nets correlate >= 0.70 only the one with the highest FINAL PF.
PROVEN  additionally DSR >= 0.95 at N = 350,832 (after regular_batch10) + 35.
KNOWN LIMITS: 144 expiry days; three expiry weekdays; SENSEX volume was thin on ordinary days before 2025 (family C); the app has
no BSE option support (instruments, quotes, square-off), so an ADD needs that built first.

    cd algotrader_v4
    python -m stratlab.regular_sensex <hf data dir> [--out report.json] [--jobs 4]
"""
from __future__ import annotations

import json
import multiprocessing as mp
import sys
from datetime import date

import numpy as np

from . import regular_batch2 as B2
from . import regular_opt_engine as E
from . import regular_options as RO
from . import regular_options2 as R2

N_LAB = 350832
SYM = "SENSEX"
E.STEP.setdefault(SYM, 100)
E.LOTS.setdefault(SYM, ((date(2000, 1, 1), 10), (date(2024, 12, 1), 20)))
E.MAX_UNITS.setdefault(SYM, 1000)
M = E.mins
OUT = M("15:15")
MOVE, WIDTH = 0.004, 0.008
MIN_DISC = {"exp": 40, "all": 150}
FINAL_PF, CORR_MAX = 1.10, 0.70
CHAIN = {"SENSEX": 27, "NIFTY": 16}


def move_side(d, t):
    """+1 / -1 when the index is >= 0.4 % above / below its 09:15 open at minute t (bars before t only), else 0."""
    x = E.spot_at(d, t) / float(d.spot["o"][0]) - 1
    return 0 if not abs(x) >= MOVE else (1 if x > 0 else -1)


def _wing(d, k, side):
    st = E.STEP[d.sym]
    return int(k + side * max(1, round(WIDTH * k / st)) * st)


def f_plan(d, kind, t):
    s = move_side(d, t)
    if not s:
        return None
    k = E.atm(d, t)
    if kind in ("CS", "RCS"):
        b = -s if kind == "CS" else s                          # the option sold: call after a fall (CS), put (RCS)
        typ = "CE" if b > 0 else "PE"
        return E.Plan(t, OUT, [E.Leg(k, typ, -1), E.Leg(_wing(d, k, b), typ, 1)], sizing="defined", comb_stop=1.0)
    typ = "CE" if s > 0 else "PE"
    legs = [E.Leg(k, typ, 1)] + ([E.Leg(_wing(d, k, s), typ, -1)] if kind == "DS" else [])
    return E.Plan(t, OUT, legs, sizing="buy")


def follow(kind, hhmm):
    def run(d):
        p = f_plan(d, kind, M(hhmm))
        return None if p is None else E.simulate(d, p)
    return run


def s_jade(d):
    st = E.STEP[d.sym]
    p = B2.p_jade(d)
    c = p.legs[1].strike
    p.legs[2].strike = c + max(1, round(0.004 * c / st)) * st
    return E.simulate(d, p)


A_RULES = {"A_STR50": RO.s_str("09:20", 0.50), "A_COST50": RO.s_strcost(0.50), "A_RE1230": RO.s_strre1230,
           "A_1030": RO.s_str("10:30", 0.30), "A_1200": RO.s_str("12:00", 0.40), "A_1430": RO.s_str("14:30", 0.40),
           "A_COMB30": R2.s_strcombsl30, "A_ICWIDE": B2.strat("IC_WIDE"), "A_JADE": s_jade}
MOVES = {**{f"F_{k}_{t.replace(':', '')}": (follow(k, t), "exp") for k in ("CS", "DS", "BUY")
            for t in ("09:45", "10:15", "11:15")},
         **{f"F_{k}_1015-all": (follow(k, "10:15"), "all") for k in ("CS", "DS", "BUY")},
         "R_CS_1015": (follow("RCS", "10:15"), "exp")}
VARIANTS = {**{k: (f, "exp") for k, f in A_RULES.items()}, **MOVES}
N_STUDY = len(VARIANTS) + len(MOVES)


def two(fn, d):
    """The trade and its net with the haircut doubled (None, None without one)."""
    t = fn(d)
    if t is None:
        return None
    one = E.haircut
    try:
        E.haircut = lambda px: 2 * one(px)
        t["net_2x"] = fn(d)["net"]
    finally:
        E.haircut = one
    return t


def work(a):
    """One worker's share: every (part)-th session of a symbol."""
    data_dir, sym, part, parts = a
    rules = VARIANTS if sym == SYM else MOVES
    out, days = {v: [] for v in rules}, []
    for i, d in enumerate(E.iter_days(data_dir, sym, CHAIN[sym])):
        if i % parts != part or np.isfinite(d.spot["c"]).sum() < 300 or not np.isfinite(d.spot["o"][0]):
            continue
        days.append((d.day, d.dte == 0))
        for v, (fn, when) in rules.items():
            if when == "all" or d.dte == 0:
                t = two(fn, d)
                if t:
                    out[v].append(t)
    return sym, days, out


def evaluate(days, tr, nifty):
    """days: [(session, is expiry)] of SENSEX; tr / nifty: {variant: [trade]}."""
    RO.N_LAB, RO.N_STUDY = N_LAB, N_STUDY
    cal = {"all": [d for d, _e in days], "exp": [d for d, e in days if e]}
    vs = {w: B2._var_sr({v: tr[v] for v in VARIANTS if VARIANTS[v][1] == w}, cal[w]) for w in cal}
    old, res = RO.P.SCREEN_MIN_TRADES, []
    try:
        for v, (_f, w) in VARIANTS.items():
            RO.P.SCREEN_MIN_TRADES = {**old, "intraday": MIN_DISC[w]}
            ts = tr[v]
            r = RO.judge(v, ts, cal[w], vs[w])
            r["years_ok"], r["gross"] = B2.year_ok(ts), round(sum(t["gross"] for t in ts))
            n = nifty.get(v)
            r["nifty"] = None if n is None else {"trades": len(n), "net": round(sum(t["net"] for t in n)),
                                                 "pf": round(E.pf(n), 3)}
            r["passes"] = False
            if r["screen"]:
                fin = [t for t in ts if t["entry_date"] >= cal[w][int(len(cal[w]) * RO.P.DISCOVERY_FRAC)]]
                r["final_2x"] = round(sum(t["net_2x"] for t in fin))
                r["final_no_best3"] = round(sum(sorted(t["net"] for t in fin)[:-3]))
                r["passes"] = bool(r["final"]["net"] > 0 and r["final"]["pf"] >= FINAL_PF and r["years_ok"]
                                   and r["final_2x"] > 0 and r["final_no_best3"] > 0
                                   and (n is None or r["nifty"]["net"] > 0))
            r["proven"] = bool(r["proven"] and r["passes"])
            res.append(r)
    finally:
        RO.P.SCREEN_MIN_TRADES = old
    add = []
    for r in sorted((r for r in res if r["passes"]), key=lambda r: -r["final"]["pf"]):
        if all((R2.corr(tr[r["id"]], tr[k], cal["all"]) or 0) < CORR_MAX for k in add):
            add.append(r["id"])
    return {"n_trials": N_LAB + N_STUDY, "sessions": len(cal["all"]), "expiries": len(cal["exp"]), "first": cal["all"][0],
            "last": cal["all"][-1], "final_from": cal["exp"][int(len(cal["exp"]) * RO.P.DISCOVERY_FRAC)],
            "passes": [r["id"] for r in res if r["passes"]], "add": add, "results": res}


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    opt = {}
    for k in ("--out", "--jobs"):
        if k in argv:
            i = argv.index(k)
            opt[k] = argv[i + 1]
            del argv[i:i + 2]
    n = int(opt.get("--jobs", 4))
    got = {SYM: ([], {v: [] for v in VARIANTS}), "NIFTY": ([], {v: [] for v in MOVES})}
    with mp.Pool(n) as pool:
        for sym, days, out in pool.imap_unordered(work, [(argv[0], s, i, n) for s in got for i in range(n)]):
            got[sym][0].extend(days)
            for v, ts in out.items():
                got[sym][1][v].extend(ts)
    for days, tr in got.values():
        days.sort()
        for ts in tr.values():
            ts.sort(key=lambda t: t["entry_date"])
    rep = evaluate(got[SYM][0], got[SYM][1], got["NIFTY"][1])
    if "--out" in opt:
        with open(opt["--out"], "w") as f:
            json.dump({"report": rep, "trades": got[SYM][1], "nifty": got["NIFTY"][1]}, f, default=str)
    print({k: v for k, v in rep.items() if k != "results"})
    for r in rep["results"]:
        print(r["id"], "n", r["trades"], "net", round(r["net"]), "pf", r["pf"], "disc", r["disc"], "screen", r["screen"],
              "final", r["final"], "2x", r.get("final_2x"), "nb3", r.get("final_no_best3"), "worst", r["worst_day"], "yrs",
              r["by_year"], "nifty", r["nifty"], "PASS" if r["passes"] else "", "dsr", r["dsr"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
