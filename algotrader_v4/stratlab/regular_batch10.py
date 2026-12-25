"""
stratlab/regular_batch10.py - regular batch 10, the WHOLE-DAY stock study (owner's requests: "Full day trading, all time
frames" and, 24 Dec 2026, "Find more regular strategies"). Research only: nothing here trades, and no agent reads it.

It runs ONCE on the production server, because the 1-minute stock bars live only there (builder_minute's store, 2016 ->,
NIFTY 100 + the added NIFTY 200 names). It only READS that store. platform_scheduler starts it (open_scalp_job.py) after
market hours when REGULAR_BATCH10_STUDY_ENABLED is true and no result of this VERSION exists.

WHAT IS NEW: batches 5 / 8 tested the 09:15 gap fade on DAILY bars: exit times inside the day, the real 15:15 exit and a
stop checked in bar order could not be tested. Midday and last-hour reversal of a stock's own large move were not tested
as fixed regular rules.

PRE-REGISTERED (fixed in this file and committed before any result was computed; do not tune to results).
DATA    sessions <= LAST_DAY (24 Dec 2026). A session of a symbol counts with >= 200 one-minute bars. The calendar =
        NIFTY 50's sessions with >= 200 bars. Gap g = 09:15 open (the auction print) / the previous calendar session's
        last close - 1 (that session must exist); |g| > 20 % excluded.
FILLS   gap rules enter at the 09:15 open; the others are decided on the bars completed before the entry minute (the bar
        just before it must exist) and enter at the OPEN of the entry minute's bar (must exist). Time exits at the open
        of the exit minute's bar (missing: the first later bar, else the session's last close). A STOP is checked bar by
        bar from the entry bar on, before the exit minute: filled at the stop price, or at the bar's open when the bar
        opens beyond it. +-5 bps a side, MIS, Rs 5 lakh a trade, costs equity_mis, at most 10 trades a day and variant,
        largest signal first (ties by symbol). FADE = against the move, GO = with it.
A. GAP FADE, 3 % <= |g| <= 8 % (gap_close's own trades; its rule = exit 15:15, no stop = reference R_GAP, not a trial)
  G38_1000 / G38_1100 / G38_1230 / G38_1400   out at 10:00 / 11:00 / 12:30 / 14:00
  G38_SL2 / G38_SL3                           out 15:15, stop 2 % / 3 % from the entry
  G38_DN                                      gap-downs only (long), out 15:15
   and the band gap_close does not trade, 8 % < |g| <= 15 %:
  G815 / G815_SL3                             out 15:15, no stop / stop 3 %
B. MIDDAY, decided on 09:15-11:59, entry 12:00 (m = 11:59 close / 09:15 open - 1; vw = the session's VWAP on typical prices)
  MIDF_1400 / MIDF_1515    |m| >= 3 %: fade, out 14:00 / 15:15
  MIDG_1515                |m| >= 3 %: go, out 15:15
  MIDI_1515                |m - NIFTY 50's m| >= 3 %: fade the stock's own move, out 15:15
  MIDV_1515                |11:59 close / vw - 1| >= 1.5 %: fade back to VWAP, out 15:15
C. LAST HOUR, decided on 09:15-14:14, entry 14:15, out 15:15
  LHF / LHG                |m| >= 3 %: fade / go
  LHI                      |m - NIFTY 50's m| >= 3 %: fade the stock's own move
  LHV                      |14:14 close / vw - 1| >= 1.5 %: fade back to VWAP
  => N_STUDY = 18.  |m| > 20 % excluded. Ranking signal: |g|, |m|, |m - NIFTY's m| or |VWAP deviation|.

JUDGE   regular_options.judge: DISCOVERY = the first 70 % of the calendar, net > 0 in both halves, PF >= 1.15, >= 150
        trades; one FINAL look (last 30 %) for screen passers only.
PASSES  screen AND FINAL net > 0 with PF >= 1.10 AND half the years positive AND, in the FINAL window: net > 0 at 10 bps a
        side, net > 0 without its 5 best days, and for the gap rules net > 0 when entered LATE (at the midpoint of the
        09:15 candle's open and close).
VERDICT (learned from REGULAR_BATCH8.md: a low correlation does not make a subset a new trade)
  CHANGE set = the seven G38 rules: gap_close's own entries. Never ADD. "better gap_close" when it passes AND its FINAL
        net and FINAL PF are BOTH above R_GAP's; "safer gap_close" for G38_SL2 / SL3 when it passes, its FINAL PF is >=
        R_GAP's and it keeps >= 85 % of R_GAP's FINAL net. Either is a change to that agent: the owner's decision.
  ADD   any other rule that passes with a daily-net correlation < 0.70 to each reference: R_GAP, R_AUC (auc_fade: |g| >
        3 %, out 09:20) and R_HALF (gap_half: 2-8 %, target half the gap, else 09:30). Of two ADDs whose daily nets
        correlate >= 0.70 only the one with the higher FINAL PF stays ADD.
PROVEN  additionally DSR >= 0.95 at N = 350,814 (after regular_batch9) + 18.
KNOWN LIMITS: today's NIFTY 200 members (survivorship); batches 5 / 8, the opening-minutes study and the builder already
looked at 09:15 gap fades over the same years, so FINAL is not a clean window for family A.

    cd algotrader_v4
    python -m stratlab.regular_batch10 --store <builder_data>/minute --out result.json
"""
from __future__ import annotations

