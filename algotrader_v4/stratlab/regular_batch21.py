"""
stratlab/regular_batch21.py - regular batch 21 (owner's request 27 Dec 2026: "Find few more ways of trading this is very low
margin current system"): trades around the exchange's F&O ban list, a trigger no earlier study and no builder block used
(builder/v21 listed it as not testable). Research only: nothing here trades.

DATA    the NSE daily files of regular_batch17 (2012-01 .. 2026-12-14, EQ prices, splits removed) plus the exchange's daily
        "securities in ban period" file (archives/fo/sec_ban/fo_secban_DDMMYYYY.csv), one a session. A share goes on the list
        when its F&O open interest passes 95 % of the market-wide limit and comes off at 80 % or less; while it is on the list
        nobody may ADD F&O positions in it, the cash market trades as usual. The list for session j is published after the
        close of j-1, so every rule below knows it before the open of j.
EVENTS  ON(j)   on the list for j        IN(j)   on the list for j, not for j-1        OUT(j)   on the list for j-1, not for j
        A session with no file, or whose file carries another date (the archive has two such copies, 19 Feb and 25 Aug
        2014), has no ON, IN or OUT, and the session after it no IN or OUT.
        The share must have traded on j-1 and have an open on j. The list names a share by its symbol of that day.
PRE-REGISTERED (fixed in this file and committed before any result was computed; do not tune to results). Rs 1 lakh a trade,
entry at the open of j. At most 10 positions a rule and one a company; ties: the larger traded value of j-1 first, then the name.
   day rules (MIS, out at the close of j)
     BANIN_L      IN(j): buy                               BANIN_S      IN(j): short
     BANIN_FADE   IN(j): against the move of the 5 sessions before (close j-1 over close j-6): up -> short, down -> buy
     BANIN_MOM    IN(j): with that move
     BANON_L      ON(j): buy                               BANON_S      ON(j): short
     BANOUT_L     OUT(j): buy                              BANOUT_S     OUT(j): short
   held rules (out at the open of the exit session)
     BANIN_5      IN(j): buy, hold 5 sessions (delivery)
     BANIN_OUT    IN(j): buy, sell at the open of the first session whose list no longer holds the share, 20 sessions at most
     BANOUT_5     OUT(j): buy, hold 5                      BANOUT_20    OUT(j): buy, hold 20
     BANOUT_5_S   OUT(j): short the stock future, hold 5 (the cash price stands in for the future; futures costs)
   => N_STUDY = 13.  Slippage 0.10 % a side. A held exit with no open: the first open within 21 sessions; none: a buy gets half
      the last close, a short pays 1.5 x.
JUDGE   day rules and the futures short: raw net. Held buys: excess over the equal-weight list of ranks 1-200 (rebuilt monthly
        from the past only, regular_batch17's LIST) for the same money and opens. regular_options.judge: DISCOVERY = first
        70 %, both halves > 0, PF >= 1.15, >= 150 trades; one FINAL look. DSR at N = 350,996 + 13.
ADD     as batch 17: screen; FINAL net > 0, PF >= 1.10; half the years positive; FINAL > 0 with doubled slippage, without its
        3 best trades and in raw net.
KNOWN LIMITS  the opening price may not be available for Rs 1 lakh; the file's close is the last half hour's average, an MIS
        trade leaves before it; a cash short needs the share to be allowed for MIS that day; one stock future is a lot of
        Rs 5-10 lakh and its basis is ignored; dividends are not adjusted; a list symbol with no EQ / BE price row is counted
        (`no_price_row`), not traded.

    cd algotrader_v4
    python -m stratlab.regular_batch21 <dir of bhavcopy zips> <dir of ban files yyyy-mm-dd.csv> [--out report.json]
"""
from __future__ import annotations

import json
import os
import re
import sys

import numpy as np

from . import regular_batch2 as B2
from . import regular_batch14 as B14
from . import regular_batch17 as B17
from . import regular_momrot_pit as P
from . import regular_options as RO

