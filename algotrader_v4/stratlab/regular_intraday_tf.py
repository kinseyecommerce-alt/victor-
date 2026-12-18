"""
stratlab/regular_intraday_tf.py - a THIRD set of "regular" strategies: the common public intraday indicator signals on
every timeframe (3, 5, 15, 30, 60 minutes), traded with NIFTY / BANKNIFTY ATM options over the FULL session on EVERY
trading day (owner's request 18 Dec 2026: "create more intraday strategies regular altered. All time frames full day
trading"). Real 1-minute option prices, stratlab/regular_opt_engine.py fills, costs and sizing. Research only:
nothing here trades, and no agent reads it.

PRE-REGISTERED (fixed in this file and committed before any result was computed; do not tune to results).

  bars     index bars of TF minutes built from the 1-minute index, aligned at 09:15 (bar k = minutes [k*TF, (k+1)*TF)),
           full bars only; the previous session's bars are prepended for indicator warm-up. A signal exists only on a
           COMPLETED bar and is acted on at the open of the next 1-minute bar (minute (k+1)*TF): no look-ahead.
  state    each signal gives a raw value per bar (+1 bullish, -1 bearish, 0 none); the state carries the last non-zero
           value; an EVENT is a bar of today where the state changes (after the indicator's warm-up bars).
  signals  EMA     sign(EMA 9 - EMA 21)                                                    (warm-up 21 bars)
           ST      Supertrend(10, 3) direction (stratlab/regular_options.supertrend)       (10)
           VWAP    +1 close > session TWAP and close > EMA 9; -1 both below; else 0         (9)
                   (the index has no volume: the session's running mean of (h+l+c)/3 stands in for VWAP)
           RSI     Wilder RSI(14): +1 when it crosses up through 30, -1 when it crosses down through 70   (15)
           MACD    sign(MACD(12, 26) - signal(9))                                          (35)
           BB      Bollinger(20, 2) on closes: +1 close > upper band, -1 close < lower band  (20)
           HA      Heikin-Ashi candle colour (+1 HA close > HA open, -1 below)              (2)
  timeframes  EMA 3/5/15/30, ST 3/5/15/30/60, VWAP 3/5/15/30/60, RSI 3/5/15/30, MACD 3/5/15, BB 3/5/15/30,
              HA 3/5/15/30/60 (a timeframe is left out where a session plus the previous one cannot warm it up)
  BUY      (stop-and-reverse with an index stop) at an event: buy the ATM CE (bullish) / PE (bearish) at the next
           minute's open, Rs 1 L of premium; out at the next event (the reverse trade opens at the same minute), or
           when an index 1-minute CLOSE is 1.0 x ATR(14 TF bars, simple mean of true ranges) against the entry index
           level (filled at the next open; flat until the next event), or 15:15. No entry after 14:45.
  SELL     (the premium-selling twin, 15 / 30 / 60 minutes only) at an event: SELL the ATM PE (bullish) / CE
           (bearish), Rs 5 L margin, 30 % leg stop; out at the next event / the stop / 15:15. No entry after 14:45.
  A day's trades of one variant are one row (regular_options._merge).

  variant ids (46 per index, 92 trials):
  BUY : EMA_3 EMA_5 EMA_15 EMA_30 ST_3 ST_5 ST_15 ST_30 ST_60 VWAP_3 VWAP_5 VWAP_15 VWAP_30 VWAP_60 RSI_3 RSI_5 RSI_15
        RSI_30 MACD_3 MACD_5 MACD_15 BB_3 BB_5 BB_15 BB_30 HA_3 HA_5 HA_15 HA_30 HA_60                         (30)
  SELL: SELL_EMA_15 SELL_EMA_30 SELL_ST_15 SELL_ST_30 SELL_ST_60 SELL_VWAP_15 SELL_VWAP_30 SELL_VWAP_60 SELL_RSI_15
        SELL_RSI_30 SELL_MACD_15 SELL_BB_15 SELL_BB_30 SELL_HA_15 SELL_HA_30 SELL_HA_60                        (16)

  judge   as stratlab/regular_options2 (lab protocol: DISCOVERY first 70 % of sessions, net > 0 in both halves,
          PF >= 1.15, >= 150 trade-days; FINAL last 30 % for screen passers only: net > 0, PF >= 1.05; PROVEN only with
          DSR >= 0.95 at N = N_LAB + 92, N_LAB = 176,056).
  add     screen + FINAL + daily-net correlation < 0.70 with BOTH straddle agents already trading
          (STRCOST_SL50-exp, STRRE1230-exp); an unavailable correlation fails the gate.

    cd algotrader_v4
    python -m stratlab.regular_intraday_tf <data dir> [--sym NIFTY|BANKNIFTY] [--out report.json]
"""
from __future__ import annotations

