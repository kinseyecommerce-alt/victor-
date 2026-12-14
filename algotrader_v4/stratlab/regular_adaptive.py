"""
stratlab/regular_adaptive.py - MARKET-ADAPTIVE versions of the stratlab/regular_options.py strategies. Research
only: nothing here trades, and no agent reads it.

Every adaptive rule decides from information available BEFORE the session it trades (earlier sessions' trades of the
fixed variants, the previous India VIX close, today's 09:15 open vs yesterday's close for the gap). It never looks at
the session's own result. Inputs: the trades file written by `python -m stratlab.regular_options ... --out`, the India
VIX daily closes (Yahoo ^INDIAVIX chart JSON), and the index 1-minute files (for the gap).

PRE-REGISTERED (fixed in this file before any result was computed; do not tune to results), per symbol:

  WF6 / WF12        walk-forward selection: on the first session of each calendar month, among the symbol's fixed
                    variants, pick the one with the highest net over the previous 6 / 12 calendar months (ties: the
                    variant listed first); trade it for that month. No trade until a full look-back exists.
  WFREG             regime selection: regime of a session = the tercile of the previous VIX close within the
                    previous 252 VIX closes (low / mid / high). Each session, among the fixed variants, pick the one
                    with the highest net over the previous 12 calendar months counting only sessions of the SAME
                    regime; trade it that session. No trade until 12 months exist.
  EQF_<v>           equity-curve filter on every fixed variant v: trade v's next session only while the sum of v's
                    last 10 trades (before this session) is > 0; before 10 trades exist, no trade.
  VIXB_<v>          market filter on every fixed variant v (the shashwatVar repository's): trade only when the
                    previous VIX close is within [11, 22] AND |today's 09:15 open / yesterday's close - 1| < 1.5 %.

  => per symbol 3 + 2 x (fixed variants) adaptive variants.

  judge   as stratlab/regular_options.py (protocol DISCOVERY 70 % / both halves / PF 1.15 / 150 trades, one FINAL
          look, DSR >= 0.95 at N = N_LAB + every fixed and adaptive variant of both symbols); sessions = the
          symbol's sessions from the fixed study.

    cd algotrader_v4
    python -m stratlab.regular_adaptive <regular_options trades json> <vix json> <data dir> [--out report.json]
"""
from __future__ import annotations

import json
import math
import os
import sys
from datetime import date, datetime, timedelta, timezone

from . import regular_options as R

LOOKBACK_MONTHS = (6, 12)
EQF_N = 10
VIX_BAND = (11.0, 22.0)
GAP_MAX = 0.015


def load_vix(path: str) -> dict:
    d = json.load(open(path))["chart"]["result"][0]
    ist = timezone(timedelta(hours=5, minutes=30))
    out = {}
    for t, c in zip(d["timestamp"], d["indicators"]["quote"][0]["close"]):
        if c is not None:
            out[datetime.fromtimestamp(t, ist).date().isoformat()] = float(c)
    return out


def load_gaps(data_dir: str, sym: str) -> dict:
    import pandas as pd
    ix = pd.read_parquet(os.path.join(data_dir, "index", f"{sym}.parquet")).drop_duplicates(subset=["timestamp"])
    ix = ix.sort_values("timestamp")
    g = ix.groupby("trading_day")
    first = g.open.first()
    last = g.close.last()
    out = {}
    prev = None
    for d in first.index:
        if prev is not None:
            out[d] = float(first[d] / last[prev] - 1)
        prev = d
    return out


def months_back(day: str, k: int) -> str:
    y, m = int(day[:4]), int(day[5:7])
    m -= k
    while m <= 0:
        m += 12
        y -= 1
    return f"{y:04d}-{m:02d}-01"


def prev_vix(vix: dict, day: str):
    ks = [k for k in vix if k < day]
    return vix[max(ks)] if ks else None


