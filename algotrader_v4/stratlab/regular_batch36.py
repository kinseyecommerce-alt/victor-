"""
stratlab/regular_batch36.py - regular batch 36 (owner, 31 Dec 2026: "Some thing we missed to find strategies find the issue first"): the lab's
held short rules with the market taken out. Research only: nothing here trades, no agent reads it.

THE GAP   since batch 17 a held BUY is judged by its excess over the market, but a held SHORT by its plain result. A short that picks the right
          shares still loses when all shares rise, and was rejected for the market's rise, not for its choice. The usual form of such a rule is
          a pair: short the share's future, buy NIFTY futures for the same money. The lab never tested that form of these rules.
RULES     every rule of batches 25-34 that held a short for days, same trades, same days, same share prices, plus the NIFTY leg:
          NEWS_DN_5_S, NONE_UP_5_S (25), EXIT_5_S (31), ROLL_DN_5_S, ROLL_DN_20_S (32), INFLOW_UP_20_S, LEVEL_HIGH_20_S (34)
   => N_STUDY = 7.
NIFTY LEG opening price of the NIFTY 50 fund (NIFTYBEES, adjusted for its split) on the entry and the exit day, for the share's Rs; 0.02 %
          slippage a side and the costs of a future. The carry inside both futures is taken as equal.
JUDGE     as before: DISCOVERY = the first 70 % of the study's own sessions, both halves > 0, PF >= 1.15, >= 150 trades; one FINAL look; ADD
          as batch 14, half the years positive, FINAL > 0 with doubled slippage and without its 3 best trades. DSR at the global N.
          CLUSTER t: the mean of the results by entry week divided by its standard error, on every fourth week for the 20-session rules (their
          trades overlap); reported, not a condition.
SEEN      before this file was written the trades' average excess over the equal-weight list of 500 shares had been computed over the whole period
          (+0.98, +0.38, +0.01, +0.22, -0.02, +0.91, +0.84 % a trade before costs). The FINAL part is therefore not unseen: a pass here
          is a reason for a paper trial, never a proof. The result against NIFTY itself had not been computed.
PRE-REGISTERED: fixed in this file and committed before any result was computed; do not tune to results.

    cd algotrader_v4
    python -m stratlab.regular_batch36 <bhavcopy zips> <b25.json> <b31.json> <b32.json> <b34.json> [--out report.json]      # the studies' --out files
"""
from __future__ import annotations

import csv
import io
import json
import os
import sys
import zipfile

from . import costs
from . import regular_batch14 as B14
from . import regular_batch2 as B2
from . import regular_options as RO

N_LAB = 351181
RULES = (("NEWS_DN_5_S", "NONE_UP_5_S"), ("EXIT_5_S",), ("ROLL_DN_5_S", "ROLL_DN_20_S"), ("INFLOW_UP_20_S", "LEVEL_HIGH_20_S"))
N_STUDY = sum(len(r) for r in RULES)
FUND, SLIP = "NIFTYBEES", 0.0002


def fund_row(path):
    """(open, close, previous close) of the fund in one day's file, or None."""
    z = zipfile.ZipFile(path)
    for r in csv.DictReader(io.TextIOWrapper(z.open(z.namelist()[0]), "utf-8", errors="replace")):
        old = "SYMBOL" in r
        if (r["SYMBOL"] if old else r["TckrSymb"]).strip() == FUND and (r["SERIES"] if old else r["SctySrs"]).strip() == "EQ":
            return tuple(float(r[k]) for k in (("OPEN", "CLOSE", "PREVCLOSE") if old else ("OpnPric", "ClsPric", "PrvsClsgPric")))
    return None


def fund_opens(days, row_of):
    """{day: opening price in the units of the first day}: the factor changes where the previous close printed today is not yesterday's close."""
    out, k, last = {}, 1.0, None
    for d in days:
        r = row_of(d)
        if not r or min(r) <= 0:
            continue
        o, c, p = r
        if last and not 0.8 < c / last < 1.25:                  # a split: by the exchange's previous close if adjusted, else by today's open
            k *= last / (p if not 0.8 < p / last < 1.25 else o)
        out[d], last = o * k, c
    return out


def pair(t, opens):
    """The short trade t plus the NIFTY leg; None without a price of the fund."""
    a, b = opens.get(t["entry_date"]), opens.get(t["exit_date"])
    if not a or not b:
        return None
    rs, out = t["entry"] * t["qty"], dict(t)
    for name, k in (("", 1), ("_2x", 2)):
        buy, sell = rs * (1 + SLIP * k), rs * b / a * (1 - SLIP * k)
        leg = sell - buy - costs.round_trip_cost(buy, sell, "future")
        out["net" + name] = round(t["net" + name] + leg, 2)
        if k == 1:
            out["gross"], out["nifty"] = round(t["gross"] + sell - buy, 2), round(leg, 2)
    return out


def cluster_t(trades, days, step):
    """t of the average results by entry week, every step-th week."""
    at, by = {d: j for j, d in enumerate(days)}, {}
    for t in trades:
        by.setdefault(at[t["entry_date"]] // 5, []).append(t["net"])
    xs = [sum(v) / len(v) for w, v in sorted(by.items()) if w % step == 0]
    if len(xs) < 3:
        return None
    m = sum(xs) / len(xs)
    sd = (sum((x - m) ** 2 for x in xs) / (len(xs) - 1)) ** 0.5
    return round(m / sd * len(xs) ** 0.5, 2) if sd else None


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    out = None
    if "--out" in argv:
        i = argv.index("--out")
        out = argv[i + 1]
        del argv[i:i + 2]
    folder, files = argv[0], argv[1:]
    days = sorted(f[:-4] for f in os.listdir(folder) if f.endswith(".zip"))
    opens = fund_opens(days, lambda d: fund_row(os.path.join(folder, d + ".zip")))
    RO.N_LAB, RO.N_STUDY = N_LAB, N_STUDY
    res, tr, lost = [], {}, {}
    for f, rules in zip(files, RULES):
        d = json.load(open(f))
        sess = days[days.index(d["report"]["sessions"][0]):]
        new = {}
        for v in rules:
            both = [pair(t, opens) for t in d["trades"][v]]
            new[v], lost[v] = [t for t in both if t], sum(t is None for t in both)
        var = B2._var_sr(new, sess) if len(new) > 1 else 1e-6
        for v, ts in new.items():
            r = B14.assess({v: ts}, sess, var, lambda _t: {})[0]
            r["plain"], r["average_%"] = round(sum(t["net"] for t in d["trades"][v])), round(100 * sum(t["net"] for t in ts) / sum(t["entry"] * t["qty"] for t in ts), 3)
            r["cluster_t"], r["cut"] = cluster_t(ts, days, 4 if "_20" in v else 1), sess[int(len(sess) * RO.P.DISCOVERY_FRAC)]
            res.append(r)
        tr.update(new)
    rep = {"n_trials": N_LAB + N_STUDY, "fund_days": [len(opens), len(days)], "fund_growth": round(opens[max(opens)] / opens[min(opens)], 3),
           "no_fund_price": lost, "results": res, "add": [r["id"] for r in res if r["passes"]]}
    print(json.dumps(rep, default=str))
    if out:
        with open(out, "w") as f:
            json.dump({"report": rep, "trades": tr}, f, default=str)
    return 0


if __name__ == "__main__":
    sys.exit(main())
