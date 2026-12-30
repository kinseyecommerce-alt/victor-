"""
stratlab/regular_batch28.py - regular batch 28 (daily search, owner 25 Dec 2026: "Continually find new like this"): does attn_on earn its
money only in the nights after company news? Research only: nothing here trades, and no agent reads it.

QUESTION  attn_on (stratlab/attention.py) buys at 15:21 the large shares whose volume to 15:20 is above 3 x the 20-session mean with the
          price up, and sells at the next opening price. Batch 25 saw a larger first night after big up days WITH company news (+1.0 %
          against +0.5 % without, before costs), and the app books attn_on at delivery costs of about 0.22 % a round trip. If the nights
          without news earn less than the costs, leaving them out would raise the profit per rupee traded.
NEW       attn_on's own signals were never split by what the company had published. Batch 25 tested other trades (one-day moves of 5 %
          and more, bought at the close); batch 26 split the opening gaps.
DATA (none of it committed)
  bars    1-minute bars with volume of the 97 shares attn_on trades (validated_data.UNIVERSE), 3 Jan 2022 .. 13 Nov 2026 (batch 24's files)
  news    batch 25's feeds: the exchange's announcements with their time, its board-meeting notices, its ex-dates
SIGNAL    attention.attention_rule, unchanged: decision bar = the last bar at or before 15:20 (not before 15:15); volume 09:15 .. that bar
          > 3 x the mean full-day volume of the share's previous 20 sessions and its close above the previous session's last close; in at
          the open of the next bar (by 15:24), out at the next session's first print before 09:30; the 10 largest volume ratios a day.
          Left out: a signal whose next session is not the next market day, or whose exit day is an ex-date of the company.
MONEY     Rs 1 lakh a trade, 0.05 % slippage a side (the app's paper setting), delivery costs (costs "equity_cnc": how the app books it).
CLASS OF A SIGNAL  what the company had made public between the previous session's close (15:30) and 15:20 of the day; the first that
          applies:
  results  a results filing, or a board meeting called for results
  news     a filing of a news kind
  none     no filing of a results, news or unclear kind in that time, by a company that does file (any filing in the last 120 days)
  unclear  all others
PRE-REGISTERED (fixed in this file and committed before any result was computed; do not tune to results)
  NO_SILENT     leaves out "none"                 NEWS_ONLY     trades "results" and "news" only
  RESULTS_ONLY  trades "results" only             => N_STUDY = 3. A version only leaves trades out; the place of a left-out trade is not
                given to another share.
JUDGE     regular_batch26.judge, unchanged: gain of a day = minus the net of its left-out trades. DISCOVERY = the first 70 % of the
          sessions: gain > 0 in both halves and t >= 2.5 over the days with a left-out trade. FINAL (the last 30 %), looked at only for
          those: gain > 0 and the version's own net > 0. And over all years: the left-out trades lose without any slippage too, and the
          gain is positive in at least half of the years. At most one version is taken: of the passers the one with the largest discovery
          gain.
REPORT    (not judged) per class: trades, days, the average night before costs with its error (the trades of one day count as one group),
          the net at delivery costs and at futures costs, the net when sold at the 09:16 open, FINAL alone. Not the opening-price check
          of the standing rules: this rule SELLS at the open; the 09:16 exit stands in for it.
KNOWN LIMITS  today's index members; the years to 2025 are the ones attn_on was found on, so its own totals here prove nothing, only the
          split by news is new. The exit is the official opening price, which a real order gets only when it is sent before the opening
          session ends. The time of an announcement is the exchange's own stamp.

    cd algotrader_v4
    python -m stratlab.regular_batch28 check <dir of bhavcopy zips> <dir with ann/ bm/ ca/> <dir with min/>   # counts, no result
    python -m stratlab.regular_batch28 run   <the same three> [--out report.json] [--jobs 4]
"""
from __future__ import annotations

import json
import math
import multiprocessing as mp
import os
import sys
from collections import Counter

import numpy as np

import costs
from . import attention as AT
from . import regular_batch24 as B24
from . import regular_batch25 as B25
from . import regular_batch26 as B26
from . import regular_momrot_pit as P
from . import regular_options as RO

N_LAB = 351135
CLASSES = B26.CLASSES                                                                 # results, news, unclear, none
VERSIONS = {"NO_SILENT": ("none",), "NEWS_ONLY": ("unclear", "none"), "RESULTS_ONLY": ("news", "unclear", "none")}   # the classes left out
N_STUDY = len(VERSIONS)
RS, SLIP = 1e5, 0.0005
DECIDE, EARLIEST, IN_BY, OUT_BY = 365, 360, 369, 15            # bars of a session (0 = 09:15): 15:20, 15:15, 15:24, before 09:30
DECIDE_T = 15 * 60 + 20                                        # the minute of the day a signal is decided at


