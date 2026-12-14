"""
stratlab/regular_opt_engine.py - a small engine for "regular" (named, publicly common) NIFTY / BANKNIFTY intraday
option strategies on REAL 1-minute option prices. Research only: nothing here trades, and no agent reads it.

DATA (not in the repository; licence CC-BY-NC-4.0, non-commercial; the same source as stratlab/straddle920.py):
Hugging Face thetrademarkk/india-index-options-1m, downloaded to a local directory:
    index/<SYM>.parquet                 1-minute index bars
    options/<SYM>/<expiry>.parquet      1-minute bars of every strike of that expiry
Coverage is good only in the last ~8 sessions before each expiry, so every strategy here trades the FRONT expiry
(the first expiry on or after the session). BANKNIFTY files are monthly expiries only, so BANKNIFTY sessions are the
last ~8 sessions of each month.

Minute index m = minutes since 09:15 (0 = the 09:15 bar, 374 = 15:29). Every array is float64 of length 375, NaN
where the dataset has no bar.

Fills (fixed, the same for every strategy):
  enter     at the OPEN of the entry minute's bar, less (sell) / plus (buy) the haircut max(Rs 0.05, 1 %)
  leg stop  short leg: bought back when a bar's HIGH >= level, fill max(level, bar open) + haircut;
            long leg: sold when a bar's LOW <= level, fill min(level, bar open) - haircut (a gap fills at the open)
  combined  (premium-sum stop / target, trailing) is checked on bar CLOSES and filled at the NEXT bar's OPEN
            (never on the bar that triggered it: no look-ahead)
  exit      every open leg at the OPEN of the exit minute's bar (else the last bar before it), with the haircut
  missing   a leg without a bar at the entry minute -> no trade that day (all legs or nothing); a missing bar while
            open is skipped (the leg keeps its last price)
  costs     costs.round_trip_cost(buy, sell, "option") per leg (the app's cost model)
"""
from __future__ import annotations

import math
import os
from dataclasses import dataclass, field
from datetime import date

import numpy as np

import costs

NMIN = 375
STEP = {"NIFTY": 50, "BANKNIFTY": 100}
# lot sizes (approximate exchange history; sizing below is by capital, so the lot only rounds the quantity)
LOTS = {"NIFTY": ((date(2000, 1, 1), 50), (date(2024, 11, 20), 75), (date(2025, 12, 31), 65)),
        "BANKNIFTY": ((date(2000, 1, 1), 25), (date(2023, 7, 1), 15), (date(2024, 11, 20), 30),
                      (date(2025, 12, 31), 30))}
MAX_UNITS = {"NIFTY": 1800, "BANKNIFTY": 600}     # one un-sliced order per leg (NSE freeze quantity)
NAKED_MARGIN_PCT = 0.12                           # of spot notional per short leg (the lab's margin model)
SELL_MARGIN_RS = 500000.0                         # option SELLING structures: Rs 5 lakh margin
BUY_PREMIUM_RS = 100000.0                         # option BUYING: Rs 1 lakh of premium
DEFINED_RISK_RS = 100000.0                        # defined-risk structures: Rs 1 lakh of maximum loss


def haircut(px: float) -> float:
    return max(0.05, 0.01 * px)


def lot_size(sym: str, d: date) -> int:
    lot = LOTS[sym][0][1]
    for since, n in LOTS[sym]:
        if d >= since:
            lot = n
    return lot


def minute_of(ts) -> np.ndarray:
    return (ts.dt.hour * 60 + ts.dt.minute - (9 * 60 + 15)).to_numpy()


# ------------------------------------------------------------------------------------------------------------ data
@dataclass
class Day:
    sym: str
    day: str                      # trading day ISO
    expiry: str
    dte: int                      # calendar days to expiry
    spot: dict                    # "o","h","l","c" -> np.ndarray(375)
    chain: dict                   # (strike, "CE"/"PE") -> dict "o","h","l","c" -> np.ndarray(375)
    prev_close: float = float("nan")
    hist: list = field(default_factory=list)   # earlier sessions' (day, o, h, l, c) daily bars, oldest first
    prev_spot: dict | None = None              # the previous session's minute arrays (like `spot`)

    def leg(self, strike: int, typ: str):
        return self.chain.get((int(strike), typ))

    @property
    def weekday(self) -> int:
        return date.fromisoformat(self.day).weekday()