import json
import sys

import numpy as np

from . import regular_opt_engine as E
from . import regular_options as RO
from . import regular_options2 as R2

N_LAB = 176056
CORR_MAX = R2.CORR_MAX
M = E.mins
ENTRY_LAST = M("14:45")
EXIT_T = M("15:15")
ATR_N = 14
SELL_STOP = 0.30

TFS = {"EMA": (3, 5, 15, 30), "ST": (3, 5, 15, 30, 60), "VWAP": (3, 5, 15, 30, 60), "RSI": (3, 5, 15, 30),
       "MACD": (3, 5, 15), "BB": (3, 5, 15, 30), "HA": (3, 5, 15, 30, 60)}
WARM = {"EMA": 21, "ST": 10, "VWAP": 9, "RSI": 15, "MACD": 35, "BB": 20, "HA": 2}
VARIANTS = {}
for _s, _tfs in TFS.items():
    for _tf in _tfs:
        VARIANTS[f"{_s}_{_tf}"] = (_s, _tf, "buy")
for _s, _tfs in TFS.items():
    for _tf in _tfs:
        if _tf >= 15:
            VARIANTS[f"SELL_{_s}_{_tf}"] = (_s, _tf, "sell")
N_STUDY = 2 * len(VARIANTS)


# ------------------------------------------------------------------------------------------------- bars / signals
def tf_bars(spot: dict, tf: int):
    """Full TF-minute bars of one session -> (o, h, l, c) arrays; an empty bar repeats the previous close."""
    n = E.NMIN // tf
    o, h, l, c = (np.full(n, np.nan) for _ in range(4))
    last = np.nan
    for k in range(n):
        sl = slice(k * tf, (k + 1) * tf)
        cc = spot["c"][sl]
        ok = ~np.isnan(cc)
        if not ok.any():
            o[k] = h[k] = l[k] = c[k] = last
            continue
        oo = spot["o"][sl]
        o[k] = oo[~np.isnan(oo)][0] if (~np.isnan(oo)).any() else cc[ok][0]
        h[k], l[k], c[k] = np.nanmax(spot["h"][sl]), np.nanmin(spot["l"][sl]), cc[ok][-1]
        last = c[k]
    return o, h, l, c


def ema(x, n):
    out = np.full(len(x), np.nan)
    a = 2.0 / (n + 1)
    v = np.nan
    for i, xi in enumerate(x):
        if xi != xi:
            out[i] = v
            continue
        v = xi if v != v else a * xi + (1 - a) * v
        out[i] = v
    return out


def rsi(c, n=14):
    out = np.full(len(c), np.nan)
    if len(c) <= n:
        return out
    d = np.diff(c)
    up, dn = np.where(d > 0, d, 0.0), np.where(d < 0, -d, 0.0)
    au, ad = up[:n].mean(), dn[:n].mean()
    out[n] = 100.0 if ad == 0 else 100 - 100 / (1 + au / ad)
    for i in range(n + 1, len(c)):
        au = (au * (n - 1) + up[i - 1]) / n
        ad = (ad * (n - 1) + dn[i - 1]) / n
        out[i] = 100.0 if ad == 0 else 100 - 100 / (1 + au / ad)
    return out


