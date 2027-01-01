"""
stratlab/regular_batch38.py - regular batch 38: following a SUDDEN MOVE later in the day, in options, index futures and
shares (owner's requests 1 Jan 2027: "Find same like this move what we missed", "All types of trading also", after a SENSEX call
rose from Rs 9 to Rs 200 within an hour of the 31 Dec 2026 expiry afternoon while the app only sells options). Research only: nothing here trades, no agent reads it.

DATA    regular_opt_engine's source (Hugging Face, not committed): index and front-expiry option 1-minute bars, SENSEX Aug 2023 ->
        2 Jul 2026, NIFTY May 2021 -> Jul 2026. Options: EXPIRY SESSIONS ONLY (>= 300 index bars). 31 Dec 2026 itself is NOT in it.
        Futures: the index's own minute bars stand for the future, NIFTY and BANKNIFTY, every session with >= 300 bars.
        Shares: regular_batch24's 1-minute bars 2022 -> Nov 2026 of today's NIFTY 200 (survivorship), sessions with >= 200 bars.
PRE-REGISTERED (fixed in this file and committed before any result was computed; do not tune to results).
  cheap option: close between FLOOR (SENSEX Rs 5, NIFTY Rs 2) and 0.05 % of the index (about Rs 40 / Rs 12).
  PART 1, a count only (no rule): on each expiry session, over every cheap option and every minute 11:00 .. 14:45, the highest
     price of the next 60 minutes / the close: how many sessions had a move of 5x, 10x, 20x. Nobody can trade this number, the
     low is known only afterwards. Futures: sessions with a 60-minute index move >= 1 % from 11:00 on; shares: share-days >= 5 %.
  PART 2, the rules. One purchase a day, at the OPEN of the minute after the signal bar; signal bars 11:30 .. 14:45, first one:
     P  an option whose lowest close of the 30 bars before was cheap closes at >= 3x that low (several: nearest the index)
     I  the index moved >= 0.25 % over the last 15 bars: the option 0.25 % out of the money in that direction
     B  (from 12:00) the index closes beyond the day's high / low so far: the same strike, in that direction
     each with two exits:  _H  held to 15:15;  _S  sold at half the price paid, or at the next open once it is worth 3x
     Z_H  "hero zero", the popular blind version: at 12:15 buy the call AND the put closest to Rs 10 (NIFTY Rs 4), held to 15:15
  => 7 rules on SENSEX and on NIFTY = 14. FUTURES (1 lot, both sides): signals I and B, in at the next open in the direction of the
     move, _H out 15:15, _S stop 0.25 % / target 0.75 % => 4 rules on NIFTY and BANKNIFTY = 8. SHARES (Rs 1 lakh, MIS, both sides):
     signal bar 11:00 .. 14:45, first one per share and day: >= 1.5 % over the last 15 bars, closing beyond the day's high / low so
     far, on >= 3x the day's average 15-minute volume before; the first 10 a day (ties by symbol); GO_H with the move to 15:15, GO_S
     with it, stop 1 % / target 3 %, FADE_H against it to 15:15 = 3.   N_STUDY = 14 + 8 + 3 = 25. (Purchases at 09:45 / 10:15 / 11:15 after a move: batch 11, not repeated.)
FILLS   the engine's: bar open +- max(Rs 0.05, 1 %), costs per leg "option", Rs 1 L of premium, at most one un-sliced order. A burst
        fills worse than 1 %: every rule is also run with no haircut and with 3 x. Futures +-0.02 % a side, shares +-0.05 %, also 0 and
        3 x; a stop counts before a target inside one bar and fills at the level or at a worse open; not from the entry bar's past.
JUDGE   regular_options.judge over the index's expiry sessions: DISCOVERY = first 70 %, net > 0 in both halves, PF >= 1.15, at
        least 40 trades (SENSEX options) / 100 (NIFTY options) / 150 (futures, shares); one FINAL look for screen passers.
PASSES  screen; FINAL net > 0 and PF >= 1.10; half the years positive; FINAL net > 0 with 3 x the slippage and without its 3 best
        trades; the same rule net > 0 on the other index (shares: none).   PROVEN additionally DSR >= 0.95 at N = 351,257 + 25.

    cd algotrader_v4
    python -m stratlab.regular_batch38 <hf data dir> <batch 24's source dir> [--out report.json]
"""
from __future__ import annotations

import csv
import json
import multiprocessing as mp
import os
import sys
from datetime import date

