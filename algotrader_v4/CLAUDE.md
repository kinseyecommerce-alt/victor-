# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Common Commands

```bash
pip install -r algotrader_v4/requirements.txt
cd algotrader_v4 && uvicorn main:app --host 0.0.0.0 --port 8000 --reload     # dev server
cd algotrader_v4 && python test_pipeline.py                                   # full suite (includes test_rebuild.py, test_validated_pead.py)
cd algotrader_v4 && python test_shadow_registry.py && python test_option_bar_archiver.py && python test_rebuild.py
cd algotrader_v4 && python test_forward_lab.py                                # forward lab (parity part needs the lab scratch)
cd algotrader_v4 && python test_builder_data.py                               # builder data layer (layout / parity parts need the lab scratch)
cd algotrader_v4 && python test_builder.py                                    # automatic strategy builder (synthetic data, no scratch)
cd algotrader_v4 && python forward_lab_build.py baseline|parity|bench|warmup --scratch <lab scratch>   # offline tools
cd algotrader_v4 && python lab_risk_build.py --scratch <lab scratch dir> --auc AUC-FADE-2PCT   # rebuild lab_risk.json
```

Copy `.env.example` to `.env` (only the variables `config.py` declares are read; others are ignored).

## Architecture (after the core rebuild — see REBUILD.md)

Everything is PAPER. The kept strategies are four lab-validated agents driven by `platform_scheduler` jobs at the
tested IST times; there is no tick-driven strategy engine any more.

```
platform_scheduler (APScheduler, IST)
  → agents/validated_*.py  (rule imported from stratlab/, entry gate = ValidatedAgent.entry_block_reason)
      reads validated_data (Kite quotes + stored minute sessions), pead_data, options_resolver
      orders: validated_base.paper_marketable / paper_fill_at → kite_client paper broker
  → performance.record_trade (ledger) · paper_book (snapshot / restore) · shadow_registry (observer)
tick_engine: price feed only (newest Kite tick per symbol; the paper broker's touch and position marks)
```

