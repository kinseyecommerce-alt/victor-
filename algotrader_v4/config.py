"""
config.py — runtime settings (pydantic-settings) read from the environment / .env at startup.

Runtime changes are applied by mutating the `settings` singleton (they last until the process restarts and are
never written back to .env). Unknown variables (fields of the removed legacy engine still set on an old deployment)
are ignored, never an error.
"""
import re
from typing import Literal

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", case_sensitive=False,
                                      extra="ignore")

    # ── Zerodha Kite ──
    kite_api_key: str = ""
    kite_api_secret: str = ""
    kite_access_token: str = ""
    kite_user_id: str = ""          # automatic daily login (user id + password + TOTP seed, vault)
    kite_password: str = ""
    kite_totp_secret: str = ""
    kite_redirect_url: str = ""     # e.g. https://yourdomain.com/auth/kite/callback
    use_kite_websocket: bool = True     # Kite WebSocket for the price feed (REST quote batch as fallback)

    # ── Telegram ──
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""

    # ── Security ──
    api_key: str = ""                   # X-API-Key header for mutating routes and the v2 API
    view_key: str = ""                  # optional read-only X-API-Key: may look (GET), can never change anything
    kill_switch_reset_secret: str = ""  # separate secret required to reset the SEBI kill switch
    admin_username: str = "admin"
    admin_password: str = ""            # plain fallback for dev only
    admin_password_hash: str = ""       # bcrypt hash — takes precedence
    jwt_secret_key: str = ""
    jwt_expire_hours: int = 8

    # ── Mode / data ──
    trading_mode: Literal["PAPER", "LIVE"] = "PAPER"
    # PAPER price feed: KITE = real Kite quotes (orders stay simulated). SIM = no market data: the validated agents
    # refuse every entry (no_kite_data); used for local runs without credentials.
    paper_data_source: Literal["SIM", "KITE"] = "SIM"
    # PAPER book persistence (paper_book.py): simulated orders / positions and the validated agents' books are
    # written to PAPER_BOOK_FILE and restored after a restart. Never in LIVE.
    persist_paper_book: bool = True
    paper_book_save_interval_s: float = 3.0
    squareoff_time: str = "15:15"       # MIS flatten time (the agents were validated with 15:15)
    market_extra_sessions: str = ""     # full weekend sessions "YYYY-MM-DD:Name,..." (adds to ist_clock.EXTRA_TRADING_DAYS)
    market_holidays: str = ""           # extra exchange holidays "YYYY-MM-DD:Name,..."
    auto_start_watchlist: str = ""      # price-feed warm watchlist "RELIANCE,TCS" (empty: the first 20 NIFTY 50 names)

    # ── Order limits (SEBI pre-order check) ──
    max_position_size: float = 150000.0         # per order ₹ (the SEBI check allows max(this, ₹10 L))
    max_futures_order_value: float = 2_500_000.0
    max_daily_loss: float = 5000.0              # disclosure document only
    max_open_positions: int = 8                 # disclosure document only
    total_capital: float = 500000.0             # paper account capital: the portfolio drawdown brake's base

    # ── Validated strategies (pre-registered lab protocol) ──
    # VALIDATED_ONLY: kept for compatibility; true = the validated agents may take entries (false blocks entries,
    # open positions still exit by rule)
    validated_only: bool = True
    validated_notional_scale: float = 1.0             # ₹1 L per stock trade × this (auction, attention, PEAD)
    # Per-agent size factor on top of the global one (default 1.0 = the lab's ₹1 L per trade). Used to give each agent
    # ₹10 L of capital: auction fade 5.0 (₹5 L per MIS trade, ≤ 10 trades × 20 % intraday margin = ₹10 L), PEAD 0.1
    # (₹10,000 per position; the lab's peak of 88 open positions = ₹8.8 L), attention 1.0 (10 × ₹1 L delivery).
    # Loss stops, drawdown kills and gross caps scale with it; decisions never change.
    # PAPER fills are made this much WORSE than the ideal price (BUY higher, SELL lower), the lab's 5 bps cost
    # stress: every trading fill (marketable orders, auction entries, closes, stops); official settlements,
    # reconciliations and corporate actions are booked at their exact price. Default 0 = the old ideal fills (an
    # overlay defaults to "no change"); production sets PAPER_SLIPPAGE_BPS=5.
    paper_slippage_bps: float = 0.0
    # alerts.py: ERROR log lines and a morning / evening all-clear to Telegram (needs TELEGRAM_BOT_TOKEN / _CHAT_ID)
    alerts_enabled: bool = False
    validated_auction_notional_scale: float = 1.0
    validated_attention_notional_scale: float = 1.0
    validated_pead_notional_scale: float = 1.0
    validated_special_sessions: str = ""              # "YYYY-MM-DD,..." special/short sessions (Muhurat, DR drills)
    # AUC-FADE (agents/validated_auction.py)
    validated_auction_enabled: bool = True
    validated_auction_variant: Literal["3PCT", "2PCT"] = "3PCT"
    validated_auction_max_gross: float = 1_000_000.0
    validated_auction_daily_loss_stop: float = 16_000.0
    validated_auction_dd_kill: float = 37_000.0
    # trailing stop (29 Dec 2026, stratlab/REGULAR_BATCH24.md, version RUN_2): 0 = off, every trade leaves at 09:20.
    # 2 = a trade in profit at 09:20 stays open with a stop 2 % behind its best price (never worse than its entry
    # price), out by 15:15. Only 2 on the 2PCT variant passed the test: any other value is ignored (= off).
    validated_auction_trail_pct: float = 0.0
    # SWING-ATTN-ON-3X (agents/validated_attention.py)
    validated_attention_enabled: bool = True
    validated_attention_max_gross: float = 1_000_000.0
    validated_attention_daily_loss_stop: float = 10_000.0
    validated_attention_dd_kill: float = 20_000.0
    # VRP-STRANGLE-016-WINGED (agents/validated_strangle.py)
    validated_strangle_enabled: bool = True
    validated_vrp_lots: int = 2
    validated_vrp_max_margin: float = 250_000.0
    validated_vrp_max_loss: float = 75_000.0
    validated_vrp_dd_kill: float = 195_000.0
    # Loss limit of the hold-to-expiry option structures (30 Dec 2026, owner's request; stratlab/REGULAR_BATCH27.md): a NEW
    # structure is closed once a completed 1-minute close puts its loss at this many times the credit received. 0 = off =
    # held to expiry as before. Only the tested values 1, 2, 3 switch it on. Not proven to earn more; a guard in the data
    # for the structures with wings (vrp_winged 2, opt_wcfri 3; opt_ic2510 1 missed the frozen guard rule by a point).
    validated_vrp_stop_credit: float = 0.0
    validated_ic2510_stop_credit: float = 0.0
    validated_wcfri_stop_credit: float = 0.0
    validated_close_structures: str = ""       # PAPER structures the owner wants closed now, by name (VRN-20261230,...)
    # VIX brake (11 Dec 2026, the owner's request; entries only, never an exit): every strangle / condor agent
    # (vrp_winged, vrp_naked, opt_ic2510, opt_wcfri) skips a NEW structure when India VIX rose more than
    # VALIDATED_VIX_BRAKE_CHG5 over the 5 VIX sessions before the entry day (stratlab vix-brake study variant B3:
    # max drawdown -19 %, net +46 % on the winged lab cycles, short of the pre-registered 20 % bar). Default off.
    validated_vix_brake_enabled: bool = False
    validated_vix_brake_chg5: float = 0.25
    # VRP-STRANGLE-016-NAKED (agents/validated_strangle.NakedStrangleAgent): off by default, 1 lot (the tested size)
    validated_strangle_naked_enabled: bool = False
    validated_vrp_naked_lots: int = 1
    validated_vrp_naked_max_margin: float = 300_000.0   # 12 % of spot notional: ~Rs 2.0 L for 65 units at 26,000
    validated_vrp_naked_max_loss: float = 1e12          # the lab's max_risk is 0 (unbounded); the cap is the DD kill
    validated_vrp_naked_dd_kill: float = 125_000.0      # 1.5 x the lab's worst FINAL drawdown (82,815)
    # options_r3 rules as paper agents (agents/validated_strangle.IronCondorAgent / FridayCondorAgent), off by default
    validated_ic2510_enabled: bool = False
    validated_ic2510_lots: int = 1
    validated_ic2510_max_margin: float = 100_000.0
    validated_ic2510_max_loss: float = 40_000.0
    validated_ic2510_dd_kill: float = 60_000.0
    validated_wcfri_enabled: bool = False
    validated_wcfri_lots: int = 1
    validated_wcfri_max_margin: float = 100_000.0
    validated_wcfri_max_loss: float = 40_000.0
    validated_wcfri_dd_kill: float = 60_000.0
    # STRADDLE920-sl50-expiry candidate (agents/candidate_straddle.py): PAPER only, off by default
    validated_straddle_exp_enabled: bool = False
    validated_straddle_exp_dd_kill: float = 60_000.0     # ~2 x the study's worst single day without a stop
    # regular expiry-day straddles (agents/candidate_straddle.py, stratlab/REGULAR_OPTIONS.md): PAPER only, off by default
    validated_straddle_cost_enabled: bool = False        # STRCOST_SL50-exp (50 % leg stop, then stop to cost)
    validated_straddle_cost_dd_kill: float = 60_000.0
    validated_straddle_re_enabled: bool = False          # STRRE1230-exp (25 % leg stop, 12:30 re-entry, out 15:06)
    validated_straddle_re_dd_kill: float = 60_000.0
    # second regular set (stratlab/regular_options2.py, REGULAR_OPTIONS.md section 4): PAPER only, off by default
    validated_straddle_late_enabled: bool = False        # STR1430_SL40-exp (14:30 straddle, 40 % leg stop, out 15:20)
    validated_straddle_late_dd_kill: float = 30_000.0    # ~10 x the study's worst day (-Rs 2.8 k)
    validated_straddle_comb_enabled: bool = False        # STRCOMBSL30-exp (09:20, combined 30 % stop, out 15:15)
    validated_straddle_comb_dd_kill: float = 60_000.0
    # SELL_ST_30 (agents/candidate_supertrend.py, REGULAR_OPTIONS.md section 5): PAPER only, off by default
    validated_st30_sell_enabled: bool = False           # sell the ATM option against each 30-min Supertrend flip
    validated_st30_sell_dd_kill: float = 150_000.0      # ~1.5 x the study's worst year (2022 -Rs 1.0 L)
    # regular batch 2 (agents/candidate_structures.py, stratlab/REGULAR_BATCH2.md): PAPER only, off by default
    validated_jade_exp_enabled: bool = False            # JADE-exp (09:20 expiry-day jade lizard, 100 % credit stop)
    validated_jade_exp_dd_kill: float = 50_000.0        # ~5 x the study's worst day (-Rs 10.4 k)
    validated_icwide_exp_enabled: bool = False          # IC_WIDE-exp (09:20 expiry-day 1 % / 2 % iron condor)
    validated_icwide_exp_dd_kill: float = 300_000.0     # ~3 x the study's worst day (-Rs 1.04 L)
    # regular batch 4 (agents/candidate_straddle.py, stratlab/REGULAR_BATCH4.md): PAPER only, off by default
    validated_straddle_1030_enabled: bool = False       # STR1030_SL30-exp (10:30 straddle, 30 % leg stops, out 15:15)
    validated_straddle_1030_dd_kill: float = 60_000.0   # ~9 x the study's worst day (-Rs 6.9 k)
    validated_straddle_1200_enabled: bool = False       # STR1200_SL40-exp (12:00 straddle, 40 % leg stops, out 15:20)
    validated_straddle_1200_dd_kill: float = 40_000.0   # ~9 x the study's worst day (-Rs 4.4 k)
    validated_prem10_enabled: bool = False              # PREM10_SL100-exp (09:20 ~Rs 10 OTM strangle, 100 % stops)
    validated_prem10_dd_kill: float = 30_000.0          # ~10 x the study's worst day (-Rs 2.9 k)
    # regular batch 9 (agents/candidate_multistrangle.py, stratlab/REGULAR_BATCH9.md): PAPER only, off by default
    validated_strangle_k2_enabled: bool = False         # NK_K2 (1 sd strangle 2 sessions before expiry, 100 % credit stop)
    validated_strangle_k2_dd_kill: float = 85_000.0     # ~1.5 x the study's worst drawdown (Rs 50 k)
    validated_strangle_k3_enabled: bool = False         # NK_K3 (the same, 3 sessions before expiry)
    validated_strangle_k3_dd_kill: float = 85_000.0     # ~1.5 x the study's worst drawdown (Rs 56 k)
    # opening gaps on an ex-dividend / ex-rights morning (validated_base.payout_only): no entry when the gap is only the
    # payout. Off = unchanged. auc_fade, gap_close, gap_half, bld_promoted's gap and minute rules
    validated_ex_date_guard: bool = False
    # SENSEX expiry-day straddles (stratlab/REGULAR_SENSEX.md), BSE options; PAPER only
    validated_sensex_1030_enabled: bool = False         # A_1030 (10:30, 30 % leg stops, out 15:15)
    validated_sensex_1030_dd_kill: float = 50_000.0     # ~2 x the study's worst drawdown (Rs 24 k)
    validated_sensex_1200_enabled: bool = False         # A_1200 (12:00, 40 % leg stops, out 15:15)
    validated_sensex_1200_dd_kill: float = 50_000.0     # ~9 x the study's worst day (-Rs 5.5 k)
    # SENSEX expiry-day option bought after a sudden index move (agents/candidate_sensexmove.py, REGULAR_BATCH38.md): PAPER
    # only, off by default; its study FAILED, built at the owner's request to be measured
    validated_sensex_move_enabled: bool = False
    validated_sensex_move_premium: float = 10_000.0     # rupees of premium a trade = the most one trade can lose
    validated_sensex_move_dd_kill: float = 100_000.0    # ~10 lost trades in a row (study's worst drawdown at this size: Rs 86 k)
    # GF3_8 gap fade to the close (agents/candidate_gapclose.py, REGULAR_BATCH5.md), off by default; Rs 1 L a trade
    validated_gap_close_enabled: bool = False
    validated_gap_close_notional_scale: float = 1.0
    validated_gap_close_max_gross: float = 1_200_000.0  # 10 trades x Rs 1 L + margin for share rounding
    validated_gap_close_daily_loss_stop: float = 50_000.0   # ~1.3 x the study's worst day (-Rs 38 k)
    validated_gap_close_dd_kill: float = 150_000.0
    # SP_D1_5 intraday short after a split or bonus (agents/candidate_splitshort.py, REGULAR_BATCH17.md), off by default
    validated_split_short_enabled: bool = False
    validated_split_short_notional_scale: float = 1.0
    validated_split_short_max_gross: float = 1_000_000.0    # Rs 1 L a trade; the study never had more than 6 a day
    validated_split_short_daily_loss_stop: float = 40_000.0  # ~2 x the study's worst day (-Rs 20 k)
    validated_split_short_dd_kill: float = 80_000.0          # ~2 x the study's worst drawdown (Rs 39 k)
    # RIGHTS_S intraday short after a rights issue (agents/candidate_rightsshort.py, REGULAR_BATCH40.md), off by default
    validated_rights_short_enabled: bool = False
    validated_rights_short_notional_scale: float = 1.0
    validated_rights_short_max_gross: float = 1_000_000.0    # Rs 1 L a trade; the study never had more than 4 a day
    validated_rights_short_daily_loss_stop: float = 28_000.0  # ~2 x the study's worst day (-Rs 13.8 k)
    validated_rights_short_dd_kill: float = 95_000.0          # ~2 x the study's worst drawdown (Rs 47.6 k)
    # A90_S intraday short around the end of the anchors' 90-day lock-in (agents/candidate_iposhort.py, REGULAR_BATCH44.md), off by default
    validated_ipo_short_enabled: bool = False
    validated_ipo_short_notional_scale: float = 1.0
    validated_ipo_short_max_gross: float = 1_000_000.0    # Rs 1 L a trade; the study never had more than 7 a day
    validated_ipo_short_daily_loss_stop: float = 62_000.0  # ~2 x the study's worst day (-Rs 30.9 k)
    validated_ipo_short_dd_kill: float = 90_000.0          # ~2 x the study's worst drawdown (Rs 45.1 k)
    # EXPIRY_WEEK: one NIFTY future held for the week after the monthly expiry (agents/candidate_expiryweek.py, REGULAR_BATCH33.md): PAPER
    # only, off by default; its study did not pass (t 1.62)
    validated_expiry_week_enabled: bool = False
    validated_expiry_week_lots: int = 1                 # one lot = about Rs 16-17 lakh of NIFTY; an order above Rs 25 lakh is refused
    validated_expiry_week_dd_kill: float = 200_000.0    # per lot: about one 12 % week, the worst of the study
    # the 20 largest fallers after a market panic (agents/candidate_panicbuy.py, REGULAR_BATCH52.md): PAPER only, off by default
    validated_panic_buy_enabled: bool = False
    validated_panic_buy_dd_kill: float = 500_000.0      # about the worst panic of the study: -24 % of 20 x Rs 1 lakh
    # a long-term holding, 70 % Next 50 fund and 30 % gold fund, Rs 1 crore (agents/holding_next50gold.py, NEXT50_GOLD.md): PAPER, off
    validated_next50_gold_enabled: bool = False
    validated_next50_gold_sell: bool = False            # true: sell all of it at the next job and buy nothing
    validated_next50_gold_dd_kill: float = 2_500_000.0  # of SOLD units only; the holding itself has no stop
    # the settlement average at 15:20 on expiry day (agents/candidate_settle.py, REGULAR_BATCH45.md): PAPER only, off by default
    validated_settle_nifty_enabled: bool = False
    validated_settle_nifty_dd_kill: float = 20_000.0    # ~10 x the worst day of the study's two rules together (-Rs 2.1 k)
    validated_settle_sensex_enabled: bool = False
    validated_settle_sensex_dd_kill: float = 20_000.0   # ~7 x the worst day of the study's two rules together (-Rs 2.8 k)
    # BANIN_S short on a share's first day on the F&O ban list (agents/candidate_banshort.py, REGULAR_BATCH21.md), off by default
    validated_ban_short_enabled: bool = False
    validated_ban_short_notional_scale: float = 1.0
    validated_ban_short_max_gross: float = 1_000_000.0      # Rs 1 L a trade, at most 10 a day (the study never had more than 9)
    validated_ban_short_daily_loss_stop: float = 60_000.0   # the study's worst day (-Rs 58 k, one trade); it has no stop
    validated_ban_short_dd_kill: float = 280_000.0          # ~1.5 x the study's worst drawdown (Rs 1.86 L)
    # AF2_HALF gap fade to half the gap (agents/candidate_gaphalf.py, OPEN_SCALP.md), off by default; Rs 5 L a trade
    validated_gap_half_enabled: bool = False
    validated_gap_half_notional_scale: float = 1.0
    validated_gap_half_max_gross: float = 5_500_000.0   # 10 trades x Rs 5 L + margin for share rounding
    validated_gap_half_daily_loss_stop: float = 150_000.0
    validated_gap_half_dd_kill: float = 500_000.0
    # the builder's promoted strategies (agents/builder_promoted.py), off by default
    validated_builder_promoted_enabled: bool = False
    validated_builder_promoted_max_gross: float = 5_000_000.0   # all promoted strategies together, open at once
    validated_builder_promoted_notional_scale: float = 1.0      # per-trade size x this (the gross cap scales too)
    validated_builder_promoted_paused: str = ""                 # comma-separated promoted ids: no new entries
    validated_builder_one_per_symbol: bool = True               # one open builder position per stock
    validated_builder_one_per_symbol_scope: str = "all"         # "all" | "product" (only the same product row refuses)
    validated_builder_promoted_daily_loss: float = 75_000.0
    validated_builder_promoted_dd_kill: float = 300_000.0
    # builder WATCHLIST tier (near misses, proof DSR >= 0.80): traded in PAPER by bld_promoted, small and labelled
    validated_builder_watchlist_enabled: bool = False
    validated_builder_watchlist_trade_rs: float = 100_000.0     # stock trades: Rs per trade (options: 1 lot)
    validated_builder_watchlist_per_cell: int = 1               # best N per (agent, market type) by proof DSR
    validated_builder_bench_enabled: bool = False              # BENCH tier: top VALIDATION passers per agent
    validated_builder_bench_trade_rs: float = 100_000.0         # stock trades: Rs per trade (options: 1 lot)
    builder_bench_per_agent: int = 0                            # bench records registered per agent (0 = builder.BENCH_PER_AGENT, 10)
    builder_bench_per_cell: int = 0                             # + the best N of every (agent, market type) (0 = off)
    validated_builder_bench_per_agent: int = 10                 # best N per agent by validation DSR
    # EV-PEAD-LONG-H60 candidate (agents/validated_pead.py): PAPER only, OFF by default (no job is scheduled)
    validated_pead_enabled: bool = False
    validated_pead_max_positions: int = 100
    validated_pead_max_gross: float = 10_000_000.0
    validated_pead_daily_loss_stop: float = 240_000.0
    validated_pead_dd_kill: float = 1_680_000.0
    # Shadow-incubation registry (shadow_registry.py): observation only, off by default
    shadow_registry_enabled: bool = False
    # Forward lab (forward_lab.py): every lab strategy on each new session after the close, PAPER research only,
    # off by default (no job scheduled, no Kite call). Engine runs in its own process with these limits.
    forward_lab_enabled: bool = False
    forward_lab_max_mb: float = 300.0          # disk cap of the forward-lab directory (stop writing, never delete)
    forward_lab_jobs: int = 1                  # engine worker processes
    forward_lab_time_limit_s: int = 2700       # engine wall-clock limit per session
    forward_lab_mem_mb: int = 3072             # engine address-space limit per process
    forward_lab_telegram: bool = False         # at most one summary per day
    # Strategy-builder data layer (builder_data.py, builder_minute.py): deep 1-minute history from Kite (2016 ->) and
    # NSE end-of-day archives (2012 ->) on the volume, PAPER research only, read-only towards trading. OFF by default
    # (no job scheduled, no network call). Hard disk cap for the whole builder directory (stop writing, never delete).
    builder_data_enabled: bool = False
    builder_data_max_mb: float = 2600.0            # 1,800 before the NIFTY 200 minute universe (worst-case volume 4,524 MB)
    # minute store universe: nifty100 = the forward lab's 97 + 2 indices (as before); nifty200 = those, unchanged, plus
    # the added NIFTY 200 names (current list + historical NIFTY 100 members still on Kite; builder_universe.py)
    builder_minute_universe: str = "nifty200"
    builder_kite_max_calls_per_run: int = 6000     # Kite historical_data calls per minute-backfill run (~35-60 min)
    builder_nse_max_requests_per_run: int = 5000   # NSE requests per archive run (one at a time, >= 1.5 s apart)
    # Automatic strategy builder (builder.py, builder_rule_v3.json): frozen batches of 400 candidates from our own data,
    # every night from 02:30 IST (builder/v3; one a week, Saturday 06:00, under v1 / v2), each evaluated in its own
    # process; PAPER research only, OFF by default (no job scheduled).
    # Measured on the lab machine (4 vCPU): one real batch 82 s with 2 workers, ~1.6 GB peak RSS per process.
    builder_enabled: bool = False
    builder_max_mb: float = 400.0              # disk cap of the builder directory (stop writing, never delete)
    builder_jobs: int = 2                      # evaluation worker processes (capped at 2)
    builder_time_limit_s: int = 7200           # wall-clock limit of one batch evaluation (resumable)
    builder_mem_mb: int = 4096                 # address-space limit per evaluation process
    builder_snapshot_mem_mb: int = 6144        # address-space limit of the snapshot process (full daily panel)
    builder_forward_mem_mb: int = 6144         # address-space limit of each 07:05 forward-run process (one per family;
    #                                            the bench family's ATR over all its universes outgrew 3,584 MB on 19 Dec)
    builder_night_batches: int = 12            # batches ONE run (17:30 or 02:30 IST, builder/v28) may run (one after
    #                                            the other; none is started from 06:45 to 17:30 IST: never in market hours)
    builder_resume_on_start: bool = True        # a start inside the 17:30-06:45 night window resumes the builder

    # One-off opening-minutes scalping study on the server's minute store (open_scalp_job.py); research, no orders
    open_scalp_study_enabled: bool = False
    # One-off whole-day stock study (stratlab/regular_batch10.py), same job; research, no orders
    regular_batch10_study_enabled: bool = False
    # Bid / ask recorder of ten stocks' options, every 5 minutes (stock_quote_recorder.py); reads quotes, no orders
    stock_quote_recorder_enabled: bool = False
    # Bid / ask recorder of NIFTY options, every minute (index_quote_recorder.py); reads quotes, no orders
    index_quote_recorder_enabled: bool = False
    # Expected opening prices 09:00-09:14 and what real orders before 09:08 would have traded (preopen_recorder.py); no orders
    preopen_recorder_enabled: bool = False

    # ── Engine: risk budget, trading states, approvals, drift, execution (see REBUILD.md) ──
    # Risk budget (risk_budget.py). RISK_BUDGET_DAILY_VOL = the book's daily P&L standard deviation budget in ₹, split
    # equally (equal risk) over the enabled kept strategies and divided by each one's lab daily P&L std; 0 (default)
    # = every strategy at its lab sizing (scale 1.0, paper stays comparable with the lab).
    risk_budget_daily_vol: float = 0.0
    risk_budget_allow_upscale: bool = False     # the allocator may only scale DOWN unless this is true
    risk_budget_max_scale: float = 1.0          # ceiling of the per-strategy scale when upscaling is allowed
    # Portfolio drawdown brake: realised net P&L of the kept strategies (since the last brake reset) falls from its
    # running peak by reduce_pct % of RISK_CAPITAL → every strategy REDUCE_ONLY; by halt_pct % → HALTED. Latches until
    # reset through the v2 API. Defaults: ₹25 L ≈ capital in use of the three active strategies at lab size (attention
    # ₹10 L CNC gross, auction fade ₹10 L MIS gross, strangle ≈ ₹1.3 L margin, plus buffer); 16 % = ₹4 L and
    # 24 % = ₹6 L are above the lab's combined block-bootstrap p99 drawdown (₹3.25 L, lab_risk.json), so a lab-like
    # path never trips it: it is a "something is broken" brake.
    risk_capital: float = 2_500_000.0
    risk_brake_reduce_pct: float = 16.0
    risk_brake_halt_pct: float = 24.0
    # Semi-auto approval mode: each strategy's entries of the day need an approval via the API (default OFF)
    approval_mode: bool = False
    # Drift / fill-quality monitor: warnings only; at most one Telegram message per strategy per day when on
    drift_telegram: bool = False
    # LIVE order path: marketable LIMIT inside this band around the touch instead of a raw MARKET order
    order_protection_band_pct: float = 0.5
    # LIVE prerequisite (Kite, from 1 Apr 2026): the static outbound IP registered in the Kite developer console
    kite_static_ip: str = ""
    # REAL-MONEY PILOT (live_pilot.py; owner's request of 30 Dec 2026). The app stays in PAPER mode; the pilot repeats
    # one paper structure with real orders. Everything is off / empty by default, and it needs KITE_STATIC_IP too.
    live_pilot_enabled: bool = False
    live_pilot_strategies: str = ""             # comma-separated agent keys; only live_pilot.SUPPORTED ones count
    live_pilot_lots: int = 1                    # lots a structure (live_pilot.MAX_LOTS is the ceiling)
    live_pilot_until: str = ""                  # YYYY-MM-DD: the last day a real entry may start; empty = never
    live_pilot_max_loss: float = 30_000.0       # Rs: a structure whose worst loss is larger is not opened
    live_pilot_day_loss_stop: float = 25_000.0  # Rs: no new real entry on a day whose booked real loss reached this
    live_pilot_total_loss_stop: float = 50_000.0  # Rs: the most the pilot may lose in all - no entry whose worst loss
    #                                             could take the real result so far below minus this
    live_pilot_stop: bool = False               # true: a real structure is closed when its paper structure's loss limit
                                                # is reached (else the pilot refuses an entry while that limit is on)
    live_pilot_proxy: str = ""                  # optional relay for orders (the machine that owns the fixed address)
    live_pilot_test: str = ""                   # "YYYY-MM-DD:cancel" / ":fill" (comma-separated): one-share tests

    # ── Server ──
    host: str = "0.0.0.0"
    port: int = 8000
    allowed_origins: str = "http://localhost:3000,http://localhost:5173"

    @field_validator("squareoff_time")
    @classmethod
    def validate_squareoff_time(cls, v: str) -> str:
        if not re.match(r"^\d{2}:\d{2}$", v):
            raise ValueError("squareoff_time must be HH:MM format")
        h, m = int(v[:2]), int(v[3:])
        if not (9 <= h <= 15 and 0 <= m <= 59):
            raise ValueError("squareoff_time must be between 09:00 and 15:59")
        return v

    @property
    def origins_list(self) -> list[str]:
        return [o.strip() for o in self.allowed_origins.split(",")]

    @property
    def uses_kite_market_data(self) -> bool:
        """True when prices come from Kite: LIVE mode, or PAPER mode with PAPER_DATA_SOURCE=KITE."""
        return self.trading_mode == "LIVE" or self.paper_data_source == "KITE"


settings = Settings()

# Keys saved from the dashboard live encrypted in the vault (see secret_store.py) and override .env.
from secret_store import apply_to as _apply_stored_secrets  # noqa: E402
_apply_stored_secrets(settings)
