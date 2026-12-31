"""
agents/validated_strangle.py — VRP-STRANGLE-016-WINGED (stratlab/options_vrp.py) as a PAPER agent.

Why this variant. The lab protocol (DISCOVERY H1/H2 screen + one FINAL look, dd/vrp/final_run/summary.txt) confirmed
both VRP-STRANGLE-016-NAKED and VRP-STRANGLE-016-WINGED; the task prefers the defined-risk one, so only WINGED is
traded. VRP-WINGED-HIGHVIX failed the screen (53 trades < 60) and is not implemented.

The tested rule, unchanged (the decision is made by the lab's own objects: options_replay.ShortStrangle built by
stratlab.options_vrp.BY_ID["VRP-STRANGLE-016-WINGED"].strategy(), options_replay.next_expiry / MarketView / bs):
  10:20  on the first trading day after each weekly NIFTY expiry (skip the week when fewer than 3 trading days remain
         after the entry day, up to and including the expiry), in the next weekly expiry (Thursday; Tuesday from
         2025-09-01; a holiday moves it to the previous trading day):
         SELL the CE and the PE whose Black-Scholes |delta| is closest to 0.16 (flat vol = India VIX previous close,
         spot = NIFTY at 10:20, r = 6.5 %, calendar time to 15:30 on expiry, 50-point grid) and
         BUY the CE at short CE + 400 and the PE at short PE − 400 (defined risk); 2 lots (75, 65 from 2025-12-31).
  hold   to expiry; no stop, no target, no adjustment. One structure at a time.
  settle at intrinsic against NIFTY's expiry close = the mean of the 15:00-15:29 minute closes (NSE's last-30-minute
         rule as the lab models it); booked to the ledger per leg at intrinsic value, with option round-trip costs.

Paper execution. Real NFO contracts from Kite's instrument master (exact expiry and strike; Kite's nearest listed
weekly expiry must equal the lab's expiry, else the week is skipped as expiry_mismatch). Wings are bought first at
the ask, then the shorts are sold at the bid (marketable LIMITs; never a partial structure). Product NRML, held
overnight: base_agent.overnight_hold_qty lists the legs, so the 15:15 MIS square-off never touches them.

What paper cannot tell us yet (the key unknown): the lab's credit is a flat-VIX Black-Scholes model (no skew; real
far-OTM wings are richer, so the real credit is likely lower). Every structure records model_credit next to the
real_credit it got, and live_readiness() requires real ≥ 80 % of model before anything else.
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import date, datetime, time as dtime, timedelta
from types import SimpleNamespace
from typing import Callable, Optional

from loguru import logger

import options_replay as OR
import validated_data as VD
from agents.validated_base import (ValidatedAgent, PlannedTrade, ValidatedPosition, fingerprint, paper_marketable,
                                   serialized)
from config import settings
from ist_clock import now_ist, is_trading_day
from stratlab import options_vrp as V

LAB_ID = "VRP-STRANGLE-016-WINGED"
SPEC = V.BY_ID[LAB_ID]
UNDERLYING = SPEC.underlying                    # "NIFTY"
SPOT_QUOTE = "NIFTY 50"
VIX_QUOTE = "INDIA VIX"
ENTRY_T = dtime(10, 20)
ENTRY_DEADLINE = dtime(10, 21)                  # a catch-up entry is allowed until 10:21:00 only (late_entry)
SETTLE_T = dtime(15, 31)
SETTLE_FROM, SETTLE_TO = OR.SETTLE_FROM, dtime(15, 29)
QUOTE_RETRY_GAPS_S = (10,)                      # one whole-batch retry, still inside the minute
SETTLE_N_CLOSES = 30                            # 15:00..15:29: the full window the lab averaged
SETTLE_ALERT_TD = 2                             # settlement pending this many trading days → status alert
NIFTY_50_TOKEN = 256265                         # fallbacks when the NSE instrument master has no row
INDIA_VIX_TOKEN = 264969

LAB_FINGERPRINT = fingerprint(
    OR.ShortStrangle, OR.MarketView, OR.next_expiry, OR._expiry_weekday, OR._adjust_back, OR.previous_trading_day,
    OR.trading_days_left, OR.bs, OR.bs_delta, OR.years_between, OR.fill_price, OR.haircut, OR._max_risk,
    OR.lot_size_on, OR.Replay._manage, V.OptSpec.strategy, V.OptSpec.margin,
    consts={"id": SPEC.id, "params": sorted(SPEC.params.items()), "lots": SPEC.lots, "LOT_SCHEDULE": V.LOT_SCHEDULE,
            "ELM_PCT": V.ELM_PCT, "OPT_FILL_MODEL": V.OPT_FILL_MODEL, "RISK_FREE": OR.RISK_FREE,
            "SETTLE_FROM": OR.SETTLE_FROM, "EXPIRY_CLOSE": OR.EXPIRY_CLOSE, "WEEKLY_SWITCH": OR.WEEKLY_SWITCH,
            "STRIKE_STEP": OR.STRIKE_STEP["NIFTY"], "SLIP_MIN": OR.SLIP_MIN_PTS["NIFTY"], "SLIP_PCT": OR.SLIP_PCT})


# ── pure decision functions (the parity target) ───────────────────────────────
@dataclass
class StranglePlan:
    entry: datetime
    expiry: date
    spot: float
    sigma: float
    lot: int
    qty: int
    legs: list                     # [(opt, strike, side ±1, model_px)] in the lab's order: S CE, S PE, B CE, B PE
    model_credit: float            # per unit, Σ −side·model_px (before the lab's fill haircut)
    lab_credit: float              # per unit, Σ −side·OR.fill_price(model_px): the lab's booked credit
    max_risk: float                # ₹, OR._max_risk on the lab fills (what the lab reports)
    margin_est: float              # ₹, SPEC.margin: max risk + ELM 2 % of spot notional
    lab_fills: list = field(default_factory=list)


def cycle_status(now: datetime, is_td: Callable[[date], bool], spec=None) -> tuple[Optional[date], str]:
    """(expiry, "") on a cycle day, else (None, reason): "weekend" / "not_cycle_day" / "short_week".
    Uses the lab strategy's own in_cycle (no spot or vol needed)."""
    if now.weekday() >= 5:
        return None, "weekend"
    strat = (spec or SPEC).strategy()
    exp = OR.next_expiry(UNDERLYING, now.date(), is_td, skip_today=True)
    view = OR.MarketView(UNDERLYING, now, 1.0, [], [], 0.1, exp, OR.STRIKE_STEP[UNDERLYING],
                         OR.years_between(now, exp), OR.RISK_FREE, is_td)
    in_cycle = getattr(strat, "in_cycle", None) or strat._scheduled       # options_r3.R3Strategy: _scheduled
    if in_cycle(view):
        return exp, ""
    return None, ("short_week" if _short_week(strat) else "not_cycle_day")


def _short_week(strat) -> bool:
    """The lab strategy skipped this cycle because too few trading days were left (ShortStrangle:
    skipped_short_weeks; options_r3.R3Strategy: skipped)."""
    return bool(getattr(strat, "skipped_short_weeks", None) or getattr(strat, "skipped", None))


