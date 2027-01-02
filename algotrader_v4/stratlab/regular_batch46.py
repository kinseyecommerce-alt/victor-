"""
stratlab/regular_batch46.py - regular batch 46: MORNING purchase of a CHEAP out-of-the-money index option with a target and a stop
on the option's own price (owner's request 1 Jan 2027, after a video showed a NIFTY call bought at Rs 39 and sold at Rs 60 the same
morning). Research only: nothing here trades, no agent reads it.

DATA    regular_opt_engine's source (Hugging Face, not committed): index and front-expiry option 1-minute bars, NIFTY May 2021 ->
        Jul 2026, SENSEX Aug 2023 -> Jul 2026. EVERY session with >= 300 index bars, the first expiry on or after the session.
        The day of the video is NOT in it.
NEW     against what was tested: the opening-range purchase (regular_options ORB) and the follow purchases (regular_sensex F_BUY)
        buy the AT THE MONEY option and leave on index levels or the clock; batch 38 buys after 11:30 on expiry days only.
PRE-REGISTERED (fixed in this file and committed before any result was computed; do not tune to results).
  option  the out-of-the-money option whose last close is nearest to 0.16 % of the index (Rs 40 at 25,000, the video's price), in
          the signal's direction (up: call, down: put). One purchase a day, at the OPEN of the minute after the signal bar.
  signal  R  the first index close 09:30 .. 10:30 beyond the high / low of 09:15 - 09:29
          C  at 09:30, in the direction of 09:15 - 09:29 when that move is at least 0.1 %
  exit    _T  the option's close at +50 % (sold at the next open) or its low at -30 %, else 15:15
          _H  held to 15:15, no stop
  => 4 rules on NIFTY and on SENSEX, N_STUDY = 8.
FILLS   the engine's: bar open +- max(Rs 0.05, 1 %), costs per leg "option", Rs 1 L of premium, at most one un-sliced order.
        Every rule is also run with no haircut and with 3 x.
JUDGE   regular_options.judge over all sessions: DISCOVERY = first 70 %, net > 0 in both halves, PF >= 1.15, at least 150 trades;
        one FINAL look for screen passers.
PASSES  screen; FINAL net > 0 and PF >= 1.10; half the years positive; FINAL net > 0 with 3 x the slippage and without its 3 best
        trades; the same rule net > 0 on the other index.   PROVEN additionally DSR >= 0.95 at N = 351,346 + 8.

    cd algotrader_v4
    python -m stratlab.regular_batch46 <hf data dir> [--out report.json]
"""
from __future__ import annotations

import json
import multiprocessing as mp
import os
import sys
from datetime import date

import numpy as np

from . import regular_batch2 as B2
from . import regular_batch38 as B38
from . import regular_opt_engine as E
from . import regular_options as RO

N_LAB, SYMS, PARTS = 351346, ("NIFTY", "SENSEX"), 8
M = E.mins
PREMIUM, MIN_MOVE, STOP, TARGET, OUT = 0.0016, 0.001, 0.30, 0.50, M("15:15")
OPEN_BARS, LAST = M("09:30"), M("10:30")
FINAL_PF = 1.10


def days(data_dir, sym, part, parts):
    """Every session of every (part)-th expiry as an engine Day, strikes within 3.5 % of the open."""
    import pandas as pd
    ix = pd.read_parquet(os.path.join(data_dir, "index", f"{sym}.parquet")).drop_duplicates(subset=["timestamp"])
    ix["trading_day"] = ix["trading_day"].astype(str)
    ix["m"] = E.minute_of(ix.timestamp)
    spot = {d: E._arrays(g) for d, g in ix.groupby("trading_day")}
    spot = {d: s for d, s in spot.items() if np.isfinite(s["c"]).sum() >= 300 and np.isfinite(s["o"][0])}
    odir = os.path.join(data_dir, "options", sym)
    exps = sorted(f[:-8] for f in os.listdir(odir) if f.endswith(".parquet"))
    for i in range(part, len(exps), parts):
        e, prev = exps[i], exps[i - 1] if i else "0"
        o = pd.read_parquet(os.path.join(odir, e + ".parquet"),
                            columns=["timestamp", "open", "high", "low", "close", "trading_day", "strike", "option_type"])
        o["trading_day"] = o["trading_day"].astype(str)
        o = o[(o.trading_day > prev) & (o.trading_day <= e)].drop_duplicates(subset=["timestamp", "strike", "option_type"])
        o["m"] = E.minute_of(o.timestamp)
        for d, g in o.groupby("trading_day"):
            if d in spot:
                g = g[(g.strike / spot[d]["o"][0] - 1).abs() <= 0.035]
                yield E.Day(sym, d, e, (date.fromisoformat(e) - date.fromisoformat(d)).days, spot[d],
                            {(int(k), t): E._arrays(x) for (k, t), x in g.groupby(["strike", "option_type"])})


