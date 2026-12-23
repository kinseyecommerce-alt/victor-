"""
stratlab/regular_batch5.py - a SEVENTH set of "regular" strategies (owner's request 23 Dec 2026: "find like auc fade
more"): the OPENING-AUCTION GAP family that auc_fade belongs to, on 15 years of daily bars. Research only: nothing
here trades, and no agent reads it.

Why daily bars: auc_fade enters AT the 09:15 call-auction print. A stock's official daily OPEN is that print, so the
daily open / high / low / close of the forward lab's 97 NIFTY-100 stocks (Yahoo chart JSON, split-adjusted, 2012 ->,
not committed; the 1-minute stock bars live only on the production server) can test every auction rule whose exit
is the CLOSE or a price level touched during the day. auc_fade's own 5-minute hold cannot be tested here.

PRE-REGISTERED (fixed in this file and committed before any result was computed; do not tune to results).
  * gap g = today's open / the previous session's close - 1 (both from the stock's own bars, consecutive sessions of
    the NIFTY 50 calendar; a missing bar on either day = no trade); |g| > 20 % excluded (corporate action / circuit);
    NIFTY's gap gN = NIFTY 50 open / previous close - 1.
  * FADE = SHORT a gap up, LONG a gap down; entry at the open (the auction print) -/+ 0.05 %; MIS, Rs 1 lakh per trade
    (whole shares), costs equity_mis; exit at the day's CLOSE +/- 0.05 % unless a level below is touched first.
    Live the agent would square off at 15:15, not at the official close (a known gap, reported).
  * per day and variant at most 10 trades: the largest |signal| first (ties by symbol); one trade per stock and day.
  * levels inside the day (daily bars cannot order them): a STOP is assumed hit first whenever the day's range
    reaches it (worst case); a TARGET is filled only when the range reaches it and there is no stop.

  GF1_3       fade, 1 % <= |g| <= 3 %
  GF2_5       fade, 2 % <= |g| <= 5 %
  GF3_8       fade, 3 % <= |g| <= 8 %
  GFI15       IDIOSYNCRATIC fade: gi = g - gN, 1.5 % <= |gi| <= 5 %, side against gi, ranked by |gi|
  GF_QUIET    GF1_3 only on days with |gN| <= 0.3 % (a stock-specific gap on a quiet market)
  GF_FILL     GF1_3 with a gap-fill target: exit at the previous close when the day's range reaches it, else at close
  GF_SL1      GF1_3 with a 1 % stop from the entry (short: high >= entry x 1.01 -> out at entry x 1.01; long mirror)
  GF_NOEXT    GF1_3 only when the previous session's |close / close before - 1| <= 2 % (no continuing news move)
  GF_VLOW     GF1_3 only when the previous session's volume <= its 20-session mean (no news volume)
  GF_LONG200  LONG gap-downs only, 1 % <= |g| <= 4 %, previous close > its SMA200 (a dip in an uptrend)
  GF_SHORT200 SHORT gap-ups only, 1 % <= g <= 4 %, previous close < its SMA200 (a pop in a downtrend)
  GF_TOP3     GF1_3, only the 3 largest |g| per day
  GF_MKT      GF1_3, only when NIFTY 50's previous close > its SMA200 (market-adaptive)
  GGO3_8      gap-AND-GO control: WITH the gap, 3 % <= |g| <= 8 %
  IDX_GF      NIFTY 50 as one index-futures lot (lot size of the day, costs "future", fills +/- 0.01 %): fade
              0.5 % <= |gN| <= 2 %, open -> close
  => N_STUDY = 15 variants.

judge: stratlab/regular_options.judge on RAW net (as auc_fade's own protocol; intraday, so survivorship barely
matters), DISCOVERY 70 % of the sessions (both halves > 0, PF >= 1.15, >= 150 trades), one FINAL look (net > 0,
PF >= 1.10), half the calendar years positive (regular_batch2.year_ok); DSR at N = N_LAB + N_STUDY with N_LAB =
210,124 (regular_batch4's N). Excess net (minus the same notional in the equal-weight open -> close move of every
stock that day, on the trade's side) is reported for every variant as a check, not used by the judge.
SURVIVORSHIP: today's NIFTY-100 members; Yahoo opens / closes are not dividend-adjusted (an ex-dividend gap down
looks like a gap; it biases long fades DOWN, i.e. against the rule).

    cd algotrader_v4
    python -m stratlab.regular_batch5 <yahoo json dir> [--out report.json]
"""
from __future__ import annotations