def _arrays(df) -> dict:
    out = {}
    m = df["m"].to_numpy()
    ok = (m >= 0) & (m < NMIN)
    for k, col in (("o", "open"), ("h", "high"), ("l", "low"), ("c", "close")):
        a = np.full(NMIN, np.nan)
        a[m[ok]] = df[col].to_numpy()[ok]
        out[k] = a
    return out


def iter_days(data_dir: str, sym: str, width: int = 16):
    """Yield one Day per session that has a front-expiry file, oldest first, with the chain cut to strikes within
    `width` steps of the session's 09:15 open (enough for ATM +- a few strikes and premium-based selection)."""
    import pandas as pd
    ix = pd.read_parquet(os.path.join(data_dir, "index", f"{sym}.parquet")).drop_duplicates(subset=["timestamp"])
    ix["m"] = minute_of(ix.timestamp)
    spot = {d: _arrays(g) for d, g in ix.groupby("trading_day")}
    sessions = sorted(spot)
    daily = []
    for d in sessions:
        a = spot[d]
        c = a["c"][~np.isnan(a["c"])]
        o = a["o"][~np.isnan(a["o"])]
        if len(c) and len(o):
            daily.append((d, float(o[0]), float(np.nanmax(a["h"])), float(np.nanmin(a["l"])), float(c[-1])))
    didx = {r[0]: i for i, r in enumerate(daily)}
    odir = os.path.join(data_dir, "options", sym)
    expiries = sorted(f[:-8] for f in os.listdir(odir) if f.endswith(".parquet"))
    by_exp: dict = {}
    for d in sessions:
        e = next((x for x in expiries if x >= d), None)
        if e is not None:
            by_exp.setdefault(e, []).append(d)
    step = STEP[sym]
    for e in expiries:
        days = by_exp.get(e)
        if not days:
            continue
        o = pd.read_parquet(os.path.join(odir, e + ".parquet"),
                            columns=["timestamp", "open", "high", "low", "close", "trading_day", "strike",
                                     "option_type"])
        o = o[o.trading_day.isin(days)].drop_duplicates(subset=["timestamp", "strike", "option_type"])
        if o.empty:
            continue
        o["m"] = minute_of(o.timestamp)
        for d, g in o.groupby("trading_day"):
            s0 = spot[d]["o"][0] if not np.isnan(spot[d]["o"][0]) else np.nanmean(spot[d]["o"])
            if not s0 == s0:
                continue
            k0 = round(s0 / step) * step
            g = g[(g.strike >= k0 - width * step) & (g.strike <= k0 + width * step)]
            chain = {(int(k), t): _arrays(gg) for (k, t), gg in g.groupby(["strike", "option_type"])}
            i = didx.get(d)
            prev = daily[i - 1][4] if i else float("nan")
            hist = daily[max(0, i - 260):i] if i is not None else []
            j = sessions.index(d)
            yield Day(sym, d, e, (date.fromisoformat(e) - date.fromisoformat(d)).days, spot[d], chain, prev, hist,
                      spot[sessions[j - 1]] if j else None)
        del o


# ------------------------------------------------------------------------------------------------------- helpers
def atm(day: Day, m: int) -> int:
    """ATM strike from the index bar that STARTS one minute before m (complete at m)."""
    step = STEP[day.sym]
    s = day.spot["c"][m - 1] if m >= 1 and day.spot["c"][m - 1] == day.spot["c"][m - 1] else day.spot["o"][m]
    return int(round(s / step) * step)


def spot_at(day: Day, m: int) -> float:
    """The index close of the bar that starts one minute before m (known at m)."""
    return float(day.spot["c"][m - 1]) if m >= 1 else float(day.spot["o"][0])


def by_premium(day: Day, typ: str, m: int, target: float, side_k: int | None = None):
    """The OTM strike of type `typ` whose previous-bar close is closest to `target` (Rs); None if none."""
    best, bd = None, float("inf")
    for (k, t), a in day.chain.items():
        if t != typ or m < 1:
            continue
        px = a["c"][m - 1]
        if not px == px or np.isnan(a["o"][m]):
            continue
        if side_k is not None and ((typ == "CE" and k < side_k) or (typ == "PE" and k > side_k)):
            continue
        if abs(px - target) < bd:
            best, bd = k, abs(px - target)
    return best


# -------------------------------------------------------------------------------------------------------- legs
@dataclass
class Leg:
    strike: int
    typ: str
    side: int                     # -1 short, +1 long
    ratio: int = 1
    stop: float | None = None     # per-leg stop as a fraction of entry (short: +x, long: -x); None = none
    trail_1to1: bool = False      # short leg: the stop level moves down point for point with the lowest close


