"""
stratlab/regular_sensex2.py - regular batch 12: the rest of the NIFTY option rules that worked, on SENSEX (owner's request
24 Dec 2026: find more like the two SENSEX straddles). Research only: nothing here trades, no agent reads it.

DATA    regular_sensex.py's (SENSEX 1-minute index and front-expiry option bars, Aug 2023 .. 2 Jul 2026, 144 expiry days) and
        India VIX daily closes (Yahoo) for the strangles' strikes. Not committed.
PRE-REGISTERED (fixed in this file and committed before any result was computed; do not tune to results). The rules are the
NIFTY studies' own functions, unchanged except for the 100-point grid, the lot (10, 20 from Dec 2024) and the 1,000-unit cap:
  PREM30          regular_batch4 PREM10: 09:20 sell the OTM CE + PE priced nearest Rs 30 (NIFTY's Rs 10 x the index levels'
                  ratio, about 3.3), out 15:15, expiry day
  PREM30_SL100    the same with 100 % leg stops (opt_prem10's rule)
  STRG05_SL50     regular_batch4: 09:20 sell the 0.5 % OTM strangle, 50 % leg stops, out 15:15, expiry day
  STRG05_SL50-t1  the same on the session before expiry
  SELL_ST_30      regular_intraday_tf: sell the ATM option with the 30-minute Supertrend, 30 % stop, every session (opt_st30_sell)
  ON_STG_T1       regular_batch9: 1 sd strangle sold 15:15 the day before expiry, bought back 09:20
  NK_K1 .. NK_K4  regular_batch9: 1 sd strangle sold 10:20, 1 .. 4 sessions before expiry, to 15:15 on expiry, out at a loss of
                  100 % of the credit (NK_K2 / NK_K3 are opt_strangle_k2 / _k3)
  => N_STUDY = 10; N = 350,867 + 10 = 350,877.
JUDGE   regular_sensex's: DISCOVERY = first 70 % of the rule's own days (all sessions for SELL_ST_30 and the multi-day rules),
        net > 0 in both halves, PF >= 1.15, >= 40 trades (100 for SELL_ST_30: it trades 28 % of NIFTY sessions, so 150 cannot be reached here); one FINAL look: net > 0, PF >= 1.10; half the
        years positive; FINAL net > 0 with the haircut doubled and without its 3 best trades. A pass is "short history".
ADD     of passers: net per ISO week correlated < 0.70 with SENSEX A_1030 and A_1200 and with the SAME rule on NIFTY (the
        same weeks; the two indexes move together, so a NIFTY copy is not a new bet); among passers >= 0.70 only the highest
        FINAL PF.
KNOWN LIMITS: as regular_sensex; NIFTY passed PREM10_SL100, SELL_ST_30, ON_STG_T1, NK_K2 and NK_K3 before this was written.

    python -m stratlab.regular_sensex2 <hf data dir> <vix yahoo.json> [--out report.json] [--jobs 4]
"""
from __future__ import annotations

import json
import multiprocessing as mp
import os
import sys
import tempfile
from collections import defaultdict
from datetime import date

import numpy as np

from . import regular_batch2 as B2
from . import regular_batch4 as B4
from . import regular_batch9 as B9
from . import regular_intraday_tf as RIT
from . import regular_opt_engine as E
from . import regular_options as RO
from . import regular_sensex as RS

N_LAB = 350867
SYM = "SENSEX"
B4.PREM_FAR.setdefault(SYM, 30.0)
DAY = {"PREM30": ("exp", lambda d: B4._run(d, B4.p_prem10(d))),
       "PREM30_SL100": ("exp", lambda d: B4._run(d, B4.p_prem10(d, stop=1.0))),
       "STRG05_SL50": ("exp", lambda d: B4._run(d, B4.p_strg05(d))),
       "STRG05_SL50-t1": ("t1", lambda d: B4._run(d, B4.p_strg05(d))),
       "SELL_ST_30": ("all", lambda d: RIT.trade_day(d, "ST", 30, "sell"))}