def raw_signal(sig, o, h, l, c, today_from):
    """Raw +1 / -1 / 0 per bar over the concatenated (previous + today) bars."""
    n = len(c)
    r = np.zeros(n)
    if sig == "EMA":
        r = np.sign(ema(c, 9) - ema(c, 21))
    elif sig == "ST":
        d, _ = RO.supertrend(h, l, c, 10, 3.0)
        if d is not None:
            r = d.copy()
    elif sig == "VWAP":
        tp = (h + l + c) / 3
        tw = np.full(n, np.nan)
        cs = np.nancumsum(tp[today_from:])
        tw[today_from:] = cs / np.arange(1, n - today_from + 1)
        e9 = ema(c, 9)
        r = np.where((c > tw) & (c > e9), 1.0, np.where((c < tw) & (c < e9), -1.0, 0.0))
    elif sig == "RSI":
        x = rsi(c, 14)
        xp = np.roll(x, 1)
        xp[0] = np.nan
        r = np.where((xp < 30) & (x >= 30), 1.0, np.where((xp > 70) & (x <= 70), -1.0, 0.0))
    elif sig == "MACD":
        m = ema(c, 12) - ema(c, 26)
        r = np.sign(m - ema(m, 9))
    elif sig == "BB":
        r = np.zeros(n)
        for i in range(19, n):
            w = c[i - 19:i + 1]
            mu, sd = w.mean(), w.std()
            r[i] = 1.0 if c[i] > mu + 2 * sd else (-1.0 if c[i] < mu - 2 * sd else 0.0)
    elif sig == "HA":
        hc = (o + h + l + c) / 4
        ho = np.full(n, np.nan)
        ho[0] = (o[0] + c[0]) / 2
        for i in range(1, n):
            ho[i] = (ho[i - 1] + hc[i - 1]) / 2
        r = np.sign(hc - ho)
    return np.nan_to_num(r, nan=0.0)


def atr(h, l, c, n=ATR_N):
    pc = np.roll(c, 1)
    pc[0] = c[0]
    tr = np.maximum(h - l, np.maximum(abs(h - pc), abs(l - pc)))
    out = np.full(len(c), np.nan)
    for i in range(n - 1, len(c)):
        out[i] = np.nanmean(tr[i - n + 1:i + 1])
    return out


def events(day, sig, tf):
    """Today's events -> [(minute to act at, direction, ATR at the bar)] (completed bars only)."""
    t = tf_bars(day.spot, tf)
    if day.prev_spot is not None:
        p = tf_bars(day.prev_spot, tf)
        o, h, l, c = (np.concatenate([a, b]) for a, b in zip(p, t))
        off = len(p[0])
    else:
        (o, h, l, c), off = t, 0
    if np.isnan(c[off:]).all():
        return []
    r = raw_signal(sig, o, h, l, c, off)
    a = atr(h, l, c)
    st = np.zeros(len(c))
    for i in range(len(c)):
        st[i] = r[i] if r[i] != 0 else (st[i - 1] if i else 0.0)
    out = []
    for i in range(max(off, 1), len(c)):
        if i < WARM[sig] or c[i] != c[i]:
            continue
        if st[i] != 0 and st[i] != st[i - 1]:
            m = (i - off + 1) * tf
            if m < EXIT_T:
                out.append((m, int(st[i]), float(a[i])))
    return out