# ── the signals ───────────────────────────────────────────────────────────────────────────────
def signals(sym, s, prev_day):
    """attn_on's signals of one share [(day, volume ratio, symbol, exit day, entry, exit, exit at 09:16)]; s = B24.sessions_of's result."""
    days, n, last, b = s
    good, out = [int(i) for i in np.flatnonzero(n >= B24.MIN_BARS)], []
    full = {i: float(np.nansum(b["v"][i])) for i in good}
    for q in range(AT.LOOKBACK, len(good) - 1):
        i, nx = good[q], good[q + 1]
        c, o = b["c"][i], b["o"][i]
        seen = np.flatnonzero(np.isfinite(c[:DECIDE + 1]))
        if not len(seen) or seen[-1] < EARLIEST:
            continue
        j = int(seen[-1])
        after = np.flatnonzero(np.isfinite(o[j + 1:IN_BY + 1]))
        if not len(after) or after[0] != 0:                                           # the bar after the decision bar must exist
            continue
        ratio = AT.attention_rule(float(np.nansum(b["v"][i][:j + 1])), [full[g] for g in good[q - AT.LOOKBACK:q]],
                                  float(c[j]), float(last[good[q - 1]]))
        if ratio is None or prev_day.get(days[nx]) != days[i]:
            continue
        ox = b["o"][nx]
        first = np.flatnonzero(np.isfinite(ox[:OUT_BY]))
        if not len(first):
            continue
        later = np.flatnonzero(np.isfinite(ox[1:OUT_BY]))
        out.append((days[i], float(ratio), sym, days[nx], float(o[j + 1]), float(ox[first[0]]),
                    float(ox[1 + later[0]]) if len(later) else float("nan")))
    return out


def top_a_day(rows, per_day=AT.MAX_PER_DAY):
    """The `per_day` largest volume ratios of every day (ties by symbol)."""
    n, keep = Counter(), []
    for r in sorted(rows, key=lambda r: (r[0], -r[1], r[2])):
        n[r[0]] += 1
        if n[r[0]] <= per_day:
            keep.append(r)
    return keep


