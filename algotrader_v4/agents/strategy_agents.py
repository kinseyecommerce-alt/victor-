"""
agents/strategy_agents.py — the registry of the kept strategies (ALL_AGENTS).

Every kept strategy is a lab-validated, PAPER-only agent driven by platform_scheduler jobs (scheduled = True);
the legacy tick agents were removed in the core rebuild (REBUILD.md). The name of this module and of ALL_AGENTS
are kept: the paper book, the shadow registry, the scheduler and the tests address the agents through it.

    auc_fade    AUC-FADE-3PCT / -2PCT (VALIDATED_AUCTION_VARIANT)   candidate (not executable as tested)
    attn_on     SWING-ATTN-ON-3X                                    candidate (negative at CNC costs)
    vrp_winged  VRP-STRANGLE-016-WINGED                             candidate (model-priced)
    pead_h60    EV-PEAD-LONG-H60 (VALIDATED_PEAD_ENABLED, default off) candidate (DSR 0.51)
    vrp_naked   VRP-STRANGLE-016-NAKED (VALIDATED_STRANGLE_NAKED_ENABLED, default off) candidate (unlimited risk)
"""
from __future__ import annotations

from ist_clock import now_ist  # noqa: F401  (module-level clock some tests patch)
from agents.base_agent import BaseAgent
from agents.validated_auction import AuctionFadeAgent
from agents.validated_attention import AttentionOvernightAgent
from agents.validated_strangle import (WingedStrangleAgent, NakedStrangleAgent, IronCondorAgent,
                                      FridayCondorAgent)
from agents.builder_promoted import BuilderPromotedAgent
from agents.candidate_straddle import (ExpiryStraddleAgent, CostStopStraddleAgent, ReentryStraddleAgent,
                                       LateStraddleAgent, CombStopStraddleAgent, Straddle1030Agent,
                                       Straddle1200Agent, Premium10Agent)
from agents.candidate_supertrend import SupertrendSellAgent
from agents.candidate_structures import JadeLizardAgent, WideCondorAgent
from agents.candidate_gapclose import GapCloseAgent
from agents.candidate_gaphalf import GapHalfAgent
from agents.candidate_rightsshort import RightsShortAgent
from agents.candidate_iposhort import IpoShortAgent
from agents.candidate_splitshort import SplitShortAgent
from agents.candidate_banshort import BanShortAgent
from agents.candidate_multistrangle import StrangleK2Agent, StrangleK3Agent
from agents.candidate_sensex import Sensex1030Agent, Sensex1200Agent
from agents.candidate_sensexmove import SensexMoveAgent
from agents.candidate_expiryweek import ExpiryWeekAgent
from agents.candidate_panicbuy import PanicBuyAgent
from agents.holding_next50gold import Next50GoldAgent
from agents.candidate_settle import SettleNiftyAgent, SettleSensexAgent
from agents.validated_pead import PeadCandidateAgent

