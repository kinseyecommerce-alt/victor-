"""
stratlab/regular_batch48.py - regular batch 48: five well-known FALL strategies as a cover for the shares (owner, 1 Jan 2027: "Find more like
this types of regular strategies", after batch 47's put insurance). Research only: nothing here trades, no agent reads it.

DATA, BOOK, COMPARE   batch 47's: the exchange's daily files of 179 monthly NIFTY expiry days, Jan 2012 -> Nov 2026; Rs 1 crore in NIFTY from one
          monthly expiry to the next; each cover is compared with the book made smaller until it earns the same a month.
PRE-REGISTERED (fixed in this file and committed before any result was computed; do not tune to results). Each for the whole book, set up
at the closing prices of a monthly expiry day in the next monthly expiry and held to its settlement:
     COLLAR    5 % put bought, 5 % call sold
     COLLAR_PS 5 % put bought, 10 % put sold, 5 % call sold (the "zero cost put spread collar")
     BACK      put ratio backspread: one put at the money sold, two puts 5 % below bought
     AVG10     while the index is below the mean of its last 10 monthly expiry values (today's included): the next NIFTY future sold
     YEAR12    while the index is below its value 12 monthly expiries ago: the next NIFTY future sold
  => N_STUDY = 5.  Strikes and the 50-traded rule as batch 47; a missing leg = no cover that month. The first 12 months are left out of all.
FILLS     options: close +- 2 % (at least Rs 0.5); future: its settlement price -+ 0.02 %, settled at the index; costs per leg.  Also 0 x and 2.5 x.
PASSES    batch 47's: the covered book earns > 0 a month, and its worst 5 % of months AND its deepest fall are both smaller than the smaller
          book's, over all months AND without the cover's single best month.    PROFIT (reported, decides nothing): the cover alone > 0 in both halves.
KNOWN LIMITS  batch 47 saw the index's path and the 5 % put: these covers are not tested on unseen years; two big falls; expiry to expiry only;
          margin for the sold legs is not charged.

    cd algotrader_v4
    python -m stratlab.regular_batch48 <dir with the daily files> <pairs.txt> [--out report.json]
"""
from __future__ import annotations

import csv
import io
import json
import os
import sys
import zipfile

import numpy as np

import costs

from . import regular_batch47 as B47

N_LAB, N_STUDY, WARM, BOOK = 351357, 5, 12, B47.BOOK
CUTS = {"0x": 0.0, "1x": 1.0, "2.5x": 2.5}
LEGS = {"COLLAR": (("PE", -0.05, 1), ("CE", 0.05, -1)),                          # type, distance, units bought (+) / sold (-)
        "COLLAR_PS": (("PE", -0.05, 1), ("PE", -0.10, -1), ("CE", 0.05, -1)),
        "BACK": (("PE", 0.0, -1), ("PE", -0.05, 2))}
RULES = (*LEGS, "AVG10", "YEAR12")


def read(path):
    """{'fut': {expiry: settle}, 'PE' / 'CE': {(expiry, strike): (close, traded)}} of NIFTY, old or new file layout."""
    with zipfile.ZipFile(path) as z:
        name = next(n for n in z.namelist() if n.lower().endswith(".csv"))
        out = {"fut": {}, "PE": {}, "CE": {}}
        for r in csv.DictReader(io.StringIO(z.read(name).decode("latin-1"))):
            new = "TckrSymb" in r
            if (r["TckrSymb"] if new else r["SYMBOL"]).strip() != "NIFTY":
                continue
            kind, exp, k, typ, close, settle, vol = (r[c] for c in (
                ("FinInstrmTp", "XpryDt", "StrkPric", "OptnTp", "ClsPric", "SttlmPric", "TtlTradgVol") if new else
                ("INSTRUMENT", "EXPIRY_DT", "STRIKE_PR", "OPTION_TYP", "CLOSE", "SETTLE_PR", "CONTRACTS")))
            if kind in ("FUTIDX", "IDF"):
                out["fut"][B47._date(exp)] = float(settle)
            elif kind in ("OPTIDX", "IDO") and typ.strip() in ("PE", "CE"):
                out[typ.strip()][(B47._date(exp), float(k))] = (float(close), float(vol or 0))
    return out


