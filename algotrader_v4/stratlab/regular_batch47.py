"""
stratlab/regular_batch47.py - regular batch 47: NIFTY PUT INSURANCE for the shares the app holds (owner's yes, 1 Jan 2027, after "Do we have
sudden fall strategies?"). Research only: nothing here trades, no agent reads it.

QUESTION  the app holds about Rs 1 crore of bought shares and nothing that earns in a big fall. Does a put far below the market make the
          whole book better, or would holding fewer shares do the same for less?
DATA      the exchange's daily F&O files of the monthly NIFTY expiry days, Jan 2012 -> Nov 2026 (batch 33's downloads, never committed).
          Index on an expiry day = the settlement price of the NIFTY future that expires that day.
BOOK      Rs 1 crore in NIFTY from one monthly expiry to the next, the same amount every month (a stand-in for the shares; no dividends).
PRE-REGISTERED (fixed in this file and committed before any result was computed; do not tune to results).
  each monthly expiry day, at the closing price, buy puts of the next monthly expiry for the whole book, held to their settlement:
     P5    strike 5 % below the index          P10   strike 10 % below
     S5_10 the 5 % put bought, the 10 % put sold (cheaper, protects only between the two)
  => N_STUDY = 3. Strike: the nearest one with at least 50 traded that day, within 1.5 % of the index of the wanted level; else no insurance.
FILLS     the close + 2 % (at least Rs 0.5) for a purchase, less the same for a sale; costs per leg "option" on the whole position;
          settled at the intrinsic value. Also run with 0 % and 5 %.
COMPARE   with the same book made SMALLER so that it earns the same average a month as the insured book. Insurance is only worth its price
          when it loses less than that smaller book in the bad months.
PASSES    the insured book earns more than 0 a month, and its average of the worst 5 % of months AND its deepest fall from a top are both
          smaller than the smaller book's, over all months AND without the single best month of the insurance.
REPORT    also the cost a month, months with a payout, the five worst NIFTY months, each half.   No DSR: this is not a profit rule.
KNOWN LIMITS  expiry to expiry only: a fall that recovers inside the month is not seen; shares fall more or less than NIFTY; few crashes.

    cd algotrader_v4
    python -m stratlab.regular_batch47 <dir with the daily files> <pairs.txt> [--out report.json]
"""
from __future__ import annotations

import csv
import io
import json
import os
import sys
import zipfile
from datetime import datetime

import numpy as np

import costs

N_LAB, N_STUDY = 351354, 3
BOOK, LOW, NEAR, MIN_VOL = 1e7, {"P5": (0.05,), "P10": (0.10,), "S5_10": (0.05, 0.10)}, 0.015, 50
CUTS = {"0%": 0.0, "2%": 0.02, "5%": 0.05}


def _date(s):
    for f in ("%Y-%m-%d", "%d-%b-%Y"):
        try:
            return datetime.strptime(s.strip().title() if "-" in s and s[3:4].isalpha() else s.strip(), f).date().isoformat()
        except ValueError:
            pass
    raise ValueError(s)


def read(path):
    """{'fut': {expiry: settle}, 'put': {(expiry, strike): (close, traded)}} of NIFTY from one daily file, old or new layout."""
    with zipfile.ZipFile(path) as z:
        name = next(n for n in z.namelist() if n.lower().endswith(".csv"))
        rows = csv.DictReader(io.StringIO(z.read(name).decode("latin-1")))
        fut, put = {}, {}
        for r in rows:
            if (r.get("SYMBOL") or r.get("TckrSymb") or "").strip() != "NIFTY":
                continue
            if "SYMBOL" in r:
                kind, exp, k, typ = r["INSTRUMENT"], r["EXPIRY_DT"], r["STRIKE_PR"], r["OPTION_TYP"]
                close, settle, vol = r["CLOSE"], r["SETTLE_PR"], r["CONTRACTS"]
            else:
                kind, exp, k, typ = r["FinInstrmTp"], r["XpryDt"], r["StrkPric"], r["OptnTp"]
                close, settle, vol = r["ClsPric"], r["SttlmPric"], r["TtlTradgVol"]
            if kind in ("FUTIDX", "IDF"):
                fut[_date(exp)] = float(settle)
            elif kind in ("OPTIDX", "IDO") and typ.strip() == "PE":
                put[(_date(exp), float(k))] = (float(close), float(vol or 0))
    return {"fut": fut, "put": put}


