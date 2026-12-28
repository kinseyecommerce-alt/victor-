"""
stratlab/regular_batch23.py - regular batch 23 (daily search, 28 Dec 2026; owner 27 Dec 2026: "Find few more ways of trading
this is very low margin current system"): F&O CROWDING before a ban - how much of its market-wide position limit a share's
open interest uses, read from a daily exchange file no earlier study and no builder block used. Research only: nothing here
trades.

DATA    regular_batch21's price panel (NSE daily files 2012-01 .. 2026-12-14, EQ prices, splits removed) plus the exchange's
        daily combined open-interest file (archives/nsccl/mwpl/combineoi_DDMMYYYY.zip), one a session: per F&O share the
        market-wide position limit (MWPL), the open interest of all exchanges and the "Limit for Next Day" = 95 % of the MWPL
        minus the open interest the exchange counts against it (gross open interest; the delta-weighted "future equivalent"
        one under SEBI's 2025 rule), or the words "No Fresh Positions" for a share in its ban period. Session j-1's file is
        made after the close of j-1 (the ban list for j is read from it), so every rule below knows it before the open of j.
USE     u(j) = 0.95 - limit / MWPL of session j's file = the share of the limit in use by the exchange's own count. A share
        with no row, or marked "No Fresh Positions", has no u that session. A session with no file, or whose file carries
        another date, has no u at all.
EVENTS  of session j, for a share with a u in the files of j-1 AND j-2 (so it is on the ban list of neither j nor j-1: the
        first ban day and the first day off the list are regular_batch21's events, not these), whose MWPL moved 2 % or less
        between the two files (no limit revision, no split), that traded on j-1 and j-2 and has an open on j:
          X80      u(j-2) < 0.80 <= u(j-1)                 X90      u(j-2) < 0.90 <= u(j-1)
          SURGE    x >= +0.05                              DROP     x <= -0.05
        x = [u(j-1) - u(j-2)] minus the median of that change over all shares with a u in both files and a steady MWPL (20
        such shares at least, else no SURGE / DROP that session), so an expiry day's fall in everybody's open interest is
        no event. "The move" = close(j-1) / close(j-2) - 1; a share with no move has no WITH / FADE / UP / DN trade.
PRE-REGISTERED (fixed in this file and committed before any result was computed; do not tune to results). Rs 1 lakh a trade,
entry at the open of j. At most 10 positions a rule and one a company; ties: the larger traded value of j-1 first, then the name.
   day rules (MIS, out at the close of j)
     CROSS80_L    X80: buy                                 CROSS80_S    X80: short
     CROSS90_L    X90: buy                                 CROSS90_S    X90: short
     SURGE_WITH   SURGE: with the move                     SURGE_FADE   SURGE: against the move
     DROP_WITH    DROP: with the move                      DROP_FADE    DROP: against the move
   held rules (5 sessions, out at the open of j+5)
     CROSS90_5_S  X90: short the stock future (the cash price stands in for the future; futures costs)
     SURGE_UP_5   SURGE after an up move ("long build-up"): buy (delivery)
     SURGE_DN_5   SURGE after a down move ("short build-up"): short the stock future
   => N_STUDY = 11.  Slippage 0.10 % a side. A held exit with no open: regular_batch21.leave (the first open within 21 sessions;
      none: a buy gets half the last close, a short pays 1.5 x).
JUDGE   day rules and the futures shorts: raw net. The held buy: excess over the equal-weight list of ranks 1-200 (rebuilt
        monthly from the past only, regular_batch17's LIST) for the same money and opens. regular_options.judge: DISCOVERY =
        first 70 %, both halves > 0, PF >= 1.15, >= 150 trades; one FINAL look. DSR at N = 351,016 + 11.
ADD     as batches 17 and 21: screen; FINAL net > 0, PF >= 1.10; half the years positive; FINAL > 0 with doubled slippage,
        without its 3 best trades and in raw net.
OPEN    every rule enters at the day's opening price, so for every rule that passes the screen the standing check of batch 22
        is part of the report (regular_batch5_open.open_check on this panel): the trades, and the share of the profit, from
        days whose open was the best price of the day for the trade (within 0.1 %), and the result with every entry 0.1 / 0.2 /
        0.3 / 0.5 % worse than the open.
KNOWN LIMITS  the opening price may not be available for Rs 1 lakh; the file's close is the last half hour's average, an MIS
        trade leaves before it; a cash short needs the share to be allowed for MIS that day; one stock future is a lot of
        Rs 5-10 lakh and its basis is ignored; dividends are not adjusted; the count behind the limit changed under SEBI's 2025
        rule (delta-weighted), so a u of 2026 is not the u of 2018; a file symbol with no EQ / BE price row is counted
        (`no_price_row`), not traded.

    cd algotrader_v4
    python -m stratlab.regular_batch23 <dir of bhavcopy zips> <dir of combineoi zips yyyy-mm-dd.zip> [--out report.json]
"""
from __future__ import annotations