MULTI = ("ON_STG_T1", "NK_K1", "NK_K2", "NK_K3", "NK_K4")
REFS = {"A_1030": RS.A_RULES["A_1030"], "A_1200": RS.A_RULES["A_1200"]}
N_STUDY = len(DAY) + len(MULTI)
MIN_DISC = {"exp": 40, "t1": 40, "multi": 40, "all": 100}


def day_work(a):
    """Every part-th session: the same-day rules (and, on SENSEX, the two reference straddles)."""
    data_dir, sym, part, parts = a
    out, days, held = defaultdict(list), [], None
    for i, d in enumerate(E.iter_days(data_dir, sym, RS.CHAIN[sym])):
        if i % parts != part or np.isfinite(d.spot["c"]).sum() < 300 or not np.isfinite(d.spot["o"][0]):
            continue
        days.append((d.day, d.expiry))
        for v, (when, fn) in {**DAY, **({k: ("exp", f) for k, f in REFS.items()} if sym == SYM else {})}.items():
            if when == "exp" and d.dte != 0 or when == "t1" and d.dte == 0:
                continue
            try:
                t = RS.two(fn, d)
            except (KeyError, IndexError, ValueError, TypeError):
                t = None
            if t:
                out[v].append(t)
    return days, dict(out)


def multi(data_dir, vix_path, sym, jobs):
    """regular_batch9's cycles on `sym`: SENSEX's files, grid, lots and cap are put where its NIFTY code looks for them."""
    old = B9.STEP, E.LOTS["NIFTY"], E.MAX_UNITS["NIFTY"]
    with tempfile.TemporaryDirectory() as tmp:
        for k in ("index", "options"):
            os.mkdir(os.path.join(tmp, k))
        src = os.path.abspath(data_dir)
        os.symlink(os.path.join(src, "index", f"{sym}.parquet"), os.path.join(tmp, "index", "NIFTY.parquet"))
        os.symlink(os.path.join(src, "options", sym), os.path.join(tmp, "options", "NIFTY"))
        try:
            B9.STEP, E.LOTS["NIFTY"], E.MAX_UNITS["NIFTY"] = E.STEP[sym], E.LOTS[sym], E.MAX_UNITS[sym]
            sess, js = B9.jobs_of(tmp, vix_path)
            tr = {v: [] for v in MULTI}
            with mp.get_context("fork").Pool(jobs) as pool:        # forked: the workers see the values set above
                for r in pool.imap(B9.cycle, js, chunksize=4):
                    for v in MULTI:
                        tr[v].extend(r[v])
        finally:
            B9.STEP, E.LOTS["NIFTY"], E.MAX_UNITS["NIFTY"] = old
    return sess, tr


def week_corr(a, b, first):
    """Correlation of net per ISO week from `first` on (0 in a week without a trade); None when undefined."""
    x, y = ({}, {})
    for ts, z in ((a, x), (b, y)):
        for t in ts:
            if t["entry_date"] >= first:
                w = date.fromisoformat(t["entry_date"]).isocalendar()[:2]
                z[w] = z.get(w, 0.0) + t["net"]
    ws = sorted(set(x) | set(y))
    p, q = (np.array([z.get(w, 0.0) for w in ws]) for z in (x, y))
    return None if len(ws) < 3 or p.std() == 0 or q.std() == 0 else round(float(np.corrcoef(p, q)[0, 1]), 3)


