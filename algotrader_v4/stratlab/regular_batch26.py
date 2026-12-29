"""
stratlab/regular_batch26.py - regular batch 26 (daily search, owner 25 Dec 2026: "Continually find new like this"): should the
opening-gap strategies leave out the shares whose company published results or news in the night? Research only: nothing here trades, and
no agent reads it.

QUESTION  auc_fade, gap_half and gap_close trade against EVERY opening gap of a large share. On other markets a price move with news
          runs on and one without news turns back (Chan 2003, Savor 2012: the studies behind batch 25). If that holds for opening gaps
          here, the gaps after results or news are the ones that cost money. Same trades, sizes and exits as in the app; a version only
          leaves trades out.
NEW       these gaps were never split by what the company had published. Batch 5's GF_NOEXT used the previous day's price move as a
          stand-in (not added); ev_egap_intraday traded WITH the gap after results (failed, PF 0.84): not tested again.
DATA (none of it committed)
  news    batch 25's feeds: the exchange's announcements with their time, its board-meeting notices, its ex-dates (2012-2026)
  A       batch 24's stored trades and their 1-minute bars, 3 Jan 2022 .. 13 Nov 2026, 1,200 sessions: auc_fade with the exit it has in
          the app since 29 Dec (RUN_2) and gap_half with its present exit
  B       gap_close's rule on the 100 largest shares OF THE TIME: regular_gap_pit's LARGE_GF3_8 (gap 3-8 %, out at the close) on the
          exchange's daily files, 2013-2026
CLASS OF A GAP  what was public at 09:00 of its day; the first that applies:
  results  a results filing, or a board meeting called for results, since 00:00 of the previous session's day
  news     a filing of a news kind after the close (15:30) of the previous session
  none     no filing of a results, news or unclear kind since 00:00 of the previous session's day, by a company that does file (any
           filing in the last 120 days)
  unclear  all others
PRE-REGISTERED (fixed in this file and committed before any result was computed; do not tune to results)
  NO_RESULTS  leaves out "results"          NO_NEWS  leaves out "results" and "news"          SILENT  trades "none" only
              each on auc_fade, gap_half and gap_close = 9 versions; the place of a left-out trade is not given to another share
  GO_NEWS     B's "news" gaps traded WITH the gap: in at the open, out at the close, Rs 1 lakh, 0.05 % a side, equity_mis costs
  => N_STUDY = 10. Trades on an ex-date of the company are left out everywhere, also of the present rule (the app refuses a gap that is
  only the dividend since 29 Dec).
JUDGE
  versions  gain of a day = minus the net of its left-out trades. DISCOVERY = the first 70 % of the sessions: gain > 0 in both halves and
            t >= 2.5 over the days with a left-out trade. FINAL (the last 30 %), looked at only for those: gain > 0 and the version's own
            net > 0. And over all years: the left-out trades lose without any slippage too, and the gain is positive in at least half of
            the years. A strategy takes at most one version: of its passers the one with the largest discovery gain.
  GO_NEWS   regular_batch14.assess: the screen of the regular studies, then FINAL.
REPORT    (not judged) per strategy and class: trades, the average move before costs with its error (trades of one day count as one
          group), the average and total net, the same with the entry one minute late (A) or 0.3 % / 0.5 % worse than the open, how often
          the open was the day's best price (within 0.1 %) and the net of those trades, FINAL alone. Also for auc_fade's old 09:20 exit,
          for gap_close on the app's own shares (A) and for the 100 shares behind the largest (regular_gap_pit's MID_3_8).
KNOWN LIMITS  A: today's index members; its FINAL years were seen by batch 24, only the split by news is new. All entries are the official
          opening price, which a real order gets only when it is sent before the opening session ends (REGULAR_BATCH24.md). The time of an
          announcement is the exchange's own stamp, before 2020-21 without the separate time of publication.

    cd algotrader_v4
    python -m stratlab.regular_batch26 check <dir of bhavcopy zips> <dir with ann/ bm/ ca/> <batch 24's work dir>   # counts, no result
    python -m stratlab.regular_batch26 run   <the same three> [--out report.json] [--jobs 4]
"""
from __future__ import annotations