def money(p0, p1, slip=SLIP, kind="equity_cnc"):
    """Net rupees of one night: bought at p0, sold at p1, RS a trade."""
    e, z = p0 * (1 + slip), p1 * (1 - slip)
    q = int(RS // e)
    return float((z - e) * q - costs.round_trip_cost(e * q, z * q, kind)) if q >= 1 else None


def trade(r):
    """One signal -> its row, or None when the size buys no share."""
    day, ratio, sym, out, p0, p1, p2 = r
    net = money(p0, p1)
    if net is None:
        return None
    return {"symbol": sym, "entry_date": B24.iso(day), "exit_date": B24.iso(out), "ratio": round(ratio, 3), "rs": RS, "net": net,
            "free": money(p0, p1, 0.0), "future": money(p0, p1, SLIP, "future"), "move": p1 / p0 - 1,
            "late": money(p0, p2) if math.isfinite(p2) else net}


# ── the class of a signal ─────────────────────────────────────────────────────────────────────
def signal_class(book, k, prev, day):
    """What company k had made public at 15:20 of `day` since the close of the previous session (both as minutes of 00:00)."""
    a, b = prev + B25.CLOSE_T, day + DECIDE_T
    if book.any("R", k, a, b):
        return "results"
    if book.any("N", k, a, b):
        return "news"
    return "none" if not book.any("S", k, a, b) and book.any("*", k, b - B25.SILENT, b) else "unclear"


def classify(rows, sessions, book, sym, ex):
    """The rows with their class; those of a company the daily files do not know or sold on an ex-date are dropped and counted."""
    prev, out, lost = dict(zip(sessions[1:], sessions[:-1])), [], Counter()
    for r in rows:
        k = sym.get(r["symbol"])
        why = "unknown" if k is None else "ex_date" if (k, B26.midnight(r["exit_date"]) // B25.DAY_T) in ex else None
        if why:
            lost[why] += 1
        else:
            out.append({**r, "cls": signal_class(book, k, B26.midnight(prev[r["entry_date"]]), B26.midnight(r["entry_date"]))})
    return out, lost


# ── the verdicts ──────────────────────────────────────────────────────────────────────────────
def describe(rows, cut):
    """{class: its trades}; the error of the average night treats the trades of one day as one group."""
    out = {}
    for c in (*CLASSES, "all"):
        rs = [r for r in rows if c in ("all", r["cls"])]
        if not rs:
            continue
        x = np.array([r["move"] for r in rs]) * 100
        g = B26.by_day([{**r, "e": e} for r, e in zip(rs, x - x.mean())], "e")
        fin = [r for r in rs if r["entry_date"] >= cut]
        tot = lambda ts, k: round(sum(r[k] for r in ts))
        out[c] = {**B26.shape(rs), "days": len(g), "night_pct": round(float(x.mean()), 3),
                  "error": round(math.sqrt(sum(v * v for v in g.values())) / len(rs), 3),
                  "net_pct": round(100 * float(np.mean([r["net"] / RS for r in rs])), 3), "future": tot(rs, "future"),
                  "no_slippage": tot(rs, "free"),
                  "final": {"trades": len(fin), "net": tot(fin, "net"), "future": tot(fin, "future"),
                            "night_pct": round(100 * float(np.mean([r["move"] for r in fin])), 3) if fin else None}}
    return out


def evaluate(rows, sess):
    """rows: classified trades; sess: the sessions a signal could come from."""
    RO.N_LAB, RO.N_STUDY = N_LAB, N_STUDY
    sr = []
    for left in VERSIONS.values():
        _xs, mu, sd = RO._daily_sr([r for r in rows if r["cls"] not in left], sess)
        sr.append(mu / sd if sd else 0.0)
    var = max(float(np.var(sr, ddof=1)), 1e-6)
    rep = {"n_trials": N_LAB + N_STUDY, "sessions": [sess[0], sess[int(len(sess) * 0.70)], sess[-1], len(sess)],
           "present": B26.shape(rows), "versions": {v: B26.judge(rows, left, sess, var) for v, left in VERSIONS.items()}}
    ok = [v for v in VERSIONS if rep["versions"][v]["passes"]]
    rep["take"] = max(ok, key=lambda v: rep["versions"][v]["h1"] + rep["versions"][v]["h2"]) if ok else None
    rep["describe"] = describe(rows, sess[int(len(sess) * 0.70)])
    return rep


# ── the files ─────────────────────────────────────────────────────────────────────────────────
def _share(a):
    index, names, prev_day = a
    cache, out = {}, []
    for sym in names:
        s = B24.read_symbol(index, sym, cache)
        if s is not None:
            out += signals(sym, s, prev_day)
    return out


def collect(prices, feeds, src, jobs=4):
    """(classified trades, dropped by reason, sessions, counts)."""
    from validated_data import UNIVERSE
    index = B24.group_index(src)
    d, n = B24.read_symbol(index, "NIFTY", {})[:2]
    cal = [x for x, k in zip(d, n) if k >= B24.MIN_BARS]
    prev_day = dict(zip(cal[1:], cal[:-1]))
    names = sorted(UNIVERSE)
    size = math.ceil(len(names) / (jobs * 4))
    days = sorted(f[:-4] for f in os.listdir(prices) if f.endswith(".zip"))
    with mp.Pool(jobs) as pool:
        news = pool.apply_async(B26._feeds, (feeds,))
        got = pool.map_async(_share, [(index, names[i:i + size], prev_day) for i in range(0, len(names), size)], 1)
        daily = dict(zip(days, pool.map(P.read, [os.path.join(prices, x + ".zip") for x in days], 8)))
        raw, (filed, ex) = [r for g in got.get() for r in g], news.get()
    sym, isn = B26.companies(days, daily.get)
    book = B25.Book(filed, sym, isn)
    ex = {(sym.get(s, isn.get(i)), x) for s, i, x in ex}
    kept = [t for t in map(trade, top_a_day(raw)) if t]
    iso = [B24.iso(x) for x in cal]
    rows, lost = classify(kept, iso, book, sym, ex)
    counts = {"shares with a signal": len({r[2] for r in raw}), "signals": len(raw), "top 10 a day": len(kept), **lost,
              **{c: sum(r["cls"] == c for r in rows) for c in CLASSES}}
    return rows, lost, iso[AT.LOOKBACK:-1], counts


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    opt = {}
    for k in ("--out", "--jobs"):
        if k in argv:
            i = argv.index(k)
            opt[k] = argv[i + 1]
            del argv[i:i + 2]
    step, *where = argv
    rows, _lost, sess, counts = collect(*where, jobs=int(opt.get("--jobs", 4)))
    if step == "check":
        print(json.dumps(counts, indent=1))
        return 0
    rep = {"counts": counts, **evaluate(rows, sess)}
    if "--out" in opt:
        json.dump(rep, open(opt["--out"], "w"), indent=1)
    print(json.dumps({k: rep[k] for k in ("n_trials", "sessions", "present", "versions", "take")}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
