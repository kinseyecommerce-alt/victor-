"""
stratlab/regular_batch54.py - regular batch 54 (monthly part of the weekly review, 2 Jan 2027): moving money between the NIFTY, Next 50 and gold
funds once a month. Research only.

SOURCES   Antonacci 2012 / 2014 (dual momentum); Faber 2007 (10-month mean, equal parts); inverse volatility weights ("risk parity").
CHECKED   not in the notes or batches 1-53. Near them: ETF_MOM (batch 14: the 2 best of all ETFs over 126 sessions, failed), AVG10 (batch 48: a future
          SOLD below the 10-month mean), next50_gold (fixed 70 / 30).
SEEN      the buy-and-hold results of the three funds over these years were known before this file was written; the rules' results were not.
RULES     decided on the last close of a month, traded at the close of the next month's first session, held for the month
  GEM       the better of NIFTY and gold over 252 sessions, all the money; cash when its return is not above CASH
  FABER3    NIFTY, Next 50, gold a third each; a third is in cash while the fund is not above the mean of its last 10 month-end closes
  INVVOL3   the three funds weighted by 1 / standard deviation of their last 60 daily returns, always invested
   => N_STUDY = 3: N = 351,392 + 3 = 351,395.
PRICES    closes of NIFTYBEES, JUNIORBEES, GOLDBEES in the exchange's daily files, splits taken out as in next50_gold. CASH = 5 % a year.
COSTS     costs.py `etf_cnc` and 0.05 % slippage on every rupee bought or sold.
JUDGE     one observation = one month. EXCESS = net return minus the three funds held in equal thirds, brought back monthly, same costs.
          DISCOVERY = first 70 % of the months: excess > 0 in both halves, t of the excess >= 2, yearly return above the NIFTY fund's. Then one
          FINAL look: excess > 0 and yearly return above the NIFTY fund's.
PRE-REGISTERED: fixed in this file and committed before any result was computed; do not tune to results.

    python -m stratlab.regular_batch54 test|check|run <folder with the daily zips>
"""
from __future__ import annotations

import json
import os
import statistics as st
import sys
from concurrent.futures import ProcessPoolExecutor

import costs

from . import next50_gold as N50

N_LAB, N_STUDY, CASH, SLIP, BACK, VOL = 351392, 3, 0.05, 0.0005, 252, 60
FUNDS = ("NIFTYBEES", "JUNIORBEES", "GOLDBEES")
RULES = ("GEM", "FABER3", "INVVOL3")


def adjusted(days, px):
    """([day], {fund: [close without splits]}) of the days on which all three funds traded."""
    k, last, out, have = dict.fromkeys(FUNDS, 1.0), {}, {s: [] for s in FUNDS}, []
    for d in days:
        if any(px[d].get(s, 0) <= 0 for s in FUNDS):
            continue
        have.append(d)
        for s in FUNDS:
            if s in last and not 0.75 < px[d][s] / last[s] < 1.33:
                k[s] *= last[s] / px[d][s]
            last[s] = px[d][s]
            out[s].append(k[s] * px[d][s])
    return have, out


def weights(rule, c, i, ends):
    """{fund: part of the money}, known at the close of session i; ends = the month-end sessions up to and including i."""
    if rule == "EQUAL":
        return dict.fromkeys(FUNDS, 1 / 3)
    if rule == "NIFTY":
        return {"NIFTYBEES": 1.0}
    if rule == "GEM":
        r, s = max((c[s][i] / c[s][i - BACK] - 1, s) for s in ("NIFTYBEES", "GOLDBEES"))
        return {s: 1.0} if r > CASH else {}
    if rule == "FABER3":
        return {s: 1 / 3 for s in FUNDS if c[s][i] > st.mean(c[s][e] for e in ends[-10:])}
    v = {s: 1 / st.stdev(c[s][j] / c[s][j - 1] - 1 for j in range(i - VOL + 1, i + 1)) for s in FUNDS}
    return {s: x / sum(v.values()) for s, x in v.items()}


def months(rule, days, c):
    """[(month, net return)], from the close of a month's first session to that of the next month's."""
    first = [j for j in range(1, len(days)) if days[j][:7] != days[j - 1][:7]]
    out, held = [], {}
    buy, sell = costs.round_trip_cost(1e6, 0, "etf_cnc") / 1e6 + SLIP, costs.round_trip_cost(0, 1e6, "etf_cnc") / 1e6 + SLIP
    for n, (a, b) in enumerate(zip(first, first[1:])):
        if a - 1 < BACK or n < 10:
            continue
        w = weights(rule, c, a - 1, [f - 1 for f in first[:n + 1]])
        cost = sum(max(w.get(s, 0) - held.get(s, 0), 0) * buy + max(held.get(s, 0) - w.get(s, 0), 0) * sell for s in FUNDS)
        g = {s: x * c[s][b] / c[s][a] for s, x in w.items()}
        total = sum(g.values()) + (1 - sum(w.values())) * (1 + CASH / 12)
        out.append((days[a][:7], total * (1 - cost) - 1))
        held = {s: x / total for s, x in g.items()}
    return out