N_LAB = 350996
#        rule: (event, side: 1 buy / -1 short / 0 by the 5-session move, hold: "day" / sessions / "out")
RULES = {"BANIN_L": ("in", 1, "day"), "BANIN_S": ("in", -1, "day"), "BANIN_FADE": ("in", 0, "day"), "BANIN_MOM": ("in", 0, "day"),
         "BANON_L": ("on", 1, "day"), "BANON_S": ("on", -1, "day"), "BANOUT_L": ("out", 1, "day"), "BANOUT_S": ("out", -1, "day"),
         "BANIN_5": ("in", 1, 5), "BANIN_OUT": ("in", 1, "out"), "BANOUT_5": ("out", 1, 5), "BANOUT_20": ("out", 1, 20),
         "BANOUT_5_S": ("out", -1, 5)}
VARIANTS = tuple(RULES)
N_STUDY = len(VARIANTS)
SLIP, SLOTS, MAX_HOLD = 0.0010, 10, 20
ROW = re.compile(r"^\s*\d+\s*,\s*([^,\s]+)")
HEAD = re.compile(r"securities in ban for trade date\s+(\d{1,2})-([a-z]{3})[a-z]*-(\d{4})", re.I)
MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")


def read_ban(path, day):
    """The symbols of session `day`'s ban file (an empty list: nobody in ban); None when there is no file for that day."""
    try:
        with open(path, encoding="latin-1") as f:
            lines = f.read().splitlines()
    except OSError:
        return None
    m = HEAD.search(lines[0]) if lines else None
    if not m or m.group(2).lower() not in MONTHS:
        return None
    if "%s-%02d-%02d" % (m.group(3), MONTHS.index(m.group(2).lower()) + 1, int(m.group(1))) != day:
        return None
    return [x.group(1).upper() for x in map(ROW.match, lines[1:]) if x]


def panel(days, rows_of):
    """regular_batch17.panel and {every symbol ever seen: company number}, numbered exactly as that panel numbers them."""
    sym, isn, n = {}, {}, [0]

    def rows(d):
        out = rows_of(d)
        for s, i, _ser, o, _h, _l, c, *_ in out:
            if o <= 0 or c <= 0:
                continue
            k = sym.get(s, isn.get(i))
            if k is None:
                k, n[0] = n[0], n[0] + 1
            sym[s] = isn[i] = k
        return out

    names, A, BE, G = B17.panel(days, rows)
    assert n[0] == len(names) and all(sym[s] == k for k, s in enumerate(names)), "symbol map differs from the panel"
    return names, A, BE, G, sym


def events(days, sym, ban_of):
    """on[j] = the companies on session j's list (None: no file), IN[j], OUT[j], list symbols with no price row."""
    on, lost = [], 0
    for d in days:
        b = ban_of(d)
        on.append(None if b is None else {sym[s] for s in b if s in sym})
        lost += 0 if b is None else sum(s not in sym for s in b)
    both = lambda j: j > 0 and on[j] is not None and on[j - 1] is not None      # noqa: E731
    IN = [sorted(on[j] - on[j - 1]) if both(j) else [] for j in range(len(days))]
    OUT = [sorted(on[j - 1] - on[j]) if both(j) else [] for j in range(len(days))]
    return on, IN, OUT, lost


def leave(O, C, i, b, side):
    """(session, price): the first open from session b within 21; none: a buy gets half the last close, a short pays 1.5 x."""
    w = np.nonzero(np.isfinite(O[i, b:b + 21]))[0]
    if len(w):
        return b + int(w[0]), float(O[i, b + w[0]])
    last = float(C[i, np.nonzero(np.isfinite(C[i, :b]))[0][-1]])
    return min(b + 20, O.shape[1] - 1), (0.5 if side > 0 else 1.5) * last