import argparse
import json
import os
import sys

import numpy as np

from . import open_scalp as S

VERSION = "regular_batch10/v1"
LAST_DAY = 20261224
N_LAB = 350814
WIN = 375                                              # 09:15 .. 15:29
FINAL_PF, CORR_MAX, KEEP_MIN = 1.10, 0.70, 0.85
MAX_MOVE, EPS = 0.20, 1e-12
M = lambda hhmm: int(hhmm[:2]) * 60 + int(hhmm[3:]) - S.OPEN_T
X = M("15:15")

# id: (rule, entry column, exit column, stop)
VARIANTS = {"G38_1000": ("G38", 0, M("10:00"), None), "G38_1100": ("G38", 0, M("11:00"), None),
            "G38_1230": ("G38", 0, M("12:30"), None), "G38_1400": ("G38", 0, M("14:00"), None),
            "G38_SL2": ("G38", 0, X, 0.02), "G38_SL3": ("G38", 0, X, 0.03), "G38_DN": ("G38DN", 0, X, None),
            "G815": ("G815", 0, X, None), "G815_SL3": ("G815", 0, X, 0.03),
            "MIDF_1400": ("MF", M("12:00"), M("14:00"), None), "MIDF_1515": ("MF", M("12:00"), X, None),
            "MIDG_1515": ("MG", M("12:00"), X, None), "MIDI_1515": ("MI", M("12:00"), X, None),
            "MIDV_1515": ("MV", M("12:00"), X, None),
            "LHF": ("MF", M("14:15"), X, None), "LHG": ("MG", M("14:15"), X, None), "LHI": ("MI", M("14:15"), X, None),
            "LHV": ("MV", M("14:15"), X, None)}
N_STUDY = len(VARIANTS)
REFS = {"R_GAP": ("G38", 0, X, None), "R_AUC": ("AUC", 0, 5, None), "R_HALF": ("HALF", 0, 15, None)}
RULES = {**VARIANTS, **REFS}
CHANGE = tuple(v for v in VARIANTS if v.startswith("G38_"))
STOPS = ("G38_SL2", "G38_SL3")