import datetime as dt
import json
import math
import multiprocessing as mp
import os
import sys
from collections import Counter
from contextlib import contextmanager

import numpy as np

from . import regular_batch14 as B14
from . import regular_batch24 as B24
from . import regular_batch25 as B25
from . import regular_gap_pit as GP
from . import regular_momrot_pit as P
from . import regular_options as RO

N_LAB = 351113
CLASSES = ("results", "news", "unclear", "none")
VERSIONS = {"NO_RESULTS": CLASSES[:1], "NO_NEWS": CLASSES[:2], "SILENT": CLASSES[:3]}          # the classes left out
JUDGED = ("auc_fade", "gap_half", "gap_close")
N_STUDY = len(JUDGED) * len(VERSIONS) + 1
MINUTE = {"auc_fade": ("auc_fade", "RUN_2"), "gap_half": ("gap_half", "now"), "auc_fade_0920": ("auc_fade", "now"),
          "gap_close_app": ("gap_close", "now")}
DAILY = {"gap_close": "LARGE_GF3_8", "mid_3_8": "MID_3_8"}
T_MIN, WORSE, BEST = 2.5, (0.003, 0.005), 0.001
SLIP_GO, RS_DAY = 0.0005, 1e5


# ── the class of a gap ────────────────────────────────────────────────────────────────────────────────────────────────
def midnight(day):
    """Minute number of 00:00 of an ISO date."""
    return dt.date.fromisoformat(day).toordinal() * B25.DAY_T


def gap_class(book, k, prev, day):
    """What company k had made public at 09:00 of `day`; prev = the previous session's day (both as minutes of 00:00)."""
    b = day + B25.OPEN_T
    if book.any("R", k, prev, b):
        return "results"
    if book.any("N", k, prev + B25.CLOSE_T + 1, b):
        return "news"
    quiet = not book.any("N", k, prev, b) and not book.any("S", k, prev, b)
    return "none" if quiet and book.any("*", k, b - B25.SILENT, b) else "unclear"