def run(days, names, A, sym, ban_of):
    """({rule: trades}, counts)."""
    O, C, V, T = A["o"], A["c"], A["v"], len(days)
    on, IN, OUT, lost = events(days, sym, ban_of)
    src = {"in": IN, "out": OUT, "on": [sorted(x or ()) for x in on]}
    lists = {}
    for j in range(P.WARM, T):
        if days[j][:7] not in lists:
            lists[days[j][:7]] = np.array(P.the_list(C, V, j, 0, 200), int)
    ix, res = B17.bench(days, O, lists), {v: [] for v in VARIANTS}
    for v in VARIANTS:
        ev, side0, hold = RULES[v]
        busy = {}
        for j in range(P.WARM, T):
            busy = {i: b for i, b in busy.items() if b > j}
            who = [i for i in src[ev][j] if np.isfinite(O[i, j]) and np.isfinite(C[i, j - 1])]
            who.sort(key=lambda i: (-(float(V[i, j - 1]) if np.isfinite(V[i, j - 1]) else 0.0), names[i]))
            for i in who:
                if len(busy) >= SLOTS:
                    break
                if i in busy:
                    continue
                side = side0
                if not side:
                    r = C[i, j - 1] / C[i, j - 6] - 1
                    if not np.isfinite(r) or r == 0:
                        continue
                    side = (-1 if r > 0 else 1) * (1 if v == "BANIN_FADE" else -1)
                if hold == "day":
                    if not np.isfinite(C[i, j]):
                        continue
                    b, p1, kind = j, float(C[i, j]), "equity_mis"
                else:
                    b = j + hold if hold != "out" else next(
                        (k for k in range(j + 1, min(j + MAX_HOLD, T)) if on[k] is not None and i not in on[k]), j + MAX_HOLD)
                    if b >= T:
                        continue
                    (b, p1), kind = leave(O, C, i, b, side), "future" if side < 0 else "equity_cnc"
                t = B14.book(days, names[i], j, float(O[i, j]), b, p1, side, SLIP, kind, 1e5)
                if t is None:
                    continue
                if hold != "day" and side > 0:
                    k = (ix[b] / ix[j] - 1) * O[i, j] * t["qty"]
                    t.update(net_raw=t["net"], net=round(t["net"] - k, 2), net_2x=round(t["net_2x"] - k, 2))
                busy[i] = max(b, j + 1)
                res[v].append(t)
    known = [x for x in on[P.WARM:] if x is not None]
    return res, {"sessions_with_a_list": len(known), "sessions_without": T - P.WARM - len(known), "no_price_row": lost,
                 "on": sum(map(len, known)), "in": sum(map(len, IN[P.WARM:])), "out": sum(map(len, OUT[P.WARM:]))}


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    out = None
    if "--out" in argv:
        i = argv.index("--out")
        out = argv[i + 1]
        del argv[i:i + 2]
    days = sorted(f[:-4] for f in os.listdir(argv[0]) if f.endswith(".zip"))
    names, A, _be, _g, sym = panel(days, lambda d: B17.read(os.path.join(argv[0], d + ".zip")))
    tr, counts = run(days, names, A, sym, lambda d: read_ban(os.path.join(argv[1], d + ".csv"), d))
    sess = days[P.WARM:]
    RO.N_LAB, RO.N_STUDY = N_LAB, N_STUDY
    res = [B14.assess({v: ts}, sess, B2._var_sr(tr, sess), lambda _ts: {})[0] for v, ts in tr.items()]
    cut = sess[int(len(sess) * RO.P.DISCOVERY_FRAC)]
    for r in res:
        ts = tr[r["id"]]
        r["raw"], r["screen"] = round(sum(t.get("net_raw", t["net"]) for t in ts)), bool(r["screen"])
        if r["screen"]:
            r["final_raw"] = round(sum(t.get("net_raw", t["net"]) for t in ts if t["entry_date"] >= cut))
            r["passes"] = bool(r["passes"] and r["final_raw"] > 0)
    rep = {"n_trials": N_LAB + N_STUDY, "sessions": [sess[0], sess[-1], len(sess), cut], "counts": counts, "results": res,
           "add": [r["id"] for r in res if r["passes"]]}
    print(json.dumps(rep, indent=1, default=str))
    if out:
        with open(out, "w") as f:
            json.dump({"report": rep, "trades": tr}, f, default=str)
    return 0


if __name__ == "__main__":
    sys.exit(main())