def listed(expiries, day):
    """The expiry listed for `day`: the same one, or within 2 days of it (a holiday named later moved the day), else None."""
    near = [(abs((datetime.fromisoformat(e) - datetime.fromisoformat(day)).days), e) for e in expiries]
    return min(near)[1] if near and min(near)[0] <= 2 else None


def months(raw, pairs):
    """[(entry day, exit day, index in, index out, file of the entry day)] from one monthly expiry to the next."""
    days = [l.split()[0] for l in open(pairs, encoding="utf-8") if l.strip()]
    files = {d: read(os.path.join(raw, d + ".zip")) for d in days}
    idx = {d: files[d]["fut"].get(listed(files[d]["fut"], d)) for d in days}
    out = []
    for a, b in zip(days, days[1:]):
        out.append((a, b, idx[a], idx[b], files[a]))
    return out


def pick(f, exp, level, index):
    exp = listed({e for e, _k in f["put"]}, exp)
    ks = [(abs(k - level), k, p) for (e, k), (p, v) in f["put"].items() if e == exp and v >= MIN_VOL and p > 0 and abs(k - level) <= NEAR * index]
    return min(ks)[1:] if ks else None


def insured(ms, rule, cut):
    """Per month: (net of the insurance in Rs, premium paid net in Rs, covered?)."""
    out = []
    for a, b, s0, s1, f in ms:
        legs = [pick(f, b, s0 * (1 - x), s0) for x in LOW[rule]]
        if None in legs:
            out.append((0.0, 0.0, False))
            continue
        q, net, paid = BOOK / s0, 0.0, 0.0
        for i, (k, p) in enumerate(legs):
            side, edge, worth = (1 if i == 0 else -1), (max(0.5, cut * p) if cut else 0.0), max(0.0, k - s1)
            px = max(0.05, p + side * edge)
            buy, sell = (px, worth) if side > 0 else (worth, px)
            net += (sell - buy) * q - costs.round_trip_cost(buy * q, sell * q, "option")
            paid += side * px * q
        out.append((net, paid, True))
    return out


def bad(x):
    """(average of the worst 5 % of months, deepest fall from a top) in Rs, both as positive losses."""
    x = np.asarray(x, float)
    n = max(1, int(round(0.05 * len(x))))
    eq = np.concatenate([[0.0], np.cumsum(x)])
    return -float(np.sort(x)[:n].mean()), float((np.maximum.accumulate(eq) - eq).max())


def compare(book, ins):
    tot = book + ins
    s = tot.mean() / book.mean()
    a, b = bad(tot), bad(s * book)
    return {"book_mean": book.mean(), "insured_mean": tot.mean(), "smaller_book": s, "plain": bad(book), "insured": a, "smaller": b,
            "better": bool(tot.mean() > 0 and a[0] < b[0] and a[1] < b[1])}


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    out = None
    if "--out" in argv:
        i = argv.index("--out")
        out = argv[i + 1]
        del argv[i:i + 2]
    ms = months(*argv)
    assert all(m[2] and m[3] for m in ms), [m[:4] for m in ms if not (m[2] and m[3])]
    book, rep = np.array([BOOK * (m[3] / m[2] - 1) for m in ms]), {}
    print("months", len(ms), ms[0][0], ms[-1][1], "worst NIFTY months", [(ms[i][0], round(book[i] / BOOK * 100, 1)) for i in np.argsort(book)[:5]])
    for rule in LOW:
        for cut, c in CUTS.items():
            got = insured(ms, rule, c)
            ins = np.array([g[0] for g in got])
            best, h = int(ins.argmax()), len(ms) // 2
            keep = np.arange(len(ms)) != best
            r = {"covered": sum(g[2] for g in got), "insurance_total": ins.sum(), "premium_month": np.mean([g[1] for g in got if g[2]]),
                 "payouts": int((ins > 0).sum()), "best_month": (ms[best][0], ins[best]), "halves": (ins[:h].sum(), ins[h:].sum()),
                 "worst5": [(ms[i][0], round(book[i]), round(ins[i])) for i in np.argsort(book)[:5]],
                 "all": compare(book, ins), "without_best": compare(book[keep], ins[keep])}
            r["passes"] = r["all"]["better"] and r["without_best"]["better"]
            rep[f"{rule} {cut}"] = r
            print(rule, cut, json.dumps(r, default=lambda x: round(float(x))))
    if out:
        with open(out, "w") as f:
            json.dump(rep, f, default=float)
    return 0


if __name__ == "__main__":
    sys.exit(main())
