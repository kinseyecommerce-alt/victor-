"""
stratlab/regular_batch18.py - regular batch 18 (owner's request 25 Dec 2026: "Continually find new like this"): what the exchange's
own rules do to a share. Price-band locks, SME companies moving to the main board, long halts, entry into trade-to-trade.
Research only: nothing here trades.

DATA    the NSE daily files of regular_batch17, one price a day from the first of EQ, BE, BZ, SM, ST; splits removed the same way.
PRE-REGISTERED (fixed in this file and committed before any result was computed; do not tune to results). Rs 1 lakh a trade.
Signal on day j, entry at the open of j+1. At most 10 positions a rule, largest traded value first.
LOCK    close = the day's high (up) or low (down) and the change on the day is 5, 10 or 20 % less at most 0.4 points (the tick).
        Company in EQ or BE, price >= Rs 20, traded >= Rs 5 crore that day, no split that day.
     LU_DAY     locked up: buy, sell at that close (EQ only)         LU_DAY_S  the same, short (EQ only)
     LU_5       locked up: buy, hold 5 sessions                      LU20_5    the same, 20 % locks only
     LU2_5      locked up two sessions running: buy, hold 5
     LD_DAY     locked down: buy, sell at that close (EQ only)       LD_5      locked down: buy, hold 5
     MIG_20     first ever session in EQ / BE after >= 60 SME sessions (SM / ST), traded >= Rs 1 crore: buy, hold 20
     MIG_60     the same, hold 60
     RESUME_20  first session after >= 30 without a trade, >= 60 sessions traded before, EQ or BE, >= Rs 1 crore: buy, hold 20
     BEIN_20    first BE session after >= 20 EQ sessions running, traded >= Rs 5 crore: buy, hold 20
   => N_STUDY = 11.  Slippage 0.20 % a side (small companies).
FILLS   no entry when the open is already >= 4.6 % away in the trade's favourable direction (it may be locked: nobody sells to us), or
        when the day has one single price. A long cannot leave at a down-locked close or on a one-price down day, a short not at an
        up-locked close or on a one-price up day: the first later open that trades; none in 20 sessions: a long gets HALF the last
        close, a short pays 1.5 x.
JUDGE   day rules: raw net. The rest: excess over the equal-weight list of ranks 201-500 (these are small companies) for the same
        money and opens. regular_options.judge: DISCOVERY = first 70 %, both halves > 0, PF >= 1.15, >= 150 trades; one FINAL look.
        DSR at N = 350,950 + 11.
ADD     as batch 17: screen; FINAL net > 0, PF >= 1.10; half the years positive; FINAL > 0 with doubled slippage, without its 3 best
        trades and in raw net.
KNOWN LIMITS  the band in force is inferred from the price; the opening price may not be available for Rs 1 lakh; a short needs the
        share to be allowed for MIS; dividends are not adjusted.

    cd algotrader_v4
    python -m stratlab.regular_batch18 <dir of bhavcopy zips> [--out report.json]
"""
from __future__ import annotations

import csv
import io
import json
import os
import sys
import zipfile

import numpy as np

from . import regular_batch2 as B2
from . import regular_batch14 as B14
from . import regular_batch17 as B17
from . import regular_momrot_pit as P
from . import regular_options as RO

N_LAB = 350950
VARIANTS = ("LU_DAY", "LU_DAY_S", "LU_5", "LU20_5", "LU2_5", "LD_DAY", "LD_5", "MIG_20", "MIG_60", "RESUME_20", "BEIN_20")
N_STUDY = len(VARIANTS)
DAY, SHORT = {"LU_DAY", "LU_DAY_S", "LD_DAY"}, {"LU_DAY_S"}
HOLD = {"LU_5": 5, "LU20_5": 5, "LU2_5": 5, "LD_5": 5, "MIG_20": 20, "MIG_60": 60, "RESUME_20": 20, "BEIN_20": 20}
SERIES = {"EQ": 1, "BE": 2, "BZ": 3, "SM": 4, "ST": 5}
SLIP, SLOTS, CRORE, NEAR = 0.0020, 10, 1e7, 0.046


