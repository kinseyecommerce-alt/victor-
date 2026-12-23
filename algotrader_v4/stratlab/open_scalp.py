"""
stratlab/open_scalp.py - OPENING-MINUTES SCALPING study (owner's request 23 Dec 2026: "Yes build the opening-minutes
scalping test"). Research only: nothing here trades, and no agent reads it.

It runs ONCE on the production server, because the 1-minute stock bars live only there (builder_minute's store, 2016 ->,
NIFTY 100 + the added NIFTY 200 names). It only READS that store. platform_scheduler starts it (open_scalp_job.py) after
market hours when OPEN_SCALP_STUDY_ENABLED is true and no result of this VERSION exists.

WHAT IS NEW: the builder already draws gap fades / follows at 09:15 with exits after 5 / 10 / 15 / 25 minutes (triggers
>= 1 / 2 / 3 %), gap and first-five-minutes rules from 09:20, and auc_fade trades |gap| > 3 % out at 09:20. Not tested
anywhere: exits after 1-3 minutes, upper gap limits with those exits, half-fill targets, and rules decided on the first
ONE-minute candle (entry 09:16).

PRE-REGISTERED (fixed in this file and committed before any result was computed; do not tune to results).
DATA    sessions <= LAST_DAY (22 Dec 2026). A session of a symbol counts with >= 200 one-minute bars and a 09:15 bar; the
        previous session must be the calendar's previous one (calendar = NIFTY 50's sessions with >= 200 bars).
        gap g = 09:15 open (the auction print) / the previous session's last close - 1; |g| > 20 % excluded.
FILLS   a rule decided on completed bars enters at the OPEN of the next bar; auction rules enter at the 09:15 open.
        Time exits at the open of the exit minute's bar (missing: the first later bar of the session). +-5 bps a side
        (production's paper slippage). MIS, Rs 5 lakh a trade (builder c10 size), costs equity_mis. At most 10 trades a
        day and variant, largest signal first (ties by symbol). FADE = against the move, GO = with it.
A. ENTRY AT THE 09:15 AUCTION
  AF2_M1 / AF2_M2 / AF2_M3   fade 2 % <= |g| <= 8 %, out after 1 / 2 / 3 minutes
  AF3_M10 / AF3_M15          fade 3 % <= |g| <= 8 %, out after 10 / 15 minutes (auc_fade: 5)
  AF2_OPP                    fade 2 % <= |g| <= 8 % only when NIFTY 50's own gap has the opposite sign, out after 5
  AF2_HALF                   fade 2 % <= |g| <= 8 % with a target at half the gap (filled when a bar trades through
                             it), else out after 15 minutes; no stop
B. ENTRY 09:16, decided on the 09:15 candle (r1 = its close / open - 1)
  REJ1_M5 / REJ1_M15         2 % <= |g| <= 8 % and r1 against the gap: fade the gap, out after 5 / 15 minutes
  CONT1_M5 / CONT1_M15       1 % <= |g| <= 8 % and r1 >= 0.5 % in the gap's direction: go with it, 5 / 15 minutes
  SPK1F_M5 / SPK1F_M15       |r1| >= 1 %: fade the candle, 5 / 15 minutes
  SPK1G_M5 / SPK1G_M15       |r1| >= 1 %: go with the candle, 5 / 15 minutes
C. ENTRY 09:20, decided on 09:15-09:19 (r5 = 09:19 close / 09:15 open - 1; V5 = its volume; vwap5 on typical prices)
  VOL5G_M10 / VOL5F_M10      V5 >= 3 x the mean V5 of the symbol's previous 20 sessions and |r5| >= 1 %: go / fade, 10 min
  VWAP5_M10                  |09:19 close / vwap5 - 1| >= 0.75 %: fade back to it, 10 minutes
  => N_STUDY = 18.
Ranking signal: |g| (A, REJ1, CONT1), |r1| (SPK1), |r5| (VOL5), |deviation| (VWAP5).

JUDGE   regular_options.judge: DISCOVERY = the first 70 % of the calendar, net > 0 in both halves, PF >= 1.15, >= 150
        trades; one FINAL look (last 30 %) for screen passers only.
ADD     screen AND FINAL net > 0 with PF >= 1.10 AND half the years positive AND, learned from OVR2 (REGULAR_BATCH6.md), in
        the FINAL window: net > 0 at 10 bps a side, net > 0 without its 5 best days, and for the auction rules net > 0
        when entered LATE (at the midpoint of the 09:15 candle's open and close: the live agent sees the auction print
        only seconds after it). Daily-net correlation with auc_fade's rule (|g| > 3 %, out 09:20, same size) >= 0.70 =
        "same bet": reported, not an add.
PROVEN  additionally DSR >= 0.95 at N = 327,023 (regular_batch6's N) + 18.
KNOWN LIMITS: today's NIFTY 200 members (survivorship); the builder and the auction studies already looked at 09:15 gap
fades over the same years, so FINAL is not a clean window for family A.

    cd algotrader_v4
    python -m stratlab.open_scalp --store <builder_data>/minute --out result.json
"""
from __future__ import annotations

