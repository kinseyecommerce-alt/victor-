"""
agents/builder_promoted.py — the automatic strategy builder's PROMOTED strategies as one PAPER agent (key `bld_promoted`).

What it trades. Every strategy the builder proved (DSR >= 0.95 at the builder's N, VALIDATION + one FINAL look, controls)
is a "promoted" record in the builder's hash-chained registry (`builder.Builder(...).state()["promoted"]`, with the frozen
candidate, its universe as resolved on the batch's frozen data `universe_names`, and the registry hash). This agent reads
them at run time and trades the ones whose rule it can execute live:

    block      gap_fade (mode fade_day)  the stock opens >= g away from its previous close: trade against the gap
               idio_gap                  the stock gaps >= g against NIFTY 50's own opening gap: trade against it
    entry      o0915                     the 09:15 call-auction price (Kite quote ohlc.open at 09:15:05)
    exit       bracket / bracket_min / time_min   (stop / target / time, on the session's minute bars)
    product    MIS stock trades (the builder's size regime: Rs 5 lakh a trade under builder/v3 "c10", Rs 1 lakh v1/v2)

Anything else (daily or option rules) is listed in the status as "forward lab only" and never traded here. On
25 Nov 2026 the nine promoted strategies were all of the supported kind: bld0003_int_hig_02 (v1, Rs 1 lakh), and the
v3 batches' bld0020 / 0021 / 0022 / 0025 / 0026 / 0030 x2 / 0046 (Rs 5 lakh), all fades of the opening gap.

The decision is the builder engine's (`stratlab.builder_engine` / `datagen_features`): the same trigger (MAX_GAP 20 %,
the previous session's bars present), the market type of the PREVIOUS session (`builder_engine.market_types` on NIFTY 50
and India VIX day closes: the minute grid's regime_m), the universe mask, the ranking (|gap| descending, then the name's
alphabetical order), at most `builder_engine.MAX_PER_DAY` (10) trades per strategy per day, no trade on a special session,
and the exit is `builder_engine.walk_session` itself on the day's Kite minute bars (stop / target / time, raw prices).

Live-only guards (not in the tested rule): a price-adjusting corporate action on the day (event_calendar) excludes the
symbol, as for the auction fade; with VALIDATED_EX_DATE_GUARD a pick that is only the day's dividend or rights value is
refused (`payout_picks`); the agent's total gross notional is capped (VALIDATED_BUILDER_PROMOTED_MAX_GROSS,
default Rs 50 lakh: nine overlapping rules of up to 10 trades each would otherwise put several crore on one morning;
strategies are served in registry order, each in its own rank order, and an entry beyond the cap is skipped and counted).

Same weakness as the auction fade: the entry price is the 09:15 auction print, which is not known while pre-open orders
can be placed (not executable as tested). PAPER only; candidates (agents.strategy_agents.WHY_NOT_PROVEN).
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import date, datetime, time as dtime, timedelta
from typing import Optional

import numpy as np
from loguru import logger

import validated_data as VD
from agents.validated_base import (EX_DATE_GUARD, ValidatedAgent, PlannedTrade, ValidatedPosition, fingerprint, paper_fill_at,
                                   paper_marketable, serialized, touch_of)
from config import settings
from stratlab import builder_live as BL
from ist_clock import SPECIAL_SESSIONS, is_trading_day
from stratlab import builder_engine as BE
from stratlab import builder_grammar as G
from stratlab import datagen_features as F

ENTRY_T = dtime(9, 15, 5)
SUPPORTED_BLOCKS = ("gap_fade", "idio_gap")
SUPPORTED_EXITS = ("bracket", "bracket_min", "time_min", "time", "signal", "signal_min") + tuple(G.TRAIL_KINDS) + \
    tuple(G.ATR_KINDS)   # time = the open of the 14:30 / 15:15 bar; signal = the VWAP cross; v4 / v5 trails
NIFTY_KEY = "_NIFTY50_min"
TAG = "VAL-BLD"

LAB_FINGERPRINT = fingerprint(
    BE.walk_session, BE.atr_walk, BE.atr_fraction, BE.market_types, BE.cost_kind, BE.trade_notional, F.r_gap_path, F.r_idio_gap,
    consts={"MAX_PER_DAY": BE.MAX_PER_DAY, "MAX_GAP": F.MAX_GAP, "SQUARE_MIN": BE.SQUARE_MIN,
            "ENTRY_MIN": sorted(G.ENTRY_MIN.items()), "SIZE_TABLES": repr(BE.SIZE_TABLES),
            "MT": (BE.SMA_N, BE.SLOPE_N, BE.VIX_N, BE.VIX_MIN, BE.VIX_Q), "MARKET_TYPES": list(G.MARKET_TYPES)})


# ── pure decision functions (the parity target) ───────────────────────────────
def is_swing(c: G.Candidate) -> bool:
    """A daily-grid STOCK rule of the swing or futures agent (decided on the evening's close, entered at the next
    open): swing longs in delivery (CNC); swing shorts and every futures-agent stock trade at the stock's own price
    with futures costs, exactly as the builder engine books them (builder_engine.cost_kind)."""
    return c.agent in ("swing", "futures") and G.BLOCK[c.block].grid == "daily" and c.instrument == "STOCKS"


def is_idx_daily(c: G.Candidate) -> bool:
    """A futures-agent NIFTY / BANKNIFTY index-futures rule on the daily grid (decided on the evening's close, entered
    at the next open, the engine's daily exits): traded like a swing rule from the forward plan, booked at the index
    level with futures costs and one lot (sim.LOT_SIZES), exactly as the engine books it."""
    return (c.agent == "futures" or (c.agent == G.AGENT_BN and c.product == "fut")) and c.grid == "idx_daily" and \
        c.instrument in ("NIFTY", "BANKNIFTY")


def is_daily_plan(c: G.Candidate) -> bool:
    """Entries from the forward plan's pending list at the open, exits = the engine's own trade (swing + index)."""
    return is_swing(c) or is_idx_daily(c)


def is_gap_rule(c: G.Candidate) -> bool:
    """The 09:15:05 auction-print path (gap_fade fade_day / idio_gap, o0915, MIS stocks)."""
    return (c.block in SUPPORTED_BLOCKS and c.entry == "o0915" and c.grid == "minute"
            and (c.block != "gap_fade" or dict(c.params).get("mode") == "fade_day")
            and bool(c.exit) and c.exit[0] in SUPPORTED_EXITS and c.product == "mis" and c.instrument == "STOCKS")


def is_minute_rule(c: G.Candidate) -> bool:
    """The all-day minute path (enter_minute): minute-grid stock rules and NIFTY / BANKNIFTY intraday index-futures
    rules decided on today's bars, and prev_eod rules (daily signal, next morning), entered at the engine's entry
    minute (stratlab.builder_live.LIVE_ENTRIES) and exited by the engine's own minute walk."""
    if is_gap_rule(c) or c.entry not in BL.LIVE_ENTRIES or not c.exit or c.exit[0] not in SUPPORTED_EXITS:
        return False
    if c.grid in ("minute", "prev_eod"):
        return c.instrument == "STOCKS"
    return c.grid == "idx_minute" and c.instrument in ("NIFTY", "BANKNIFTY")


OPTION_UNDERLYINGS = {"NIFTY": "NIFTY 50", "BANKNIFTY": "NIFTY BANK"}     # option underlying -> spot quote
OPTION_T = dtime(15, 24)
SPOT_TOKENS = {"NIFTY 50": 256265, "NIFTY BANK": 260105}                  # fallbacks for the instrument master
FIX_FROM, FIX_TO, FIX_N = dtime(15, 0), dtime(15, 29), 30
SETTLE_AFTER = dtime(15, 31)


def expiry_fixing_closes(underlying: str, expiry: date) -> list[float]:
    """The underlying index's 1-minute closes stamped 15:00..15:29 on the expiry date (Kite historical candles):
    their mean is the expiry fixing (NSE settles index options at the index's closing price, the weighted average
    of its last 30 minutes), as the strangle agents settle. [] when unavailable."""
    from kite_client import kite_client
    spot = OPTION_UNDERLYINGS[underlying]
    try:
        tok = int(kite_client.get_instrument_tokens([spot], "NSE").get(spot) or SPOT_TOKENS[spot])
    except Exception:
        tok = SPOT_TOKENS[spot]
    rows = kite_client.historical_data(tok, datetime.combine(expiry, dtime(9, 15)),
                                       datetime.combine(expiry, dtime(15, 30)), "minute") or []
    out = []
    for r in rows:
        ts = r["date"] if not isinstance(r["date"], str) else datetime.fromisoformat(r["date"])
        if ts.date() == expiry and FIX_FROM <= ts.time().replace(tzinfo=None) <= FIX_TO and float(r.get("close") or 0) > 0:
            out.append((ts, float(r["close"])))
    return [c for _t, c in sorted(out)]


def is_option(c: G.Candidate) -> bool:
    """An options-agent rule on NIFTY / BANKNIFTY options (the builder's end-of-day options simulator)."""
    return G.is_opt(c) and c.instrument in OPTION_UNDERLYINGS


def option_exit_reason(step: Optional[dict], entry_date: str, expiry: str, today: date) -> Optional[str]:
    """Why an open option structure of a rule closes today (None = keep it). step = the forward plan's options entry
    of the rule (None when the plan is missing). The engine's own exit first (expiry / hold / manage); the local
    fallbacks never wait for a plan: the expiry day (or a missed one) always closes; a structure the engine does not
    hold (the plan is flat and was not entered today) closes as a deviation."""
    if date.fromisoformat(expiry) <= today:
        return "expiry"
    if step is None or "error" in step:
        return None
    if step.get("exit_today"):
        return str(step["exit_today"])
    held = step.get("held")
    if held is None and entry_date != today.isoformat():
        return "not_in_engine"
    if held is not None and str(held.get("entry_date")) != date.fromisoformat(entry_date).strftime("%Y%m%d"):
        return "not_in_engine"
    return None


def supported(c: G.Candidate) -> tuple[bool, str]:
    """Can this promoted candidate be traded live by this agent? (ok, reason)."""
    if is_option(c):
        # the builder forward run (07:05) writes the engine's own decision for the day (stratlab.builder_options.
        # live_step: entry legs on the last session's chain, or the exit of the structure it holds); traded at 15:24
        return True, ""
    if is_swing(c):
        # entries: the builder forward run's pending_daily (the engine's own filters, F&O names only for shorts);
        # exits: the engine's own trade (any exit kind). PAPER books a short at the stock's price with futures costs
        # (the engine's booking); a LIVE short needs the futures contract order path (not built: LIVE is refused).
        return True, ""
    if is_idx_daily(c) or is_gap_rule(c) or is_minute_rule(c):
        return True, ""
    if c.grid in ("minute", "idx_minute", "prev_eod") and c.entry not in BL.LIVE_ENTRIES:
        return False, f"entry {c.entry} (overnight index / 15:21 rules: forward-tested only)"
    if c.block not in SUPPORTED_BLOCKS:
        return False, f"block {c.block}"
    if c.block == "gap_fade" and dict(c.params).get("mode") != "fade_day":
        return False, "gap_fade mode"
    if c.entry != "o0915":
        return False, f"entry {c.entry}"
    if not c.exit or c.exit[0] not in SUPPORTED_EXITS:
        return False, f"exit {c.exit[0] if c.exit else None}"
    if c.product != "mis" or c.instrument != "STOCKS":
        return False, f"{c.instrument}/{c.product}"
    return True, ""


def market_type_by_day(days, nifty_close, vix_close) -> dict[int, str]:
    """{session: market type name} with builder_engine.market_types (session t uses closes <= t only)."""
    codes = BE.market_types(np.asarray(nifty_close, float), np.asarray(vix_close, float))
    return {int(d): (G.MARKET_TYPES[k] if k >= 0 else "") for d, k in zip(days, codes.tolist())}


def regime_for(day: int, labels: dict[int, str]) -> str:
    """The market type the builder uses for a minute-grid entry on `day`: the label of the last daily session BEFORE
    it (builder_engine.Engine.regime_m), "" when unknown."""
    prev = [d for d in labels if d < int(day)]
    return labels[max(prev)] if prev else ""


def label_day_for(day: int, labels: dict[int, str]) -> int:
    """The session whose label regime_for uses for `day` (0 when none): must be the previous trading day."""
    prev = [d for d in labels if d < int(day)]
    return max(prev) if prev else 0


def _sgn(x: float) -> int:
    return 1 if x > 0 else (-1 if x < 0 else 0)


def plan_rule(c: G.Candidate, gaps: dict, nifty_gap: Optional[float], names, excluded=(),
              max_per_day: int = BE.MAX_PER_DAY) -> list[tuple[str, int, float]]:
    """One strategy's entries for the day: [(symbol, side, |gap|)] in the builder's order. gaps = {symbol: gap} of
    the symbols with an auction print and a previous session; names = the strategy's universe; excluded = symbols the
    live-only guards drop (they do not use a slot: the engine drops dirty rows before counting)."""
    p = dict(c.params)
    g = float(p["g"])
    trig = []
    for sym in names:
        if sym in excluded or sym not in gaps:
            continue
        x = gaps[sym]
        if x is None or not np.isfinite(x) or abs(x) < g - 1e-12 or abs(x) > F.MAX_GAP:
            continue
        if c.block == "idio_gap":
            if nifty_gap is None or not np.isfinite(nifty_gap) or _sgn(x) != -_sgn(nifty_gap):
                continue
        trig.append((sym, -_sgn(x), abs(x)))
    trig.sort(key=lambda r: (-r[2], r[0]))                 # engine: rank desc, then the name's sorted order
    return trig[:max_per_day]


def ex_date_closes(names, day: date, pcs: dict) -> dict:
    """{symbol: previous close without today's payout, None when its amount is not stated} of the `names` whose ex-date
    is `day` (VD.entitlement: cash dividends, rights issues). {} unless settings.validated_ex_date_guard: the builder's
    half of validated_base.payout_only (a gap that is only the payout is no gap)."""
    if not getattr(settings, "validated_ex_date_guard", False):
        return {}
    out = {}
    for s in names:
        pc = float(pcs.get(s) or 0)
        paid = VD.entitlement(s, day, pc) if pc > 0 else 0.0
        if paid is None:
            out[s] = None
        elif 0 < paid < pc:
            out[s] = pc - paid
    return out


def payout_picks(c: G.Candidate, gaps: dict, ex_gaps: dict, nifty_gap: Optional[float], names) -> set:
    """The shares of `names` rule c would trade today only because of a payout: plan_rule on the share alone answers
    differently with ex_gaps' gap (from the close without the payout; None = not known: no trade)."""
    def side(sym, g):
        p = plan_rule(c, {sym: g}, nifty_gap, [sym])
        return p[0][1] if p else 0
    return {s for s in set(names) & set(ex_gaps) if side(s, gaps[s]) and side(s, ex_gaps[s]) != side(s, gaps[s])}


def walk_of(c: G.Candidate) -> tuple:
    """The builder's walk tuple of a candidate's exit (builder_engine.Engine._plan_minute). A "time" exit (the engine
    books the open of the first bar at / after 14:30 or 15:15, the panel's o1430 / o1515) is the time_min walk that
    ends at that minute."""
    m0 = G.ENTRY_ALL[c.entry]
    if c.exit[0] == "time":
        return (m0, "time_min", G.ENTRY_ALL[c.exit[1]] - m0)
    return (m0, c.exit[0]) + tuple(c.exit[1:])


def exit_deadline_min(c: G.Candidate) -> int:
    """Minutes after midnight at which the rule's own exit is due at the latest (walk_session's deadline)."""
    m0, kind = G.ENTRY_ALL[c.entry], c.exit[0]
    if kind == "time_min":
        d = m0 + int(c.exit[1])
    elif kind == "time":
        d = G.ENTRY_ALL[c.exit[1]]
    elif kind == "signal_min":
        d = m0 + int(c.exit[2])
    elif kind == "bracket_min":
        d = m0 + int(c.exit[3])
    elif kind in ("trail_min", "trail_be_min", "trail_atr_min", "trail_be_atr_min"):
        d = m0 + int(c.exit[2])
    else:
        d = BE.SQUARE_MIN
    return min(d, BE.SQUARE_MIN)


# exits whose stop / target / signal the walk decides bar by bar (causal: a result on the bars so far is the result on
# the whole session); time_min exits only ever close at their deadline
EARLY_EXIT_KINDS = ("bracket", "bracket_min", "signal", "signal_min") + tuple(G.TRAIL_KINDS) + tuple(G.ATR_KINDS)


def early_exit(bars: Optional[dict], walk, now_min: int, side: int, day: date, index_tick: bool = False):
    """The engine's walk on the COMPLETED bars of today (start minute < now_min): (px_in, px_out, hhmm, reason) when it
    already exits by a stop / target / signal, else None (keep the position; "time" on cut bars is not an exit).
    walk_session checks each bar before it moves the stop and fills a signal at the NEXT bar's open, so its result on
    the bars so far equals its result on the full session: the live exit is the engine's exit, only booked earlier."""
    if bars is None or walk is None:
        return None
    k = int(np.searchsorted(np.asarray(bars["tt"], np.int64), int(now_min)))
    if k == 0:
        return None
    res = BE.walk_session(bars["tt"][:k], bars["o"][:k], bars["h"][:k], bars["l"][:k], bars["c"][:k], bars["v"][:k],
                          side, walk, int(day.strftime("%Y%m%d")), index_tick=index_tick)
    if res is None or res[3] == "time":
        return None
    return res


def trade_qty(c: G.Candidate, side: int, price: float) -> int:
    """builder_engine.build_trades: max(1, notional of the size regime // entry price)."""
    return max(1, int(BE.trade_notional(c, BE.cost_kind(c, side)) // float(price)))


PANEL_TO_KITE = {"_NIFTY50_min": "NIFTY 50", "_NIFTYBANK_min": "NIFTY BANK"}
MINUTE_LATE = 4             # an entry minute's job may still run up to 4 minutes after the entry bar (restart / lock)


def day_minutes_many(panel_names: list[str], day: date) -> dict:
    """{panel name: today's 1-minute bars} (index rows from NIFTY 50 / NIFTY BANK); names without bars left out."""
    out = {}
    for n in panel_names:
        try:
            b = day_minutes(PANEL_TO_KITE.get(n, n), day)
        except Exception as exc:
            logger.warning("[bld_promoted] minute bars {}: {}", n, exc)
            b = None
        if b is not None:
            out[n] = b
    return out


# ── data (module level: tests patch these) ────────────────────────────────────
def promoted_rules() -> list[dict]:
    """The builder registry's promoted strategies: [{id, cand, universe_names, hash, ok, why}]."""
    try:
        import builder
        st = builder.Builder(builder.default_root()).state()
    except Exception as exc:
        logger.warning("[bld_promoted] builder registry unavailable: {}", exc)
        return []
    out = []
    for p in st.get("promoted") or []:
        try:
            c = G.Candidate.from_json(p["cand"])
        except Exception as exc:
            out.append({"id": p.get("id"), "ok": False, "why": f"bad candidate: {exc}"})
            continue
        ok, why = supported(c)
        out.append({"id": p["id"], "cand": p["cand"], "universe_names": list(p.get("universe_names") or []),
                    "universe": c.stock_universe, "hash": p.get("hash"), "ok": ok, "why": why})
    return out


def watchlist_rules() -> list[dict]:
    """The builder's WATCHLIST tier (builder.WATCH_DSR_MIN near misses: VALIDATION + FINAL passed, proof DSR >= 0.80):
    the best VALIDATED_BUILDER_WATCHLIST_PER_CELL per (agent, market type) by proof DSR that this agent can run,
    never one that was also promoted. Marked tier "watchlist": small fixed size, its own forward plan, labelled in the
    ledger. Unproven: a paper candidate tier, never a promotion."""
    try:
        import builder
        st = builder.Builder(builder.default_root()).state()
    except Exception as exc:
        logger.warning("[bld_promoted] builder registry unavailable: {}", exc)
        return []
    promoted = {p.get("id") for p in st.get("promoted") or []}
    per_cell = max(0, int(getattr(settings, "validated_builder_watchlist_per_cell", 1) or 0))
    cells: dict = {}
    for w in st.get("watchlist") or []:
        if w.get("id") in promoted:
            continue
        try:
            c = G.Candidate.from_json(w["cand"])
        except Exception:
            continue
        ok, why = supported(c)
        if not ok:
            continue
        cells.setdefault((c.agent, c.mtype), []).append(
            {"id": w["id"], "cand": w["cand"], "universe_names": list(w.get("universe_names") or []),
             "universe": c.stock_universe, "hash": w.get("hash"), "ok": True, "why": "", "tier": "watchlist",
             "dsr": float(w.get("dsr") or 0.0)})
    out = []
    for k in sorted(cells):
        out += sorted(cells[k], key=lambda r: (-r["dsr"], r["id"]))[:per_cell]
    return out


def bench_rules(exclude=()) -> list[dict]:
    """The builder's BENCH tier (builder.BENCH_DIR): per agent the top builder.BENCH_PER_AGENT VALIDATION passers by
    validation DSR (builder.bench_top: not promoted, not on the watchlist, registered with the bench forward family),
    of which this agent trades those `supported()` accepts and not already traded by an earlier tier (`exclude`).
    Marked tier "bench": fixed small size, its own forward plan, labelled in the ledger. Unproven: a paper tier."""
    try:
        import builder
        st = builder.Builder(builder.default_root()).state()
    except Exception as exc:
        logger.warning("[bld_promoted] builder registry unavailable: {}", exc)
        return []
    held = {p.get("id") for p in st.get("promoted") or []} | {w.get("id") for w in st.get("watchlist") or []}
    per_agent = max(0, int(getattr(settings, "validated_builder_bench_per_agent", builder.BENCH_PER_AGENT) or 0))
    out = []
    for w in builder.bench_top(st.get("bench") or [], held | set(exclude), per_agent):
        if not w.get("forward_registered"):
            continue
        try:
            c = G.Candidate.from_json(w["cand"])
        except Exception:
            continue
        ok, why = supported(c)
        if not ok:
            continue
        out.append({"id": w["id"], "cand": w["cand"], "universe_names": list(w.get("universe_names") or []),
                    "universe": c.stock_universe, "hash": w.get("hash"), "ok": True, "why": "", "tier": "bench",
                    "dsr": float(w.get("score") or 0.0)})
    return out


def bench_on() -> bool:
    return bool(getattr(settings, "validated_builder_bench_enabled", False))


SMALL_TIERS = ("watchlist", "bench")


def watchlist_on() -> bool:
    return bool(getattr(settings, "validated_builder_watchlist_enabled", False))


def all_rules() -> list[dict]:
    """Promoted strategies, then (VALIDATED_BUILDER_WATCHLIST_ENABLED) the watchlist tier, then
    (VALIDATED_BUILDER_BENCH_ENABLED) the bench tier; a strategy is traded by one tier only."""
    rules = [dict(r, tier=r.get("tier") or "promoted") for r in promoted_rules()]
    if watchlist_on():
        rules += watchlist_rules()
    if bench_on():
        rules += bench_rules(exclude={r["id"] for r in rules})
    return rules


def tier_of(x) -> str:
    """A rule dict's or a position meta's tier ("promoted" when absent: every position opened before the tier)."""
    return (x or {}).get("tier") or "promoted"


def one_per_symbol() -> bool:
    """VALIDATED_BUILDER_ONE_PER_SYMBOL (default on): at most one open builder position per stock across all rules
    and tiers; a later rule's pick in a held stock is skipped ("symbol_held")."""
    return bool(getattr(settings, "validated_builder_one_per_symbol", True))


def one_per_symbol_scope() -> str:
    """VALIDATED_BUILDER_ONE_PER_SYMBOL_SCOPE: "all" (default: a held stock refuses every new builder entry in it) or
    "product" (it refuses only an entry in the same product row: a same-day MIS pick is no longer refused because
    another rule holds a multi-day CNC position in that stock, and the other way round; the paper broker keeps one row
    per stock and product, so the two never net). Any other value reads as "all"."""
    v = str(getattr(settings, "validated_builder_one_per_symbol_scope", "all") or "all").strip().lower()
    return "product" if v == "product" else "all"


def why_text(skipped: dict) -> str:
    """A skip map {key: reason} as " (reason n, reason n)" for a summary log line, most frequent first ("" if empty)."""
    n: dict = {}
    for why in (skipped or {}).values():
        k = str(why).split(":")[0].strip()[:40] or "?"
        n[k] = n.get(k, 0) + 1
    if not n:
        return ""
    return " (" + ", ".join(f"{k} {v}" for k, v in sorted(n.items(), key=lambda kv: (-kv[1], kv[0]))) + ")"


def paused_ids() -> set:
    """Promoted strategies the operator paused (VALIDATED_BUILDER_PROMOTED_PAUSED, comma-separated ids): they open no
    new position; positions already open still exit by their own rule (exits never consult this list)."""
    raw = str(getattr(settings, "validated_builder_promoted_paused", "") or "")
    return {x.strip() for x in raw.split(",") if x.strip()}


def _server_source():
    from stratlab.builder_server_panels import ServerSource
    return ServerSource()


def universe_names(rule: dict) -> list[str]:
    """The strategy's frozen universe names (promotion record), else the data layer's lists for its universe."""
    if rule.get("universe_names"):
        return list(rule["universe_names"])
    try:
        ul = _server_source().universe_lists()
    except Exception as exc:
        logger.warning("[bld_promoted] universe lists unavailable: {}", exc)
        return list(VD.UNIVERSE)
    u = rule.get("universe") or "NIFTY100"
    return list(ul["base"]) + (list(ul["extra"]) if u == "NIFTY200" else [])


def prev_closes(names: list[str], today: date) -> dict[str, float]:
    """Close of each symbol's last stored session with >= MIN_SESSION_BARS bars, when that session is the previous
    trading day (the engine's pc + prev_ok), from the builder data layer's minute store."""
    from stratlab import data as D
    src = _server_source()
    st = src.store()
    want = int(_prev_td(today).strftime("%Y%m%d"))
    lo = int((today - timedelta(days=20)).strftime("%Y%m%d"))
    out = {}
    for s in names:
        try:
            z = st.raw(s, upto=want, lo=lo)
        except Exception:
            continue
        if not len(z["date"]):
            continue
        d = np.asarray(z["date"], np.int64)
        k = d == want
        if int(k.sum()) < D.MIN_SESSION_BARS:
            continue
        out[s] = float(np.asarray(z["c"], float)[k][-1])
    return out


def nifty_prev_close(today: date) -> Optional[float]:
    return prev_closes([NIFTY_KEY], today).get(NIFTY_KEY)


def market_labels(today: date) -> dict[int, str]:
    """Market types of the daily sessions before today (NIFTY 50 / India VIX day closes of the data layer)."""
    import os
    from stratlab.builder_server_panels import _bars_json
    src = _server_source()
    upto = int(_prev_td(today).strftime("%Y%m%d"))
    nf = _bars_json(os.path.join(src.nse, "bars", "_NIFTY50_day.json"), upto)
    vx = _bars_json(os.path.join(src.nse, "bars", "_VIX_day.json"), upto)
    if nf is None or vx is None:
        return {}
    days = np.asarray(nf["date"], np.int64)
    vmap = dict(zip(np.asarray(vx["date"], np.int64).tolist(), np.asarray(vx["c"], float).tolist()))
    vix = np.array([vmap.get(int(d), np.nan) for d in days], float)
    return market_type_by_day(days, nf["c"], vix)


def day_minutes(symbol: str, day: date) -> Optional[dict]:
    """The day's 1-minute bars of a symbol from Kite as arrays {tt (minutes after midnight), o, h, l, c, v}."""
    from kite_client import kite_client
    tok = kite_client.get_instrument_tokens([symbol], "NSE").get(symbol) or SPOT_TOKENS.get(symbol)
    if not tok:
        return None
    rows = kite_client.historical_data(int(tok), datetime.combine(day, dtime(9, 15)),
                                       datetime.combine(day, dtime(15, 30)), "minute") or []
    tt, o, h, l, c, v = [], [], [], [], [], []
    for r in rows:
        ts = r["date"] if not isinstance(r["date"], str) else datetime.fromisoformat(r["date"])
        if ts.date() != day:
            continue
        tt.append(ts.hour * 60 + ts.minute)
        o.append(float(r["open"]))
        h.append(float(r["high"]))
        l.append(float(r["low"]))
        c.append(float(r["close"]))
        v.append(float(r.get("volume") or 0))
    if not tt:
        return None
    return {"tt": np.array(tt, np.int64), "o": np.array(o), "h": np.array(h), "l": np.array(l), "c": np.array(c),
            "v": np.array(v)}


def prev_sessions_hlc(symbol: str, day: date, n: int = BE.ATR_N + 1) -> list:
    """The (high, low, close) of the symbol's last n sessions BEFORE `day` from Kite 1-minute bars, oldest first
    (special sessions skipped) - the builder engine's ATR input (builder/v5)."""
    from kite_client import kite_client
    tok = kite_client.get_instrument_tokens([symbol], "NSE").get(symbol) or SPOT_TOKENS.get(symbol)
    if not tok:
        return []
    start = day - timedelta(days=45)
    rows = kite_client.historical_data(int(tok), datetime.combine(start, dtime(9, 15)),
                                       datetime.combine(day - timedelta(days=1), dtime(15, 30)), "minute") or []
    by: dict = {}
    for r in rows:
        ts = r["date"] if not isinstance(r["date"], str) else datetime.fromisoformat(r["date"])
        d = ts.date()
        if d >= day or d in SPECIAL_SESSIONS:
            continue
        by.setdefault(d, []).append((float(r["high"]), float(r["low"]), float(r["close"])))
    out = []
    for d in sorted(by)[-n:]:
        bars = by[d]
        out.append((max(b[0] for b in bars), min(b[1] for b in bars), bars[-1][2]))
    return out


def forward_plan(day: date) -> Optional[dict]:
    """The builder forward run of `day` (07:05): {last_daily, pending {id: [[symbol, side, rank]]}, trades {id: [...]}}
    or None when it has not run."""
    import gzip
    import json
    try:
        import builder
        f = builder.default_root() / "forward" / "work" / f"forward_{day.strftime('%Y%m%d')}.json.gz"
        if not f.exists():
            return None
        with gzip.open(f, "rt") as fh:
            return json.load(fh)
    except Exception as exc:
        logger.warning("[bld_promoted] forward plan unreadable: {}", exc)
        return None


def watch_plan(day: date) -> Optional[dict]:
    """The watchlist forward family's run of `day` (same 07:05 job, <root>/forward_watch), same layout."""
    import gzip
    import json
    try:
        import builder
        f = builder.default_root() / builder.WATCH_DIR / "work" / f"forward_{day.strftime('%Y%m%d')}.json.gz"
        if not f.exists():
            return None
        with gzip.open(f, "rt") as fh:
            return json.load(fh)
    except Exception as exc:
        logger.warning("[bld_promoted] watchlist plan unreadable: {}", exc)
        return None


def bench_plan(day: date) -> Optional[dict]:
    """The bench forward family's run of `day` (same 07:05 job, <root>/forward_bench), same layout."""
    import gzip
    import json
    try:
        import builder
        f = builder.default_root() / builder.BENCH_DIR / "work" / f"forward_{day.strftime('%Y%m%d')}.json.gz"
        if not f.exists():
            return None
        with gzip.open(f, "rt") as fh:
            return json.load(fh)
    except Exception as exc:
        logger.warning("[bld_promoted] bench plan unreadable: {}", exc)
        return None


def plan_for(tier: str, day: date) -> Optional[dict]:
    if tier == "bench":
        return bench_plan(day)
    return watch_plan(day) if tier == "watchlist" else forward_plan(day)


def fair_order(rules: list, plan_of) -> list:
    """The day's entries of every strategy, taken in turns: each strategy's 1st entry, then each one's 2nd, ... (each
    strategy keeps its own order). A gross cap that binds is then shared across the strategies instead of going to
    the first ones in the registry. [(rule, cand, symbol, side, rank)]."""
    plans = [(r, c, list(plan_of(r, c))) for r, c in rules]
    out = []
    for i in range(max((len(p) for _r, _c, p in plans), default=0)):
        for r, c, p in plans:
            if i < len(p):
                out.append((r, c) + tuple(p[i]))
    return out


TIER_RANK = {"promoted": 0, "watchlist": 1, "bench": 2}


def tier_first(entries: list) -> list:
    """With one position per stock, a higher tier must claim a stock first: fair_order's turns, stably re-sorted so
    every promoted entry precedes every watchlist one, then bench (turns kept within a tier). Off = unchanged."""
    if not one_per_symbol():
        return entries
    return sorted(entries, key=lambda e: TIER_RANK.get(tier_of(e[0]), 9))


def _prev_td(d: date) -> date:
    x = d - timedelta(days=1)
    while not is_trading_day(x):
        x -= timedelta(days=1)
    return x


# ── the agent ────────────────────────────────────────────────────────────────
@dataclass
class _Inputs:
    gaps: dict
    nifty_gap: Optional[float]
    opens: dict


class BuilderPromotedAgent(ValidatedAgent):
    name = "bld_promoted"
    product = "MIS"
    SETTING = "builder_promoted"             # settings.validated_builder_promoted_enabled (default off)
    COST_KIND = None                         # ledger trade_cost NSE MIS = equity_mis, the builder's cost kind
    LAB_ID = "builder/promoted"
    VERSION = "builder-promoted/v1"
    # Its fingerprint follows the builder engine (every engine change moves it, VERSION stays): the shadow registry
    # keeps one frozen shadow per fingerprint (shadow_registry.agent_spec) instead of a config drift error.
    SHADOW_PER_FINGERPRINT = True
    LAB_FINGERPRINT = LAB_FINGERPRINT
    LAB_EXPECTATION = {"source": "the builder registry's promoted records (VALIDATION + FINAL references per strategy)",
                       "live_only_guards": {"corporate_action": "a price-adjusting corporate action on the day "
                                                                "excludes the symbol",
                                            "gross_cap": "VALIDATED_BUILDER_PROMOTED_MAX_GROSS over all strategies",
                                            "ex_date": EX_DATE_GUARD}}

    def __init__(self) -> None:
        super().__init__()
        self.last_rules: list[dict] = []

    def daily_loss_limit(self) -> float:
        return float(getattr(settings, "validated_builder_promoted_daily_loss", 0.0) or 0.0)

    def dd_limit(self) -> float:
        return float(getattr(settings, "validated_builder_promoted_dd_kill", 0.0) or 0.0)

    def _ledger_extra(self, pos: ValidatedPosition, exit_px: float) -> dict:
        return {"rule": pos.meta.get("rule"), "tier": tier_of(pos.meta), "gap": pos.meta.get("gap"), "exit_reason": pos.meta.get("exit_reason"),
                "deadline_min": pos.meta.get("deadline_min"),
                "opened": pos.opened}       # entry time: a per-fingerprint shadow copies only trades opened in it

    def _stock_qty(self, r: dict, c: G.Candidate, side: int, px: float) -> int:
        """Shares of one stock trade: the candidate's size regime (promoted), or the watchlist tier's fixed Rs per
        trade (VALIDATED_BUILDER_WATCHLIST_TRADE_RS), times the agent scale."""
        if tier_of(r) in SMALL_TIERS:
            rs = float(getattr(settings, f"validated_builder_{tier_of(r)}_trade_rs", 100_000.0) or 100_000.0)
            return max(1, int(rs * self._scale() // float(px)))
        return max(1, int(trade_qty(c, side, px) * self._scale()))

    def _index_qty(self, esym: str) -> int:
        """Index futures: the engine's one lot (sim.LOT_SIZES, every tier) times the agent scale."""
        from stratlab import sim
        return max(1, int(sim.LOT_SIZES[esym] * self._scale()))

    def overnight_holdings(self) -> dict[tuple[str, str], int]:
        """The 15:15 square-off must leave an open position to its own exit (a bracket rule exits at the 15:15 bar
        open, read at 15:16); listed like an overnight holding until the exit books it."""
        out: dict[tuple[str, str], int] = {}
        for p in self._positions.values():
            k = (p.symbol, p.product)
            out[k] = out.get(k, 0) + p.qty * (1 if p.side == "BUY" else -1)
        return out

    # ── one position per stock (VALIDATED_BUILDER_ONE_PER_SYMBOL) ──
    def _own_stock_positions(self) -> list:
        """The builder's open STOCK positions (index futures at the index level and option legs are not stocks)."""
        return [p for p in self._positions.values()
                if self._still_open(p) and not p.meta.get("index") and p.meta.get("kind") != "option"]

    def _held_syms(self, product: Optional[str] = None) -> set:
        """Stocks with an open builder position (any rule, tier or side): no second position opens in them.
        Index futures (NIFTY / BANKNIFTY at the index level) and option legs are not stocks and are left out.
        A stock split_short, ban_short, rights_short or ipo_short is short in counts as held whatever the switch says.
        product: the product row the new entry would use; under the scope "product" (one_per_symbol_scope) only the
        builder's positions in that row count. Under the default scope "all" it is ignored."""
        from agents.strategy_agents import ALL_AGENTS
        shorts = set()                                   # their shorts share the broker's one MIS row per stock: never netted
        for k in ("split_short", "ban_short", "rights_short", "ipo_short"):
            if ALL_AGENTS.get(k) is not None:
                shorts |= {p.symbol for p in ALL_AGENTS[k].positions()}
        if not one_per_symbol():
            return shorts
        own = self._own_stock_positions()
        if product and one_per_symbol_scope() == "product":
            own = [p for p in own if (p.product or "MIS") == product]
        return shorts | {p.symbol for p in own}

    def _blocked_text(self, r: dict, sym: str) -> str:
        """Log text of a pick refused as symbol_held: the pick's tier and rule, and what holds the stock."""
        try:
            own = sorted((p for p in self._own_stock_positions() if p.symbol == sym),
                         key=lambda p: TIER_RANK.get(tier_of(p.meta), 9))
            who = (f"{tier_of(own[0].meta)} {own[0].meta.get('kind') or 'gap'} {own[0].meta.get('rule')}" if own
                   else "another agent's short")
            return f"{sym} ({tier_of(r)} {r.get('id')} <- {who})"
        except Exception:                                 # log text only: never in the way of the entries
            return str(sym)

    @staticmethod
    def _log_blocked(stage: str, blocked: list) -> None:
        """One log line naming the picks refused because the stock was already held (the skip itself is not logged
        pick by pick), so the cost of the one-position-per-stock rule can be read from the log."""
        if blocked:
            logger.info("[bld_promoted] {} picks refused, stock already held: {}{}", stage, "; ".join(blocked[:12]),
                        "" if len(blocked) <= 12 else f"; +{len(blocked) - 12} more")

    async def drop_duplicates(self, today: date) -> list[str]:
        """Close every extra open position in a stock that holds more than one (left from before the one-per-stock
        rule): the keeper is the best tier (promoted, watchlist, bench), then the oldest, then the higher rank; the
        others close at today's open (else the LTP) as a RECONCILE exit. Returns the closed 'rule:symbol' keys."""
        if not one_per_symbol():
            return []
        by_row = one_per_symbol_scope() == "product"     # then only positions in the same product row are duplicates
        by_sym: dict[tuple, list] = {}
        for p in self._own_stock_positions():
            by_sym.setdefault((p.symbol, (p.product or "MIS") if by_row else ""), []).append(p)
        dups = {k: ps for k, ps in by_sym.items() if len(ps) > 1}
        if not dups:
            return []
        q = await asyncio.to_thread(VD.quotes, [f"NSE:{s}" for s in sorted({k[0] for k in dups})])
        closed = []
        for (sym, _row), ps in sorted(dups.items()):
            ps.sort(key=lambda p: (TIER_RANK.get(tier_of(p.meta), 9), str(p.meta.get("day") or ""),
                                   -float(p.meta.get("rank") or 0.0)))
            qs = q.get(sym) or {}
            px = float(qs.get("open") or 0) or float(qs.get("ltp") or 0)
            if px <= 0:
                self._skip(sym, "duplicate_no_price")
                continue
            for pos in ps[1:]:
                pos.meta["exit_reason"] = f"duplicate: {sym} kept by {ps[0].meta.get('rule')}"
                back = "SELL" if pos.side == "BUY" else "BUY"
                _oid, fill = paper_fill_at(sym, "NSE", back, pos.qty, pos.product or "CNC", round(px, 2), TAG,
                                           "RECONCILE")
                self._close(pos, fill, f"{pos.meta.get('rule')}: {pos.meta['exit_reason']}")
                self._log("entry", sym, "closed", pos.meta["exit_reason"])
                closed.append(f"{pos.meta.get('rule')}:{sym}")
        if closed:
            self._save_book()
            logger.info("[bld_promoted] closed {} duplicate position(s): {}", len(closed), ", ".join(closed))
        return closed

    async def _swing_all(self, today: date, sw_p: list, sw_w: list, sw_b: list, out: dict) -> None:
        """The 09:15 swing pass of all tiers into out["swing" / "swing_watchlist" / "swing_bench"]."""
        tiers = [(t, rs, k) for t, rs, k in (("promoted", sw_p, "swing"), ("watchlist", sw_w, "swing_watchlist"),
                                            ("bench", sw_b, "swing_bench"))
                 if rs or (t != "promoted" and any(p.meta.get("kind") == "swing" and tier_of(p.meta) == t
                                                   for p in self._positions.values()))]
        # every tier's swing exits first (each follows its engine trade), then leftover duplicates close, then the
        # entries tier by tier: a position closing at this open never blocks its same-open replacement
        for t, rs, k in tiers:
            out[k] = await self._swing(today, rs, tier=t, phase="exits")
        try:
            dropped = await self.drop_duplicates(today)
            if dropped:
                out["duplicates_closed"] = dropped
        except Exception as exc:
            self._error("drop duplicates", exc)
        for t, rs, k in tiers:
            if rs and not out[k].get("reason"):            # the exits pass already logged a missing plan
                e = await self._swing(today, rs, tier=t, phase="entries")
                for kk in ("entered", "skipped"):
                    out[k].setdefault(kk, {} if kk == "skipped" else [])
                    if kk == "skipped":
                        out[k][kk].update(e.get(kk) or {})
                    else:
                        out[k][kk] += e.get(kk) or []
                if e.get("reason") and not out[k].get("reason"):
                    out[k]["reason"] = e["reason"]

    # ── 09:15:05 entry ──
    @serialized
    async def enter(self, now: Optional[datetime] = None) -> dict:
        now = now or self._now()
        today = now.date()
        out = {"day": today.isoformat(), "entered": [], "skipped": {}}
        if not is_trading_day(today) or today in SPECIAL_SESSIONS:
            return out
        if self.done_today("entry"):
            return out
        block = self.entry_block_reason()
        if block:
            self._skip("*", block)
            out["reason"] = block
            return out
        rules = await asyncio.to_thread(all_rules)
        paused = paused_ids()
        for r in rules:
            r["paused"] = r.get("id") in paused
        self.last_rules = [{k: r.get(k) for k in ("id", "ok", "why", "universe", "paused", "tier")} for r in rules]
        live = [r for r in rules if r.get("ok") and not r["paused"]]
        swing = [r for r in live if is_daily_plan(G.Candidate.from_json(r["cand"]))]
        # option rules trade at 15:24 (trade_options), minute / prev_eod rules from 09:16 (enter_minute)
        live = [r for r in live if is_gap_rule(G.Candidate.from_json(r["cand"]))]
        sw_p = [r for r in swing if tier_of(r) == "promoted"]
        sw_w = [r for r in swing if tier_of(r) == "watchlist"]
        sw_b = [r for r in swing if tier_of(r) == "bench"]
        await self._swing_all(today, sw_p, sw_w, sw_b, out)
        if not live:
            self.mark_done("entry")
            out["reason"] = "no supported promoted strategy"
            return out
        labels = await asyncio.to_thread(market_labels, today)
        want = int(_prev_td(today).strftime("%Y%m%d"))
        have = label_day_for(int(today.strftime("%Y%m%d")), labels)
        if have != want:
            # the market type must be the PREVIOUS session's (the NSE archive and the minute store refresh apart)
            self.mark_done("entry")
            out["reason"] = f"data unavailable: market label for {want} missing (newest {have or 'none'})"
            self._skip("*", "market_label_stale")
            self._log("entry", "*", "info", out["reason"])
            return out
        mtype = regime_for(int(today.strftime("%Y%m%d")), labels)
        live = [r for r in live if G.Candidate.from_json(r["cand"]).mtype == mtype]
        out["market_type"] = mtype
        if not live:
            self.mark_done("entry")
            out["reason"] = f"no promoted strategy for market type {mtype or 'unknown'}"
            self._log("entry", "*", "info", out["reason"])
            return out
        names_of = {r["id"]: universe_names(r) for r in live}
        allnames = sorted({s for v in names_of.values() for s in v})
        pcs = await asyncio.to_thread(prev_closes, allnames + [NIFTY_KEY], today)
        q = await asyncio.to_thread(VD.quotes, [f"NSE:{s}" for s in allnames] + ["NSE:NIFTY 50"])
        opens = {s: float((q.get(s) or {}).get("open") or 0) for s in allnames}
        gaps = {s: opens[s] / pcs[s] - 1.0 for s in allnames if opens.get(s, 0) > 0 and pcs.get(s, 0) > 0}
        n_open = float((q.get("NIFTY 50") or {}).get("open") or 0)
        n_pc = pcs.get(NIFTY_KEY) or 0
        nifty_gap = n_open / n_pc - 1.0 if n_open > 0 and n_pc > 0 else None
        excluded = {s for s in allnames if VD.price_adjusting_actions(s, today)}
        ex_gaps = {s: opens[s] / x - 1.0 if x else None for s, x in ex_date_closes(sorted(gaps), today, pcs).items()}
        told: set = set()

        def plan_of(r, c):
            drop = payout_picks(c, gaps, ex_gaps, nifty_gap, names_of[r["id"]]) - excluded
            for s in sorted(drop):
                out["skipped"][f"{r['id']}:{s}"] = "ex_date"
                g = "of an amount not stated" if ex_gaps[s] is None else f"without it: {ex_gaps[s] * 100:+.2f}%"
                self._skip(s, f"ex_date: gap {gaps[s] * 100:+.2f}% with a payout today, {g}", log=s not in told)
                told.add(s)
            return plan_rule(c, gaps, nifty_gap, names_of[r["id"]], excluded | drop)
        cap = float(getattr(settings, "validated_builder_promoted_max_gross", 5_000_000.0)) * self._scale()
        gross = sum(p.entry_px * p.qty for p in self._positions.values())
        held_syms = self._held_syms("MIS")
        blocked = []
        for r, c, sym, side, rank in tier_first(fair_order(
                [(r, G.Candidate.from_json(r["cand"])) for r in live], plan_of)):
                px = opens[sym]
                if sym in held_syms:
                    out["skipped"][f"{r['id']}:{sym}"] = "symbol_held"
                    self._skip(sym, "symbol_held", log=False)
                    blocked.append(self._blocked_text(r, sym))
                    continue
                qty = self._stock_qty(r, c, side, px)
                if gross + qty * px > cap:
                    out["skipped"][f"{r['id']}:{sym}"] = "gross_cap"
                    self._skip(sym, "gross_cap", log=False)
                    continue
                side_s = "BUY" if side > 0 else "SELL"
                try:
                    from sebi_compliance import sebi_compliance
                    ok, _algo, why = sebi_compliance.pre_order_check(
                        strategy=self.name, symbol=sym, exchange="NSE", transaction_type=side_s, quantity=qty,
                        order_type="MARKET", price_at_signal=px, signal_source=f"validated:{r['id']}",
                        regime=mtype or "n/a")
                    if not ok:
                        out["skipped"][f"{r['id']}:{sym}"] = f"sebi: {why}"
                        self._skip(sym, f"sebi: {why}", log=False)
                        continue
                    oid, fill = paper_fill_at(sym, "NSE", side_s, qty, "MIS", px, TAG, "AUCTION")
                    sebi_compliance.record_order_id(self.name, sym, oid)
                except Exception as exc:
                    self._error(f"entry {sym}", exc)
                    continue
                pt = PlannedTrade(symbol=sym, side=side, qty=qty, entry_ref=px, entry_t="09:15",
                                  exit_t=c.exit[0], key=r["id"])
                self._open(pt, "MIS", "NSE", fill, oid,
                           meta={"rule": r["id"], "tier": tier_of(r), "gap": round(gaps[sym], 6), "rank": round(rank, 6),
                                 "cand": r["cand"], "deadline_min": exit_deadline_min(c), "day": today.isoformat(),
                                 **touch_of(q.get(sym), side_s, px)})     # what a real order sent now would pay
                gross += qty * px
                if one_per_symbol():
                    held_syms.add(sym)
                out["entered"].append(f"{r['id']}:{sym}")
        self.mark_done("entry")
        self._save_book()
        logger.info("[bld_promoted] {} entries ({} market): {} strategies, {} skipped{}", len(out["entered"]),
                    mtype, len(live), len(out["skipped"]), why_text(out["skipped"]))
        self._log_blocked("09:15", blocked)
        return out

    # ── all day (09:16 .. 14:35): minute / idx_minute rules on today's bars, prev_eod rules from the forward plan ──
    @serialized
    async def enter_minute(self, now: Optional[datetime] = None) -> dict:
        """Every minute rule whose entry minute (BL.LIVE_ENTRIES: 09:15 09:20 09:30 09:45 11:00 14:30) has just passed:
        the engine's own decision on the live panel (stratlab.builder_live.minute_signal: the forward plan's minute
        history + today's bars cut at the entry minute) or, for prev_eod rules, the forward plan's pending list; the
        previous session's market type; the engine's order, MAX_PER_DAY (one for an index rule) after the live
        guards (no entry bar, corporate action, already held); entry at the entry bar's open; exit = exit_due (the
        engine's minute walk). Each entry minute runs once a day (done flag), never later than MINUTE_LATE."""
        now = now or self._now()
        today = now.date()
        mins = now.hour * 60 + now.minute
        out = {"day": today.isoformat(), "entered": [], "skipped": {}}
        if not is_trading_day(today) or today in SPECIAL_SESSIONS:
            return out
        due = [e for e in BL.LIVE_ENTRIES if G.ENTRY_ALL[e] < mins <= G.ENTRY_ALL[e] + MINUTE_LATE
               and not self.done_today(f"minute_{e}")]
        if not due:
            return out
        out["entries"] = due

        def done_all():
            for e in due:
                self.mark_done(f"minute_{e}")
        block = self.entry_block_reason()
        if block:
            self._skip("*", block, stage="minute")
            out["reason"] = block
            done_all()
            return out
        rules = await asyncio.to_thread(all_rules)
        paused = paused_ids()
        todo = []
        for r in rules:
            if not r.get("ok") or r.get("id") in paused:
                continue
            c = G.Candidate.from_json(r["cand"])
            if is_minute_rule(c) and c.entry in due:
                todo.append((r, c))
        if not todo:
            out["reason"] = "no unpaused all-day rule for these entry minutes"
            self._note_minute(due, out["reason"])
            done_all()
            return out
        d = int(today.strftime("%Y%m%d"))
        want = int(_prev_td(today).strftime("%Y%m%d"))
        labels = await asyncio.to_thread(market_labels, today)
        if label_day_for(d, labels) != want:
            out["reason"] = f"data unavailable: market label for {want} missing"
            self._skip("*", "market_label_stale", stage="minute")
            done_all()
            return out
        mtype = regime_for(d, labels)
        out["market_type"] = mtype
        other = len(todo)
        todo = [(r, c) for r, c in todo if c.mtype == mtype]
        if not todo:
            # a rule trades only in its own market type (the engine's decision): say so, never return silently
            out["reason"] = f"no unpaused all-day rule for the {mtype} market ({other} for other market types)"
            self._skip("*", f"no_rule_for_market:{mtype}", stage="minute", log=False)
            self._note_minute(due, out["reason"])
            done_all()
            return out
        plans = {}
        for tier in sorted({tier_of(r) for r, _c in todo}):
            plans[tier] = await asyncio.to_thread(plan_for, tier, today)
        inputs, need = {}, set()
        for r, c in todo:
            p = plans.get(tier_of(r))
            if p is None or p.get("last_daily") != want:
                out["skipped"][r["id"]] = "forward plan unavailable"
                self._skip("*", "minute_plan_unavailable", stage="minute", log=False)
                continue
            if c.grid == "prev_eod":
                pend = (p.get("pending") or {}).get(r["id"])
                if not isinstance(pend, list):
                    out["skipped"][r["id"]] = "no pending list"
                    continue
                inputs[r["id"]] = ("pending", pend)
                need |= {x[0] for x in pend}
                continue
            h = p.get("minute_hist")
            if not h or not h.get("cal") or int(h["cal"][-1]) != want:
                out["skipped"][r["id"]] = "minute history unavailable"
                self._skip("*", "minute_history_unavailable", stage="minute", log=False)
                continue
            names = universe_names(r) if c.grid == "minute" else None
            have = set(h["syms"])
            inputs[r["id"]] = ("hist", (h, names))
            need |= set(BL.INDEX_ROWS.values()) & have
            if c.grid == "minute":
                need |= (set(names) & have) if names else {x for x in have if not x.startswith("_")}
        if not inputs:
            out["reason"] = "no rule had its inputs: " + ", ".join(sorted(set(out["skipped"].values())))[:200]
            self._note_minute(due, out["reason"])
            done_all()
            return out
        bars = await asyncio.to_thread(day_minutes_many, sorted(need), today)
        pcs = await asyncio.to_thread(prev_closes, sorted(need), today)
        excluded = {x for x in need if not x.startswith("_") and VD.price_adjusting_actions(x, today)}
        ex_pcs = ex_date_closes(sorted(x for x in need if not x.startswith("_")), today, pcs)
        told: set = set()
        cache: dict = {}

        def fields(psym: str, cut: int):
            if (psym, cut) not in cache:
                b = bars.get(psym)
                cache[(psym, cut)] = BL.today_fields(b, pcs.get(psym), d, cut) if b is not None else None
            return cache[(psym, cut)]

        def held(rid: str, esym: str) -> bool:
            return any(p.meta.get("rule") == rid and p.meta.get("esym", p.symbol) == esym
                       for p in self._positions.values() if self._still_open(p))

        def plan_of(r, c):
            kind, x = inputs[r["id"]]
            cut = G.ENTRY_ALL[c.entry]
            if kind == "pending":
                cands = x
            else:
                h, names = x
                today_cols = {s: f for s in h["syms"] if s in need for f in [fields(s, cut)] if f is not None}
                try:
                    cands = BL.minute_signal(c, h, today_cols, d, names)
                    if any(x[0] in ex_pcs for x in cands):
                        # an ex-date share stays only when the rule picks it from the close without the payout too
                        cols = {s: {**f, "pc": ex_pcs[s] or float("nan")} if s in ex_pcs else f
                                for s, f in today_cols.items()}
                        real = {(x[0], x[1]) for x in BL.minute_signal(c, h, cols, d, names)}
                        for s in [x[0] for x in cands if x[0] in ex_pcs and (x[0], x[1]) not in real]:
                            out["skipped"][f"{r['id']}:{s}"] = "ex_date"
                            self._skip(s, "ex_date: no signal without today's payout", "minute", log=s not in told)
                            told.add(s)
                        cands = [x for x in cands if x[0] not in ex_pcs or (x[0], x[1]) in real]
                except Exception as exc:          # a block needing data the live panel does not carry
                    out["skipped"][r["id"]] = f"block {c.block}: {type(exc).__name__}"
                    self._skip("*", f"minute_block_unavailable:{c.block}", stage="minute", log=False)
                    return []
            picks = []
            for sym, side, rank in cands:
                psym = BL.INDEX_ROWS.get(sym, sym)
                if psym in excluded or held(r["id"], sym):
                    continue
                f = fields(psym, cut)
                px = (f or {}).get(c.entry)
                if px is None or not np.isfinite(px) or px <= 0:
                    continue
                picks.append((sym, int(side), float(rank)))
                if len(picks) >= (1 if c.single else BE.MAX_PER_DAY):
                    break
            return picks

        cap = float(getattr(settings, "validated_builder_promoted_max_gross", 5_000_000.0)) * self._scale()
        gross = sum(p.entry_px * p.qty for p in self._positions.values() if self._still_open(p))
        held_syms = self._held_syms("MIS")
        blocked = []
        from sebi_compliance import sebi_compliance
        picks = tier_first(fair_order([(r, c) for r, c in todo if r["id"] in inputs], plan_of))
        stocks = sorted({x[2] for x in picks if x[2] not in OPTION_UNDERLYINGS})
        # booked at the entry bar's open, decided a minute or two later: the quote only measures what an order pays now
        q = await asyncio.to_thread(VD.quotes, [f"NSE:{x}" for x in stocks]) if stocks else {}
        for r, c, esym, side, rank in picks:
            index = esym in OPTION_UNDERLYINGS
            sym = OPTION_UNDERLYINGS.get(esym, esym)
            key = f"{r['id']}:{esym}"
            if not index and sym in held_syms:
                out["skipped"][key] = "symbol_held"
                self._skip(sym, "symbol_held", stage="minute", log=False)
                blocked.append(self._blocked_text(r, sym))
                continue
            px = float(fields(BL.INDEX_ROWS.get(esym, esym), G.ENTRY_ALL[c.entry])[c.entry])
            side = 1 if side > 0 else -1
            qty = self._index_qty(esym) if index else self._stock_qty(r, c, side, px)
            if gross + qty * px > cap:
                out["skipped"][key] = "gross_cap"
                self._skip(sym, "gross_cap", stage="minute", log=False)
                continue
            side_s = "BUY" if side > 0 else "SELL"
            prod = "NRML" if index else "MIS"
            try:
                ok, _algo, why = sebi_compliance.pre_order_check(
                    strategy=self.name, symbol=sym, exchange="NSE", transaction_type=side_s, quantity=qty,
                    order_type="MARKET", price_at_signal=px, signal_source=f"validated:{r['id']}", regime=mtype or "n/a",
                    is_future=index)
                if not ok:
                    out["skipped"][key] = f"sebi: {why}"
                    self._skip(sym, f"sebi: {why}", stage="minute", log=False)
                    continue
                oid, fill = paper_fill_at(sym, "NSE", side_s, qty, prod, round(px, 2), TAG, "BAR_OPEN")
                sebi_compliance.record_order_id(self.name, sym, oid)
            except Exception as exc:
                self._error(f"minute entry {sym}", exc)
                continue
            pt = PlannedTrade(symbol=sym, side=side, qty=qty, entry_ref=px, entry_t=G.HHMM[c.entry],
                              exit_t=c.exit[0], key=r["id"])
            ck = BE.cost_kind(c, side)
            self._open(pt, prod, "NSE", fill, oid,
                       meta={"rule": r["id"], "tier": tier_of(r), "kind": "minute", "grid": c.grid,
                             "entry": c.entry, "rank": round(rank, 6), "cand": r["cand"], "esym": esym, "index": index,
                             "deadline_min": exit_deadline_min(c), "day": today.isoformat(), "cost_kind": ck,
                             **({"paper_only": "index futures at the index level, one lot (engine booking)"}
                                if index else touch_of(q.get(sym), side_s, px))})
            gross += qty * px
            if not index and one_per_symbol():
                held_syms.add(sym)
            out["entered"].append(key)
        done_all()
        self._save_book()
        logger.info("[bld_promoted] minute entries {}: {} entered, {} rules, {} skipped{}", ",".join(due),
                    len(out["entered"]), len(inputs), len(out["skipped"]), why_text(out["skipped"]))
        self._log_blocked("minute " + ",".join(due), blocked)
        return out

    def _note_minute(self, due: list, reason: str) -> None:
        """An entry minute that trades nothing says why (log + day_log), once per entry minute."""
        logger.info("[bld_promoted] minute entries {}: 0 entered - {}", ",".join(due), reason)
        self._log("minute", "*", "none", reason)

    # ── exits: each position at its rule's own exit (walk_session on the day's minute bars) ──
    @serialized
    async def exit_due(self, now: Optional[datetime] = None) -> list[str]:
        now = now or self._now()
        mins = now.hour * 60 + now.minute
        done = []
        for pos in list(self._positions.values()):
            if not self._still_open(pos) or pos.meta.get("kind") in ("swing", "option"):
                continue
            day = date.fromisoformat(pos.meta.get("day") or now.date().isoformat())
            c = G.Candidate.from_json(pos.meta["cand"])
            if day == now.date() and mins <= int(pos.meta.get("deadline_min", BE.SQUARE_MIN)):
                # before the deadline: a stop / target / signal exit the engine's walk has ALREADY reached on the
                # completed bars closes now, at the engine's own price (live trailing stops, 18 Dec 2026)
                if walk_of(c)[1] in EARLY_EXIT_KINDS:
                    walk = await self._walk_for(pos, c, day, quiet=True)
                    bars = await asyncio.to_thread(day_minutes, pos.symbol, day) if walk is not None else None
                    res = early_exit(bars, walk, mins, pos.sign, day, bool(pos.meta.get("index")))
                    if res is not None:
                        self._book_exit(pos, res[1], res[3], "CLOSE")
                        done.append(pos.symbol)
                continue
            bars = await asyncio.to_thread(day_minutes, pos.symbol, day)
            res = None
            walk = await self._walk_for(pos, c, day)
            if bars is not None and walk is not None:
                res = BE.walk_session(bars["tt"], bars["o"], bars["h"], bars["l"], bars["c"], bars["v"], pos.sign,
                                      walk, int(day.strftime("%Y%m%d")), index_tick=bool(pos.meta.get("index")))
            if res is None:
                q = await asyncio.to_thread(VD.quotes, [f"NSE:{pos.symbol}"])
                px = float((q.get(pos.symbol) or {}).get("ltp") or 0) or pos.entry_px
                self._deviation("no_minute_bars", pos.symbol, "exit at the LTP")
                reason, kind = "no_bars", "RECONCILE"
            else:
                _pin, px, _hm, reason = res
                kind = "CLOSE"
            self._book_exit(pos, px, reason, kind)
            done.append(pos.symbol)
        if done:
            self._save_book()
        return done

    def _book_exit(self, pos, px, reason: str, kind: str) -> None:
        pos.meta["exit_reason"] = reason
        back = "SELL" if pos.side == "BUY" else "BUY"
        _oid, fill = paper_fill_at(pos.symbol, "NSE", back, pos.qty, pos.product or "MIS", round(float(px), 2), TAG,
                                   kind)
        self._close(pos, fill, f"{pos.meta.get('rule')}: {reason}")

    async def _walk_for(self, pos, c: G.Candidate, day: date, quiet: bool = False):
        """The rule's walk tuple for this position; an ATR trail (builder/v5) is resolved once from the ATR(14) of the
        earlier sessions and kept in the position (meta "walk"), so the minute check does not refetch the history.
        None = no ATR history (the deadline pass then exits at the LTP as a deviation)."""
        walk = walk_of(c)
        if walk[1] not in G.ATR_KINDS:
            return walk
        if pos.meta.get("walk"):
            return tuple(pos.meta["walk"])
        prev = await asyncio.to_thread(prev_sessions_hlc, pos.symbol, day)
        walk = BE.atr_walk(walk, prev)
        if walk is None:
            if not quiet:
                self._deviation("no_atr_history", pos.symbol, "fewer than 15 earlier sessions: exit at the LTP")
            return None
        pos.meta["walk"] = list(walk)
        return walk

    def _close(self, pos, exit_px, note, kind="normal"):
        """The ledger cost of a position is its own booking: a swing / futures-agent short at FUTURES costs (the
        builder engine's cost_kind), everything else by its product (MIS / CNC)."""
        ck = (pos.meta or {}).get("cost_kind")
        if ck == "future":
            old = self.COST_KIND
            self.COST_KIND = "future"
            try:
                return super()._close(pos, exit_px, note, kind)
            finally:
                self.COST_KIND = old
        return super()._close(pos, exit_px, note, kind)

    # ── swing rules (daily grid, CNC longs): exits mirror the engine's own trade, entries its pending_daily ──
    async def _swing(self, today: date, rules: list, tier: str = "promoted", phase: str = "both") -> dict:
        """phase "exits": step 1 only; "entries": step 2 only; "both" (default): exits then entries."""
        res = {"entered": [], "exited": [], "skipped": {}}
        plan = await asyncio.to_thread(plan_for, tier, today)
        want = int(_prev_td(today).strftime("%Y%m%d"))
        if plan is None or plan.get("last_daily") != want:
            res["reason"] = (f"data unavailable: forward plan of {today} "
                             + ("missing" if plan is None else f"ends {plan.get('last_daily')}, not {want}"))
            self._skip("*", "swing_plan_unavailable")
            self._log("entry", "*", "info", res["reason"])
            return res
        trades = plan.get("trades") or {} if phase != "entries" else {}
        # 1) exits: each open swing position follows the engine's trade of the same rule, symbol and entry day
        for pos in (list(self._positions.values()) if phase != "entries" else []):
            if not self._still_open(pos) or pos.meta.get("kind") != "swing" or tier_of(pos.meta) != tier:
                continue
            if pos.meta.get("day") == today.isoformat():
                continue
            ed = int(date.fromisoformat(pos.meta["day"]).strftime("%Y%m%d"))
            esym = pos.meta.get("esym", pos.symbol)              # the engine's name (index rules: NIFTY / BANKNIFTY)
            tr = [t for t in trades.get(pos.meta.get("rule"), []) if t[1] == esym and int(t[2]) == ed]
            if tr and tr[0][-1] == "window_end":
                continue                                     # the engine still holds it
            if tr:
                px, reason, kind = float(tr[0][8]), f"{tr[0][-1]} on {tr[0][6]}", "CLOSE"
            else:
                q = await asyncio.to_thread(VD.quotes, [f"NSE:{pos.symbol}"])
                px = float((q.get(pos.symbol) or {}).get("ltp") or 0) or pos.entry_px
                reason, kind = "not in the engine's trades", "RECONCILE"
                self._deviation("swing_not_in_engine", pos.symbol, "exit at the LTP")
            pos.meta["exit_reason"] = reason
            back = "SELL" if pos.side == "BUY" else "BUY"
            _oid, fill = paper_fill_at(pos.symbol, "NSE", back, pos.qty, pos.product or "CNC", round(px, 2), TAG, kind)
            self._close(pos, fill, f"{pos.meta.get('rule')}: {reason}")
            res["exited"].append(pos.symbol)
        # 2) entries at today's open: the engine's pending entries (longs only: supported())
        todo = [(r, p) for r in rules for p in (plan.get("pending") or {}).get(r["id"]) or []
                if isinstance(p, list)] if phase != "exits" else []
        if todo:
            syms = sorted({OPTION_UNDERLYINGS.get(p[0], p[0]) for _r, p in todo})
            q = await asyncio.to_thread(VD.quotes, [f"NSE:{x}" for x in syms])
            cap = float(getattr(settings, "validated_builder_promoted_max_gross", 5_000_000.0)) * self._scale()
            gross = sum(p.entry_px * p.qty for p in self._positions.values() if self._still_open(p))
            held_syms = self._held_syms("CNC")
            from sebi_compliance import sebi_compliance
            for r, (esym, side, rank) in todo:
                index = esym in OPTION_UNDERLYINGS            # an index-futures rule: booked at the index level
                sym = OPTION_UNDERLYINGS.get(esym, esym)
                key = f"{r['id']}:{esym}"
                px = float((q.get(sym) or {}).get("open") or 0)
                if px <= 0:
                    res["skipped"][key] = "no open price"
                    continue
                side = 1 if int(side) > 0 else -1
                if not index and VD.price_adjusting_actions(sym, today):
                    res["skipped"][key] = "corporate action"
                    continue
                if any(p.meta.get("esym", p.symbol) == esym and p.meta.get("rule") == r["id"]
                       for p in self._positions.values() if self._still_open(p)):
                    res["skipped"][key] = "already held"
                    continue
                if not index and sym in held_syms:
                    res["skipped"][key] = "symbol_held"
                    self._skip(sym, "symbol_held", log=False)
                    continue
                c = G.Candidate.from_json(r["cand"])
                qty = self._index_qty(esym) if index else self._stock_qty(r, c, side, px)
                ck = BE.cost_kind(c, side)                  # equity_cnc (swing long) or future (shorts, futures agent)
                side_s = "BUY" if side > 0 else "SELL"
                if gross + qty * px > cap:
                    res["skipped"][key] = "gross_cap"
                    self._skip(sym, "gross_cap", log=False)
                    continue
                try:
                    ok, _algo, why = sebi_compliance.pre_order_check(
                        strategy=self.name, symbol=sym, exchange="NSE", transaction_type=side_s, quantity=qty,
                        order_type="MARKET", price_at_signal=px, signal_source=f"validated:{r['id']}", regime="n/a",
                        is_future=index)
                    if not ok:
                        res["skipped"][key] = f"sebi: {why}"
                        continue
                    prod = "NRML" if index else "CNC"
                    oid, fill = paper_fill_at(sym, "NSE", side_s, qty, prod, px, TAG, "AUCTION")
                    sebi_compliance.record_order_id(self.name, sym, oid)
                except Exception as exc:
                    self._error(f"swing entry {sym}", exc)
                    continue
                pt = PlannedTrade(symbol=sym, side=side, qty=qty, entry_ref=px, entry_t="09:15", exit_t=c.exit[0],
                                  key=r["id"])
                paper = ("index futures at the index level, one lot (engine booking)" if index else
                         "short at the stock price with futures costs (engine booking)")
                self._open(pt, prod, "NSE", fill, oid, overnight=True,
                           meta={"rule": r["id"], "tier": tier_of(r), "kind": "swing", "rank": round(float(rank), 6), "cand": r["cand"],
                                 "day": today.isoformat(), "cost_kind": ck, "esym": esym, "index": index,
                                 **({"paper_only": paper} if ck == "future" else {}),
                                 **({} if index else touch_of(q.get(sym), side_s, px))})
                gross += qty * px
                if not index and one_per_symbol():
                    held_syms.add(sym)
                res["entered"].append(key)
        self._save_book()
        logger.info("[bld_promoted] swing: {} entered, {} exited, {} skipped{}", len(res["entered"]),
                    len(res["exited"]), len(res["skipped"]), why_text(res["skipped"]))
        return res

    # ── option rules (NIFTY / BANKNIFTY, NRML): 15:24, the engine's decision for today from the forward plan ──
    def _option_groups(self) -> dict:
        out: dict = {}
        for p in self._positions.values():
            if (p.meta or {}).get("kind") == "option" and self._still_open(p):
                out.setdefault(p.group, []).append(p)
        return out

    @serialized
    async def trade_options(self, now: Optional[datetime] = None) -> dict:
        """Exits of the open option structures (always: the engine's exit, the expiry day, or a structure the engine
        does not hold), then the entries of the promoted option rules (the entry gates apply). Fills at the leg quotes
        (marketable: BUY at the ask, SELL at the bid); the engine fills at the session's EOD close. One structure per
        rule at a time; one action per rule per session (an exit today means no entry today), as the simulator."""
        now = now or self._now()
        today = now.date()
        out = {"day": today.isoformat(), "exited": [], "entered": [], "skipped": {}}
        if not is_trading_day(today) or today in SPECIAL_SESSIONS:
            return out
        want = int(_prev_td(today).strftime("%Y%m%d"))
        held_tiers = {tier_of(legs[0].meta) for legs in self._option_groups().values()}
        tiers = ("promoted",) + tuple(t for t, on in (("watchlist", watchlist_on()), ("bench", bench_on()))
                                      if on or t in held_tiers)
        steps_by, fresh_by = {}, {}
        for tier in tiers:
            plan = await asyncio.to_thread(plan_for, tier, today)
            fresh_by[tier] = plan is not None and plan.get("last_daily") == want
            steps_by[tier] = ((plan or {}).get("options") or {}) if fresh_by[tier] else {}
            if not fresh_by[tier]:
                key = "plan" if tier == "promoted" else f"plan_{tier}"
                out[key] = "missing" if plan is None else f"ends {plan.get('last_daily')}, not {want}"
        # 1) exits
        closed_rules = set()
        for gid, legs in self._option_groups().items():
            m = legs[0].meta
            t = tier_of(m)
            reason = option_exit_reason(steps_by.get(t, {}).get(m.get("rule")) if fresh_by.get(t) else None,
                                        m.get("entry_date", ""),
                                        m.get("expiry", today.isoformat()), today)
            if reason is None:
                continue
            if reason == "expiry":
                # settled at intrinsic against the expiry fixing after the close (settle_due), as the engine
                # settles an expiry exit at the final settlement price - never at an intraday quote
                closed_rules.add(m.get("rule"))
                continue
            ok = await self._close_option_group(gid, legs, reason, today)
            if ok:
                out["exited"].append(f"{m.get('rule')}:{gid}:{reason}")
                closed_rules.add(m.get("rule"))
        if self.done_today("options_entry"):
            return out
        if not any(fresh_by.values()):
            self._skip("*", "options_plan_unavailable", stage="options")
            self._log("options", "*", "info", f"forward plan {out.get('plan')}: no option entries today")
            self.mark_done("options_entry")
            return out
        block = self.entry_block_reason()
        if block:
            out["reason"] = block
            self.mark_done("options_entry")
            return out
        rules = await asyncio.to_thread(all_rules)
        paused = paused_ids()
        held_rules = {legs[0].meta.get("rule") for legs in self._option_groups().values()}
        for r in rules:
            if not r.get("ok") or r.get("id") in paused:
                continue
            c = G.Candidate.from_json(r["cand"])
            if not is_option(c):
                continue
            if not fresh_by.get(tier_of(r)):
                continue
            st = steps_by.get(tier_of(r), {}).get(r["id"])
            ent = (st or {}).get("entry") if isinstance(st, dict) else None
            if not ent:
                continue
            if r["id"] in held_rules or r["id"] in closed_rules:
                out["skipped"][r["id"]] = "position_open" if r["id"] in held_rules else "exited_today"
                continue
            res = await self._open_option(r, c, ent, today)
            if res.startswith("ok"):
                out["entered"].append(f"{r['id']}:{res[3:]}")
            else:
                out["skipped"][r["id"]] = res
        self.mark_done("options_entry")
        self._save_book()
        logger.info("[bld_promoted] options: {} exited, {} entered, {} skipped", len(out["exited"]),
                    len(out["entered"]), len(out["skipped"]))
        return out

    async def _open_option(self, r: dict, c: G.Candidate, ent: dict, today: date) -> str:
        import options_resolver as ORS
        from stratlab import builder_options as BO
        und = c.instrument
        exp = datetime.strptime(str(ent["expiry"]), "%Y%m%d").date()
        legs = [(str(t), float(k), int(sd)) for t, k, sd in ent["legs"]]
        contracts = [ORS.resolve_exact(und, exp, k, t) for t, k, _sd in legs]
        if any(x is None for x in contracts):
            return "no_contract"
        lot = int(contracts[0].lot_size or 0)
        if lot <= 0:
            return "no_lot_size"
        lq = await asyncio.to_thread(VD.quotes, [f"NFO:{x.tradingsymbol}" for x in contracts]
                                     + [f"NSE:{OPTION_UNDERLYINGS[und]}"])
        for x in contracts:
            q = (lq or {}).get(x.tradingsymbol) or {}
            if not (float(q.get("bid") or 0) > 0 and float(q.get("ask") or 0) > 0):
                return "no_data:leg_quote"
        fills = [float(lq[x.tradingsymbol]["ask" if sd > 0 else "bid"]) for x, (_t, _k, sd) in zip(contracts, legs)]
        spot = float(((lq or {}).get(OPTION_UNDERLYINGS[und]) or {}).get("ltp") or 0) or None
        cfg = BO.OPTION_SIZES.get(c.size) if c.size else None
        if cfg is None:
            lots, basis = 1, {"rule": "one_lot"}
        else:
            lots, basis = BO.option_lots(ent.get("structure") or c.structure.split(":")[0], legs, fills, lot, und,
                                         spot, cfg)
        if tier_of(r) in SMALL_TIERS:
            lots, basis = 1, {"rule": f"{tier_of(r)}_one_lot"}
        lots = max(1, int(lots * self._scale()))
        qty = lots * lot
        from sebi_compliance import sebi_compliance
        for (t, k, sd), x, f in zip(legs, contracts, fills):
            ok, _algo, why = sebi_compliance.pre_order_check(
                strategy=self.name, symbol=x.tradingsymbol, exchange="NFO", transaction_type="BUY" if sd > 0 else "SELL",
                quantity=qty, order_type="LIMIT", price_at_signal=f, signal_source=f"validated:{r['id']}", regime="n/a")
            if not ok:
                return f"sebi: {why}"
        gid = f"BLD-{r['id']}-{today.strftime('%Y%m%d')}"
        order = sorted(range(len(legs)), key=lambda i: 0 if legs[i][2] > 0 else 1)      # buys first, then sells
        filled: list[ValidatedPosition] = []
        for i in order:
            t, k, sd = legs[i]
            x = contracts[i]
            side_s = "BUY" if sd > 0 else "SELL"
            try:
                oid, fill = paper_marketable(x.tradingsymbol, "NFO", side_s, qty, "NRML", lq[x.tradingsymbol], TAG)
            except Exception as exc:
                self._error(f"option entry {x.tradingsymbol}", exc)
                self._unwind_option(filled, lq, "partial_structure")
                return "partial_structure" if filled else "order_failed"
            sebi_compliance.record_order_id(self.name, x.tradingsymbol, oid)
            pt = PlannedTrade(symbol=x.tradingsymbol, side=sd, qty=qty, entry_ref=fills[i], entry_t="15:24",
                              exit_t=str(ent.get("exit")), key=r["id"])
            filled.append(self._open(pt, "NRML", "NFO", fill, oid, overnight=True, group=gid,
                                     meta={"rule": r["id"], "tier": tier_of(r), "kind": "option", "cand": r["cand"], "leg": i, "opt": t,
                                           "strike": k, "underlying": und, "expiry": exp.isoformat(),
                                           "entry_date": today.isoformat(), "day": today.isoformat(), "lots": lots,
                                           "lot": lot, "sizing": basis, "structure": ent.get("structure")}))
        return f"ok:{gid}"

    def _unwind_option(self, filled: list, lq: dict, kind: str) -> None:
        for pos in filled:
            if not self._still_open(pos):
                continue
            back = "SELL" if pos.side == "BUY" else "BUY"
            try:
                _oid, fill = paper_marketable(pos.symbol, "NFO", back, pos.qty, "NRML", lq.get(pos.symbol) or {},
                                              f"{TAG}-UNWIND")
            except Exception as exc:
                self._error(f"unwind {pos.symbol}", exc)
                continue
            self._deviation(kind, pos.symbol, "unwound")
            self._close(pos, fill, f"{kind}: unwound", kind=kind)

    async def _close_option_group(self, gid: str, legs: list, reason: str, today: date) -> bool:
        """Close every leg of one structure before its expiry at the quote touch: the short legs are bought back
        first; the long (protective) legs are sold only once every short leg of the structure is closed, so a
        defined-risk structure never becomes a naked short. A leg without a two-sided quote (or a failed order)
        waits for the next run (15:27, then the next session); expiry is left to settle_due."""
        lq = await asyncio.to_thread(VD.quotes, [f"NFO:{p.symbol}" for p in legs])
        kind = "normal" if reason in ("hold", "manage") else reason
        shorts = [p for p in legs if p.side == "SELL"]
        longs = [p for p in legs if p.side == "BUY"]
        for group in (shorts, longs):
            if group is longs and any(self._still_open(p) for p in shorts):
                self._skip(gid, "wings_held:short_open", stage="options")
                return False
            for pos in group:
                if not self._still_open(pos):
                    continue
                q = (lq or {}).get(pos.symbol) or {}
                if not (float(q.get("bid") or 0) > 0 and float(q.get("ask") or 0) > 0):
                    self._skip(pos.symbol, "no_data:leg_quote", stage="options")
                    continue
                back = "SELL" if pos.side == "BUY" else "BUY"
                try:
                    _oid, fill = paper_marketable(pos.symbol, "NFO", back, pos.qty, "NRML", q, TAG)
                except Exception as exc:
                    self._error(f"option exit {pos.symbol}", exc)
                    continue
                if kind != "normal":
                    self._deviation(kind, pos.symbol, "the engine does not hold this structure: closed")
                pos.meta["exit_reason"] = reason
                self._close(pos, fill, f"{pos.meta.get('rule')}: {reason}", kind=kind)
        return not any(self._still_open(p) for p in legs)

    @serialized
    async def settle_due(self, now: Optional[datetime] = None) -> list[str]:
        """Settle every option structure whose expiry has passed its close (15:31 on the expiry day or later): each
        leg at its intrinsic value against the expiry fixing (mean of the underlying's 15:00-15:29 minute closes),
        fill kind SETTLEMENT. Never from a guessed price: without the candles it retries (every 10 minutes to 16:51
        and at restart); on the expiry day only the full 30-close window settles."""
        now = now or self._now()
        today = now.date()
        done = []
        for gid, legs in self._option_groups().items():
            exp = date.fromisoformat(legs[0].meta["expiry"])
            if exp > today or (exp == today and now.time().replace(tzinfo=None) < SETTLE_AFTER):
                continue
            if settings.trading_mode != "PAPER":
                self._skip("*", "live_mode_refused", stage="settle")
                return done
            und = legs[0].meta.get("underlying") or "NIFTY"
            try:
                closes = await asyncio.to_thread(expiry_fixing_closes, und, exp)
            except Exception as exc:
                self._error(f"settlement candles {und} {exp}", exc)
                closes = []
            if not closes or (len(closes) < FIX_N and exp >= today):
                self._skip(gid, f"settlement_pending: {len(closes)}/{FIX_N} closes", stage="settle")
                continue
            if len(closes) < FIX_N:
                self._deviation("partial_settle_window", gid, f"{len(closes)}/{FIX_N} closes")
            S = float(np.mean(closes))
            for pos in legs:
                if not self._still_open(pos):
                    continue
                k = float(pos.meta["strike"])
                iv = round(max(0.0, S - k) if pos.meta.get("opt") == "CE" else max(0.0, k - S), 2)
                back = "SELL" if pos.side == "BUY" else "BUY"
                _oid, fill = paper_fill_at(pos.symbol, "NFO", back, pos.qty, "NRML", iv, TAG, "SETTLEMENT")
                pos.meta["exit_reason"] = "expiry"
                self._close(pos, iv, f"{pos.meta.get('rule')}: expiry settle S={S:.2f}")
            done.append(gid)
        if done:
            self._save_book()
        return done

    async def catch_up(self, now: Optional[datetime] = None) -> dict:
        now = now or self._now()
        self.auto_start(now.date())
        return {"exited": await self.exit_due(now), "settled": await self.settle_due(now)}

    # ── status ──
    def rule_stats(self) -> dict:
        by: dict = {}
        for r in self.ledger_rows():
            k = r.get("rule") or "?"
            s = by.setdefault(k, {"n": 0, "net": 0.0, "wins": 0})
            s["n"] += 1
            s["net"] = round(s["net"] + float(r.get("net", 0)), 2)
            s["wins"] += float(r.get("net", 0)) > 0
        return by

    def live_readiness(self) -> dict:
        st = self.live_stats()
        ok = st.get("n", 0) >= 100 and st.get("net", 0) > 0 and (st.get("pf") or 0) >= 1.15
        return {"criterion": ">= 100 trades, net > 0 and PF >= 1.15 (all promoted strategies together); each "
                             "strategy is also judged by the builder's own forward family",
                "ready": bool(ok), "never_switches_to_live": True}

    def get_status(self) -> dict:
        st = super().get_status()
        st["rules"] = self.last_rules
        st["rule_stats"] = self.rule_stats()
        st["max_gross"] = float(getattr(settings, "validated_builder_promoted_max_gross", 5_000_000.0)) * self._scale()
        return st
