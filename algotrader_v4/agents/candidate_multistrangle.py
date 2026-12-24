"""
agents/candidate_multistrangle.py - NK_K2 / NK_K3 of stratlab/regular_batch9.py as PAPER candidate agents.

NOT PROVEN (stratlab/REGULAR_BATCH9.md): on real 1-minute NIFTY option prices 2021-26 both passed the screen, their FINAL
look and the frozen add rule, DSR ~0 at the lab's N. UNLIMITED RISK, held overnight: no stop works while the market is
closed (worst study trades: 7 x the credit received).

The tested rule: at 10:20 on the session exactly 2 (K2) / 3 (K3) trading sessions before the nearest NIFTY expiry sell the CE
at the first 50-point strike >= s + sd and the PE at the first <= s - sd, sd = s x VIX/100 x sqrt(calendar days to expiry /
365), VIX = India VIX's previous close, s = NIFTY at 10:20; size = Rs 5 L of margin (12 % of spot notional a leg, <= 1,800
units). When a completed 1-minute close leaves the pair at a loss >= the credit (summed price >= 2 x the entry's), both
legs are bought back; else 15:15 on the expiry day.

Reuses ExpiryStraddleAgent (orders, SEBI, unwind, exit, settlement, persistence). Different here: the entry day, the strikes
and the stop, which runs on one minute axis from the entry to the expiry day (a trigger of an earlier session still counts).
"""
from __future__ import annotations

import asyncio
import math
from datetime import date, datetime, time as dtime, timedelta
from typing import Optional

import agents.candidate_straddle as CS
import validated_data as VD
from agents.validated_base import fingerprint, serialized
from ist_clock import now_ist, is_trading_day
from stratlab import regular_batch9 as RB9
from stratlab import regular_opt_engine as ROE

DAY_MIN = 1440
OPEN_M, LAST_M = 9 * 60 + 15, 15 * 60 + 29

LAB_FINGERPRINT = fingerprint(RB9.legs_of, RB9.size, RB9.walk, RB9.up, RB9.down, ROE.haircut, ROE.lot_size,
                              consts={"IN": RB9.IN, "OUT": RB9.OUT, "STEP": RB9.STEP,
                                      "K2": RB9.VARIANTS["NK_K2"], "K3": RB9.VARIANTS["NK_K3"],
                                      "SELL_MARGIN_RS": ROE.SELL_MARGIN_RS, "NAKED_MARGIN_PCT": ROE.NAKED_MARGIN_PCT,
                                      "MAX_UNITS": ROE.MAX_UNITS["NIFTY"]})


# ── pure decision functions (the parity test drives these against the study) ────────────────────────────────────
def sessions_left(today: date, expiry: date) -> int:
    """Trading sessions after `today` up to and including `expiry` (the study's K)."""
    n, d = 0, today
    while d < expiry:
        d += timedelta(days=1)
        n += bool(is_trading_day(d))
    return n


def strangle_strikes(spot: float, vix: float, today: date, expiry: date) -> tuple[int, int]:
    """(CE strike, PE strike) of the study's 1 sd strangle (regular_batch9.legs_of "naked")."""
    sd = float(spot) * float(vix) / 100 * math.sqrt(max((expiry - today).days, 0) / 365)
    legs = RB9.legs_of("naked", float(spot), sd)
    return legs[0][0], legs[1][0]


def abs_minute(d: date, m: int) -> int:
    return d.toordinal() * DAY_MIN + int(m)


def leg_closes(symbol: str, first: date, today: date) -> list[tuple[int, float]]:
    """Completed 1-minute closes of an NFO leg, `first` .. today, as (abs_minute, close); [] if unavailable."""
    from kite_client import kite_client
    try:
        tok = int(kite_client.get_instrument_tokens([symbol], "NFO").get(symbol) or 0)
    except Exception:
        tok = 0
    if not tok:
        return []
    now = now_ist()
    cut = abs_minute(now.date(), now.hour * 60 + now.minute)          # the bar still forming is left out
    rows = kite_client.historical_data(tok, datetime.combine(first, dtime(9, 15)),
                                       datetime.combine(today, dtime(15, 30)), "minute") or []
    out = []
    for r in rows:
        ts = r["date"] if not isinstance(r["date"], str) else datetime.fromisoformat(r["date"])
        m = abs_minute(ts.date(), ts.hour * 60 + ts.minute)
        if m < cut and float(r.get("close") or 0) > 0:
            out.append((m, float(r["close"])))
    return out