import argparse
import json
import os
import sys

import numpy as np

import costs

VERSION = "open_scalp/v1"
LAST_DAY = 20261222
N_LAB = 327023
OPEN_T = 555
MIN_BARS = 200
MAX_GAP = 0.20
TRADE_RS = 500_000.0
PER_DAY = 10
SLIP, SLIP_STRESS = 0.0005, 0.0010
FINAL_PF, CORR_MAX = 1.10, 0.70
EPS = 1e-12

# id: (rule, entry minute after 09:15, minutes held)
VARIANTS = {"AF2_M1": ("AF2", 0, 1), "AF2_M2": ("AF2", 0, 2), "AF2_M3": ("AF2", 0, 3),
            "AF3_M10": ("AF3", 0, 10), "AF3_M15": ("AF3", 0, 15), "AF2_OPP": ("OPP", 0, 5), "AF2_HALF": ("HALF", 0, 15),
            "REJ1_M5": ("REJ1", 1, 5), "REJ1_M15": ("REJ1", 1, 15), "CONT1_M5": ("CONT1", 1, 5),
            "CONT1_M15": ("CONT1", 1, 15), "SPK1F_M5": ("SPK1F", 1, 5), "SPK1F_M15": ("SPK1F", 1, 15),
            "SPK1G_M5": ("SPK1G", 1, 5), "SPK1G_M15": ("SPK1G", 1, 15), "VOL5G_M10": ("VOL5G", 5, 10),
            "VOL5F_M10": ("VOL5F", 5, 10), "VWAP5_M10": ("VWAP5", 5, 10)}
N_STUDY = len(VARIANTS)
REF = "AUC_REF"                                        # auc_fade's rule: a reference, not a trial
RULES = {**VARIANTS, REF: ("AUC", 0, 5)}
WIN = 60                                               # minutes kept per session (exits fall back to later bars)


def sessions_of(z):
    """Minute arrays (forward_lab_store raw) -> dict of per-session arrays: days, prev-close candidate, o/h/l/c/v (D x WIN)."""
    d, t = np.asarray(z["date"]), np.asarray(z["t"]).astype(int)
    if not len(d):
        return None
    days, start, n = np.unique(d, return_index=True, return_counts=True)
    row = np.repeat(np.arange(len(days)), n)
    m = t - OPEN_T
    ok = (m >= 0) & (m < WIN)
    out = {"days": days.astype(int), "n": n, "last": np.asarray(z["c"], float)[start + n - 1]}
    for k in "ohlcv":
        a = np.full((len(days), WIN), np.nan)
        a[row[ok], m[ok]] = np.asarray(z[k], float)[ok]
        out[k] = a
    keep = n >= MIN_BARS
    return {k: v[keep] for k, v in out.items()}


def first_open(o, col):
    """The open of the first existing bar at or after column `col` (NaN when none within the kept window)."""
    w = o[:, col:]
    fin = np.isfinite(w)
    j = fin.argmax(axis=1)
    return np.where(fin.any(axis=1), w[np.arange(len(w)), j], np.nan)


