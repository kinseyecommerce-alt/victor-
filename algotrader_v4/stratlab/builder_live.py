"""
stratlab/builder_live.py - live support for builder rules beyond the 09:15 gap blocks and the daily stock grid
(agents/builder_promoted.py), as pure functions of the engine's own data and rules:

  next-open rules  decided on the previous evening's data and entered at the next session:
                   idx_daily (the futures agent's NIFTY / BANKNIFTY index-futures rules, 1 lot) and prev_eod (the
                   intraday agent's daily-signal blocks traded the next morning at 09:15 / 09:20).
                   pending_next_open() is computed by the builder forward run (07:05) on data cut at the previous
                   session: the engine's own signals, market-type filter, universe, ranking and filters, in its order.
  minute rules     decided on TODAY's bars (minute / idx_minute grids, entries 09:15 .. 14:30): the engine's own block
                   function runs on a small panel = the last HIST sessions of the engine's minute fields (written by
                   the forward run, minute_history()) + today's column computed by the same session summary
                   (stratlab.minute_extra.session_summary) from the day's 1-minute bars cut at the entry minute; a
                   field the engine would read from bars at / after the entry minute is missing (NaN) at the decision.
                   minute_signal() returns the triggered symbols in the engine's order (rank desc, then name).

Parity with the engine is tested in test_builder (test_live_next_open_*, test_live_minute_signal_*). Live-only
differences (documented in the agent): the entry fills at the entry bar's open from Kite's 1-minute bars (a missing
entry bar = no trade, where the engine would take the first bar within 10 minutes), a corporate action is the live
guard's (VD.price_adjusting_actions) instead of the data layer's dirty days.
"""
from __future__ import annotations

from types import SimpleNamespace

import numpy as np

from . import builder_engine as BE
from . import builder_grammar as G
from . import datagen_features as F
from . import minute_extra as MX

HIST = 30                                   # sessions of minute fields the live panel carries (trailing means: 20)
LIVE_ENTRIES = ("o0915", "o0920", "o0930", "o0945", "o1100", "o1430")
INDEX_ROWS = {"NIFTY": "_NIFTY50_min", "BANKNIFTY": "_NIFTYBANK_min"}