import numpy as np

import costs

from . import regular_batch2 as B2
from . import regular_batch24 as B24
from . import regular_opt_engine as E
from . import regular_options as RO
from . import regular_sensex as SX       # registers SENSEX's strike step, lots and order size with the engine

N_LAB = 351257
M = E.mins
FLOOR, CHEAP = {"SENSEX": 5.0, "NIFTY": 2.0}, 0.0005
ZERO = {"SENSEX": 10.0, "NIFTY": 4.0}
FIRST, FIRST_B, LAST, OUT = M("11:30"), M("12:00"), M("14:45"), M("15:15")
TIMES, LOOK, MOVE, MOVE_BARS, OTM = 3.0, 30, 0.0025, 15, 0.0025
MIN_DISC = {"SENSEX opt": 40, "NIFTY opt": 100, "NIFTY fut": 150, "BANKNIFTY fut": 150, "SHARES": 150}
FUT = ("NIFTY", "BANKNIFTY")
OTHER = {"SENSEX opt": "NIFTY opt", "NIFTY opt": "SENSEX opt", "NIFTY fut": "BANKNIFTY fut", "BANKNIFTY fut": "NIFTY fut"}
S_FIRST, S_MOVE, S_VOL, S_RS, S_DAY = M("11:00"), 0.015, 3.0, 1e5, 10
SLIP = {"future": 0.0002, "equity_mis": 0.0005}
FINAL_PF = 1.10
CUTS = {"0x": 0.0, "1x": 1.0, "3x": 3.0}


def days(data_dir, sym, part=0, parts=1):
    """Every (part)-th expiry session of an index as an engine Day."""
    import pandas as pd
    ix = pd.read_parquet(os.path.join(data_dir, "index", f"{sym}.parquet")).drop_duplicates(subset=["timestamp"])
    ix["trading_day"] = ix["trading_day"].astype(str)
    ix["m"] = E.minute_of(ix.timestamp)
    spot = {d: g for d, g in ix.groupby("trading_day")}
    odir = os.path.join(data_dir, "options", sym)
    for e in sorted(f[:-8] for f in os.listdir(odir) if f.endswith(".parquet"))[part::parts]:
        if e not in spot:
            continue
        s = E._arrays(spot[e])
        if np.isfinite(s["c"]).sum() < 300 or not np.isfinite(s["o"][0]):
            continue
        o = pd.read_parquet(os.path.join(odir, e + ".parquet"),
                            columns=["timestamp", "open", "high", "low", "close", "trading_day", "strike", "option_type"])
        o = o[o.trading_day.astype(str) == e].drop_duplicates(subset=["timestamp", "strike", "option_type"])
        o = o[(o.strike / s["o"][0] - 1).abs() <= 0.035].copy()
        if o.empty:
            continue
        o["m"] = E.minute_of(o.timestamp)
        yield E.Day(sym, e, e, 0, s, {(int(k), t): E._arrays(g) for (k, t), g in o.groupby(["strike", "option_type"])})


def cheap(d, px, m):
    return FLOOR[d.sym] <= px <= CHEAP * d.spot["c"][m]


def biggest(d):
    """PART 1: (times, strike, type, from minute, from price, to minute, to price) of the day's largest 60-minute rise."""
    best = None
    for (k, t), a in d.chain.items():
        for m in range(M("11:00"), LAST + 1):
            c = a["c"][m]
            if not cheap(d, c, m):
                continue
            h = a["h"][m + 1:min(m + 61, E.NMIN)]
            if np.isfinite(h).any():
                j = int(np.nanargmax(h))
                if best is None or h[j] / c > best[0]:
                    best = (float(h[j] / c), k, t, m, float(c), m + 1 + j, float(h[j]))
    return best


def otm(d, m, side):
    """The strike 0.25 % out of the money in the direction of the move, from the close of bar m."""
    st = E.STEP[d.sym]
    return int(round(d.spot["c"][m] * (1 + side * OTM) / st) * st), "CE" if side > 0 else "PE"


def sig_p(d):
    for m in range(FIRST, LAST + 1):
        hit = []
        for (k, t), a in d.chain.items():
            w = a["c"][m - LOOK:m]
            if not np.isfinite(a["c"][m]) or not np.isfinite(w).any():
                continue
            j = int(np.nanargmin(w))
            if cheap(d, w[j], m - LOOK + j) and a["c"][m] >= TIMES * w[j]:
                hit.append((abs(k - d.spot["c"][m]), k, t))
        if hit:
            return m, *min(hit)[1:]
    return None