ALL_AGENTS: dict[str, BaseAgent] = {
    "auc_fade": AuctionFadeAgent(),
    "attn_on": AttentionOvernightAgent(),
    "vrp_winged": WingedStrangleAgent(),
    "pead_h60": PeadCandidateAgent(),
    "vrp_naked": NakedStrangleAgent(),       # VALIDATED_STRANGLE_NAKED_ENABLED (default off)
    "opt_ic2510": IronCondorAgent(),         # VALIDATED_IC2510_ENABLED (default off)
    "opt_wcfri": FridayCondorAgent(),        # VALIDATED_WCFRI_ENABLED (default off)
    "bld_promoted": BuilderPromotedAgent(),  # VALIDATED_BUILDER_PROMOTED_ENABLED (default off)
    "opt_straddle_exp": ExpiryStraddleAgent(),  # VALIDATED_STRADDLE_EXP_ENABLED (default off)
    "opt_straddle_cost": CostStopStraddleAgent(),  # VALIDATED_STRADDLE_COST_ENABLED (default off)
    "opt_straddle_re": ReentryStraddleAgent(),     # VALIDATED_STRADDLE_RE_ENABLED (default off)
    "opt_straddle_late": LateStraddleAgent(),      # VALIDATED_STRADDLE_LATE_ENABLED (default off)
    "opt_straddle_comb": CombStopStraddleAgent(),  # VALIDATED_STRADDLE_COMB_ENABLED (default off)
    "opt_st30_sell": SupertrendSellAgent(),        # VALIDATED_ST30_SELL_ENABLED (default off)
    "opt_jade_exp": JadeLizardAgent(),             # VALIDATED_JADE_EXP_ENABLED (default off)
    "opt_icwide_exp": WideCondorAgent(),           # VALIDATED_ICWIDE_EXP_ENABLED (default off)
    "opt_straddle_1030": Straddle1030Agent(),      # VALIDATED_STRADDLE_1030_ENABLED (default off)
    "opt_straddle_1200": Straddle1200Agent(),      # VALIDATED_STRADDLE_1200_ENABLED (default off)
    "opt_prem10": Premium10Agent(),                # VALIDATED_PREM10_ENABLED (default off)
    "gap_close": GapCloseAgent(),                  # VALIDATED_GAP_CLOSE_ENABLED (default off)
    "gap_half": GapHalfAgent(),                    # VALIDATED_GAP_HALF_ENABLED (default off)
    "opt_strangle_k2": StrangleK2Agent(),          # VALIDATED_STRANGLE_K2_ENABLED (default off)
    "opt_strangle_k3": StrangleK3Agent(),          # VALIDATED_STRANGLE_K3_ENABLED (default off)
    "opt_sensex_1030": Sensex1030Agent(),          # VALIDATED_SENSEX_1030_ENABLED (default off)
    "opt_sensex_1200": Sensex1200Agent(),          # VALIDATED_SENSEX_1200_ENABLED (default off)
    "opt_sensex_move": SensexMoveAgent(),          # VALIDATED_SENSEX_MOVE_ENABLED (default off)
    "next50_gold": Next50GoldAgent(),              # VALIDATED_NEXT50_GOLD_ENABLED (default off)
    "panic_buy": PanicBuyAgent(),                  # VALIDATED_PANIC_BUY_ENABLED (default off)
    "opt_settle_nifty": SettleNiftyAgent(),        # VALIDATED_SETTLE_NIFTY_ENABLED (default off)
    "opt_settle_sensex": SettleSensexAgent(),      # VALIDATED_SETTLE_SENSEX_ENABLED (default off)
    "fut_expiry_week": ExpiryWeekAgent(),          # VALIDATED_EXPIRY_WEEK_ENABLED (default off)
    "split_short": SplitShortAgent(),              # VALIDATED_SPLIT_SHORT_ENABLED (default off)
    "rights_short": RightsShortAgent(),            # VALIDATED_RIGHTS_SHORT_ENABLED (default off)
    "ipo_short": IpoShortAgent(),                  # VALIDATED_IPO_SHORT_ENABLED (default off)
    "ban_short": BanShortAgent(),                  # VALIDATED_BAN_SHORT_ENABLED (default off)
}

# ONE definition of "proven" (22 Nov 2026), used by the app, the API and the dashboard. A strategy is proven only if
# ALL three hold:
#   1. luck test: Deflated Sharpe >= 0.95 at the CURRENT trial count N (the builder's N, which never shrinks);
#   2. executable as tested: the tested entry and exit can be placed with real orders at the tested moments;
#   3. positive after the costs of the instrument actually held (and at the 5 bps stress).
# Everything else is a candidate: paper only. Before 22 Nov "proven" meant "passed the pre-registered protocol in
# both eras", which marked auc_fade and attn_on proven; the lab README and the pinned forward-lab rule keep their own
# older wording (pinned files are never rewritten).
PROVEN = {"auc_fade": False, "attn_on": False, "vrp_winged": False, "pead_h60": False, "vrp_naked": False,
          "opt_ic2510": False, "opt_wcfri": False, "bld_promoted": False,
          "opt_straddle_exp": False, "opt_straddle_cost": False, "opt_straddle_re": False,
          "opt_straddle_late": False, "opt_straddle_comb": False,
          "opt_st30_sell": False, "opt_jade_exp": False, "opt_icwide_exp": False,
          "opt_straddle_1030": False, "opt_straddle_1200": False, "opt_prem10": False,
          "gap_close": False, "gap_half": False,
          "opt_strangle_k2": False, "opt_strangle_k3": False,
          "opt_sensex_1030": False, "opt_sensex_1200": False,
          "split_short": False, "rights_short": False, "ipo_short": False, "ban_short": False, "opt_sensex_move": False, "fut_expiry_week": False,
          "opt_settle_nifty": False, "opt_settle_sensex": False, "panic_buy": False, "next50_gold": False}