# ══════════════════════════════════════════════════════════════════════════
# next-open rules (forward run)
# ══════════════════════════════════════════════════════════════════════════
# blocks whose signal on a session reads the NEXT session's date (the engine's calendar): on the last session of the
# data that date is unknown, so the forward run passes the session it plans for (next_day) and the signal on the last
# session is re-evaluated with it - the exchange calendar decides it in advance, as the engine does in hindsight
CAL_AHEAD = {"idx_tom": lambda last_day, next_day, params: (int(last_day) // 100 != int(next_day) // 100, 1, 1.0)}


def pending_next_open(E, c: G.Candidate, held=(), names=None, next_day: int | None = None) -> list:
    """[(symbol, side, rank)] the engine enters at the session AFTER the last one of E's data, in its order.
    daily: Engine.pending_daily; idx_daily: at most one (the instrument, unless held); prev_eod: EVERY eligible name
    in order (the live agent drops names without an entry price / with a corporate action and then takes
    MAX_PER_DAY, as _plan_minute counts only rows it books)."""
    g = c.grid
    if g == "daily":
        return E.pending_daily(c, E.signals(c, names=names), held)
    t_last = len(E.dcal) - 1
    if g == "idx_daily":
        if c.block in CAL_AHEAD:
            if next_day is None or t_last < 0 or int(E.regime_d[t_last]) != BE.MT_CODE[c.mtype] \
                    or c.instrument in set(held):
                return []
            hit, side, rk = CAL_AHEAD[c.block](int(E.dcal[t_last]), next_day, dict(c.params))
            return [(c.instrument, int(side), float(rk))] if hit else []
        sig = E.signals(c)
        for t, side, rk, h in zip(sig["t"].tolist(), sig["side"].tolist(), sig["rank"].tolist(),
                                  sig["hold"].tolist()):
            if t != t_last or c.instrument in set(held):
                continue
            if c.exit[0] == "event" and int(h) < 1:
                continue
            return [(c.instrument, int(side), float(rk))]
        return []
    if g == "prev_eod":
        if t_last < 0 or int(E.regime_d[t_last]) != BE.MT_CODE[c.mtype]:
            return []
        S0, T0, SD0, RK0, _H = E.raw_signal(c)
        k = T0 == t_last
        M = E.ctx.minute
        dn = E.ctx.daily.syms
        sm = np.array([M.six.get(dn[i], -1) for i in S0[k].tolist()], np.int64)
        ok = sm >= 0
        S, SD, RK = sm[ok], SD0[k][ok], RK0[k][ok]
        um = E.row_mask(c, names)
        if um is not None and len(S):
            keep = um[S]
            S, SD, RK = S[keep], SD[keep], RK[keep]
        z = np.zeros(len(S), np.int64)
        srt = E.sort_sig(c, S, z, SD, RK, z)
        nm = E.names(c)
        busy = set(held)
        return [(nm[s], int(sd), float(rk)) for s, sd, rk in zip(srt["s"].tolist(), srt["side"].tolist(),
                                                                srt["rank"].tolist()) if nm[s] not in busy]
    raise ValueError(f"pending_next_open: grid {g}")


# ══════════════════════════════════════════════════════════════════════════
# minute rules
# ══════════════════════════════════════════════════════════════════════════
def minute_rows(E, c: G.Candidate, names=None) -> list:
    """The minute-panel rows a minute rule decides on (its universe; the index rows are always added)."""
    M = E.ctx.minute
    rows = {M.six[x] for x in INDEX_ROWS.values() if x in M.six}
    if c.grid == "minute":
        um = E.row_mask(c, names)
        rows |= set(np.nonzero(um)[0].tolist()) if um is not None else set(M.stocks)
    return sorted(rows)


def minute_history(E, rows, n: int = HIST, upto: int | None = None) -> dict:
    """The last n sessions (before session index `upto`, default: all) of every minute field of `rows` (JSON-ready;
    NaN kept)."""
    M = E.ctx.minute
    T = len(E.mcal) if upto is None else int(upto)
    lo = max(0, T - n)
    rows = list(rows)
    return {"syms": [M.syms[i] for i in rows], "cal": [int(x) for x in E.mcal[lo:T].tolist()],
            "special": sorted(int(d) for d in E.mcal[lo:T].tolist() if int(d) in M.special),
            "fields": {k: np.asarray(v, float)[rows, lo:T].tolist() for k, v in M.f.items()}}


def _field_minutes() -> dict:
    """field -> the last minute of the bars it reads (inclusive) ; open fields read the bar AT their minute."""
    out = {"pc": -1, "o0915": 555, "nb": 10_000}
    out.update(F.OPEN_FIELDS)
    out.update(MX.X_OPEN_FIELDS)
    out.update({k: m for k, m in F.CLOSE_FIELDS.items()})
    out.update({k: m for k, m in MX.X_CLOSE_FIELDS.items()})
    out.update({k: hi for k, (_lo, hi) in F.VOL_FIELDS.items()})
    out.update({k: hi for k, (_lo, hi, _w) in MX.RANGE_FIELDS.items()})
    out.update({k: hi for k, (_lo, hi) in MX.VWAP_FIELDS.items()})
    return out


FIELD_MIN = _field_minutes()
OPEN_KEYS = frozenset({"o0915"} | set(F.OPEN_FIELDS) | set(MX.X_OPEN_FIELDS))


def today_fields(bars: dict, pc: float, day: int, cut: int) -> dict:
    """Today's minute fields of one symbol from its 1-minute bars {tt, o, h, l, c, v} cut at minute `cut` (the
    entry minute): bars after `cut` are dropped; an OPEN field is known when its minute <= cut (the entry field
    itself = the entry bar's open), every other field when the last minute it reads is < cut; pc = the previous
    session's last close (the engine's)."""
    tt = np.asarray(bars["tt"], np.int64)
    k = tt <= cut
    n = int(k.sum())
    sd = SimpleNamespace(n_sessions=1, days=np.array([int(day)], np.int64), starts=np.array([0]), ends=np.array([n]),
                         t=tt[k], o=np.asarray(bars["o"], float)[k], h=np.asarray(bars["h"], float)[k],
                         l=np.asarray(bars["l"], float)[k], c=np.asarray(bars["c"], float)[k],
                         v=np.asarray(bars["v"], float)[k])
    out = {f: float(v[0]) for f, v in MX.session_summary(sd).items() if f != "days"}
    out["pc"] = float(pc) if pc is not None and np.isfinite(pc) and pc > 0 else float("nan")
    for f, m in FIELD_MIN.items():
        if f in ("pc", "nb") or f not in out:
            continue
        if (m > cut) if f in OPEN_KEYS else (m >= cut):
            out[f] = float("nan")
    return out


def minute_signal(c: G.Candidate, hist: dict, today: dict, day: int, names=None) -> list:
    """[(symbol, side, rank)] the rule's block triggers today, in the engine's order (rank desc, then name);
    today = {panel symbol: today_fields(...)} (the index rows under their panel names). names = the rule's frozen
    universe (None: every stock row of the history). The market-type filter is the caller's (the previous
    session's label). Raises when the block needs data the panel does not carry (daily context, event files)."""
    syms = list(hist["syms"])
    H = len(hist["cal"])
    fields = {}
    for k, arr in hist["fields"].items():
        a = np.full((len(syms), H + 1), np.nan)
        if H:
            a[:, :H] = np.asarray(arr, float).reshape(len(syms), H)
        a[:, H] = [float((today.get(s) or {}).get(k, np.nan)) for s in syms]
        fields[k] = a
    M = F.MinutePanel(syms, list(hist["cal"]) + [int(day)], fields, set(hist.get("special") or ()), {})
    ctx = F.Ctx(daily=None, minute=M)
    b = G.BLOCK[c.block]
    kw = dict(c.params)
    if b.name == "expiry" and kw.get("side") == 0:
        kw["side"] = 1
    trig, side, rank, _hold = BE.block_fn(b.fn)(ctx, **kw)
    trig, side, rank = np.asarray(trig)[:, H], np.asarray(side)[:, H], np.asarray(rank, float)[:, H]
    if c.grid == "idx_minute":
        rows = [M.six[INDEX_ROWS[c.instrument]]]
        label = {INDEX_ROWS[c.instrument]: c.instrument}
    else:
        want = set(names) if names is not None else None
        rows = [i for i in M.stocks if want is None or syms[i] in want]
        label = {}
    out = [(label.get(syms[i], syms[i]), int(side[i]), float(rank[i])) for i in rows if trig[i]]
    out.sort(key=lambda x: (-x[2], x[0]))
    return out
