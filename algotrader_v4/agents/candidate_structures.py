"""
agents/candidate_structures.py — two multi-leg NIFTY expiry-day option structures from the fourth regular study
(stratlab/regular_batch2.py, stratlab/REGULAR_BATCH2.md) as PAPER candidate agents.

NOT PROVEN: of the 85 pre-registered variants (56 option variants on real 1-minute NIFTY / BANKNIFTY option prices
2021-26) these two passed the screen, their FINAL look, the year rule and the "not the same bet" rule (daily-net
correlation < 0.70 with opt_straddle_cost, opt_straddle_re and opt_st30_sell), but DSR is 0 at the lab's N (200,085):
not separable from luck. Added at the owner's request (20 Dec 2026, "create more regular strategies like this") to
measure them in paper; PAPER only, off unless VALIDATED_JADE_EXP_ENABLED / VALIDATED_ICWIDE_EXP_ENABLED = true.

The tested rules (strike rules and sizing as stratlab/regular_batch2.p_jade / p_ic_wide and regular_opt_engine.units,
parity-tested in test_pipeline):
  day     NIFTY weekly expiry day only (Kite's nearest listed NIFTY option expiry == today)
  09:20   s = NIFTY 50 at 09:20 (lab: the close of the bar starting 09:19); "1 % OTM" = the first 50-point strike >=
          s x 1.01 (CE) / the last <= s x 0.99 (PE)
  JADE    (opt_jade_exp, JADE-exp) jade lizard: SELL the 1 % OTM PE, SELL the CE at the first strike >= s x 1.005, BUY
          the CE 100 points above it; size = Rs 5 L margin at 2 short legs x 12 % of spot notional (>= 1 lot);
          combined stop: every leg closed once the structure's loss on 1-minute closes reaches 100 % of the entry
          credit (lab: closed at the next bar's open); out 15:15
  IC_WIDE (opt_icwide_exp, IC_WIDE-exp) wide 0DTE iron condor: SELL the 1 % OTM CE and PE, BUY the CE at the first
          strike >= s x 1.02 and the PE at the last <= s x 0.98; size = Rs 1 L of maximum loss (widest wing - credit,
          from the entry prices); no stop; out 15:20

Paper execution (the live-only part, in LAB_EXPECTATION): long legs are bought first (at the ask), then the shorts sold
(at the bid); a failed leg unwinds the filled ones (`partial_structure`); entry refs and sizing use the legs' LTPs (lab:
the 09:20 bar opens); the combined stop is checked once a minute on completed bars and the live LTPs and fills every
leg at the touch; at the exit the shorts are bought back first, then the longs sold; a leg left open past 15:30
settles at intrinsic against the mean of NIFTY's 15:00-15:29 closes (deviation `missed_exit`).
"""
from __future__ import annotations

import asyncio
import math
from datetime import date, datetime, time as dtime
from typing import Optional

from loguru import logger

import validated_data as VD
from ist_clock import now_ist  # noqa: F401  (ValidatedAgent._now reads the class module's now_ist; tests patch it)
from agents import candidate_straddle as CS
from agents.validated_base import (PlannedTrade, ValidatedPosition, fingerprint, paper_marketable, serialized)
from stratlab import regular_batch2 as RB2
from stratlab import regular_opt_engine as ROE

UNDERLYING = "NIFTY"
STEP = ROE.STEP["NIFTY"]
CLOSE_T = CS.CLOSE_T

LAB_FINGERPRINT = fingerprint(RB2.p_jade, RB2.p_ic_wide, RB2._pct_strikes, ROE.simulate, ROE.units, ROE.haircut,
                              consts={"SELL_MARGIN_RS": ROE.SELL_MARGIN_RS, "NAKED_MARGIN_PCT": ROE.NAKED_MARGIN_PCT,
                                      "DEFINED_RISK_RS": ROE.DEFINED_RISK_RS, "MAX_UNITS": ROE.MAX_UNITS["NIFTY"],
                                      "STEP": STEP, "T0": RB2.T0, "TX": RB2.TX})