def sig_r(d):
    """(entry minute, side) of the first close beyond the opening range, or None."""
    hi, lo = np.nanmax(d.spot["h"][:OPEN_BARS]), np.nanmin(d.spot["l"][:OPEN_BARS])
    for m in range(OPEN_BARS, LAST + 1):
        c = d.spot["c"][m]
        if c > hi or c < lo:
            return m + 1, 1 if c > hi else -1
    return None


def sig_c(d):
    x = d.spot["c"][OPEN_BARS - 1] / d.spot["o"][0] - 1
    return (OPEN_BARS, 1 if x > 0 else -1) if abs(x) >= MIN_MOVE else None


def buy(sig, target):
    def run(d):
        s = sig(d)
        if s is None:
            return None
        m, side = s
        typ, px = ("CE" if side > 0 else "PE"), E.spot_at(d, m)
        if not px == px:
            return None
        k = E.by_premium(d, typ, m, PREMIUM * px, side_k=px)
        if k is None:
            return None
        t = E.simulate(d, E.Plan(m, OUT, [E.Leg(k, typ, 1, stop=STOP if target else None)], sizing="buy",
                                 comb_target=TARGET if target else None))
        return t and {**t, "side": side, "m": m, "px": float(d.chain[(k, typ)]["o"][m])}
    return run


RULES = {f"{n}_{x}": buy(f, x == "T") for n, f in (("R", sig_r), ("C", sig_c)) for x in "TH"}
N_STUDY = len(RULES) * len(SYMS)


def work(a):
    cal, out = [], {v: [] for v in RULES}
    for d in days(*a):
        cal.append(d.day)
        for v, fn in RULES.items():
            t = B38.one(fn, d)
            if t:
                out[v].append(t)
    return a[1], cal, out


def evaluate(got):
    RO.N_LAB, RO.N_STUDY, res = N_LAB, N_STUDY, {}
    net = lambda ts: sum(t["net"] for t in ts)
    for sym, (cal, tr) in got.items():
        vs, cut = B2._var_sr(tr, cal), cal[int(len(cal) * RO.P.DISCOVERY_FRAC)]
        other = got[SYMS[1 - SYMS.index(sym)]][1]
        for v, ts in tr.items():
            r = RO.judge(v, ts, cal, vs)
            r["years_ok"], r["other"] = B2.year_ok(ts), round(net(other[v]))
            r["cuts"] = {c: round(sum(t["cuts"][c] for t in ts)) for c in B38.CUTS}
            r["passes"] = False
            if r["screen"]:
                fin = [t for t in ts if t["entry_date"] >= cut]
                r["final_3x"] = round(sum(t["cuts"]["3x"] for t in fin))
                r["final_no_best3"] = round(sum(sorted(t["net"] for t in fin)[:-3]))
                r["passes"] = bool(r["final"]["net"] > 0 and r["final"]["pf"] >= FINAL_PF and r["years_ok"] and
                                   r["final_3x"] > 0 and r["final_no_best3"] > 0 and r["other"] > 0)
            r["proven"] = bool(r["proven"] and r["passes"])
            res[f"{sym} {v}"] = r
    return res


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    out = None
    if "--out" in argv:
        i = argv.index("--out")
        out = argv[i + 1]
        del argv[i:i + 2]
    got = {s: ([], {v: [] for v in RULES}) for s in SYMS}
    with mp.Pool(3) as pool:
        for sym, cal, tr in pool.imap_unordered(work, [(argv[0], s, i, PARTS) for s in SYMS for i in range(PARTS)]):
            got[sym][0].extend(cal)
            for v, ts in tr.items():
                got[sym][1][v].extend(ts)
    for sym, (cal, tr) in got.items():
        cal.sort()
        for ts in tr.values():
            ts.sort(key=lambda t: t["entry_date"])
        print(sym, "sessions", len(cal), cal[0], cal[-1])
    res = evaluate(got)
    for k, r in res.items():
        print(k, "n", r["trades"], "win", r["win_rate"], "net", round(r["net"]), "pf", r["pf"], "cuts", r["cuts"], "disc", r["disc"],
              "screen", r["screen"], "final", r["final"], "yrs", r["by_year"], "PASS" if r["passes"] else "", "dsr", r["dsr"])
    if out:
        with open(out, "w") as f:
            json.dump({"results": res, "trades": {s: g[1] for s, g in got.items()}}, f, default=str)
    return 0


if __name__ == "__main__":
    sys.exit(main())