def plan_strangle(now: datetime, spot: float, vix_prev_close: float, is_td: Callable[[date], bool], lots: int,
                  lot_size: Optional[int] = None, spec=None) -> tuple[Optional[StranglePlan], str]:
    """The lab's 10:20 decision (Replay's decision step with time_basis "calendar"), from spot and the previous
    VIX close. Returns (plan, "") or (None, reason)."""
    spec = spec or SPEC
    strat = spec.strategy()                     # ShortStrangle(10:20, expiry, 0.16, wings 400, weekly, min 3 days)
    if now.weekday() >= 5:
        return None, "weekend"
    if not spot or spot <= 0:
        return None, "no_data:spot"
    if not vix_prev_close or vix_prev_close <= 0:
        return None, "no_data:vix"
    exp = OR.next_expiry(UNDERLYING, now.date(), is_td, skip_today=True)
    view = OR.MarketView(UNDERLYING, now, float(spot), [], [], float(vix_prev_close) / 100.0, exp,
                         OR.STRIKE_STEP[UNDERLYING], OR.years_between(now, exp), OR.RISK_FREE, is_td)
    specs = strat.decide(view)
    if not specs:
        return None, ("short_week" if _short_week(strat) else "not_cycle_day")
    lot = int(lot_size or OR.lot_size_on(V.LOT_SCHEDULE, now.date()))
    qty = int(lots) * lot
    legs = [(s.opt, float(s.strike), int(s.side), OR.bs(view.spot, s.strike, view.T, view.sigma, s.opt, view.r))
            for s in specs]
    fills = [OR.fill_price(m, side, UNDERLYING) for _, _, side, m in legs]
    lab_credit = sum(-side * px for (_, _, side, _), px in zip(legs, fills))
    lab_legs = [OR.Leg(opt, k, side, px) for (opt, k, side, _), px in zip(legs, fills)]
    max_risk = round(OR._max_risk(lab_legs, lab_credit, qty), 2)
    margin = spec.margin(SimpleNamespace(spot_in=view.spot, qty=qty, max_risk=max_risk,
                                         entry_net=lab_credit))     # options_r3.R3Spec.margin reads entry_net
    return StranglePlan(entry=now, expiry=exp, spot=float(spot), sigma=view.sigma, lot=lot, qty=qty, legs=legs,
                        model_credit=round(sum(-side * m for _, _, side, m in legs), 4),
                        lab_credit=round(lab_credit, 4), max_risk=max_risk, margin_est=round(margin, 2),
                        lab_fills=fills), ""


def settle_strangle(legs, closes_from_1500: list[float]) -> tuple[float, list[float]]:
    """The lab's expiry settlement (options_replay.Replay._manage): S = mean of the closes stamped ≥ 15:00 on the
    expiry day; each leg at its intrinsic value against S."""
    S = sum(closes_from_1500) / len(closes_from_1500)
    return S, [max(0.0, S - k) if opt == "CE" else max(0.0, k - S) for opt, k, *_ in legs]


def max_structure_loss(legs_entry: list[tuple[str, float, int, float]], qty: int) -> float:
    """₹ worst expiry loss of the structure at its REAL fills (OR._max_risk), for the live-readiness check."""
    credit = sum(-side * px for _, _, side, px in legs_entry)
    return round(OR._max_risk([OR.Leg(o, k, s, px) for o, k, s, px in legs_entry], credit, qty), 2)


# ── Kite I/O (module level: tests patch these) ────────────────────────────────
STOP_TESTED = (1.0, 2.0, 3.0)                  # stratlab/regular_batch27.py STOPS: the only loss limits ever tested
STOP_UNTIL = dtime(15, 15)                      # the study's last bar on the expiry day (regular_batch9.OUT)
OWNER_CLOSE_FROM = dtime(9, 20)         # a requested close waits for the opening minutes' wide spreads to pass


def loss_limit_trigger(closes: list[list[tuple[int, float]]], signs: list[int], refs: list[float], x: float,
                       start: int, end: int, quote_px: Optional[list[float]] = None) -> Optional[int]:
    """The loss limit of stratlab/regular_batch27.py (regular_batch9.walk, `stop`) on a structure's own fills: the first
    completed bar minute m (start <= m < end) at whose close the structure's loss (every leg at its last close, at its
    entry price before its first bar; sign +1 = bought, -1 = sold) is >= x times the credit received -> m; -1 when only
    the live prices `quote_px` say so; else None. A structure opened for no credit has no limit."""
    credit = -sum(s * float(r) for s, r in zip(signs, refs))
    if not x or x <= 0 or credit <= 0:
        return None
    maps = [dict(cs) for cs in closes]
    last = [float(r) for r in refs]
    for m in sorted({m for mp in maps for m in mp if start <= m < end}):
        for i, mp in enumerate(maps):
            if float(mp.get(m) or 0) > 0:
                last[i] = float(mp[m])
        if sum(s * (p - float(r)) for s, p, r in zip(signs, last, refs)) <= -x * credit:
            return int(m)
    if quote_px and all(float(p or 0) > 0 for p in quote_px) \
            and sum(s * (float(p) - float(r)) for s, p, r in zip(signs, quote_px, refs)) <= -x * credit:
        return -1
    return None


def _token(symbol: str, fallback: int) -> int:
    from kite_client import kite_client
    try:
        return int(kite_client.get_instrument_tokens([symbol], "NSE").get(symbol) or fallback)
    except Exception:
        return fallback


def expiry_closes(expiry: date) -> list[float]:
    """NIFTY 50 minute closes of the expiry date stamped 15:00..15:29 (Kite historical candles). [] if unavailable."""
    from kite_client import kite_client
    rows = kite_client.historical_data(_token(SPOT_QUOTE, NIFTY_50_TOKEN), datetime.combine(expiry, dtime(9, 15)),
                                       datetime.combine(expiry, dtime(15, 30)), "minute") or []
    out = []
    for r in rows:
        ts = r["date"] if not isinstance(r["date"], str) else datetime.fromisoformat(r["date"])
        if ts.date() == expiry and SETTLE_FROM <= ts.time().replace(tzinfo=None) <= SETTLE_TO \
                and float(r.get("close") or 0) > 0:
            out.append((ts, float(r["close"])))
    return [c for _, c in sorted(out)]


def vix_prev_close_hist(today: date) -> Optional[float]:
    """Fallback for the quote's previous close: the last India VIX day candle strictly before `today`."""
    from kite_client import kite_client
    rows = kite_client.historical_data(_token(VIX_QUOTE, INDIA_VIX_TOKEN),
                                       datetime.combine(today - timedelta(days=12), dtime(0, 0)),
                                       datetime.combine(today, dtime(0, 0)), "day") or []
    best = None
    for r in rows:
        ts = r["date"] if not isinstance(r["date"], str) else datetime.fromisoformat(r["date"])
        if ts.date() < today and float(r.get("close") or 0) > 0 and (best is None or ts > best[0]):
            best = (ts, float(r["close"]))
    return best[1] if best else None


VIX_BRAKE_WINDOW = 5                       # VIX sessions (the study's CHG_WINDOW)


def vix_chg5(closes: list[float]) -> Optional[float]:
    """India VIX change over the last VIX_BRAKE_WINDOW sessions: closes[-1] / closes[-1 - 5] - 1 (closes strictly
    before the entry day, oldest first). None when the history is too short (the brake then does nothing)."""
    c = [float(x) for x in closes if x and float(x) > 0]
    if len(c) <= VIX_BRAKE_WINDOW:
        return None
    return c[-1] / c[-1 - VIX_BRAKE_WINDOW] - 1.0