def read(path):
    """[(symbol, isin, series number, open, high, low, close, value)], one row a company: the first series of SERIES."""
    z, out = zipfile.ZipFile(path), {}
    for r in csv.DictReader(io.TextIOWrapper(z.open(z.namelist()[0]), "utf-8", errors="replace")):
        old = "SYMBOL" in r
        s = SERIES.get((r["SERIES"] if old else r["SctySrs"] or "").strip())
        if not s or not (r["ISIN"] or "").startswith("INE"):
            continue
        k = ("SYMBOL", "OPEN", "HIGH", "LOW", "CLOSE", "TOTTRDVAL") if old else (
            "TckrSymb", "OpnPric", "HghPric", "LwPric", "ClsPric", "TtlTrfVal")
        y = r[k[0]].strip()
        if y not in out or s < out[y][2]:
            out[y] = (y, r["ISIN"].strip(), s, *(float(r.get(x) or 0) for x in k[1:]))
    return list(out.values())


def panel(days, rows_of):
    """names, {o h l c v raw-close}, series number (0 = no trade), open / last traded close before (raw)."""
    sym, isn, names, cells = {}, {}, [], []
    for j, d in enumerate(days):
        for s, i, ser, *x in rows_of(d):
            if x[0] <= 0 or x[3] <= 0:
                continue
            k = sym.get(s, isn.get(i))
            if k is None:
                k = len(names)
                names.append(s)
            sym[s] = isn[i] = k
            names[k] = s
            cells.append((k, j, ser, x))
    A = {x: np.full((len(names), len(days)), np.nan) for x in "ohlcv"}
    Z = np.zeros((len(names), len(days)), np.int8)
    for k, j, ser, x in cells:
        Z[k, j] = ser
        for n, y in zip("ohlcv", x):
            A[n][k, j] = y
    G, A["raw"] = np.full(Z.shape, np.nan), A["c"].copy()
    for k in range(len(names)):
        ix = np.nonzero(Z[k])[0]
        g = A["o"][k, ix[1:]] / A["c"][k, ix[:-1]]
        G[k, ix[1:]] = g
        adj = np.concatenate([[1.0], np.cumprod(np.where((g < 1 - P.BAND) | (g > 1 / (1 - P.BAND)), g, 1.0))])
        for x in "ohlc":
            A[x][k, ix] /= adj
    return names, A, Z, G


def locks(A, Z, G):
    """(up, down): 0 or the band in % on each company-day."""
    H, L, C = A["h"], A["l"], A["c"]
    pc = np.full(C.shape, np.nan)
    pc[:, 1:] = C[:, :-1]
    up, dn = np.zeros(C.shape, np.int8), np.zeros(C.shape, np.int8)
    with np.errstate(invalid="ignore", divide="ignore"):
        r = C / pc - 1
        base = ((Z == 1) | (Z == 2)) & (G >= 1 - P.BAND) & (G <= 1 / (1 - P.BAND)) & (A["raw"] >= 20)
        for b in (5, 10, 20):
            up[base & (C >= H * (1 - 1e-9)) & (r >= b / 100 - 0.004) & (r <= b / 100 + 0.0005)] = b
            dn[base & (C <= L * (1 + 1e-9)) & (-r >= b / 100 - 0.004) & (-r <= b / 100 + 0.0005)] = b
    return up, dn


def signals(days, A, Z, up, dn):
    """{variant: [(signal day, [company, ...] largest traded value first)]}."""
    V, S = A["v"], {v: [] for v in VARIANTS}
    main, sme = (Z == 1) | (Z == 2), Z >= 4
    seen_main = np.zeros(len(Z), bool)
    for j in range(len(days) - 1):
        m = main[:, j]
        if j >= P.WARM:
            rich, some = V[:, j] >= 5 * CRORE, V[:, j] >= CRORE
            eq = Z[:, j + 1] == 1
            u, d = (up[:, j] > 0) & rich, (dn[:, j] > 0) & rich
            mig = m & ~seen_main & some & (sme[:, :j].sum(axis=1) >= 60)
            back = m & some & ~Z[:, j - 30:j].any(axis=1) & ((Z[:, :j] > 0).sum(axis=1) >= 60)
            be = (Z[:, j] == 2) & rich & (Z[:, j - 20:j] == 1).all(axis=1)
            for v, ok in (("LU_DAY", u & eq), ("LU_DAY_S", u & eq), ("LU_5", u), ("LU20_5", u & (up[:, j] == 20)),
                          ("LU2_5", u & (up[:, j - 1] > 0)), ("LD_DAY", d & eq), ("LD_5", d), ("MIG_20", mig), ("MIG_60", mig),
                          ("RESUME_20", back), ("BEIN_20", be)):
                w = np.nonzero(ok)[0]
                if len(w):
                    S[v].append((j, [int(i) for i in w[np.argsort(-V[w, j], kind="stable")]]))
        seen_main |= m
    return S