def symbol_trades(s, prev_day, idx_gap):
    """{variant: (day, signal, side, entry, exit, late entry)} arrays of one symbol. prev_day: day -> the calendar's
    previous session; idx_gap: day -> NIFTY 50's gap."""
    days, o, h, l, c, v = (s[k] for k in ("days", "o", "h", "l", "c", "v"))
    D = len(days)
    pc = np.full(D, np.nan)
    good = np.array([prev_day.get(int(b)) == int(a) for a, b in zip(days[:-1], days[1:])], bool)
    pc[1:][good] = s["last"][:-1][good]
    gN = np.array([idx_gap.get(int(d), np.nan) for d in days])
    with np.errstate(invalid="ignore", divide="ignore"):
        g = o[:, 0] / pc - 1
        g[np.abs(g) > MAX_GAP] = np.nan
        r1 = c[:, 0] / o[:, 0] - 1
        r5 = c[:, 4] / o[:, 0] - 1
        v5 = np.nansum(v[:, :5], axis=1)
        full5 = np.isfinite(c[:, :5]).all(axis=1)
        v5 = np.where(full5, v5, np.nan)
        cs = np.concatenate([[0.0], np.cumsum(np.nan_to_num(v5))])
        cn = np.concatenate([[0], np.cumsum(np.isfinite(v5))])
        base = np.full(D, np.nan)
        if D > 20:
            i = np.arange(20, D)
            k = cn[i] - cn[i - 20]
            base[i] = np.where(k >= 15, (cs[i] - cs[i - 20]) / np.maximum(k, 1), np.nan)
        vw = np.nansum((h + l + c)[:, :5] / 3 * v[:, :5], axis=1) / v5
        dev = c[:, 4] / vw - 1
        ag, sg = np.abs(g), np.sign(g)
        has = np.isfinite(pc) & np.isfinite(o[:, 0])     # every rule needs a valid previous session
        has &= np.isfinite(g)
        band = lambda lo, hi: (ag >= lo - EPS) & (ag <= hi + EPS)
        sig = {"AF2": (band(.02, .08), -sg, ag), "AF3": (band(.03, .08), -sg, ag),
               "AUC": ((ag > .03) & (ag <= MAX_GAP), -sg, ag),
               "OPP": (band(.02, .08) & (sg * np.sign(gN) < 0), -sg, ag), "HALF": (band(.02, .08), -sg, ag),
               "REJ1": (band(.02, .08) & (r1 * sg < 0), -sg, ag), "CONT1": (band(.01, .08) & (r1 * sg >= .005), sg, ag),
               "SPK1F": (np.abs(r1) >= .01, -np.sign(r1), np.abs(r1)), "SPK1G": (np.abs(r1) >= .01, np.sign(r1), np.abs(r1)),
               "VOL5G": ((v5 >= 3 * base) & (np.abs(r5) >= .01), np.sign(r5), np.abs(r5)),
               "VOL5F": ((v5 >= 3 * base) & (np.abs(r5) >= .01), -np.sign(r5), np.abs(r5)),
               "VWAP5": (np.abs(dev) >= .0075, -np.sign(dev), np.abs(dev))}
    out = {}
    for vid, (rule, en, hold) in RULES.items():
        ok, side, key = sig[rule]
        p0, p1 = o[:, en], first_open(o, en + hold)
        if rule == "HALF":
            tgt = (o[:, 0] + pc) / 2
            w = slice(0, hold)
            with np.errstate(invalid="ignore"):
                hit = np.where(side > 0, (h[:, w] >= tgt[:, None]).any(axis=1), (l[:, w] <= tgt[:, None]).any(axis=1))
            p1 = np.where(hit, tgt, p1)
        late = (o[:, 0] + c[:, 0]) / 2 if en == 0 else p0
        i = np.flatnonzero(ok & has & np.isfinite(p0) & np.isfinite(p1) & np.isfinite(late) & (side != 0))
        out[vid] = (days[i], key[i], side[i].astype(int), p0[i], p1[i], late[i])
    return out