import csv
import io
import json
import os
import re
import sys
import zipfile

import numpy as np

from . import regular_batch2 as B2
from . import regular_batch5_open as B5O
from . import regular_batch14 as B14
from . import regular_batch17 as B17
from . import regular_batch21 as RB21
from . import regular_momrot_pit as P
from . import regular_options as RO

N_LAB = 351016
#        rule: (event, side: 1 buy / -1 short / "with" / "fade" the move, hold: "day" or sessions)
RULES = {"CROSS80_L": ("x80", 1, "day"), "CROSS80_S": ("x80", -1, "day"),
         "CROSS90_L": ("x90", 1, "day"), "CROSS90_S": ("x90", -1, "day"),
         "SURGE_WITH": ("surge", "with", "day"), "SURGE_FADE": ("surge", "fade", "day"),
         "DROP_WITH": ("drop", "with", "day"), "DROP_FADE": ("drop", "fade", "day"),
         "CROSS90_5_S": ("x90", -1, 5), "SURGE_UP_5": ("surge_up", 1, 5), "SURGE_DN_5": ("surge_dn", -1, 5)}
VARIANTS = tuple(RULES)
N_STUDY = len(VARIANTS)
SLIP, SLOTS = 0.0010, 10
CAP = 0.95                    # the exchange's "Limit for Next Day" = CAP x MWPL - the open interest it counts
LEVELS = {"x80": 0.80, "x90": 0.90}
JUMP = 0.05                   # SURGE / DROP: the change of u, less the session's median change
MWPL_TOL = 0.02               # a limit that moved more than this between two files: no event
MIN_NAMES = 20                # shares needed for the session's median change
EVENTS = ("x80", "x90", "surge", "drop", "surge_up", "surge_dn")
DATE = re.compile(r"^\s*(\d{1,2})-([A-Za-z]{3})[A-Za-z]*-(\d{4}|\d{2})\s*$")


def _iso(text):
    """'11-DEC-2026' / '15-Mar-17' -> '2026-12-11' / '2017-03-15'; None when the text is no such date."""
    m = DATE.match(text or "")
    if not m or m.group(2).lower() not in RB21.MONTHS:
        return None
    y = int(m.group(3))
    return "%04d-%02d-%02d" % (y + 2000 if y < 100 else y, RB21.MONTHS.index(m.group(2).lower()) + 1, int(m.group(1)))


def _trim(r):
    """A row without its empty last fields (some files end every line, or only the header, with commas)."""
    while r and not r[-1].strip():
        r = r[:-1]
    return r


def parse_oi(text, day):
    """{symbol: (MWPL, u or None)} of session `day`'s combined open-interest file; None when the text is not that session's
    file. u = CAP - limit / MWPL; None for a share marked "No Fresh Positions". The first row of a symbol counts."""
    rows = [_trim(r) for r in csv.reader(io.StringIO(text))]
    head = [h.strip().lower() for h in rows[0]] if rows else []
    try:
        cd, cs, cm, cl = (head.index(x) for x in ("date", "nse symbol", "mwpl", "limit for next day"))
    except ValueError:
        return None
    if not cd < cs < cm < cl:
        return None
    out, seen = {}, False
    for r in rows[1:]:
        extra = len(r) - len(head)                  # a comma inside the company's name shifts the later columns
        if extra < 0:
            continue
        d = _iso(r[cd])
        if d is None:
            continue
        if d != day:
            return None
        seen = True
        s, lim = r[cs + extra].strip().upper(), r[cl + extra].strip()
        try:
            m = float(r[cm + extra])
            u = None if "fresh" in lim.lower() else CAP - float(lim) / m
        except (ValueError, ZeroDivisionError):
            continue
        if s and m > 0 and s not in out:
            out[s] = (m, u)
    return out if seen else None


def read_oi(path, day):
    """parse_oi of the .csv inside session `day`'s zip; None when there is no usable file."""
    try:
        with zipfile.ZipFile(path) as z:
            name = next(n for n in z.namelist() if n.lower().endswith(".csv"))
            return parse_oi(z.read(name).decode("latin-1"), day)
    except (OSError, zipfile.BadZipFile, StopIteration, KeyError):
        return None


def usage(days, sym, oi_of, n):
    """U[i, j] = company i's u in session j's file (nan: no row, a ban mark, no file), M[i, j] = its MWPL, counts.
    n: the panel's number of companies."""
    U, M = np.full((n, len(days)), np.nan), np.full((n, len(days)), np.nan)
    files = lost = marked = 0
    for j, d in enumerate(days):
        rows = oi_of(d)
        if rows is None:
            continue
        files += 1
        for s, (m, u) in rows.items():
            k = sym.get(s)
            if k is None:
                lost += 1
                continue
            M[k, j] = m
            if u is None:
                marked += 1
            else:
                U[k, j] = u
    return U, M, {"files": files, "sessions_without": len(days) - files, "no_price_row": lost, "ban_marks": marked}


