"""
stratlab/regular_batch30.py - regular batch 30 (owner, 29 Dec 2026: "Yes build attn_on with futures"): attn_on's own trades carried in
the share's monthly FUTURE instead of the share. Research only: nothing here trades, and no agent reads it.

QUESTION  attn_on (stratlab/attention.py) buys at 15:21 and sells at the next opening price. The app books it as a delivery trade: about
          0.22 % a round trip. A stock future costs about 0.06 %. Batch 28 put futures COSTS on SHARE prices; here the futures' own
          prices, lots, ban list and expiry days are used.
SIGNAL    regular_batch28.signals and top_a_day, unchanged (attention.attention_rule, the 10 largest volume ratios a day).
CONTRACT  the nearest monthly future of the share that expires strictly AFTER the exit session (so no position is held into an expiry
          day: near an expiry it is the next month's). Skipped, never replaced by another share:
  no_contract  the share has no such future that day         ban        the share is on the exchange's ban list of the entry day
  no_trade     the contract did not trade on the entry day   adjusted   its lot differs between the two days (a corporate action)
  lot_too_big  one lot is worth more than Rs 20 lakh         no_ban_list  the exchange's list of that day is missing
  ex_date      the exit day is an ex-date (left out in batch 28 too)
  no_scale     the two price sources do not fit together (see SCALE)
SIZE      Rs 20 lakh a trade (the app's), rounded DOWN to whole lots. The lot is the file's; the files before 2024 do not carry it: there
          it is the greatest common divisor of the contract's open interest and its changes over all days on file.
PRICES    in:  the share's price at 15:21 x (the future's close / the share's official close of that day). The daily files have no 15:21
               price of the future; both closes are the average price of the last half hour, so their ratio is the day's basis.
          out: the future's own official opening price. No opening trade on the exit day: its settlement price of that day.
          0.05 % slippage a side (the app's paper setting), costs "future".
SCALE     the 1-minute share prices are adjusted for later splits, bonuses and dividends, the futures are not. A trade's factor = the
          share's official opening price of the exit day / its 1-minute opening price of that day; both share prices are multiplied by
          it. The official close of the entry day must then lie within 5 % of the scaled 15:21 price.
AGAINST   the same quantity bought and sold as shares at the share's prices, the same slippage, costs "equity_cnc" (as the app books it).
PRE-REGISTERED (fixed in this file and committed before any result was computed; do not tune to results)
  FUT       => N_STUDY = 1
JUDGE     gain of a day = net as futures - net of the same quantities as shares. DISCOVERY = the first 70 % of the sessions, FINAL the rest.
  CHEAPER   gain > 0 in both halves of DISCOVERY with t >= 2.5 over the days with a trade; then FINAL: gain > 0; and over all years the
            gain stays > 0 with twice the slippage on the future only (0.10 % a side).
  EARNS     its OWN net > 0 in both halves of DISCOVERY and in FINAL, and still > 0 over all years with twice the slippage.
  PROVEN    EARNS and DSR >= 0.95 over all trials (variance of the Sharpe ratio under no edge: 1 / sessions).
REPORT    (not judged) the skipped signals by reason and what they made as shares; the basis; how far the future's opening price is from
          the share's; results by year; the last 12 months; 2 / 5 / 10 / 15 bps slippage a side; next-month contracts apart; the trades since
          3 Aug 2026 apart (closing auction in the shares, so the two closes no longer cover the same minutes).
KNOWN LIMITS  today's index members; the years to 2025 are the ones attn_on was found on. The entry is an estimate from the basis at the close.
          The first futures trade of a day can be one small lot; an opening session for futures exists only since Dec 2025. A real sell
          order at 09:15 may get another price: hence the slippage table.

    cd algotrader_v4
    python -m stratlab.regular_batch30 check <dir with min/> <bhavcopy zips> <futures files[,more]> <ban files> <dir with ca/>   # counts, no result
    python -m stratlab.regular_batch30 run   <the same five> [--out report.json] [--jobs 4]
"""
from __future__ import annotations

import csv
import gzip
import json
import math
import multiprocessing as mp
import os
import sys
from collections import Counter

import numpy as np

import costs
from . import regular_batch21 as B21
from . import regular_batch24 as B24
from . import regular_batch25 as B25
from . import regular_batch26 as B26
from . import regular_batch28 as B28
from . import regular_momrot_pit as P
from . import regular_options as RO

N_LAB, N_STUDY = 351150, 1
RS, SLIP = 20e5, 0.0005
LEVELS = (0.0002, 0.0005, 0.0010, 0.0015)
T_MIN, DSR_MIN = 2.5, 0.95
AUCTION_FROM = "2026-08-03"


# ── the futures files ─────────────────────────────────────────────────────────────────────────
def read_futures(dirs, day):
    """{symbol: {expiry: row}} of one day (yyyymmdd); several directories are laid over each other."""
    out = {}
    for d in dirs:
        f = os.path.join(d, f"{day}.csv.gz")
        if os.path.exists(f):
            with gzip.open(f, "rt") as fh:
                for r in csv.DictReader(fh):
                    out.setdefault(r["symbol"], {})[r["expiry"]] = {
                        k: float(r[k] or 0) for k in ("open", "close", "settle", "contracts", "oi", "chg_oi", "lot")}
    return out