def sessions_of(z):
    """Minute arrays (forward_lab_store raw) -> per-session arrays (D x WIN) of the sessions with >= MIN_BARS bars."""
    d, t = np.asarray(z["date"]), np.asarray(z["t"]).astype(int)
    if not len(d):
        return None
    days, start, n = np.unique(d, return_index=True, return_counts=True)
    row = np.repeat(np.arange(len(days)), n)
    m = t - S.OPEN_T
    ok = (m >= 0) & (m < WIN)
    out = {"days": days.astype(int), "n": n, "last": np.asarray(z["c"], float)[start + n - 1]}
    for k in "ohlcv":
        a = np.full((len(days), WIN), np.nan)
        a[row[ok], m[ok]] = np.asarray(z[k], float)[ok]
        out[k] = a
    keep = n >= S.MIN_BARS
    return {k: v[keep] for k, v in out.items()}


def index_moves(idx):
    """{decision column: {day: NIFTY 50's close of the bar before / 09:15 open - 1}}"""
    out = {}
    for en in sorted({r[1] for r in RULES.values() if r[1] > 0}):
        mv = idx["c"][:, en - 1] / idx["o"][:, 0] - 1
        out[en] = {int(d): float(x) for d, x in zip(idx["days"], mv) if np.isfinite(x)}
    return out


def exits(s, side, p0, en, xc, stop):
    """Exit price of every session: the stop in bar order from the entry bar, else the first open at / after xc, else the
    session's last close."""
    p1 = S.first_open(s["o"], xc)
    p1 = np.where(np.isfinite(p1), p1, s["last"])
    if stop is None:
        return p1
    o, h, l = (s[k][:, en:xc] for k in "ohl")
    lvl = p0 * (1 - side * stop)
    with np.errstate(invalid="ignore"):
        hit = np.where(side[:, None] > 0, l <= lvl[:, None] + 1e-9, h >= lvl[:, None] - 1e-9)
    j = hit.argmax(axis=1)
    op = o[np.arange(len(o)), j]
    fill = np.where(side > 0, np.minimum(op, lvl), np.maximum(op, lvl))
    return np.where(hit.any(axis=1), fill, p1)


def symbol_trades(s, prev_day, idx_mv):
    """{rule id: (day, signal, side, entry, exit, late entry)} arrays of one symbol."""
    days, o, h, l, c, v = (s[k] for k in ("days", "o", "h", "l", "c", "v"))
    D = len(days)
    pc = np.full(D, np.nan)
    good = np.array([prev_day.get(int(b)) == int(a) for a, b in zip(days[:-1], days[1:])], bool)
    pc[1:][good] = s["last"][:-1][good]
    no = np.zeros(D, bool)
    sig = {}
    with np.errstate(invalid="ignore", divide="ignore"):
        g = o[:, 0] / pc - 1
        g[np.abs(g) > S.MAX_GAP] = np.nan
        ag, sg = np.abs(g), np.sign(g)
        b38 = (ag >= .03 - EPS) & (ag <= .08 + EPS)
        sig.update({("G38", 0): (b38, -sg, ag), ("G38DN", 0): (b38 & (g < 0), -sg, ag),
                    ("G815", 0): ((ag > .08 + EPS) & (ag <= .15 + EPS), -sg, ag), ("AUC", 0): (ag > .03, -sg, ag),
                    ("HALF", 0): ((ag >= .02 - EPS) & (ag <= .08 + EPS), -sg, ag)})
        for en in sorted(idx_mv):
            cl = c[:, en - 1]
            m = cl / o[:, 0] - 1
            m[np.abs(m) > MAX_MOVE] = np.nan
            mi = m - np.array([idx_mv[en].get(int(d), np.nan) for d in days])
            tp = (h + l + c)[:, :en] / 3
            vw = np.nansum(tp * v[:, :en], axis=1) / np.nansum(v[:, :en], axis=1)
            dev = np.where(np.isfinite(m), cl / vw - 1, np.nan)
            sig[("MF", en)] = (np.abs(m) >= .03, -np.sign(m), np.abs(m))
            sig[("MG", en)] = (np.abs(m) >= .03, np.sign(m), np.abs(m))
            sig[("MI", en)] = (np.abs(mi) >= .03, -np.sign(mi), np.abs(mi))
            sig[("MV", en)] = (np.abs(dev) >= .015, -np.sign(dev), np.abs(dev))
    out = {}
    for vid, (rule, en, xc, stop) in RULES.items():
        ok, side, key = sig.get((rule, en), (no, no, no))
        p0 = o[:, en]
        i = np.flatnonzero(ok & np.isfinite(p0) & (side != 0))
        sub = {k: s[k][i] for k in ("o", "h", "l", "last")}
        sd, e = side[i].astype(int), p0[i]
        p1 = exits(sub, sd, e, en, xc, stop)
        if rule == "HALF":
            tgt = (e + pc[i]) / 2
            with np.errstate(invalid="ignore"):
                hit = np.where(sd > 0, (sub["h"][:, :xc] >= tgt[:, None]).any(axis=1),
                               (sub["l"][:, :xc] <= tgt[:, None]).any(axis=1))
            p1 = np.where(hit, tgt, p1)
        late = e
        if en == 0:                                      # the late entry keeps the exit of the on-time trade
            late = np.where(np.isfinite(c[i, 0]), (e + c[i, 0]) / 2, e)
        out[vid] = (days[i], key[i], sd, e, p1, late)
    return out


