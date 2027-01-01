"""
stratlab/regular_batch51.py - regular batch 51 (the owner's own request of Dec 2026, asked again on 1 Jan 2027: "Find more you can do"): when NOT to
sell options. Research only: nothing here trades, no agent reads it.

QUESTION  the app's option sellers lose together on few days. Are those days the ones after a jump of India VIX, or those on which options are
          cheap against the market's real moves, so that leaving them out pays?
DATA      NIFTY / SENSEX index and option 1-minute bars (24 May 2021 .. 2 Jul 2026 / SENSEX as batch 24), daily India VIX.
GROUPS    HELD    vrp_winged, opt_ic2510, opt_wcfri with today's loss limits (batch 27's rows), less the entries that the app's VIX brake already skips
          EXPIRY  the eleven NIFTY and SENSEX expiry-day sellers of batch 24 (`now`), its studies' size, all together
SEEN      every strategy's own result; the VIX brake (+25 % over 5 sessions) on the HELD group and on some expiry-day structures (batch 2).
PRE-REGISTERED (fixed in this file and committed before any result was computed; do not tune to results). A day's entries are skipped when
  JUMP1    India VIX's last close before the day is at least 10 % above the close before it
  JUMP5    the app's brake: more than 25 % above the close 5 sessions earlier (EXPIRY only)
  CHEAP    NIFTY's own volatility of the last 10 closes (yearly, close to close, root of the mean square) is above India VIX's last close
  => N_STUDY = 2 + 1 + 2 = 5: N = 351,373 + 5 = 351,378.
JUDGING   gain = minus the money of the skipped entries, by entry day. DISCOVERY = the first 70 % of NIFTY's sessions. Screen: at least 15 skipped
          entry days, gain > 0 in both halves, and at most 5 % of 10,000 random choices of as many of the group's entry days gain as much.
          FINAL (one look, only after the screen): gain > 0. Over all: gain > 0 before the assumed slippage too (a filter that only saves
          slippage is no filter), the deepest fall not larger, gain > 0 without the best skipped day.
          A pass is a guard to be offered, switched off; nothing is PROVEN.

    cd algotrader_v4
    python -m stratlab.regular_batch51 <hf data dir> <vix.json> [--out report.json]
"""
from __future__ import annotations

import bisect
import json
import math
import multiprocessing as mp
import os
import sys

import numpy as np

from . import regular_adaptive as A
from . import regular_batch2 as B2
from . import regular_batch9 as B9
from . import regular_batch24 as B24
from . import regular_batch27 as B27
from . import regular_batch49 as B49
from . import regular_sensex as SX

N_LAB, N_STUDY = 351373, 5
TRIALS = (("HELD", "JUMP1"), ("HELD", "CHEAP"), ("EXPIRY", "JUMP1"), ("EXPIRY", "JUMP5"), ("EXPIRY", "CHEAP"))
JUMP, WIN, MIN_DAYS, LUCK, DRAWS, SEED = 0.10, 10, 15, 0.05, 10000, 51
EXPIRY = {y: {s: r[1] for s, r in rules.items() if r[0] == "exp"} for y, rules in B24.DAY_RULES.items()}


def expiry_part(a):
    """Every expiry-day trade of a run of expiries -> [(strategy, day, {net, worse, raw})]. raw = 2 x net - worse: the haircut is linear."""
    data_dir, sym, expiries, before = a
    out = []
    for d in B24.option_days(data_dir, sym, expiries, before):
        if d.dte or (sym == "SENSEX" and (np.isfinite(d.spot["c"]).sum() < 300 or not np.isfinite(d.spot["o"][0]))):
            continue
        for s, fn in EXPIRY[sym].items():
            try:
                t = SX.two(fn, d)
            except (KeyError, IndexError, ValueError, TypeError):
                t = None
            if t:
                out.append((s, d.day, {"net": t["net"], "worse": t["net_2x"], "raw": 2 * t["net"] - t["net_2x"]}))
    return out


def held_part(job):
    return [(s, day, {k: g[B49.LIVE[s]][k] for k in ("net", "worse", "raw")}) for s, _y, day, g in B27._cycle(job) if s in B49.LIVE]