class MultiDayStrangleAgent(CS.ExpiryStraddleAgent):
    """The common code; K = trading sessions between the entry day and the expiry."""
    K = 0
    LAB_FINGERPRINT = LAB_FINGERPRINT
    ENTRY_T = dtime(10, 20)
    ENTRY_DEADLINE = dtime(10, 21)
    EXIT_T = dtime(15, 15)
    STOP = None                                  # no per-leg stop
    COMB_STOP = 1.0                              # loss of 100 % of the credit = summed price at 2 x the entry
    NOT_DAY = "not_entry_day"
    WHY_NOT = "passed the screen, FINAL and the add rule on real 1-minute prices but DSR ~0 at the lab's N; unlimited " \
              "overnight risk; paper measurement only"

    def _expiry_today(self, today: date) -> bool:
        """Is today this rule's entry day (K sessions before the nearest listed expiry)?"""
        exp = self._nearest_expiry(today)
        return exp is not None and sessions_left(today, exp) == self.K

    @staticmethod
    def _nearest_expiry(today: date) -> Optional[date]:
        import options_resolver as ORS
        listed = ORS.listed_expiries(CS.UNDERLYING, today, skip_today=False)
        return listed[0] if listed else None

    async def _pick_legs(self, today: date, k: int, spot: float = 0.0):
        import options_resolver as ORS
        from agents import validated_strangle as VS
        q = await asyncio.to_thread(VD.quotes, [f"NSE:{VS.VIX_QUOTE}"])
        vix = float(((q or {}).get(VS.VIX_QUOTE) or {}).get("prev_close") or 0)
        if vix <= 0:
            try:
                vix = float(await asyncio.to_thread(VS.vix_prev_close_hist, today) or 0)
            except Exception as exc:
                self._error("vix history", exc)
        if vix <= 0:
            return "no_data:vix"
        exp = self._nearest_expiry(today)
        kc, kp = strangle_strikes(spot, vix, today, exp)
        ce = ORS.resolve_exact(CS.UNDERLYING, exp, kc, "CE")
        pe = ORS.resolve_exact(CS.UNDERLYING, exp, kp, "PE")
        return "no_contract" if ce is None or pe is None else (ce, pe)

    @serialized
    async def check_stops(self) -> list[str]:
        """Every market minute from the entry to 15:14 on the expiry day. Decided on completed 1-minute closes (as the
        study); the live LTP sum decides only while a leg has no 1-minute bar of today."""
        now = self._now()
        today, t = now.date(), now.time().replace(tzinfo=None)
        if not is_trading_day(today) or not dtime(9, 15) <= t < CS.CLOSE_T:
            return []
        hit: list[str] = []
        for gid in sorted({p.group for p in self.positions()}):
            legs = self._legs_of(gid)
            st = self.structures.get(gid) or {}
            exp = date.fromisoformat(legs[0].meta["expiry"])
            if exp < today or (exp == today and t >= self.EXIT_T):
                continue                                              # the exit / settlement jobs own it
            note, kind = "combined stop: loss of 100 % of the credit", "normal"
            if st.get("status") == "opening":                         # the process died between the two entry legs (this
                m, note, kind = -1, "partial_structure: unwound", "partial_structure"    # lock excludes a live entry)
                self._deviation("partial_structure", gid, "restored mid-entry")
            elif len(legs) == 1 and st.get("stopping"):
                m = -1                                                # the other leg's stop fill is still owed
            else:
                m = await self._trigger(legs, today, exp)
            if m is None:
                continue
            now_m = abs_minute(today, now.hour * 60 + now.minute)
            if m >= 0 and now_m - m > 1 and not (m % DAY_MIN == LAST_M and now_m % DAY_MIN <= OPEN_M + 1):
                self._deviation("stop_fill_lag", gid, f"triggering bar {m % DAY_MIN // 60:02d}:{m % DAY_MIN % 60:02d}"
                                                      f" of {date.fromordinal(m // DAY_MIN)}")
            q = await asyncio.to_thread(VD.quotes, [f"NFO:{p.symbol}" for p in legs])
            for p in legs:
                x = (q or {}).get(p.symbol) or {}
                if not (float(x.get("ask") or 0) > 0 or float(x.get("ltp") or 0) > 0):
                    self._skip(p.symbol, "no_data:stop_quote", stage="exit")
                    continue
                st["stopping"] = True                                 # persisted with the book: never half a stop
                if self._buy_back(p, x, note, kind=kind) is not None:
                    hit.append(p.symbol)
        return hit

    async def _trigger(self, legs: list, today: date, exp: date) -> Optional[int]:
        first = date.fromisoformat(legs[0].opened[:10])
        start = abs_minute(first, int(legs[0].meta.get("stop_from") or RB9.IN))
        closes = []
        for p in legs:
            try:
                closes.append(await asyncio.to_thread(leg_closes, p.symbol, first, today))
            except Exception as exc:
                self._error(f"bars {p.symbol}", exc)
                closes.append([])
        quote_sum = 0.0
        d0 = abs_minute(today, 0)
        if any(not any(m >= d0 for m, _c in cs) for cs in closes):
            q = await asyncio.to_thread(VD.quotes, [f"NFO:{p.symbol}" for p in legs])
            ltps = [float(((q or {}).get(p.symbol) or {}).get("ltp") or 0) for p in legs]
            quote_sum = sum(ltps) if all(x > 0 for x in ltps) else 0.0
        return CS.comb_trigger(closes, [float(p.entry_ref) for p in legs], self.COMB_STOP, start,
                               abs_minute(exp, RB9.OUT), quote_sum)

    async def _sell_straddle(self, today, gid, entry_t, late, out) -> str:
        reason = await super()._sell_straddle(today, gid, entry_t, late, out)
        if not reason and gid in self.structures:
            legs = self._legs_of(gid)
            self.structures[gid].update({"day": today.isoformat(), "expiry": legs[0].meta["expiry"],
                                         "strikes": [p.meta["strike"] for p in legs],
                                         "credit": round(sum(p.entry_px for p in legs), 2)})
            self._save_book(force=True)
        return reason

    def get_status(self) -> dict:
        st = super().get_status()
        st.update({"k": self.K, "comb_stop": self.COMB_STOP})
        return st