def classify(rows, sessions, book, sym, ex):
    """The rows with their class; those on an ex-date or of a company the daily files do not know are dropped and counted."""
    prev, out, lost = dict(zip(sessions[1:], sessions[:-1])), [], Counter()
    for r in rows:
        k, day = sym.get(r["symbol"]), midnight(r["entry_date"])
        why = "unknown" if k is None else "ex_date" if (k, day // B25.DAY_T) in ex else None
        if why:
            lost[r["s"], why] += 1
        else:
            out.append({**r, "cls": gap_class(book, k, midnight(prev[r["entry_date"]]), day)})
    return out, lost


# ── the trades ────────────────────────────────────────────────────────────────────────────────────────────────────────
def minute_rows(a):
    """A: one stored trade (row, bars) of batch 24 -> a row for every use of it in MINUTE."""
    (s, _gap, sym, day, side, pc), (o, h, l, c) = a
    out = []
    for name, (base, version) in MINUTE.items():
        if base != s:
            continue
        _lo, _hi, hold, rs, slip = B24.SHARES[s]
        kind, x = (None, 0.0) if version == "now" else B24.SH_VERSIONS[s][version]
        target = (o[0] + pc) / 2 if s == "gap_half" else None

        def net(slip, **kw):
            w = B24.walk(o, h, l, c, side, hold, kind, x, target, **kw)
            return (0.0 if w is None else B24.money(w[0], w[1], side, rs, slip)), w
        n, w = net(slip)
        if n is None or w is None:
            continue
        edge = np.nanmin(l) if side > 0 else np.nanmax(h)
        out.append({"s": name, "symbol": sym, "entry_date": B24.iso(day), "side": side, "rs": rs, "net": n, "free": net(0.0)[0],
                    "move": float(side * (w[1] / w[0] - 1)), "late": net(slip, i0=1)[0],
                    **{f"in{q * 1000:.0f}": net(slip, worse=q)[0] for q in WORSE}, "best": bool(abs(edge / o[0] - 1) <= BEST)})
    return out


@contextmanager
def only(*rules):
    """regular_gap_pit with these rules alone."""
    real = GP.RULES
    GP.RULES = {k: real[k] for k in rules}
    try:
        yield
    finally:
        GP.RULES = real


def daily_rows(days, rows_of, ranges):
    """B: regular_gap_pit's trades; ranges({day: symbols}) -> {day: {symbol: (high, low)}}."""
    names, _O, C, V = P.panel(days, rows_of)
    with only(*DAILY.values()):
        tr = GP.trades(days, rows_of, None, C, V, names)
    need = {}
    for v in DAILY.values():
        for t in tr[v]:
            need.setdefault(t["entry_date"], set()).add(t["symbol"])
    hl, out = ranges(need), []
    for s, v in DAILY.items():
        slip = GP.RULES[v][5]
        for t in tr[v]:
            side, j, day = t["side"], t["j0"], t["entry_date"]
            p0, p1 = t["entry"] / (1 + side * slip), t["exit"] / (1 - side * slip)
            hi, lo = hl[day][t["symbol"]]
            at = {1: bool(abs(lo / p0 - 1) <= BEST), -1: bool(abs(hi / p0 - 1) <= BEST)}
            out.append({"s": s, "symbol": t["symbol"], "entry_date": day, "side": side, "rs": RS_DAY, "net": t["net"],
                        "free": B14.book(days, t["symbol"], j, p0, j, p1, side, 0.0, "equity_mis", RS_DAY)["net"],
                        "move": side * (p1 / p0 - 1), **{f"in{q * 1000:.0f}": t["net"] - p0 * t["qty"] * q for q in WORSE},
                        "best": at[side], "best_go": at[-side], "j": j, "p0": p0, "p1": p1})
    return out


def go_news(rows, days):
    """GO_NEWS: gap_close's news gaps traded with the gap."""
    out = []
    for r in rows:
        if r["s"] == "gap_close" and r["cls"] == "news":
            t = B14.book(days, r["symbol"], r["j"], r["p0"], r["j"], r["p1"], -r["side"], SLIP_GO, "equity_mis", RS_DAY)
            if t is not None:
                t.update({f"in{q * 1000:.0f}": t["net"] - r["p0"] * t["qty"] * q for q in WORSE}, best=r["best_go"])
                out.append(t)
    return out


# ── the judge ─────────────────────────────────────────────────────────────────────────────────────────────────────────
def by_day(rows, key="net"):
    d = {}
    for r in rows:
        d[r["entry_date"]] = d.get(r["entry_date"], 0.0) + r[key]
    return d


def shape(rows):
    """Totals of a set of trades, its worst day and largest drawdown (daily results)."""
    x, d = [r["net"] for r in rows], by_day(rows)
    up, dn = sum(v for v in x if v > 0), -sum(v for v in x if v < 0)
    eq = np.concatenate([[0.0], np.cumsum([d[k] for k in sorted(d)])])
    out = {"trades": len(x), "net": round(sum(x)), "pf": round(up / dn, 3) if dn else None,
           "win": round(sum(v > 0 for v in x) / len(x), 3) if x else None, "worst_day": round(min(d.values(), default=0.0)),
           "drawdown": round(float((np.maximum.accumulate(eq) - eq).max()))}
    for k in ("late", *(f"in{q * 1000:.0f}" for q in WORSE)):
        if rows and k in rows[0]:
            out[k] = round(sum(r[k] for r in rows))
    return out


def judge(rows, left, sess, var_sr):
    """One version (the classes in `left` are not traded) against the present rule on one strategy's rows."""
    mid, cut = sess[int(len(sess) * 0.35)], sess[int(len(sess) * 0.70)]
    gone, kept = [r for r in rows if r["cls"] in left], [r for r in rows if r["cls"] not in left]
    d = {k: -v for k, v in sorted(by_day(gone).items())}
    h1, h2 = sum(x for k, x in d.items() if k < mid), sum(x for k, x in d.items() if mid <= k < cut)
    disc, years = np.array([x for k, x in d.items() if k < cut]), {}
    sd = disc.std(ddof=1) if len(disc) > 1 else 0.0
    t = float(disc.mean() / (sd / math.sqrt(len(disc)))) if sd > 0 else 0.0
    for k, x in d.items():
        years[k[:4]] = years.get(k[:4], 0.0) + x
    free = -sum(r["free"] for r in gone)
    half = bool(years) and 2 * sum(v > 0 for v in years.values()) >= len(years)
    r = {"left_out": len(gone), "gain": round(sum(d.values())), "h1": round(h1), "h2": round(h2), "t": round(t, 2),
         "gain_no_slippage": round(free), "years": {k: round(v) for k, v in years.items()}, "half_the_years": half, **shape(kept),
         "dsr": RO.judge("", kept, sess, var_sr)["dsr"], "screen": bool(h1 > 0 and h2 > 0 and t >= T_MIN), "passes": False}
    if r["screen"]:                                                                  # FINAL: one look, only for these
        fin, own = sum(x for k, x in d.items() if k >= cut), sum(x["net"] for x in kept if x["entry_date"] >= cut)
        r.update(final_gain=round(fin), final_net=round(own), passes=bool(fin > 0 and own > 0 and free > 0 and half))
    return r


def describe(rows, cut):
    """{class: the fade's results}; the error of the average move treats the trades of one day as one group."""
    out = {}
    for c in (*CLASSES, "all"):
        rs = [r for r in rows if c in ("all", r["cls"])]
        if not rs:
            continue
        x = np.array([r["move"] for r in rs]) * 100
        g = by_day([{**r, "e": e} for r, e in zip(rs, x - x.mean())], "e")
        pct = lambda ts, k: round(100 * float(np.mean([r[k] / (r["rs"] if k == "net" else 1) for r in ts])), 3) if ts else None
        best, fin = [r for r in rs if r["best"]], [r for r in rs if r["entry_date"] >= cut]
        out[c] = {**shape(rs), "days": len(g), "move_pct": round(float(x.mean()), 3),
                  "error": round(math.sqrt(sum(v * v for v in g.values())) / len(rs), 3), "net_pct": pct(rs, "net"),
                  "open_best": {"share": round(len(best) / len(rs), 3), "net": round(sum(r["net"] for r in best))},
                  "final": {"trades": len(fin), "move_pct": pct(fin, "move"), "net_pct": pct(fin, "net"), "net": round(sum(r["net"] for r in fin))}}
    return out


def evaluate(rows, go, sess):
    """rows: classified; go: GO_NEWS's trades; sess: {strategy: its sessions}."""
    RO.N_LAB, RO.N_STUDY = N_LAB, N_STUDY
    own = {s: [r for r in rows if r["s"] == s] for s in (*MINUTE, *DAILY)}
    sets = [([r for r in own[s] if r["cls"] not in left], sess[s]) for s in JUDGED for left in VERSIONS.values()] + [(go, sess["gap_close"])]
    sr = []
    for ts, days in sets:
        _xs, mu, sd = RO._daily_sr(ts, days)
        sr.append(mu / sd if sd else 0.0)
    var = max(float(np.var(sr, ddof=1)), 1e-6)
    rep = {"n_trials": N_LAB + N_STUDY, "sessions": {s: [d[0], d[int(len(d) * 0.70)], d[-1], len(d)] for s, d in sess.items()}, "take": {}}
    rep["versions"] = {s: {"present": shape(own[s]), **{v: judge(own[s], left, sess[s], var) for v, left in VERSIONS.items()}} for s in JUDGED}
    for s, vs in rep["versions"].items():
        ok = [v for v in VERSIONS if vs[v]["passes"]]
        if ok:
            rep["take"][s] = max(ok, key=lambda v: vs[v]["h1"] + vs[v]["h2"])
    g = B14.assess({"GO_NEWS": go}, sess["gap_close"], var, lambda _ts: {})[0]
    n = max(1, len(go))
    g.update({f"in{q * 1000:.0f}": round(sum(t[f"in{q * 1000:.0f}"] for t in go)) for q in WORSE},
             open_best={"share": round(sum(t["best"] for t in go) / n, 3), "net": round(sum(t["net"] for t in go if t["best"]))})
    rep["go_news"] = {k: bool(v) if isinstance(v, np.bool_) else v for k, v in g.items()}
    rep["describe"] = {s: describe(own[s], sess[s][int(len(sess[s]) * 0.70)]) for s in own}
    return rep


# ── the files ─────────────────────────────────────────────────────────────────────────────────────────────────────────
def companies(days, rows_of):
    """symbol -> company and ISIN -> company over all daily files, as regular_momrot_pit.panel links them."""
    sym, isn, n = {}, {}, 0
    for d in days:
        for s, i, o, c, _pc, _v in rows_of(d):
            if o > 0 and c > 0:
                k = sym.get(s, isn.get(i))
                if k is None:
                    k, n = n, n + 1
                sym[s] = isn[i] = k
    return sym, isn


def _feeds(folder):
    f = lambda d: os.path.join(folder, d)
    return [*B25.filings(f("ann")), *B25.notices(f("bm"))], list(B25.ex_dates(f("ca")))


def _ranges(a):
    path, names = a
    hl = GP.high_low(path)
    return {s: hl[s] for s in names}


def collect(prices, feeds, work, jobs=4):
    """(classified rows, dropped rows by strategy and reason, sessions, days, the present rules' totals with every trade)."""
    days = sorted(f[:-4] for f in os.listdir(prices) if f.endswith(".zip"))
    path = lambda d: os.path.join(prices, d + ".zip")
    meta = json.load(open(os.path.join(work, "rows.json")))
    with mp.Pool(jobs) as pool:
        news = pool.apply_async(_feeds, (feeds,))
        a = pool.map_async(minute_rows, zip(meta["rows"], np.load(os.path.join(work, "bars.npy"))), 50)
        rows = dict(zip(days, pool.map(P.read, [path(d) for d in days], 8)))
        b = daily_rows(days, rows.get, lambda need: dict(zip(need, pool.map(_ranges, [(path(d), s) for d, s in need.items()], 8))))
        a, (filed, ex) = [r for rs in a.get() for r in rs], news.get()
    sym, isn = companies(days, rows.get)
    book = B25.Book(filed, sym, isn)
    ex = {(sym.get(s, isn.get(i)), d) for s, i, d in ex}
    cal = [B24.iso(d) for d in meta["cal"]]
    (ra, la), (rb, lb) = classify(a, cal, book, sym, ex), classify(b, days, book, sym, ex)
    total = {s: [0, 0.0] for s in (*MINUTE, *DAILY)}
    for r in (*a, *b):
        total[r["s"]][0] += 1
        total[r["s"]][1] += r["net"]
    return ra + rb, la + lb, {**{s: cal for s in MINUTE}, **{s: days[P.WARM:] for s in DAILY}}, days, total


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    opt = {}
    for k in ("--out", "--jobs"):
        if k in argv:
            i = argv.index(k)
            opt[k] = argv[i + 1]
            del argv[i:i + 2]
    step, *where = argv
    rows, lost, sess, days, total = collect(*where, jobs=int(opt.get("--jobs", 4)))
    counts = {s: {"every trade": total[s], **{why: n for (q, why), n in lost.items() if q == s},
                  **{c: sum(r["s"] == s and r["cls"] == c for r in rows) for c in CLASSES}} for s in (*MINUTE, *DAILY)}
    if step == "check":
        print(json.dumps(counts, indent=1))
        return 0
    go = go_news(rows, days)
    rep = {"counts": counts, **evaluate(rows, go, sess)}
    print(json.dumps(rep, indent=1))
    if "--out" in opt:
        with open(opt["--out"], "w") as f:
            json.dump({"report": rep, "rows": rows, "go_news": go}, f)
    return 0


if __name__ == "__main__":
    sys.exit(main())