def skips(day, vd, vix, sess, close):
    """{filter: True / False / None (too little history)}; everything from closes before `day`."""
    i, j = bisect.bisect_left(vd, day), bisect.bisect_left(sess, day)
    now, prev = (vix[vd[i - 1]], vix[vd[i - 2]]) if i >= 2 else (None, None)
    c = close[j - WIN - 1:j] if j > WIN else []
    rv = math.sqrt(sum(math.log(b / a) ** 2 for a, b in zip(c, c[1:])) / WIN * 252) * 100 if len(c) == WIN + 1 else None
    return {"JUMP1": None if now is None else now / prev - 1 >= JUMP, "JUMP5": B2.vix_brake(vd, vix, day),
            "CHEAP": None if now is None or rv is None else rv > now}


def by_day(rows, k):
    d = {}
    for _s, day, g in rows:
        d[day] = d.get(day, 0.0) + g[k]
    return d


def judge(rows, mark, f, mid, cut):
    D, raw = by_day(rows, "net"), by_day(rows, "raw")
    days = sorted(D)
    sk = [d for d in days if mark[d][f]]
    x, gone = np.array([D[d] for d in days]), np.array([bool(mark[d][f]) for d in days])
    disc = np.array([d < cut for d in days])
    h = [-sum(D[d] for d in sk if d < mid), -sum(D[d] for d in sk if mid <= d < cut)]
    n, pool = int((gone & disc).sum()), x[disc]
    rng = np.random.default_rng(SEED)
    luck = float(np.mean([-pool[rng.choice(len(pool), n, replace=False)].sum() >= sum(h) for _ in range(DRAWS)])) if n else 1.0
    years = {}
    for d in sk:
        years[d[:4]] = round(years.get(d[:4], 0) - D[d])
    R = {"entry_days": len(days), "skipped": len(sk), "skipped_disc": n, "lost_days_skipped": int((x[gone] < 0).sum()), "net": round(float(x.sum())),
         "net_with": round(float(x[~gone].sum())), "fall": round(B27.drawdown(x)), "fall_with": round(B27.drawdown(np.where(gone, 0.0, x))),
         "worst": round(float(x.min())), "worst_with": round(float(x[~gone].min())), "gain_halves": [round(z) for z in h], "luck": round(luck, 3),
         "gain_raw": round(-sum(raw[d] for d in sk)), "gain_without_best_day": round(-sum(D[d] for d in sk) + min((D[d] for d in sk), default=0)),
         "gain_years": years, "screen": bool(n >= MIN_DAYS and min(h) > 0 and luck <= LUCK), "passes": False}
    if R["screen"]:
        R["final_gain"] = round(-sum(D[d] for d in sk if d >= cut))
        R["passes"] = bool(R["final_gain"] > 0 and R["gain_raw"] > 0 and R["fall_with"] <= R["fall"] and R["gain_without_best_day"] > 0)
    return R


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    out = None
    if "--out" in argv:
        i = argv.index("--out")
        out = argv[i + 1]
        del argv[i:i + 2]
    data, vix_path = argv
    parts = []
    for y in EXPIRY:
        ex = sorted(f[:-8] for f in os.listdir(os.path.join(data, "options", y)) if f.endswith(".parquet"))
        parts += [(data, y, ex[i:i + 12], ex[i - 1] if i else "") for i in range(0, len(ex), 12)]
    sess, cycles = B9.jobs_of(data, vix_path)
    with mp.Pool(3) as pool:
        a, b = pool.map_async(expiry_part, parts, 1), pool.map_async(held_part, cycles, 4)
        rows = {"EXPIRY": [r for g in a.get() for r in g], "HELD": [r for g in b.get() for r in g]}
    import pandas as pd
    ix = pd.read_parquet(os.path.join(data, "index", "NIFTY.parquet")).sort_values("timestamp")
    last = ix.groupby("trading_day")["close"].last()
    vix = A.load_vix(vix_path)
    vd, close = sorted(vix), [float(last[d]) for d in sess]
    mark = {d: skips(d, vd, vix, sess, close) for g in rows.values() for _s, d, _n in g}
    rows["HELD"] = [r for r in rows["HELD"] if not mark[r[1]]["JUMP5"]]
    mid, cut = sess[int(len(sess) * 0.35)], sess[int(len(sess) * 0.70)]
    for g, rs in rows.items():
        c = {}
        for s, _d, _n in rs:
            c[s] = c.get(s, 0) + 1
        print(g, c)
    rep = {f"{g}/{f}": judge(rows[g], mark, f, mid, cut) for g, f in TRIALS}
    for k, v in rep.items():
        print(k, json.dumps(v))
    if out:
        with open(out, "w") as fh:
            json.dump({"report": rep, "rows": rows, "mark": mark}, fh)
    return 0


if __name__ == "__main__":
    sys.exit(main())
