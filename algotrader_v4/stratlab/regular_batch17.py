"""
stratlab/regular_batch17.py - regular batch 17 (owner's request 25 Dec 2026: "Continually find new like this"): corporate events,
trade size, surveillance releases, reversal and intraday persistence on a fair list. Research only: nothing here trades.

DATA    the NSE daily files of regular_momrot_pit (2012-01 .. 2026-12-14; vanished companies in, renames followed, splits removed),
        plus high, low, number of trades and the BE (trade-to-trade) series. LIST = ranks 1-200, rebuilt monthly from the past only.
PRE-REGISTERED (fixed in this file and committed before any result was computed; do not tune to results). Rs 1 lakh a trade.
Every rule holds at most 10 positions at once; a signal with no free slot is skipped; ties: the order given, then the name.
     SPLIT_5     open / previous close within 7 % of 1/2, 1/3, 1/4, 1/5, 1/10 or 2/3 (split or bonus), company traded >= Rs 5 crore
     SPLIT_20    that day: buy the next open, hold 5 / 20 sessions; largest traded value first
     T2T_20      back in EQ after >= 5 BE sessions of the last 10, traded >= Rs 5 crore: buy the next open, hold 20
     BIGTKT_5    LIST: value per trade >= 2.5 x its mean of the 60 sessions before and a close >= 1 % up: next open, 5 sessions
     SMALLTKT_DAY LIST: number of trades >= 5 x its 60-session mean, up >= 3 %: SHORT the next open, cover that close (MIS)
     REV_W       LIST, each week's first session: buy the 10 worst of the last 5 sessions at the open, hold to next week's first open
     CLV_DAY     LIST: fell >= 3 % and closed in the lowest 5 % of the day's range: buy the next open, sell that close (MIS)
     INTRA_L     LIST, each session: buy the 5 with the best mean open-to-close return of the last 21 sessions, sell at the close (MIS)
     INTRA_S     the same, short the 5 worst (MIS)
     JOIN_M      companies in the LIST for the first time ever (after its first 12 months): buy the month's first open, hold 21
   => N_STUDY = 10.  Slippage 0.10 % a side, 0.15 % for SPLIT and T2T. Missing exit bar: regular_momrot_pit.exit_price.
JUDGE   MIS rules: raw net. The rest: excess over the equal-weight LIST for the same money and opens (batch 16 showed NIFTY 50 is
        too easy). regular_options.judge: DISCOVERY = first 70 %, both halves > 0, PF >= 1.15, >= 150 trades; one FINAL look.
        DSR at N = 350,936 + 10.
ADD     screen; FINAL net > 0, PF >= 1.10; half the years positive; FINAL > 0 with doubled slippage, without its 3 best trades and in
        raw net.
KNOWN LIMITS  circuits, dividends and small bonuses are not modelled; a short needs the share to be allowed for MIS.

    cd algotrader_v4
    python -m stratlab.regular_batch17 <dir of bhavcopy zips> [--out report.json]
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
from . import regular_momrot_pit as P
from . import regular_options as RO

N_LAB = 350936
MIS = {"SMALLTKT_DAY", "CLV_DAY", "INTRA_L", "INTRA_S"}
VARIANTS = ("SPLIT_5", "SPLIT_20", "T2T_20", "BIGTKT_5", "SMALLTKT_DAY", "REV_W", "CLV_DAY", "INTRA_L", "INTRA_S", "JOIN_M")
N_STUDY = len(VARIANTS)
RATIOS = np.array([1 / 2, 1 / 3, 1 / 4, 1 / 5, 1 / 10, 2 / 3])
SLOTS, CRORE = 10, 1e7


def read(path):
    """[(symbol, isin, series, open, high, low, close, value, trades)] of EQ and BE shares."""
    z, out = zipfile.ZipFile(path), []
    for r in csv.DictReader(io.TextIOWrapper(z.open(z.namelist()[0]), "utf-8", errors="replace")):
        old = "SYMBOL" in r
        s = (r["SERIES"] if old else r["SctySrs"] or "").strip()
        if s not in ("EQ", "BE") or not (r["ISIN"] or "").startswith("INE"):
            continue
        k = ("SYMBOL", "OPEN", "HIGH", "LOW", "CLOSE", "TOTTRDVAL", "TOTALTRADES") if old else (
            "TckrSymb", "OpnPric", "HghPric", "LwPric", "ClsPric", "TtlTrfVal", "TtlNbOfTxsExctd")
        out.append((r[k[0]].strip(), r["ISIN"].strip(), s, *(float(r.get(x) or 0) for x in k[1:])))
    return out


def panel(days, rows_of):
    """names, {o h l c v n}, BE mask, raw open / previous close ratio. EQ cells only; prices adjusted as regular_momrot_pit does."""
    sym, isn, names, cells, be = {}, {}, [], [], []
    for j, d in enumerate(days):
        for s, i, ser, o, h, l, c, v, n in rows_of(d):
            if o <= 0 or c <= 0:
                continue
            k = sym.get(s, isn.get(i))
            if k is None:
                k = len(names)
                names.append(s)
            sym[s] = isn[i] = k
            names[k] = s
            if ser == "EQ":
                cells.append((k, j, o, h, l, c, v, n))
            else:
                be.append((k, j))
    A = {x: np.full((len(names), len(days)), np.nan) for x in "ohlcvn"}
    for k, j, *xs in cells:
        for x, y in zip("ohlcvn", xs):
            A[x][k, j] = y
    BE = np.zeros((len(names), len(days)), bool)
    for k, j in be:
        BE[k, j] = True
    G = np.full(A["o"].shape, np.nan)
    for k in range(len(names)):
        ix = np.nonzero(np.isfinite(A["c"][k]))[0]
        if not len(ix):
            continue
        g = A["o"][k, ix[1:]] / A["c"][k, ix[:-1]]
        G[k, ix[1:]] = np.where(np.diff(ix) == 1, g, np.nan)
        adj = np.concatenate([[1.0], np.cumprod(np.where((g < 1 - P.BAND) | (g > 1 / (1 - P.BAND)), g, 1.0))])
        for x in "ohlc":
            A[x][k, ix] /= adj
    return names, A, BE, G


def signals(days, names, A, BE, G):
    """{variant: [(entry day, [company, ...] in order, hold)]}, monthly membership."""
    O, H, L, C, V, N = (A[x] for x in "ohlcvn")
    T, S = len(days), {v: [] for v in VARIANTS}
    lists, ever, start = {}, set(), 0
    with np.errstate(invalid="ignore", divide="ignore"):
        tick, intra, week0 = V / N, C / O - 1, None
        for j in range(P.WARM, T):
            if days[j][:7] not in lists:
                m = np.array(P.the_list(C, V, j, 0, 200), int)
                lists[days[j][:7]] = m
                if len(lists) > 12:
                    S["JOIN_M"].append((j, [i for i in m if i not in ever], 21))
                ever.update(m.tolist())
            m = lists[days[j][:7]]
            wk = (np.datetime64(days[j]) - np.timedelta64(4, "D")).astype("datetime64[W]")     # Monday-based weeks
            if wk != week0:
                r = C[m, j - 1] / C[m, j - 6] - 1
                S["REV_W"].append((j, [m[x] for x in np.argsort(np.where(np.isfinite(r), r, np.inf), kind="stable")[:10]], "week"))
                week0 = wk
            r = np.nanmean(np.where(np.isfinite(intra[m, j - 21:j]), intra[m, j - 21:j], np.nan), axis=1)
            full = np.isfinite(intra[m, j - 21:j]).sum(axis=1) >= 15
            S["INTRA_L"].append((j, [m[x] for x in np.argsort(np.where(full, -r, np.inf), kind="stable")[:5]], "day"))
            S["INTRA_S"].append((j, [m[x] for x in np.argsort(np.where(full, r, np.inf), kind="stable")[:5]], "day"))
            if j + 1 >= T:
                continue
            chg = C[m, j] / C[m, j - 1] - 1
            tk, nt = tick[m, j] / np.nanmean(tick[m, j - 60:j], axis=1), N[m, j] / np.nanmean(N[m, j - 60:j], axis=1)
            clv = (C[m, j] - L[m, j]) / (H[m, j] - L[m, j])
            for v, ok, key, hold in (("BIGTKT_5", (tk >= 2.5) & (chg >= 0.01), -tk, 5), ("SMALLTKT_DAY", (nt >= 5) & (chg >= 0.03), -nt, "day"),
                                     ("CLV_DAY", (chg <= -0.03) & (clv <= 0.05), chg, "day")):
                x = np.nonzero(ok)[0]
                S[v].append((j + 1, [m[y] for y in x[np.argsort(key[x], kind="stable")]], hold))
            sp = [i for i in np.nonzero(G[:, j] < 0.8)[0] if np.min(np.abs(G[i, j] / RATIOS - 1)) <= 0.07 and V[i, j] >= 5 * CRORE]
            sp.sort(key=lambda i: -V[i, j])
            S["SPLIT_5"].append((j + 1, sp, 5))
            S["SPLIT_20"].append((j + 1, sp, 20))
            t2 = [i for i in np.nonzero(np.isfinite(C[:, j]) & BE[:, j - 1])[0] if BE[i, j - 10:j].sum() >= 5 and V[i, j] >= 5 * CRORE]
            S["T2T_20"].append((j + 1, sorted(t2, key=lambda i: -V[i, j]), 20))
    return S, lists


def bench(days, O, lists):
    """Open-to-open index of the equal-weight LIST; day j-1's members earn open j-1 -> open j."""
    r = np.zeros(len(days))
    with np.errstate(invalid="ignore"):
        for j in range(P.WARM + 1, len(days)):
            m = lists[days[j - 1][:7]]
            x = O[m, j] / O[m, j - 1] - 1
            r[j] = np.nanmean(x)
    return np.cumprod(1 + r)


