"""
stratlab/regular_batch55.py - regular batch 55 (owner, 2 Jan 2027: "Find more scalping strategies"): six quick trades of 10 to 30 minutes in shares
and index futures that no earlier study had. Research only.

SOURCES   lead and lag between shares and their market (Lo and MacKinlay 1990); reversal of moves without volume (Campbell, Grossman and Wang 1993;
          Heston, Korajczyk and Sadka 2010, also for the same half hour on following days); brokers closing intraday positions from 15:15 on.
CHECKED   not in the notes, OPEN_SCALP.md or batches 1-54. Near them: bursts ON volume followed or faded to 15:15 (batch 38), first-minute spikes
          (OPEN_SCALP), the last half hour of NIFTY (batch 50), pairs of shares (batch 14).
DATA      1-minute bars Jan 2022 - Nov 2026 of today's NIFTY 200 (survivorship; batch 24's reader), sessions of 200 or more bars; NIFTY and
          BANKNIFTY index minutes stand for their futures (regular_opt_engine's source).
RULES     decided on the CLOSE of bar m, in at the OPEN of bar m + 1, out at the open of the bar `hold` minutes later; both sides
  LAG       the list's average 5-minute move is 0.30 % or more: with it, in the 5 shares that have moved least in that direction; 10 minutes
  RUN       the same moments: against it, in the 5 shares that have moved most; 10 minutes
            (09:45 .. 14:45, the next moment is looked for after the exit, at most 3 a day)
  THIN      a share moves 1.0 % or more in 5 minutes on no more volume than its average 5 minutes of the day so far: against the move; 15
            minutes (09:45 .. 14:45, first time per share and day, the first 10 a day)
  SQUARE    at 15:10: sell the 5 largest gainers since the day's first open, buy the 5 largest losers; out 15:23, while brokers close
            their customers' intraday positions
  HALF      at 14:45: buy the 5 shares with the best average move from 14:45 to 15:15 over the last 20 sessions, sell the 5 worst; 30 minutes
  INDEX     NIFTY and BANKNIFTY drift 0.30 % or more apart within 15 minutes: buy the one behind, sell the one ahead, same money each; 15
            minutes (09:45 .. 14:45, first time a day; one trade = both legs)
   => N_STUDY = 6: N = 351,395 + 6 = 351,401.
MONEY     Rs 5 lakh a share trade (MIS), Rs 20 lakh an index leg; costs.py charges; slippage a side: shares 0.05 %, index 0.02 %.
JUDGE     DISCOVERY = first 70 % of the sessions: 150 or more trades, net > 0 in both halves, PF >= 1.15. Then one FINAL look: net > 0, PF >= 1.10,
          net > 0 also at twice the slippage. Every rule is also shown before all costs: that is the most a perfect, free machine would earn.
PRE-REGISTERED: fixed in this file and committed before any result was computed; do not tune to results.

    python -m stratlab.regular_batch55 test
    python -m stratlab.regular_batch55 check|run <hf data dir> <batch 24's source dir> <work dir>     # check builds the tables, prints counts only
"""
from __future__ import annotations

import csv
import json
import multiprocessing as mp
import os
import sys

import numpy as np

import costs

from . import regular_batch24 as B24
from . import regular_opt_engine as E

N_LAB, N_STUDY, M, N = 351395, 6, E.mins, E.NMIN
FIRST, LAST = M("09:45"), M("14:45")
MOVE, THIN, GAP, PICK, MOST, A_DAY, LOOK = 0.003, 0.01, 0.003, 5, 3, 10, 20
RS, RS_IX, SLIP, SLIP_IX = 5e5, 20e5, 0.0005, 0.0002
RULES = ("LAG", "RUN", "THIN", "SQUARE", "HALF", "INDEX")


def fill(c):
    """Closes carried forward along the last axis."""
    ix = np.maximum.accumulate(np.where(np.isfinite(c), np.arange(c.shape[-1]), 0), axis=-1)
    return np.take_along_axis(c, ix, axis=-1)