def vix_closes_before(today: date) -> list[float]:
    """India VIX day closes strictly before `today`, oldest first (about 4 weeks: >= 6 sessions)."""
    from kite_client import kite_client
    rows = kite_client.historical_data(_token(VIX_QUOTE, INDIA_VIX_TOKEN),
                                       datetime.combine(today - timedelta(days=30), dtime(0, 0)),
                                       datetime.combine(today, dtime(0, 0)), "day") or []
    out = []
    for r in rows:
        ts = r["date"] if not isinstance(r["date"], str) else datetime.fromisoformat(r["date"])
        if ts.date() < today and float(r.get("close") or 0) > 0:
            out.append((ts, float(r["close"])))
    return [c for _, c in sorted(out)]


# ── the agent ────────────────────────────────────────────────────────────────
class WingedStrangleAgent(ValidatedAgent):
    name = "vrp_winged"
    product = "NRML"
    SETTING = "strangle"                    # settings.validated_strangle_enabled
    COST_KIND = None                        # ledger trade_cost: NFO option round trip per leg (as the lab)
    POWERED_MIN_TRADES = 26                 # the powered gate counts CYCLES (one structure = one bet), not legs
    LAB_ID = LAB_ID
    SPEC = SPEC
    BASE_VERSION = f"{LAB_ID}/{V.OPT_FILL_MODEL}/v1"
    LAB_FINGERPRINT = LAB_FINGERPRINT
    TAG = "VAL-VRP"                         # order tag prefix (validated_base._TAG_AGENT)
    ENTRY_T = ENTRY_T                       # the tested decision instant (the lab's bar time)
    ENTRY_DEADLINE = ENTRY_DEADLINE         # a catch-up entry is allowed until one minute after it
    GID_PREFIX = "VRP"
    LOTS_KEY, MARGIN_KEY, LOSS_KEY, DD_KEY = ("validated_vrp_lots", "validated_vrp_max_margin",
                                              "validated_vrp_max_loss", "validated_vrp_dd_kill")
    STOP_KEY = "validated_vrp_stop_credit"  # the loss limit's setting (None: this agent has none)
    # dd/vrp/final_run/summary.txt (2 lots; bps of margin = max risk + 2 % of spot notional)
    LAB_EXPECTATION = {
        "DISC": {"n": 107, "net_per_trade": 1268, "bps_of_margin": 100.0, "pf": 1.24, "win_pct": 79.4,
                 "credit_pts": 57.0, "worst": -51922, "max_dd": 129760},
        "FINAL": {"n": 45, "net_per_trade": 1357, "bps_of_margin": 122.7, "pf": 1.27, "win_pct": 82.2,
                  "credit_pts": 60.4, "worst": -45439, "max_dd": 104495},
        "DISC_net_at_5": {"net": 39165, "pf": 1.07, "screen": "FAIL (H1 net <= 0)"},
        "t_bps": {"DISC": 0.81, "FINAL": 0.56},
        "model_limits": "flat-VIX Black-Scholes credit (no skew): the real credit is unverified",
    }

    def __init__(self) -> None:
        super().__init__()
        self.structures: dict[str, dict] = {}     # group id → entry record (expiry, credits, legs, settlement)
        self.marks: dict = {}                     # read-only leg marks for the status

    # ── the loss limit (30 Dec 2026, stratlab/REGULAR_BATCH27.md; default 0 = off = held to expiry as before) ──
    def stop_x(self) -> float:
        """Loss limit of a NEW structure in credits: the setting when it is one of the tested values, else 0 (off)."""
        try:
            v = float(getattr(settings, self.STOP_KEY, 0.0) or 0.0) if self.STOP_KEY else 0.0
        except (TypeError, ValueError):
            v = 0.0
        return v if v in STOP_TESTED else 0.0

    @property
    def VERSION(self) -> str:                      # noqa: N802 (interface name)
        """With the loss limit on the agent is another rule: its statistics and its drawdown counter start afresh.
        While a structure's leg is booked it is the version that structure was OPENED under (`_close`)."""
        if getattr(self, "_row_version", None):
            return self._row_version
        x = self.stop_x()
        return f"{self.BASE_VERSION}+stop{x:g}" if x else self.BASE_VERSION

    def _close(self, pos: ValidatedPosition, exit_px: float, note: str, kind: str = "normal") -> float:
        """A leg is booked under the version its structure was opened under (the ledger asks the agent for its VERSION):
        a structure opened before the limit was switched on, or off, never counts for the other rule's statistics."""
        st = self.structures.get(pos.group) or {}
        self._row_version = str(st.get("version") or self.BASE_VERSION)
        try:
            return super()._close(pos, exit_px, note, kind)
        finally:
            self._row_version = None

    # ── limits: the strangle's scale is lots / 2 (the tested size) ──
    def _lots(self) -> int:
        return max(1, int(getattr(settings, self.LOTS_KEY, self.SPEC.lots) or self.SPEC.lots))

    def _lot_scale(self) -> float:
        return self._lots() / float(self.SPEC.lots)

    def daily_loss_limit(self) -> float:
        return 0.0                                # P&L lands once a week, at settlement: no daily stop

    def dd_limit(self) -> float:
        return float(getattr(settings, self.DD_KEY, 0.0) or 0.0) * self._lot_scale()

    # ── helpers ──
    def _legs_of(self, gid: str) -> list[ValidatedPosition]:
        return [p for p in self.positions() if p.group == gid]

    def open_groups(self) -> list[str]:
        return sorted({p.group for p in self.positions()})

    def _ledger_extra(self, pos: ValidatedPosition, exit_px: float) -> dict:
        st = self.structures.get(pos.group, {})
        return {"group": pos.group, "opt": pos.meta.get("opt"), "strike": pos.meta.get("strike"),
                "expiry": pos.meta.get("expiry"), "model_px": pos.meta.get("model_px"),
                "lab_fill": pos.meta.get("lab_fill"), "real_credit_pts": st.get("real_credit"),
                "model_credit_pts": st.get("model_credit"), "lab_credit_pts": st.get("lab_credit"),
                "max_risk_real": st.get("max_risk_real")}

    # ── 10:20 entry ──
    @serialized
    async def decide_and_enter(self, late: bool = False) -> dict:
        now = self._now()
        today, t = now.date(), now.time().replace(tzinfo=None)
        out = {"day": today.isoformat(), "opened": [], "reason": ""}

        def skip(reason, sym="*", mark=True, log=True):
            self._skip(sym, reason, log=log)
            out["reason"] = reason
            if mark:
                self.mark_done("entry")
            return out

        if not is_trading_day(today):
            return skip("not_trading_day", mark=False)
        # a structure whose expiry has passed is settled first (the lab settled it before this entry)
        await self.settle_due(now)
        await self.unwind_orphans()
        # the cycle needs no market data: on the 4 non-cycle days a week nothing else is looked at
        sched = datetime.combine(today, self.ENTRY_T)        # the scheduled instant, naive IST (lab: the bar time)
        exp, why = cycle_status(sched, is_trading_day, spec=self.SPEC)
        if exp is None:
            if why == "not_cycle_day":                       # info, not a skip
                self._log("entry", "*", "info", why)
                out["reason"] = why
                return out
            return skip(why)
        if t >= self.ENTRY_DEADLINE:
            return skip("entry_window_missed")
        if t < (datetime.combine(today, self.ENTRY_T) - timedelta(minutes=1)).time():
            return skip("too_early", mark=False)
        block = self.entry_block_reason()
        if block:
            return skip(block, mark=False)                   # a blocked batch may still run inside the window
        if self.done_today("entry"):
            return skip("already_entered", mark=False)
        live = [g for g in self.open_groups() if self._legs_of(g)[0].meta.get("expiry", "9999") >= today.isoformat()]
        if live:
            return skip("position_open")                     # the lab holds one structure at a time
        if late:
            self._deviation("late_entry", "*", f"entry at {t.strftime('%H:%M:%S')}")
        # spot and the previous VIX close
        q = {}
        for wait in (0,) + QUOTE_RETRY_GAPS_S:
            if wait:
                await asyncio.sleep(wait)
            q = await asyncio.to_thread(VD.quotes, [f"NSE:{SPOT_QUOTE}", f"NSE:{VIX_QUOTE}"])
            if q:
                break
        if not q:
            return skip("quote_failed")
        spot = float((q.get(SPOT_QUOTE) or {}).get("ltp") or 0)
        vix = float((q.get(VIX_QUOTE) or {}).get("prev_close") or 0)
        if vix <= 0:
            try:
                vix = float(await asyncio.to_thread(vix_prev_close_hist, today) or 0)
            except Exception as exc:
                self._error("vix history", exc)
                vix = 0.0
        if spot <= 0:
            return skip("no_data:spot")
        if vix <= 0:
            return skip("no_data:vix")
        if getattr(settings, "validated_vix_brake_enabled", False):        # entry-only overlay, default off
            try:
                chg = vix_chg5(await asyncio.to_thread(vix_closes_before, today))
            except Exception as exc:
                self._error("vix brake history", exc)
                chg = None                                                  # no history: take the trade (the lab)
            th = float(getattr(settings, "validated_vix_brake_chg5", 0.25))
            if chg is not None and chg > th:
                self._log("entry", "*", "info", f"vix_brake: VIX +{chg:.1%} over 5 sessions > {th:.0%}")
                return skip("vix_brake")
        lots = self.alloc_lots(self._lots())
        if lots <= 0:
            return skip("allocator_zero")
        plan, why = plan_strangle(sched, spot, vix, is_trading_day, lots, spec=self.SPEC)
        if plan is None:
            return skip(why)
        # real contracts: exact expiry and strike from the instrument master
        import options_resolver as ORS
        listed = ORS.listed_expiries(UNDERLYING, today, skip_today=True)
        if not listed:
            return skip("no_contract")
        if listed[0] != plan.expiry:
            logger.warning("[{}] lab expiry {} vs Kite's nearest listed {} — week skipped", self.name,
                           plan.expiry, listed[0])
            return skip("expiry_mismatch")
        contracts = [ORS.resolve_exact(UNDERLYING, plan.expiry, k, opt) for opt, k, _, _ in plan.legs]
        if any(c is None for c in contracts):
            return skip("no_contract")
        kite_lot = int(contracts[0].lot_size or 0)
        if kite_lot and kite_lot != plan.lot:
            self.flags["lot_mismatch"] = f"{today.isoformat()}: lab {plan.lot} vs Kite {kite_lot}"
            self._log("entry", "*", "flag", f"lot_mismatch lab {plan.lot} vs Kite {kite_lot} (Kite used)")
            logger.warning("[{}] lot size: lab schedule {} vs Kite {} — using Kite's", self.name, plan.lot, kite_lot)
            plan, why = plan_strangle(sched, spot, vix, is_trading_day, lots, lot_size=kite_lot, spec=self.SPEC)
            if plan is None:
                return skip(why)
        scale = self._lot_scale()
        if plan.margin_est > float(getattr(settings, self.MARGIN_KEY)) * scale or \
                plan.max_risk > float(getattr(settings, self.LOSS_KEY)) * scale:
            return skip("risk_cap")
        # the four leg quotes: every leg needs a two-sided quote, else no order at all
        lq = await asyncio.to_thread(VD.quotes, [f"NFO:{c.tradingsymbol}" for c in contracts])
        for c in contracts:
            x = (lq or {}).get(c.tradingsymbol) or {}
            if not (float(x.get("bid") or 0) > 0 and float(x.get("ask") or 0) > 0):
                return skip("no_data:leg_quote")
        # SEBI for every leg before the first order (a rejection never leaves a partial structure)
        from sebi_compliance import sebi_compliance
        for (opt, k, side, m), c in zip(plan.legs, contracts):
            ok, _algo, reason = sebi_compliance.pre_order_check(
                strategy=self.name, symbol=c.tradingsymbol, exchange="NFO",
                transaction_type="BUY" if side > 0 else "SELL", quantity=plan.qty, order_type="LIMIT",
                price_at_signal=float(lq[c.tradingsymbol]["ask" if side > 0 else "bid"]), signal_source=self.LAB_ID,
                regime="n/a")
            if not ok:
                return skip(f"sebi: {reason}")
        gid = f"{self.GID_PREFIX}-{today.strftime('%Y%m%d')}"
        self.structures[gid] = {"gid": gid, "entry": sched.isoformat(), "expiry": plan.expiry.isoformat(),
                                "spot": plan.spot, "sigma": plan.sigma, "vix": vix, "lot": plan.lot, "qty": plan.qty,
                                "lots": lots, "model_credit": plan.model_credit, "lab_credit": plan.lab_credit,
                                "max_risk_lab": plan.max_risk, "margin_est": plan.margin_est, "status": "opening",
                                "late": bool(late)}
        # wings first (BUY at the ask), then the shorts (SELL at the bid)
        order = sorted(range(len(plan.legs)), key=lambda i: 0 if plan.legs[i][2] > 0 else 1)
        filled: list[ValidatedPosition] = []
        for i in order:
            opt, k, side, m = plan.legs[i]
            c = contracts[i]
            tside = "BUY" if side > 0 else "SELL"
            try:
                oid, fill = paper_marketable(c.tradingsymbol, "NFO", tside, plan.qty, "NRML", lq[c.tradingsymbol],
                                             f"{self.TAG}-W" if side > 0 else f"{self.TAG}-S")
            except Exception as exc:
                self._error(f"entry {c.tradingsymbol}", exc)
                self._unwind(gid, filled, lq, "partial_structure" if side < 0 else "order_failed")
                return skip("partial_structure" if filled else "order_failed")
            sebi_compliance.record_order_id(self.name, c.tradingsymbol, oid)
            pt = PlannedTrade(symbol=c.tradingsymbol, side=side, qty=plan.qty, entry_ref=round(m, 4),
                              entry_t=self.ENTRY_T.strftime("%H:%M"), exit_t="expiry", key=k)
            pos = self._open(pt, "NRML", "NFO", fill, oid, overnight=True, group=gid,
                             meta={"opt": opt, "strike": k, "model_px": round(m, 4),
                                   "lab_fill": round(plan.lab_fills[i], 4), "expiry": plan.expiry.isoformat(),
                                   "spot": plan.spot, "sigma": plan.sigma, "leg": i})
            filled.append(pos)
        legs_real = sorted(((p.meta["opt"], p.meta["strike"], 1 if p.side == "BUY" else -1, p.entry_px, p.meta["leg"])
                            for p in filled), key=lambda x: x[4])
        real_credit = round(sum(-s * px for _, _, s, px, _ in legs_real), 4)
        self.structures[gid].update({"status": "open", "real_credit": real_credit, "stop_x": self.stop_x(),
                                     "version": self.VERSION,
                                     "max_risk_real": max_structure_loss([x[:4] for x in legs_real], plan.qty),
                                     "legs": [p.oid for p in filled]})
        self.mark_done("entry")
        out["opened"] = [p.symbol for p in filled]
        out["gid"] = gid
        logger.info("[{}] {} opened: expiry {} qty {} credit real {:.2f} vs model {:.2f} (lab fill {:.2f})", self.name,
                    gid, plan.expiry, plan.qty, real_credit, plan.model_credit, plan.lab_credit)
        return out

    def _unwind(self, gid: str, filled: list[ValidatedPosition], lq: dict, kind: str) -> None:
        """A leg failed after others filled: close the filled legs at once (never hold a partial structure)."""
        if filled:
            logger.critical("[{}] {}: {} — closing {} filled leg(s)", self.name, gid, kind, len(filled))
        for pos in filled:
            if not self._still_open(pos):
                continue
            back = "SELL" if pos.side == "BUY" else "BUY"
            try:
                _oid, fill = paper_marketable(pos.symbol, "NFO", back, pos.qty, "NRML", lq.get(pos.symbol) or {},
                                              f"{self.TAG}-UNWIND")
            except Exception as exc:
                self._error(f"unwind {pos.symbol}", exc)
                continue
            self._deviation(kind, pos.symbol, "unwound")
            self._close(pos, fill, f"{kind}: unwound", kind=kind)
        if not self._legs_of(gid):
            self.structures.get(gid, {})["status"] = kind

    async def unwind_orphans(self) -> list[str]:
        """A structure left in status "opening" by a process that died between legs (each leg is saved as it fills):
        never held as a partial structure — its filled legs are closed at the touch (deviation partial_structure)."""
        done = []
        for gid, st in list(self.structures.items()):
            if st.get("status") != "opening":
                continue
            legs = self._legs_of(gid)
            if not legs:
                st["status"] = "partial_structure"
                continue
            lq = await asyncio.to_thread(VD.quotes, [f"NFO:{p.symbol}" for p in legs])
            if not all(float((lq or {}).get(p.symbol, {}).get("bid" if p.side == "BUY" else "ask") or 0) > 0
                       or float((lq or {}).get(p.symbol, {}).get("ltp") or 0) > 0 for p in legs):
                self._skip(gid, "no_data:unwind_quote", stage="unwind")
                continue
            logger.critical("[{}] {} restored mid-entry with {} legs — unwinding", self.name, gid, len(legs))
            self._unwind(gid, legs, lq or {}, "partial_structure")
            done.append(gid)
            if str(st.get("entry", ""))[:10] == self._today().isoformat():
                self.mark_done("entry")          # as an in-flight unwind: no second structure the same day
        return done
    # ── the loss limit: every market minute, only for a structure opened while the setting was on ──
    def stop_groups(self) -> list[str]:
        return [g for g in self.open_groups() if float((self.structures.get(g) or {}).get("stop_x") or 0) > 0
                or self._owner_close(g)]

    def _owner_close(self, gid: str) -> bool:
        """The owner asked for this open structure to be closed (VALIDATED_CLOSE_STRUCTURES), or that has begun."""
        asked = {x.strip() for x in str(getattr(settings, "validated_close_structures", "") or "").split(",")}
        return gid in asked or bool((self.structures.get(gid) or {}).get("closing"))

    @serialized
    async def check_stops(self, now: Optional[datetime] = None) -> list[str]:
        """Once a completed 1-minute close puts a structure's loss at >= its `stop_x` times the credit received, every
        leg is closed at the touch (the study: the next bar's open): the sold options are bought back first, a bought
        one is sold only when no sold option of the structure is open any more. A leg without a quote stays owed and is
        retried every minute (`stopping`). The limit is the one in force when the structure was opened; a structure
        opened without one is never touched. No limit works while the market is closed.
        A structure the owner asked to close (`_owner_close`) leaves the same way from OWNER_CLOSE_FROM on, whatever its
        loss; its status is `closed`, never `stopped`: the real-money pilot follows a limit, not such a request."""
        from agents.candidate_multistrangle import abs_minute, leg_closes
        now = now or self._now()
        today, t = now.date(), now.time().replace(tzinfo=None)
        groups = self.stop_groups()
        if not groups or not is_trading_day(today) or not dtime(9, 15) <= t < dtime(15, 30):
            return []
        if settings.trading_mode != "PAPER":
            self._skip("*", "live_mode_refused", stage="stop")
            return []
        hit: list[str] = []
        for gid in groups:
            st = self.structures[gid]
            legs = sorted(self._legs_of(gid), key=lambda p: p.meta.get("leg", 0))
            if st.get("status") == "opening":
                continue                                              # unwind_orphans owns a half-opened structure
            exp = date.fromisoformat(legs[0].meta["expiry"])
            x = float(st.get("stop_x") or 0)
            owner = not st.get("stopping") and self._owner_close(gid)
            if owner and not st.get("closing"):
                if exp < today or (exp == today and t >= STOP_UNTIL) or t < OWNER_CLOSE_FROM:
                    continue
                st["closing"] = now.isoformat(timespec="seconds")
                self._save_book(force=True)
                logger.warning("[{}] {} closed at the owner's request: {} legs", self.name, gid, len(legs))
            if not st.get("stopping") and not owner:
                if exp < today or (exp == today and t >= STOP_UNTIL):
                    continue                                          # the settlement owns it
                first = date.fromisoformat(str(st.get("entry") or legs[0].opened)[:10])
                closes = []
                for p in legs:
                    try:
                        closes.append(await asyncio.to_thread(leg_closes, p.symbol, first, today))
                    except Exception as exc:
                        self._error(f"bars {p.symbol}", exc)
                        closes.append([])
                d0, live = abs_minute(today, 0), None
                if any(not any(m >= d0 for m, _c in cs) for cs in closes):      # a leg without a bar of today
                    q = await asyncio.to_thread(VD.quotes, [f"NFO:{p.symbol}" for p in legs])
                    live = [float(((q or {}).get(p.symbol) or {}).get("ltp") or 0) for p in legs]
                m = loss_limit_trigger(closes, [1 if p.side == "BUY" else -1 for p in legs],
                                       [float(p.entry_px) for p in legs], x,
                                       abs_minute(first, self.ENTRY_T.hour * 60 + self.ENTRY_T.minute),
                                       abs_minute(exp, STOP_UNTIL.hour * 60 + STOP_UNTIL.minute), live)
                if m is None:
                    continue
                st.update({"stopping": True, "stop_bar": int(m),
                           "stop_seen": now.isoformat(timespec="seconds")})
                self._save_book(force=True)                           # on file before the first fill: never half a stop
                logger.warning("[{}] {} loss limit reached ({} x the credit {}): closing {} legs", self.name, gid, x,
                               st.get("real_credit"), len(legs))
            q = await asyncio.to_thread(VD.quotes, [f"NFO:{p.symbol}" for p in legs]) or {}
            note = "closed at the owner's request" if owner else f"loss limit: loss >= {x:g} x the credit"
            for p in sorted(legs, key=lambda p: 0 if p.side == "SELL" else 1):
                if not self._still_open(p):
                    continue
                if p.side == "BUY" and any(o.side == "SELL" for o in self._legs_of(gid)):
                    self._skip(p.symbol, "stop_wing_kept: a sold option is still open", stage="stop")
                    continue                                          # never a sold option without its bought one
                x_q = q.get(p.symbol) or {}
                if not (float(x_q.get("ask" if p.side == "SELL" else "bid") or 0) > 0 or float(x_q.get("ltp") or 0) > 0):
                    self._skip(p.symbol, "no_data:stop_quote", stage="stop")
                    continue
                back = "SELL" if p.side == "BUY" else "BUY"
                try:
                    _oid, fill = paper_marketable(p.symbol, "NFO", back, p.qty, "NRML", x_q,
                                                   f"{self.TAG}-{'OWN' if owner else 'STOP'}")
                except Exception as exc:
                    self._error(f"stop {p.symbol}", exc)
                    continue
                self._close(p, fill, note)
                hit.append(p.symbol)
            if not self._legs_of(gid):
                st.update({"status": "closed" if owner else "stopped", "stopped_at": now.isoformat(timespec="seconds")})
                st.pop("closing" if owner else "stopping", None)
                self._save_book(force=True)
                logger.info("[{}] {} closed {}", self.name, gid, "at the owner's request" if owner else "by its loss limit")
        return hit

    # ── expiry settlement ──
    def _due(self, now: datetime) -> list[str]:
        today, t = now.date(), now.time().replace(tzinfo=None)
        out = []
        for g in self.open_groups():
            exp = self._legs_of(g)[0].meta.get("expiry", "")
            if exp < today.isoformat() or (exp == today.isoformat() and t >= SETTLE_T):
                out.append(g)
        return out

    @staticmethod
    def settle_regime(expiry: date) -> dict:
        """The EXCHANGE's final-settlement rule in force on an expiry day, recorded next to our settlement (which is
        always the lab's: the mean of the 15:00-15:29 NIFTY minute closes). Sources (22 Nov 2026): SEBI circular of
        15 Oct 2026 "Review of certain aspects of the Closing Auction Session, market timings and settlement
        methodology for derivatives contracts" (header read; body and NSE's 6 Nov 2026 circulars not read) and two
        broker summaries. Before 3 Aug 2026 the index's own 30-minute close; 3 Aug - 6 Dec 2026 the index close from
        the constituents' closing-auction prices; from 7 Dec 2026 the index value from the constituents' VWAP over
        15:00-15:30. Our model is closest to the first and the last; evidence from the middle window is tagged."""
        if expiry < date(2026, 8, 3):
            return {"regime": "index_30min_close", "model_matches": True}
        if expiry < date(2026, 12, 7):
            return {"regime": "cas_index_close_2026-08-03_to_2026-12-06", "model_matches": False}
        return {"regime": "constituent_vwap_15:00-15:30_from_2026-12-07", "model_matches": True}

    @serialized
    async def settle_due(self, now: Optional[datetime] = None) -> list[str]:
        """Settle every structure whose expiry close is known (15:31 on the expiry day or later): each leg is closed
        in the paper broker at its intrinsic value (fill_kind SETTLEMENT) and booked to the ledger at intrinsic.
        Never from a guessed price: without the 15:00-15:29 candles it retries (status alert after 2 trading days)."""
        now = now or self._now()
        settled = []
        due = self._due(now)
        if due and settings.trading_mode != "PAPER":
            self._skip("*", "live_mode_refused", stage="settle")
            return settled
        for gid in due:
            legs = sorted(self._legs_of(gid), key=lambda p: p.meta.get("leg", 0))
            exp = date.fromisoformat(legs[0].meta["expiry"])
            try:
                closes = await asyncio.to_thread(expiry_closes, exp)
            except Exception as exc:
                self._error(f"settlement candles {exp}", exc)
                closes = []
            if not closes:
                self._skip(gid, "settlement_pending", stage="settle")
                n_td, d = 0, exp
                while d < now.date():
                    d += timedelta(days=1)
                    n_td += bool(is_trading_day(d))
                if n_td >= SETTLE_ALERT_TD:
                    self.flags["settlement_pending"] = f"{gid} expiry {exp} ({n_td} trading days)"
                    logger.error("[{}] {} expiry {} still unsettled after {} trading days", self.name, gid, exp, n_td)
                continue
            if len(closes) < SETTLE_N_CLOSES:
                if exp >= now.date():
                    # Kite's historical feed can lag right after the close: settle only on the full window
                    self._skip(gid, f"settlement_pending: {len(closes)}/{SETTLE_N_CLOSES} closes", stage="settle")
                    continue
                # a later day: the window is final as Kite has it (the lab averaged the bars its data had)
                self._deviation("partial_settle_window", gid, f"{len(closes)}/{SETTLE_N_CLOSES} closes")
            S, intrinsic = settle_strangle([(p.meta["opt"], p.meta["strike"]) for p in legs], closes)
            from kite_client import kite_client
            for pos, px in zip(legs, intrinsic):
                if not self._still_open(pos):
                    continue
                back = "SELL" if pos.side == "BUY" else "BUY"
                kite_client.paper_fill_at(pos.symbol, "NFO", back, pos.qty, "NRML", round(px, 2), f"{self.TAG}-SETTLE",
                                          "SETTLEMENT")
                self._close(pos, round(px, 2), f"expiry settle S={S:.2f}")
            st = self.structures.setdefault(gid, {})
            reg = self.settle_regime(exp)
            st.update({"status": "settled", "settle_S": round(S, 2), "settled_at": now.isoformat(timespec="seconds"),
                       "n_settle_closes": len(closes), "exchange_settle_regime": reg["regime"],
                       "model_matches_exchange_rule": reg["model_matches"]})
            if not reg["model_matches"]:
                self._deviation("settle_rule_differs", gid, f"expiry {exp}: exchange rule {reg['regime']}; booked at "
                                                            f"the lab's 15:00-15:29 mean S={S:.2f}")
            if self.flags.get("settlement_pending", "").startswith(gid):
                self.flags.pop("settlement_pending", None)
            self._save_book(force=True)
            settled.append(gid)
            logger.info("[{}] {} settled at S={:.2f} ({} closes)", self.name, gid, S, len(closes))
        return settled

    # ── read-only marks for the status ──
    async def mark(self) -> dict:
        if not self.positions():
            return {}
        q = await asyncio.to_thread(VD.quotes, [f"NFO:{p.symbol}" for p in self.positions()])
        if not q:
            return {}
        out = {}
        for gid in self.open_groups():
            legs = self._legs_of(gid)
            px = {p.symbol: float((q.get(p.symbol) or {}).get("ltp") or 0) for p in legs}
            if not all(v > 0 for v in px.values()):
                continue
            unreal = sum((px[p.symbol] - p.entry_px) * p.qty * (1 if p.side == "BUY" else -1) for p in legs)
            lot = int(self.structures.get(gid, {}).get("lot") or legs[0].qty // self._lots())
            shadow = sum((p.entry_px - px[p.symbol]) * lot for p in legs if p.side == "SELL")
            out[gid] = {"t": self._now().isoformat(timespec="seconds"), "unrealised": round(unreal, 2),
                        "shadow_naked_1lot": round(shadow, 2), "ltp": px}
        self.marks = out
        return out

    # ── restart catch-up ──
    @serialized
    async def catch_up(self, now: Optional[datetime] = None) -> dict:
        now = now or self._now()
        self.auto_start(now.date())            # the 08:55 preflight for a process started later (not after a Stop)
        out = {"settled": await self.settle_due(now)}
        out["unwound"] = await self.unwind_orphans()
        t = now.time().replace(tzinfo=None)
        if is_trading_day(now.date()) and t >= self.ENTRY_T and not self.done_today("entry"):
            exp, _why = cycle_status(datetime.combine(now.date(), self.ENTRY_T), is_trading_day, spec=self.SPEC)
            if exp is not None:
                out["entry"] = await self.decide_and_enter(late=True)
        return out

    # ── status ──
    def ledger_cycles(self) -> list[dict]:
        cyc: dict[str, dict] = {}
        for r in self.ledger_rows():
            g = r.get("group") or r.get("oid")
            c = cyc.setdefault(g, {"group": g, "net": 0.0, "legs": 0, "real_credit": r.get("real_credit_pts"),
                                   "model_credit": r.get("model_credit_pts"), "max_risk": r.get("max_risk_real"),
                                   "qty": r.get("qty")})
            c["net"] += float(r.get("net", 0))
            c["legs"] += 1
        return [dict(c, net=round(c["net"], 2)) for c in cyc.values()]

    def live_stats(self, rows=None, net_key: str = "net") -> dict:
        cyc = self.ledger_cycles()
        if not cyc:
            return {"n": 0}
        nets = [c["net"] for c in cyc]
        gp, gl = sum(x for x in nets if x > 0), -sum(x for x in nets if x < 0)
        rc = [float(c["real_credit"]) for c in cyc if c.get("real_credit") is not None]
        mc = [float(c["model_credit"]) for c in cyc if c.get("model_credit") is not None]
        return {"n": len(cyc), "net": round(sum(nets), 2), "net_per_cycle": round(sum(nets) / len(nets), 2),
                "pf": round(gp / gl, 2) if gl else None, "win_pct": round(100 * sum(x > 0 for x in nets) / len(nets), 1),
                "mean_real_credit": round(sum(rc) / len(rc), 2) if rc else None,
                "mean_model_credit": round(sum(mc) / len(mc), 2) if mc else None,
                "worst": round(min(nets), 2),
                "beyond_max_risk": sum(1 for c in cyc if c.get("max_risk") is not None
                                       and c["net"] < -float(c["max_risk"]) - 1e-6)}

    def powered_gate(self, rows=None, net_key: str = "net") -> dict:
        """The base gate on one row per CYCLE (legs of one structure summed): the legs are not independent bets."""
        rows = self.ledger_rows() if rows is None else rows
        cyc: dict = {}
        for r in rows:
            c = cyc.setdefault(r.get("group") or r.get("oid"), {"net": 0.0, "gross": 0.0, "cost": 0.0})
            for k in c:
                c[k] += float(r.get(k, 0) or 0)
        return super().powered_gate(list(cyc.values()), net_key)

    def live_readiness(self) -> dict:
        st = self.live_stats()
        n = st.get("n", 0)
        ratio = (st["mean_real_credit"] / st["mean_model_credit"]
                 if n and st.get("mean_real_credit") is not None and st.get("mean_model_credit") else None)
        checks = {"cycles>=26": n >= 26, "real_credit>=80%_of_model": ratio is not None and ratio >= 0.8,
                  "net>0": st.get("net", 0) > 0, "pf>=1.15": (st.get("pf") or 0) >= 1.15,
                  "no_loss_beyond_max_risk": st.get("beyond_max_risk", 0) == 0}
        return {"criterion": "≥ 26 cycles; mean real credit ≥ 80 % of mean model credit; net > 0 and PF ≥ 1.15; "
                             "no loss beyond the structure's max risk",
                "credit_ratio": round(ratio, 3) if ratio is not None else None, "checks": checks,
                "ready": all(checks.values()), "never_switches_to_live": True}

    def get_status(self) -> dict:
        st = super().get_status()
        st["structures"] = {g: s for g, s in self.structures.items() if s.get("status") in ("open", "opening")}
        st["recent_structures"] = sorted(self.structures.values(), key=lambda s: s.get("entry", ""))[-6:]
        st["marks"] = self.marks
        st["lots"] = self._lots()
        raw = getattr(settings, self.STOP_KEY, 0.0) if self.STOP_KEY else None
        st["loss_limit"] = {"setting": raw, "credits": self.stop_x(), "tested": list(STOP_TESTED),
                            "open_with_limit": {g: self.structures[g].get("stop_x") for g in self.stop_groups()},
                            "note": ("this agent has no loss limit" if not self.STOP_KEY else
                                     "off: held to expiry" if not self.stop_x() and not raw else
                                     "ignored: not a tested value" if not self.stop_x() else
                                     "a NEW structure is closed once its loss reaches this many credits "
                                     "(completed 1-minute closes; no limit while the market is closed)")}
        st["limits"].update({"max_margin": float(getattr(settings, self.MARGIN_KEY)) * self._lot_scale(),
                             "max_loss": float(getattr(settings, self.LOSS_KEY)) * self._lot_scale()})
        try:
            exp, why = cycle_status(datetime.combine(self._now().date(), self.ENTRY_T), is_trading_day, spec=self.SPEC)
            st["today"] = {"cycle_day": exp is not None, "expiry": exp.isoformat() if exp else None, "reason": why}
        except Exception as exc:
            st["today"] = {"error": str(exc)[:120]}
        st["next_jobs"] = {"entry": "10:20:00 on the first trading day after a weekly expiry",
                           "settle": "15:31 on the expiry day (retried every 10 min to 16:51, then at restart)"}
        return st

    def export_book(self) -> dict:
        keep = {g: s for g, s in self.structures.items()
                if s.get("status") in ("open", "opening") or s.get("entry", "")[:10] >= (
                    self._now().date() - timedelta(days=30)).isoformat()}
        return {**super().export_book(), "structures": keep}

    def import_book(self, d: dict, closed: set, stale: bool) -> None:
        super().import_book(d, closed, stale)
        for g, s in ((d or {}).get("structures") or {}).items():
            self.structures.setdefault(g, dict(s))


# ── VRP-STRANGLE-016-NAKED: the same rule without the wings (added 25 Nov 2026) ─────────────────────────────────────
NAKED_ID = "VRP-STRANGLE-016-NAKED"
NAKED_SPEC = V.BY_ID[NAKED_ID]
NAKED_FINGERPRINT = fingerprint(
    OR.ShortStrangle, OR.MarketView, OR.next_expiry, OR._expiry_weekday, OR._adjust_back, OR.previous_trading_day,
    OR.trading_days_left, OR.bs, OR.bs_delta, OR.years_between, OR.fill_price, OR.haircut, OR._max_risk,
    OR.lot_size_on, OR.Replay._manage, V.OptSpec.strategy, V.OptSpec.margin,
    consts={"id": NAKED_SPEC.id, "params": sorted(NAKED_SPEC.params.items()), "lots": NAKED_SPEC.lots,
            "LOT_SCHEDULE": V.LOT_SCHEDULE, "NAKED_MARGIN_PCT": V.NAKED_MARGIN_PCT, "OPT_FILL_MODEL": V.OPT_FILL_MODEL,
            "RISK_FREE": OR.RISK_FREE, "SETTLE_FROM": OR.SETTLE_FROM, "EXPIRY_CLOSE": OR.EXPIRY_CLOSE,
            "WEEKLY_SWITCH": OR.WEEKLY_SWITCH, "STRIKE_STEP": OR.STRIKE_STEP["NIFTY"],
            "SLIP_MIN": OR.SLIP_MIN_PTS["NIFTY"], "SLIP_PCT": OR.SLIP_PCT})


class NakedStrangleAgent(WingedStrangleAgent):
    """VRP-STRANGLE-016-NAKED as a PAPER agent: sell the 0.16-delta NIFTY CE and PE at 10:20 on the first trading day
    after a weekly expiry, hold to expiry, 1 lot. The decision, settlement and costs are the winged agent's code with
    the lab's NAKED spec (stratlab.options_vrp.BY_ID). Why it was added: of the lab's option rules proven in both eras,
    it is the only one still positive on REAL NSE option prices (stratlab/STRANGLE_REALPRICE.md: real credit 0.898 of
    the model, PF 1.22, about +Rs 0.92 L on 142 trades 2023-26). UNLIMITED RISK: no wings — a crash week can lose many
    weeks of premium; the drawdown kill and the margin cap are its only limits. PAPER only, like every agent."""
    name = "vrp_naked"
    SETTING = "strangle_naked"              # settings.validated_strangle_naked_enabled (default off)
    LAB_ID = NAKED_ID
    SPEC = NAKED_SPEC
    BASE_VERSION = f"{NAKED_ID}/{V.OPT_FILL_MODEL}/v1"
    LAB_FINGERPRINT = NAKED_FINGERPRINT
    TAG = "VAL-VRN"
    STOP_KEY = None                         # no loss limit: every tested one made it worse (REGULAR_BATCH27.md)
    GID_PREFIX = "VRN"
    LOTS_KEY, MARGIN_KEY, LOSS_KEY, DD_KEY = ("validated_vrp_naked_lots", "validated_vrp_naked_max_margin",
                                              "validated_vrp_naked_max_loss", "validated_vrp_naked_dd_kill")
    # dd/vrp/final_run/results.csv (1 lot; bps of margin = 12 % of spot notional) + the real-price check
    LAB_EXPECTATION = {
        "DISC": {"n": 107, "net": 135300, "pf": 1.47, "bps_of_margin": 57.9, "worst": -43209, "max_dd": 62451},
        "FINAL": {"n": 45, "net": 36393, "pf": 1.26, "bps_of_margin": 39.1, "worst": -38970, "max_dd": 82815},
        "DISC_net_at_5": {"net": 111147, "pf": 1.38, "screen": "PASS"},
        "real_prices": {"credit_ratio": 0.898, "net": 92242, "pf": 1.22, "trades": 142,
                        "source": "stratlab/STRANGLE_REALPRICE.md (NSE bhavcopy closes vs the model at the same close)"},
        "model_limits": "flat-VIX Black-Scholes credit; no wings, so no max loss (max_risk 0 = unbounded)",
    }

    def live_readiness(self) -> dict:
        """As the winged agent's bar, except the max-loss check (a naked structure has no defined max loss)."""
        st = self.live_stats()
        n = st.get("n", 0)
        ratio = (st["mean_real_credit"] / st["mean_model_credit"]
                 if n and st.get("mean_real_credit") is not None and st.get("mean_model_credit") else None)
        checks = {"cycles>=26": n >= 26, "real_credit>=80%_of_model": ratio is not None and ratio >= 0.8,
                  "net>0": st.get("net", 0) > 0, "pf>=1.15": (st.get("pf") or 0) >= 1.15}
        return {"criterion": "≥ 26 cycles; mean real credit ≥ 80 % of mean model credit; net > 0 and PF ≥ 1.15 "
                             "(no defined max loss: unlimited-risk structure)",
                "credit_ratio": round(ratio, 3) if ratio is not None else None, "checks": checks,
                "ready": all(checks.values()), "never_switches_to_live": True}


# ── two lab option rules of stratlab/options_r3.py (added 25 Nov 2026, the owner's request "add all these") ──────────
# Both passed the lab protocol in both eras on MODELLED prices. On real NSE closes (stratlab/STRANGLE_REALPRICE.md):
# r3_options_ic_25_10 real credit 0.802 of the model, PF 0.95 (negative); r3_options_wc_fri credit 0.657, PF 1.17
# (positive, but below the 80 % credit bar). PAPER only, off by default, candidates: their paper fills are real quotes.
from stratlab import options_r3 as R3  # noqa: E402

R3_FINGERPRINT_FNS = (R3.R3Strategy, R3.R3Replay, R3.R3Spec, R3.vix_pct, R3.first_session_of_week,
                      R3.last_session_of_week, R3.after_weekly_expiry, OR.Replay._manage, OR.next_expiry, OR.bs,
                      OR.bs_delta, OR.years_between, OR.fill_price, OR._max_risk, OR.lot_size_on)


def _r3_fingerprint(spec) -> str:
    return fingerprint(*R3_FINGERPRINT_FNS,
                       consts={"id": spec.id, "params": sorted(spec.params.items()), "lots": spec.lots,
                               "LOTS": R3.LOTS["NIFTY"], "ELM_PCT": V.ELM_PCT, "OPT_FILL_MODEL": V.OPT_FILL_MODEL,
                               "RISK_FREE": OR.RISK_FREE, "SLIP_MIN": OR.SLIP_MIN_PTS["NIFTY"],
                               "SLIP_PCT": OR.SLIP_PCT})


class IronCondorAgent(WingedStrangleAgent):
    """r3_options_ic_25_10: 10:20 on the first trading day after a weekly NIFTY expiry (>= 3 trading days left), sell
    the 0.25-delta CE / PE, buy the 0.10-delta wings, hold to expiry, 1 lot. Real-price check: negative (PF 0.95)."""
    name = "opt_ic2510"
    SETTING = "ic2510"                       # settings.validated_ic2510_enabled (default off)
    LAB_ID = "r3_options_ic_25_10"
    SPEC = R3.BY_ID["r3_options_ic_25_10"]
    BASE_VERSION = "r3_options_ic_25_10/o1/v1"
    LAB_FINGERPRINT = _r3_fingerprint(SPEC)
    TAG = "VAL-IC"
    STOP_KEY = "validated_ic2510_stop_credit"
    GID_PREFIX = "IC"
    LOTS_KEY, MARGIN_KEY, LOSS_KEY, DD_KEY = ("validated_ic2510_lots", "validated_ic2510_max_margin",
                                              "validated_ic2510_max_loss", "validated_ic2510_dd_kill")
    LAB_EXPECTATION = {
        "lab_2023_26": {"n": 152, "pf_model": 1.38, "net_model": 146900},
        "era_2016_23": {"pf": 1.36, "verdict": "OOS-CONFIRMED (model)"},
        "real_prices": {"credit_ratio": 0.802, "net": -21960, "pf": 0.95, "trades": 142,
                        "source": "stratlab/STRANGLE_REALPRICE.md"},
        "model_limits": "flat-VIX Black-Scholes credit; the 0.10-delta wings are much richer in reality (skew)",
    }


class FridayCondorAgent(WingedStrangleAgent):
    """r3_options_wc_fri: 15:00 on the last trading session of the week (>= 1 trading day to the nearest expiry), sell
    the 0.16-delta CE / PE, buy +/-400 wings, hold to expiry, 1 lot. Real-price check: PF 1.17, credit 0.657."""
    name = "opt_wcfri"
    SETTING = "wcfri"                        # settings.validated_wcfri_enabled (default off)
    LAB_ID = "r3_options_wc_fri"
    SPEC = R3.BY_ID["r3_options_wc_fri"]
    BASE_VERSION = "r3_options_wc_fri/o1/v1"
    LAB_FINGERPRINT = _r3_fingerprint(SPEC)
    TAG = "VAL-WCF"
    STOP_KEY = "validated_wcfri_stop_credit"
    GID_PREFIX = "WCF"
    ENTRY_T = dtime(15, 0)
    ENTRY_DEADLINE = dtime(15, 1)
    LOTS_KEY, MARGIN_KEY, LOSS_KEY, DD_KEY = ("validated_wcfri_lots", "validated_wcfri_max_margin",
                                              "validated_wcfri_max_loss", "validated_wcfri_dd_kill")
    LAB_EXPECTATION = {
        "lab_2023_26": {"n": 145, "pf_model": 2.10, "net_model": 222685},
        "era_2016_23": {"pf": 1.63, "verdict": "OOS-CONFIRMED (model)"},
        "real_prices": {"credit_ratio": 0.657, "net": 40065, "pf": 1.17, "trades": 135,
                        "source": "stratlab/STRANGLE_REALPRICE.md"},
        "model_limits": "flat-VIX Black-Scholes credit; the +/-400 wings are much richer in reality (skew)",
    }