def trade_day(day, sig, tf, mode):
    ev = events(day, sig, tf)
    parts, flat_from = [], 0
    for j, (m, dr, at) in enumerate(ev):
        if m > ENTRY_LAST or m < flat_from:
            continue
        ex = ev[j + 1][0] if j + 1 < len(ev) else EXIT_T
        try:
            k = E.atm(day, m)                        # a missing index minute = no trade (as the other studies)
        except (ValueError, IndexError):
            continue
        if mode == "buy":
            s_in = E.spot_at(day, m)
            lv = (s_in - dr * at, s_in + dr * 1000 * at) if at == at and at > 0 else None
            plan = E.Plan(m, min(ex, EXIT_T), [E.Leg(k, "CE" if dr > 0 else "PE", 1)], sizing="buy",
                          spot_dir=dr if lv else 0, spot_levels=lv)
        else:
            plan = E.Plan(m, min(ex, EXIT_T), [E.Leg(k, "PE" if dr > 0 else "CE", -1, stop=SELL_STOP)])
        try:
            res = E.simulate(day, plan)
        except (KeyError, IndexError, ValueError, TypeError):
            res = None
        if res is None:
            continue
        parts.append(res)
        flat_from = res["exit_m"]
    return RO._merge(parts)


# ------------------------------------------------------------------------------------------------- run / judge
def run(data_dir: str, sym: str):
    sessions = []
    trades = {v: [] for v in VARIANTS}
    ref = {v: [] for v in R2.REF}
    for d in E.iter_days(data_dir, sym):
        sessions.append(d.day)
        for vid, (sig, tf, mode) in VARIANTS.items():
            r = trade_day(d, sig, tf, mode)
            if r is not None:
                r["variant"] = vid
                trades[vid].append(r)
        if d.dte == 0:
            for vid, fn in R2.REF.items():
                try:
                    r = fn(d)
                except (KeyError, IndexError, ValueError, TypeError):
                    r = None
                if r is not None:
                    ref[vid].append(r)
    return sessions, trades, ref


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    out, syms = None, ["NIFTY", "BANKNIFTY"]
    if "--out" in argv:
        i = argv.index("--out")
        out = argv[i + 1]
        del argv[i:i + 2]
    if "--sym" in argv:
        i = argv.index("--sym")
        syms = [argv[i + 1]]
        del argv[i:i + 2]
    RO.N_LAB, RO.N_STUDY = N_LAB, N_STUDY           # the shared judge reads these
    rep = {"n_trials": N_LAB + N_STUDY, "symbols": {}}
    keep = {}
    for sym in syms:
        sessions, trades, ref = run(argv[0], sym)
        srs = []
        for vid in VARIANTS:
            _xs, mu, sd = RO._daily_sr(trades[vid], sessions)
            srs.append(mu / sd if sd else 0.0)
        m = sum(srs) / len(srs)
        var_sr = max(sum((x - m) ** 2 for x in srs) / (len(srs) - 1), 1e-6)
        res = []
        for v in VARIANTS:
            r = RO.judge(v, trades[v], sessions, var_sr)
            r["corr"] = {k: R2.corr(trades[v], ref[k], sessions) for k in R2.REF}
            cs = list(r["corr"].values())
            r["same_bet"] = any(c is None for c in cs) or max(cs) >= CORR_MAX
            r["add"] = bool(r["screen"] and r["final_ok"] and not r["same_bet"])
            r["subtrades"] = sum(t.get("n_sub", 1) for t in trades[v])
            res.append(r)
        rep["symbols"][sym] = {"sessions": len(sessions), "first": sessions[0], "last": sessions[-1],
                               "var_sr": var_sr, "results": res,
                               "add": [r["id"] for r in res if r["add"]],
                               "proven": [r["id"] for r in res if r["proven"]],
                               "losers": [r["id"] for r in res if r["net"] <= 0]}
        keep[sym] = {r["id"]: trades[r["id"]] for r in res if r["screen"]}
    print(json.dumps(rep, indent=1, default=str))
    if out:
        with open(out, "w") as f:
            json.dump({"report": rep, "trades": keep}, f, default=str)
    return 0


if __name__ == "__main__":
    sys.exit(main())
