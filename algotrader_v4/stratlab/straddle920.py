"""
stratlab/straddle920.py — the 09:20 NIFTY short straddle on REAL 1-minute option prices. Research only: nothing here
trades, and no agent reads it.

DATA (not in the repository; licence CC-BY-NC-4.0, non-commercial): the Hugging Face dataset
thetrademarkk/india-index-options-1m, downloaded to a local directory:
    index/NIFTY.parquet                1-minute NIFTY spot bars
    options/NIFTY/<expiry>.parquet     1-minute bars of every strike of that expiry (strike, option_type, expiry)
Coverage is good only in the last ~8 sessions before each expiry; this study only uses the FRONT expiry, which is
always inside that window (weekly expiries).

PRE-REGISTERED (fixed in this file before any result was computed; do not tune to results)
  session D, front expiry E = the first expiry >= D present in the data
  decide   at 09:20 from the spot bar that STARTS 09:19 (complete at 09:20): ATM = spot rounded to the nearest 50
  enter    sell the ATM CE and the ATM PE at the OPEN of their bars that start 09:20, less the haircut
           max(Rs 0.05, 1 %) per leg; a leg without a 09:20 bar -> no trade that day (both legs or nothing)
  stop     per leg: the leg is bought back when a bar's HIGH >= entry x (1 + stop); fill = max(stop level, bar open)
           plus the haircut (a gap through the stop fills at the open). The other leg keeps running.
  exit     every open leg is bought back at the OPEN of the first bar starting at or after 15:15 (else the last bar
           of the session), plus the haircut
  costs    costs.round_trip_cost(buy, sell, "option") per leg (Rs 20 per order, STT 0.15 % of sold premium, NSE
           charges, SEBI, stamp, GST): the app's cost model
  size     lots = max(1, floor(Rs 5,00,000 / margin per lot)), margin per lot = 2 legs x 12 % of the spot notional
           (options_vrp.NAKED_MARGIN_PCT), at most 1,800 units per leg (one un-sliced order); lot size from
           options_vrp.LOT_SCHEDULE. Margin and lots depend only on the 09:20 spot.
  grid     stop in {0.25, 0.40, 0.50, none} x days in {all, dte<=2 (calendar), expiry day only} = 12 variants
  judge    lab protocol (protocol.py): DISCOVERY = first 70 % of sessions, net > 0 in both halves, PF >= 1.15,
           >= 150 trades (intraday); FINAL (last 30 %) only for screen passers: net > 0 and PF >= 1.05. A strategy is
           PROVEN only if it also clears the Deflated Sharpe Ratio >= 0.95 on daily P&L over the whole period, with
           N = N_LAB (the builder's trial count, rounded UP: every strategy the lab and the builder ever tried) + 12.

    cd algotrader_v4
    python -m stratlab.straddle920 <data dir> [--out report.json]
"""
from __future__ import annotations

import json
import math
import os
import sys
from dataclasses import dataclass
from datetime import date

import costs
from . import protocol as P
from . import trials as TR
from .options_vrp import LOT_SCHEDULE, NAKED_MARGIN_PCT

N_LAB = 60000                     # >= every trial the lab + builder have run (conservative: a larger N is stricter)
DSR_MIN = 0.95
STOPS = (0.25, 0.40, 0.50, None)
DAYS = ("all", "dte2", "expiry")
MARGIN_RS = 500000.0
MAX_UNITS = 1800
STRIKE_STEP = 50
DECIDE, ENTRY, EXIT = 9 * 60 + 19, 9 * 60 + 20, 15 * 60 + 15


def haircut(px: float) -> float:
    return max(0.05, 0.01 * px)


def lot_size(d: date) -> int:
    lot = LOT_SCHEDULE[0][1]
    for since, n in LOT_SCHEDULE:
        if d >= since:
            lot = n
    return lot


