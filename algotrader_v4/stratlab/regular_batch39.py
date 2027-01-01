"""
stratlab/regular_batch39.py - regular batch 39: shares in the minutes after COMPANY NEWS PUBLISHED DURING THE SESSION (owner,
1 Jan 2027: "Find more ideas like this for shares", after batch 38's share bursts lost). Research only: nothing here trades.

NEW       batches 25, 26, 28 and 31 read the exchange's announcements too, but traded at a later opening price or split other
          strategies' trades; batch 38 followed bursts without knowing why the share moved. Here the clock starts at the second the
          filing is published and the trade is done minutes later. No earlier study used the time of day of a filing.
DATA      batch 25's announcement and board-meeting feeds and the exchange's daily files (series of the day); batch 24's 1-minute bars
          of every share, Jan 2022 -> Nov 2026 (adjusted for later splits, which no percentage move notices). None of it committed.
EVENT     published = the later of the two stamps of a filing, minute m0 of the session, 09:30 .. 14:30. Per share and day only the FIRST
          filing of one of these classes counts (an earlier one of that day, also before the session, uses the day up):
  res     a results filing (batch 25's group R) on a day whose board meeting had been called for results
  ord     an order win (regular_batch25.is_order)
  news    batch 25's group N, no order win
LIST      series EQ that day; the share traded at least Rs 10 crore a day on average over its 20 sessions before; the session has >= 200 bars.
PRE-REGISTERED (fixed in this file and committed before any result was computed; do not tune to results). Rs 1 lakh a trade, intraday,
both sides, at most the first 10 trades a day (by entry minute, then symbol).
  x = close of bar m0+5 / last close before m0 - 1. GO: |x| >= 1 %, trade in the direction of x at the open of bar m0+6.
     RES_GO_H, ORD_GO_H, NEWS_GO_H   held to 15:15
     RES_GO_S                        the same with a 1 % stop and a 3 % target
     RES_FADE_H, NEWS_FADE_H         against the move, held to 15:15
     BIG_GO_H                        any class, |x| >= 3 %, with the move to 15:15
     ORD_NOW_H                       an order win bought at the open of bar m0+2 whatever the price did, held to 15:15
  => N_STUDY = 8.
FILLS     bar open +- 0.10 % (also 0 and 3 x), intraday share costs; a stop counts before a target inside one bar (regular_batch38.walk).
          No trade when the entry bar has no price or stands at one price at the day's high (buy) / low (sale): nobody sells / buys there.
JUDGE     regular_options.judge over all sessions: DISCOVERY = first 70 %, net > 0 in both halves, PF >= 1.15, >= 150 trades; one FINAL look.
PASSES    screen; FINAL net > 0 and PF >= 1.10; half the years positive; FINAL net > 0 at 3 x the slippage and without its 3 best trades.
          PROVEN additionally DSR >= 0.95 at N = 351,282 + 8.
KNOWN LIMITS  a share locked at its price band cannot be left at 15:15 (counted, `stuck`); the feed's symbol is matched with the price
          file's (unmatched ones are counted); reading the filing within 1-5 minutes needs a program that polls the exchange's page.

    cd algotrader_v4
    python -m stratlab.regular_batch39 check|run <batch 24's source dir> <dir of daily zips> <dir with ann/ bm/> [--out report.json]
"""
from __future__ import annotations

import datetime as dt
import json
import multiprocessing as mp
import os
import sys
from collections import Counter

import numpy as np

import costs

from . import regular_batch17 as B17
from . import regular_batch2 as B2
from . import regular_batch24 as B24
from . import regular_batch25 as B25
from . import regular_batch38 as B38
from . import regular_opt_engine as E
from . import regular_options as RO

N_LAB = 351282
M = E.mins
FIRST, LAST, OUT = M("09:30"), M("14:30"), B38.OUT
WAIT, NOW, MOVE, BIG = 5, 2, 0.01, 0.03
RS, PER_DAY, VALUE, BEFORE, SLIP = 1e5, 10, 1e8, 20, 0.0010
CUTS = {"0x": 0.0, "1x": 1.0, "3x": 3.0}
ANY = ("res", "ord", "news")
# rule: (classes, least move or None = at once, way, stop, target)
RULES = {"RES_GO_H": (("res",), MOVE, 1, None, None), "RES_GO_S": (("res",), MOVE, 1, 0.01, 0.03),
         "RES_FADE_H": (("res",), MOVE, -1, None, None), "ORD_GO_H": (("ord",), MOVE, 1, None, None),
         "ORD_NOW_H": (("ord",), None, 1, None, None), "NEWS_GO_H": (("news",), MOVE, 1, None, None),
         "NEWS_FADE_H": (("news",), MOVE, -1, None, None), "BIG_GO_H": (ANY, BIG, 1, None, None)}
N_STUDY = len(RULES)
FINAL_PF = 1.10


