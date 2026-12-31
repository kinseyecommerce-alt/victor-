"""
stratlab/regular_batch29.py - regular batch 29 (owner, 31 Dec 2026, the morning after a fall of the index put the three NIFTY option
sellers Rs 3 lakh under water: "We don't have falling strategy ?" -> "Test now"): does SELLING NIFTY FUTURES in a fall help the
option structures the app holds to expiry? Research only: nothing here trades, no agent reads it.

QUESTION  same entries, strikes and sizes. When the index falls to the strike of the PUT the structure has sold, NIFTY futures are
          sold as a cover; they are bought back when the index recovers. Falls only: the call side is left as it is.
DATA      batch 27's: regular_opt_engine's NIFTY index and front-expiry option 1-minute bars (Hugging Face, not committed),
          24 May 2021 .. 2 Jul 2026, daily India VIX. No minute prices of the FUTURE are at hand: it is traded at the INDEX level.
          The future's premium over the index (a short earns it as it melts, about 0.1 % a week) and its jumps are left out.
          These years were already read for the loss limits (batch 27); the FINAL part is therefore fresh for the cover only.
PRE-REGISTERED (fixed in this file and committed before any result was computed; do not tune to results).
  strategies  vrp_winged, opt_ic2510, opt_wcfri exactly as in batch 27. `now` = as the app opens them since 30 Dec 2026: closed at a
              loss of 2 / 1 / 3 credits. vrp_naked is switched off and is not studied.
  cover       a COMPLETED 1-minute index close at or below the sold put's strike -> futures sold at the index's NEXT bar's open;
              a completed close at least 0.25 % above that strike -> bought back at the next open; again as often as it happens;
              what is open when the option structure ends is closed at that same minute. A fall overnight is covered only at the
              next session's second minute: the cover cannot help against the gap itself.
  versions    ADD_50 / ADD_100    the cover on half / all of the structure's units (whole lots, at least one), WITH the loss limit
              SWAP_50 / SWAP_100  the same cover INSTEAD of the loss limit (options held to 15:15 of the expiry day)
  fills       options as batch 27 (1 % of the price, at least Rs 0.05, a fill); futures 0.02 % worse a fill, costs `future`;
              `worse` = options 2 %, futures 0.05 %; `raw` = none of it (costs still taken)
  3 strategies x 4 versions = 12 trials: N = 351,138 + 12 = 351,150.
JUDGING   batch 27's two frozen questions, the same code (`regular_batch27.judge`): A. does it EARN more than `now` (gain > 0 in both
          halves of DISCOVERY, t >= 2.5, then one FINAL look); B. is it a GUARD worth its price (worst trade 30 % smaller, drawdown
          20 % smaller, net at most 20 % lower, then one FINAL look). In its output `stopped` = trades in which the cover was used,
          `stopped_too_early` = those of them that `now` ended better.
          Taken for a strategy: a version that passes A, else one that passes B; of several the larger discovery net.
          Whatever the result, nothing is PROVEN and nothing is switched on by this file.
REPORTED for every version: how often the cover was used, its own money (futures alone, after costs) and the result of the plain
  hold (`hold`: no limit, no cover).
"""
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

N_LAB = 351138
LIVE_STOP = {"vrp_winged": 2.0, "opt_ic2510": 1.0, "opt_wcfri": 3.0}
VERSIONS = {"ADD_50": (0.5, True), "ADD_100": (1.0, True), "SWAP_50": (0.5, False), "SWAP_100": (1.0, False)}
RULES = {s: B24.HOLD_RULES[s] for s in LIVE_STOP}
N_STUDY = len(RULES) * len(VERSIONS)
NM, BACK = B24.NM, 0.0025
assert "future" in costs._RATES                       # an unknown name would silently be charged as shares
FILLS = {"net": (1, 0.0002), "worse": (2, 0.0005), "raw": (0, 0.0)}      # (option haircuts, futures slippage) a fill


def cover_trades(o, c, i0, x, strike):
    """[(sold at, bought back at)] of the futures cover between the structure's entry bar i0 and its last bar x."""
    out, sold, want = [], None, False                    # want = what the last completed close asks for
    for t in range(i0, x):
        if np.isfinite(c[t]):
            if c[t] <= strike:
                want = True
            elif c[t] >= strike * (1 + BACK):
                want = False
        if t + 1 >= x or not np.isfinite(o[t + 1]):
            continue
        if want and sold is None:
            sold = float(o[t + 1])
        elif not want and sold is not None:
            out.append((sold, float(o[t + 1])))
            sold = None
    if sold is not None:
        last = c[i0:x][np.isfinite(c[i0:x])]
        out.append((sold, float(o[x]) if np.isfinite(o[x]) else float(last[-1])))
    return out


