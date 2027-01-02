"""
stratlab/regular_batch50.py - regular batch 50 (owner, 1 Jan 2027: "Real daily strategies we need to build? You can do find that"): six
published rules that trade (nearly) EVERY day. Research only: nothing here trades, no agent reads it.

IDEAS     Option sellers are reported to earn overnight and not in the session (Journal of Futures Markets 2024, NIFTY options 2017-20; the same is
          known for the S&P 500). Indices are reported to earn most of their return overnight. The last half hour is reported to go on in
          the direction of the first half hour (Gao et al. 2018) or of the day so far (Baltussen et al. 2021).
DATA      batch 9's jobs: NIFTY index and front-expiry option 1-minute bars, 24 May 2021 .. 2 Jul 2026. The index stands in for its future: no basis
          and no roll (overnight holds of a bought future pay a part of the premium, about 0.02 % a night, left out and said in the report).
SEEN      sold straddles / iron flies WITHIN the day on all days lost (README, batches 4, 19); structures held to expiry earn; the overnight
          part alone, and the last half hour, have never been looked at here. No year is unseen.
PRE-REGISTERED (fixed in this file and committed before any result was computed; do not tune to results).
  overnight   sold at 15:20 (bar's open), bought back at 09:20 of the next session, front expiry, never on its expiry day; strikes from the 15:19 close
    ON_STR    the at-the-money call and put            Rs 5 lakh margin, batch 9's sizing
    ON_STG    the call 1 % above and the put 1 % below  the same
    ON_FLY    ON_STR with bought wings 1.5 % away       Rs 1 lakh of maximum loss
  ON_IDX      the index bought at 15:20, sold at 09:20 of the next session, every session, Rs 10 lakh
  LH_F / LH_D index bought or sold at 15:00, closed at 15:25, Rs 10 lakh: direction = 10:00 (LH_F) / 15:00 (LH_D) against yesterday's last close
  fills       options 1 % worse a fill (`worse` 2 %, `raw` 0), index 0.02 % (`worse` 0.05 %, `raw` 0); real costs `option` / `future` always
  => N_STUDY = 6: N = 351,367 + 6 = 351,373.
JUDGING   DISCOVERY = the first 70 % of the sessions. Screen: 150 trades, net > 0 in both halves, profit factor >= 1.10, t >= 2.
          FINAL (one look, only after the screen): net > 0, profit factor >= 1.05; over all: net > 0 at the worse fills, in more than half of the
          calendar years, and without the best 1 % of the trades. Nothing is PROVEN (that would need t of about 4.6 at this N).

    cd algotrader_v4
    python -m stratlab.regular_batch50 <hf data dir> <vix.json> [--out report.json]
"""
from __future__ import annotations

import json
import math
import multiprocessing as mp
import os
import sys
from datetime import date

import costs
import numpy as np

from . import regular_batch9 as B9
from . import regular_batch24 as B24
from . import regular_batch27 as B27
from . import regular_opt_engine as E

N_LAB, N_STUDY = 351367, 6
NM, STEP, MONEY = B24.NM, 50, 1_000_000
M1000, M1500, M1520, M1525, M0920 = (E.mins(x) for x in ("10:00", "15:00", "15:20", "15:25", "09:20"))
OPT, IDX = ("ON_STR", "ON_STG", "ON_FLY"), ("ON_IDX", "LH_F", "LH_D")
FILL = {"net": (1, 0.0002), "worse": (2, 0.0005), "raw": (0, 0.0)}
assert M1525 < NM and "future" in costs._RATES


def near(x):
    return int(math.floor(x / STEP + 0.5)) * STEP


def legs(rule, s):
    if rule == "ON_STG":
        return [(near(s * 1.01), "CE", -1), (near(s * 0.99), "PE", -1)]
    k = near(s)
    out = [(k, "CE", -1), (k, "PE", -1)]
    w = near(round(k * 0.015, 6))                                    # both wings equally far away
    return out if rule == "ON_STR" else out + [(k + w, "CE", 1), (k - w, "PE", 1)]


def one(job):
    """Every overnight option trade of one expiry -> [(rule, entry day, {net, worse, raw})], and the sessions that had a next session."""
    data_dir, expiry, days, spot_c = job[:4]
    import pandas as pd
    f = pd.read_parquet(os.path.join(data_dir, "options", "NIFTY", expiry + ".parquet"),
                        columns=["timestamp", "open", "close", "trading_day", "strike", "option_type"])
    f = f[f.trading_day.isin(days)].drop_duplicates(subset=["timestamp", "strike", "option_type"])
    m, di = E.minute_of(f.timestamp), f.trading_day.map({d: i for i, d in enumerate(days)}).to_numpy()
    ok = (m >= 0) & (m < NM)
    f, at = f[ok], (di * NM + m)[ok]
    grp = f.groupby(["strike", "option_type"]).indices
    op, cl, out = f["open"].to_numpy(float), f["close"].to_numpy(float), []
    for i in range(len(days) - 1):
        s = spot_c[i][M1520 - 1]
        if not np.isfinite(s):
            continue
        for r in OPT:
            lg = legs(r, float(s))
            if any((k, t) not in grp for k, t, _sg in lg):
                continue
            O, C = np.full((2, len(lg), NM * len(days)), np.nan)
            for j, (k, t, _sg) in enumerate(lg):
                O[j, at[grp[k, t]]], C[j, at[grp[k, t]]] = op[grp[k, t]], cl[grp[k, t]]
            side = np.array([x[2] for x in lg], float)
            w = B9.walk(O, C, side, i * NM + M1520, (i + 1) * NM + M0920)
            if w is None or -float(np.dot(side, w[0])) <= 0:
                continue
            q = B9.size(lg, w[0], float(s), date.fromisoformat(days[i]))
            out.append((r, days[i], {k: B24.option_net(side, w[0], w[1], q, v[0]) for k, v in FILL.items()}))
    return out, len(days) - 1