def evaluate(sess, exp, t1, tr, nifty, refs):
    RO.N_LAB, RO.N_STUDY = N_LAB, N_STUDY
    kind = {**{v: w for v, (w, _f) in DAY.items()}, **{v: "multi" for v in MULTI}}
    cal = {"exp": exp, "t1": t1, "all": sess, "multi": sess}
    vs = {w: B2._var_sr({v: tr[v] for v in kind if kind[v] == w}, cal[w]) for w in cal}
    old, res = RO.P.SCREEN_MIN_TRADES, []
    try:
        for v, w in kind.items():
            RO.P.SCREEN_MIN_TRADES = {**old, "intraday": MIN_DISC[w]}
            ts = tr[v]
            r = RO.judge(v, ts, cal[w], vs[w])
            r["years_ok"], r["passes"] = B2.year_ok(ts), False
            r["corr"] = {**{k: week_corr(ts, x, sess[0]) for k, x in refs.items()},
                         "NIFTY": week_corr(ts, nifty[v], sess[0])}
            r["nifty_net"] = round(sum(t["net"] for t in nifty[v] if t["entry_date"] >= sess[0]))
            if r["screen"]:
                fin = [t for t in ts if t["entry_date"] >= cal[w][int(len(cal[w]) * RO.P.DISCOVERY_FRAC)]]
                r["final_2x"] = round(sum(t["net_2x"] for t in fin))
                r["final_no_best3"] = round(sum(sorted(t["net"] for t in fin)[:-3]))
                r["passes"] = bool(r["final"]["net"] > 0 and r["final"]["pf"] >= RS.FINAL_PF and r["years_ok"]
                                   and r["final_2x"] > 0 and r["final_no_best3"] > 0)
            r["same_bet"] = any(c is None or c >= RS.CORR_MAX for c in r["corr"].values())
            r["proven"] = bool(r["proven"] and r["passes"])
            res.append(r)
    finally:
        RO.P.SCREEN_MIN_TRADES = old
    add = []
    for r in sorted((r for r in res if r["passes"] and not r["same_bet"]), key=lambda r: -r["final"]["pf"]):
        if all((week_corr(tr[r["id"]], tr[k], sess[0]) or 0) < RS.CORR_MAX for k in add):
            add.append(r["id"])
    return {"n_trials": N_LAB + N_STUDY, "sessions": len(sess), "expiries": len(exp), "t1": len(t1), "first": sess[0],
            "last": sess[-1], "passes": [r["id"] for r in res if r["passes"]], "add": add, "results": res}


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    opt = {}
    for k in ("--out", "--jobs"):
        if k in argv:
            i = argv.index(k)
            opt[k] = argv[i + 1]
            del argv[i:i + 2]
    n = int(opt.get("--jobs", 4))
    got = {}
    for sym in (SYM, "NIFTY"):
        days, tr = [], defaultdict(list)
        with mp.Pool(n) as pool:
            for ds, out in pool.imap_unordered(day_work, [(argv[0], sym, i, n) for i in range(n)]):
                days.extend(ds)
                for v, ts in out.items():
                    tr[v].extend(ts)
        days.sort()
        sess = [d for d, _e in days]
        before = {sess[i] for i in range(len(days) - 1) if days[i + 1][0] == days[i + 1][1] == days[i][1]}
        tr["STRG05_SL50-t1"] = [t for t in tr["STRG05_SL50-t1"] if t["entry_date"] in before]
        _s, m = multi(argv[0], argv[1], sym, n)
        tr.update(m)
        for ts in tr.values():
            ts.sort(key=lambda t: t["entry_date"])
        got[sym] = sess, [d for d, e in days if d == e], sorted(before), tr
    sess, exp, t1, tr = got[SYM]
    rep = evaluate(sess, exp, t1, tr, got["NIFTY"][3], {k: tr[k] for k in REFS})
    if "--out" in opt:
        with open(opt["--out"], "w") as f:
            json.dump({"report": rep, "trades": tr, "nifty": got["NIFTY"][3]}, f, default=str)
    print({k: v for k, v in rep.items() if k != "results"})
    for r in rep["results"]:
        print(r["id"], "n", r["trades"], "net", round(r["net"]), "pf", r["pf"], "disc", r["disc"], "screen", r["screen"],
              "final", r["final"], "2x", r.get("final_2x"), "nb3", r.get("final_no_best3"), "worst", r["worst_day"], "yrs",
              r["by_year"], "corr", r["corr"], "nifty", r["nifty_net"], "PASS" if r["passes"] else "", "dsr", r["dsr"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