import json
import sys
from datetime import date

import numpy as np

import costs
from . import regular_batch2 as B
from . import regular_opt_engine as E
from . import regular_options as RO
from . import regular_swing as RS

N_LAB = 210124
VARIANTS = ("GF1_3", "GF2_5", "GF3_8", "GFI15", "GF_QUIET", "GF_FILL", "GF_SL1", "GF_NOEXT", "GF_VLOW",
            "GF_LONG200", "GF_SHORT200", "GF_TOP3", "GF_MKT", "GGO3_8", "IDX_GF")
N_STUDY = len(VARIANTS)
MAX_GAP = 0.20
PER_DAY = 10
IDX_SLIP = 0.0001


def gaps(A, N):
    o, c = A["o"], A["c"]
    pc = RS.shift(c)
    with np.errstate(invalid="ignore", divide="ignore"):
        g = o / pc - 1
        gN = N["o"] / RS.shift(N["c"][None, :])[0] - 1
    g[~np.isfinite(g) | (np.abs(g) > MAX_GAP)] = np.nan
    return g, gN, pc


def plan(vid, A, N, g, gN, pc):
    """-> (sig, side, rank_key, extra) arrays (S x T): sig bool, side +1 long / -1 short, rank |x|."""
    c, v = A["c"], A["v"]
    ag = np.abs(g)
    with np.errstate(invalid="ignore"):
        base = (ag >= 0.01) & (ag <= 0.03)
        fade = -np.sign(g)
        key = ag
        if vid in ("GF1_3", "GF_FILL", "GF_SL1", "GF_TOP3"):
            sig = base
        elif vid == "GF2_5":
            sig = (ag >= 0.02) & (ag <= 0.05)
        elif vid == "GF3_8":
            sig = (ag >= 0.03) & (ag <= 0.08)
        elif vid == "GFI15":
            gi = g - gN[None, :]
            sig = (np.abs(gi) >= 0.015) & (np.abs(gi) <= 0.05)
            fade, key = -np.sign(gi), np.abs(gi)
        elif vid == "GF_QUIET":
            sig = base & (np.abs(gN) <= 0.003)[None, :]
        elif vid == "GF_NOEXT":
            r1 = RS.shift(c) / RS.shift(c, 2) - 1
            sig = base & (np.abs(r1) <= 0.02)
        elif vid == "GF_VLOW":
            vm = RS.rolling(RS.shift(v), 20, np.nanmean)
            sig = base & (RS.shift(v) <= vm)
        elif vid == "GF_LONG200":
            s200 = RS.shift(RS.sma(c, 200))
            sig = (g <= -0.01) & (g >= -0.04) & (pc > s200)
        elif vid == "GF_SHORT200":
            s200 = RS.shift(RS.sma(c, 200))
            sig = (g >= 0.01) & (g <= 0.04) & (pc < s200)
        elif vid == "GF_MKT":
            ns = RS.shift(RS.sma(N["c"][None, :], 200))[0]
            nok = RS.shift(N["c"][None, :])[0] > ns
            sig = base & nok[None, :]
        elif vid == "GGO3_8":
            sig = (ag >= 0.03) & (ag <= 0.08)
            fade = np.sign(g)
        else:
            raise ValueError(vid)
    return np.nan_to_num(sig, nan=0).astype(bool) & np.isfinite(g), fade, key


