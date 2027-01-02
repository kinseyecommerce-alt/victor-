"""
stratlab/next50_gold.py - NEXT50_GOLD: 70 % NIFTY Next 50 fund, 30 % gold fund, brought back to 70 / 30 once a month. The rule of the PAPER
agent `next50_gold` and its history on the exchange's daily files. Report: stratlab/NEXT50_GOLD.md.

NOT a pre-registered study: the two funds and the weights were chosen on 1 Jan 2027 AFTER seeing 15 years of their prices. It is a holding to
compare the trading strategies with, not a proven edge.

  rule     on the first session of a month: value of both funds x weight - value held, in whole units; first the sale, then the purchase
  prices   closing prices, 0.05 % slippage a side, charges of costs.py `etf_cnc`; a split is taken out (a jump beyond -25 % / +33 %)
  against  the NIFTY 50 fund, bought once with the same money

    python -m stratlab.next50_gold <folder with the daily zips>
"""
from __future__ import annotations

import csv
import io
import json
import os
import statistics
import sys
import zipfile
from concurrent.futures import ProcessPoolExecutor

import costs

WEIGHTS = {"JUNIORBEES": 0.7, "GOLDBEES": 0.3}
FUND, SLIP, MONEY = "NIFTYBEES", 0.0005, 10_000_000.0


def orders(qty: dict, px: dict, money: float) -> dict:
    """{fund: units to buy (+) or to sell (-)}. Nothing held yet: `money` is invested; else what is held is brought back to the weights."""
    total = sum(qty.get(s, 0) * px[s] for s in WEIGHTS) or money
    return {s: int((w * total - qty.get(s, 0) * px[s]) / px[s]) for s, w in WEIGHTS.items()}


def closes(path):
    z, out = zipfile.ZipFile(path), {}
    for r in csv.DictReader(io.TextIOWrapper(z.open(z.namelist()[0]), "utf-8", errors="replace")):
        s, c = (r["SYMBOL"], r["CLOSE"]) if "SYMBOL" in r else (r["TckrSymb"], r["ClsPric"])
        if s.strip() in WEIGHTS or s.strip() == FUND:
            out[s.strip()] = float(c or 0)
    return out


def simulate(days, px):
    """px: {day: {fund: close}}. -> [(day, value of the holding after all charges, value of the NIFTY fund)], orders, charges."""
    qty, nq, paid, n, month, out = {}, 0, 0.0, 0, "", []
    k, last = dict.fromkeys((*WEIGHTS, FUND), 1.0), {}
    for d in days:
        if any(px[d].get(s, 0) <= 0 for s in k):
            continue
        for s in k:
            if s in last and not 0.75 < px[d][s] / last[s] < 1.33:
                k[s] *= last[s] / px[d][s]
            last[s] = px[d][s]
        p = {s: k[s] * px[d][s] for s in k}
        if d[:7] != month:
            month = d[:7]
            for s, q in orders(qty, p, MONEY).items():
                v = abs(q) * p[s]
                paid += (costs.round_trip_cost(v, 0, "etf_cnc") if q > 0 else costs.round_trip_cost(0, v, "etf_cnc") if q else 0) + v * SLIP
                qty[s], n = qty.get(s, 0) + q, n + bool(q)
            nq = nq or int(MONEY / p[FUND])
        out.append((d, sum(qty[s] * p[s] for s in qty) - paid, nq * p[FUND]))
    return out, n, paid


def summary(v):
    """v: [(day, value)]."""
    pk = dd = 0.0
    for _d, x in v:
        pk = max(pk, x)
        dd = min(dd, x / pk - 1)
    yrs, ends = (len(v) - 1) / 248, {d[:4]: x for d, x in v}
    base, years = v[0][1], {}
    for y, x in ends.items():
        years[y], base = round(100 * (x / base - 1), 1), x
    return {"a_year_%": round(100 * ((v[-1][1] / v[0][1]) ** (1 / yrs) - 1), 2), "worst_fall_%": round(100 * dd, 1), "years_%": years}


def main(argv) -> int:
    folder = argv[0]
    days = sorted(f[:-4] for f in os.listdir(folder) if f.endswith(".zip"))
    with ProcessPoolExecutor(3) as ex:
        px = dict(zip(days, ex.map(closes, [os.path.join(folder, d + ".zip") for d in days], chunksize=40)))
    out, n, paid = simulate(days, px)
    m = {}
    for d, a, b in out:
        m[d[:7]] = (a, b)
    r = list(m.values())
    lead = [a1 / a0 - b1 / b0 for (a0, b0), (a1, b1) in zip(r, r[1:])]
    print(json.dumps({"from": out[0][0], "to": out[-1][0], "sessions": len(out), "orders": n, "charges": round(paid),
                      "holding": summary([(d, a) for d, a, _ in out]), "nifty": summary([(d, b) for d, _, b in out]),
                      "t_of_the_lead": round(statistics.mean(lead) / statistics.stdev(lead) * len(lead) ** 0.5, 2)}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