def sig_i(d):
    c = d.spot["c"]
    for m in range(FIRST, LAST + 1):
        x = c[m] / c[m - MOVE_BARS] - 1
        if abs(x) >= MOVE:
            return m, *otm(d, m, 1 if x > 0 else -1)
    return None


def sig_b(d):
    for m in range(FIRST_B, LAST + 1):
        c = d.spot["c"][m]
        side = 1 if c > np.nanmax(d.spot["h"][:m]) else -1 if c < np.nanmin(d.spot["l"][:m]) else 0
        if side:
            return m, *otm(d, m, side)
    return None


def buy(sig, stop):
    def run(d):
        s = sig(d)
        if s is None:
            return None
        m, k, t = s
        p = E.Plan(m + 1, OUT, [E.Leg(k, t, 1, stop=0.5 if stop else None)], sizing="buy", comb_target=2.0 if stop else None)
        return E.simulate(d, p)
    return run


def zero(d):
    m = M("12:15")
    ks = [E.by_premium(d, t, m, ZERO[d.sym]) for t in ("CE", "PE")]
    return None if None in ks else E.simulate(d, E.Plan(m, OUT, [E.Leg(k, t, 1) for k, t in zip(ks, ("CE", "PE"))], sizing="buy"))


RULES = {**{f"{n}_{x}": buy(f, x == "S") for n, f in (("P", sig_p), ("I", sig_i), ("B", sig_b)) for x in "HS"}, "Z_H": zero}
F_RULES = {f"F_{n}_{x}": (f, x == "S") for n, f in (("I", sig_i), ("B", sig_b)) for x in "HS"}
S_RULES = {"S_GO_H": (1, False), "S_GO_S": (1, True), "S_FADE_H": (-1, False)}
N_STUDY = 2 * len(RULES) + 2 * len(F_RULES) + len(S_RULES)


def walk(b, m, side, stop, target):
    """(entry price, exit price) of a trade entered at the open of bar m, or None. stop / target: fractions of the entry or None."""
    o, h, l, c = (b[k] for k in "ohlc")
    px = o[m]
    if not np.isfinite(px):
        return None
    last = px
    for j in range(m, OUT):
        if not np.isfinite(c[j]):
            continue
        if stop is not None:
            s, t, q = px * (1 - side * stop), px * (1 + side * target), o[j] if np.isfinite(o[j]) else last
            if side * ((l if side > 0 else h)[j] - s) <= 0:
                return px, (q if side * (q - s) < 0 else s)
            if side * ((h if side > 0 else l)[j] - t) >= 0:
                return px, t
        last = c[j]
    return px, float(o[OUT]) if np.isfinite(o[OUT]) else float(last)


def booked(day, w, side, q, kind, **more):
    """The trade row, with its net at each multiple of the slippage."""
    nets = {}
    for name, x in CUTS.items():
        s = x * SLIP[kind]
        a, z = w[0] * (1 + side * s), w[1] * (1 - side * s)
        buy, sell = (a, z) if side > 0 else (z, a)
        nets[name] = round((sell - buy) * q - costs.round_trip_cost(buy * q, sell * q, kind), 2)
    return {"entry_date": day, "net": nets["1x"], "cuts": nets, "side": side, **more}


def work_f(a):
    """Index futures: every session of one index."""
    import pandas as pd
    data_dir, sym = a
    ix = pd.read_parquet(os.path.join(data_dir, "index", f"{sym}.parquet")).drop_duplicates(subset=["timestamp"])
    ix["m"] = E.minute_of(ix.timestamp)
    cal, big, out = [], [], {v: [] for v in F_RULES}
    for d, g in ix.groupby(ix["trading_day"].astype(str)):
        b = E._arrays(g)
        if np.isfinite(b["c"]).sum() < 300 or not np.isfinite(b["o"][0]):
            continue
        cal.append(d)
        c = b["c"]
        x = np.abs(c[S_FIRST + 60:OUT + 1] / c[S_FIRST:OUT - 59] - 1)
        big.append((d, float(np.nanmax(x)) if np.isfinite(x).any() else 0.0))
        D = E.Day(sym, d, d, 0, b, {})
        for v, (sig, st) in F_RULES.items():
            s = sig(D)
            if s:
                side = 1 if s[2] == "CE" else -1
                w = walk(b, s[0] + 1, side, *((0.0025, 0.0075) if st else (None, None)))
                if w:
                    out[v].append(booked(d, w, side, E.lot_size(sym, date.fromisoformat(d)), "future", m=s[0]))
    return f"{sym} fut", cal, big, out