def called(rows):
    """{(symbol, day)} of the board meetings called for results, known before the day."""
    out = set()
    for x in rows:
        t, day = B25.minute(x.get("bm_timestamp")), B25.minute(x.get("bm_date"))
        if day is not None and (t is None or t < day) and B25.BOARD_R.search(f"{x.get('bm_purpose') or ''} {x.get('bm_desc') or ''}"):
            out.add(((x.get("bm_symbol") or "").strip(), day // B25.DAY_T))
    return out


def first_of_day(rows, meetings):
    """{symbol: {day (ordinal): (class, minute of the session)}}: the first filing of a class on each day."""
    memo, best = {}, {}
    for x in rows:
        t, k, s = B25.minute(x.get("an_dt")), x.get("desc") or "", (x.get("symbol") or "").strip()
        if t is None or not s:
            continue
        t = max(t, B25.minute(x.get("exchdisstime")) or t)
        if k not in memo:
            memo[k] = B25.kind_class(k)
        day = t // B25.DAY_T
        c = ("ord" if B25.is_order(k, x.get("attchmntText")) else "news" if memo[k] == "N" else
             "res" if memo[k] == "R" and (s, day) in meetings else None)
        if c and (s not in best or day not in best[s] or t < best[s][day][1]):
            best.setdefault(s, {})[day] = (c, t)
    return {s: {d: (c, t % B25.DAY_T - 555) for d, (c, t) in v.items()} for s, v in best.items()}


def trade(b, c, m0, rule):
    """(entry bar, side, entry price, exit price) of a rule after a filing of class c in minute m0, or None."""
    classes, least, way, stop, target = RULES[rule]
    if c not in classes or not FIRST <= m0 <= LAST:
        return None
    if least is None:
        m, side = m0 + NOW, way
    else:
        seen = b["c"][:m0][np.isfinite(b["c"][:m0])]
        m = m0 + WAIT + 1
        if not len(seen) or not np.isfinite(b["c"][m - 1]) or abs(b["c"][m - 1] / seen[-1] - 1) < least:
            return None
        side = way if b["c"][m - 1] > seen[-1] else -way
    if not np.isfinite(b["o"][m]):
        return None
    edge = np.nanmax(b["h"][:m + 1]) if side > 0 else np.nanmin(b["l"][:m + 1])
    if b["h"][m] == b["l"][m] == edge:
        return None
    w = B38.walk(b, m, side, stop, target)
    return w and (m, side, *w)


def booked(day, sym, c, got):
    m, side, a, z = got
    q, nets = int(RS // a) or 1, {}
    for name, k in CUTS.items():
        p0, p1 = a * (1 + side * k * SLIP), z * (1 - side * k * SLIP)
        buy, sell = (p0, p1) if side > 0 else (p1, p0)
        nets[name] = round((sell - buy) * q - costs.round_trip_cost(buy * q, sell * q, "equity_mis"), 2)
    return {"entry_date": day, "net": nets["1x"], "cuts": nets, "side": side, "symbol": sym, "m": m, "class": c, "in": a, "out": z}


def share(a):
    """One share -> (symbol, sessions, events by class inside the hours, kept events, stuck exits, [(day, m, symbol, rule, row)])."""
    import pyarrow as pa
    import pyarrow.compute as pc
    import pyarrow.parquet as pq
    sym, groups, ev, eq = a
    t = [pq.ParquetFile(p).read_row_group(i, columns=["symbol", "timestamp", "open", "high", "low", "close", "volume"]) for p, i in groups]
    t = pa.concat_tables([x.filter(pc.equal(x["symbol"], sym)) for x in t])
    if not t.num_rows:
        return sym, [], Counter(), Counter(), 0, []
    minute = t["timestamp"].to_numpy().astype("datetime64[m]").astype("int64") + 330
    s = B24.sessions_of(minute, {k[0]: t[k].to_numpy() for k in ("open", "high", "low", "close", "volume")})
    if s is None:
        return sym, [], Counter(), Counter(), 0, []
    value = np.nansum(s[3]["c"] * s[3]["v"], axis=1)
    cal, all_, kept, stuck, out = [], Counter(), Counter(), 0, []
    for i, (d, n) in enumerate(zip(s[0], s[1])):
        day = f"{d // 10000}-{d // 100 % 100:02d}-{d % 100:02d}"
        if n >= 200:
            cal.append(day)
        e = ev.get(dt.date.fromisoformat(day).toordinal())
        if e is None or not FIRST <= e[1] <= LAST:
            continue
        all_[e[0]] += 1
        if n < 200 or i < BEFORE or value[i - BEFORE:i].mean() < VALUE or day not in eq:
            continue
        kept[e[0]] += 1
        b = {k: v[i] for k, v in s[3].items()}
        for v in RULES:
            got = trade(b, *e, v)
            if got:
                j = b["h"][OUT - 5:OUT + 1]
                edge = np.nanmin(b["l"]) if got[1] > 0 else np.nanmax(b["h"])
                stuck += bool(np.isfinite(j).any() and np.nanmax(j) == np.nanmin(b["l"][OUT - 5:OUT + 1]) == edge)
                out.append((day, got[0], sym, v, booked(day, sym, e[0], got)))
    return sym, cal, all_, kept, stuck, out


def series(a):
    """(day, {symbols in series EQ}) of one daily file."""
    folder, day = a
    return day, {r[0] for r in B17.read(os.path.join(folder, day + ".zip")) if r[2] == "EQ"}


def pick(rows):
    """The first PER_DAY trades a day of each rule."""
    out, seen = {v: [] for v in RULES}, Counter()
    for day, _m, _s, v, t in sorted(rows, key=lambda r: r[:4]):
        seen[day, v] += 1
        if seen[day, v] <= PER_DAY:
            out[v].append(t)
    return out


def evaluate(cal, tr):
    RO.N_LAB, RO.N_STUDY = N_LAB, N_STUDY
    vs, cut, res = B2._var_sr(tr, cal), cal[int(len(cal) * RO.P.DISCOVERY_FRAC)], {}
    for v, ts in tr.items():
        r = RO.judge(v, ts, cal, vs)
        fin = [t for t in ts if t["entry_date"] >= cut]
        r["years_ok"] = B2.year_ok(ts)
        r["cuts"] = {c: round(sum(t["cuts"][c] for t in ts)) for c in CUTS}
        r["no_best3"] = round(sum(sorted(t["net"] for t in ts)[:-3]))
        r["passes"] = bool(r["screen"] and r["final"]["net"] > 0 and r["final"]["pf"] >= FINAL_PF and r["years_ok"] and
                           sum(t["cuts"]["3x"] for t in fin) > 0 and sum(sorted(t["net"] for t in fin)[:-3]) > 0)
        r["proven"] = bool(r["proven"] and r["passes"])
        res[v] = r
    return res


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    out = None
    if "--out" in argv:
        i = argv.index("--out")
        out = argv[i + 1]
        del argv[i:i + 2]
    step, src, daily, feeds = argv
    late = [[f for f in B25._files(os.path.join(feeds, k)) if os.path.basename(f)[:4] >= "2022"] for k in ("ann", "bm")]
    sizes = {os.path.basename(f): 0 for f in late[0]}

    def read(files, count=None):
        for f in files:
            rows = B25.rows_of(f)
            if count is not None:
                count[os.path.basename(f)] = len(rows)
            yield from rows
    meetings = called(read(B25._files(os.path.join(feeds, "bm"))))
    ev = first_of_day(read(late[0], sizes), meetings)
    days = sorted(f[:-4] for f in os.listdir(daily) if f.endswith(".zip") and f[:4] >= "2022")
    gi = B24.group_index(src)
    with mp.Pool(4) as pool:
        eq = {}
        for day, names in pool.imap_unordered(series, [(daily, d) for d in days], chunksize=20):
            for n in names:
                eq.setdefault(n, set()).add(day)
        print("filings a month: least", min(sizes.items(), key=lambda x: x[1]), "most", max(sizes.values()), "months", len(sizes),
              "meetings", len(meetings), "daily files", len(days), "shares with an event", len(ev), "symbols in EQ", len(eq), flush=True)
        jobs = [(n, [(p, i) for p, i, a, z in gi if a <= n <= z], ev[n], eq.get(n, set())) for n in sorted(ev)]
        got = pool.map(share, [j for j in jobs if j[1]], chunksize=4)
    print("shares", len(got), "without prices", sum(not g[1] for g in got) + sum(not j[1] for j in jobs), "sessions",
          len({d for g in got for d in g[1]}), "events", dict(sum((g[2] for g in got), Counter())),
          "kept", dict(sum((g[3] for g in got), Counter())), "stuck exits", sum(g[4] for g in got), flush=True)
    tr = pick([r for g in got for r in g[5]])
    print("trades", {v: len(t) for v, t in tr.items()})
    if step == "check":                                                          # counts only, no result
        return 0
    cal = sorted({d for g in got for d in g[1]})
    res = evaluate(cal, tr)
    for k, r in res.items():
        print(k, "n", r["trades"], "win", r["win_rate"], "net", round(r["net"]), "pf", r["pf"], "cuts", r["cuts"], "nb3", r["no_best3"],
              "disc", r["disc"], "screen", r["screen"], "final", r["final"], "yrs", r["by_year"], "PASS" if r["passes"] else "", "dsr", r["dsr"])
    if out:
        with open(out, "w") as f:
            json.dump({"results": res, "sessions": [cal[0], cal[-1], len(cal)], "trades": tr}, f, default=str)
    return 0


if __name__ == "__main__":
    sys.exit(main())