@dataclass
class Plan:
    entry: int                    # minute index
    exit: int                     # minute index
    legs: list
    sizing: str = "sell"          # "sell" (margin), "buy" (premium), "defined" (max loss)
    comb_stop: float | None = None     # combined: close when net loss >= x * entry credit (sell) / debit (buy)
    comb_target: float | None = None   # combined: close when net profit >= x * entry credit / debit
    trail: tuple | None = None         # (activate, giveback): after profit >= activate x premium, close when it
                                       # falls back by giveback x premium from its best
    sl_to_cost: bool = False           # after the first short leg's stop, the other short legs' stops move to
                                       # their entry price
    spot_stop: float | None = None     # long directional: exit when the index moves against by x (fraction)
    spot_dir: int = 0                  # +1 bullish / -1 bearish (for spot_stop)
    prem_trail: float | None = None    # short premium: close when the legs' summed price >= (1 + x) x its lowest
                                       # close since entry (checked on closes, filled at the next open)
    spot_band: tuple | None = None     # (ref, x): close when |index close / ref - 1| >= x (a rolling straddle's
                                       # roll trigger)
    spot_levels: tuple | None = None   # (stop, target) index levels for a directional buy (spot_dir decides the
                                       # side): close when an index CLOSE is at / beyond either


def units(day: Day, plan: Plan, entry_px: list) -> int:
    sym, d = day.sym, date.fromisoformat(day.day)
    lot = lot_size(sym, d)
    s = spot_at(day, plan.entry)
    if plan.sizing == "buy":
        prem = sum(p * lg.ratio for p, lg in zip(entry_px, plan.legs) if lg.side > 0)
        lots = int(BUY_PREMIUM_RS // max(prem * lot, 1e-9))
    elif plan.sizing == "defined":
        credit = sum(-lg.side * p * lg.ratio for p, lg in zip(entry_px, plan.legs))
        widths = []
        for typ in ("CE", "PE"):
            sh = [lg.strike for lg in plan.legs if lg.typ == typ and lg.side < 0]
            lo = [lg.strike for lg in plan.legs if lg.typ == typ and lg.side > 0]
            if sh and lo:
                widths.append(abs(max(lo, key=lambda k: abs(k - sh[0])) - sh[0]))
        maxloss = max(widths or [0]) - credit
        lots = int(DEFINED_RISK_RS // max(maxloss * lot, 1e-9))
    else:
        shorts = sum(lg.ratio for lg in plan.legs if lg.side < 0)
        per_lot = max(1, shorts) * NAKED_MARGIN_PCT * s * lot
        lots = int(SELL_MARGIN_RS // per_lot)
    lots = max(1, lots)
    return min(lots * lot, (MAX_UNITS[sym] // lot) * lot)


def simulate(day: Day, plan: Plan):
    """-> trade dict or None (a missing entry bar). Fills as in the module docstring."""
    m0, m1 = plan.entry, min(plan.exit, NMIN - 1)
    if not plan.legs or m0 >= m1:
        return None
    arrs = []
    for lg in plan.legs:
        a = day.leg(lg.strike, lg.typ)
        if a is None or np.isnan(a["o"][m0]):
            return None
        arrs.append(a)
    ent = [float(a["o"][m0]) for a in arrs]
    fill_in = [p + lg.side * haircut(p) for p, lg in zip(ent, plan.legs)]      # sell lower / buy higher
    q = units(day, plan, ent)
    n = len(plan.legs)
    open_ = [True] * n
    out_px = [float("nan")] * n
    last = list(ent)
    stops = [None if lg.stop is None else (p * (1 + lg.stop) if lg.side < 0 else p * (1 - lg.stop))
             for p, lg in zip(ent, plan.legs)]
    prem = abs(sum(-lg.side * p * lg.ratio for p, lg in zip(ent, plan.legs)))   # credit (sell) or debit (buy)
    best = 0.0
    pending_close = False
    low_prem = None
    s_in = spot_at(day, m0)
    reason = "time"
    exit_m = m1
    for m in range(m0, m1 + 1):
        if not any(open_):
            break
        if m == m1 or pending_close:
            for i, a in enumerate(arrs):
                if open_[i]:
                    p = a["o"][m] if a["o"][m] == a["o"][m] else last[i]
                    out_px[i] = p + haircut(p) if plan.legs[i].side < 0 else p - haircut(p)
                    open_[i] = False
            exit_m = m
            break
        # per-leg stops, intrabar
        hit_short = False
        for i, (a, lg) in enumerate(zip(arrs, plan.legs)):
            if not open_[i] or stops[i] is None:
                continue
            o, h, l = a["o"][m], a["h"][m], a["l"][m]
            if not h == h:
                continue
            if lg.side < 0 and h >= stops[i]:
                px = max(stops[i], o if o == o else stops[i])
                out_px[i], open_[i] = px + haircut(px), False
                exit_m = m
                hit_short = True
                reason = "leg_stop"
            elif lg.side > 0 and l <= stops[i]:
                px = min(stops[i], o if o == o else stops[i])
                out_px[i], open_[i] = px - haircut(px), False
                exit_m = m
                reason = "leg_stop"
        if hit_short and plan.sl_to_cost:
            for i, lg in enumerate(plan.legs):
                if open_[i] and lg.side < 0:
                    stops[i] = ent[i]
        for i, a in enumerate(arrs):
            c = a["c"][m]
            if c == c:
                last[i] = float(c)
                lg = plan.legs[i]
                if open_[i] and lg.trail_1to1 and lg.side < 0 and stops[i] is not None:
                    stops[i] = min(stops[i], ent[i] * (1 + lg.stop) - (ent[i] - float(c)))
        if plan.prem_trail is not None:
            tot = sum(last[i] * plan.legs[i].ratio for i in range(n) if open_[i] and plan.legs[i].side < 0)
            if any(open_[i] and plan.legs[i].side < 0 for i in range(n)):
                low_prem = tot if low_prem is None else min(low_prem, tot)
                if tot >= (1 + plan.prem_trail) * low_prem and m > m0:
                    pending_close, reason = True, "prem_trail"
        sc = day.spot["c"][m]
        if plan.spot_band is not None and sc == sc and abs(sc / plan.spot_band[0] - 1) >= plan.spot_band[1]:
            pending_close, reason = True, "roll"
        if plan.spot_levels is not None and sc == sc and plan.spot_dir:
            st, tg = plan.spot_levels
            if plan.spot_dir * (sc - st) <= 0:
                pending_close, reason = True, "spot_stop"
            elif plan.spot_dir * (sc - tg) >= 0:
                pending_close, reason = True, "spot_target"
        # combined checks on the close -> fill at the next bar's open
        if plan.comb_stop is not None or plan.comb_target is not None or plan.trail is not None or \
                plan.spot_stop is not None:
            pnl = 0.0
            for i, lg in enumerate(plan.legs):
                px_now = last[i] if open_[i] else (out_px[i])
                pnl += lg.side * lg.ratio * (px_now - ent[i])
            if plan.comb_stop is not None and pnl <= -plan.comb_stop * prem:
                pending_close, reason = True, "comb_stop"
            if plan.comb_target is not None and pnl >= plan.comb_target * prem:
                pending_close, reason = True, "target"
            if plan.trail is not None:
                best = max(best, pnl)
                act, give = plan.trail
                if best >= act * prem and pnl <= best - give * prem:
                    pending_close, reason = True, "trail"
            if plan.spot_stop is not None and plan.spot_dir:
                sc = day.spot["c"][m]
                if sc == sc and plan.spot_dir * (sc / s_in - 1) <= -plan.spot_stop:
                    pending_close, reason = True, "spot_stop"
    for i in range(n):
        if open_[i]:                         # ran out of bars
            p = last[i]
            out_px[i] = p + haircut(p) if plan.legs[i].side < 0 else p - haircut(p)
    gross = cost = 0.0
    for i, lg in enumerate(plan.legs):
        u = q * lg.ratio
        if lg.side < 0:
            sell, buy = fill_in[i], out_px[i]
        else:
            buy, sell = fill_in[i], out_px[i]
        gross += (sell - buy) * u
        cost += costs.round_trip_cost(buy * u, sell * u, "option")
    return {"symbol": day.sym, "entry_date": day.day, "exit_date": day.day, "net": round(gross - cost, 2),
            "gross": round(gross, 2), "cost": round(cost, 2), "qty": q, "dte": day.dte, "reason": reason,
            "legs": [(lg.strike, lg.typ, lg.side) for lg in plan.legs], "exit_m": exit_m}


def pf(ts):
    w = sum(t["net"] for t in ts if t["net"] > 0)
    l = -sum(t["net"] for t in ts if t["net"] < 0)
    return float("inf") if l == 0 and w > 0 else (w / l if l else 0.0)


def mins(hhmm: str) -> int:
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m) - (9 * 60 + 15)
