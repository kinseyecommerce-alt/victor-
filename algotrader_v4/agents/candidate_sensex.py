"""
agents/candidate_sensex.py — SENSEX expiry-day ATM straddles (stratlab/regular_sensex.py A_1030 / A_1200,
stratlab/REGULAR_SENSEX.md) as PAPER candidate agents. Owner's request 24 Dec 2026 ("Yes build both sensex agents").

NOT PROVEN: both passed the screen, their FINAL look and the year rule on real 1-minute BSE option prices, but on 144
expiry days only (the lab's minimum trade count had to be lowered) and with DSR 0 at the lab's N. PAPER only, off unless
VALIDATED_SENSEX_1030_ENABLED / VALIDATED_SENSEX_1200_ENABLED is true.

The rules are opt_straddle_1030's / opt_straddle_1200's on another index, so everything except the underlying is
ExpiryStraddleAgent (candidate_straddle.py): the entry, the once-a-minute leg stops, the exit and the settlement.
  day     SENSEX expiry day only (Kite's nearest listed SENSEX option expiry in the BFO master == today)
  strike  BSE SENSEX quote rounded to the 100-point grid; CE + PE of today's expiry, exchange BFO, both or nothing
  size    lots = max(1, floor(Rs 5 L / (2 legs x 12 % x spot x lot))), at most 1,000 units a leg
  exit    15:15 for BOTH (the study's exit; NIFTY's 12:00 straddle leaves at 15:20)
An empty BFO instrument master is an error ("no_contract"), never read as "not an expiry day".
"""
from __future__ import annotations

from datetime import date, time as dtime
from typing import Optional

import agents.candidate_straddle as CS
from agents.validated_base import fingerprint
from ist_clock import now_ist  # noqa: F401  (ValidatedAgent._now reads the clock from the agent's own module)
from stratlab import regular_opt_engine as ROE
from stratlab import regular_options as RO
from stratlab import regular_sensex as RS

UNDERLYING = RS.SYM                                  # "SENSEX"
SENSEX_TOKEN = 265                                   # BSE:SENSEX, used when the BSE master has no row
STEP, MAX_UNITS = ROE.STEP[UNDERLYING], ROE.MAX_UNITS[UNDERLYING]
STUDY = {"A_1030": ("10:30", 0.30), "A_1200": ("12:00", 0.40)}
LAB_FINGERPRINT = fingerprint(ROE.simulate, ROE.units, ROE.haircut, ROE.atm, RO.straddle, RO.s_str,
                              consts={"SELL_MARGIN_RS": ROE.SELL_MARGIN_RS, "NAKED_MARGIN_PCT": ROE.NAKED_MARGIN_PCT,
                                      "MAX_UNITS": MAX_UNITS, "STEP": STEP, "STUDY": STUDY})


class SensexStraddleAgent(CS.ExpiryStraddleAgent):
    UNDERLYING = UNDERLYING
    EXCHANGE = "BFO"
    SPOT_EXCHANGE, SPOT_QUOTE = "BSE", "SENSEX"
    LAB_FINGERPRINT = LAB_FINGERPRINT
    EXIT_T = dtime(15, 15)
    NOT_DAY = "not_sensex_expiry_day"
    WHY_NOT = "passed on real 1-minute prices but on 144 expiry days only and DSR 0 at the lab's N; paper " \
              "measurement only"

    def _expiry_today(self, today: date) -> bool:
        import options_resolver as ORS
        listed = ORS.listed_expiries(self.UNDERLYING, today, skip_today=False)
        if not listed:
            raise RuntimeError("no SENSEX options in Kite's BFO instrument master")
        return listed[0] == today

    def _atm(self, spot: float) -> int:
        return int(round(float(spot) / STEP) * STEP)

    def _qty(self, spot: float, lot: int) -> int:
        lots = max(1, int(ROE.SELL_MARGIN_RS // (2 * ROE.NAKED_MARGIN_PCT * float(spot) * int(lot))))
        return min(lots * int(lot), (MAX_UNITS // int(lot)) * int(lot))

    def _default_lot(self, today: date) -> int:
        return ROE.lot_size(UNDERLYING, today)

    def _settle_close(self, day: date) -> Optional[float]:
        from kite_client import kite_client
        try:
            tok = int(kite_client.get_instrument_tokens(["SENSEX"], "BSE").get("SENSEX") or 0)
        except Exception:
            tok = 0
        return CS.nifty_settle_close(day, tok or SENSEX_TOKEN)


def _guards(t: str, before: str) -> list[str]:
    return [f"spot = BSE SENSEX quote at {t} (lab: the {before} bar close)",
            f"entry at the bid (lab: {t} bar open less max(0.05, 1 %))",
            "stop checked once a minute; filled at the current ask (lab: max(level, bar open))",
            "a leg left open past 15:30 settles at intrinsic (missed_exit)",
            "costs use NSE's option rates (BSE's exchange fee is slightly lower)"]


DATA = "Hugging Face thetrademarkk/india-index-options-1m, SENSEX 2023-08..2026-07 (CC-BY-NC, research only)"


class Sensex1030Agent(SensexStraddleAgent):
    """A_1030: on a SENSEX expiry day sell the ATM straddle at 10:30, 30 % per-leg stops, out at 15:15."""
    name = "opt_sensex_1030"
    SETTING = "sensex_1030"
    LAB_ID = "SENSEX_A_1030"
    VERSION = "SENSEX_A_1030/v1"
    TAG = "VAL-X10"
    GID_PREFIX = "X10"
    ENTRY_T, ENTRY_DEADLINE = dtime(10, 30), dtime(10, 31)
    STOP = STUDY["A_1030"][1]
    NEXT_JOBS = {"entry": "10:30:00 on a SENSEX expiry day", "stops": "every minute 10:31-15:14", "exit": "15:15:00",
                 "settle": "after 15:30 only if a leg is still open"}
    LAB_EXPECTATION = {"ALL": {"n": 144, "net": 79179, "pf": 1.67, "net_per_trade": 550, "worst_day": -5639},
                       "FINAL": {"net": 34619, "pf": 2.29}, "dsr": 0.0, "proven": False,
                       "study": "stratlab/regular_sensex.py A_1030, stratlab/REGULAR_SENSEX.md", "data": DATA,
                       "live_only_guards": _guards("10:30", "10:29")}


class Sensex1200Agent(SensexStraddleAgent):
    """A_1200: on a SENSEX expiry day sell the ATM straddle at 12:00, 40 % per-leg stops, out at 15:15."""
    name = "opt_sensex_1200"
    SETTING = "sensex_1200"
    LAB_ID = "SENSEX_A_1200"
    VERSION = "SENSEX_A_1200/v1"
    TAG = "VAL-X12"
    GID_PREFIX = "X12"
    ENTRY_T, ENTRY_DEADLINE = dtime(12, 0), dtime(12, 1)
    STOP = STUDY["A_1200"][1]
    NEXT_JOBS = {"entry": "12:00:00 on a SENSEX expiry day", "stops": "every minute 12:01-15:14", "exit": "15:15:00",
                 "settle": "after 15:30 only if a leg is still open"}
    LAB_EXPECTATION = {"ALL": {"n": 144, "net": 93088, "pf": 2.21, "net_per_trade": 646, "worst_day": -5489},
                       "FINAL": {"net": 23162, "pf": 2.02}, "dsr": 0.0, "proven": False,
                       "study": "stratlab/regular_sensex.py A_1200, stratlab/REGULAR_SENSEX.md", "data": DATA,
                       "live_only_guards": _guards("12:00", "11:59")}