def burst(b):
    """(signal bar, side) of a share's first sudden move of one session, or None. b: o h l c v of 375 minutes."""
    c = b["c"].copy()
    ix = np.maximum.accumulate(np.where(np.isfinite(c), np.arange(E.NMIN), 0))
    c = c[ix]
    cv = np.concatenate([[0.0], np.cumsum(np.nan_to_num(b["v"]))])
    hi, lo = np.fmax.accumulate(b["h"]), np.fmin.accumulate(b["l"])
    m = np.arange(S_FIRST, LAST + 1)
    x = c[m] / c[m - 15] - 1
    vol, before = cv[m + 1] - cv[m - 14], cv[m - 14] / ((m - 14) / 15)
    side = np.where(x > 0, 1, -1)
    ok = np.isfinite(b["c"][m]) & (np.abs(x) >= S_MOVE) & (vol >= S_VOL * before) & (before > 0)
    ok &= np.where(side > 0, c[m] > hi[m - 1], c[m] < lo[m - 1])
    return (int(m[ok.argmax()]), int(side[ok.argmax()])) if ok.any() else None


def work_s(a):
    """Shares: one symbol -> (sessions, biggest 60-minute moves, [candidate rows])."""
    import pyarrow as pa
    import pyarrow.compute as pc
    import pyarrow.parquet as pq
    sym, groups = a
    t = [pq.ParquetFile(p).read_row_group(i, columns=["symbol", "timestamp", "open", "high", "low", "close", "volume"]) for p, i in groups]
    t = pa.concat_tables([x.filter(pc.equal(x["symbol"], sym)) for x in t])
    if not t.num_rows:
        return sym, [], 0, []
    minute = t["timestamp"].to_numpy().astype("datetime64[m]").astype("int64") + 330
    s = B24.sessions_of(minute, {k[0]: t[k].to_numpy() for k in ("open", "high", "low", "close", "volume")})
    cal, big, out = [], 0, []
    for i, (d, n) in enumerate(zip(s[0], s[1])):
        if n < 200:
            continue
        b, day = {k: v[i] for k, v in s[3].items()}, f"{d // 10000}-{d // 100 % 100:02d}-{d % 100:02d}"
        cal.append(day)
        c = b["c"]
        x = np.abs(c[S_FIRST + 60:OUT + 1] / c[S_FIRST:OUT - 59] - 1)
        big += bool(np.isfinite(x).any() and np.nanmax(x) >= 0.05)
        hit = burst(b)
        if hit:
            m, side = hit
            row = {}
            for v, (way, st) in S_RULES.items():
                w = walk(b, m + 1, way * side, *((0.01, 0.03) if st else (None, None)))
                if w:
                    row[v] = booked(day, w, way * side, int(S_RS // w[0]) or 1, "equity_mis", symbol=sym, m=m)
            if row:
                out.append((day, m, sym, row))
    return sym, cal, big, out


def one(fn, d):
    """The trade, with its net at each haircut."""
    base, nets, t = E.haircut, {}, None
    try:
        for name, x in CUTS.items():
            E.haircut = (lambda px, x=x: x * base(px))
            r = fn(d)
            if r is None:
                return None
            nets[name] = r["net"]
            t = r if name == "1x" else t
    finally:
        E.haircut = base
    return {**t, "cuts": nets}


def work(a):
    data_dir, sym, part, parts = a
    cal, big, out = [], [], {v: [] for v in RULES}
    for d in days(data_dir, sym, part, parts):
        cal.append(d.day)
        big.append((d.day, biggest(d)))
        for v, fn in RULES.items():
            t = one(fn, d)
            if t:
                out[v].append(t)
    return f"{sym} opt", cal, big, out


def evaluate(got):
    """got: {sym: (sessions, {rule: trades})}, all sorted by day."""
    RO.N_LAB, RO.N_STUDY = N_LAB, N_STUDY
    old, res = RO.P.SCREEN_MIN_TRADES, {}
    net = lambda ts: sum(t["net"] for t in ts)
    try:
        for sym, (cal, tr) in got.items():
            RO.P.SCREEN_MIN_TRADES = {**old, "intraday": MIN_DISC[sym]}
            vs, cut = B2._var_sr(tr, cal), cal[int(len(cal) * RO.P.DISCOVERY_FRAC)]
            other = got[OTHER[sym]][1] if sym in OTHER else None
            for v, ts in tr.items():
                r = RO.judge(v, ts, cal, vs)
                r["years_ok"], r["other"] = B2.year_ok(ts), None if other is None else round(net(other[v]))
                r["cuts"] = {c: round(sum(t["cuts"][c] for t in ts)) for c in CUTS}
                r["no_best3"] = round(sum(sorted(t["net"] for t in ts)[:-3]))
                r["passes"] = False
                if r["screen"]:
                    fin = [t for t in ts if t["entry_date"] >= cut]
                    r["final_3x"] = round(sum(t["cuts"]["3x"] for t in fin))
                    r["final_no_best3"] = round(sum(sorted(t["net"] for t in fin)[:-3]))
                    r["passes"] = bool(r["final"]["net"] > 0 and r["final"]["pf"] >= FINAL_PF and r["years_ok"] and
                                       r["final_3x"] > 0 and r["final_no_best3"] > 0 and (other is None or r["other"] > 0))
                r["proven"] = bool(r["proven"] and r["passes"])
                res[f"{sym} {v}"] = r
    finally:
        RO.P.SCREEN_MIN_TRADES = old
    return res


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    out = None
    if "--out" in argv:
        i = argv.index("--out")
        out = argv[i + 1]
        del argv[i:i + 2]
    data_dir, src = argv
    with open(os.path.join(src, "nifty200.csv"), encoding="utf-8") as f:
        names = sorted({r["Symbol"].strip() for r in csv.DictReader(f)})
    gi = B24.group_index(src)
    jobs = [(n, [(p, i) for p, i, a, z in gi if a <= n <= z]) for n in names]
    got = {f"{s} opt": ([], {v: [] for v in RULES}) for s in FLOOR}
    big, share = {s: [] for s in got}, []
    with mp.Pool(4) as pool:
        for sym, cal, b, tr in pool.imap_unordered(work, [(data_dir, s, i, 4) for s in FLOOR for i in range(4)]):
            got[sym][0].extend(cal)
            big[sym].extend(b)
            for v, ts in tr.items():
                got[sym][1][v].extend(ts)
        for sym, cal, b, tr in pool.imap_unordered(work_f, [(data_dir, s) for s in FUT]):
            got[sym], big[sym] = (cal, tr), b
        share = pool.map(work_s, jobs, chunksize=2)
    got["SHARES"] = (sorted({d for x in share for d in x[1]}), {v: [] for v in S_RULES})
    seen = {}
    for day, _m, _s, row in sorted((r for x in share for r in x[3]), key=lambda r: r[:3]):
        seen[day] = seen.get(day, 0) + 1
        if seen[day] <= S_DAY:
            for v, t in row.items():
                got["SHARES"][1][v].append(t)
    for sym, (cal, tr) in got.items():
        cal.sort()
        for ts in tr.values():
            ts.sort(key=lambda t: t["entry_date"])
        if sym.endswith("opt"):
            big[sym].sort()
            x = [b[0] if b else 0 for _d, b in big[sym]]
            print(sym, "expiry sessions", len(cal), cal[0], cal[-1], {f">={k}x": sum(v >= k for v in x) for k in (5, 10, 20)})
        elif sym.endswith("fut"):
            print(sym, "sessions", len(cal), cal[0], cal[-1], ">=1% in an hour:", sum(x >= 0.01 for _d, x in big[sym]))
    print("SHARES", len(names), "shares, without data", [x[0] for x in share if not x[1]], "sessions", len(got["SHARES"][0]),
          "share-days", sum(len(x[1]) for x in share), ">=5% in an hour:", sum(x[2] for x in share), "signals", sum(seen.values()))
    res = evaluate(got)
    for k, r in res.items():
        print(k, "n", r["trades"], "win", r["win_rate"], "net", round(r["net"]), "pf", r["pf"], "cuts", r["cuts"], "nb3", r["no_best3"],
              "disc", r["disc"], "screen", r["screen"], "final", r["final"], "yrs", r["by_year"], "other", r["other"],
              "PASS" if r["passes"] else "", "dsr", r["dsr"])
    if out:
        with open(out, "w") as f:
            json.dump({"results": res, "biggest": big, "trades": {s: g[1] for s, g in got.items()}}, f, default=str)
    return 0


if __name__ == "__main__":
    sys.exit(main())