def events(days, A, U, M):
    """({event: [companies of session j]}, R) with R[i, j] = close(j-1) / close(j-2) - 1."""
    O, C, T = A["o"], A["c"], len(days)
    ev = {k: [[] for _ in range(T)] for k in EVENTS}
    R = np.full(O.shape, np.nan)
    for j in range(2, T):
        a, b = U[:, j - 2], U[:, j - 1]
        with np.errstate(invalid="ignore", divide="ignore"):
            ok = np.isfinite(a) & np.isfinite(b) & (np.abs(M[:, j - 1] / M[:, j - 2] - 1) <= MWPL_TOL)
            R[:, j] = C[:, j - 1] / C[:, j - 2] - 1
            can = ok & np.isfinite(O[:, j]) & np.isfinite(R[:, j])
            for k, lv in LEVELS.items():
                ev[k][j] = [int(i) for i in np.nonzero(can & (a < lv) & (b >= lv))[0]]
            if int(ok.sum()) < MIN_NAMES:
                continue
            x = (b - a) - float(np.median((b - a)[ok]))
            up, dn = can & (x >= JUMP), can & (x <= -JUMP)
            ev["surge"][j], ev["drop"][j] = [int(i) for i in np.nonzero(up)[0]], [int(i) for i in np.nonzero(dn)[0]]
            ev["surge_up"][j] = [int(i) for i in np.nonzero(up & (R[:, j] > 0))[0]]
            ev["surge_dn"][j] = [int(i) for i in np.nonzero(up & (R[:, j] < 0))[0]]
    return ev, R


def run(days, names, A, sym, oi_of):
    """({rule: trades}, counts)."""
    O, C, V, T = A["o"], A["c"], A["v"], len(days)
    U, M, counts = usage(days, sym, oi_of, O.shape[0])
    ev, R = events(days, A, U, M)
    lists = {}
    for j in range(P.WARM, T):
        if days[j][:7] not in lists:
            lists[days[j][:7]] = np.array(P.the_list(C, V, j, 0, 200), int)
    ix, res = B17.bench(days, O, lists), {v: [] for v in VARIANTS}
    for v in VARIANTS:
        e, side0, hold = RULES[v]
        busy = {}
        for j in range(P.WARM, T):
            busy = {i: b for i, b in busy.items() if b > j}
            who = sorted(ev[e][j], key=lambda i: (-(float(V[i, j - 1]) if np.isfinite(V[i, j - 1]) else 0.0), names[i]))
            for i in who:
                if len(busy) >= SLOTS:
                    break
                if i in busy:
                    continue
                side = side0
                if side in ("with", "fade"):
                    if not R[i, j]:
                        continue
                    side = (1 if R[i, j] > 0 else -1) * (1 if side == "with" else -1)
                if hold == "day":
                    if not np.isfinite(C[i, j]):
                        continue
                    b, p1, kind = j, float(C[i, j]), "equity_mis"
                else:
                    b = j + hold
                    if b >= T:
                        continue
                    (b, p1), kind = RB21.leave(O, C, i, b, side), "future" if side < 0 else "equity_cnc"
                t = B14.book(days, names[i], j, float(O[i, j]), b, p1, side, SLIP, kind, 1e5)
                if t is None:
                    continue
                t["co"] = int(i)
                if hold != "day" and side > 0:
                    k = (ix[b] / ix[j] - 1) * O[i, j] * t["qty"]
                    t.update(net_raw=t["net"], net=round(t["net"] - k, 2), net_2x=round(t["net_2x"] - k, 2))
                busy[i] = max(b, j + 1)
                res[v].append(t)
    counts.update({k: sum(len(x) for x in ev[k][P.WARM:]) for k in EVENTS})
    return res, counts


class _Same(dict):
    def __missing__(self, k):
        return k


def open_check(trades, A, cut):
    """The standing opening-price check on this panel (regular_batch5_open.open_check; the company number is the row)."""
    return B5O.open_check([{**t, "symbol": t["co"]} for t in trades], A["o"], A["h"], A["l"], _Same(), cut)


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    out = None
    if "--out" in argv:
        i = argv.index("--out")
        out = argv[i + 1]
        del argv[i:i + 2]
    days = sorted(f[:-4] for f in os.listdir(argv[0]) if f.endswith(".zip"))
    names, A, _be, _g, sym = RB21.panel(days, lambda d: B17.read(os.path.join(argv[0], d + ".zip")))
    tr, counts = run(days, names, A, sym, lambda d: read_oi(os.path.join(argv[1], d + ".zip"), d))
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
            r["open_check"] = open_check(ts, A, cut)
    rep = {"n_trials": N_LAB + N_STUDY, "sessions": [sess[0], sess[-1], len(sess), cut], "counts": counts, "results": res,
           "add": [r["id"] for r in res if r["passes"]]}
    print(json.dumps(rep, indent=1, default=str))
    if out:
        with open(out, "w") as f:
            json.dump({"report": rep, "trades": tr}, f, default=str)
    return 0


if __name__ == "__main__":
    sys.exit(main())