def run_variant(vid, days, syms, A, N):
    if vid == "IDX_GF":
        return run_idx(days, N)
    o, h, l, c = (A[k] for k in "ohlc")
    g, gN, pc = gaps(A, N)
    sig, side, key = plan(vid, A, N, g, gN, pc)
    per = 3 if vid == "GF_TOP3" else PER_DAY
    bk = RS.Book(days, syms, A, kind="equity_mis")
    for j in range(RS.WARM, len(days)):
        idx = [i for i in np.nonzero(sig[:, j])[0] if np.isfinite(c[i, j]) and np.isfinite(h[i, j])]
        idx.sort(key=lambda i: (-key[i, j], syms[i]))
        for i in idx[:per]:
            s = int(side[i, j])
            p0, p1 = o[i, j], c[i, j]
            if vid == "GF_SL1":
                stop = p0 * (1 - s * 0.01)
                if (s == -1 and h[i, j] >= stop) or (s == 1 and l[i, j] <= stop):
                    p1 = stop
            elif vid == "GF_FILL":
                tgt = pc[i, j]
                if l[i, j] <= tgt <= h[i, j]:
                    p1 = tgt
            n0 = len(bk.trades)
            bk.close(i, j, p0, j, p1, side=s)
            if len(bk.trades) > n0:
                bk.trades[-1]["side"] = s
    return bk.trades


def run_idx(days, N):
    out = []
    o, c = N["o"], N["c"]
    for j in range(RS.WARM, len(days)):
        gN = o[j] / c[j - 1] - 1
        if not (0.005 <= abs(gN) <= 0.02):
            continue
        s = -1 if gN > 0 else 1
        lot = E.lot_size("NIFTY", date.fromisoformat(days[j]))
        e, x = o[j] * (1 + s * IDX_SLIP), c[j] * (1 - s * IDX_SLIP)
        gross = s * (x - e) * lot
        buy, sell = (e, x) if s == 1 else (x, e)
        cost = costs.round_trip_cost(buy * lot, sell * lot, "future")
        out.append({"symbol": "NIFTY", "entry_date": days[j], "exit_date": days[j], "j0": j, "j1": j,
                    "entry": round(e, 2), "exit": round(x, 2), "qty": lot, "side": s,
                    "net": round(gross - cost, 2), "gross": round(gross, 2), "cost": round(cost, 2)})
    return out


def excess_net(trades, A):
    """Net minus the equal-weight open -> close move of every stock that day, same notional, on the trade's side."""
    o, c = A["o"], A["c"]
    tot = 0.0
    for t in trades:
        j = t["j0"]
        r = c[:, j] / o[:, j] - 1
        bench = float(np.nanmean(r)) if np.isfinite(r).any() else 0.0
        tot += t["net"] - t["side"] * bench * t["entry"] * t["qty"]
    return round(tot, 2)


def judge_all(trades, sessions):
    RO.N_LAB, RO.N_STUDY = N_LAB, N_STUDY
    vs = B._var_sr(trades, sessions)
    res = []
    for vid, ts in trades.items():
        r = RO.judge(vid, ts, sessions, vs)
        r["years_ok"] = B.year_ok(ts)
        r["add"] = bool(r["screen"] and r["final_ok"] and r["years_ok"])
        res.append(r)
    return vs, res


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    out = None
    if "--out" in argv:
        i = argv.index("--out")
        out = argv[i + 1]
        del argv[i:i + 2]
    days, syms, A, N = RS.load(argv[0])
    sessions = days[RS.WARM:]
    trades = {}
    for vid in VARIANTS:
        trades[vid] = run_variant(vid, days, syms, A, N)
        print(vid, len(trades[vid]), file=sys.stderr, flush=True)
    vs, res = judge_all(trades, sessions)
    for r in res:
        r["net_excess"] = excess_net(trades[r["id"]], A) if r["id"] != "IDX_GF" else r["net"]
        r["avg_net"] = round(r["net"] / max(1, r["trades"]), 2)
    rep = {"n_trials": N_LAB + N_STUDY, "sessions": len(sessions), "first": sessions[0], "last": sessions[-1],
           "symbols": len(syms), "var_sr": vs, "results": res, "add": [r["id"] for r in res if r["add"]],
           "proven": [r["id"] for r in res if r["proven"]]}
    print(json.dumps(rep, indent=1, default=str))
    if out:
        with open(out, "w") as f:
            json.dump({"report": rep, "trades": {r["id"]: trades[r["id"]] for r in res if r["screen"]}}, f,
                      default=str)
    return 0


if __name__ == "__main__":
    sys.exit(main())