def lots(files):
    """{(symbol, expiry): greatest common divisor of the open interest and its changes over all days}."""
    g = {}
    for book in files.values():
        for s, cs in book.items():
            for e, r in cs.items():
                g[s, e] = math.gcd(g.get((s, e), 0), int(r["oi"]), abs(int(r["chg_oi"])))
    return g


# ── one trade ─────────────────────────────────────────────────────────────────────────────────
def net_of(q, p0, p1, slip, kind):
    e, z = p0 * (1 + slip), p1 * (1 - slip)
    return float((z - e) * q - costs.round_trip_cost(e * q, z * q, kind))


def carry(sig, files, lot_of, share_close, share_open, banned, ex=frozenset()):
    """One signal -> (its row, None) or (None, why it is skipped). share_close / share_open: the share's official close of the entry day
    and open of the exit day; ex: {(symbol, exit day)} of the ex-dates."""
    day, _ratio, sym, out, p0, p1, _late = sig
    if (sym, out) in ex:
        return None, "ex_date"
    a, b = files.get(day, {}).get(sym, {}), files.get(out, {}).get(sym, {})
    due = sorted(e for e in a if e > B24.iso(out))
    if not due:
        return None, "no_contract"
    k = share_open / p1 if share_open else 0.0
    p0, p1 = p0 * k, p1 * k
    if not share_close or not k or abs(share_close / p0 - 1) > 0.05:
        return None, "no_scale"
    e = due[0]
    r, x = a[e], b.get(e)
    if banned is None:
        return None, "no_ban_list"
    if sym in banned:
        return None, "ban"
    if r["contracts"] <= 0 or r["close"] <= 0:
        return None, "no_trade"
    if x is None or r["lot"] != x["lot"]:
        return None, "adjusted"
    f0 = p0 * r["close"] / share_close
    lot = int(r["lot"]) or lot_of.get((sym, e), 0)
    n = int(RS // (f0 * (1 + SLIP) * lot)) if lot > 0 else 0
    if n < 1:
        return None, "lot_too_big"
    q, f1 = n * lot, x["open"] or x["settle"]
    row = {"symbol": sym, "entry_date": B24.iso(day), "exit_date": B24.iso(out), "expiry": e, "next_month": e != min(a), "q": q,
           "value": f0 * q, "basis": r["close"] / share_close - 1, "open_gap": f1 / p1 - 1, "opened": x["open"] > 0,
           "share": net_of(q, p0, p1, SLIP, "equity_cnc"), "move": p1 / p0 - 1, "move_fut": f1 / f0 - 1}
    for s in LEVELS:
        row[f"n{s * 1e4:.0f}"] = net_of(q, f0, f1, s, "future")
    row["net"] = row["n5"]
    row["gain"], row["gain10"] = row["net"] - row["share"], row["n10"] - row["share"]
    return row, None


# ── the verdict ───────────────────────────────────────────────────────────────────────────────
def total(rows, k, a="", b="9"):
    return sum(r[k] for r in rows if a <= r["entry_date"] < b)


def judge(rows, sess):
    mid, cut = sess[int(len(sess) * 0.35)], sess[int(len(sess) * 0.70)]
    d = B26.by_day(rows, "gain")
    disc = np.array([d[k] for k in sorted(d) if k < cut])
    sd = disc.std(ddof=1) if len(disc) > 1 else 0.0
    t = float(disc.mean() / (sd / math.sqrt(len(disc)))) if sd > 0 else 0.0
    part = lambda k: [total(rows, k, "", mid), total(rows, k, mid, cut), total(rows, k, cut)]
    g, own = part("gain"), part("net")
    r = {"gain": [round(x) for x in g], "t": round(t, 2), "gain_double_slippage": round(total(rows, "gain10")),
         "own": [round(x) for x in own], "own_double_slippage": round(total(rows, "n10"))}
    r["cheaper"] = bool(g[0] > 0 and g[1] > 0 and t >= T_MIN and g[2] > 0 and total(rows, "gain10") > 0)
    r["earns"] = bool(min(own) > 0 and total(rows, "n10") > 0)
    RO.N_LAB, RO.N_STUDY = N_LAB, N_STUDY
    r["dsr"] = RO.judge("FUT", rows, sess, 1.0 / len(sess))["dsr"]
    r["proven"] = bool(r["earns"] and r["dsr"] is not None and r["dsr"] >= DSR_MIN)
    return r


def describe(rows):
    v = sum(r["value"] for r in rows)
    pct = lambda k: round(100 * total(rows, k) / v, 4) if v else None
    return {**B26.shape(rows), "days": len({r["entry_date"] for r in rows}), "as_shares": round(total(rows, "share")),
            "pct_as_shares": pct("share"), "average_value": round(v / max(1, len(rows))),
            **{f"pct_{s * 1e4:.0f}bps": pct(f"n{s * 1e4:.0f}") for s in LEVELS}}


def evaluate(rows, sess):
    cut = sess[int(len(sess) * 0.70)]
    q = lambda k: [round(float(x), 5) for x in np.quantile([r[k] for r in rows], (0.05, 0.25, 0.5, 0.75, 0.95))]
    year_ago = f"{int(sess[-1][:4]) - 1}{sess[-1][4:]}"
    parts = {"all": rows, "discovery": [r for r in rows if r["entry_date"] < cut], "final": [r for r in rows if r["entry_date"] >= cut],
             "last 12 months": [r for r in rows if r["entry_date"] > year_ago], "next month": [r for r in rows if r["next_month"]],
             "since the closing auction": [r for r in rows if r["entry_date"] >= AUCTION_FROM],
             **{y: [r for r in rows if r["entry_date"][:4] == y] for y in sorted({r["entry_date"][:4] for r in rows})}}
    return {"n_trials": N_LAB + N_STUDY, "sessions": [sess[0], cut, sess[-1], len(sess)], "verdict": judge(rows, sess),
            "no_opening_trade": sum(not r["opened"] for r in rows), "basis": q("basis"), "future_open_against_share_open": q("open_gap"),
            "move_before_costs_pct": {k: round(100 * float(np.mean([r[k] for r in rows])), 4) for k in ("move", "move_fut")},
            "parts": {k: describe(v) for k, v in parts.items() if v}}


# ── the files ─────────────────────────────────────────────────────────────────────────────────
def collect(src, prices, futures, bans, feeds, jobs=4):
    """(rows, [(signal, why it was skipped)], sessions, counts)."""
    from validated_data import UNIVERSE
    index, dirs = B24.group_index(src), futures.split(",")
    d, n = B24.read_symbol(index, "NIFTY", {})[:2]
    cal = [x for x, k in zip(d, n) if k >= B24.MIN_BARS]
    prev_day, names = dict(zip(cal[1:], cal[:-1])), sorted(UNIVERSE)
    size = math.ceil(len(names) / (jobs * 4))
    with mp.Pool(jobs) as pool:
        raw = [r for g in pool.map(B28._share, [(index, names[i:i + size], prev_day) for i in range(0, len(names), size)], 1) for r in g]
        top = B28.top_a_day(raw)
        entry = sorted({r[0] for r in top})
        need = sorted({x for r in top for x in (r[0], r[3])})
        files = dict(zip(need, pool.starmap(read_futures, [(dirs, x) for x in need], 8)))
        news = pool.apply_async(B26._feeds, (feeds,))
        daily = dict(zip(need, pool.map(P.read, [os.path.join(prices, B24.iso(x) + ".zip") for x in need], 8)))
        _filed, exs = news.get()
    now, all_names = last_names(daily), set(names)
    name = lambda s, i: s if s in all_names else now.get(i, s)
    px = {x: {name(s, i): (o, c) for s, i, o, c, *_ in rs} for x, rs in daily.items()}
    on = {(name(s, i), t) for s, i, t in exs}
    ex = {(r[2], r[3]) for r in top if (r[2], B26.midnight(B24.iso(r[3])) // B25.DAY_T) in on}
    ban = {x: B21.read_ban(os.path.join(bans, B24.iso(x) + ".csv"), B24.iso(x)) for x in entry}
    lot_of, rows, lost = lots(files), [], []
    for r in top:
        row, why = carry(r, files, lot_of, px[r[0]].get(r[2], (0, 0))[1], px[r[3]].get(r[2], (0, 0))[0], ban[r[0]], ex)
        if row:
            rows.append(row)
        else:
            lost.append((r, why))
    counts = {"signals": len(raw), "top 10 a day": len(top), "as futures": len(rows), **Counter(w for _r, w in lost),
              "days without a futures file": sum(not v for v in files.values()), "next month": sum(r["next_month"] for r in rows)}
    return rows, lost, [B24.iso(x) for x in cal][B28.AT.LOOKBACK:-1], counts


def last_names(daily):
    """{company number (ISIN): the last symbol it traded under}: the older files carry the older names."""
    return {i: s for x in sorted(daily) for s, i, *_ in daily[x]}


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    opt = {}
    for k in ("--out", "--jobs"):
        if k in argv:
            i = argv.index(k)
            opt[k] = argv[i + 1]
            del argv[i:i + 2]
    step, *where = argv
    rows, lost, sess, counts = collect(*where, jobs=int(opt.get("--jobs", 4)))
    if step == "check":
        print(json.dumps(counts, indent=1))
        return 0
    skipped = {}
    for r, why in lost:
        skipped.setdefault(why, []).append(net_of(int(RS // r[4]), r[4], r[5], SLIP, "equity_cnc"))
    rep = {"counts": counts, **evaluate(rows, sess),
           "skipped_as_shares": {k: {"trades": len(v), "net": round(sum(v))} for k, v in skipped.items()}}
    if "--out" in opt:
        json.dump(rep, open(opt["--out"], "w"), indent=1)
    print(json.dumps(rep, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