def units_for(spot: float, d: date) -> int:
    lot = lot_size(d)
    per_lot = 2 * NAKED_MARGIN_PCT * spot * lot
    lots = max(1, int(MARGIN_RS // per_lot))
    return min(lots * lot, (MAX_UNITS // lot) * lot)


@dataclass(frozen=True)
class Variant:
    stop: float | None
    days: str

    @property
    def id(self) -> str:
        s = "nostop" if self.stop is None else f"sl{int(round(self.stop * 100))}"
        return f"STRADDLE920-{s}-{self.days}"


VARIANTS = tuple(Variant(s, d) for s in STOPS for d in DAYS)


# ---------------------------------------------------------------------------------------------------------- data
def _bars(df) -> dict:
    return {int(r[0]): (r[1], r[2], r[3], r[4]) for r in df[["m", "open", "high", "low", "close"]].itertuples(index=False)}


def day_trades(data_dir: str) -> list:
    """Per session the decision inputs (independent of the variant). Streams one expiry file at a time and keeps only
    the two ATM legs of each session for which that expiry is the front expiry."""
    import pandas as pd
    ix = pd.read_parquet(os.path.join(data_dir, "index", "NIFTY.parquet")).drop_duplicates(subset=["timestamp"])
    ix["m"] = ix.timestamp.dt.hour * 60 + ix.timestamp.dt.minute
    dec = ix[ix.m == DECIDE].set_index("trading_day").close.to_dict()
    odir = os.path.join(data_dir, "options", "NIFTY")
    expiries = sorted(f[:-8] for f in os.listdir(odir) if f.endswith(".parquet"))
    sessions = sorted(ix.trading_day.unique())
    by_exp: dict = {}
    for day in sessions:
        e = next((x for x in expiries if x >= day), None)
        if e is not None:
            by_exp.setdefault(e, []).append(day)
    out = []
    for e in expiries:
        days = by_exp.get(e)
        if not days:
            continue
        o = pd.read_parquet(os.path.join(odir, e + ".parquet"),
                            columns=["timestamp", "open", "high", "low", "close", "trading_day", "strike", "option_type"])
        o = o[o.trading_day.isin(days)].drop_duplicates(subset=["timestamp", "strike", "option_type"])
        o["m"] = o.timestamp.dt.hour * 60 + o.timestamp.dt.minute
        g = {k: v for k, v in o.groupby(["trading_day", "strike", "option_type"])}
        for day in days:
            if day not in dec:
                out.append({"day": day, "expiry": e, "skip": "no 09:19 spot bar"})
                continue
            s = float(dec[day])
            k = int(round(s / STRIKE_STEP) * STRIKE_STEP)
            ce, pe = g.get((day, k, "CE")), g.get((day, k, "PE"))
            ce = _bars(ce) if ce is not None else {}
            pe = _bars(pe) if pe is not None else {}
            if ENTRY not in ce or ENTRY not in pe:
                out.append({"day": day, "expiry": e, "skip": "no 09:20 bar"})
                continue
            dte = (date.fromisoformat(e) - date.fromisoformat(day)).days
            out.append({"day": day, "expiry": e, "spot": s, "strike": k, "dte": dte, "ce": ce, "pe": pe})
        del o, g
    return sorted(out, key=lambda d: d["day"])


# ---------------------------------------------------------------------------------------------------------- sim
def sim_leg(bars: dict, entry_open: float, stop: float | None):
    """Short one leg from the 09:20 open. -> (sell_px, buy_px, exit_minute, stopped)."""
    sell = entry_open - haircut(entry_open)
    lvl = None if stop is None else entry_open * (1 + stop)
    mins = sorted(m for m in bars if m >= ENTRY)
    for m in mins:
        o, h, l, c = bars[m]
        if m >= EXIT:
            return sell, o + haircut(o), m, False
        if lvl is not None and h >= lvl:
            px = max(lvl, o)
            return sell, px + haircut(px), m, True
    last = mins[-1]
    c = bars[last][3]
    return sell, c + haircut(c), last, False


def run_variant(v: Variant, days: list) -> list:
    trades = []
    for d in days:
        if "skip" in d:
            continue
        if v.days == "dte2" and d["dte"] > 2:
            continue
        if v.days == "expiry" and d["dte"] != 0:
            continue
        q = units_for(d["spot"], date.fromisoformat(d["day"]))
        gross = cost = 0.0
        stops = 0
        for leg in ("ce", "pe"):
            bars = d[leg]
            sell, buy, _, st = sim_leg(bars, bars[ENTRY][0], v.stop)
            gross += (sell - buy) * q
            cost += costs.round_trip_cost(buy * q, sell * q, "option")
            stops += st
        trades.append({"symbol": "NIFTY", "entry_date": d["day"], "exit_date": d["day"], "net": round(gross - cost, 2),
                       "gross": round(gross, 2), "cost": round(cost, 2), "qty": q, "strike": d["strike"],
                       "dte": d["dte"], "stops": stops})
    return trades


# ---------------------------------------------------------------------------------------------------------- judge
def _pf(ts):
    w = sum(t["net"] for t in ts if t["net"] > 0)
    l = -sum(t["net"] for t in ts if t["net"] < 0)
    return float("inf") if l == 0 and w > 0 else (w / l if l else 0.0)


def judge(v: Variant, trades: list, sessions: list, n_trials: int, var_sr: float) -> dict:
    n = len(sessions)
    cut = sessions[int(n * P.DISCOVERY_FRAC)]
    mid = sessions[int(n * P.DISCOVERY_FRAC / 2)]
    disc = [t for t in trades if t["entry_date"] < cut]
    h1 = [t for t in disc if t["entry_date"] < mid]
    h2 = [t for t in disc if t["entry_date"] >= mid]
    fin = [t for t in trades if t["entry_date"] >= cut]
    net = lambda ts: round(sum(t["net"] for t in ts), 2)
    screen = (net(h1) > 0 and net(h2) > 0 and _pf(disc) >= P.SCREEN_MIN_PF
              and len(disc) >= P.SCREEN_MIN_TRADES["intraday"])
    final_ok = None
    if screen:
        final_ok = net(fin) > 0 and _pf(fin) >= 1.05
    daily = {}
    for t in trades:
        daily[t["entry_date"]] = daily.get(t["entry_date"], 0.0) + t["net"]
    series = [daily.get(s, 0.0) for s in sessions]
    mu = sum(series) / len(series)
    sd = math.sqrt(sum((x - mu) ** 2 for x in series) / (len(series) - 1))
    sr = mu / sd if sd > 0 else 0.0
    sk = sum((x - mu) ** 3 for x in series) / len(series) / sd ** 3 if sd > 0 else 0.0
    ku = sum((x - mu) ** 4 for x in series) / len(series) / sd ** 4 if sd > 0 else 3.0
    ds = TR.dsr(sr, len(series), sk, ku, n_trials, var_sr)
    return {"id": v.id, "trades": len(trades), "net": net(trades), "pf": round(_pf(trades), 3),
            "disc": {"trades": len(disc), "net": net(disc), "pf": round(_pf(disc), 3), "h1": net(h1), "h2": net(h2)},
            "screen": screen, "final": ({"trades": len(fin), "net": net(fin), "pf": round(_pf(fin), 3)}
                                        if screen else "not looked at (screen failed)"),
            "final_ok": final_ok, "sr_daily": round(sr, 4), "skew": round(sk, 2), "kurt": round(ku, 2),
            "dsr": None if ds["dsr"] != ds["dsr"] else round(ds["dsr"], 4), "sr0": round(ds["sr0"], 4),
            "win_rate": round(sum(t["net"] > 0 for t in trades) / max(1, len(trades)), 3),
            "worst_day": round(min((t["net"] for t in trades), default=0.0), 2),
            "proven": bool(screen and final_ok and ds["dsr"] == ds["dsr"] and ds["dsr"] >= DSR_MIN),
            "by_year": {y: net([t for t in trades if t["entry_date"][:4] == y])
                        for y in sorted({t["entry_date"][:4] for t in trades})}}


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    out = None
    if "--out" in argv:
        i = argv.index("--out")
        out = argv[i + 1]
        del argv[i:i + 2]
    days = day_trades(argv[0])
    sessions = [d["day"] for d in days]
    runs = {v.id: run_variant(v, days) for v in VARIANTS}
    # variance of the daily Sharpe across this study's own variants (the DSR's V)
    srs = []
    for v in VARIANTS:
        daily = {}
        for t in runs[v.id]:
            daily[t["entry_date"]] = daily.get(t["entry_date"], 0.0) + t["net"]
        xs = [daily.get(s, 0.0) for s in sessions]
        mu = sum(xs) / len(xs)
        sd = math.sqrt(sum((x - mu) ** 2 for x in xs) / (len(xs) - 1))
        srs.append(mu / sd if sd else 0.0)
    m = sum(srs) / len(srs)
    var_sr = max(sum((x - m) ** 2 for x in srs) / (len(srs) - 1), 1e-6)
    n_trials = N_LAB + len(VARIANTS)
    res = [judge(v, runs[v.id], sessions, n_trials, var_sr) for v in VARIANTS]
    rep = {"sessions": len(sessions), "first": sessions[0], "last": sessions[-1],
           "skipped_no_bar": sum("skip" in d for d in days), "n_trials": n_trials, "var_sr": var_sr,
           "results": res, "proven": [r["id"] for r in res if r["proven"]]}
    print(json.dumps(rep, indent=1, default=str))
    if out:
        with open(out, "w") as f:
            json.dump({"report": rep, "trades": runs}, f, default=str)
    return 0


if __name__ == "__main__":
    sys.exit(main())