_JOBS = {"stops": "every market minute until 15:14 on the expiry day (both legs out when the loss reaches the credit)",
         "exit": "15:15:00 on the expiry day", "settle": "after 15:30 only if a leg is still open"}
_GUARDS = ["spot = NIFTY 50 quote at 10:20 (study: the 10:19 bar close)",
           "entry at the bid (study: 10:20 bar open less max(0.05, 1 %))",
           "stop checked once a minute on completed closes; filled at the current ask (study: the next bar's open)",
           "a leg left open past 15:30 on the expiry day settles at intrinsic (missed_exit)"]
_DATA = "Hugging Face thetrademarkk/india-index-options-1m, 2021-05..2026-07 (CC-BY-NC, research only)"


class StrangleK2Agent(MultiDayStrangleAgent):
    """NK_K2: 1 sd NIFTY strangle sold two sessions before the expiry."""
    name = "opt_strangle_k2"
    SETTING = "strangle_k2"
    K = 2
    LAB_ID = "NK_K2"
    VERSION = "NK_K2/v1"
    TAG = "VAL-NK2"
    GID_PREFIX = "NK2"
    NEXT_JOBS = {"entry": "10:20:00 two trading sessions before a NIFTY expiry", **_JOBS}
    LAB_EXPECTATION = {
        "ALL": {"n": 259, "net": 223400, "pf": 1.49, "net_per_trade": 863, "worst": -26208, "max_dd": 49518},
        "FINAL": {"net": 87000, "pf": 1.69}, "corr_max": 0.25, "dsr": 0.0, "proven": False,
        "study": "stratlab/regular_batch9.py NK_K2, stratlab/REGULAR_BATCH9.md", "data": _DATA,
        "live_only_guards": _GUARDS}


class StrangleK3Agent(MultiDayStrangleAgent):
    """NK_K3: 1 sd NIFTY strangle sold three sessions before the expiry."""
    name = "opt_strangle_k3"
    SETTING = "strangle_k3"
    K = 3
    LAB_ID = "NK_K3"
    VERSION = "NK_K3/v1"
    TAG = "VAL-NK3"
    GID_PREFIX = "NK3"
    NEXT_JOBS = {"entry": "10:20:00 three trading sessions before a NIFTY expiry", **_JOBS}
    LAB_EXPECTATION = {
        "ALL": {"n": 254, "net": 267500, "pf": 1.57, "net_per_trade": 1053, "worst": -30792, "max_dd": 56148},
        "FINAL": {"net": 39000, "pf": 1.22}, "corr_max": 0.42, "dsr": 0.0, "proven": False,
        "study": "stratlab/regular_batch9.py NK_K3, stratlab/REGULAR_BATCH9.md", "data": _DATA,
        "live_only_guards": _GUARDS}