| Module | Role |
|---|---|
| `config.py` | pydantic `Settings` (unknown env vars ignored); mutable at runtime, never written back |
| `main.py` | FastAPI app: auth gate (X-API-Key / JWT), Kite login, vault, bot start/stop, SEBI, ledger, research reads |
| `api_v2.py` | the dashboard API `/api/v2` (documented in `API_V2.md`) |
| `platform_scheduler.py` | every job (Kite login, validated jobs, forward test, daily reset, square-off, scoreboard, shadow registry, archiver, risk brake, drift monitor); bot start/stop |
| `agents/strategy_agents.py` | `ALL_AGENTS` registry of the four agents, `PROVEN` (one strict definition: DSR >= 0.95 at the current N, executable as tested, positive at held-instrument costs; none qualifies since 22 Nov 2026) and `WHY_NOT_PROVEN` |
| `agents/validated_base.py` | shared base: entry gates (settings, trading state, drawdown kill, daily loss stop, approvals), paper order helpers (state guard, quote-vs-fill log), persistence, status |
| `trading_state.py` | ACTIVE / REDUCE_ONLY / HALTED, global + per strategy + drawdown brake |
| `approvals.py` | semi-auto approval mode (default off) |
| `risk_budget.py` | size factor per strategy (default 1.0 = lab sizing) and the latching drawdown brake; reads `lab_risk.json` |
| `drift_monitor.py` | live-vs-lab drift and fill quality, warnings only |
| `live_readiness.py` | LIVE prerequisites (static IP …); LIVE stays impossible for the kept strategies |
| `kite_client.py` | Kite wrapper; PAPER broker (`_paper_orders` / `_paper_positions`, `paper_fill_at`, stress slippage `PAPER_SLIPPAGE_BPS`); LIVE: MARKET requests become price-protected LIMITs (off the quote, else the price feed) and are REFUSED with no price at all (never an unprotected MARKET order); every LIVE order gets a unique tag (`unique_tag`: strategy prefix + 8 hex) and `_place_once` searches the order book for it before any retry, so an order whose outcome was unknown is never sent twice; `track_order` follows an order to COMPLETE / CANCELLED / REJECTED (part-fills visible); `reconcile_positions` lists app-vs-broker differences (broker = truth, logged as errors) |
| `alerts.py` | owner alerts (`ALERTS_ENABLED`, default false; Telegram): every ERROR log line (rate limited: same text once per 30 min, 30 a day), a morning all-clear 08:58 and an evening report 15:50 on trading days; health checks (scheduler; Kite session from 08:58 on a trading day; price tick <= 300 s old in market hours) shown by `/health` (`status` ok / degraded) and `/health/strict` (HTTP 503 when failing, for an outside uptime monitor) |
| `paper_book.py` | PAPER book snapshot / restore (old snapshots load; removed engines' blocks ignored) |
| `performance.py` | ledger after costs, per-strategy stats, daily scoreboard vs NIFTY 50 |
| `sebi_compliance.py` | pre-order checks, kill switch / pause, audit log; a triggered kill switch is persisted (`kill_switch.json` next to the ledger, `KILL_SWITCH_FILE`) and restored KILLED after a restart until `reset_kill_switch` |
| `forward_test.py`, `shadow_registry.py`, `option_bar_archiver.py` | observers (no orders) |
| `forward_lab.py` (+ `forward_lab_store.py`, `forward_lab_engine.py`, `forward_lab_build.py`) | forward lab: every lab strategy (608 catalogue + 668 tfgrid + the 4 live rules) on each new session after the close, engine in its own process, hash-chained ledgers, frozen rule `forward_lab_rule.json` (sha256 pinned in `forward_lab.RULE_SHA256`), lab references `forward_lab_baseline.json`; `FORWARD_LAB_ENABLED` default false; `GET /api/v2/forward-lab` |
| `bot_state.py` | per-agent enable toggles and the persisted operator Stop |
| `builder.py` (+ `builder_run.py`, `builder_forward.py`, `stratlab/builder_*.py`) | AUTOMATIC STRATEGY BUILDER, PAPER research only, `BUILDER_ENABLED` default false: every night 02:30 IST (builder/v16; Saturday 06:00 under v1 / v2) one batch of 400 candidates from our own data (5 agents × 4 market types × 20, `stratlab/builder_grammar.py`, deterministic, never re-drawn), frozen in the hash-chained registry `<volume>/builder/registry.jsonl` BEFORE evaluation, evaluated in its own process (nice 10, ≤ 2 workers, `BUILDER_MEM_MB`, `BUILDER_TIME_LIMIT_S`, resumable; the snapshot process that reads the whole cash table in chunks and freezes the inputs has its own limit `BUILDER_SNAPSHOT_MEM_MB` 6144) under the frozen rule `builder_rule.json` (sha256 pinned in `builder.RULE_SHA256`; DISCOVERY / VALIDATION / one FINAL look, shuffle / placebo / planted controls, DSR ≥ 0.95 at an N that never shrinks); proven → generated `<volume>/builder/catalog/builder_gen.py` + the forward lab's separate family `builder/v1` (`builder_forward_rule.json`, pinned in `builder_forward.RULE_SHA256`; `forward_lab_rule.json` untouched); never changes a rule or a batch after the fact (defects are `erratum` records); the sandbox's batches 0001-0006 are imported on first use, in order, from `builder_seed_0001.json` and `builder_seed_0002_0006.json` (sha256 pinned in `builder.SEED_SHA256` / `SEED2_SHA256`, `builder.seed_files()`; every file verified before anything is written; skipped in the sandbox registry they came from): N starts at 4,979, their 2,400 keys are never re-drawn, the server's first own batch is 0007, and batch 0003's proven strategy (`bld0003_int_hig_02_0ea14e`) is imported as a `promoted` record (`seeded: true`) that `reconcile_forward` registers with the builder/v1 forward family on the next builder run; every batch is evaluated on IMMUTABLE inputs frozen with it (`stratlab/builder_bundle.py`: panels + features + option tables, ~160 MB at full scale, and hard links to the data layer's minute files) under `<volume>/builder/inputs/`, so a timed-out / crashed run resumes on identical data; after 3 failed attempts, or when the frozen inputs are gone and the live data changed, the batch is recorded `failed` (its candidates stay in N and in the never-redraw set) and the queue moves on; the builder/v1 forward family runs on its own job (07:05 IST, `BUILDER_ENABLED`, independent of `FORWARD_LAB_ENABLED`, under the data layer's lock), which also retries a failed forward registration of a promoted strategy (`forward_registered` / `forward_register_failed` records); `BUILDER_MAX_MB` (400) disk cap (a hard-linked file counts once the data layer replaced it), caches on ephemeral `BUILDER_CACHE_DIR`; `GET /api/v2/builder`, `/api/v2/builder/batches/{id}`, dashboard page Builder. **builder/v2** (`builder_rule_v2.json`, pinned in `builder.RULE_SHA256_V2`; v1 stays valid, never rewritten): grammar bg2 = bg1 × the stock UNIVERSE (`NIFTY100` = the 97, `NIFTY200` = the 97 + the data layer's added NIFTY 200 names with complete minute data over the split, `TOP500` = daily-grid stock blocks, `INDEX`); a bg2 sentence whose universe is bg1's implicit one is its bg1 twin and is never drawn once that bg1 key was drawn; one registry and one N across v1 and v2 (record `rule_upgrade`); a pending v1 batch is evaluated under v1 (`builder.rule_by_sha`); a new v2 batch waits (`waiting_data`) until the NIFTY 200 minute backfill is complete; a promoted strategy carries its universe's frozen names (`universe_names`, traded by its builder/v1 forward entry from the data layer's store). **builder/v3** (`builder_rule_v3.json`, pinned in `builder.RULE_SHA256_V3`; v1 / v2 stay valid, never rewritten): trade size from Rs 10 lakh capital per agent - grammar bg3 = bg2 under the size regime `c10` (`Candidate.size`, `builder_grammar.size_regime`): MIS stock trades (intraday, scalping) and stock trades at futures costs (the futures agent's stock sentences, swing shorts) are Rs 5 lakh per trade; OPTION lots follow the capital, decided at entry from the entry fills only (`stratlab/builder_options.option_lots` / `OPTION_SIZES`: long ATM and debit spreads Rs 1 lakh of net premium, iron condors Rs 1 lakh of maximum loss, naked strangles Rs 5 lakh of margin at the lab's 12 % of spot notional; capped at 1,800 NIFTY / 600 BANKNIFTY units per leg = one un-sliced order; the simulator `nsedata` is not edited: `nsedata.Position` is swapped for a sizing subclass while a re-sized option job runs); CNC delivery longs stay Rs 1 lakh and index futures 1 real lot - their earlier results ARE their Rs 10 lakh results (`stratlab/builder_engine.SIZE_TABLES` + `OPTION_SIZES` = the rule's `costs.size_rs`; `Engine.apply_rule` refuses a mismatch); a re-sized sentence has a NEW key (`['bg3', …, universe, 'c10']`: drawn again, every draw a new trial in N), a sentence of unchanged size (swing long-only, index futures) IS its bg2 sentence and is never re-drawn; the candidate carries its regime, so a pending / seeded v1 / v2 batch and a v1 / v2 promoted strategy (the seeded `bld0003_int_hig_02_0ea14e`) keep Rs 1 lakh, in the batch run and in the builder/v1 forward family; gates, splits, slippage, fees, controls, DSR unchanged; limitation recorded in the rule (`costs.capital`): for multi-session holds concurrent positions are not capped by the capital; schedule: EVERY NIGHT from 02:30 IST (job `builder_nightly` -> `builder.nightly_job_locked`, replaces Saturday 06:00; a start later than 04:30 is skipped) batch after batch, each frozen, evaluated and ingested before the next is frozen (`weekly_job` = one batch; N grows batch by batch), until the grammar has no undrawn sentence left (status `grammar_exhausted`; `builder.grammar_progress`, `undrawn` in `GET /api/v2/builder`), `BUILDER_NIGHT_BATCHES` (12) ran, 05:15 IST passed (no batch starts 05:15-15:45; an evaluation's limit ends 08:30) or a batch did not complete; data gates of a NEW v3 batch (`schedule.data_gates`, `data_wait_reason`): the NIFTY 200 minute universe AND the data layer's NSE archive backfill 2012 -> (`builder.nse_archive_status`, read-only on `builder_data`'s state with its own finality rule: every calendar day up to 10 days ago final - a day in an error status blocks and is named - and every past feed window fetched once; windows in error are reported, not waited for); the registry moves v1 -> v2 -> v3 with one `rule_upgrade` record per step; N under v3 also counts the lab's own catalogue re-test at this size (`dsr.lab_retest_trials` = 455: 435 strategies + 20 FINAL looks, 0 proven, `stratlab/SIZE10L.md`), so a fresh registry starts at N = 5,434 (4,979 after the seeds + 455); **builder/v4** (`builder_rule_v4.json`, pinned in `builder.RULE_SHA256_V4`; v1-v3 stay valid, never rewritten): grammar bg4 = bg3 byte for byte (every bg3 key unchanged, never re-drawn) + TRAILING-STOP exits for the intraday and scalping agents' minute-grid stock sentences (`builder_grammar.TRAIL_EXITS`: intraday `trail` 0.5 % / 1 % and `trail_be` 0.5 % / 1 % to the 15:15 square-off; scalping `trail_min` / `trail_be_min` 0.3 % / 0.5 % with a 30-minute limit; `trail_be` keeps the initial stop until the best price is +x in favour, then trails but never below entry); 2,944 new sentences with new `bg4` keys (no v1 twin), 29,188 in all; fills (`builder_engine.walk_session`): the stop is checked against each bar BEFORE it moves with that bar's best price (a bar that opens through it fills at the open, a touch inside the bar at the stop), so a bar can never both raise and hit its own stop; gates, sizes, controls, DSR, schedule unchanged; ATR-based trails added in v5; **builder/v5** (`builder_rule_v5.json`, pinned in `builder.RULE_SHA256_V5`; v1-v4 stay valid, never rewritten): grammar bg5 = bg4 byte for byte + ATR TRAILING-STOP exits for the same sentences (`builder_grammar.ATR_EXITS`: intraday `trail_atr` / `trail_be_atr` k = 0.5 / 1.0 to 15:15; scalping `trail_atr_min` / `trail_be_atr_min` k = 0.25 / 0.5 within 30 minutes); distance = k x ATR(14) / previous close, ATR(14) = mean true range of the 14 sessions before the entry day from the symbol's own 1-minute bars (special sessions skipped; fewer than 15 earlier sessions: no trade) - `builder_engine.atr_fraction` / `atr_walk`, resolved in `Engine.resolve_walks`, then filled exactly like the bg4 kind; 2,944 new `bg5` keys, 32,132 sentences in all; the live `bld_promoted` agent trades promoted v4 / v5 trailing rules (ATR from Kite's 1-minute history, `prev_sessions_hlc`); **builder/v6** (`builder_rule_v6.json`, pinned in `builder.RULE_SHA256_V6`; v1-v5 stay valid, never rewritten): grammar bg6 = bg5 byte for byte + 8 NEW daily stock blocks from the daily OHLCV panel (`builder_grammar.BLOCKS_BG6`, kept out of `BLOCKS` so bg1-bg5 never change; signals in `builder_engine.EXTRA`: `st_rev_losers` / `st_rev_winners` 5-session reversal, `high52`, `mom12_1`, `ma200_up` / `ma200_down` on volume, `breakout20` / `breakdown20` on volume), every price-history signal suppressed while a corporate-action exclusion day is in its look-back window (`builder_engine.ca_clean`); sentences by the earlier daily-block rules (swing every exit x TOP500 / NIFTY100 / NIFTY200; futures the short-side blocks); 4,560 new `bg6` keys, 36,692 sentences; the live `bld_promoted` agent trades promoted daily-grid SWING rules that only go long (CNC): the builder forward run (07:05) writes each daily rule's entries for the next open (`Engine.pending_daily`, the engine's own `_plan_daily` filters - parity-tested against the engine's next-session plan) and its trades; at 09:15:05 the agent exits each swing position when the engine's trade of the same rule / symbol / entry day has closed (at the engine's exit price; a position the engine never entered exits at the LTP as a deviation), then enters the pending signals at the open (SEBI check, corporate-action guard, shared gross cap, CNC delivery costs); a plan missing or not ending on the previous session trades nothing; swing shorts (stock futures) stay unsupported. Minute rules: every exit of the gap blocks is live (bracket / bracket_min / time_min / trails / ATR trails, plus `time` = the time_min walk ending at 14:30 / 15:15 = the panel's o1430 / o1515, and the VWAP `signal` / `signal_min` walks; parity-tested in test_builder.test_live_time_and_vwap_exits_match_the_engine). Promoted strategies of any other kind are still followed automatically by the builder forward family (paper simulation on real data) and listed `ok: false` until live support is added. test_builder's current-version assertions derive from `builder.RULES` / `GRAMMAR_VERSION` (CHAIN, CUR_V, CUR_G, CUR_TOTAL); **builder/v7** (`builder_rule_v7.json`, pinned in `builder.RULE_SHA256_V7`; v1-v6 stay valid): grammar bg7 = bg6 byte for byte + 10 NEW daily stock blocks (`BLOCKS_BG7`), buy side `rsi2_dip` (Wilder RSI(2) <= 5 / 10 above the 200-day mean), `ibs_low` (internal bar strength <= 0.1 / 0.2 above it), `down_streak` (3 / 4 lower closes above it), `nr7_up` (NR7, close in the top half / quarter), `gap_up_hold` (open >= 3 / 5 % up, close >= open), and their SELL-side mirror images `rsi2_spike`, `ibs_high`, `up_streak`, `nr7_down`, `gap_down_hold` (below the 200-day mean / gap down that holds); `ca_clean` as bg6; swing sentences for all 10 (longs CNC Rs 1 lakh, shorts stock futures c10 = Rs 5 lakh, F&O names only) and futures-agent sentences for the 5 sell-side blocks; and for EVERY other agent: options + index futures get 12 index blocks on NIFTY 50's daily open / close and India VIX (`BLOCKS_BG7_IDX`: RSI(2) dip / spike, 3 / 4-day streaks, turn of the month, 200-day crosses, 20-session close breakouts, a 0.5 / 1 % gap that holds, a VIX drop of 10 / 15 %; `builder_engine.r_idx_*`, `r_vix_drop`; both NIFTY and BANKNIFTY trade NIFTY 50's signal as every earlier index block), intraday gets every bg6 / bg7 daily stock block traded the next morning (entries 09:15 / 09:20, bg1's previous-evening rule) and the 14:30 intraday-momentum block `halfhour_mom` (`BLOCKS_BG7_MIN`: |return from yesterday's close to 09:44 / 14:29| >= 0.5 / 1 %, WITH it from 14:30, Gao-Han-Li-Zhou 2018; exits 15:15 / brackets / VWAP), scalping gets `halfhour_mom` with scalping exits: 18,720 new `bg7` keys (an intraday sentence on a bg6 block is a bg7 candidate), 55,412 sentences. Live: the swing / futures stock rules trade automatically (below); index / option / intraday-previous-evening / 14:30 rules are forward-tested automatically until their live support is added. `bld_promoted` trades every daily-grid STOCK rule of the swing and futures agents in PAPER, both sides: longs in CNC at delivery costs, shorts / futures-agent trades at the stock's price with FUTURES costs (the engine's own booking, `BE.cost_kind`; the position carries `cost_kind` and `paper_only`; a LIVE short needs the futures contract order path, not built - LIVE stays refused); **builder/v8** (`builder_rule_v8.json`, pinned in `builder.RULE_SHA256_V8`; v1-v7 stay valid): grammar bg8 = bg7 byte for byte + 2 scheduled-event swing blocks (`BLOCKS_BG8`, CNC longs, traded live the morning after a pass): `pre_results` (earnings-announcement premium: a RESULTS board meeting whose notice is public by today's close is 2 .. 5 / 10 weekdays away; buy next open, exit `event` = close before the meeting or a 3 / 5 % bracket within 20 sessions; `<events>/boardmeet.csv.gz`, `builder_engine.bm_next`, frozen in the bundle as `f_bm_next` - older bundles without it still load) and `div_runup` (dividend >= 1 / 2 % of the close, known, ex-date 6 weekdays away, hold 5; the frozen corporate-action table); weekday counts, not session indices, so the backtest and the live forward run decide identically (a holiday shifts the exit one session); 144 new `bg8` keys, 55,556 sentences; **builder/v9** (`builder_rule_v9.json`, pinned in `builder.RULE_SHA256_V9`; v1-v8 stay valid): grammar bg9 = bg8 byte for byte + statistical-arbitrage PAIRS blocks (`BLOCKS_BG9`: `pair_laggard` long / `pair_leader` short; `builder_engine.pair_z`: each month the peer = the most correlated other member over the 250 daily log returns before the month's first session, corr >= 0.6; z of log(close / peer close) over the last 60 sessions, both legs `ca_clean`; |z| >= 2.0 / 2.5) for swing (both sides, every exit), the futures agent (sell side) and intraday (next morning, 09:15 / 09:20) and the VOLATILITY RISK PREMIUM block (`BLOCKS_BG9_IDX` `vrp_rich`, `builder_engine.r_vrp_rich`: India VIX - NIFTY's 20-session realised vol >= 3 / 6 points, optionally VIX >= its 252-session median) for options, NEUTRAL structures only (short strangle / iron condor, weekly / monthly, every options exit); 2,736 new `bg9` keys, 58,292 sentences. Live: swing / futures pairs rules trade automatically through the forward plan; intraday-pairs and option rules are forward-tested until live support is added. Cash-futures arbitrage was considered and not added (its return is financing carry, not an edge; needs a two-leg order path); **builder/v10** (`builder_rule_v10.json`, pinned in `builder.RULE_SHA256_V10`; v1-v9 stay valid): grammar bg10 = bg9 byte for byte + `rel_open30` (`BLOCKS_BG10_MIN`, `builder_engine.r_rel_open30`: the stock's 09:15 open -> 09:44 close return minus NIFTY 50's >= 0.5 / 1 %, cont / fade from 09:45; intraday + scalping exits), `overnight_mom` (`BLOCKS_BG10`, long: the last 20 overnight log returns sum >= 3 / 6 %, tug = while the 20 intraday log returns sum <= 0, Lou-Polk-Skouras) and `max_lottery` (short: the largest one-session return of the last 21 >= 8 / 12 %, Bali-Cakici-Whitelaw), both `ca_clean`, for swing (every exit), the futures agent (max_lottery) and intraday (next morning); 3,504 new `bg10` keys, 61,796 sentences. Live: swing / futures rules trade automatically; intraday / scalping bg10 rules are forward-tested until live support is added; **builder/v11** (`builder_rule_v11.json`, pinned in `builder.RULE_SHA256_V11`; v1-v10 stay valid): grammar bg11 = bg10 byte for byte + the futures agent's BUY side: every long-only daily stock block of bg1-bg10 (`builder_grammar.BG11_FUT_LONG`, 24 blocks; split_runup / pre_results / div_runup excluded) as a stock-futures LONG (next open, every futures exit, TOP500 / NIFTY100 / NIFTY200 F&O names, c10, futures costs); 5,160 new `bg11` keys, 66,956 sentences; traded live through the forward plan like every futures-agent daily stock rule; **builder/v12** (`builder_rule_v12.json`, pinned in `builder.RULE_SHA256_V12`; v1-v11 stay valid): grammar bg12 = bg11 byte for byte + 8 classic-indicator daily stock blocks (`BLOCKS_BG12`: `ema_cross_up` / `_down` EMA 10/30 or 20/50, `macd_up` / `_down` MACD 12/26/9 with zero any / trend, `supertrend_up` / `_down` Supertrend(10, 2 / 3) on Wilder ATR (`builder_engine.supertrend_dir`), `boll_lower` / `boll_upper` Bollinger(20, 2 / 2.5) reversion against the 200-day trend; all `ca_clean`), chosen as the most common rules in public Indian algo repositories (no published result used): swing (every block, every exit), futures (sell side + buy side as stock-futures longs), intraday (next morning); 8,832 new `bg12` keys, 75,788 sentences; **builder/v13** (`builder_rule_v13.json`, pinned in `builder.RULE_SHA256_V13`; v1-v12 stay valid): grammar bg13 = bg12 byte for byte + the `BLOCKS_BG8` event blocks (`pre_results`, `div_runup`) traded INTRADAY the next morning (09:15 / 09:20, every intraday exit, NIFTY100 / NIFTY200, c10); an intraday sentence on a bg8 block is a `bg13` candidate (the swing ones keep their bg8 keys); 768 new keys, 76,556 sentences; **builder/v14** (`builder_rule_v14.json`, pinned in `builder.RULE_SHA256_V14`; v1-v13 stay valid): grammar bg14 = bg13 byte for byte + index-futures trend rules for the futures agent (`BLOCKS_BG14` on NIFTY 50's daily close, NIFTY / BANKNIFTY futures, 1 real lot: `idx_ema_up` / `_down` EMA 10/30 or 20/50, `idx_macd_up` / `_down` MACD 12/26/9 zero any / trend, every futures exit; `idx_tsmom_up` / `_down` time-series momentum, the 63 / 126 / 252-session return turning positive / negative, vol any / calm (VIX < its 80th pct), exits `TSMOM_EXITS` hold 20 / 40 / 60 or sma10 within 60); 1,024 new keys, 77,580 sentences; index rules are forward-tested until live support is added; **builder/v15** (`builder_rule_v15.json`, pinned in `builder.RULE_SHA256_V15`; v1-v14 stay valid): grammar bg15 = bg14 byte for byte + opening-range breakout / VWAP blocks for intraday and scalping (`BLOCKS_BG15`: `orb15` 09:44 close beyond the 09:15-09:29 range, entry 09:45; `orb30` 10:59 close beyond the 09:15-09:44 range, entry 11:00; `vwap_dev` 09:44 close >= 0.5 / 1 % from the 09:15-09:44 VWAP; cont / fade) on new optional minute fields `stratlab/minute_extra.EXTRA_MIN_FIELDS` (own module: `datagen_features.py` stays byte for byte as pinned by the datagen_v1 pre-registration) (h0929 / l0929 / h0944 / l0944 / vw0944 / c1059 / o1100; kept OUT of MIN_FIELDS so the lab caches and older bundles keep their layout; server minute-panel cache key `mp3`; frozen in bundles as `mx_<field>`, absent in older bundles = no signal); the 11:00 entry lives in `builder_grammar.EXTRA_ENTRY_MIN` / `ENTRY_ALL` (the engine and the live agent's deadline lookups read ENTRY_ALL; ENTRY_MIN, which the live agent fingerprints, is unchanged); 2,016 new keys, 79,596 sentences; forward-tested until live support is added; **builder/v16** (`builder_rule_v16.json`, pinned in `builder.RULE_SHA256_V16`; v1-v15 stay valid; the CURRENT rule): grammar bg16 = bg15 byte for byte + 14 more classic-indicator daily stock blocks (`BLOCKS_BG16`, both sides, all `ca_clean`: `donchian_up` / `_down` close beyond the previous 20 / 55 sessions' high / low, `stoch_up` / `_down` Stochastic(14,3,3) %K/%D cross at <= 20 / 30 or >= 80 / 70, `cci_up` / `_down` CCI(20) back over -100 / -200 or +100 / +200, `adx_di_up` / `_down` DI cross with Wilder ADX(14) >= 20 / 25, `keltner_up` / `_down` fresh close beyond EMA(20) +- 1.5 / 2 x ATR(10), `inside_bar_up` / `_down` mother-bar breakout (trend any / 50-session mean), `cpr_narrow_up` / `_down` next session's central pivot range <= 0.1 / 0.25 % with the close above / below it; `builder_engine.r_donchian` / `r_stoch` / `r_cci` / `r_adx_di` / `r_keltner` / `r_inside_bar` / `r_cpr_narrow`) in bg12's layout: swing (every exit), futures (sell side + buy side as stock-futures longs), intraday (next morning); 15,456 new keys, 95,052 sentences; swing / futures rules trade live through the forward plan, intraday ones are forward-tested until live support is added |
| `builder_data.py` (+ `builder_minute.py`) | strategy-builder DATA layer, PAPER research only, `BUILDER_DATA_ENABLED` default false: NSE end-of-day archives 2012 → in `stratlab/nsedata.py`'s layout (`<volume>/builder_data/nse`; delivery, F&O parts, participant OI / volume, ban, FII stats, index closes) + flowdata / events layouts (deals, corporate actions, index membership, results, board meetings), Kite 1-minute bars 2016 → for the forward lab's universe (a sibling `forward_lab_store.Store`) plus, with `BUILDER_MINUTE_UNIVERSE=nifty200` (default; `builder_universe.py`), the added NIFTY 200 names (current list + historical NIFTY 100 members since 2016 still on Kite; `<root>/minute/universe.json`; the forward lab's own store keeps its 97), hard cap `BUILDER_DATA_MAX_MB` (2,600; worst-case volume 500 + 1,024 + 400 + 2,600 = 4,524 MB), per-run budgets, market-hours / PEAD-window guards, NSE refusal fail-safe; `nse_view` (last 400 sessions) is what the forward lab's engine reads (`builder_data.engine_env()` → `STRATLAB_NSE_DIR`); `GET /api/v2/builder/data` |

### Rules that keep paper comparable with the lab
- The agents' parity tests (`test_pipeline.py`, `test_validated_pead.py`) are the proof that a live decision equals
  the lab decision; they must pass unchanged after any change to an agent, the base or the data layer.
- Paper fills: `PAPER_SLIPPAGE_BPS` (code default 0, production 5) makes every trading fill worse than its ideal
  price (BUY higher, SELL lower); settlements, reconciliations and corporate actions stay exact; the order keeps
  `ideal_price`. Readiness = the agent's own bar AND `ValidatedAgent.powered_gate` (n >= 100, 26 strangle cycles;
  one-sided t >= 2.33; gross >= 2 x cost).
- New overlays must default to "no change": trading states ACTIVE, approvals off, allocator scale exactly 1.0, drift
  Telegram off. An overlay may block entries; it must never block an exit the rule schedules.
- No path may place a real-money order for these strategies: they refuse LIVE (`live_mode_refused`), the paper helpers
  raise in LIVE, `kite_client.paper_fill_at` raises in LIVE. Never weaken these guards.

#### Validated agents (lab-protocol) — `agents/validated_*.py`

Strategies that passed stratlab's pre-registered protocol run as PAPER-only, scheduler-driven agents
(`scheduled = True`): `auc_fade` (AUC-FADE-3PCT / 2PCT by `VALIDATED_AUCTION_VARIANT`, `stratlab/auction.py`),
`attn_on` (SWING-ATTN-ON-3X, `stratlab/attention.py`) and `vrp_winged` (VRP-STRANGLE-016-WINGED,
`stratlab/options_vrp.py`) and the candidate `pead_h60` (EV-PEAD-LONG-H60, off by default). They share
`agents/validated_base.py`; the first three also `validated_data.py`.

- Imports, not copies: rule functions and constants come from the lab module; `LAB_FINGERPRINT` (sha1 of their
  source + constants) is pinned in `test_pipeline.py`, so a lab change fails the test until `VERSION` is bumped.
- No legacy guard applies (those modules were removed). Kept: the SEBI kill switch / pause
  (`sebi_compliance.pre_order_check`), the trading states and the semi-auto approval gate (both no-ops by default).
  Own overlays instead: kill switch (`VALIDATED_<X>_ENABLED` / dashboard toggle; entries only), daily loss stop,
  drawdown kill (disables the agent until a manual re-enable). Ledger rows use `charge_risk=False`.
- Quote ↔ bar mapping (parity test `t_va_lab_parity`): auction price = Kite `ohlc.open` at 09:15:05 = the 09:15 bar
  open; `prev_close` = last 1-minute close of the previous valid (≥ 200-bar) session from `validated_data`'s store
  (Kite minute candles through `summarize_sessions`, the same function the parity test uses), not `ohlc.close`.
- Size per agent: `VALIDATED_<AUCTION|ATTENTION|PEAD>_NOTIONAL_SCALE` (default 1.0 = the lab's ₹1 L per trade) multiplies
  the global `VALIDATED_NOTIONAL_SCALE` in `ValidatedAgent._scale()`; quantities, loss stops, drawdown kills and gross
  caps of that agent scale with it, decisions never change, observers normalise back to lab size. Production splits
  ₹1 crore of paper capital through Railway variables (since 2026-11-20): auction 10.0 (₹20 L: ₹10 L per MIS trade,
  ≤ 10 trades at 20 % margin; ₹10 L is also the per-order limit of the SEBI check), attention 2.0 (₹20 L: ₹2 L per
  stock), PEAD 0.25 (₹25 L: ₹25,000 per position, lab peak 88 open), strangle 2 lots (₹10 L), ₹25 L in reserve;
  `RISK_CAPITAL` 75 L.
- `VALIDATED_ONLY` (default true): false blocks every validated entry (`validated_only_off`); open positions still
  exit / settle by rule. The legacy book it used to switch between was removed in the core rebuild.
- Every early return logs through `_note()` / `_skip()` + the per-day `day_log`; `GET /validated` shows all three
  (status, live stats vs the lab expectation, live-readiness criteria — read-only, nothing switches to LIVE).
- One stage at a time: every job coroutine (entry, exit, settlement, `catch_up`) is `@serialized` on a per-agent
  asyncio lock (`validated_base.serialized`, re-entrant within a task). The scheduled job and the restart catch-up
  call the same coroutines; without the lock both pass the done-check before the first Kite await and double every
  order. Exit / settlement loops also re-check `_still_open(pos)` right before each paper fill.
- Running state: the 08:55 preflight and each agent's `catch_up` call `auto_start()` on a trading day, unless the
  operator stopped the bot: `/bot/stop` persists `bot_state.operator_stopped()` (`bot_stopped.json` next to the
  ledger) until the next `/bot/start`, so a Stop never silently expires. `/agents/{name}/pause` lasts the day; the
  enable toggle is the persistent per-agent switch.
- Restart catch-up (`platform_scheduler._validated_catch_up`, start-up + 60 s): refreshes the session store when it
  misses the previous trading day and loads the corporate-action calendar (in memory only) before the agents'
  `catch_up`. `auc_fade` and `attn_on` refuse entries on a stale store (`no_data:store_stale`).
- Calendars: `ist_clock.EXTRA_TRADING_DAYS` (+ `MARKET_EXTRA_SESSIONS`) lists full weekend sessions (Budget days) the
  lab's calendar traded; validated jobs run every day and gate on `is_trading_day`. `ist_clock.SPECIAL_SESSIONS`
  (+ `VALIDATED_SPECIAL_SESSIONS`) lists Muhurat / DR-drill sessions (the lab's special days and announced ones):
  add each year's Muhurat date. The parity tests also run on the live calendar (2026): decisions identical; the lab's
  bars lack sessions on 2026-03-12, 05-12 and 09-11, which ist_clock trades (one strangle expiry and three attention
  exits differ by a day there).
- Live-only guards (not in the tested rule, listed in each `LAB_EXPECTATION["live_only_guards"]`): the
  corporate-action exclusion beyond the lab's `CA_GAPS` and the stale-store refusal.

#### Validated agents (lab protocol): SWING-ATTN-ON-3X (`agents/validated_attention.py`)

- Scheduled (`platform_scheduler` jobs `validated_*`, no tick loop), PAPER only. The rule function and constants are
  imported from `stratlab.attention`; `LAB_FINGERPRINT` (pinned in the tests) changes with them, which forces a
  `VERSION` bump.
- None of the legacy guards applies (trade gate, debate, MTF, allocator, risk_manager limits, order_guard, pruning,
  trailing stops, GTT): none was in the tested rule. SEBI pre-order checks do. Per-agent daily loss stop, drawdown
  kill and kill switch block entries only; open positions always exit by the rule.
- Carrier: a CNC delivery long (the app has no stock futures), booked since 22 Nov 2026 at CNC delivery costs
  (`COST_KIND = "equity_cnc"`, what is held); each row also carries the lab's futures cost `cost_lab_future`.
- Quote ↔ bar mapping: 15:21 quote volume = Σ minute volumes 09:15..15:20, LTP = 15:20 close, ask = 15:21 open, next
  session's official open = 09:15 bar open. Session history comes from `validated_data` (built by
  `summarize_sessions` with the lab's cleaning and 200-bar rule). `test_pipeline.py`'s lab-parity test replays every
  day of the 3-year data set through this code (774/774 lab trades matched).
- Overnight positions are listed in `base_agent.overnight_hold_qty()` and persisted in the paper book's
  `validated` block.

#### Validated agents (lab protocol): VRP-STRANGLE-016-WINGED (`agents/validated_strangle.py`, key `vrp_winged`)

- Only the WINGED (defined-risk) variant trades; NAKED was also confirmed but is not traded, VRP-WINGED-HIGHVIX failed
  the screen. The decision is the lab engine itself: `stratlab.options_vrp.BY_ID[...].strategy()` (an
  `options_replay.ShortStrangle`), `next_expiry`, `MarketView`, `bs`, `_max_risk`, `lot_size_on`; `LAB_FINGERPRINT`
  is pinned in the tests.
- Quote ↔ bar mapping: spot = NIFTY 50 LTP at 10:20 (lab: open of the 10:20 bar), vol = INDIA VIX quote
  `prev_close` (lab: previous VIX day close; fallback: Kite day candle), decision instant = 10:20:00 (lab: the bar
  time), settlement S = mean of the expiry day's 15:00-15:29 Kite minute closes (lab: same bars).
- Contracts must match exactly (`options_resolver.resolve_exact`; Kite's nearest listed expiry must equal the lab's,
  else `expiry_mismatch`). Wings are bought first, then shorts sold; a missing leg quote means no order at all and a
  failed short unwinds the wings (`partial_structure`). NRML legs are listed in `overnight_hold_qty()`.
- Settlement: `kite_client.paper_fill_at(..., fill_kind="SETTLEMENT")` at intrinsic per leg and one ledger row per leg
  at intrinsic (an option settled at ₹0 books exit 0, not the entry). Never from a guessed price; pending
  settlements retry every 10 min to 16:51 and at restart (`catch_up`). On the expiry day only the full 30-close window
  15:00-15:29 settles (Kite's feed can lag); a later day settles on what Kite has, flagged `partial_settle_window`.
  A structure restored in status `opening` (the process died between legs) is unwound at restart
  (`unwind_orphans`, deviation `partial_structure`); the day's entry is then done.
- `test_pipeline.py`'s lab-parity test runs all 726 sessions: 152/152 lab trades matched (legs, fills, credit,
  max risk, margin, VIX, settlement), no extra live plans.

#### Candidate agent: VRP-STRANGLE-016-NAKED (`agents/validated_strangle.NakedStrangleAgent`, key `vrp_naked`)

- Added 25 Nov 2026: the winged agent's code with the lab's NAKED spec (no wings, 1 lot; class attributes `SPEC`,
  `TAG` "VAL-VRN", `GID_PREFIX` "VRN", its own settings `VALIDATED_STRANGLE_NAKED_ENABLED` (default false),
  `VALIDATED_VRP_NAKED_LOTS` / `_MAX_MARGIN` / `_MAX_LOSS` / `_DD_KILL`). `plan_strangle` / `cycle_status` take
  `spec=` (default: the winged spec, so the winged agent is unchanged). Lab parity `t_vn_lab_parity`: 152/152.
- Why: of the lab's option rules proven in both eras it is the only one still positive on real NSE option closes
  (`stratlab/STRANGLE_REALPRICE.md`: real credit 0.898 of the model, PF 1.22); the winged strangle (0.755, PF 0.88)
  and r3_options_ic_25_10 (PF 0.95) are negative, r3_options_wc_fri positive (PF 1.17) but credit 0.657 < 0.80.
- UNLIMITED RISK (max_risk 0 = unbounded): its readiness has no max-loss check; the drawdown kill and the margin cap
  are its limits. A candidate (`WHY_NOT_PROVEN`), PAPER only. Every other lab strategy runs in the forward lab.

#### Candidate agents: options_r3 rules `opt_ic2510` (r3_options_ic_25_10) and `opt_wcfri` (r3_options_wc_fri)

- Added 25 Nov 2026 at the owner's request ("add all these"): `IronCondorAgent` / `FridayCondorAgent` in
  `agents/validated_strangle.py`, the same agent code with `stratlab.options_r3.BY_ID[...]` specs (`cycle_status` falls
  back to `R3Strategy._scheduled`, `plan_strangle` passes `entry_net` to `R3Spec.margin`, the agent's `ENTRY_T` is
  per class: the Friday condor decides at 15:00 on the last session of the week, its own job
  `validated_vrp_wcfri_entry`). Settings `VALIDATED_IC2510_*` / `VALIDATED_WCFRI_*` (enabled default false, 1 lot).
- Lab parity: ic_25_10 152/152; wc_fri 145/145 plus 9 plans on the expiry day of the lab's still-open structure,
  which the agent skips (`position_open`: one structure at a time, as the lab).
- Real-price check (`stratlab/STRANGLE_REALPRICE.md`): ic_25_10 negative (credit 0.802, PF 0.95); wc_fri positive
  (PF 1.17) with credit 0.657 < 0.80. Candidates, PAPER only; `platform_scheduler.OPTION_AGENTS` lists the family
  (settlement and marks run for every member).

#### Candidate agent: the builder's promoted strategies (`agents/builder_promoted.py`, key `bld_promoted`)

- Added 25 Nov 2026: reads `builder.Builder(...).state()["promoted"]` at run time and trades every promoted strategy
  whose rule it can run live (`supported()`: gap_fade fade_day / idio_gap, entry o0915, exit bracket / bracket_min /
  time_min, MIS stocks); others are listed as forward-lab only. Decision = the builder engine's: trigger and MAX_GAP,
  the PREVIOUS session's market type (`builder_engine.market_types`), the frozen `universe_names`, ranking |gap| then
  name, `MAX_PER_DAY`, no special session; entry at the 09:15 auction print (09:15:05, inside `_validated_open`); exit
  = `builder_engine.walk_session` on the day's Kite minute bars after the rule's deadline (jobs `validated_bld_exit`
  09:16-09:59 and 15:16-15:25); size = the candidate's size regime (`trade_qty`). Live-only guards: corporate action
  on the day; `VALIDATED_BUILDER_PROMOTED_MAX_GROSS` (Rs 50 lakh) over all strategies; `VALIDATED_BUILDER_PROMOTED_PAUSED`
  (comma-separated promoted ids, default empty): an operator-paused strategy opens no new position (its open positions
  still exit by its rule; the status lists it `paused: true`); `VALIDATED_BUILDER_PROMOTED_NOTIONAL_SCALE` sizes trades. Open positions are listed in
  `overnight_holdings()` so the 15:15 square-off leaves them to their own exit. `VALIDATED_BUILDER_PROMOTED_ENABLED`
  default false. Parity: `parity_builder_promoted.py` (own process; `t_bp_lab_parity`): 20,320 engine entries of the
  eight server promotions of 23-25 Nov matched (prices / ids replayed from the seeds). Not executable as tested
  (auction print), PAPER only, a candidate.

### Agent Enable/Disable

Per-agent toggles live in `bot_state.py` (persisted `agent_enables.json`; keys of removed agents are kept on disk and
ignored). `POST /settings/agent-enables` or `POST /api/v2/strategies/{name}/enable` set them; the server flags
`VALIDATED_<X>_ENABLED` are the master switches.

### Settings Pattern

All settings are read from the environment / `.env` at startup via `pydantic-settings`; runtime changes mutate the
`settings` object and are never written back. Trading states and the approval mode are persisted in their own files
next to the ledger.