def book(sym, day, side, p0, p1, slip):
    e, x = p0 * (1 + side * slip), p1 * (1 - side * slip)
    q = int(TRADE_RS // e)
    if q <= 0:
        return None
    buy, sell = (e, x) if side > 0 else (x, e)
    cost = costs.round_trip_cost(buy * q, sell * q, "equity_mis")
    gross = side * (x - e) * q
    iso = f"{day // 10000}-{day // 100 % 100:02d}-{day % 100:02d}"
    return {"symbol": sym, "entry_date": iso, "exit_date": iso, "net": gross - cost, "gross": gross}


def pick(rows):
    """rows of one variant: (day, key, sym, side, p0, p1, late) -> at most PER_DAY a day, largest key first, then symbol."""
    rows.sort(key=lambda r: (r[0], -r[1], r[2]))
    out, day, n = [], None, 0
    for r in rows:
        if r[0] != day:
            day, n = r[0], 0
        if n < PER_DAY:
            out.append(r)
        n += 1
    return out


def collect(store, symbols=None, log=print):
    idx = sessions_of(store.raw("_NIFTY50_min", upto=LAST_DAY))
    if idx is None or len(idx["days"]) < 100:
        raise RuntimeError("no NIFTY 50 minute sessions in the store")
    cal = [int(d) for d in idx["days"]]
    prev_day = dict(zip(cal[1:], cal[:-1]))
    idx_gap = {b: float(idx["o"][i + 1, 0] / idx["last"][i] - 1) for i, b in enumerate(cal[1:])}
    symbols = [s for s in (symbols or store.symbols()) if not s.startswith("_")]
    rows = {v: [] for v in RULES}
    for k, sym in enumerate(symbols):
        s = sessions_of(store.raw(sym, upto=LAST_DAY))
        if s is None or len(s["days"]) < 2:
            continue
        for vid, arr in symbol_trades(s, prev_day, idx_gap).items():
            rows[vid].extend((int(d), float(key), sym, int(sd), float(a), float(b), float(lt))
                             for d, key, sd, a, b, lt in zip(*arr))
        if (k + 1) % 50 == 0:
            log(f"read {k + 1}/{len(symbols)} symbols")
    return cal, len(symbols), {v: pick(r) for v, r in rows.items()}


def evaluate(cal, picks):
    from . import regular_batch2 as B
    from . import regular_options as RO
    from . import regular_options2 as R2
    from . import regular_opt_engine as E
    RO.N_LAB, RO.N_STUDY = N_LAB, N_STUDY
    sessions = [f"{d // 10000}-{d // 100 % 100:02d}-{d % 100:02d}" for d in cal]
    cut = sessions[int(len(sessions) * RO.P.DISCOVERY_FRAC)]
    mk = lambda rows, slip, late=False: [t for t in (book(r[2], r[0], r[3], r[6] if late else r[4], r[5], slip)
                                                     for r in rows) if t]
    trades = {v: mk(picks[v], SLIP) for v in VARIANTS}
    ref = mk(picks[REF], SLIP)
    vs = B._var_sr(trades, sessions)
    res = []
    for v, ts in trades.items():
        r = RO.judge(v, ts, sessions, vs)
        r["screen"], r["years_ok"] = bool(r["screen"]), bool(B.year_ok(ts))
        r["net_per_trade"] = round(r["net"] / max(1, len(ts)), 1)
        r["gross_per_trade"] = round(sum(t["gross"] for t in ts) / max(1, len(ts)), 1)
        r["corr_auc"] = R2.corr(ts, ref, sessions)
        r["same_bet"] = r["corr_auc"] is None or r["corr_auc"] >= CORR_MAX
        r["final_ok"] = r["passes"] = False
        if r["screen"]:                                  # FINAL is computed and shown for screen passers only
            fin = lambda x: [t for t in x if t["entry_date"] >= cut]
            by = {}
            for t in fin(ts):
                by[t["entry_date"]] = by.get(t["entry_date"], 0.0) + t["net"]
            f = r["final"]
            r["final_10bps"] = round(sum(t["net"] for t in fin(mk(picks[v], SLIP_STRESS))))
            r["final_no_best5"] = round(sum(sorted(by.values(), reverse=True)[5:]))
            r["final_late"] = round(sum(t["net"] for t in fin(mk(picks[v], SLIP, late=True))))
            r["final_ok"] = f["net"] > 0 and f["pf"] >= FINAL_PF
            r["passes"] = bool(r["final_ok"] and r["years_ok"] and r["final_10bps"] > 0 and r["final_no_best5"] > 0
                               and r["final_late"] > 0)
        r["add"] = r["passes"] and not r["same_bet"]
        r["proven"] = bool(r["proven"] and r["passes"])
        res.append(r)
    return {"version": VERSION, "n_trials": N_LAB + N_STUDY, "sessions": len(sessions), "first": sessions[0],
            "last": sessions[-1], "final_from": cut, "results": res, "add": [r["id"] for r in res if r["add"]],
            "same_bet_passers": [r["id"] for r in res if r["passes"] and r["same_bet"]],
            "reference": {"trades": len(ref), "net": round(sum(t["net"] for t in ref)), "pf": round(E.pf(ref), 3)}}


def lines(rep):
    """One log line per variant (the server's log is how the result is read)."""
    out = [f"{rep['version']}: {rep.get('symbols')} symbols, {rep['sessions']} sessions {rep['first']}..{rep['last']}, FINAL "
           f"from {rep['final_from']}; add {rep['add']}, same bet as auc_fade {rep['same_bet_passers']}; auc_fade "
           f"reference {rep['reference']}"]
    for r in rep["results"]:
        f = r["final"] if r["screen"] else None
        out.append(f"{r['id']}: n {r['trades']} net {r['net']:.0f} pf {r['pf']} gross/trade {r['gross_per_trade']} net/trade "
                   f"{r['net_per_trade']} disc {r['disc']} screen {r['screen']}"
                   + (f" FINAL {f} 10bps {r['final_10bps']} no-best5 {r['final_no_best5']} late {r['final_late']}" if f else "")
                   + f" years_ok {r['years_ok']} corr {r['corr_auc']} dsr {r['dsr']} add {r['add']}")
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--store", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    import forward_lab_store as FS
    cal, n, picks = collect(FS.Store(a.store), log=lambda m: print(m, flush=True))
    rep = evaluate(cal, picks)
    rep["symbols"] = n
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    with open(a.out + ".tmp", "w") as f:
        json.dump(rep, f, default=lambda x: x.item() if hasattr(x, "item") else str(x))
    os.replace(a.out + ".tmp", a.out)
    print("\n".join(lines(rep)), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