WHY_NOT_PROVEN = {
    "auc_fade": "signal and entry use the final 09:15 auction price, which is not known while pre-open orders can "
                "be placed (not executable as tested); DSR below 0.95 at the current N. Its optional trailing stop "
                "(stratlab/REGULAR_BATCH24.md) is no more proven: DSR 0, a loss when every entry is 0.3 % worse",
    "attn_on": "held as a delivery (CNC) position, and at CNC costs the lab result is negative on FINAL "
               "(-7.5 bps/trade); DSR below 0.95 at the current N",
    "vrp_winged": "passed only on modelled option prices; re-priced on real NSE closes (stratlab/STRANGLE_REALPRICE.md) "
                  "the real credit is 0.755 of the model (wings cost 1.73x) and the lab record turns from +Rs 1.95 L to "
                  "about -Rs 0.97 L (PF 0.88); fails its own 80 % credit bar",
    "pead_h60": "DSR 0.51 at the fair trial count N = 9 (needs 0.95); excess over NIFTY since 2018 not significant",
    "vrp_naked": "positive on real NSE closes (credit 0.898 of the model, PF 1.22) but the luck test at the current N "
                 "is not met (2023-26 t of the model result 1.49), and it carries unlimited risk (no wings)",
    "opt_ic2510": "proven only on modelled prices; on real NSE closes the credit is 0.802 of the model and the "
                  "2023-26 result turns negative (PF 0.95)",
    "opt_wcfri": "proven only on modelled prices; on real NSE closes it stays positive (PF 1.17) but keeps only 0.657 "
                 "of the modelled credit (bar 0.80); luck test at the current N not met",
    "bld_promoted": "each promoted strategy passed the builder's luck test (DSR >= 0.95 at its N), but they enter at "
                    "the 09:15 auction print, which is not known while pre-open orders can be placed (not executable "
                    "as tested), and their edge per trade is small next to real fill costs",
    "opt_straddle_exp": "the expiry-day 09:20 straddle with a 50 % leg stop passed the lab screen and FINAL on real "
                        "1-minute option prices (259 trades, PF 1.51) but its DSR is 0.01 at the lab's N "
                        "(stratlab/STRADDLE920.md): not separable from luck",
    "opt_straddle_cost": "regular expiry-day straddle (50 % leg stop, then the other leg's stop at cost): passed the "
                         "screen and FINAL on real 1-minute option prices (259 trades, PF 1.77; FINAL PF 1.54) but DSR "
                         "0 at the lab's N (stratlab/REGULAR_OPTIONS.md): not separable from luck",
    "opt_straddle_re": "regular expiry-day straddle (25 % leg stops, 12:30 re-entry when both stopped): passed the "
                       "screen and FINAL on real 1-minute option prices (259 trades, PF 1.65; FINAL PF 1.57) but DSR 0 "
                       "at the lab's N (stratlab/REGULAR_OPTIONS.md): not separable from luck",
    "opt_straddle_late": "regular expiry-day straddle sold at 14:30 (40 % leg stops, out 15:20): passed the screen, "
                         "FINAL (PF 1.95) and the same-bet rule on real 1-minute option prices but DSR ~0 at the lab's "
                         "N (stratlab/REGULAR_OPTIONS.md section 4): not separable from luck",
    "opt_straddle_comb": "regular expiry-day 09:20 straddle with one combined 30 % stop: passed the screen, FINAL (PF "
                         "1.31) and the same-bet rule on real 1-minute option prices but DSR ~0 at the lab's N "
                         "(stratlab/REGULAR_OPTIONS.md section 4): not separable from luck",
    "opt_st30_sell": "sells the NIFTY ATM option against each 30-minute Supertrend flip (30 % stop): of 92 indicator / "
                     "timeframe variants the only one that passed the screen, FINAL (PF 1.26) and the same-bet rule on "
                     "real 1-minute option prices, but its first half made ~Rs 7 k, 2022 lost Rs 1.0 L and DSR is 0 "
                     "(stratlab/REGULAR_OPTIONS.md section 5): not separable from luck",
    "opt_jade_exp": "expiry-day 09:20 NIFTY jade lizard (short 1 % OTM put, short call spread, stop at 100 % of the "
                    "credit): passed the screen, FINAL (PF 2.25), the year rule and the same-bet rule on real 1-minute "
                    "option prices, but DSR 0 at the lab's N (stratlab/REGULAR_BATCH2.md): not separable from luck",
    "opt_icwide_exp": "expiry-day 09:20 NIFTY iron condor (short 1 % / long 2 % OTM, no stop, out 15:20): passed the "
                      "screen, FINAL (PF 1.14), the year rule and the same-bet rule on real 1-minute option prices, but "
                      "DSR 0 at the lab's N, 2025 lost Rs 25 k and the worst day lost Rs 1.04 L "
                      "(stratlab/REGULAR_BATCH2.md): not separable from luck",
    "opt_straddle_1030": "expiry-day NIFTY ATM straddle sold at 10:30 (30 % leg stops, out 15:15): passed the screen, "
                         "FINAL (PF 1.55), the year rule and the same-bet rule on real 1-minute option prices, but DSR "
                         "~0 at the lab's N (stratlab/REGULAR_BATCH4.md): not separable from luck",
    "opt_straddle_1200": "expiry-day NIFTY ATM straddle sold at 12:00 (40 % leg stops, out 15:20): passed the screen, "
                         "FINAL (PF 1.64), the year rule and the same-bet rule on real 1-minute option prices, but DSR "
                         "~0 at the lab's N (stratlab/REGULAR_BATCH4.md): not separable from luck",
    "opt_prem10": "expiry-day 09:20 NIFTY strangle of the ~Rs 10 OTM call and put (100 % leg stops, out 15:15): passed "
                  "the screen, FINAL (PF 2.52), the year rule and the same-bet rule on real 1-minute option prices, but "
                  "DSR ~0 at the lab's N and it earns ~Rs 220 an expiry day (stratlab/REGULAR_BATCH4.md): not "
                  "separable from luck",
    "gap_close": "fade of 3-8 % opening-auction gaps held to the close (GF3_8, stratlab/REGULAR_BATCH5.md: 3,303 trades "
                 "2013-2026 on daily bars, PF 1.55, FINAL PF 1.43, 14/14 years positive) but DSR 0 at the lab's N, "
                 "the signal uses the final auction print (not executable as tested) and it is auc_fade's bet held "
                 "longer: not separable from luck",
    "gap_half": "fade of 2-8 % opening-auction gaps with a target at half the gap, else out after 15 minutes (AF2_HALF, "
                "stratlab/OPEN_SCALP.md: 13,156 trades 2016-2026 on 1-minute bars, PF 1.36, FINAL PF 1.15) but DSR 0 at "
                "the lab's N, FINAL barely positive at 10 bps slippage, the signal uses the final auction print (not "
                "executable as tested) and the target fill is assumed: not separable from luck",
    "opt_strangle_k2": "1 sd NIFTY strangle sold 2 sessions before expiry, out at a loss of the credit or on expiry day "
                       "(NK_K2, stratlab/REGULAR_BATCH9.md: 259 trades on real 1-minute prices, PF 1.49, FINAL PF 1.69) "
                       "but DSR ~0 at the lab's N and UNLIMITED overnight risk: not separable from luck",
    "opt_sensex_1030": "expiry-day SENSEX ATM straddle sold at 10:30 (30 % leg stops, out 15:15): passed the screen, FINAL "
                       "(PF 2.29) and the year rule on real 1-minute option prices, but on 144 expiry days only and DSR 0 "
                       "at the lab's N (stratlab/REGULAR_SENSEX.md): not separable from luck",
    "opt_sensex_1200": "expiry-day SENSEX ATM straddle sold at 12:00 (40 % leg stops, out 15:15): passed the screen, FINAL "
                       "(PF 2.02) and the year rule on real 1-minute option prices, but on 144 expiry days only and DSR 0 "
                       "at the lab's N (stratlab/REGULAR_SENSEX.md): not separable from luck",
    "fut_expiry_week": "holds one NIFTY future for the week after the monthly expiry (EXPIRY_WEEK, stratlab/REGULAR_BATCH33.md): did not "
                       "pass, t 1.62 on the unseen years 2005-2011 (2.0 needed); one trade a month, full market risk, no stop",
    "next50_gold": "a long-term holding (70 % NIFTY Next 50 fund, 30 % gold fund, stratlab/NEXT50_GOLD.md), not a trading edge: funds and "
                   "weights were chosen after seeing 15 years of prices, and its lead over NIFTY may be luck (t 0.5)",
    "panic_buy": "buys the 20 largest fallers after a day on which 500 shares fell 3 % (PANIC_WEAK, stratlab/REGULAR_BATCH52.md): did not "
                 "pass its study, about three panics a year, the worst one lost 24 %",
    "opt_settle_nifty": "sells the dearest and buys the cheapest NIFTY option against the settlement average at 15:20 on expiry day "
                       "(SELL_1520 / BUY_1520, stratlab/REGULAR_BATCH45.md): passed the study, but DSR 0 at the lab's N, Rs 600-800 a "
                       "trade, and untested since the settlement rule changed on 7 Dec 2026",
    "opt_settle_sensex": "sells the dearest and buys the cheapest SENSEX option against the settlement average at 15:20 on expiry day "
                       "(SELL_1520 / BUY_1520, stratlab/REGULAR_BATCH45.md): passed the study, but DSR 0 at the lab's N, Rs 600-800 a "
                       "trade, and untested since the settlement rule changed on 7 Dec 2026",
    "opt_sensex_move": "buys one SENSEX option on expiry day after the index moved 0.25 % in 15 minutes (I_H, "
                       "stratlab/REGULAR_BATCH38.md): FAILED its study's first screen - 66 trades, PF 1.23, a large loss without "
                       "its 3 best trades, and the same rule loses on NIFTY; built at the owner's request to be measured",
    "split_short": "shorts a share intraday on each of the five sessions after a split or bonus (SP_D1_5, "
                   "stratlab/REGULAR_BATCH17.md: 2,273 trades 2013-2026 on daily bars, PF 1.68, FINAL PF 1.84) but DSR 0 at the "
                   "lab's N, the idea was found in the same data it was tested on, and the profit sits in small companies "
                   "whose real fills are unknown: not separable from luck",
    "ipo_short": "shorts a young listing intraday on the three sessions around the end of the anchors' 90-day lock-in (A90_S, "
                 "stratlab/REGULAR_BATCH44.md): 744 trades, PF 1.44, FINAL 1.35, but DSR 0.06 and most of the profit came from opens that were "
                 "the day's best price. The paper run measures the real entry price and whether the broker allows the shares",
    "rights_short": "shorts a share intraday on each of the five sessions after a rights issue's ex-date (RIGHTS_S, "
                    "stratlab/REGULAR_BATCH40.md): 594 trades, PF 1.46, but it failed its own study at doubled slippage, 87 % of the "
                    "profit came from opens that were the day's best price, DSR 0. The paper run measures the real entry price",
    "ban_short": "shorts a share intraday on its first day on the exchange's F&O ban list (BANIN_S, "
                 "stratlab/REGULAR_BATCH21.md: 1,919 trades 2013-2026 on daily bars, PF 1.52, FINAL PF 1.56) but DSR 0 at the "
                 "lab's N, 2025 and 2026 slightly negative, and the study sells at the opening price: its FINAL profit is "
                 "gone when every entry is 0.5 % worse than the open - not separable from luck",
    "opt_strangle_k3": "1 sd NIFTY strangle sold 3 sessions before expiry, out at a loss of the credit or on expiry day "
                       "(NK_K3, stratlab/REGULAR_BATCH9.md: 254 trades on real 1-minute prices, PF 1.57, FINAL PF 1.22) "
                       "but DSR ~0 at the lab's N and UNLIMITED overnight risk: not separable from luck",
}