def run(days, names, A, BE, G):
    O, C, T = A["o"], A["c"], len(days)
    S, lists = signals(days, names, A, BE, G)
    ix, res = bench(days, O, lists), {v: [] for v in VARIANTS}
    for v, sg in S.items():
        slip, busy = 0.0015 if v[:3] in ("SPL", "T2T") else 0.0010, {}
        for n, (a, who, hold) in enumerate(sg):
            busy = {i: b for i, b in busy.items() if b > a}
            for i in who:
                if len(busy) >= SLOTS:
                    break
                if i in busy or not np.isfinite(O[i, a]):
                    continue
                day = hold == "day"
                b = a if day else (sg[n + 1][0] if n + 1 < len(sg) else T) if hold == "week" else a + hold
                if b >= T or (day and not np.isfinite(C[i, a])):
                    continue
                p1 = float(C[i, a]) if day else P.exit_price(O, C, i, b)[0]
                t = B14.book(days, names[i], a, float(O[i, a]), b, p1, -1 if v in ("SMALLTKT_DAY", "INTRA_S") else 1, slip,
                             "equity_mis" if day else "equity_cnc", 1e5)
                if t is None:
                    continue
                if not day:
                    k = (ix[b] / ix[a] - 1) * O[i, a] * t["qty"]
                    t.update(net_raw=t["net"], net=round(t["net"] - k, 2), net_2x=round(t["net_2x"] - k, 2))
                    busy[i] = b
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
    vs = B2._var_sr(tr, sess)
    res = [B14.assess({v: ts}, sess, vs, lambda _ts: {})[0] for v, ts in tr.items()]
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