def build(trades: dict, sessions: list, vix: dict, gaps: dict) -> dict:
    """-> {adaptive variant id: [trades]} for one symbol (trades = the fixed variants' trade rows)."""
    names = list(R.VARIANTS)
    by_day = {v: {t["entry_date"]: t for t in trades.get(v, [])} for v in names}
    first = sessions[0]
    vix_days = sorted(vix)
    prevv = {}
    for s in sessions:
        prevv[s] = prev_vix(vix, s)
    out = {}
    # walk-forward monthly selection
    for k in LOOKBACK_MONTHS:
        res, cur_month, pick = [], None, None
        for s in sessions:
            if s[:7] != cur_month:
                cur_month = s[:7]
                lo = months_back(s, k)
                pick = None
                if lo >= first:
                    best = None
                    for v in names:
                        tot = sum(t["net"] for d, t in by_day[v].items() if lo <= d < s)
                        if best is None or tot > best:
                            best, pick = tot, v
            if pick and s in by_day[pick]:
                res.append(dict(by_day[pick][s], picked=pick))
        out[f"WF{k}"] = res
    # regime selection (VIX tercile of the previous close within the previous 252 closes)
    def regime(s):
        v = prevv.get(s)
        if v is None:
            return None
        hist = [vix[d] for d in vix_days if d < s][-252:]
        if len(hist) < 100:
            return None
        lo_t = sorted(hist)[len(hist) // 3]
        hi_t = sorted(hist)[2 * len(hist) // 3]
        return 0 if v < lo_t else (2 if v >= hi_t else 1)
    regs = {s: regime(s) for s in sessions}
    res = []
    for s in sessions:
        lo = months_back(s, 12)
        r = regs[s]
        if lo < first or r is None:
            continue
        best, pick = None, None
        for v in names:
            tot = sum(t["net"] for d, t in by_day[v].items() if lo <= d < s and regs.get(d) == r)
            if best is None or tot > best:
                best, pick = tot, v
        if pick and s in by_day[pick]:
            res.append(dict(by_day[pick][s], picked=pick))
    out["WFREG"] = res
    # equity-curve filter and market filter, per fixed variant
    for v in names:
        tl = sorted(trades.get(v, []), key=lambda t: t["entry_date"])
        eq = []
        for i, t in enumerate(tl):
            if i >= EQF_N and sum(x["net"] for x in tl[i - EQF_N:i]) > 0:
                eq.append(t)
        out[f"EQF_{v}"] = eq
        vb = []
        for t in tl:
            pv, gp = prevv.get(t["entry_date"]), gaps.get(t["entry_date"])
            if pv is not None and gp is not None and VIX_BAND[0] <= pv <= VIX_BAND[1] and abs(gp) < GAP_MAX:
                vb.append(t)
        out[f"VIXB_{v}"] = vb
    return out


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    out_path = None
    if "--out" in argv:
        i = argv.index("--out")
        out_path = argv[i + 1]
        del argv[i:i + 2]
    tr_path, vix_path, data_dir = argv[:3]
    doc = json.load(open(tr_path))
    rep_fixed, trades_all = doc["report"], doc["trades"]
    vix = load_vix(vix_path)
    n_adapt = 2 * (3 + 2 * len(R.VARIANTS))
    R.N_STUDY = 2 * len(R.VARIANTS) + n_adapt            # every fixed + adaptive variant, both symbols
    rep = {"n_trials": R.N_LAB + R.N_STUDY, "symbols": {}}
    keep = {}
    for sym, tr in trades_all.items():
        sessions = []
        for t in tr.values():
            sessions.extend(x["entry_date"] for x in t)
        sessions = sorted(set(sessions))
        ad = build(tr, sessions, vix, load_gaps(data_dir, sym))
        srs = []
        for v, ts in ad.items():
            xs, mu, sd = R._daily_sr(ts, sessions)
            srs.append(mu / sd if sd else 0.0)
        m = sum(srs) / len(srs)
        var_sr = max(sum((x - m) ** 2 for x in srs) / (len(srs) - 1), 1e-6)
        res = [R.judge(v, ts, sessions, var_sr) for v, ts in ad.items()]
        for r, (v, ts) in zip(res, ad.items()):
            if v.startswith("WF"):
                picks = {}
                for t in ts:
                    picks[t["picked"]] = picks.get(t["picked"], 0) + 1
                r["picks"] = dict(sorted(picks.items(), key=lambda x: -x[1])[:8])
        rep["symbols"][sym] = {"sessions": len(sessions), "results": res,
                               "proven": [r["id"] for r in res if r["proven"]]}
        keep[sym] = ad
    print(json.dumps(rep, indent=1, default=str))
    if out_path:
        with open(out_path, "w") as f:
            json.dump({"report": rep, "trades": keep}, f, default=str)
    return 0


if __name__ == "__main__":
    sys.exit(main())