def yearly(r):
    v = 1.0
    for x in r:
        v *= 1 + x
    return v ** (12 / len(r)) - 1


def worst(r):
    v = pk = 1.0
    dd = 0.0
    for x in r:
        v *= 1 + x
        pk = max(pk, v)
        dd = min(dd, v / pk - 1)
    return dd


def part(r, eq, nf):
    x, h = [a - b for a, b in zip(r, eq)], len(r) // 2
    return {"months": len(r), "a_year_%": round(100 * yearly(r), 2), "equal_%": round(100 * yearly(eq), 2), "nifty_%": round(100 * yearly(nf), 2),
            "worst_fall_%": [round(100 * worst(y), 1) for y in (r, eq, nf)], "excess_a_month_%": round(100 * st.mean(x), 3),
            "halves_%": [round(100 * st.mean(y), 3) for y in (x[:h], x[h:])], "t": round(st.mean(x) / (st.stdev(x) or 1e9) * len(x) ** 0.5, 2)}


def judge(r, eq, nf):
    cut = int(0.7 * len(r))
    d = part(r[:cut], eq[:cut], nf[:cut])
    ok = min(d["halves_%"]) > 0 and d["t"] >= 2 and d["a_year_%"] > d["nifty_%"]
    out = {"disc": d, "screen": ok, "final": "not looked at (screen failed)", "passes": False}
    if ok:
        out["final"] = f = part(r[cut:], eq[cut:], nf[cut:])
        out["passes"] = f["excess_a_month_%"] > 0 and f["a_year_%"] > f["nifty_%"]
    return out


def test():
    days = [f"{y}-{m:02d}-{d:02d}" for y in (2001, 2002, 2003) for m in range(1, 13) for d in range(1, 22)]
    up, down = [1.001 ** i for i in range(len(days))], [0.999 ** i for i in range(len(days))]
    c = {"NIFTYBEES": up, "JUNIORBEES": down, "GOLDBEES": [1.0005 ** i for i in range(len(days))]}
    ends = [j - 1 for j in range(1, len(days)) if days[j][:7] != days[j - 1][:7]]
    assert weights("GEM", c, 400, ends) == {"NIFTYBEES": 1.0} and weights("GEM", {**c, "NIFTYBEES": down, "GOLDBEES": down}, 400, ends) == {}
    ends = [e for e in ends if e <= 419]
    assert weights("FABER3", c, 419, ends) == {"NIFTYBEES": 1 / 3, "GOLDBEES": 1 / 3}
    z = {s: [100 * (1 + (i % 2) * v) for i in range(200)] for s, v in zip(FUNDS, (0.01, 0.01, 0.005))}
    w = weights("INVVOL3", z, 150, [])
    assert abs(sum(w.values()) - 1) < 1e-9 and abs(w["GOLDBEES"] / w["NIFTYBEES"] - 2) < 0.02
    r = months("NIFTY", days, c)
    assert r[0][0] == "2002-02" and abs(r[1][1] - (1.001 ** 21 - 1)) < 1e-9 and r[0][1] < r[1][1], r[:2]
    later = {s: v[:420] + [9.0] * (len(v) - 420) for s, v in c.items()}                    # nothing of the future is used
    assert all(weights(x, c, 419, ends) == weights(x, later, 419, ends) for x in RULES)
    assert adjusted(["a", "b"], {"a": dict.fromkeys(FUNDS, 100.0), "b": {**dict.fromkeys(FUNDS, 100.0), "GOLDBEES": 1.0}})[1]["GOLDBEES"] == [100, 100]
    print("tests ok")


def main(argv) -> int:
    if argv[0] == "test":
        test()
        return 0
    step, folder = argv
    days = sorted(f[:-4] for f in os.listdir(folder) if f.endswith(".zip"))
    with ProcessPoolExecutor(3) as ex:
        px = dict(zip(days, ex.map(N50.closes, [os.path.join(folder, d + ".zip") for d in days], chunksize=40)))
    have, c = adjusted(days, px)
    print(json.dumps({"sessions": [have[0], have[-1], len(days), len(have)], "N": N_LAB + N_STUDY}))
    if step == "check":
        return 0
    m = {r: [x for _m, x in months(r, have, c)] for r in (*RULES, "EQUAL", "NIFTY")}
    for r in RULES:
        print(json.dumps({r: judge(m[r], m["EQUAL"], m["NIFTY"])}))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