def collect(store, symbols=None, log=print):
    idx = sessions_of(store.raw("_NIFTY50_min", upto=LAST_DAY))
    if idx is None or len(idx["days"]) < 100:
        raise RuntimeError("no NIFTY 50 minute sessions in the store")
    cal = [int(d) for d in idx["days"]]
    prev_day, idx_mv = dict(zip(cal[1:], cal[:-1])), index_moves(idx)
    in_cal = set(cal)
    symbols = [s for s in (symbols or store.symbols()) if not s.startswith("_")]
    rows = {v: [] for v in RULES}
    for k, sym in enumerate(symbols):
        s = sessions_of(store.raw(sym, upto=LAST_DAY))
        if s is None or len(s["days"]) < 2:
            continue
        for vid, arr in symbol_trades(s, prev_day, idx_mv).items():
            rows[vid].extend((int(d), float(key), sym, int(sd), float(a), float(b), float(lt))
                             for d, key, sd, a, b, lt in zip(*arr) if int(d) in in_cal)
        if (k + 1) % 50 == 0:
            log(f"read {k + 1}/{len(symbols)} symbols")
    return cal, len(symbols), {v: S.pick(r) for v, r in rows.items()}


def _verdict(res, refs, trades, sessions, corr):
    """Fills r["verdict"] (module header)."""
    gap = refs["R_GAP"]
    for r in res:
        v = "fails"
        if r["passes"]:
            f = r["final"]
            if r["id"] in CHANGE:
                v = "passes, gap_close's own trades"
                if f["net"] > gap["final_net"] and f["pf"] > gap["final_pf"]:
                    v = "better gap_close"
                elif r["id"] in STOPS and f["pf"] >= gap["final_pf"] and f["net"] >= KEEP_MIN * gap["final_net"]:
                    v = "safer gap_close"
            else:
                v = "passes, same bet" if any(x is None or x >= CORR_MAX for x in r["corr"].values()) else "ADD"
        r["verdict"] = v
    kept = []
    for r in sorted((r for r in res if r["verdict"] == "ADD"), key=lambda r: -r["final"]["pf"]):
        if any((corr(trades[r["id"]], trades[k], sessions) or 0) >= CORR_MAX for k in kept):
            r["verdict"] = "passes, same bet"
        else:
            kept.append(r["id"])