def last_close(C, i, j):
    """Last traded close before day j."""
    w = np.nonzero(np.isfinite(C[i, :j]))[0]
    return float(C[i, w[-1]])


def can_enter(A, i, a, side):
    o, h, l = A["o"][i, a], A["h"][i, a], A["l"][i, a]
    if not np.isfinite(o) or h == l:
        return False
    return side * (o / last_close(A["c"], i, a) - 1) < NEAR


def leave(A, i, b, side):
    """(day, price): the first open from day b within 20 sessions that is not a one-price day against us."""
    O, H, L, C = (A[x] for x in "ohlc")
    end = min(b + 21, O.shape[1])
    for k in range(b, end):
        if np.isfinite(O[i, k]) and not (H[i, k] == L[i, k] and side * (O[i, k] - last_close(C, i, k)) < 0):
            return k, float(O[i, k])
    return end - 1, (0.5 if side > 0 else 1.5) * last_close(C, i, end)


def leave_close(A, i, a, side):
    """The close of day a, unless it is locked against us."""
    c, r = float(A["c"][i, a]), A["c"][i, a] / last_close(A["c"], i, a) - 1
    if side * r <= -NEAR and c == (A["l"] if side > 0 else A["h"])[i, a]:
        return leave(A, i, a + 1, side) if a + 1 < A["o"].shape[1] else None
    return a, c


def run(days, names, A, Z, G):
    up, dn = locks(A, Z, G)
    S = signals(days, A, Z, up, dn)
    lists = {}
    for j in range(P.WARM, len(days)):
        if days[j][:7] not in lists:
            lists[days[j][:7]] = np.array(P.the_list(A["c"], A["v"], j, 200, 500), int)
    ix, T, res = B17.bench(days, A["o"], lists), len(days), {v: [] for v in VARIANTS}
    for v in VARIANTS:
        side, busy = -1 if v in SHORT else 1, {}
        for j, who in S[v]:
            a = j + 1
            busy = {i: b for i, b in busy.items() if b > a}
            for i in who:
                if len(busy) >= SLOTS:
                    break
                if i in busy or not can_enter(A, i, a, side) or Z[i, a] not in (1, 2):
                    continue
                if v in DAY:
                    x = leave_close(A, i, a, side)
                elif a + HOLD[v] < T:
                    x = leave(A, i, a + HOLD[v], side)
                else:
                    x = None
                if x is None:
                    continue
                b, p1 = x
                t = B14.book(days, names[i], a, float(A["o"][i, a]), b, p1, side, SLIP, "equity_mis" if v in DAY else "equity_cnc", 1e5)
                if t is None:
                    continue
                if v not in DAY:
                    k = (ix[b] / ix[a] - 1) * A["o"][i, a] * t["qty"]
                    t.update(net_raw=t["net"], net=round(t["net"] - k, 2), net_2x=round(t["net_2x"] - k, 2))
                busy[i] = b + (v in DAY)
                res[v].append(t)
    return res


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    out = None
    if "--out" in argv:
        i = argv.index("--out")
        out = argv[i + 1]
        del argv[i:i + 2]
    days = sorted(f[:-4] for f in os.listdir(argv[0]) if f.endswith(".zip"))
    tr = run(days, *panel(days, lambda d: read(os.path.join(argv[0], d + ".zip"))))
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
    rep = {"n_trials": N_LAB + N_STUDY, "sessions": [sess[0], sess[-1], len(sess), cut], "results": res,
           "add": [r["id"] for r in res if r["passes"]]}
    print(json.dumps(rep, indent=1, default=str))
    if out:
        with open(out, "w") as f:
            json.dump({"report": rep, "trades": tr}, f, default=str)
    return 0


if __name__ == "__main__":
    sys.exit(main())