def trade(o, f, m, hold, side, rs, slip, kind):
    """(net, net at twice the slippage, before all costs) of one trade in at the open of bar m; None without a price there."""
    a = o[m]
    if not np.isfinite(a) or a <= 0:
        return None
    z = o[m + hold] if np.isfinite(o[m + hold]) else f[m + hold - 1]
    q, out = rs / a, []
    for s in (slip, 2 * slip):
        x, y = a * (1 + side * s), z * (1 - side * s)
        b, e = (x, y) if side > 0 else (y, x)
        out.append((e - b) * q - costs.round_trip_cost(b * q, e * q, kind))
    return out[0], out[1], side * (z - a) * q


def moments(f):
    """[(bar, side)] of LAG and RUN in one session; f = carried closes, shares x minutes."""
    r = np.full(N, np.nan)
    with np.errstate(invalid="ignore"):
        r[5:] = np.nanmean(f[:, 5:] / f[:, :-5] - 1, axis=0)
    out, m = [], FIRST
    while m <= LAST and len(out) < MOST:
        if abs(r[m]) >= MOVE:
            out.append((m, 1 if r[m] > 0 else -1))
            m += 11
        else:
            m += 1
    return out


def thin(f, v):
    """(bar, side of the move) of the first THIN signal of one share's session, or None."""
    m = np.arange(FIRST, LAST + 1)
    cv = np.concatenate([[0.0], np.cumsum(np.nan_to_num(v))])
    x, vol, before = f[m] / f[m - 5] - 1, cv[m + 1] - cv[m - 4], cv[m - 4] / ((m - 4) / 5)
    ok = (np.abs(x) >= THIN) & (vol > 0) & (vol <= before)
    return (int(m[ok.argmax()]), 1 if x[ok.argmax()] > 0 else -1) if ok.any() else None


def ends(score):
    """([lowest PICK], [highest PICK]) of the finite scores."""
    k = [int(i) for i in np.argsort(score, kind="stable") if np.isfinite(score[i])]
    return (k[:PICK], k[-PICK:]) if len(k) >= 4 * PICK else ([], [])


def session(o, c, v, past):
    """{rule: [trade]} of one session; o, c, v shares x minutes, past = the LOOK sessions before: their 14:45 -> 15:15 moves (sessions x shares)."""
    f, out = fill(c), {r: [] for r in RULES[:5]}

    def add(rule, i, m, hold, side):
        t = trade(o[i], f[i], m + 1, hold, side, RS, SLIP, "equity_mis")
        if t:
            out[rule].append(t)
    for m, side in moments(f):
        x = side * (f[:, m] / f[:, m - 5] - 1)
        low, high = ends(x)
        for i in low:
            add("LAG", i, m, 10, side)
        for i in high:
            add("RUN", i, m, 10, -side)
    hit = sorted((h[0], i, h[1]) for i in range(len(f)) for h in [thin(f[i], v[i])] if h)
    for m, i, side in hit[:A_DAY]:
        add("THIN", i, m, 15, -side)
    with np.errstate(invalid="ignore"):
        first = np.array([x[np.isfinite(x)][0] if np.isfinite(x).any() else np.nan for x in o])
        low, high = ends(f[:, M("15:10")] / first - 1)
    for side, k in ((1, low), (-1, high)):
        for i in k:
            add("SQUARE", i, M("15:10"), 12, side)
    if len(past) == LOOK:
        low, high = ends(np.where(np.isfinite(past).sum(axis=0) >= LOOK - 2, np.nansum(past, axis=0), np.nan))
        for side, k in ((1, high), (-1, low)):
            for i in k:
                add("HALF", i, M("14:45"), 29, side)
    return out


def half(c):
    f = fill(c)
    with np.errstate(invalid="ignore"):
        return f[:, M("15:15")] / f[:, M("14:45")] - 1


def apart(oa, ca, ob, cb):
    """The INDEX trade of one session: a and b are the two indices' opens and closes."""
    fa, fb = fill(ca), fill(cb)
    for m in range(FIRST, LAST + 1):
        g = (fa[m] / fa[m - 15]) - (fb[m] / fb[m - 15])
        if abs(g) >= GAP:
            s = -1 if g > 0 else 1
            t = [trade(oa, fa, m + 1, 15, s, RS_IX, SLIP_IX, "future"), trade(ob, fb, m + 1, 15, -s, RS_IX, SLIP_IX, "future")]
            return [tuple(x + y for x, y in zip(*t))] if None not in t else []
    return []