def months(raw, pairs):
    """[(entry day, exit day, index in, index out, file of the entry day)] and the index on every expiry day."""
    days = [l.split()[0] for l in open(pairs, encoding="utf-8") if l.strip()]
    files = {d: read(os.path.join(raw, d + ".zip")) for d in days}
    idx = [files[d]["fut"].get(B47.listed(files[d]["fut"], d)) for d in days]
    return [(a, b, idx[i], idx[i + 1], files[a]) for i, (a, b) in enumerate(zip(days, days[1:]))], idx


def options(m, rule, x):
    """Net Rs of an option cover over one month, or None without all its legs."""
    _a, b, s0, s1, f = m
    q, net = BOOK / s0, 0.0
    for typ, far, n in LEGS[rule]:
        hit = B47.pick({"put": f[typ]}, b, s0 * (1 + far), s0)
        if hit is None:
            return None
        k, p = hit
        side, u = (1 if n > 0 else -1), abs(n) * q
        px = max(0.05, p + side * (x * max(0.5, 0.02 * p)))
        worth = max(0.0, k - s1 if typ == "PE" else s1 - k)
        buy, sell = (px, worth) if side > 0 else (worth, px)
        net += (sell - buy) * u - costs.round_trip_cost(buy * u, sell * u, "option")
    return net


def future(m, x):
    """Net Rs of selling the next future for the whole book over one month."""
    _a, b, s0, s1, f = m
    e = B47.listed(f["fut"], b)
    if e is None:
        return None
    q, px = BOOK / s0, f["fut"][e] * (1 - 0.0002 * x)
    return (px - s1) * q - costs.round_trip_cost(s1 * q, px * q, "future")


def cover(ms, idx, rule, x):
    """[(net, on?)] per month from month WARM on."""
    out = []
    for i in range(WARM, len(ms)):
        if rule in LEGS:
            r = options(ms[i], rule, x)
        elif (idx[i] < np.mean(idx[i - 9:i + 1])) if rule == "AVG10" else (idx[i] < idx[i - 12]):
            r = future(ms[i], x)
        else:
            r = None
        out.append((r or 0.0, r is not None))
    return out


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    out = None
    if "--out" in argv:
        i = argv.index("--out")
        out = argv[i + 1]
        del argv[i:i + 2]
    ms, idx = months(*argv)
    assert all(idx)
    used = ms[WARM:]
    book, rep = np.array([BOOK * (m[3] / m[2] - 1) for m in used]), {}
    print("months", len(used), used[0][0], used[-1][1])
    for rule in RULES:
        for cut, x in CUTS.items():
            got = cover(ms, idx, rule, x)
            c, h = np.array([g[0] for g in got]), len(used) // 2
            best = int(c.argmax())
            keep = np.arange(len(used)) != best
            r = {"on": sum(g[1] for g in got), "total": c.sum(), "won": int((c > 0).sum()), "halves": (c[:h].sum(), c[h:].sum()),
                 "best": (used[best][0], c[best]), "worst": (used[int(c.argmin())][0], c.min()),
                 "worst5": [(used[i][0], book[i], c[i]) for i in np.argsort(book)[:5]],
                 "all": B47.compare(book, c), "without_best": B47.compare(book[keep], c[keep])}
            r["passes"] = r["all"]["better"] and r["without_best"]["better"]
            r["profit"] = bool(min(r["halves"]) > 0)
            r["all"]["smaller_book"] = f"{r['all']['smaller_book']:.3f}"
            rep[f"{rule} {cut}"] = r
            print(rule, cut, json.dumps(r, default=lambda v: round(float(v))))
    if out:
        with open(out, "w") as f:
            json.dump(rep, f, default=float)
    return 0


if __name__ == "__main__":
    sys.exit(main())
