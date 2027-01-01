"""
stratlab/regular_batch43.py - regular batch 43: the jump, the pullback and the turn on SHARES, over days (owner, 1 Jan 2027: "For
shares any like this you have idea?", after batches 41 and 42 on expiry-day options). Research only: nothing here trades.

WHY     a share has no time decay, so waiting for the pullback costs nothing. Known as "buy the first pullback after a breakout" and as
        the "flag". Batches 37-39 tested breakouts bought at once and sudden moves inside a day, never the pullback after a jump.
DATA    batch 25's exchange daily files 2012 -> Dec 2026 (splits removed); the 500 most traded shares, rebuilt monthly from the past only.
PRE-REGISTERED (fixed in this file and committed before any result was computed; do not tune to results). Rs 1 lakh a trade.
  jump      session e of a LIST share: close >= 8 % above the last close (P), traded value >= 3 x the mean of the 20 sessions before and
            >= Rs 5 crore, close above every close of the 60 sessions before
  pullback  H = highest close since e. A close at or below H - (H - P) / 2 within 10 sessions after e. A close at or below P: void
  turn      then, at most 20 sessions after e: the first close above the high of the session before
  flag      no pullback: within 10 sessions after e, at least 3 sessions after the last new H, no close below H - (H - P) / 3 since e, and now a
            close above H
  A new jump of the same share counts only after the old case ended. Entry = the next session's open, not when it is locked at the band.
  TURN_20 TURN_60   buy the turn, out at the open 20 / 60 sessions after the entry
  TURN_S            buy the turn, out at the open after a close below the pullback's lowest close, else after 60 sessions
  HALF_20           buy the pullback itself, 20 sessions
  FLAG_20           buy the flag, 20 sessions
  NOW_20            buy the jump itself, 20 sessions (the comparison: does waiting help?)
  => N_STUDY = 6.
FILLS, JUDGE, ADD   regular_batch37's, unchanged: 0.15 % slippage a side, delivery costs, excess over really holding the LIST from the same open to
  the same open; DISCOVERY = first 70 %: both halves > 0, PF >= 1.15, >= 60 trades; one FINAL look: > 0, PF >= 1.10, half the years, doubled
  slippage, without its 3 best trades, plain net > 0, and a 20-slot PORTFOLIO above the LIST and the NIFTY fund. DSR at N = 351,320 + 6.
SEEN    the same years were used by many share studies; a pass is a reason for a paper trial, not a proof.

    cd algotrader_v4
    python -m stratlab.regular_batch43 check|run <dir of daily zips> [--out report.json]
"""
from __future__ import annotations

import json
import multiprocessing as mp
import os
import sys

import numpy as np

from . import regular_batch2 as B2
from . import regular_batch14 as B14
from . import regular_batch17 as B17
from . import regular_batch25 as B25
from . import regular_batch37 as B37
from . import regular_momrot_pit as P
from . import regular_options as RO

N_LAB = 351320
JUMP, VOL, CRORE, LOOK, BACK, WAIT, TURN, REST, FLAT = 0.08, 3.0, 1e7, 60, 0.5, 10, 20, 3, 1 / 3
RULES = ("TURN_20", "TURN_60", "TURN_S", "HALF_20", "FLAG_20", "NOW_20")
N_STUDY = len(RULES)


def cases(F, ok, i):
    """[(kind, signal session, lowest close since the top)] of share i; kind now / half / turn / flag. Reads nothing after the signal."""
    o, h, c, v, T, out, j = F["o"][i], F["h"][i], F["c"][i], F["v"][i], F["c"].shape[1], [], LOOK + 1
    while j < T:
        p = c[j - 1]
        if not (ok[i, j] and np.isfinite(p) and c[j] >= p * (1 + JUMP) and v[j] >= 5 * CRORE and v[j] >= VOL * np.nanmean(v[j - 20:j])
                and c[j] > np.nanmax(c[j - LOOK:j])):
            j += 1
            continue
        out.append(("now", j, p))
        top, at, low, dip, flat = c[j], j, c[j], False, True
        k = j + 1
        while k < T and k <= j + TURN:
            x = c[k]
            if not np.isfinite(x) or x <= p:
                break
            low = min(low, x)
            if dip:
                if x > h[k - 1]:
                    out.append(("turn", k, low))
                    break
            else:
                if k > j + WAIT:
                    break
                flat &= x >= top - FLAT * (top - p)
                if x > top:
                    if flat and k - at >= REST:
                        out.append(("flag", k, low))
                        break
                    top, at, low, flat = x, k, x, True
                elif x <= top - BACK * (top - p):
                    dip = True
                    out.append(("half", k, x))
            k += 1
        j = max(k, j + 1)
    return out