# ── data ──
def read_share(a):
    import pyarrow as pa
    import pyarrow.compute as pc
    import pyarrow.parquet as pq
    sym, groups = a
    t = [pq.ParquetFile(p).read_row_group(i, columns=["symbol", "timestamp", "open", "close", "volume"]) for p, i in groups]
    t = pa.concat_tables([x.filter(pc.equal(x["symbol"], sym)) for x in t])
    if not t.num_rows:
        return sym, [], None
    minute = t["timestamp"].to_numpy().astype("datetime64[m]").astype("int64") + 330
    k = {"open": "open", "high": "close", "low": "close", "close": "close", "volume": "volume"}
    s = B24.sessions_of(minute, {x[0]: t[y].to_numpy() for x, y in k.items()})
    keep = np.nonzero(np.asarray(s[1]) >= 200)[0]
    return sym, [int(s[0][i]) for i in keep], np.stack([np.asarray(s[3][x])[keep] for x in "ocv"]).astype("float32")


def tables(src, work):
    """(days, names, memory map: o c v x sessions x shares x minutes)"""
    p, j = os.path.join(work, "b55.npy"), os.path.join(work, "b55.json")
    if not os.path.exists(j):
        with open(os.path.join(src, "nifty200.csv"), encoding="utf-8") as f:
            names = sorted({r["Symbol"].strip() for r in csv.DictReader(f)})
        gi = B24.group_index(src)
        with mp.Pool(3) as pool:
            got = [x for x in pool.imap(read_share, [(n, [(q, i) for q, i, a, z in gi if a <= n <= z]) for n in names]) if x[1]]
        days = sorted({d for _s, ds, _x in got for d in ds})
        days = [d for d in days if sum(d in set(ds) for _s, ds, _x in got[::10]) >= len(got[::10]) / 2]
        at = {d: i for i, d in enumerate(days)}
        X = np.lib.format.open_memmap(p, mode="w+", dtype="float32", shape=(3, len(days), len(got), N))
        X[:] = np.nan
        for n, (_s, ds, x) in enumerate(got):
            k = [i for i, d in enumerate(ds) if d in at]
            X[:, [at[ds[i]] for i in k], n] = x[:, k]
        X.flush()
        with open(j, "w") as f:
            json.dump([days, [x[0] for x in got]], f)
    with open(j) as f:
        days, names = json.load(f)
    return days, names, np.load(p, mmap_mode="r")


def indices(data_dir):
    import pandas as pd
    out = {}
    for sym in ("NIFTY", "BANKNIFTY"):
        ix = pd.read_parquet(os.path.join(data_dir, "index", f"{sym}.parquet")).drop_duplicates(subset=["timestamp"])
        ix["m"] = E.minute_of(ix.timestamp)
        for d, g in ix.groupby(ix["trading_day"].astype(str)):
            b = E._arrays(g)
            if np.isfinite(b["c"]).sum() >= 300 and np.isfinite(b["c"][0]):
                out.setdefault(d, {})[sym] = b
    return {d: x for d, x in sorted(out.items()) if len(x) == 2}


def work_days(a):
    work, k = a
    _days, _names, X = tables(None, work)
    return [(i, session(*(np.array(X[j, i], dtype=float) for j in range(3)),
                        np.array([half(np.array(X[1, n], dtype=float)) for n in range(i - LOOK, i)]) if i >= LOOK else [])) for i in k]