def index_net(side, a, b, slip):
    a, b, u = a * (1 + side * slip), b * (1 - side * slip), MONEY / a
    buy, sell = (a, b) if side > 0 else (b, a)
    return round((sell - buy) * u - costs.round_trip_cost(buy * u, sell * u, "future"), 2)


def index_rows(sess, spot):
    """spot: {day: (open, close)} by minute."""
    out = []
    add = lambda r, d, side, a, b: out.append((r, d, {k: index_net(side, a, b, v[1]) for k, v in FILL.items()}))
    for i, d in enumerate(sess):
        if d not in spot:
            continue
        o, c = spot[d]
        n = spot.get(sess[i + 1]) if i + 1 < len(sess) else None
        if n is not None and np.isfinite(o[M1520]) and np.isfinite(n[0][M0920]):
            add("ON_IDX", d, 1, float(o[M1520]), float(n[0][M0920]))
        p = spot.get(sess[i - 1]) if i else None
        if p is None or not (np.isfinite(o[M1500]) and np.isfinite(o[M1525])):
            continue
        last = float(p[1][np.isfinite(p[1])][-1])
        for r, t in (("LH_F", M1000), ("LH_D", M1500)):
            x = c[t - 1]
            if np.isfinite(x) and x != last:
                add(r, d, 1 if x > last else -1, float(o[M1500]), float(o[M1525]))
    return out


def shape(x):
    x = np.asarray(x, float)
    if len(x) < 2:
        return {"trades": len(x), "net": round(float(x.sum())), "pf": 0.0, "t": 0.0}
    up, dn, sd = x[x > 0].sum(), -x[x < 0].sum(), x.std(ddof=1)
    return {"trades": len(x), "net": round(float(x.sum())), "pf": round(float(up / dn), 2) if dn else None, "win": round(float((x > 0).mean()), 2),
            "t": round(float(x.mean() / sd * math.sqrt(len(x))), 2) if sd else 0.0, "worst": round(float(x.min())), "fall": round(B27.drawdown(x))}


def judge(rows, r, mid, cut):
    rs = sorted((d, g) for q, d, g in rows if q == r)
    x, day = np.array([g["net"] for _d, g in rs]), np.array([d for d, _g in rs])
    D = shape(x[day < cut])
    h = [float(x[day < mid].sum()), float(x[(day >= mid) & (day < cut)].sum())]
    yrs = {y: round(float(x[[d[:4] == y for d in day]].sum())) for y in sorted({d[:4] for d in day})}
    top = np.sort(x)[:len(x) - max(1, math.ceil(len(x) / 100))]
    R = {"all": shape(x), "discovery": D, "halves": [round(z) for z in h], "worse": round(sum(g["worse"] for _d, g in rs)),
         "raw": shape([g["raw"] for _d, g in rs]), "without_best_1pct": round(float(top.sum())), "years": yrs,
         "screen": bool(D["trades"] >= 150 and min(h) > 0 and (D["pf"] is None or D["pf"] >= 1.10) and D["t"] >= 2), "passes": False}
    if R["screen"]:
        F = R["final"] = shape(x[day >= cut])
        R["passes"] = bool(F["net"] > 0 and (F["pf"] is None or F["pf"] >= 1.05) and R["worse"] > 0 and R["without_best_1pct"] > 0
                           and sum(v > 0 for v in yrs.values()) > len(yrs) / 2)
    return R


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    out = None
    if "--out" in argv:
        i = argv.index("--out")
        out = argv[i + 1]
        del argv[i:i + 2]
    sess, cycles = B9.jobs_of(*argv)
    spot = {d: (np.asarray(o, float), np.asarray(c, float)) for j in cycles for d, c, o in zip(j[2], j[3], j[4])}
    with mp.Pool(3) as pool:
        res = pool.map(one, cycles, 4)
    rows = [r for g, _n in res for r in g] + index_rows(sess, spot)
    print("sessions", len(sess), "with prices", len(spot), "nights inside an expiry", sum(n for _g, n in res))
    mid, cut = sess[int(len(sess) * 0.35)], sess[int(len(sess) * 0.70)]
    rep = {r: judge(rows, r, mid, cut) for r in OPT + IDX}
    for r, v in rep.items():
        print(r, json.dumps(v))
    if out:
        with open(out, "w") as f:
            json.dump({"report": rep, "rows": rows}, f)
    return 0


if __name__ == "__main__":
    sys.exit(main())