# ── pure decision functions (the parity test drives these against the study) ─────────────────────────────────────
def pct_strikes(spot: float, pct: float, step: int = STEP) -> tuple[int, int]:
    """(first strike >= spot x (1 + pct), last strike <= spot x (1 - pct)) on the step grid (regular_batch2)."""
    s = float(spot)
    return int(math.ceil(s * (1 + pct) / step) * step), int(math.floor(s * (1 - pct) / step) * step)


def structure_legs(kind: str, spot: float, step: int = STEP) -> list[tuple[str, int, int]]:
    """[(opt, strike, side)] in the study's leg order; side -1 short / +1 long."""
    if kind == "JADE":
        _kc, kp = pct_strikes(spot, 0.01, step)
        kc, _ = pct_strikes(spot, 0.005, step)
        return [("PE", kp, -1), ("CE", kc, -1), ("CE", kc + 2 * step, 1)]
    if kind == "IC_WIDE":
        kc, kp = pct_strikes(spot, 0.01, step)
        lc, lp = pct_strikes(spot, 0.02, step)
        return [("CE", kc, -1), ("PE", kp, -1), ("CE", lc, 1), ("PE", lp, 1)]
    raise ValueError(kind)


def structure_qty(kind: str, spot: float, lot: int, legs: list[tuple[str, int, int]], entry_px: list[float]) -> int:
    """regular_opt_engine.units with an explicit (Kite) lot: JADE "sell" (Rs 5 L margin, 12 % of spot per short
    leg), IC_WIDE "defined" (Rs 1 L / (widest wing - credit)); >= 1 lot, <= 1,800 units per leg."""
    lot = int(lot)
    if kind == "JADE":
        shorts = sum(1 for _o, _k, sd in legs if sd < 0)
        lots = int(ROE.SELL_MARGIN_RS // (max(1, shorts) * ROE.NAKED_MARGIN_PCT * float(spot) * lot))
    else:
        credit = sum(-sd * float(p) for (_o, _k, sd), p in zip(legs, entry_px))
        widths = []
        for typ in ("CE", "PE"):
            sh = [k for o, k, sd in legs if o == typ and sd < 0]
            lo = [k for o, k, sd in legs if o == typ and sd > 0]
            if sh and lo:
                widths.append(abs(max(lo, key=lambda k: abs(k - sh[0])) - sh[0]))
        maxloss = max(widths or [0]) - credit
        lots = int(ROE.DEFINED_RISK_RS // max(maxloss * lot, 1e-9))
    lots = max(1, lots)
    return min(lots * lot, (ROE.MAX_UNITS["NIFTY"] // lot) * lot)


def struct_comb_trigger(closes: list[list[tuple[int, float]]], refs: list[float], sides: list[int], x: float,
                        start: int, end: int, quote_px: Optional[list[float]] = None) -> Optional[int]:
    """The engine's combined stop (regular_opt_engine.simulate comb_stop) for any structure: the first completed bar
    minute m (start <= m < end) at whose close the structure's P&L sum(side x (last close - entry)) <= -x x |credit|
    (each leg's last close, the entry price before its first bar) -> m; -1 when only the live LTPs reach it; else
    None. The engine closes every leg at the next bar's open."""
    prem = abs(sum(-sd * float(r) for sd, r in zip(sides, refs)))
    maps = [dict(cs) for cs in closes]
    last = [float(r) for r in refs]

    def hit():
        return sum(sd * (lp - float(r)) for sd, lp, r in zip(sides, last, refs)) <= -float(x) * prem

    for m in sorted({m for mp in maps for m in mp if start <= m < end}):
        for i, mp in enumerate(maps):
            if float(mp.get(m) or 0) > 0:
                last[i] = float(mp[m])
        if hit():
            return int(m)
    if quote_px and all(float(q) > 0 for q in quote_px):
        last = [float(q) for q in quote_px]
        if hit():
            return -1
    return None


class ExpiryStructureAgent(CS.ExpiryStraddleAgent):
    """A NIFTY expiry-day multi-leg structure entered at 09:20 (base of the JADE / IC_WIDE candidates)."""
    KIND = ""
    SIZING = ""
    COMB_STOP: Optional[float] = None
    STOP = None
    ENTRY_T = dtime(9, 20)
    ENTRY_DEADLINE = dtime(9, 21)
    LAB_FINGERPRINT = LAB_FINGERPRINT
    POWERED_MIN_TRADES = 26

    def _ledger_extra(self, pos: ValidatedPosition, exit_px: float) -> dict:
        return {"group": pos.group, "opt": pos.meta.get("opt"), "strike": pos.meta.get("strike"),
                "expiry": pos.meta.get("expiry"), "leg_side": pos.side, "spot": pos.meta.get("spot")}

    async def _sell_straddle(self, today: date, gid: str, entry_t: dtime, late: bool, out: dict) -> str:
        """Open the structure (longs first, then shorts; all legs or nothing) as `gid`; '' or the skip reason."""
        q = await asyncio.to_thread(VD.quotes, [f"NSE:{CS.SPOT_QUOTE}"])
        spot = float((q.get(CS.SPOT_QUOTE) or {}).get("ltp") or 0)
        if spot <= 0:
            return "no_data:spot"
        import options_resolver as ORS
        legs = structure_legs(self.KIND, spot)
        cons = [ORS.resolve_exact(UNDERLYING, today, k, o) for o, k, _sd in legs]
        if any(c is None for c in cons):
            return "no_contract"
        lq = await asyncio.to_thread(VD.quotes, [f"NFO:{c.tradingsymbol}" for c in cons])
        refs = []
        for c in cons:
            x = (lq or {}).get(c.tradingsymbol) or {}
            if not (float(x.get("bid") or 0) > 0 and float(x.get("ask") or 0) > 0):
                return "no_data:leg_quote"
            refs.append(float(x.get("ltp") or 0) or (float(x["bid"]) + float(x["ask"])) / 2.0)
        lot = int(cons[0].lot_size or 0) or ROE.lot_size(UNDERLYING, today)
        qty = self.alloc_lots(structure_qty(self.KIND, spot, lot, legs, refs) // lot) * lot
        if qty <= 0:
            return "allocator_zero"
        from sebi_compliance import sebi_compliance
        for (o, k, sd), c in zip(legs, cons):
            x = lq[c.tradingsymbol]
            ok, _algo, reason = sebi_compliance.pre_order_check(
                strategy=self.name, symbol=c.tradingsymbol, exchange="NFO",
                transaction_type="SELL" if sd < 0 else "BUY", quantity=qty, order_type="LIMIT",
                price_at_signal=float(x["bid"] if sd < 0 else x["ask"]), signal_source=self.LAB_ID, regime="n/a")
            if not ok:
                return f"sebi: {reason}"
        entry_m = entry_t.hour * 60 + entry_t.minute
        self.structures[gid] = {"gid": gid, "spot": spot, "kind": self.KIND, "lot": lot, "qty": qty,
                                "status": "opening", "late": bool(late), "entry_m": entry_m,
                                "legs": [[o, k, sd] for o, k, sd in legs], "refs": refs}
        filled: list[ValidatedPosition] = []
        order = sorted(range(len(legs)), key=lambda i: -legs[i][2])          # longs (+1) first
        for i in order:
            o, k, sd = legs[i]
            c = cons[i]
            x = lq[c.tradingsymbol]
            try:
                oid, fill = paper_marketable(c.tradingsymbol, "NFO", "SELL" if sd < 0 else "BUY", qty, "NRML", x,
                                             f"{self.TAG}-{'S' if sd < 0 else 'B'}")
            except Exception as exc:
                self._error(f"entry {c.tradingsymbol}", exc)
                self._unwind(filled, lq, "partial_structure")
                self.structures[gid]["status"] = "failed"
                return "partial_structure" if filled else "order_failed"
            sebi_compliance.record_order_id(self.name, c.tradingsymbol, oid)
            pt = PlannedTrade(symbol=c.tradingsymbol, side=sd, qty=qty, entry_ref=round(refs[i], 4),
                              entry_t=entry_t.strftime("%H:%M"), exit_t=self.EXIT_T.strftime("%H:%M"), key=k)
            filled.append(self._open(pt, "NRML", "NFO", fill, oid, overnight=True, group=gid,
                                     meta={"opt": o, "strike": k, "expiry": today.isoformat(), "spot": spot,
                                           "leg": i, "stop_px": None, "stop_from": entry_m}))
        self.structures[gid]["status"] = "open"
        out["opened"] = [p.symbol for p in filled]
        out["gid"] = gid
        logger.info("[{}] {} opened {} x{} (spot {:.2f}): {}", self.name, gid, self.KIND, qty, spot,
                    ", ".join(f"{p.side} {p.symbol} @ {p.entry_px:.2f}" for p in filled))
        return ""

    def _buy_back(self, pos: ValidatedPosition, quote: dict, note: str, kind: str = "normal") -> Optional[float]:
        """Close one leg at the touch: a short is bought back, a long sold."""
        if not self._still_open(pos):
            return None
        side = "BUY" if pos.side == "SELL" else "SELL"
        try:
            _oid, fill = paper_marketable(pos.symbol, "NFO", side, pos.qty, "NRML", quote or {}, f"{self.TAG}-X")
        except Exception as exc:
            self._error(f"exit {pos.symbol}", exc)
            return None
        net = self._close(pos, fill, note, kind=kind)
        self._mark_closed(pos.group)
        return net

    def _hedge_open(self, long_pos: ValidatedPosition, legs: list[ValidatedPosition]) -> bool:
        """True while a short leg of the same option type (the one this long protects) is still open."""
        typ = long_pos.meta.get("opt")
        return any(p.side == "SELL" and p.meta.get("opt") == typ and self._still_open(p) for p in legs)

    def _close_all(self, legs: list[ValidatedPosition], q: dict, note: str) -> list[str]:
        """Buy back the shorts first; sell a long only once no short of its option type is left open, so a short
        whose quote is missing or whose buy-back failed keeps its wing (never a naked short; the next run retries)."""
        done = []
        for p in sorted(legs, key=lambda p: 0 if p.side == "SELL" else 1):     # shorts first
            if p.side != "SELL" and self._hedge_open(p, legs):
                self._skip(p.symbol, "hedge_kept:short_open", stage="exit")
                continue
            x = (q or {}).get(p.symbol) or {}
            if not (float(x.get("ask") or 0) > 0 or float(x.get("bid") or 0) > 0 or float(x.get("ltp") or 0) > 0):
                self._skip(p.symbol, "no_data:exit_quote", stage="exit")
                continue
            if self._buy_back(p, x, note) is not None:
                done.append(p.symbol)
        return done

    def _unwind(self, filled: list[ValidatedPosition], lq: dict, kind: str) -> None:
        """A failed entry: buy back the filled shorts first, then sell only the longs no open short still needs."""
        if filled:
            logger.critical("[{}] {} — closing {} filled leg(s)", self.name, kind, len(filled))
        for pos in sorted(filled, key=lambda p: 0 if p.side == "SELL" else 1):
            if pos.side != "SELL" and self._hedge_open(pos, filled):
                self._skip(pos.symbol, "hedge_kept:short_open", stage="entry")
                continue
            self._deviation(kind, pos.symbol, "unwound")
            self._buy_back(pos, lq.get(pos.symbol) or {}, f"{kind}: unwound", kind=kind)

    @serialized
    async def check_stops(self) -> list[str]:
        now = self._now()
        today, t = now.date(), now.time().replace(tzinfo=None)
        legs = [p for p in self.positions() if p.meta.get("expiry") == today.isoformat()]
        if not legs or t >= self.EXIT_T:
            return []
        # an aborted entry whose unwind left legs open (status failed): retry closing them every minute, whatever
        # the strategy's stop rule (shorts first, a long kept while its short is open)
        aborted = [p for p in legs if (self.structures.get(p.group) or {}).get("status") == "failed"]
        if aborted:
            qa = await asyncio.to_thread(VD.quotes, [f"NFO:{p.symbol}" for p in aborted])
            done = self._close_all(aborted, qa, "partial_structure: unwound (retry)")
            legs = [p for p in legs if p not in aborted]
            if not legs:
                return done
        if self.COMB_STOP is None or t < self.ENTRY_DEADLINE:
            return []
        q = await asyncio.to_thread(VD.quotes, [f"NFO:{p.symbol}" for p in legs])
        note = f"combined stop {self.COMB_STOP:.0%} of the credit"
        sts = [self.structures.get(g) for g in {p.group for p in legs}]
        if any(st and st.get("stopping") for st in sts):
            # the structure already stopped: close every remaining leg without re-testing the trigger (a leg closed
            # earlier changes the remaining legs' credit and P&L, so the trigger could vanish with a leg still open)
            return self._close_all(legs, q, note)
        now_m = now.hour * 60 + now.minute
        end = self.EXIT_T.hour * 60 + self.EXIT_T.minute
        start = min(int(p.meta.get("stop_from") or 0) for p in legs)
        closes = []
        for p in legs:
            try:
                closes.append(await asyncio.to_thread(CS.leg_bars, p.symbol, today, self.EXIT_T, True))
            except Exception as exc:
                self._error(f"bars {p.symbol}", exc)
                closes.append([])
        ltps = [float(((q or {}).get(p.symbol) or {}).get("ltp") or 0) for p in legs]
        m = struct_comb_trigger(closes, [float(p.entry_ref) for p in legs],
                                [-1 if p.side == "SELL" else 1 for p in legs], self.COMB_STOP, start, end, ltps)
        if m is None:
            return []
        if m >= 0 and now_m - m > 1:
            self._deviation("stop_fill_lag", "*", f"{now_m - m} min after the triggering bar")
        for st in sts:
            if st is not None:
                st["stopping"] = now_m if m < 0 else m                        # persisted with the structure
        return self._close_all(legs, q, note)

    @serialized
    async def exit_due(self) -> list[str]:
        now = self._now()
        today, t = now.date(), now.time().replace(tzinfo=None)
        if t < self.EXIT_T:
            return []
        legs = [p for p in self.positions() if p.meta.get("expiry") == today.isoformat()]
        if not legs or t >= CLOSE_T:
            return await self.settle_due(now)
        q = await asyncio.to_thread(VD.quotes, [f"NFO:{p.symbol}" for p in legs])
        return self._close_all(legs, q, f"{self.EXIT_T.strftime('%H:%M')} exit")

    @serialized
    async def settle_due(self, now: Optional[datetime] = None) -> list[str]:
        now = now or self._now()
        today, t = now.date(), now.time().replace(tzinfo=None)
        due = [p for p in self.positions()
               if p.meta.get("expiry", "9999") < today.isoformat()
               or (p.meta.get("expiry") == today.isoformat() and t >= CLOSE_T)]
        out = []
        from kite_client import kite_client
        for p in sorted(due, key=lambda p: 0 if p.side == "SELL" else 1):
            day = date.fromisoformat(p.meta["expiry"])
            try:
                s = await asyncio.to_thread(CS.nifty_settle_close, day)
            except Exception as exc:
                self._error("settle closes", exc)
                s = None
            if s is None:
                self._skip(p.symbol, "no_data:settle_closes", stage="settle")
                continue
            k = float(p.meta["strike"])
            intrinsic = max(0.0, s - k) if p.meta.get("opt") == "CE" else max(0.0, k - s)
            if not self._still_open(p):
                continue
            kite_client.paper_fill_at(p.symbol, "NFO", "BUY" if p.side == "SELL" else "SELL", p.qty, "NRML",
                                      intrinsic, tag=f"{self.TAG}-SET", fill_kind="SETTLEMENT")
            self._deviation("missed_exit", p.symbol, f"settled at intrinsic {intrinsic:.2f}")
            self._close(p, intrinsic, f"settled at intrinsic (NIFTY {s:.2f})", kind="missed_exit")
            self._mark_closed(p.group)
            out.append(p.symbol)
        return out

    def get_status(self) -> dict:
        st = super().get_status()
        st.update({"structure": self.KIND, "comb_stop": self.COMB_STOP, "sizing": self.SIZING})
        return st


_LIVE_ONLY = ["s = NIFTY 50 quote at 09:20 (lab: the 09:19 bar close)",
              "entry refs and sizing from the legs' LTPs; longs bought at the ask, shorts sold at the bid (lab: the "
              "09:20 bar opens -+ max(0.05, 1 %))",
              "exits at the touch, shorts first (lab: the exit bar's open -+ max(0.05, 1 %))",
              "a leg left open past 15:30 settles at intrinsic (missed_exit)"]


class JadeLizardAgent(ExpiryStructureAgent):
    """JADE-exp: NIFTY expiry-day jade lizard at 09:20 (short 1 % OTM PE, short CE >= s x 1.005, long CE 100 points
    above), combined stop at a loss of 100 % of the credit, out 15:15."""
    name = "opt_jade_exp"
    SETTING = "jade_exp"
    LAB_ID = "JADE-exp"
    VERSION = "JADE-exp/v1"
    TAG = "VAL-JDL"
    GID_PREFIX = "JDL"
    KIND = "JADE"
    SIZING = "sell"
    COMB_STOP = 1.0
    EXIT_T = dtime(15, 15)
    WHY_NOT = "passed the screen, FINAL, the year rule and the same-bet rule on real 1-minute prices but DSR 0 at " \
              "the lab's N; paper measurement only"
    NEXT_JOBS = {"entry": "09:20:02 on a NIFTY weekly expiry day",
                 "stops": "every minute 09:21-15:14 (combined: loss >= 100 % of the credit)", "exit": "15:15:00",
                 "settle": "after 15:30 only if a leg is still open"}
    LAB_EXPECTATION = {
        "ALL": {"n": 259, "net": 57848, "pf": 1.40, "win_rate": 0.672, "worst_day": -10389},
        "FINAL": {"n": 75, "net": 38839, "pf": 2.25},
        "corr_with": {"opt_straddle_cost": 0.116, "opt_straddle_re": 0.014, "opt_st30_sell": 0.008},
        "dsr": 0.0, "proven": False,
        "study": "stratlab/regular_batch2.py JADE-exp, stratlab/REGULAR_BATCH2.md",
        "data": "Hugging Face thetrademarkk/india-index-options-1m, 2021-05..2026-07 (CC-BY-NC, research only)",
        "live_only_guards": _LIVE_ONLY + ["the combined stop is checked once a minute on completed 1-minute closes "
                                          "and the live LTPs (lab: next bar's open)"],
    }


class WideCondorAgent(ExpiryStructureAgent):
    """IC_WIDE-exp: NIFTY expiry-day iron condor at 09:20 (short the 1 % OTM CE / PE, long the 2 % OTM CE / PE), Rs 1 L
    of maximum loss, no stop, out 15:20."""
    name = "opt_icwide_exp"
    SETTING = "icwide_exp"
    LAB_ID = "IC_WIDE-exp"
    VERSION = "IC_WIDE-exp/v1"
    TAG = "VAL-ICW"
    GID_PREFIX = "ICW"
    KIND = "IC_WIDE"
    SIZING = "defined"
    COMB_STOP = None
    EXIT_T = dtime(15, 20)
    WHY_NOT = "passed the screen, FINAL, the year rule and the same-bet rule on real 1-minute prices but DSR 0 at " \
              "the lab's N; paper measurement only"
    NEXT_JOBS = {"entry": "09:20:02 on a NIFTY weekly expiry day", "stops": "none (defined risk)",
                 "exit": "15:20:00", "settle": "after 15:30 only if a leg is still open"}
    LAB_EXPECTATION = {
        "ALL": {"n": 258, "net": 239339, "pf": 1.34, "win_rate": 0.915, "worst_day": -103573},
        "FINAL": {"n": 74, "net": 37158, "pf": 1.14},
        "corr_with": {"opt_straddle_cost": 0.008, "opt_straddle_re": -0.106, "opt_st30_sell": -0.049,
                      "opt_jade_exp": 0.547},
        "dsr": 0.0, "proven": False,
        "study": "stratlab/regular_batch2.py IC_WIDE-exp, stratlab/REGULAR_BATCH2.md",
        "data": "Hugging Face thetrademarkk/india-index-options-1m, 2021-05..2026-07 (CC-BY-NC, research only)",
        "live_only_guards": _LIVE_ONLY,
    }