def cover_net(trades, units, slip):
    net = 0.0
    for s, b in trades:
        s, b = s * (1 - slip), b * (1 + slip)
        net += (s - b) * units - costs.round_trip_cost(b * units, s * units, "future")
    return net


def cover_units(q, share, lot):
    return max(1, int(q / lot * share + 1e-9)) * lot


def trade(O, C, so, sc, side, i0, i1, legs, px, d0, stop):
    """One structure: `now` (with the app's loss limit), `hold` (without) and every cover version; None = no entry."""
    ends = {lim: B9.walk(O, C, side, i0, i1, stop if lim else None) for lim in (True, False)}
    if ends[True] is None or -float(np.dot(side, ends[True][0])) <= 0:
        return None
    q = B9.size(legs, ends[True][0], px, d0)
    credit = round(-float(np.dot(side, ends[True][0])) * q, 2)
    lot, strike = E.lot_size("NIFTY", d0), next(k for k, t, sg in legs if t == "PE" and sg < 0)
    base = {lim: {k: B24.option_net(side, w[0], w[1], q, f[0]) for k, f in FILLS.items()} for lim, w in ends.items()}
    got = {n: {**base[lim], "stopped": bool(ends[lim][2] < i1), "credit": credit, "cover": 0.0, "used": 0}
           for n, lim in (("now", True), ("hold", False))}
    for v, (share, lim) in VERSIONS.items():
        tr, u = cover_trades(so, sc, i0, ends[lim][2], strike), cover_units(q, share, lot)
        f = {k: cover_net(tr, u, FILLS[k][1]) for k in FILLS}
        got[v] = {**{k: round(base[lim][k] + f[k], 2) for k in FILLS}, "stopped": bool(tr), "credit": credit,
                  "cover": round(f["net"], 2), "used": len(tr)}
    return got


def _cycle(a):
    """Every RULES trade of one expiry (batch 27's `_cycle` with the index beside the option prices)."""
    data_dir, expiry, days, spot_c, spot_o, vix, _trend, week_last = a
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
    so, sc = (np.concatenate([np.asarray(x, float)[:NM] for x in s]) for s in (spot_o, spot_c))
    assert len(so) == len(sc) == NM * len(days)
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
        got = trade(O, C, so, sc, np.array([x[2] for x in legs], float), i * NM + m0, L * NM + B9.OUT, legs, px, d0, LIVE_STOP[s])
        if got is not None:
            out.append((s, "NIFTY", days[i], got))
    return out


def evaluate(rows, sess):
    rep, cut = {}, sess[int(len(sess) * 0.70)]
    for s in RULES:
        rs = [r for r in rows if r[0] == s]
        if not rs:
            continue
        vs = {}
        for v in VERSIONS:
            vs[v] = B27.judge(rs, v, sess)
            vs[v].update(cover=round(sum(g[v]["cover"] for *_r, g in rs)), cover_trades=sum(g[v]["used"] for *_r, g in rs))
        ok = [v for v in vs if vs[v]["earns"]] or [v for v in vs if vs[v]["guards"]]
        rep[s] = {n: {**B27.shape(rs, n), "net_worse": round(sum(g[n]["worse"] for *_r, g in rs)),
                      "net_raw": round(sum(g[n]["raw"] for *_r, g in rs)),
                      "discovery": B27.shape([r for r in rs if r[2] < cut], n)} for n in ("now", "hold")}
        rep[s].update(versions=vs, take=max(ok, key=lambda v: vs[v]["discovery"]["net"]) if ok else None)
    return {"n_trials": N_LAB + N_STUDY, "sessions": [sess[0], cut, sess[-1], len(sess)],
            "take": {s: r["take"] for s, r in rep.items() if r["take"]}, "strategies": rep}


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    opt = {}
    for k in ("--out", "--jobs"):
        if k in argv:
            i = argv.index(k)
            opt[k] = argv[i + 1]
            del argv[i:i + 2]
    sess, cycles = B9.jobs_of(*argv)
    with mp.Pool(int(opt.get("--jobs", 3))) as pool:
        rows = [r for g in pool.map(_cycle, cycles, 4) for r in g]
    rep = evaluate(rows, sess)
    print(json.dumps(rep, indent=1))
    if "--out" in opt:
        json.dump({"report": rep, "rows": rows}, open(opt["--out"], "w"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