def evaluate(cal, picks):
    from . import regular_batch2 as B
    from . import regular_options as RO
    from . import regular_options2 as R2
    from . import regular_opt_engine as E
    RO.N_LAB, RO.N_STUDY = N_LAB, N_STUDY
    sessions = [f"{d // 10000}-{d // 100 % 100:02d}-{d % 100:02d}" for d in cal]
    cut = sessions[int(len(sessions) * RO.P.DISCOVERY_FRAC)]
    mk = lambda rows, slip, late=False: [t for t in (S.book(r[2], r[0], r[3], r[6] if late else r[4], r[5], slip)
                                                     for r in rows) if t]
    fin = lambda x: [t for t in x if t["entry_date"] >= cut]
    trades = {v: mk(picks[v], S.SLIP) for v in VARIANTS}
    rt = {v: mk(picks[v], S.SLIP) for v in REFS}
    refs = {v: {"trades": len(t), "net": round(sum(x["net"] for x in t)), "pf": round(E.pf(t), 3),
                "final_net": round(sum(x["net"] for x in fin(t))), "final_pf": round(E.pf(fin(t)), 3),
                "worst": round(min((x["net"] for x in t), default=0.0))} for v, t in rt.items()}
    vs = B._var_sr(trades, sessions)
    res = []
    for v, ts in trades.items():
        r = RO.judge(v, ts, sessions, vs)
        r["screen"], r["years_ok"] = bool(r["screen"]), bool(B.year_ok(ts))
        r["net_per_trade"] = round(r["net"] / max(1, len(ts)), 1)
        r["gross_per_trade"] = round(sum(t["gross"] for t in ts) / max(1, len(ts)), 1)
        r["worst_trade"] = round(min((t["net"] for t in ts), default=0.0))
        r["corr"] = {k: R2.corr(ts, t, sessions) for k, t in rt.items()}
        r["final_ok"] = r["passes"] = False
        if r["screen"]:                                  # FINAL is computed and shown for screen passers only
            by = {}
            for t in fin(ts):
                by[t["entry_date"]] = by.get(t["entry_date"], 0.0) + t["net"]
            f = r["final"]
            r["final_10bps"] = round(sum(t["net"] for t in fin(mk(picks[v], S.SLIP_STRESS))))
            r["final_no_best5"] = round(sum(sorted(by.values(), reverse=True)[5:]))
            r["final_late"] = round(sum(t["net"] for t in fin(mk(picks[v], S.SLIP, late=True))))
            r["final_ok"] = f["net"] > 0 and f["pf"] >= FINAL_PF
            r["passes"] = bool(r["final_ok"] and r["years_ok"] and r["final_10bps"] > 0 and r["final_no_best5"] > 0
                               and r["final_late"] > 0)
        r["proven"] = bool(r["proven"] and r["passes"])
        res.append(r)
    _verdict(res, refs, trades, sessions, R2.corr)
    return {"version": VERSION, "n_trials": N_LAB + N_STUDY, "sessions": len(sessions), "first": sessions[0],
            "last": sessions[-1], "final_from": cut, "results": res, "refs": refs,
            "add": [r["id"] for r in res if r["verdict"] == "ADD"],
            "gap_close_changes": [r["id"] for r in res if r["verdict"] in ("better gap_close", "safer gap_close")]}


def lines(rep):
    """One log line per variant (the server's log is how the result is read)."""
    out = [f"{rep['version']}: {rep.get('symbols')} symbols, {rep['sessions']} sessions {rep['first']}..{rep['last']}, FINAL "
           f"from {rep['final_from']}; add {rep['add']}, gap_close changes {rep['gap_close_changes']}; references "
           f"{rep['refs']}"]
    for r in rep["results"]:
        f = r["final"] if r["screen"] else None
        out.append(f"{r['id']}: {r['verdict']} | n {r['trades']} net {r['net']:.0f} pf {r['pf']} gross/trade "
                   f"{r['gross_per_trade']} net/trade {r['net_per_trade']} worst {r['worst_trade']} disc {r['disc']} screen "
                   f"{r['screen']}"
                   + (f" FINAL {f} 10bps {r['final_10bps']} no-best5 {r['final_no_best5']} late {r['final_late']}" if f else "")
                   + f" years_ok {r['years_ok']} corr {r['corr']} dsr {r['dsr']}")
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