def fills(F, ok, real, up):
    """{rule: [(share, entry session, price, exit session, price)]} for regular_batch37.money."""
    out, (S, T) = {r: [] for r in RULES}, F["c"].shape
    hold = {"now": ("NOW_20",), "half": ("HALF_20",), "flag": ("FLAG_20",), "turn": ("TURN_20", "TURN_60", "TURN_S")}
    for i in range(S):
        for kind, j, low in cases(F, ok, i):
            a = j + 1
            if a >= T or not real[i, a] or up[i, a]:
                continue
            for r in hold[kind]:
                b = a + (20 if r.endswith("20") else 60)
                if r == "TURN_S":
                    x = np.nonzero(F["c"][i, a:min(b, T)] < low)[0]
                    b = a + int(x[0]) + 1 if len(x) else b
                if b < T:
                    out[r].append((i, a, float(F["o"][i, a]), b, float(F["o"][i, b])))
    return out


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    out = None
    if "--out" in argv:
        i = argv.index("--out")
        out = argv[i + 1]
        del argv[i:i + 2]
    step, folder = argv
    days = sorted(f[:-4] for f in os.listdir(folder) if f.endswith(".zip"))
    with mp.Pool(4) as pool:
        it = iter(pool.imap(B17.read, [os.path.join(folder, d + ".zip") for d in days], chunksize=8))
        names, A, _g, _sym, _isin, X = B25.prices(days, lambda _d: next(it))
    lists = B25.month_lists(days, A)
    rows = np.unique(np.concatenate(list(lists.values())))
    at = {int(k): n for n, k in enumerate(rows)}
    lists = {m: np.array([at[int(k)] for k in v], int) for m, v in lists.items()}
    A = {k: A[k][rows] for k in "ohlcv"}
    up = B25.locks(A)[0]
    F, real = B37.fill(A, X[rows])
    syms = [names[k] for k in rows]
    got = fills(F, B37.member(days, lists, len(rows)) & real, real, up)
    tr = {r: B37.money("SWING", ts, days, syms, F, lists, real) for r, ts in got.items()}
    print("days", len(days), days[0], days[-1], "shares", len(rows), "trades", {r: len(t) for r, t in tr.items()}, flush=True)
    if step == "check":                                                # counts only, no result
        return 0
    sess = days[P.WARM:]
    cut = sess[int(len(sess) * RO.P.DISCOVERY_FRAC)]
    RO.N_LAB, RO.N_STUDY, keep = N_LAB, N_STUDY, RO.P.SCREEN_MIN_TRADES
    RO.P.SCREEN_MIN_TRADES = {**keep, "intraday": B37.MIN_TRADES}
    try:
        res = [B14.assess({r: ts}, sess, B2._var_sr(tr, sess), lambda _t: {})[0] for r, ts in tr.items()]
    finally:
        RO.P.SCREEN_MIN_TRADES = keep
    N, a, b = B37.index(days, folder), days.index(cut), len(days) - 1
    base = {"fund": round(float(N["o"][b] / N["o"][a]), 3), "list": round(B37.list_growth(days, F, lists, real, a, b), 3)}
    for r in res:
        ts = tr[r["id"]]
        r["raw"], r["edge_%"] = round(sum(t["net_raw"] for t in ts)), round(100 * sum(t["net"] for t in ts) / sum(t["entry"] * t["qty"] for t in ts), 3)
        r["no_best3"] = round(sum(sorted(t["net"] for t in ts)[:-3]))
        if r["screen"]:
            r["final_raw"] = round(sum(t["net_raw"] for t in ts if t["entry_date"] >= cut))
            r["final_portfolio"] = round(B37.portfolio(ts, a, b), 3)
            r["passes"] = bool(r["passes"] and r["final_raw"] > 0 and r["final_portfolio"] > max(base.values()))
        print(json.dumps(r, default=str))
    print("FINAL from", cut, base)
    if out:
        with open(out, "w") as f:
            json.dump({"sessions": [sess[0], cut, sess[-1], len(sess)], "base": base, "results": res, "trades": tr}, f, default=str)
    return 0


if __name__ == "__main__":
    sys.exit(main())
