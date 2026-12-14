"""
stratlab/regular_swing.py - NAMED swing / positional strategies popular with Indian retail traders and in public
GitHub repositories (surveys 13-14 Dec 2026; rules only, no published result used), for the swing and futures
agents, each FIXED and MARKET-ADAPTIVE. Research only: nothing here trades.

Data: daily OHLCV of the forward lab's 97 NIFTY-100 symbols and NIFTY 50 (Yahoo chart JSON, split-adjusted, not
committed). SURVIVORSHIP: these are TODAY's members, so a long rule looks better than it was. To remove most of that,
every trade is JUDGED ON EXCESS P&L = its net minus the same notional in the equal-weight average of all 97 stocks
over the same open-to-open holding (the bias is shared by the benchmark); raw net is reported too.

PRE-REGISTERED (fixed before any result was computed; do not tune to results). Signals on the close of day t, entry
at the open of t+1 (BTST: at the close of t), exit at the next open after an exit signal (or as stated). Fills
+/- 0.05 %. Long = CNC delivery Rs 1 lakh per position (whole shares), costs equity_cnc; no cap on concurrent
positions; one open position per rule and stock. Every rule needs 260 earlier sessions.

  DARVAS      20-session high/low range <= 15 % of the low and close > the previous 20 sessions' high on volume
              >= 1.5 x its 20-session mean; exit close < lowest low of the previous 10 sessions, or 60 sessions
  SMA44       SMA44 rising (above its value 5 sessions ago), low within 1 % of SMA44, close > open and > SMA44;
              stop = the signal day's low (intraday, filled at min(open, stop)), target 2 x (entry - stop), 20 sessions
  NIFTYSHOP   each day buy the ONE stock with the lowest close / SMA20 (< 1), no repeat while held, at most 20
              open; exit at +6.28 % (a high that touches it fills at max(open, target)), or 250 sessions
  V20         a run of green sessions (close > open) from open O to close C with C / O - 1 >= 20 %, close > SMA200:
              buy when a later low touches O (fill min(open, O)), sell when a high touches C (max(open, C)), 250 sessions
  TURTLE20    close > previous 20-session high; exit close < previous 10-session low or close < entry - 2 x ATR(20)
  TURTLE55    close > previous 55-session high; exit close < previous 20-session low or the 2 ATR stop
  GUPPY       first day all of EMA 3/5/8/10/12/15 > all of EMA 30/35/40/45/50/60; exit when that is no longer true
  UTBOT       UT Bot (ATR(10), key 1): close crosses above the ATR trailing stop -> long; exit on the cross below
  BTST        close >= open, close >= high - 0.1 x (high - low), close / previous close - 1 >= 2 %, volume >= 1.5 x
              its 20-session mean: buy at the close, sell at the next open
  HIGH52      close >= the 252-session high on volume >= 2 x its 20-session mean; exit after 20 sessions
  RSI2        Wilder RSI(2) < 5 and close > SMA200; exit close > SMA5 or 10 sessions
  MOMROT      first session of each month: buy the 10 stocks with the best 12-1 month return (close 21 sessions ago
              / close 252 sessions ago), sell all at the next month's first open
  NIFTYABS    NIFTY 50 as an index future (1 lot, futures costs, judged on raw net = no stock benchmark): first
              session of each month long when the 252-session return > 0 and close > SMA200, else flat; month hold

  each rule X also as X_MKT (market-adaptive): new entries only when NIFTY 50's previous close > its SMA200
  (exits unchanged).  => 26 variants.

judge: stratlab/regular_options.judge (DISCOVERY 70 % / both halves / PF 1.15 / 150 trades, one FINAL look) on the
excess P&L, DSR at N = N_LAB + every variant of the regular studies (options 104, adaptive 213, adaptive2 528, this 26).

    cd algotrader_v4
    python -m stratlab.regular_swing <yahoo json dir> [--out report.json]
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timedelta, timezone

import numpy as np

import costs
from . import regular_options as R
from . import regular_opt_engine as E

SLIP = 0.0005
POS_RS = 100000.0
WARM = 260
RULES = ("DARVAS", "SMA44", "NIFTYSHOP", "V20", "TURTLE20", "TURTLE55", "GUPPY", "UTBOT", "BTST", "HIGH52",
         "RSI2", "MOMROT", "NIFTYABS")
N_PREV = 104 + 213 + 528


def load(path_dir: str):
    ist = timezone(timedelta(hours=5, minutes=30))
    out = {}
    for f in sorted(os.listdir(path_dir)):
        if not f.endswith(".json"):
            continue
        r = json.load(open(os.path.join(path_dir, f)))["chart"]["result"][0]
        q = r["indicators"]["quote"][0]
        rows = {}
        for i, t in enumerate(r["timestamp"]):
            o, h, l, c, v = (q[k][i] for k in ("open", "high", "low", "close", "volume"))
            if None in (o, h, l, c) or o <= 0:
                continue
            rows[datetime.fromtimestamp(t, ist).date().isoformat()] = (o, h, l, c, v or 0)
        out[f[:-5]] = rows
    idx = out.pop("NSEI")
    days = sorted(idx)
    syms = sorted(out)
    A = {k: np.full((len(syms), len(days)), np.nan) for k in "ohlcv"}
    di = {d: j for j, d in enumerate(days)}
    for i, s in enumerate(syms):
        for d, row in out[s].items():
            j = di.get(d)
            if j is not None:
                for k, x in zip("ohlcv", row):
                    A[k][i, j] = x
    N = {k: np.array([idx[d][n] for d in days]) for n, k in enumerate("ohlcv")}
    return days, syms, A, N


def sma(x, n):
    out = np.full_like(x, np.nan)
    if x.shape[-1] < n:
        return out
    c = np.nancumsum(np.nan_to_num(x), axis=-1)
    out[..., n - 1:] = (c[..., n - 1:] - np.concatenate([np.zeros(x.shape[:-1] + (1,)), c[..., :-n]], axis=-1)) / n
    return out


def ema(x, n):
    a = 2 / (n + 1)
    out = np.full_like(x, np.nan)
    prev = None
    for j in range(x.shape[-1]):
        v = x[..., j]
        prev = v if prev is None else np.where(np.isnan(prev), v, np.where(np.isnan(v), prev, a * v + (1 - a) * prev))
        out[..., j] = prev
    return out


def rolling(x, n, fn):
    out = np.full_like(x, np.nan)
    for j in range(n - 1, x.shape[-1]):
        out[..., j] = fn(x[..., j - n + 1:j + 1], axis=-1)
    return out


def atr(h, l, c, n):
    pc = np.concatenate([np.full(c.shape[:-1] + (1,), np.nan), c[..., :-1]], axis=-1)
    tr = np.nanmax(np.stack([h - l, np.abs(h - pc), np.abs(l - pc)]), axis=0)
    out = np.full_like(c, np.nan)
    for j in range(c.shape[-1]):
        if j == n:
            out[..., j] = np.nanmean(tr[..., 1:n + 1], axis=-1)
        elif j > n:
            out[..., j] = (out[..., j - 1] * (n - 1) + tr[..., j]) / n
    return out


def rsi2(c):
    d = np.diff(c, axis=-1, prepend=np.nan)
    up, dn = np.clip(np.nan_to_num(d), 0, None), np.clip(-np.nan_to_num(d), 0, None)
    au, ad = np.full_like(c, np.nan), np.full_like(c, np.nan)
    for j in range(2, c.shape[-1]):
        if j == 2:
            au[..., j], ad[..., j] = up[..., 1:3].mean(-1), dn[..., 1:3].mean(-1)
        else:
            au[..., j] = (au[..., j - 1] + up[..., j]) / 2
            ad[..., j] = (ad[..., j - 1] + dn[..., j]) / 2
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(ad == 0, 100.0, 100 - 100 / (1 + au / ad))


def shift(x, k=1):
    out = np.full_like(x, np.nan)
    out[..., k:] = x[..., :-k]
    return out


class Book:
    def __init__(self, days, syms, A, kind="equity_cnc", rs=POS_RS):
        self.days, self.syms, self.A, self.kind, self.rs = days, syms, A, kind, rs
        self.trades = []

    def close(self, i, j0, p0, j1, p1, side=1, qty=None):
        e = p0 * (1 + side * SLIP)
        x = p1 * (1 - side * SLIP)
        q = qty or int(self.rs // e)
        if q <= 0:
            return
        gross = side * (x - e) * q
        buy, sell = (e, x) if side == 1 else (x, e)
        cost = costs.round_trip_cost(buy * q, sell * q, self.kind)
        self.trades.append({"symbol": self.syms[i] if i is not None else "NIFTY", "entry_date": self.days[j0],
                            "exit_date": self.days[j1], "j0": j0, "j1": j1, "entry": round(e, 2),
                            "exit": round(x, 2), "qty": q, "net": round(gross - cost, 2), "gross": round(gross, 2),
                            "cost": round(cost, 2)})


def run_rule(rule, days, syms, A, N, mkt):
    o, h, l, c, v = (A[k] for k in "ohlcv")
    T = len(days)
    S = len(syms)
    ok_mkt = np.ones(T, bool)
    if mkt:
        ns = sma(N["c"], 200)
        ok_mkt[1:] = (N["c"] > ns)[:-1]          # previous close above its SMA200 (known before the entry open)
    bk = Book(days, syms, A)
    v20m = sma(v, 20)

    def walk(sig, exit_fn, max_hold, stop=None, target=None):
        """sig[i, j]: signal on close j -> entry at open j+1. exit_fn(i, j0, j) -> True on close j => exit at j+1 open.
        stop / target(i, j_signal, entry) -> price levels checked intraday from the entry day."""
        for i in range(S):
            j = WARM
            while j < T - 1:
                if not sig[i, j] or not ok_mkt[j + 1] or np.isnan(o[i, j + 1]):
                    j += 1
                    continue
                j0 = j + 1
                p0 = o[i, j0]
                st = stop(i, j, p0) if stop else None
                tg = target(i, j, p0, st) if target else None
                done = False
                for k in range(j0, min(T, j0 + max_hold + 1)):
                    if np.isnan(o[i, k]):
                        continue
                    if st is not None and l[i, k] <= st:
                        bk.close(i, j0, p0, k, min(o[i, k], st) if k > j0 else st)
                        done = True
                        break
                    if tg is not None and h[i, k] >= tg:
                        bk.close(i, j0, p0, k, max(o[i, k], tg) if k > j0 else tg)
                        done = True
                        break
                    if k - j0 >= max_hold or (exit_fn and exit_fn(i, j0, k)):
                        if k + 1 < T and not np.isnan(o[i, k + 1]):
                            bk.close(i, j0, p0, k + 1, o[i, k + 1])
                            k += 1
                        done = True
                        break
                j = (k if done else T)
        return bk.trades

    with np.errstate(invalid="ignore"):
        if rule == "DARVAS":
            hh20, ll20 = shift(rolling(h, 20, np.nanmax)), shift(rolling(l, 20, np.nanmin))
            ll10 = shift(rolling(l, 10, np.nanmin))
            sig = ((hh20 - ll20) / ll20 <= 0.15) & (c > hh20) & (v >= 1.5 * shift(v20m))
            return walk(sig, lambda i, j0, k: c[i, k] < ll10[i, k], 60)
        if rule == "SMA44":
            s44 = sma(c, 44)
            sig = (s44 > shift(s44, 5)) & (np.abs(l / s44 - 1) <= 0.01) & (c > o) & (c > s44)
            return walk(sig, None, 20, stop=lambda i, j, p0: l[i, j],
                        target=lambda i, j, p0, st: p0 + 2 * (p0 - st) if p0 > st else None)
        if rule in ("TURTLE20", "TURTLE55"):
            n_in, n_out = (20, 10) if rule == "TURTLE20" else (55, 20)
            hh, llo = shift(rolling(h, n_in, np.nanmax)), shift(rolling(l, n_out, np.nanmin))
            a20 = atr(h, l, c, 20)
            sig = c > hh
            ent = {}

            def ex(i, j0, k):
                return c[i, k] < llo[i, k] or c[i, k] < o[i, j0] - 2 * a20[i, j0 - 1]
            return walk(sig, ex, 10 ** 6)
        if rule == "GUPPY":
            sh = np.stack([ema(c, n) for n in (3, 5, 8, 10, 12, 15)])
            lo_ = np.stack([ema(c, n) for n in (30, 35, 40, 45, 50, 60)])
            st = np.nanmin(sh, axis=0) > np.nanmax(lo_, axis=0)
            sig = st & ~shift(st.astype(float)).astype(bool)
            return walk(sig, lambda i, j0, k: not st[i, k], 10 ** 6)
        if rule == "UTBOT":
            a10 = atr(h, l, c, 10)
            ts = np.full_like(c, np.nan)
            for j in range(1, T):
                pc, cc, pt = c[:, j - 1], c[:, j], ts[:, j - 1]
                nl = a10[:, j]
                a = np.where(np.isnan(pt), cc - nl, pt)
                ts[:, j] = np.where((cc > a) & (pc > a), np.maximum(a, cc - nl),
                                    np.where((cc < a) & (pc < a), np.minimum(a, cc + nl),
                                             np.where(cc > a, cc - nl, cc + nl)))
            above = c > ts
            sig = above & ~shift(above.astype(float)).astype(bool)
            return walk(sig, lambda i, j0, k: not above[i, k], 10 ** 6)
        if rule == "HIGH52":
            hh = rolling(c, 252, np.nanmax)
            sig = (c >= hh) & (v >= 2 * shift(v20m))
            return walk(sig, None, 20)
        if rule == "RSI2":
            r2, s200, s5 = rsi2(c), sma(c, 200), sma(c, 5)
            sig = (r2 < 5) & (c > s200)
            return walk(sig, lambda i, j0, k: c[i, k] > s5[i, k], 10)
        if rule == "BTST":
            sig = (c >= o) & (c >= h - 0.1 * (h - l)) & (c / shift(c) - 1 >= 0.02) & (v >= 1.5 * shift(v20m))
            for i in range(S):
                for j in range(WARM, T - 1):
                    if sig[i, j] and ok_mkt[j] and not np.isnan(o[i, j + 1]):
                        bk.close(i, j, c[i, j], j + 1, o[i, j + 1])
            return bk.trades
        if rule == "V20":
            s200 = sma(c, 200)
            for i in range(S):
                j = WARM
                while j < T - 1:
                    if not (c[i, j] > o[i, j]):
                        j += 1
                        continue
                    k = j
                    while k + 1 < T and c[i, k + 1] > o[i, k + 1]:
                        k += 1
                    O, C = o[i, j], c[i, k]
                    if not (C / O - 1 >= 0.20 and c[i, k] > s200[i, k]):
                        j = k + 1
                        continue
                    ent = None
                    for m in range(k + 1, min(T, k + 251)):
                        if np.isnan(o[i, m]):
                            continue
                        if ent is None:
                            if l[i, m] <= O and ok_mkt[m]:
                                ent = (m, min(o[i, m], O))
                                if h[i, m] >= C:
                                    break
                            continue
                        if h[i, m] >= C or m - ent[0] >= 250:
                            bk.close(i, ent[0], ent[1], m, max(o[i, m], C) if h[i, m] >= C else o[i, m])
                            break
                    j = (m + 1) if ent else k + 1
            return bk.trades
        if rule == "NIFTYSHOP":
            s20 = sma(c, 20)
            ratio = c / s20
            open_ = {}
            for j in range(WARM, T - 1):
                for i in list(open_):
                    j0, p0 = open_[i]
                    tg = p0 * 1.0628
                    if j > j0 and not np.isnan(h[i, j]) and h[i, j] >= tg:
                        bk.close(i, j0, p0, j, max(o[i, j], tg))
                        del open_[i]
                    elif j - j0 >= 250 and not np.isnan(o[i, j]):
                        bk.close(i, j0, p0, j, o[i, j])
                        del open_[i]
                if len(open_) >= 20 or not ok_mkt[j + 1]:
                    continue
                r = np.where(np.isnan(ratio[:, j]) | np.isnan(o[:, j + 1]), np.inf, ratio[:, j])
                for i in list(open_):
                    r[i] = np.inf
                i = int(np.argmin(r))
                if r[i] < 1:
                    open_[i] = (j + 1, o[i, j + 1])
            return bk.trades
        if rule == "MOMROT":
            firsts = [j for j in range(WARM, T) if days[j][:7] != days[j - 1][:7]]
            for a, b in zip(firsts, firsts[1:]):
                if not ok_mkt[a]:
                    continue
                mom = c[:, a - 22] / c[:, a - 253] - 1
                mom = np.where(np.isnan(mom) | np.isnan(o[:, a]) | np.isnan(o[:, b]), -np.inf, mom)
                for i in np.argsort(-mom)[:10]:
                    if mom[i] > -np.inf:
                        bk.close(int(i), a, o[i, a], b, o[i, b])
            return bk.trades
        if rule == "NIFTYABS":
            nb = Book(days, syms, A, kind="future")
            nc, no = N["c"], N["o"]
            ns = sma(nc, 200)
            firsts = [j for j in range(WARM, T) if days[j][:7] != days[j - 1][:7]]
            from datetime import date
            for a, b in zip(firsts, firsts[1:]):
                if not ok_mkt[a]:
                    continue
                if nc[a - 1] / nc[a - 253] - 1 > 0 and nc[a - 1] > ns[a - 1]:
                    nb.close(None, a, no[a], b, no[b], qty=E.lot_size("NIFTY", date.fromisoformat(days[a])))
            return nb.trades
    raise ValueError(rule)


def excess(trades, A, rule):
    if rule == "NIFTYABS":
        return trades
    o = A["o"]
    for t in trades:
        j0, j1 = t["j0"], t["j1"]
        r = o[:, j1] / o[:, j0] - 1
        bench = float(np.nanmean(r)) if np.isfinite(r).any() else 0.0
        if rule == "BTST":
            r = o[:, j1] / A["c"][:, j0] - 1
            bench = float(np.nanmean(r))
        t["net_raw"] = t["net"]
        t["bench"] = round(bench * t["entry"] * t["qty"], 2)
        t["net"] = round(t["net_raw"] - t["bench"], 2)
    return trades


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    out_path = None
    if "--out" in argv:
        i = argv.index("--out")
        out_path = argv[i + 1]
        del argv[i:i + 2]
    days, syms, A, N = load(argv[0])
    R.N_STUDY = N_PREV + 2 * len(RULES)
    sessions = days[WARM:]
    ad = {}
    for rule in RULES:
        for mkt in (False, True):
            vid = rule + ("_MKT" if mkt else "")
            ad[vid] = excess(run_rule(rule, days, syms, A, N, mkt), A, rule)
            print(vid, len(ad[vid]), file=sys.stderr, flush=True)
    srs = []
    for vid, ts in ad.items():
        xs, mu, sd = R._daily_sr(ts, sessions)
        srs.append(mu / sd if sd else 0.0)
    m = sum(srs) / len(srs)
    var_sr = max(sum((x - m) ** 2 for x in srs) / (len(srs) - 1), 1e-6)
    res = []
    for vid, ts in ad.items():
        r = R.judge(vid, ts, sessions, var_sr)
        r["net_raw"] = round(sum(t.get("net_raw", t["net"]) for t in ts), 2)
        res.append(r)
    rep = {"n_trials": R.N_LAB + R.N_STUDY, "sessions": len(sessions), "first": sessions[0], "last": sessions[-1],
           "symbols": len(syms), "results": res, "proven": [r["id"] for r in res if r["proven"]]}
    print(json.dumps(rep, indent=1, default=str))
    if out_path:
        with open(out_path, "w") as f:
            json.dump({"report": rep, "trades": ad}, f, default=str)
    return 0


if __name__ == "__main__":
    sys.exit(main())