def judge(rows, sessions):
    """rows: [(session index, trade)]"""
    cut = int(0.7 * sessions)

    def part(lo, hi):
        t = [(i, *x) for i, x in rows if lo <= i < hi]
        if not t:
            return {"trades": 0}
        n, two, raw = (np.array([x[k] for x in t]) for k in (1, 2, 3))
        h = np.array([x[0] < (lo + hi) / 2 for x in t])
        day = np.bincount([x[0] - lo for x in t], n, hi - lo)
        return {"trades": len(t), "net_L": round(n.sum() / 1e5, 2), "halves_L": [round(n[h].sum() / 1e5, 2), round(n[~h].sum() / 1e5, 2)],
                "pf": round(float(n[n > 0].sum() / max(-n[n < 0].sum(), 1e-9)), 3), "won_%": round(100 * float((n > 0).mean())),
                "before_costs_L": round(raw.sum() / 1e5, 2), "twice_slip_L": round(two.sum() / 1e5, 2), "worst_rs": round(float(n.min())),
                "t": round(float(day.mean() / (day.std(ddof=1) or 1e9) * len(day) ** 0.5), 2)}
    d = part(0, cut)
    ok = d["trades"] >= 150 and min(d["halves_L"]) > 0 and d["pf"] >= 1.15
    out = {"disc": d, "screen": bool(ok), "final": "not looked at (screen failed)", "passes": False}
    if ok:
        out["final"] = f = part(cut, sessions)
        out["passes"] = bool(f["trades"] and f["net_L"] > 0 and f["pf"] >= 1.10 and f["twice_slip_L"] > 0)
    return out


def test():
    flat = np.full((40, N), 100.0)
    v = np.full((40, N), 10.0)
    c = flat.copy()
    c[:30, 60:] = 101.0                                                # 30 of 40 shares jump 1 % at bar 60: the list moves 0.75 %
    assert moments(c)[0] == (60, 1) and len(moments(c)) == 1 and moments(flat) == []
    o = c.copy()
    o[35:, 65:] = 101.0
    s = session(o, c, v, [])
    assert len(s["LAG"]) == 5 and len(s["RUN"]) == 5 and not s["HALF"] and len(s["SQUARE"]) == 10
    assert thin(c[0], v[0]) == (60, 1) and thin(flat[0], v[0]) is None
    big = v[0].copy()
    big[56:61] = 1000
    assert thin(c[0], big) is None, "a move on volume is not thin"
    later = c.copy()
    later[:, 75:] = 50.0                                               # nothing after the decision changes it
    assert moments(later)[0] == (60, 1) and thin(later[0], v[0]) == (60, 1)
    t = trade(np.r_[np.full(50, 100.0), np.full(N - 50, 101.0)], flat[0], 49, 10, 1, RS, SLIP, "equity_mis")
    assert abs(t[2] - 5000) < 1e-6 and 4000 < t[0] < 4600 and t[1] < t[0], t
    assert trade(np.full(N, np.nan), flat[0], 49, 10, 1, RS, SLIP, "equity_mis") is None
    a, b = np.full(N, 100.0), np.full(N, 100.0)
    a[100:] = 100.5
    back = a.copy()
    back[101:] = 100.5
    back[112:] = 100.0
    x = apart(back, back, b, b)
    assert len(x) == 1 and x[0][2] > 9_000, x                          # the one ahead is sold and comes back
    assert apart(b, b, b, b) == []
    past = np.tile(np.linspace(-1, 1, 40), (LOOK, 1))
    assert len(session(flat, flat, v, past)["HALF"]) == 10
    print("tests ok")


def main(argv) -> int:
    if argv[0] == "test":
        test()
        return 0
    step, data_dir, src, work = argv
    days, names, X = tables(src, work)
    ix = indices(data_dir)
    print(json.dumps({"N": N_LAB + N_STUDY, "shares": len(names), "sessions": [days[0], days[-1], len(days)],
                      "index_sessions": [min(ix), max(ix), len(ix)],
                      "minutes_with_a_price_%": [round(100 * float(np.isfinite(X[1, i]).mean())) for i in range(0, len(days), 150)]}), flush=True)
    if step == "check":
        return 0
    rows = {r: [] for r in RULES}
    with mp.Pool(4) as pool:
        for got in pool.imap(work_days, [(work, list(range(a, min(a + 25, len(days))))) for a in range(0, len(days), 25)]):
            for i, s in got:
                for r, ts in s.items():
                    rows[r] += [(i, t) for t in ts]
    for i, b in enumerate(ix.values()):
        rows["INDEX"] += [(i, t) for t in apart(b["NIFTY"]["o"], b["NIFTY"]["c"], b["BANKNIFTY"]["o"], b["BANKNIFTY"]["c"])]
    for r in RULES:
        print(json.dumps({r: judge(rows[r], len(ix) if r == "INDEX" else len(days))}), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
