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
cd algotrader_v4 && python lab_drift_build.py --b20 <f> --b9 <f> --sensex <f> --b5 <f> --split <f> --b21 <f> --b24 <f> --b24-days <rows.json>   # rebuild lab_drift.json (the regular studies' --out files; one left out keeps its entries)
cd algotrader_v4 && python -m pytest test_auction_trail.py test_hardening.py test_lab_drift.py test_ledger_errata.py test_price_check.py test_stock_quote_recorder.py test_index_quote_recorder.py test_preopen_recorder.py test_regular_batch5_open.py test_live_pilot.py   # pytest-style files
```

Copy `.env.example` to `.env` (only the variables `config.py` declares are read; others are ignored).

## Architecture (after the core rebuild — see REBUILD.md)

Everything is PAPER - with ONE exception since 30 Dec 2026, off by default: the real-money pilot `live_pilot.py`
(section "Real-money pilot" below). The kept strategies are four lab-validated agents driven by `platform_scheduler`
jobs at the tested IST times; there is no tick-driven strategy engine any more.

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
| `drift_monitor.py` | live-vs-lab drift and fill quality, warnings only; lab reference = `lab_risk.json` (the first lab's 7 agents), else `lab_drift.json` (27 Dec 2026, `lab_drift_build.py`: the 19 agents from the regular studies; says what one lab trade is - `bet` row / group / day - and `fixed_size` for agents that ignore the notional scale; option agents' slippage reference = 1 % of the price, at least Rs 0.05, on the live entries' prices; `gap_half` is summary only: frequency and fills; `bld_promoted` has none; since 29 Dec 2026 also `AUC-FADE-2PCT-RUN_2` = `auc_fade` while its trailing stop is on). `lab_drift.json` is read ONLY by the drift monitor - never by `risk_budget`, so it cannot change a trade size (`test_lab_drift.py`) |
| `live_readiness.py` | LIVE prerequisites (static IP …); LIVE stays impossible for the kept strategies |
| `live_pilot.py` | REAL-MONEY PILOT, the only code that sends a real order (30 Dec 2026, owner's request; `LIVE_PILOT_ENABLED` default false; the app's mode stays PAPER): repeats the paper structure `opt_wcfri` has just opened with real LIMIT orders, 1 lot; own state file, loss limits, order cap, connection tests; `GET /api/v2/live-pilot`; job `live_pilot_minute`; section "Real-money pilot" below; tests `test_live_pilot.py` |
| `kite_client.py` | Kite wrapper; PAPER broker (`_paper_orders` / `_paper_positions`, `paper_fill_at`, stress slippage `PAPER_SLIPPAGE_BPS`); LIVE: MARKET requests become price-protected LIMITs (off the quote, else the price feed) and are REFUSED with no price at all (never an unprotected MARKET order); every LIVE order gets a unique tag (`unique_tag`: strategy prefix + 8 hex) and `_place_once` searches the order book for it before any retry, so an order whose outcome was unknown is never sent twice; `track_order` follows an order to COMPLETE / CANCELLED / REJECTED (part-fills visible); `reconcile_positions` lists app-vs-broker differences (broker = truth, logged as errors) |
| `alerts.py` | owner alerts (`ALERTS_ENABLED`, default false; Telegram): every ERROR log line (rate limited: same text once per 30 min, 30 a day), a morning all-clear 08:58 and an evening report 15:50 on trading days; health checks (scheduler; Kite session from 08:58 on a trading day; price tick <= 300 s old in market hours) shown by `/health` (`status` ok / degraded) and `/health/strict` (HTTP 503 when failing, for an outside uptime monitor) |
| `paper_book.py` | PAPER book snapshot / restore (old snapshots load; removed engines' blocks ignored) |
| `performance.py` | ledger after costs, per-strategy stats, daily scoreboard vs NIFTY 50; the stored day totals follow the ledger (29 Dec 2026, `_resum_days`: a trade booked after the 15:35 snapshot, a corrected row); `correct` = put a wrongly booked row right in the open (`<field>_booked` keeps the old values, `erratum` the reason, the old file stays as `performance.before-<erratum>.json`); `day_breakdown` = one day's closed trades per agent, written to the log by the 15:35 job as `[scoreboard]` lines (`platform_scheduler.scoreboard_lines`: trades, money traded, net, net at the measured entry touch, open positions; 28 Dec 2026, it was Telegram only) |
| `ledger_errata.py` | corrections of paper trades booked at a wrong price, found by RULE (never a list of trades), made once by the start-up job `_validated_catch_up` after the agents' catch-up. `closing-auction-2026` (29 Dec 2026): `attn_on` purchases of 3 Aug - 4 Dec 2026, booked at the lowest offer of the closing auction's book, get the official close of the purchase day + 5 bps (the exchange's daily file in `builder_data`); a missing close = the row stays, is named in the log and tried again at the next start. A new erratum = a new rule + tests here, never an edit of the ledger file; tests `test_ledger_errata.py` |
| `price_check.py` | every share price booked on the last trading day against the exchange's own daily file (29 Dec 2026; job `price_check` 06:50 IST, only with `BUILDER_DATA_ENABLED`; reads the data layer's copy, no request, no order): exits and entries of the ledger + entries of the open positions; named = a price outside the day's low and high (paper slippage and rounding allowed: it can't be) or an entry from 15:10 on more than 2 % from the official close (an auction book's price; rare in a fast market); an exit is judged by the day its note names (the builder books "time on 20261216" the next morning at that day's price). One `[price-check]` log line a trading day, an ERROR when there is a price to name. On the ledger since 11 Nov 2026 it names the 11 wrong `attn_on` purchases and nothing else; tests `test_price_check.py` |
| `sebi_compliance.py` | pre-order checks, kill switch / pause, audit log; a triggered kill switch is persisted (`kill_switch.json` next to the ledger, `KILL_SWITCH_FILE`) and restored KILLED after a restart until `reset_kill_switch` |
| `forward_test.py`, `shadow_registry.py`, `option_bar_archiver.py` | observers (no orders) |
| `forward_lab.py` (+ `forward_lab_store.py`, `forward_lab_engine.py`, `forward_lab_build.py`) | forward lab: every lab strategy (608 catalogue + 668 tfgrid + the 4 live rules) on each new session after the close, engine in its own process, hash-chained ledgers, frozen rule `forward_lab_rule.json` (sha256 pinned in `forward_lab.RULE_SHA256`), lab references `forward_lab_baseline.json`; `FORWARD_LAB_ENABLED` default false; `GET /api/v2/forward-lab` |
| `bot_state.py` | per-agent enable toggles and the persisted operator Stop |
| `builder.py` (+ `builder_run.py`, `builder_forward.py`, `stratlab/builder_*.py`) | AUTOMATIC STRATEGY BUILDER, PAPER research only, `BUILDER_ENABLED` default false: every night from 17:30 IST and 02:30 IST (a restart inside 17:30-06:30 resumes it 3 minutes later: `builder_resume` one-shot job, `BUILDER_RESUME_ON_START` default true, 18 Dec 2026; builder/v28; v3-v27: 02:30 only; Saturday 06:00 under v1 / v2) one batch of 400 candidates from our own data (5 agents × 4 market types × 20; 480 = 6 agents from builder/v27, `stratlab/builder_grammar.py`, deterministic, never re-drawn), frozen in the hash-chained registry `<volume>/builder/registry.jsonl` BEFORE evaluation, evaluated in its own process (nice 10, ≤ 2 workers, `BUILDER_MEM_MB`, `BUILDER_TIME_LIMIT_S`, resumable; the snapshot process that reads the whole cash table in chunks and freezes the inputs has its own limit `BUILDER_SNAPSHOT_MEM_MB` 6144) under the frozen rule `builder_rule.json` (sha256 pinned in `builder.RULE_SHA256`; DISCOVERY / VALIDATION / one FINAL look, shuffle / placebo / planted controls, DSR ≥ 0.95 at an N that never shrinks); proven → generated `<volume>/builder/catalog/builder_gen.py` + the forward lab's separate family `builder/v1` (`builder_forward_rule.json`, pinned in `builder_forward.RULE_SHA256`; `forward_lab_rule.json` untouched); never changes a rule or a batch after the fact (defects are `erratum` records); the sandbox's batches 0001-0006 are imported on first use, in order, from `builder_seed_0001.json` and `builder_seed_0002_0006.json` (sha256 pinned in `builder.SEED_SHA256` / `SEED2_SHA256`, `builder.seed_files()`; every file verified before anything is written; skipped in the sandbox registry they came from): N starts at 4,979, their 2,400 keys are never re-drawn, the server's first own batch is 0007, and batch 0003's proven strategy (`bld0003_int_hig_02_0ea14e`) is imported as a `promoted` record (`seeded: true`) that `reconcile_forward` registers with the builder/v1 forward family on the next builder run; every batch is evaluated on IMMUTABLE inputs frozen with it (`stratlab/builder_bundle.py`: panels + features + option tables, ~160 MB at full scale, and hard links to the data layer's minute files) under `<volume>/builder/inputs/`, so a timed-out / crashed run resumes on identical data; after 3 failed attempts, or when the frozen inputs are gone and the live data changed, the batch is recorded `failed` (its candidates stay in N and in the never-redraw set) and the queue moves on; the builder/v1 forward family runs on its own job (07:05 IST, result logged as `[builder] forward run: ...`, ERROR for a failed family; retried at 08:00 / 08:35 only when a family's plan of the day is missing, `builder_forward.missing_plans`, job `builder_forward_retry`, 18 Dec 2026; each family's forward process runs under `BUILDER_FORWARD_MEM_MB` (6,144; `builder_forward.forward_mem_mb`, single-threaded `builder.PROCESS_ENV`) since 19 Dec 2026, when the bench family outgrew builder_run's default 3,584 MB; `BUILDER_ENABLED`, independent of `FORWARD_LAB_ENABLED`, under the data layer's lock), which also retries a failed forward registration of a promoted strategy (`forward_registered` / `forward_register_failed` records); `BUILDER_MAX_MB` (400) disk cap (a hard-linked file counts once the data layer replaced it; 23 Dec 2026: before the first batch and after each completed one `nightly_job` deletes the per-unit work files of every ingested batch, `Builder.prune_evaluated` / `PRUNE_WORK` - discovery / planted / selection / validation / final / proof JSON, run.log, summary.json.gz; result.json.gz, candidates.json and work/trades stay; logged `[builder] pruned evaluated work files`), caches on ephemeral `BUILDER_CACHE_DIR`; `GET /api/v2/builder`, `/api/v2/builder/batches/{id}`, dashboard page Builder. **builder/v2** (`builder_rule_v2.json`, pinned in `builder.RULE_SHA256_V2`; v1 stays valid, never rewritten): grammar bg2 = bg1 × the stock UNIVERSE (`NIFTY100` = the 97, `NIFTY200` = the 97 + the data layer's added NIFTY 200 names with complete minute data over the split, `TOP500` = daily-grid stock blocks, `INDEX`); a bg2 sentence whose universe is bg1's implicit one is its bg1 twin and is never drawn once that bg1 key was drawn; one registry and one N across v1 and v2 (record `rule_upgrade`); a pending v1 batch is evaluated under v1 (`builder.rule_by_sha`); a new v2 batch waits (`waiting_data`) until the NIFTY 200 minute backfill is complete; a promoted strategy carries its universe's frozen names (`universe_names`, traded by its builder/v1 forward entry from the data layer's store). **builder/v3** (`builder_rule_v3.json`, pinned in `builder.RULE_SHA256_V3`; v1 / v2 stay valid, never rewritten): trade size from Rs 10 lakh capital per agent - grammar bg3 = bg2 under the size regime `c10` (`Candidate.size`, `builder_grammar.size_regime`): MIS stock trades (intraday, scalping) and stock trades at futures costs (the futures agent's stock sentences, swing shorts) are Rs 5 lakh per trade; OPTION lots follow the capital, decided at entry from the entry fills only (`stratlab/builder_options.option_lots` / `OPTION_SIZES`: long ATM and debit spreads Rs 1 lakh of net premium, iron condors Rs 1 lakh of maximum loss, naked strangles Rs 5 lakh of margin at the lab's 12 % of spot notional; capped at 1,800 NIFTY / 600 BANKNIFTY units per leg = one un-sliced order; the simulator `nsedata` is not edited: `nsedata.Position` is swapped for a sizing subclass while a re-sized option job runs); CNC delivery longs stay Rs 1 lakh and index futures 1 real lot - their earlier results ARE their Rs 10 lakh results (`stratlab/builder_engine.SIZE_TABLES` + `OPTION_SIZES` = the rule's `costs.size_rs`; `Engine.apply_rule` refuses a mismatch); a re-sized sentence has a NEW key (`['bg3', …, universe, 'c10']`: drawn again, every draw a new trial in N), a sentence of unchanged size (swing long-only, index futures) IS its bg2 sentence and is never re-drawn; the candidate carries its regime, so a pending / seeded v1 / v2 batch and a v1 / v2 promoted strategy (the seeded `bld0003_int_hig_02_0ea14e`) keep Rs 1 lakh, in the batch run and in the builder/v1 forward family; gates, splits, slippage, fees, controls, DSR unchanged; limitation recorded in the rule (`costs.capital`): for multi-session holds concurrent positions are not capped by the capital; schedule: EVERY NIGHT from 02:30 IST (job `builder_nightly` -> `builder.nightly_job_locked`, replaces Saturday 06:00; a start later than 04:30 is skipped) batch after batch, each frozen, evaluated and ingested before the next is frozen (`weekly_job` = one batch; N grows batch by batch), until the grammar has no undrawn sentence left (status `grammar_exhausted`; `builder.grammar_progress`, `undrawn` in `GET /api/v2/builder`), `BUILDER_NIGHT_BATCHES` (12) ran, 05:15 IST passed (no batch starts 05:15-15:45; an evaluation's limit ends 08:30) or a batch did not complete; data gates of a NEW v3 batch (`schedule.data_gates`, `data_wait_reason`): the NIFTY 200 minute universe AND the data layer's NSE archive backfill 2012 -> (`builder.nse_archive_status`, read-only on `builder_data`'s state with its own finality rule: every calendar day up to 10 days ago final - a day in an error status blocks and is named - and every past feed window fetched once; windows in error are reported, not waited for); the registry moves v1 -> v2 -> v3 with one `rule_upgrade` record per step; N under v3 also counts the lab's own catalogue re-test at this size (`dsr.lab_retest_trials` = 455: 435 strategies + 20 FINAL looks, 0 proven, `stratlab/SIZE10L.md`), so a fresh registry starts at N = 5,434 (4,979 after the seeds + 455); **builder/v4** (`builder_rule_v4.json`, pinned in `builder.RULE_SHA256_V4`; v1-v3 stay valid, never rewritten): grammar bg4 = bg3 byte for byte (every bg3 key unchanged, never re-drawn) + TRAILING-STOP exits for the intraday and scalping agents' minute-grid stock sentences (`builder_grammar.TRAIL_EXITS`: intraday `trail` 0.5 % / 1 % and `trail_be` 0.5 % / 1 % to the 15:15 square-off; scalping `trail_min` / `trail_be_min` 0.3 % / 0.5 % with a 30-minute limit; `trail_be` keeps the initial stop until the best price is +x in favour, then trails but never below entry); 2,944 new sentences with new `bg4` keys (no v1 twin), 29,188 in all; fills (`builder_engine.walk_session`): the stop is checked against each bar BEFORE it moves with that bar's best price (a bar that opens through it fills at the open, a touch inside the bar at the stop), so a bar can never both raise and hit its own stop; gates, sizes, controls, DSR, schedule unchanged; ATR-based trails added in v5; **builder/v5** (`builder_rule_v5.json`, pinned in `builder.RULE_SHA256_V5`; v1-v4 stay valid, never rewritten): grammar bg5 = bg4 byte for byte + ATR TRAILING-STOP exits for the same sentences (`builder_grammar.ATR_EXITS`: intraday `trail_atr` / `trail_be_atr` k = 0.5 / 1.0 to 15:15; scalping `trail_atr_min` / `trail_be_atr_min` k = 0.25 / 0.5 within 30 minutes); distance = k x ATR(14) / previous close, ATR(14) = mean true range of the 14 sessions before the entry day from the symbol's own 1-minute bars (special sessions skipped; fewer than 15 earlier sessions: no trade) - `builder_engine.atr_fraction` / `atr_walk`, resolved in `Engine.resolve_walks`, then filled exactly like the bg4 kind; 2,944 new `bg5` keys, 32,132 sentences in all; the live `bld_promoted` agent trades promoted v4 / v5 trailing rules (ATR from Kite's 1-minute history, `prev_sessions_hlc`); **builder/v6** (`builder_rule_v6.json`, pinned in `builder.RULE_SHA256_V6`; v1-v5 stay valid, never rewritten): grammar bg6 = bg5 byte for byte + 8 NEW daily stock blocks from the daily OHLCV panel (`builder_grammar.BLOCKS_BG6`, kept out of `BLOCKS` so bg1-bg5 never change; signals in `builder_engine.EXTRA`: `st_rev_losers` / `st_rev_winners` 5-session reversal, `high52`, `mom12_1`, `ma200_up` / `ma200_down` on volume, `breakout20` / `breakdown20` on volume), every price-history signal suppressed while a corporate-action exclusion day is in its look-back window (`builder_engine.ca_clean`); sentences by the earlier daily-block rules (swing every exit x TOP500 / NIFTY100 / NIFTY200; futures the short-side blocks); 4,560 new `bg6` keys, 36,692 sentences; the live `bld_promoted` agent trades promoted daily-grid SWING rules that only go long (CNC): the builder forward run (07:05) writes each daily rule's entries for the next open (`Engine.pending_daily`, the engine's own `_plan_daily` filters - parity-tested against the engine's next-session plan) and its trades; at 09:15:05 the agent exits each swing position when the engine's trade of the same rule / symbol / entry day has closed (at the engine's exit price; a position the engine never entered exits at the LTP as a deviation), then enters the pending signals at the open (SEBI check, corporate-action guard, shared gross cap, CNC delivery costs); a plan missing or not ending on the previous session trades nothing; swing shorts (stock futures) stay unsupported. Minute rules: every exit of the gap blocks is live (bracket / bracket_min / time_min / trails / ATR trails, plus `time` = the time_min walk ending at 14:30 / 15:15 = the panel's o1430 / o1515, and the VWAP `signal` / `signal_min` walks; parity-tested in test_builder.test_live_time_and_vwap_exits_match_the_engine). Promoted strategies of any other kind are still followed automatically by the builder forward family (paper simulation on real data) and listed `ok: false` until live support is added. test_builder's current-version assertions derive from `builder.RULES` / `GRAMMAR_VERSION` (CHAIN, CUR_V, CUR_G, CUR_TOTAL); **builder/v7** (`builder_rule_v7.json`, pinned in `builder.RULE_SHA256_V7`; v1-v6 stay valid): grammar bg7 = bg6 byte for byte + 10 NEW daily stock blocks (`BLOCKS_BG7`), buy side `rsi2_dip` (Wilder RSI(2) <= 5 / 10 above the 200-day mean), `ibs_low` (internal bar strength <= 0.1 / 0.2 above it), `down_streak` (3 / 4 lower closes above it), `nr7_up` (NR7, close in the top half / quarter), `gap_up_hold` (open >= 3 / 5 % up, close >= open), and their SELL-side mirror images `rsi2_spike`, `ibs_high`, `up_streak`, `nr7_down`, `gap_down_hold` (below the 200-day mean / gap down that holds); `ca_clean` as bg6; swing sentences for all 10 (longs CNC Rs 1 lakh, shorts stock futures c10 = Rs 5 lakh, F&O names only) and futures-agent sentences for the 5 sell-side blocks; and for EVERY other agent: options + index futures get 12 index blocks on NIFTY 50's daily open / close and India VIX (`BLOCKS_BG7_IDX`: RSI(2) dip / spike, 3 / 4-day streaks, turn of the month, 200-day crosses, 20-session close breakouts, a 0.5 / 1 % gap that holds, a VIX drop of 10 / 15 %; `builder_engine.r_idx_*`, `r_vix_drop`; both NIFTY and BANKNIFTY trade NIFTY 50's signal as every earlier index block), intraday gets every bg6 / bg7 daily stock block traded the next morning (entries 09:15 / 09:20, bg1's previous-evening rule) and the 14:30 intraday-momentum block `halfhour_mom` (`BLOCKS_BG7_MIN`: |return from yesterday's close to 09:44 / 14:29| >= 0.5 / 1 %, WITH it from 14:30, Gao-Han-Li-Zhou 2018; exits 15:15 / brackets / VWAP), scalping gets `halfhour_mom` with scalping exits: 18,720 new `bg7` keys (an intraday sentence on a bg6 block is a bg7 candidate), 55,412 sentences. Live: the swing / futures stock rules trade automatically (below); index / option / intraday-previous-evening / 14:30 rules are forward-tested automatically until their live support is added. `bld_promoted` trades every daily-grid STOCK rule of the swing and futures agents in PAPER, both sides: longs in CNC at delivery costs, shorts / futures-agent trades at the stock's price with FUTURES costs (the engine's own booking, `BE.cost_kind`; the position carries `cost_kind` and `paper_only`; a LIVE short needs the futures contract order path, not built - LIVE stays refused); **builder/v8** (`builder_rule_v8.json`, pinned in `builder.RULE_SHA256_V8`; v1-v7 stay valid): grammar bg8 = bg7 byte for byte + 2 scheduled-event swing blocks (`BLOCKS_BG8`, CNC longs, traded live the morning after a pass): `pre_results` (earnings-announcement premium: a RESULTS board meeting whose notice is public by today's close is 2 .. 5 / 10 weekdays away; buy next open, exit `event` = close before the meeting or a 3 / 5 % bracket within 20 sessions; `<events>/boardmeet.csv.gz`, `builder_engine.bm_next`, frozen in the bundle as `f_bm_next` - older bundles without it still load) and `div_runup` (dividend >= 1 / 2 % of the close, known, ex-date 6 weekdays away, hold 5; the frozen corporate-action table); weekday counts, not session indices, so the backtest and the live forward run decide identically (a holiday shifts the exit one session); 144 new `bg8` keys, 55,556 sentences; **builder/v9** (`builder_rule_v9.json`, pinned in `builder.RULE_SHA256_V9`; v1-v8 stay valid): grammar bg9 = bg8 byte for byte + statistical-arbitrage PAIRS blocks (`BLOCKS_BG9`: `pair_laggard` long / `pair_leader` short; `builder_engine.pair_z`: each month the peer = the most correlated other member over the 250 daily log returns before the month's first session, corr >= 0.6; z of log(close / peer close) over the last 60 sessions, both legs `ca_clean`; |z| >= 2.0 / 2.5) for swing (both sides, every exit), the futures agent (sell side) and intraday (next morning, 09:15 / 09:20) and the VOLATILITY RISK PREMIUM block (`BLOCKS_BG9_IDX` `vrp_rich`, `builder_engine.r_vrp_rich`: India VIX - NIFTY's 20-session realised vol >= 3 / 6 points, optionally VIX >= its 252-session median) for options, NEUTRAL structures only (short strangle / iron condor, weekly / monthly, every options exit); 2,736 new `bg9` keys, 58,292 sentences. Live: swing / futures pairs rules trade automatically through the forward plan; intraday-pairs and option rules are forward-tested until live support is added. Cash-futures arbitrage was considered and not added (its return is financing carry, not an edge; needs a two-leg order path); **builder/v10** (`builder_rule_v10.json`, pinned in `builder.RULE_SHA256_V10`; v1-v9 stay valid): grammar bg10 = bg9 byte for byte + `rel_open30` (`BLOCKS_BG10_MIN`, `builder_engine.r_rel_open30`: the stock's 09:15 open -> 09:44 close return minus NIFTY 50's >= 0.5 / 1 %, cont / fade from 09:45; intraday + scalping exits), `overnight_mom` (`BLOCKS_BG10`, long: the last 20 overnight log returns sum >= 3 / 6 %, tug = while the 20 intraday log returns sum <= 0, Lou-Polk-Skouras) and `max_lottery` (short: the largest one-session return of the last 21 >= 8 / 12 %, Bali-Cakici-Whitelaw), both `ca_clean`, for swing (every exit), the futures agent (max_lottery) and intraday (next morning); 3,504 new `bg10` keys, 61,796 sentences. Live: swing / futures rules trade automatically; intraday / scalping bg10 rules are forward-tested until live support is added; **builder/v11** (`builder_rule_v11.json`, pinned in `builder.RULE_SHA256_V11`; v1-v10 stay valid): grammar bg11 = bg10 byte for byte + the futures agent's BUY side: every long-only daily stock block of bg1-bg10 (`builder_grammar.BG11_FUT_LONG`, 24 blocks; split_runup / pre_results / div_runup excluded) as a stock-futures LONG (next open, every futures exit, TOP500 / NIFTY100 / NIFTY200 F&O names, c10, futures costs); 5,160 new `bg11` keys, 66,956 sentences; traded live through the forward plan like every futures-agent daily stock rule; **builder/v12** (`builder_rule_v12.json`, pinned in `builder.RULE_SHA256_V12`; v1-v11 stay valid): grammar bg12 = bg11 byte for byte + 8 classic-indicator daily stock blocks (`BLOCKS_BG12`: `ema_cross_up` / `_down` EMA 10/30 or 20/50, `macd_up` / `_down` MACD 12/26/9 with zero any / trend, `supertrend_up` / `_down` Supertrend(10, 2 / 3) on Wilder ATR (`builder_engine.supertrend_dir`), `boll_lower` / `boll_upper` Bollinger(20, 2 / 2.5) reversion against the 200-day trend; all `ca_clean`), chosen as the most common rules in public Indian algo repositories (no published result used): swing (every block, every exit), futures (sell side + buy side as stock-futures longs), intraday (next morning); 8,832 new `bg12` keys, 75,788 sentences; **builder/v13** (`builder_rule_v13.json`, pinned in `builder.RULE_SHA256_V13`; v1-v12 stay valid): grammar bg13 = bg12 byte for byte + the `BLOCKS_BG8` event blocks (`pre_results`, `div_runup`) traded INTRADAY the next morning (09:15 / 09:20, every intraday exit, NIFTY100 / NIFTY200, c10); an intraday sentence on a bg8 block is a `bg13` candidate (the swing ones keep their bg8 keys); 768 new keys, 76,556 sentences; **builder/v14** (`builder_rule_v14.json`, pinned in `builder.RULE_SHA256_V14`; v1-v13 stay valid): grammar bg14 = bg13 byte for byte + index-futures trend rules for the futures agent (`BLOCKS_BG14` on NIFTY 50's daily close, NIFTY / BANKNIFTY futures, 1 real lot: `idx_ema_up` / `_down` EMA 10/30 or 20/50, `idx_macd_up` / `_down` MACD 12/26/9 zero any / trend, every futures exit; `idx_tsmom_up` / `_down` time-series momentum, the 63 / 126 / 252-session return turning positive / negative, vol any / calm (VIX < its 80th pct), exits `TSMOM_EXITS` hold 20 / 40 / 60 or sma10 within 60); 1,024 new keys, 77,580 sentences; index rules are forward-tested until live support is added; **builder/v15** (`builder_rule_v15.json`, pinned in `builder.RULE_SHA256_V15`; v1-v14 stay valid): grammar bg15 = bg14 byte for byte + opening-range breakout / VWAP blocks for intraday and scalping (`BLOCKS_BG15`: `orb15` 09:44 close beyond the 09:15-09:29 range, entry 09:45; `orb30` 10:59 close beyond the 09:15-09:44 range, entry 11:00; `vwap_dev` 09:44 close >= 0.5 / 1 % from the 09:15-09:44 VWAP; cont / fade) on new optional minute fields `stratlab/minute_extra.EXTRA_MIN_FIELDS` (own module: `datagen_features.py` stays byte for byte as pinned by the datagen_v1 pre-registration) (h0929 / l0929 / h0944 / l0944 / vw0944 / c1059 / o1100; kept OUT of MIN_FIELDS so the lab caches and older bundles keep their layout; server minute-panel cache key `mp3`; frozen in bundles as `mx_<field>`, absent in older bundles = no signal); the 11:00 entry lives in `builder_grammar.EXTRA_ENTRY_MIN` / `ENTRY_ALL` (the engine and the live agent's deadline lookups read ENTRY_ALL; ENTRY_MIN, which the live agent fingerprints, is unchanged); 2,016 new keys, 79,596 sentences; forward-tested until live support is added; **builder/v16** (`builder_rule_v16.json`, pinned in `builder.RULE_SHA256_V16`; v1-v15 stay valid): grammar bg16 = bg15 byte for byte + 14 more classic-indicator daily stock blocks (`BLOCKS_BG16`, both sides, all `ca_clean`: `donchian_up` / `_down` close beyond the previous 20 / 55 sessions' high / low, `stoch_up` / `_down` Stochastic(14,3,3) %K/%D cross at <= 20 / 30 or >= 80 / 70, `cci_up` / `_down` CCI(20) back over -100 / -200 or +100 / +200, `adx_di_up` / `_down` DI cross with Wilder ADX(14) >= 20 / 25, `keltner_up` / `_down` fresh close beyond EMA(20) +- 1.5 / 2 x ATR(10), `inside_bar_up` / `_down` mother-bar breakout (trend any / 50-session mean), `cpr_narrow_up` / `_down` next session's central pivot range <= 0.1 / 0.25 % with the close above / below it; `builder_engine.r_donchian` / `r_stoch` / `r_cci` / `r_adx_di` / `r_keltner` / `r_inside_bar` / `r_cpr_narrow`) in bg12's layout: swing (every exit), futures (sell side + buy side as stock-futures longs), intraday (next morning); 15,456 new keys, 95,052 sentences; swing / futures rules trade live through the forward plan, intraday ones are forward-tested until live support is added; **builder/v17** (`builder_rule_v17.json`, pinned in `builder.RULE_SHA256_V17`; v1-v16 stay valid): grammar bg17 = bg16 byte for byte + new sentences for EVERY agent: swing / futures / intraday-next-morning `willr_low` / `willr_high` (`BLOCKS_BG17`, Williams %R(14) at -95 / -90 above the 200-day mean or -5 / -10 below it); intraday + scalping `BLOCKS_BG17_MIN` `rel_open5` (09:15-09:19 return minus NIFTY 50's >= 0.3 / 0.6 %, from 09:20), `rel_open15` (09:15-09:29, >= 0.5 / 1 %, from 09:30), `open15` (no real gap, first 15 minutes >= 1 / 2 %, from 09:30), cont / fade; futures (NIFTY / BANKNIFTY futures) + options `BLOCKS_BG17_IDX` (`idx_rsi14_up` / `_down` RSI(14) back over 25 / 30 or under 75 / 70, `idx_boll_low` / `_high` Bollinger(20, 2 / 2.5) against the 200-day mean, `idx_donchian_up` / `_down` 55 / 100-close breakouts) and, for options, the `BLOCKS_BG14` index trend rules (EMA / MACD / time-series momentum; an options sentence on a bg14 block is a bg17 candidate, the futures agent's keep their bg14 keys); `builder_engine.r_willr` / `r_rel_open` / `r_open15` / `r_idx_rsi14` / `r_idx_boll` / `r_idx_donchian`; 11,328 new keys, 106,380 sentences; **builder/v18** (`builder_rule_v18.json`, pinned in `builder.RULE_SHA256_V18`; v1-v17 stay valid): grammar bg18 = bg17 byte for byte + the testable rules found most often in public Indian algo-trading repositories (GitHub survey 10 Dec 2026; rules only, no published result used), for every agent in bg17's layout: `BLOCKS_BG18` daily stock blocks (`consol_up` / `_down` 20-session span <= 8 / 12 % then a close beyond it, `trend_template` Minervini's template turning true within 15 / 25 % of the 250-session high (long), `mom3_up` / `_down` 3 green / red sessions with volume any / rising, `rsi_sma_up` / `_down` RSI(14) crossing its 9-session average at <= 40 / 50 or >= 60 / 50, `ma_bounce_up` / `_down` SMA 20 / 50, `ichimoku_up` / `_down` cloud break (Tenkan / Kijun any / cross), `psar_up` / `_down` Parabolic SAR flip with ADX(14) >= 20 / 25, `heikin_up` / `_down` Heikin-Ashi turn without the opposite wick after 1 / 2 opposite candles; all `ca_clean`) for swing, futures (both sides) and intraday next morning; `BLOCKS_BG18_MIN` `ohl` (open = low / high of 09:15-09:29 within 0.05 / 0.1 %, from 09:30) and `surge` (10:59 close >= 3 / 5 % from the previous close, from 11:00), cont / fade, for intraday + scalping; `BLOCKS_BG18_IDX` (`idx_rsi_sma_*`, `idx_consol_*` on NIFTY 50's closes) for options and NIFTY / BANKNIFTY futures; `builder_engine.r_consol` / `r_trend_template` / `r_mom3` / `r_rsi_sma` / `r_ma_bounce` / `r_ichimoku` / `r_psar` (`psar_dir`) / `r_heikin` (`heikin_ashi`) / `r_ohl` / `r_surge` / `r_idx_rsi_sma` / `r_idx_consol`; 20,080 new keys, 126,460 sentences; not included for lack of data: option-chain PCR / max pain / OI strikes, intraday OI, intraday option-price structures (iron fly, ratio spreads), sector rotation, Camarilla pivots on minute bars; **builder/v19** (`builder_rule_v19.json`, pinned in `builder.RULE_SHA256_V19`; v1-v18 stay valid): grammar bg19 = bg18 byte for byte + the rest of the GitHub survey's rules our data can test, in bg18's layout: `BLOCKS_BG19` daily stock blocks (`vcp_up` three contracting 10-session ranges, the newest <= 6 / 10 %, close above the 30-session high; `vol_dry_up` / `_down` yesterday's volume the lowest of 20 / 30 sessions, today beyond yesterday's high / low on more volume; `camarilla_up` / `_down` pivots from yesterday's bar, brk = close through H4 / L4, rev = L3 / H3 tagged and rejected; `cpr_pos_up` / `_down` today's CPR from yesterday's bar (width <= 0.5 / 1 %), opened inside, closed beyond; `golden_up` / `_down` close >= 0.618 / 1.0 x yesterday's range beyond yesterday's close; `pdhl_up` / `_down` previous-day high / low break after opening inside, trend any / SMA50; all `ca_clean`) for swing, futures (both sides) and intraday next morning; `BLOCKS_BG19_MIN` `candle2` (09:30-09:44 candle takes out candle 1's high / low by >= 0 / 0.2 % and closes back beyond candle 1's close; cont / fade from 09:45) for intraday + scalping; `BLOCKS_BG19_IDX` `idx_mom3_*` (trend any / SMA50) and `idx_ma_bounce_*` (SMA 20 / 50) on NIFTY 50 for options and NIFTY / BANKNIFTY futures; `builder_engine.r_vcp` / `r_vol_dry` / `r_camarilla` / `r_cpr_pos` / `r_golden` / `r_pdhl` / `r_candle2` / `r_idx_mom3` / `r_idx_ma_bounce`; 14,992 new keys, 141,452 sentences; still not testable: PCR / max pain / OI strikes in the signal context, intraday OI, intraday option structures, sector rotation, Renko / 5-EMA alert candles (no 5-minute series); **builder/v20** (`builder_rule_v20.json`, pinned in `builder.RULE_SHA256_V20`; v1-v19 stay valid): grammar bg20 = bg19 byte for byte + regular calendar / anomaly rules for every agent: `BLOCKS_BG20` `tom_stock` (1 / 3 weekdays of the month left after today - a weekday count, so backtest and live decide identically - trend any / SMA200, long), `weekend_rev_down` / `_up` (a Friday move of 2 / 4 % reversed from Monday's open), `low_vol` (60-session volatility entering the calmest 10 / 20 % of the cross-section above the 200-session mean, long) for swing, futures and intraday next morning; `BLOCKS_BG20_MIN` `aft_trend` (09:44 -> 14:29 move >= 1 / 2 %, cont / fade from 14:30) for intraday + scalping; `BLOCKS_BG20_IDX` `idx_weekend_rev_*` (NIFTY Friday move 1 / 1.5 %) and `idx_calm` (VIX percentile falling to <= 10 / 20 % above NIFTY's 50-session mean) for options and NIFTY / BANKNIFTY futures; `builder_engine.r_tom_stock` / `r_weekend_rev` / `r_low_vol` / `r_aft_trend` / `r_idx_weekend_rev` / `r_idx_calm`; 7,792 new keys, 149,244 sentences; **builder/v21** (`builder_rule_v21.json`, pinned in `builder.RULE_SHA256_V21`; v1-v20 stay valid): grammar bg21 = bg20 byte for byte + the testable rules of a wider internet survey (papers, practitioner sites, forums, 10 Dec 2026; rules only; the survey found NO Indian rule with clean, replicated out-of-sample evidence after costs, so each is only a candidate): `BLOCKS_BG21_EVT` `pre_buyback` / `pre_bonus` (a board meeting whose purpose names a buyback / bonus issue, notice public by today's close, 2 .. 5 / 10 weekdays away; buy next open; `event` exit pre = close before the meeting, post = close of the session after it; 3 / 5 % brackets within 20 sessions once; `builder_engine.bm_next_kind`, frozen in the bundle as `f_bm_buyback` / `f_bm_bonus` - older bundles without them still load) for swing (CNC longs) and intraday next morning (mode pre); `BLOCKS_BG21` `fip_mom` (frog-in-the-pan: 12-1 return entering the top 10 / 20 % with information discreteness <= -0.05 / -0.10) and `illiq` (first session of the month, most illiquid 10 / 20 % by Amihud's 250-session measure among stocks trading >= Rs 1 / 5 crore a day), long, for swing and the futures agent (stock-futures longs); `BLOCKS_BG21_IDX` `idx_expiry_week` (3 / 5 weekdays to the nominal monthly expiry - last Thursday, last Tuesday from 1 Sep 2025, `builder_engine.monthly_expiry`) for options and NIFTY / BANKNIFTY futures; `BLOCKS_BG21_IDXMIN` `idx_overnight` (index futures 15:21 -> next open / hold_m 5, filter any / up on the day) for the futures agent; scalping gets nothing new; 4,512 new keys, 153,756 sentences; not testable: option-chain PCR, RBI / Budget vol crush, F&O / index inclusion, futures basis, ex-dividend capture; **builder/v22** (`builder_rule_v22.json`, pinned in `builder.RULE_SHA256_V22`; v1-v21 stay valid): grammar bg22 = bg21 byte for byte + common screener / chart rules still missing, in bg18's layout: `BLOCKS_BG22` (`engulf_up` / `_down` engulfing body after a 5-session move of 3 / 6 %, `hammer` / `shooting_star`, `pocket_pivot` above the 10 / 50-session mean, `rs_high` (stock / NIFTY 50 line at a fresh 55 / 120-session high, lead any / before the price) / `rs_low`, `squeeze_up` / `_down` Bollinger width at its 60 / 120-session low then a close outside the band, `mfi_up` / `_down` MFI(14) 20 / 30, `obv_up` / `_down` OBV at a fresh 20 / 55-session extreme before the price; all `ca_clean`) for swing, futures (both sides) and intraday next morning; `BLOCKS_BG22_IDX` `idx_engulf_*` / `idx_squeeze_*` on NIFTY 50 for options and NIFTY / BANKNIFTY futures; scalping nothing new; `builder_engine.r_engulf` / `r_hammer` / `r_pocket_pivot` / `r_rs_line` / `r_squeeze` / `r_mfi` / `r_obv` / `r_idx_engulf` / `r_idx_squeeze`; 17,632 new keys, 171,388 sentences; **builder/v23** (`builder_rule_v23.json`, pinned in `builder.RULE_SHA256_V23`; v1-v22 stay valid): grammar bg23 = bg22 byte for byte + OPTION-CHAIN sentiment from the F&O bhavcopy parts the data layer already stores (`<nse>/fo_parts/optidx` per strike for NIFTY, `optstk` aggregates per stock; end of day; `builder_engine.opt_sent`, frozen in the bundle as `f_os_<key>`, older bundles still load, an unreadable part = no signal that session): `BLOCKS_BG23` `stk_pcr_high` / `_low` (the stock's OI put-call ratio entering the top / bottom 10 / 5 % of its last 120 sessions, contrarian) and `stk_oi_break_up` / `_down` (close > 0 / 1 % beyond the nearest expiry's largest-call / put-OI strike, measured against the option's own underlying) for swing, futures (both sides) and intraday next morning; `BLOCKS_BG23_IDX` `idx_pcr_high` / `_low` (NIFTY PCR vs its previous 252 sessions), `idx_oi_support` / `_resist` (within 0.5 / 1 % of the put / call wall, first day), `idx_oi_break_up` / `_down` for options and NIFTY / BANKNIFTY futures; scalping nothing new; max pain not added (per-strike stock chains are kept only on expiry eves); 7,136 new keys, 178,524 sentences; **builder/v24** (`builder_rule_v24.json`, pinned in `builder.RULE_SHA256_V24`; v1-v23 stay valid): grammar bg24 = bg23 byte for byte + OUT-OF-THE-MONEY option buying: every bg23 `long_atm` options sentence gets a `long_otm` twin (same block, parameters, expiry, exit, universe, size c10) that buys the call nearest spot x 1.02 (bullish) / the put nearest spot x 0.98 (bearish), OTM only (`options_r4._nearest`; no traded OTM strike = no trade), Rs 1 lakh of premium (`option_lots` rule `premium`); `builder_grammar.OPTION_STRUCTURES_BG24` / `OTM_PCT` (kept out of `OPTION_STRUCTURES` so bg1-bg23 never change), `builder_options.make_plan`; real end-of-day option closes as every options sentence; 2,424 new keys, 188,220 sentences; **builder/v25** (`builder_rule_v25.json`, pinned in `builder.RULE_SHA256_V25`; v1-v24 stay valid): grammar bg25 = bg24 byte for byte + DIRECTIONAL OPTION SELLING: every bg23 `long_atm` sentence also gets a `credit_spread` twin (bullish: sell the put nearest spot x 0.98, buy the put nearest x 0.95 = bull put spread; bearish: the bear call spread at 1.02 / 1.05; OTM only, wing strictly further out; Rs 1 lakh max loss, `option_lots` rule `max_loss`) and a `short_otm` twin (the same short leg NAKED, unlimited risk; Rs 5 lakh margin at 12 % of spot notional, rule `naked_margin`); `builder_grammar.OPTION_STRUCTURES_BG25` / `CREDIT_WING_PCT`; credit bracket / side signal exits as before; 4,848 new keys, 207,612 sentences; **builder/v26** (`builder_rule_v26.json`, pinned in `builder.RULE_SHA256_V26`; v1-v25 stay valid): grammar bg26 = bg25 byte for byte + more FUTURES and OPTIONS sentences: the futures agent gets the intraday minute blocks on the index's own 1-minute bars (`BLOCKS_BG26_IDXMIN`, NIFTY / BANKNIFTY futures, 1 real lot, entry at the block's ready time, exits `IDX_MIN_EXITS` 15:15 / 0.5 % or 0.25 % stop 1:3 / VWAP: `idx_halfhour_mom` 0.3 / 0.6 % from 14:30, `idx_orb15` from 09:45, `idx_orb30` from 11:00, `idx_open15` 0.4 / 0.8 % from 09:30, `idx_ohl` from 09:30, `idx_candle2` from 09:45, `idx_aft_trend` 0.4 / 0.8 % from 14:30; cont / fade); `builder_engine.r_idx_min_*` = the unchanged stock functions applied to the `_NIFTY50_min` / `_NIFTYBANK_min` rows (`_on_index`, `_IndexRowsPanel`); traded live through the all-day minute path (index rows); the options agent gets an ATM `short_straddle` twin of every `short_strangle` sentence and an `iron_fly` twin (straddle + long wings 3 % further out, `IRON_FLY_WING_PCT`) of every `iron_condor` sentence (`OPTION_STRUCTURES_BG26`), plus NEUTRAL sentences (strangle / condor / straddle / fly x weekly / monthly x every options exit; signal exit = VIX back under its median) on `NEUTRAL_BG26_BLOCKS` (vix_drop, idx_calm, idx_expiry_week, idx_oi_support, idx_oi_resist); lots: iron_fly = max loss Rs 1 lakh, short_straddle = naked margin Rs 5 lakh (`option_lots`, `capital_per_position`); 1,568 new keys, 213,884 sentences; **builder/v27** (`builder_rule_v27.json`, pinned in `builder.RULE_SHA256_V27`; v1-v26 stay valid): a SIXTH agent `banknifty` (`builder_grammar.AGENT_BN`; `AGENTS` has 6, `AGENTS_V1` the first 5 and `agents_of(version)` decides which agents a version has, so bg1-bg26 grammars, fingerprints and draws are unchanged; batches of 480 = 6 x 4 x 20; planted carrier `fii_flow` on BANKNIFTY futures hold 5): every sentence trades BANK NIFTY on BANK NIFTY's OWN signals (until bg26 every index block read NIFTY 50's close for both indices): `BLOCKS_BN_DAILY` = the 37 NIFTY-close index blocks of bg7-bg22 recomputed on BANK NIFTY's daily bars (`builder_engine.r_bn_*` = `_on_bank(fn)`: the unchanged NIFTY function on `bank_ctx(ctx)`, a copy of the context whose daily `nifty` series is `Engine.idx["BANKNIFTY"]` = daily bars built from the `_NIFTYBANK_min` 1-minute bars, attached as `ctx.bank_daily`, own feature cache) + `bn_rel` (BANK NIFTY's 1 / 5-session return minus NIFTY 50's >= 1 / 2 %, cont / fade; `r_bn_rel`), as BANKNIFTY futures (next open, every futures exit, TSMOM_EXITS for time-series momentum, 1 lot) and BANKNIFTY options (long ATM / debit spread / long OTM / credit spread / short OTM; `bn_idx_calm` also strangle / condor / straddle / iron fly; weekly / monthly; every options exit; c10); `BLOCKS_BN_MIN` (`bn_rel_open5` / `15` / `30`: BANK NIFTY's first 5 / 15 / 30 minutes minus NIFTY 50's, cont / fade; `r_idx_min_rel_open` / `r_idx_min_rel_open30` on the index rows) with index-minute + scalping exits, and bg26's index minute blocks on BANK NIFTY with scalping exits; market types stay NIFTY's; options paths dispatch on `G.is_opt(c)` (product "opt") instead of the agent name; all 6,452 sentences per market type are live-supported (`is_idx_daily` / `is_option` / `is_minute_rule` accept the agent); parity tests `test_bg27_*`; 25,808 new keys, 239,692 sentences; **builder/v28** (`builder_rule_v28.json`, pinned in `builder.RULE_SHA256_V28`; v1-v27 stay valid): SCHEDULE ONLY (owner's request, 14 Dec 2026: test the grammar faster) - grammar bg27 byte for byte (no new key, nothing re-drawn), every other section builder/v27's word for word; batches start from 17:30 IST until 06:45 IST (`night_window_open`, `NIGHT_START_MIN_V28` / `NIGHT_STOP_MIN_V28`; v3-v27: 02:30 until 05:15), evaluations end by the NEXT 08:30 IST (`eval_end`); scheduler jobs `builder_evening` 17:30 + `builder_nightly` 02:30, never overlapping (`PlatformScheduler._builder_busy`: a start while a run is going is skipped); a locked run pauses `BETWEEN_BATCHES_S` (5 s) outside the data layer's lock between two batches so a waiting data-layer / forward job (18:40, 23:05, 23:45, 05:30, 07:05) takes it first; `BUILDER_NIGHT_BATCHES` caps each run; **builder/v29** (`builder_rule_v29.json`, pinned in `builder.RULE_SHA256_V29`; v1-v28 stay valid): SCHEDULE ONLY (owner's request, 16 Dec 2026: skip a failed batch and continue testing) - grammar bg27 byte for byte, every other section builder/v28's word for word except the stop condition: a batch recorded `failed` (closed for good, counted in N, never re-drawn) no longer ends the run; `nightly_job` lists it in `night["failed"]`, counts it toward `BUILDER_NIGHT_BATCHES` and freezes the next batch; `MAX_NIGHT_FAILS` (3) failed batches in a row stop the run; **builder/v30** (`builder_rule_v30.json`, pinned in `builder.RULE_SHA256_V30`; v1-v29 stay valid): SCHEDULE ONLY (owner's request, 19 Dec 2026: the market is closed for two days, use them for testing) - grammar bg27 byte for byte, every other section builder/v29's word for word except the window: a day that is NOT a trading day (`ist_clock.is_trading_day` false: weekend, exchange holiday) has no window, batches start at any hour (`night_window_open`, `builder._trading_day`), the scheduler adds an hourly start at :10 on such a day (job `builder_holiday` -> `_builder_holiday`, nothing on a trading day or while a run is going) and a restart on such a day resumes the run (`builder_resume_due`); trading days keep 17:30 - 06:45 and the 09:00 - 15:45 market-hours guard; an evaluation ends by the next TRADING day's 08:30 IST (`eval_end`); **builder/v31** (`builder_rule_v31.json`, pinned in `builder.RULE_SHA256_V31`; v1-v30 stay valid): grammar bg28 = bg27 byte for byte (every bg27 key unchanged, never re-drawn) + PARTICIPANT positioning, deliveries with OI and institutional deal streaks (decided in the evening of t from end-of-day data dated <= t, entered at the next open; round parameters, two values each); every other section builder/v30's word for word (schedule included; `grammar_note_v31`): the new participant fields come from `stratlab/part_extra.py` (`PART_X_KEYS`: FII / Pro index futures, stock futures and index options long / short; the same participant_oi.csv.gz files and eras as `datagen_features.build_participant`, which stays pinned byte for byte; a missing file / column = NaN = no signal), read by `builder_engine.part_extra` once per data state (disk cache `part_x_*`), frozen in the bundle as `f_px_<key>` (a bundle frozen before bg28 loads with every field NaN, never a live read); `BLOCKS_BG28_IDX` `fii_long_share` (FII index-futures L / (L + S) entering the top / bottom 10 / 20 % of its previous 250 sessions, with / against), `fii_opt_bias` (FII index-options net bullish position (call long - call short) - (put long - put short), 1-day change >= 1.0 / 1.5 sd of the previous 250, with), `fii_stk_fut` (FII stock-futures net, same z rule, with), `pro_flow` (Pro index-futures net, with / against) for the options agent (NIFTY / BANKNIFTY, long ATM / debit spread / long OTM / credit spread / short OTM, weekly / monthly, every exit; `BG28_DIRECTIONAL`), the futures agent (NIFTY / BANKNIFTY futures, every futures exit) and the banknifty agent (BANKNIFTY futures + options on the same market-wide signal, `_grammar_bn_bg28`); `BLOCKS_BG28` `deliv_oi_up` / `_down` (delivery % >= its 20-day mean + 10 / 15 points, stock-futures OI up >= 10 %, a >= 2 % up / down day; frozen `dp` / `doi`; `ca_clean`) and `inst_accum` / `inst_distrib` (institutions net-bought / net-sold in bulk / block deals on >= 2 / 3 of the last 5 sessions with a 5-session net >= Rs 20 crore / <= -Rs 20 crore; frozen `deals["inst"]`) for swing, futures (both sides) and intraday next morning; scalping nothing; `builder_engine.r_fii_long_share` / `r_fii_opt_bias` / `r_fii_stk_fut` / `r_pro_flow` / `r_deliv_oi` / `r_inst_streak`; a bg28 block's sentence is a `bg28` key for every agent incl. banknifty (`Candidate.version`); 6 agents, batches of 480; every bg28 sentence is live-supported (`supported()`: forward-plan index futures / swing / next morning, options `live_step`); the synthetic server data (`make_synthetic_tree`) writes the stock-futures / index-option columns from their own generator (earlier columns and draws unchanged); tests `test_bg28_*`, `test_rule_v31_*`; 14,496 new keys, 254,188 sentences; **builder/v32** (`builder_rule_v32.json`, pinned in `builder.RULE_SHA256_V32`; v1-v31 stay valid): grammar bg29 = bg28 byte for byte (every bg28 key unchanged, never re-drawn) + price-pattern, volatility-regime, relative-strength, monthly-expiry and opening-variation rules on data every bundle already holds (no new frozen input; every other section builder/v31's word for word, `grammar_note_v32`): `BLOCKS_BG29` daily stock blocks (`pullback3` / `rally3` a 3-session fall / rise of 4 / 6 % inside close > SMA50 > SMA200 / the mirror, `nr_break_up` / `_down` NR4 / NR7 then a close beyond yesterday's high / low, `gap_unfilled_up` / `_down` a 2 / 4 % gap still open after two sessions, `rs_rank_up` / `_down` the 20 / 60-session return minus NIFTY 50's entering the top / bottom 5 / 10 % of the members (>= `builder_engine.XS_MIN` 20 ranked names), `brk_vix_up` / `_down` a 20 / 50-close breakout with India VIX calm and falling / a breakdown with VIX elevated and rising; all `ca_clean`) for swing, futures (both sides) and intraday next morning; `BLOCKS_BG29_IDX` (`idx_pullback3` / `idx_rally3`, `idx_brk_vix_*`, `idx_post_expiry` the nominal monthly expiry day after a 5-session move of 1 / 2 %, cont / fade, `vix_peak` VIX in its top 10 / 20 % yesterday falling 5 / 8 % today) for options (`BG28_DIRECTIONAL`) and NIFTY / BANKNIFTY futures, `BLOCKS_BG29_BN` (the price / expiry ones on BANK NIFTY's own closes) for the banknifty agent; `BLOCKS_BG29_MIN` for intraday + scalping from each block's ready time with every agent exit + the trailing / ATR-trailing exits (`gap_trend` gap with / against the 5 / 10-session trend that the first five minutes confirm, from 09:20; `orb_rs` 09:15-09:29 range break beating / lagging NIFTY 50 by 0.3 / 0.6 %, `open_idx` 09:15-09:44 move of 1 / 1.5 % aligned with / divergent from NIFTY 50, `open_dip_trend` an opening gap against a 5 / 10 % 10-session trend reclaimed by 09:44, all from 09:45; `orb_narrow` a 09:15-09:44 range <= 0.5 / 0.75 x its 20-session mean broken by 10:59, from 11:00; `rs_open_lead` 5-session relative strength of 3 / 5 % confirmed 09:15-09:29, from 09:30; `lasthour_gap` yesterday's last hour carried by today's gap, from 09:20; cont / fade); `BLOCKS_BG29_IDXMIN` (`idx_gap_trend`, `idx_orb_narrow`, `idx_lasthour_gap`, `idx_open_dip_trend` on the index's own minute bars) for NIFTY / BANKNIFTY futures and the banknifty agent; and the trailing / ATR-trailing exits for every intraday / scalping sentence of the bg7-bg20 minute blocks (`BG29_TRAIL_BLOCKS`; such a sentence is a `bg29` key, `Candidate.version`); `builder_engine.r_pullback3` / `r_nr_break` / `r_gap_unfilled` / `r_rs_rank` / `r_brk_vix` / `r_idx_pullback3` / `r_idx_brk_vix` / `r_idx_post_expiry` / `r_vix_peak` / `r_gap_trend` / `r_orb_rs` / `r_open_idx` / `r_orb_narrow` / `r_rs_open_lead` / `r_lasthour_gap` / `r_open_dip_trend` (+ `r_bn_idx_*`, `r_idx_min_*`); every bg29 sentence is live-supported (`supported()`; no agent change); tests `test_bg29_*`, `test_rule_v32_*`; 44,048 new keys, 298,236 sentences; **builder/v33** (`builder_rule_v33.json`, pinned in `builder.RULE_SHA256_V33`; v1-v32 stay valid): grammar bg30 = bg29 byte for byte (every bg29 key unchanged, never re-drawn) + the classic indicators still missing, on daily OHLCV / index closes every bundle already holds (no new frozen input; every other section builder/v32's word for word, `grammar_note_v33`): `BLOCKS_BG30` daily stock blocks (`aroon_up` / `_down` Aroon(14 / 25) cross with the leading line >= 70 / 90, `trix_up` / `_down` TRIX(9 / 15) vs its 9-session signal, zero any / trend, `vortex_up` / `_down` Vortex(14 / 21) VI+ / VI- cross, trend any / SMA50, `hull_up` / `_down` HMA(20 / 50) turning with the close beyond it, trend any / SMA200, `cmf_up` / `_down` Chaikin Money Flow(20) crossing +-0.05 / 0.1, trend any / SMA50, `force_up` / `_down` Elder: EMA(22 / 50) rising / falling and the 2 / 13-session EMA of the force index crossing back over zero; all `ca_clean`) for swing, futures (both sides) and intraday next morning; `BLOCKS_BG30_IDX` (`idx_trix_*`, `idx_hull_*`, `idx_roc_*` the 10 / 20-session rate of change crossing zero, trend any / SMA200) on NIFTY 50 for options (`BG28_DIRECTIONAL`) and NIFTY / BANKNIFTY futures, `BLOCKS_BG30_BN` on BANK NIFTY's own closes for the banknifty agent; scalping nothing; `builder_engine.r_aroon` / `r_trix` / `r_vortex` / `r_hull` / `r_cmf` / `r_force` / `r_idx_trix` / `r_idx_hull` / `r_idx_roc` (+ `r_bn_idx_*`); every bg30 sentence is live-supported (`supported()`; no agent change); tests `test_bg30_*`, `test_rule_v33_*`; 46,656 new keys, 344,892 sentences; **builder/v34** (`builder_rule_v34.json`, pinned in `builder.RULE_SHA256_V34`; v1-v33 stay valid; the CURRENT rule; 24 Dec 2026, the night bg30's last sentence was drawn): grammar bg31 = bg30 byte for byte (every bg30 key unchanged, never re-drawn) + more classic oscillators and bar patterns on daily OHLCV / index closes every bundle already holds (no new frozen input; every other section builder/v33's word for word, `grammar_note_v34`): `BLOCKS_BG31` daily stock blocks (`stochrsi_up` / `_down` Stochastic RSI(14, 14, 3) %K back over 20 / 30 or under 80 / 70, trend any / SMA200, `awesome_up` / `_down` Awesome Oscillator zero cross / saucer, trend any / SMA50, `tsi_up` / `_down` True Strength Index(25, 13) vs its 7 / 13-session signal, zero any / trend, `uo_up` / `_down` Ultimate Oscillator(7, 14, 28) back over 30 / 35 or under 70 / 65, trend any / SMA200, `kama_up` / `_down` close crossing KAMA(10 / 20, 2, 30), trend any / SMA200, `keyrev_up` / `_down` key-reversal day at a 5 / 10-session low / high closing beyond yesterday's close / high (low), `climax_up` / `_down` volume above each of the previous 50 / 100 sessions' on a down / up day closing >= 0.5 / 0.67 of the range off the extreme, `wide_range_up` / `_down` a range wider than the previous 7 / 20 sessions' closing in its top / bottom quarter beyond yesterday's high / low, trend any / SMA50; all `ca_clean`, trend windows inside the look-back) for swing, futures (both sides) and intraday next morning; `BLOCKS_BG31_IDX` (`idx_stochrsi_*`, `idx_tsi_*`, `idx_kama_*`) on NIFTY 50 for options (`BG28_DIRECTIONAL`) and NIFTY / BANKNIFTY futures, `BLOCKS_BG31_BN` on BANK NIFTY's own closes for the banknifty agent; scalping nothing; `builder_engine.r_stochrsi` / `r_awesome` / `r_tsi` / `r_uo` / `r_kama` / `r_keyrev` / `r_climax` / `r_wide_range` / `r_idx_stochrsi` / `r_idx_tsi` / `r_idx_kama` (+ `r_bn_idx_*`); every bg31 sentence is live-supported (`supported()`; no agent change); tests `test_bg31_*`, `test_rule_v34_*`; 55,488 new keys, 400,380 sentences; **LEADERBOARD** (display only, 11 Dec 2026: `GET /api/v2/builder` `leaderboard`, `builder.leaderboard` / `capital_per_position`): promoted + watchlist strategies ranked by reference (VALIDATION + FINAL) mean daily net / the capital ONE position ties up (MIS 20 % margin of the notional, CNC the notional, stock futures 20 % margin, index futures Rs 2.5 lakh estimate, options `OPTION_SIZES`: premium / max loss incl. credit spreads / naked margin incl. short_otm), with forward net / day on the same capital; overlapping positions need one slot each; never changes a rule, gate, N, promotion or trade; **WATCHLIST** (paper-only tier, 10 Dec 2026, not a rule change: no rule file, gate, N or grammar changed): a candidate whose row is `final_confirmed` (VALIDATION + its one FINAL look passed) with every proof gate passed EXCEPT the DSR and proof DSR >= `builder.WATCH_DSR_MIN` (0.80, same N) becomes a `watchlist` record at ingest (`Builder.watch`, `watch_qualifies`; `watch_scanned` per batch; batches evaluated earlier are back-filled once from their stored result by `reconcile_watchlist`), registered with its OWN forward family `<root>/forward_watch` (`builder.WATCH_DIR`, same `builder_forward` rule and statistics, separate Bonferroni family, `watch_registered` / `watch_register_failed`), run by the same 07:05 job after the promoted family (`builder_forward.run_pending` -> `out["watchlist"]`; a watch failure never affects the promoted family); traded only by the opt-in WATCHLIST TIER of `bld_promoted` (`VALIDATED_BUILDER_WATCHLIST_ENABLED`, default false; below), never in the generated catalogue; `GET /api/v2/builder` `watchlist`; DSR >= 0.95 stays the only promotion |
| `builder_data.py` (+ `builder_minute.py`) | strategy-builder DATA layer, PAPER research only, `BUILDER_DATA_ENABLED` default false: NSE end-of-day archives 2012 → in `stratlab/nsedata.py`'s layout (`<volume>/builder_data/nse`; delivery, F&O parts, participant OI / volume, ban, FII stats, index closes) + flowdata / events layouts (deals, corporate actions, index membership, results, board meetings), Kite 1-minute bars 2016 → for the forward lab's universe (a sibling `forward_lab_store.Store`) plus, with `BUILDER_MINUTE_UNIVERSE=nifty200` (default; `builder_universe.py`), the added NIFTY 200 names (current list + historical NIFTY 100 members since 2016 still on Kite; `<root>/minute/universe.json`; the forward lab's own store keeps its 97), hard cap `BUILDER_DATA_MAX_MB` (2,600; worst-case volume 500 + 1,024 + 400 + 2,600 = 4,524 MB), per-run budgets, market-hours / PEAD-window guards, NSE refusal fail-safe; `nse_view` (last 400 sessions) is what the forward lab's engine reads (`builder_data.engine_env()` → `STRATLAB_NSE_DIR`); `GET /api/v2/builder/data` |

| `open_scalp_job.py` (+ `stratlab/open_scalp.py`) | one-off RESEARCH study on the server's minute store, no orders, `OPEN_SCALP_STUDY_ENABLED` default false: 18 pre-registered opening-minutes scalping rules (entries 09:15 / 09:16 / 09:20, 1-15 minute exits); own process (nice 10, 3 GB limit), 4 minutes after a start and at 16:20 IST, never in market hours or during a builder run; result `<volume>/research/open_scalp_v1.json` (exists = no-op) and `[open_scalp]` log lines; tests `test_open_scalp.py` |
| `stratlab/regular_batch10.py` (same job, `open_scalp_job.run(study="batch10")`) | one-off RESEARCH study, no orders, `REGULAR_BATCH10_STUDY_ENABLED` default false: 18 pre-registered whole-day rules on the same 1-minute store (gap fade 3-8 % with exits 10:00-14:00 and stops in bar order, 8-15 % band, midday 12:00 and last-hour 14:15 reversals / follows / VWAP fades); 1 minute after a start (before a resumed builder run) and at 16:30 IST, never in market hours or during a builder run; result `<volume>/research/regular_batch10_v1.json`, `[batch10]` log lines; tests `test_regular_batch10.py` |
| `stock_quote_recorder.py` | bid / ask recorder of ten stocks' options (nearest expiry, 3 strikes, one-lot fill prices), every 5 minutes 09:20-15:15 at second 40; `STOCK_QUOTE_RECORDER_ENABLED` default false; two Kite quote requests a run, no orders; `<volume>/stock_quotes/<yyyymmdd>.csv`, 200 MB cap; 15:32 `[stock-quotes]` log line = cost of one fill in % (why: `stratlab/REGULAR_STOCKOPT.md`); tests `test_stock_quote_recorder.py` |
| `index_quote_recorder.py` | bid / ask recorder of NIFTY options (nearest expiry, the 33 strikes nearest the index, CE + PE: best bid / ask, fill price of 1 lot and of 10 lots through the visible depth), every minute 09:15-15:29 at second 50; `INDEX_QUOTE_RECORDER_ENABLED` default false (jobs exist only when it is on at start-up); one Kite quote request a run (two on the first of a day), 5 runs skipped after a failed one, no orders; `<volume>/index_quotes/<yyyymmdd>.csv` (about 2.7 MB), summed into `digest.json` and gzipped by the 15:33 job, 100 MB cap; `[index-quotes]` log line = cost of one fill in % of the option price by day type / time / price band next to the 1 % (min Rs 0.05) the option studies ASSUMED (`regular_opt_engine.haircut`, never measured); planned use fixed in the module text (30 sessions incl. 6 expiry days, then ONE re-test of the already tested option rules on the measured cost, each a new trial in N, only when the owner asks); tests `test_index_quote_recorder.py` |
| `preopen_recorder.py` | expected opening prices and what real orders before the opening would have made of the opening-price trades (29 Dec 2026, owner's request); `PREOPEN_RECORDER_ENABLED` default false (jobs exist only when it is on at start-up), no orders. Every 30 s 09:00:20-09:13:50 (job `preopen`) one Kite quote request for the gap strategies' shares (about 225) + NIFTY 50 -> `<volume>/preopen/<yyyymmdd>.csv`; a quote whose own time stamp is not from today counts as no price; `[preopen] recorded: ..` log line after the last run. 15:34 (job `preopen_summary`): for `auc_fade`, `gap_close`, `gap_half` the paper trades at the official opening price against a LIMIT order at the rule's smallest gap, picked on the last expected prices before 09:07:55 by the agent's own planner, guards and present size, both with the agent's present exit (`regular_batch24.walk`) and all costs -> `<yyyymmdd>.json`, `[preopen]` log lines, `GET /validated` key `preopen`. Why: the opening session takes orders only until a random moment between 09:08 and 09:10 since 7 Sep 2026 (from 09:05 on limit orders only) and the opening price is known after that. The planned use (30 counted sessions, 60 paper trades; 80 % of the trades, 70 % of the profit, at most 10 % of the auction's quantity) is fixed in the module text and switches nothing on; tests `test_preopen_recorder.py` (the picks equal each agent's own 09:15:05 plan, the exits the study's) |

### Rules that keep paper comparable with the lab
- The agents' parity tests (`test_pipeline.py`, `test_validated_pead.py`) are the proof that a live decision equals
  the lab decision; they must pass unchanged after any change to an agent, the base or the data layer.
- Paper fills: `PAPER_SLIPPAGE_BPS` (code default 0, production 5) makes every trading fill worse than its ideal
  price (BUY higher, SELL lower); settlements, reconciliations and corporate actions stay exact; the order keeps
  `ideal_price`. Readiness = the agent's own bar AND `ValidatedAgent.powered_gate` (n >= 100, 26 strangle cycles;
  one-sided t >= 2.33; gross >= 2 x cost).
- New overlays must default to "no change": trading states ACTIVE, approvals off, allocator scale exactly 1.0, drift
  Telegram off. An overlay may block entries; it must never block an exit the rule schedules.
- No share trade is ever booked at an auction book's price (29 Dec 2026): in a call auction orders only collect, the book is crossed and its
  lowest offer sits at the price limit about 3 % under the market. From 3 Aug to 4 Dec 2026 (normal trading in F&O shares until 15:15, closing
  auction until 15:35) `attn_on`'s 15:21 purchases were booked at that offer, 2.4 to 4.2 % under the official close, and the next morning's sale
  booked the difference as profit. `validated_base.order_touch` (used by `paper_marketable` and by `attn_on`'s sizing): a share's touch from a
  crossed book, or more than 1 % better than the last price, is replaced by the last price; a worse touch stays; options are untouched. The old
  rows: `ledger_errata.py`; the daily guard against the next such fault: `price_check.py`. Every ledger row says when its trade was `opened`.
- Opening-price entries are optimistic and measured (28 Dec 2026): `auc_fade`, `gap_close`, `gap_half` and
  `bld_promoted`'s 09:15 gap / swing entries are booked AT the opening price (fill kind AUCTION) although the decision
  is made seconds after that price printed. Each such entry records what a real order of that moment would pay, from
  the quote it already holds (`validated_base.touch_of`: the ask for a buy, the bid for a sell; position meta
  `touch_px` / `touch_cost_bps` / `ltp_px`); its ledger row carries `touch_px`, `touch_cost_bps`, `touch_cost_rs`
  (net at the touch = net - touch_cost_rs, costs not re-computed); the entry's log line and the `[scoreboard]` lines
  show it. A measurement only: no pick, size or fill reads it. Why it matters: `stratlab/REGULAR_BATCH5.md` ("Does the
  profit need the opening price?") - GF3_8's whole profit sits in the 23 % of trades that opened at the day's best
  price. Every close also logs `[agent] closed SYMBOL SIDE xQTY: entry .. exit .. net ..` (`ValidatedAgent._close`).
  Since 29 Dec 2026 `bld_promoted`'s all-day minute entries are measured the same way (one extra quote request for the
  picked stocks): they are booked at the entry bar's open (`BAR_OPEN`) but decided one to two minutes later.
- Ex-dividend mornings are no gap (29 Dec 2026): on its ex-date a share opens lower by the dividend (or the value of a
  rights issue) without any news, and every rule that compares today's price with yesterday's close reads that as a gap:
  GAIL, 22 Dec 2026, opened 2.95 % lower, 0.28 % without its Rs 5 dividend, and auc_fade bought Rs 50 lakh of it.
  `VALIDATED_EX_DATE_GUARD` (default false = unchanged) refuses an entry that the agent's OWN rule would not make from
  the close without the payout, skip reason `ex_date`: `validated_base.payout_only` in `auc_fade` (and its 15:40
  audit), `gap_close`, `gap_half`; `builder_promoted.payout_picks` for the 09:15 gap rules and a second
  `BL.minute_signal` for the all-day minute rules. A real gap on an ex-date still trades; the guard never adds a pick and
  touches no price, size or exit. Amounts: `event_calendar.entitlement` = the exchange's corporate-action feed read by
  `builder_data.lab_ca_parser` (a payout without a stated amount refuses the gap, and so does a buyback's record date:
  VAML, 29 Dec 2026, a tender offer at Rs 425 against a price of Rs 348); the 08:55 refresh logs `[events]
  ex-dividend / ex-rights today: ..`. The lab's gap studies kept such days in (`stratlab/regular_batch5.py`: it biases
  long fades DOWN), so the tested numbers do not come from them. Not covered: a position HELD over an ex-date is not
  credited with the dividend (`attn_on`, `pead_h60`, builder swing: their results are slightly understated).
- No path may place a real-money order for these strategies: they refuse LIVE (`live_mode_refused`), the paper helpers
  raise in LIVE, `kite_client.paper_fill_at` raises in LIVE. Never weaken these guards. ONE exception, stated in the open
  (30 Dec 2026, by the owner's explicit request): the separate module `live_pilot.py` (next section). It does not touch
  the three guards (`test_live_pilot.py` pins that they still raise), no agent, the base or the data layer imports it
  (pinned too), and it is off by default. Any other real-order path, a second strategy in `live_pilot.SUPPORTED`, a
  larger `MAX_LOTS` or a looser guard there is a new decision of the owner's, never a side effect of other work.

#### Real-money pilot (`live_pilot.py`): the ONLY code that sends a real order

- Why it exists: the owner's request of 30 Dec 2026 ("From Jan 1 st onwards I need complete app to live live money trading go
  ahead and complete everything don't tell me Wait june do it now"), made after they were told that no strategy is proven and
  that 0 of 27 pass the readiness gate. It is a pilot at the smallest size, not a switch of the app to LIVE: the app's mode
  stays PAPER and every agent keeps trading the paper account as before. OFF by default (`LIVE_PILOT_ENABLED=false`). Merging,
  deploying, every setting that switches it on, each connection test and the first real trade each need the owner's explicit yes.
- What it does: for an agent in `LIVE_PILOT_STRATEGIES` AND in `live_pilot.SUPPORTED` (today `opt_wcfri` only: the Friday NIFTY
  iron condor, held to expiry, settled in cash, worst loss known before the first order) the scheduler calls `mirror_entry` right
  after the agent's own paper entry (`platform_scheduler._live_pilot_entry`, only when that entry opened a structure): the same
  four contracts, `LIVE_PILOT_LOTS` lots (ceiling `MAX_LOTS` 2, fixed in the file), real LIMIT orders at the real book. A
  structure whose loss has no limit is refused whatever the settings say. Only `api_v2.py` and `platform_scheduler.py` import it.
- Conditions of an entry (`checks`; `GET /api/v2/live-pilot` shows each): master switch, app in PAPER mode, agent supported and
  listed, `LIVE_PILOT_UNTIL` not passed (empty = never), lots >= 1, `KITE_STATIC_IP` set, a relay address that is a whole
  address or none (`relay_address`), a trading day, within 150 s of the agent's entry time, the only program running the pilot
  on these records (`only_program`: a lock file beside the state file; a second copy of the app reads and sends nothing and
  tells the owner), state file readable and writable (`state_writable`), first try today, no real structure open, nothing
  unfinished, room for 16 of the day's 20 real orders, kill switch clear (one that cannot be read counts as set), day and total
  loss stops. A limit that is not a finite positive number allows nothing.
- The order of an entry, and what can never happen (each with tests; a made-up broker plays every way an order can end and checks
  after EVERY fill that no sold option is without its bought one; 400 random stories in the suite): (1) every leg a fresh
  two-sided quote with a normal spread (ask - bid <= max(Rs 0.50, 5 % of the mid); the pilot's quote requests are 1.1 s apart
  and a failed one is asked again) and nothing held in the four contracts, else no order; (2) the credit must exceed the
  estimated charges; the worst loss at the limit prices of ANY part the pilot can be left holding (`worst_partial`: an entry
  can stop anywhere; about Rs 26,000 a lot in the tests' example against Rs 24,900 for the whole condor) <=
  `LIVE_PILOT_MAX_LOSS` and <= `loss_room` (`LIVE_PILOT_TOTAL_LOSS_STOP` + the real result so far as the stops count it - the
  worst loss of everything not ended); the broker's own basket margin PLUS the exchange's extra 2 % on the expiry day for the
  options sold (`expiry_margin`) <= 90 % of the free balance (`margin_short`; no figure = no order); (3) the try is on file
  before the first order (one try a day, a restart included); (4) the bought options first, then the sold ones; LIMIT orders a
  little past the touch, never a market order, followed for 20 s, then cancelled; BEFORE EVERY ORDER of an entry and of a way
  out a look at the broker's positions in all four contracts, which must equal the app's records (never one look for several
  orders); the positions must show each fill within about 4 s, a slower broker = the entry is given up and undone; (5) a leg
  that did not fill completely ends the entry: every sold option is bought back FIRST - never for more than it can lose behind
  its bought one (`_buy_back_cap`; above that it stays, covered, to its expiry) - and the bought ones are sold only when the
  app's records AND the broker's positions show none sold; (6) an order whose fate is unknown (the request's answer never came;
  HTTP 429, 504 and timeouts count as unknown, only a refused connection or the relay's own refusal as "not placed") is never
  sent again: it is looked for by its tag, and what it traded is found in the positions and the day's trade list; (7) ORDERS
  ONLY ON THE ENTRY DAY UNTIL 15:29 (`ORDER_UNTIL`): whatever is unfinished then is handed over to the owner for good
  (`hands_off`, message "NEEDS YOU"); the pilot never sends an order for that structure again and never trades a complete
  condor at all, so after the entry day none of its orders can cross a hand trade; (8) at most `MAX_ORDERS_DAY` 20 real orders
  a day.
- The loss limit (`LIVE_PILOT_STOP`, default false; 30 Dec 2026): the one case in which the pilot trades a complete condor,
  and on a later day. A real structure opened while its paper structure had a limit carries it (`stop_x`); one opened
  without is never closed by the pilot, whatever is switched on later. `tick` (every minute at :30, the paper job runs at
  :45): the paper structure is `stopping` / `stopped` -> the owner is told ("LOSS LIMIT REACHED"), then the same way out as a
  given-up entry (`_flatten`: a look at the broker before every order, the options sold bought back first and never above
  `_buy_back_cap`, then the bought ones sold), status `stopped`, row kind `stopped`. Nothing is started for a structure
  the owner changed by hand (`_taken_over`), one whose positions differ, or one handed over; a paper structure that cannot
  be read stops nothing and is said once a day. What is not finished by 15:29 of the day the stop began (`_work_day`) is
  handed over for good, covered. Review of 30 Dec 2026 (three faults, each with a test): (1) a stop never loses more than
  the worst loss on file - `_buy_back_cap` keeps back what the REST can still lose, so of the two options sold the cheap
  one is bought back first and the dear one only when no other is left sold; when the cheap one cannot be bought the condor
  stays whole (before: the dear one bought back, then the market through the other side = both losses, Rs 34,900 against a
  worst loss of Rs 25,800 in the test); (2) a stop starts only while `LIVE_PILOT_ENABLED` and `LIVE_PILOT_STOP` are on
  (else the owner is told once a day that the real one is NOT closed); (3) `unwinding` is on file before the owner is told,
  so a restart goes on with the stop. Also: no stop starts while a difference with the broker is unresolved; a missing
  paper structure is said after 5 minutes in a row (a restart restores the paper book first). Known and accepted: a stop
  day on which nothing could be sent (kill switch, broker out of reach) ends in the hand-over, the limit is then gone for
  that structure. The trigger is the PAPER structure's (27 paper lots at paper fills, `loss_limit_trigger`),
  not a measure of the real fills: the real loss at the stop differs from the paper one by the fills. With it on the
  owner's rule below holds for as long as the structure is open: a stop can start in any market minute.
  Tests: "the loss limit" block at the end of `test_live_pilot.py`.
- THE OWNER'S RULE (the pilot's one known limit; `test_an_order_already_at_the_exchange_cannot_be_taken_back`): on the entry day
  from 15:00 until the pilot's last message about that entry the owner must not trade the four contracts by hand - an order
  already at the exchange cannot be taken back, and a hand trade in the same contract while it rests can leave an option sold
  without its cover (said at once, nothing more is sent). After that the owner can close the position, or a leg, whenever they
  like; the trades are found and counted. Do not weaken this to "the pilot is safe against hand trades".
- Afterwards: job `live_pilot_minute` (every minute 09:00-15:59 at second 30 on a trading day; nothing without a state file or a
  test due) = `tick` (reads the orders that have not ended, also after the close; finishes an unfinished way out on the entry
  day; hands over at 15:29), `reconcile` (every 5 minutes until 16:00, every minute while something is unclear; reports, never
  trades), `watch` (once a day the broker's contract list - a moved expiry is taken over, contracts that left the list are said
  - and before the expiry the free balance) and `settle_due` (from 15:45 on the expiry day; a day that is not a session expires
  on the last session before it). The 15:00 structure is never managed in between: the tested rule holds it to expiry without
  a stop, and so does the pilot.
- The comparison and the booking (second review, 30 Dec 2026; before it a hand trade could be booked as a made-up profit):
  EVERY comparison reads the broker's trade list of the day; a trade in the structure's contracts that is not one of the app's
  own orders is put on file (`outside`, merged by trade number, else by order / price / quantity), said to the owner and counted
  in the result - also a sale and its buy-back between two looks. A difference counts only when a second look >= 45 s later
  finds it again; it is said once a day; a sold option the broker shows without its bought one is said at once and every day.
  A structure of which nothing is left at two looks 300 s apart, with trades that account for it, is `closed_outside`. A result
  is booked as KNOWN only when the positions were seen to equal the records after the last order and no difference was ever
  seen that trades of an already ended session may be behind (`mismatch_day`) and - at the expiry - a comparison that read
  the trade list was made after the close of its last session (`close_seen`; `settle_due` makes that comparison itself before
  it books); otherwise `unknown: true`, net 0, counted as the worst loss for the stops (`stop_as`). Third review (30 Dec 2026):
  a look that could not read the trade list does not count as watching; trades of the entry day made in the four contracts
  BEFORE the entry are read first (`trades_before`) and are not the structure's, and without the trade list no entry starts
  (`trades_unknown`); a way out that ends reads the day's trades before it books; trades under another product (MIS) are the
  owner's own and are not counted. Always an ESTIMATE at the paper book's settlement level: the broker's contract note is
  the truth. In every scenario of the suite where the owner trades by hand the booked gross equals the account's cash.
  Known limit: when the app does not run to the end of a session (the comparison goes on until 16:00), a hand sale and its
  buy-back in one contract between its last look and that close cannot be seen; the stretch is put on file (`unwatched`, also
  in the booked row). A hand trade that changes the positions in such a stretch makes the result unknown.
- Stopping it: `LIVE_PILOT_ENABLED=false` = no new entry and no connection test (a way out under way is still finished); the
  kill switch (state KILLED) = no real order of any kind; after 15:29 of the entry day the pilot sends nothing for that
  structure anyway; the owner can always close a position in the broker's own app (see the owner's rule).
- The owner is told (`alerts.send_now`: Telegram when set up; always the log and the state file's events): an entry that opened,
  was given up or stopped; a structure that needs attention (once a day per kind of reason) and the hand-over; a day an entry
  was due and did not happen, with the reason (`no_paper_entry` when the paper agent opened nothing); a difference with the
  broker; trades made outside the app; a free balance that does not cover the expiry day; an expiry that moved; every booked
  result; every connection test; another copy of the app; records that cannot be read.
- The fixed address: the broker takes orders from a program only from the address registered with it (`KITE_STATIC_IP`).
  `LIVE_PILOT_PROXY` (optional; a secret, set on the server only): orders and cancels leave through this relay, everything
  that only reads goes direct. The fixed address and the relay's address and password never appear in the log, the state
  file or the status page (`_scrub`, tested).
- Connection tests (`LIVE_PILOT_TEST=YYYY-MM-DD:cancel,YYYY-MM-DD:fill`; each once, 09:40-15:00, with the master switch on;
  `LIVE_PILOT_STRATEGIES` can stay empty): ONE share of the first of ITC / NTPC / POWERGRID / SBIN / TATASTEEL under Rs 1,000
  with a normal book. `cancel`: a buy 5 % under the market is placed, found again by its tag and cancelled, and the margin
  figures are read. `fill`: one share is bought and sold again at once (MIS); the broker's positions must show it and then
  nothing, and how long they took is on file (`positions_after_s`: an entry needs them within about 4 s). They prove the fixed address, the order path and the readers before a strategy uses them; they do not prove NFO.
- State: `<dir of PERFORMANCE_FILE>/live_pilot.json` (`LIVE_PILOT_FILE`), written before and after every order. Real results
  live there and in `GET /api/v2/live-pilot`, never in the paper ledger or the scoreboard - and never in a pushed file (the
  repository is public).
- What it does not promise: the worst loss is the loss at expiry at the limit prices; charges (about Rs 100 for a structure
  held to expiry, up to about Rs 215 in a week that ends in the full loss) and the cost of a way out in a fast market come on
  top. With the default total limit of Rs 50,000 one full loss of one lot leaves no room for a further entry until the owner
  raises it. A day loss stop cannot cut the loss of a structure held to expiry: it only stops new entries. The spread guard
  rests on two days of the option recorder's log (28 / 29 Dec 2026). Not built: any strategy but `opt_wcfri`, a stop measured on the real fills, more
  than 2 lots.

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
  add each year's Muhurat date. `NSE_HOLIDAYS` has 2026 and 2027 (the exchange's circulars NSE/CMTR/78111 and
  NSE/FAOP/78112 of 22 Dec 2026): add the next year, and the year to `_HOLIDAY_YEARS`, when its circular appears in
  December. The parity tests also run on the live calendar (2026): decisions identical; the lab's
  bars lack sessions on 2026-03-12, 05-12 and 09-11, which ist_clock trades (one strangle expiry and three attention
  exits differ by a day there).
- Live-only guards (not in the tested rule, listed in each `LAB_EXPECTATION["live_only_guards"]`): the
  corporate-action exclusion beyond the lab's `CA_GAPS` and the stale-store refusal.

#### auc_fade's trailing stop (`VALIDATED_AUCTION_TRAIL_PCT`, `agents/validated_auction.py`)

- Added 29 Dec 2026 (owner: "implement trailing stop automated to grab profit"): RUN_2 of `stratlab/regular_batch24.py`
  (`stratlab/REGULAR_BATCH24.md`: 72 trailing exits on 23 strategies, this is the only one that passed; 1,200 sessions 2022-26,
  2,626 trades at Rs 50 lakh: +Rs 188 L -> +Rs 326 L, better in every year; wins 40 % of the trades instead of 54 %; every entry
  0.3 % worse than the open = a loss; DSR 0 -> NOT PROVEN). Default 0 = off = the 09:20 exit exactly as before. Only 2 on the 2PCT
  variant was tested: any other value is off (`AuctionFadeAgent.trail`; the status says "ignored"). No other strategy got one: its
  versions earned less or failed.
- On: at 09:20 a trade whose price is better than its stop stays open (`_keep`: the quote; later, after a restart, the study's test
  on the completed bars), every other one leaves as before. The stop = 2 % behind the best price since 09:15, never worse than the
  entry, and only moves in the trade's favour. `check_trail` (job `validated_auc_trail`, every minute at :10) walks the day's
  completed Kite 1-minute bars afresh with the study's own functions (`trail_walk`): a bar that reached the stop = out at the quote
  touch (an exit without a quote stays owed and is retried; without current bars the last price guards the last known stop). The
  rest leaves at 15:15:00 (`trail_exit`, job `validated_auc_trail_exit`, retried to 15:24:50). Both jobs exist whatever the
  setting says, so a trade kept before the setting was switched off is still watched to its exit.
- A kept position is `overnight=True` (MIS, same day; only so that the 15:15 square-off leaves it) with meta `trail`, `best_px`,
  `stop_px`, `px_0920`; its ledger row carries them and `trail_gain_rs` = what the later exit made more than the 09:20 exit.
- With it on the agent is another rule: `LAB_ID` AUC-FADE-2PCT-RUN_2, its own `VERSION`, fingerprint (`TRAIL_FINGERPRINT`, pinned in
  the tests), shadow and drift reference (`lab_drift.json`), so its loss-limit counter and statistics start afresh; `base_id` is the
  09:20 rule that `forward_test.py` keeps following, and `live_readiness` is never ready while it is on.
- `reconcile` counts the other agents' quantities in the same row (`_others`) since the same day: the paper account keeps one net
  row per stock and product, so another agent's opposite trade made a position look squared off.
- Tests `test_auction_trail.py`: whole made-up days played minute by minute exit where the study exits (same minute, same price).

#### Validated agents (lab protocol): SWING-ATTN-ON-3X (`agents/validated_attention.py`)

- Scheduled (`platform_scheduler` jobs `validated_*`, no tick loop), PAPER only. The rule function and constants are
  imported from `stratlab.attention`; `LAB_FINGERPRINT` (pinned in the tests) changes with them, which forces a
  `VERSION` bump.
- None of the legacy guards applies (trade gate, debate, MTF, allocator, risk_manager limits, order_guard, pruning,
  trailing stops, GTT): none was in the tested rule. SEBI pre-order checks do. Per-agent daily loss stop, drawdown
  kill and kill switch block entries only; open positions always exit by the rule.
- Carrier: a CNC delivery long (the app has no stock futures), booked since 22 Nov 2026 at CNC delivery costs
  (`COST_KIND = "equity_cnc"`, what is held); each row also carries the lab's futures cost `cost_lab_future`.
- Quote ↔ bar mapping: 15:21 quote volume = Σ minute volumes 09:15..15:20, LTP = 15:20 close, ask = 15:21 open (`order_touch`: the LTP
  when the book is an auction's), next
  session's official open = 09:15 bar open. Session history comes from `validated_data` (built by
  `summarize_sessions` with the lab's cleaning and 200-bar rule). `test_pipeline.py`'s lab-parity test replays every
  day of the 3-year data set through this code (774/774 lab trades matched).
- Overnight positions are listed in `base_agent.overnight_hold_qty()` and persisted in the paper book's
  `validated` block.

#### Validated agents (lab protocol): VRP-STRANGLE-016-WINGED (`agents/validated_strangle.py`, key `vrp_winged`)

- VIX brake (11 Dec 2026, `VALIDATED_VIX_BRAKE_ENABLED` default false, `VALIDATED_VIX_BRAKE_CHG5` 0.25; every
  strangle-family agent: winged, naked, ic2510, wcfri): a NEW structure is skipped (`vix_brake`) when India VIX rose
  more than 25 % over the 5 VIX sessions before the entry day (Kite day closes strictly before today, `vix_chg5`);
  missing history = the lab decision; exits never consulted (study variant B3, VIX study 11 Dec 2026).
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

#### Loss limit of the hold-to-expiry structures (`VALIDATED_VRP_STOP_CREDIT`, `VALIDATED_IC2510_STOP_CREDIT`, `VALIDATED_WCFRI_STOP_CREDIT`)

- Added 30 Dec 2026 (owner, on a day the three structures opened that morning stood Rs 3.8 lakh under water: "How to fix Stop
  loss like this type of trading" -> "Yes"): `stratlab/regular_batch27.py` / `REGULAR_BATCH27.md` (real 1-minute NIFTY option
  prices 2021-26, 12 trials, N 351,135): closing the whole structure once its loss is 1 / 2 / 3 times the credit received.
  No version is proven to EARN more (best t 1.7); as a guard it passed for `vrp_winged` (2) and `opt_wcfri` (3), missed the
  frozen rule by a point for `opt_ic2510` (1) and made `vrp_naked` worse, which therefore has none (`STOP_KEY = None`). More
  than half of the stopped trades would have recovered, and the worst stopped trade lost 3 to 7 credits: no limit works
  while the market is closed. Default 0 = off = held to expiry exactly as before; only 1, 2 or 3 switch it on (anything else
  is off, the status says "ignored").
- How: the limit in force at the entry is written into the structure (`stop_x`); a structure opened without one is never
  touched, and one opened with it keeps it when the setting changes. Job `validated_vrp_stops` (every market minute at :45;
  nothing unless such a structure is open) -> `check_stops`: the pure `loss_limit_trigger` (= `regular_batch9.walk`'s `stop`,
  parity test) on the legs' completed Kite 1-minute closes from the entry minute to 15:15 on the expiry day, every leg at
  its own paper fill (`candidate_multistrangle.leg_closes` on one minute axis, so a trigger missed while the app was down
  still counts; the live prices decide only while a leg has no bar of today). Reached: `stopping` is saved first, then the
  sold options are bought back at the touch and only then the bought ones sold (a sold option that cannot be bought back
  keeps its cover and is retried every minute); status `stopped`; the settlement finds nothing left.
- With it on the agent is another rule: `VERSION` = `BASE_VERSION` + "+stop<x>" (statistics and the drawdown counter start
  afresh; the money of the earlier version stays in the ledger total). A structure's legs are booked under the version it
  was OPENED under (`structures[gid]["version"]`, `_close`), whatever the setting says when they close. The structures are the agents' own (delta strikes
  from the model), the study's were its own 1 sd / fixed-width ones at real prices: the limit is the same rule on another
  structure, not a parity copy of the study's trades.
- `VALIDATED_CLOSE_STRUCTURES` (31 Dec 2026, default empty; comma-separated structure names, e.g. `VRN-20261230`): the owner wants
  these open PAPER structures of the strangle family closed now. The same job and way out as the loss limit, from 09:20 on, whatever
  the loss; `closing` is on file first, status `closed` (never `stopped`, so the real-money pilot does not follow it), ledger note
  "closed at the owner's request". A name works once (each day's structure has its own). Test `t_vsl_owner_close`.
- The real-money pilot refuses an entry while `opt_wcfri`'s limit is on (`loss_limit`) unless `LIVE_PILOT_STOP` is true
  (default false; the owner's decision of 30 Dec 2026: "B" = wait a week while the stop loss is built into the real-money
  part). With it on the real structure carries the paper structure's `stop_x` and is closed when the paper one is stopped
  (next section, "The loss limit").
- Tests `t_vsl_*` in `test_pipeline.py`.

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

#### Candidate agent: STRADDLE920-sl50-expiry (`agents/candidate_straddle.py`, key `opt_straddle_exp`)

- Added 10 Dec 2026 at the owner's request: the expiry-day 09:20 NIFTY ATM short straddle with a 50 % per-leg stop and a
  15:15 exit from `stratlab/straddle920.py` (real 1-minute option prices: 259 trades, PF 1.51, passes the screen and
  FINAL, DSR 0.01 -> NOT PROVEN; `stratlab/STRADDLE920.md`). Constants and sizing imported from the study
  (`LAB_FINGERPRINT`); `straddle_qty` = `units_for` with Kite's lot (1 lot at today's NIFTY), `stop_trigger` = the study's
  `sim_leg` stop bar (parity test on 3,000 random paths in test_pipeline).
- Jobs: `validated_stx_entry` 09:20:00 (only when Kite's nearest listed NIFTY expiry is today; spot = NIFTY 50 quote),
  `validated_stx_stops` every minute :15 from 09:21 (leg quote and completed minute bars since entry; fill at the ask),
  `validated_stx_exit` 15:15 / 15:17 / 15:20 / 15:25; a leg still open after 15:30 settles at intrinsic against the
  mean 15:00-15:29 NIFTY close (deviation `missed_exit`). NRML legs listed as overnight holdings so the broker
  square-off leaves them to the agent. In `OPTION_AGENTS` (settle / mark). Settings `VALIDATED_STRADDLE_EXP_ENABLED`
  (default false), `VALIDATED_STRADDLE_EXP_DD_KILL` (60,000). PAPER only, a candidate.

#### Candidate agents: regular expiry-day straddles (`agents/candidate_straddle.py`, keys `opt_straddle_cost`, `opt_straddle_re`)

- Added 17 Dec 2026 at the owner's request ("add new regular strategies"): the two best of the 104 regular option
  variants of `stratlab/regular_options.py` (`stratlab/REGULAR_OPTIONS.md`, real 1-minute NIFTY option prices
  2021-26; screen + FINAL passed, DSR 0 -> NOT PROVEN): `CostStopStraddleAgent` = STRCOST_SL50-exp (09:20 ATM
  straddle on a NIFTY expiry day, 50 % per-leg stop; after the FIRST stop the other leg's stop = its entry price from
  the next bar; out 15:15; 259 trades +Rs 1.85 L PF 1.77, FINAL PF 1.54) and `ReentryStraddleAgent` = STRRE1230-exp
  (25 % per-leg stops, out 15:06; when BOTH legs stopped before 12:30 a fresh ATM straddle at 12:30; +Rs 1.87 L PF
  1.65, FINAL PF 1.57). Subclasses of `ExpiryStraddleAgent` (class attributes `STOP`, `EXIT_T`, `SL_TO_COST`,
  `REENTRY_T`); the stop sequencing is the pure `stop_events` (every leg at its current level, then the cost move from
  the bar after the earliest stop, as `regular_opt_engine.simulate`); parity test `t_reg_straddles_equal_the_engine`
  (400 random sessions, checked minute by minute as live). Jobs `validated_stc_str_entry` 09:20:02,
  `validated_stc_str_stops` every minute :15, `validated_str_reentry` 12:30:20, `validated_stc_str_exit`
  15:06-15:25. Settings `VALIDATED_STRADDLE_COST_ENABLED` / `VALIDATED_STRADDLE_RE_ENABLED` (default false),
  `_DD_KILL` 60,000. Same expiry day and strike as `opt_straddle_exp` (three bets on one effect). PAPER only.

#### Candidate agents: second regular set (`agents/candidate_straddle.py`, keys `opt_straddle_late`, `opt_straddle_comb`)

- Added 18 Dec 2026 at the owner's request ("create more like these regular strategies"): `stratlab/regular_options2.py`
  (28 pre-registered variants, `REGULAR_OPTIONS.md` section 4) passers that are NOT the same bet (daily-net
  correlation < 0.70 with both `opt_straddle_cost` and `opt_straddle_re`); DSR ~0 -> NOT PROVEN.
  `LateStraddleAgent` = STR1430_SL40-exp (ATM straddle sold at 14:30 on a NIFTY expiry day, 40 % per-leg stops, out
  15:20; +Rs 55.5 k PF 1.48, FINAL PF 1.95, corr ~0). `CombStopStraddleAgent` = STRCOMBSL30-exp (09:20 ATM straddle,
  NO leg stop; every leg out once the legs' summed 1-minute close >= 1.3 x the summed entry, pure `comb_trigger`;
  out 15:15; +Rs 1.06 L PF 1.23, FINAL PF 1.31, corr 0.31 / 0.14). Parity `t_reg2_straddles_equal_the_engine`.
  Jobs: `validated_stl_entry` 14:30:00; stm enters with `validated_stc_str_entry`; both ride `validated_stc_str_stops`
  and `validated_stc_str_exit` (15:20 slot). Settings `VALIDATED_STRADDLE_LATE_ENABLED` (`_DD_KILL` 30,000) /
  `VALIDATED_STRADDLE_COMB_ENABLED` (`_DD_KILL` 60,000), default false. PAPER only.

#### Candidate agent: 30-minute Supertrend option sell (`agents/candidate_supertrend.py`, key `opt_st30_sell`)

- Added 18 Dec 2026 at the owner's request: SELL_ST_30, the only add of `stratlab/regular_intraday_tf.py` (92
  indicator / timeframe variants, `REGULAR_OPTIONS.md` section 5; 351 trade days +Rs 2.23 L PF 1.22, FINAL PF 1.26,
  first half ~Rs 7 k, DSR 0 -> NOT PROVEN). Every session: after each completed 30-minute NIFTY bar (09:45 .. 14:45;
  bars from Kite 1-minute history of today + the previous session for warm-up) the pure `flip_at` (the study's
  `tf_bars` / `raw_signal`, causal, = `events`) decides; at a flip the open leg is bought back and the ATM PE (flip
  up) / CE (flip down) of the nearest listed expiry is sold (the 14:45 bar is the last that enters); 30 % stop every
  minute (`candidate_straddle.stop_trigger` on completed bars + quote); 15:15 exit; size = the engine's units "sell"
  (`sell_qty`). Parity `t_st30_equals_the_engine` (300 random sessions, the whole day's gross), live path
  `t_st30_live_path`. Jobs `validated_st30_decide` (:15 / :45 at :20 s; :16 / :46 retry an undecided bar, `late_entry`; the previous session's warm-up is cached only with >= 200 closes, else `no_data:prev_session`; a failed flip buy-back is marked `flip_exit` and retried by the stops job every minute), `validated_st30_stops` (every minute :12),
  `validated_st30_exit` 15:15-15:25. Settings `VALIDATED_ST30_SELL_ENABLED` (default false), `_DD_KILL` 150,000.
  PAPER only.

#### Candidate agents: regular batch 2 structures (`agents/candidate_structures.py`, keys `opt_jade_exp`, `opt_icwide_exp`)

- Added 20 Dec 2026 at the owner's request ("create more regular strategies like this"): of the 85 pre-registered
  variants of `stratlab/regular_batch2.py` (`stratlab/REGULAR_BATCH2.md`: option structures, index pivot / indicator
  intraday rules as one futures lot, named swing rules; global N 200,085) the two option passers judged robust (screen,
  FINAL, half the years positive, daily-net corr < 0.70 with opt_straddle_cost / _re / opt_st30_sell; DSR 0 -> NOT
  PROVEN). `ExpiryStructureAgent(ExpiryStraddleAgent)`: on a NIFTY expiry day at 09:20 (s = NIFTY 50 quote) long legs
  bought first, then shorts sold (all or nothing, `partial_structure` unwind); exits buy back shorts first.
  `JadeLizardAgent` = JADE-exp (short 1 % OTM PE, short CE >= s x 1.005, long CE +100; Rs 5 L margin at 2 shorts x 12 %
  of spot; combined stop at a loss of 100 % of the credit on completed closes / LTPs = pure `struct_comb_trigger`; out
  15:15; +Rs 58 k PF 1.40, FINAL PF 2.25). `WideCondorAgent` = IC_WIDE-exp (short 1 % / long 2 % OTM CE + PE; Rs 1 L
  max loss; no stop; out 15:20; +Rs 2.39 L PF 1.34, FINAL PF 1.14, worst day -Rs 1.04 L). Pure `structure_legs` /
  `structure_qty`; parity `t_structures_equal_the_engine`, live path `t_structures_live_path`. Jobs: REG_0920 entry
  09:20:02, the stc/str stops (every minute) and exit (15:15 / 15:20) jobs; in `OPTION_AGENTS` (settlement uses each
  leg's own side). Settings `VALIDATED_JADE_EXP_ENABLED` (`_DD_KILL` 50,000) / `VALIDATED_ICWIDE_EXP_ENABLED`
  (`_DD_KILL` 300,000), default false. PRS12-exp and WEINSTEIN also met the add rule but were not added (weak FINAL /
  concentrated, survivorship; REGULAR_BATCH2.md section 5). PAPER only.

#### Candidate agents: regular batch 4 (`agents/candidate_straddle.py`, keys `opt_straddle_1030`, `opt_straddle_1200`, `opt_prem10`)

- Added 22 Dec 2026 at the owner's request ("Yes build"): the three NIFTY expiry-day passers of
  `stratlab/regular_batch4.py` (`stratlab/REGULAR_BATCH4.md`; screen, FINAL, half the calendar years positive,
  daily-net corr < 0.70 with every option agent; DSR ~0 -> NOT PROVEN). `Straddle1030Agent` = STR1030_SL30-exp (ATM
  straddle sold at 10:30, 30 % leg stops, out 15:15; +Rs 1.72 L PF 1.76, FINAL PF 1.55), `Straddle1200Agent` =
  STR1200_SL40-exp (12:00, 40 % stops, out 15:20; +Rs 1.02 L PF 1.51, FINAL PF 1.64): `LateStraddleAgent` with
  another entry minute / stop. `Premium10Agent` = PREM10_SL100-exp (09:20: sell the OTM CE with strike >= ATM + 50
  and the OTM PE <= ATM - 50 whose price is nearest Rs 10, 100 % leg stops, out 15:15; +Rs 57 k PF 1.87, FINAL PF
  2.52, ~Rs 220 an expiry day): the strike pick is the pure `premium_pick` (= `regular_opt_engine.by_premium` on the
  legs' LTPs at 09:20, strikes within 16 steps of the 09:15 open, two-sided quotes only); `ExpiryStraddleAgent._pick_legs`
  is the hook (default: the ATM CE + PE). Parity `t_reg4_agents_equal_the_engine` (400 random sessions + 300 random
  chains), live path `t_reg4_live_path`. Jobs: `validated_reg4_opt_straddle_1030` 10:30:00 /
  `validated_reg4_opt_straddle_1200` 12:00:00 (`platform_scheduler.REG4_LATE`); `opt_prem10` enters with
  `validated_stc_str_entry` (REG_0920); all three ride `validated_stc_str_stops` / `validated_stc_str_exit`.
  Settings `VALIDATED_STRADDLE_1030_ENABLED` (`_DD_KILL` 60,000) / `VALIDATED_STRADDLE_1200_ENABLED` (40,000) /
  `VALIDATED_PREM10_ENABLED` (30,000), default false. PAPER only.

#### Candidate agents: SENSEX expiry-day straddles (`agents/candidate_sensex.py`, keys `opt_sensex_1030`, `opt_sensex_1200`)

- Added 24 Dec 2026 at the owner's request ("Yes build both sensex agents"): A_1030 / A_1200 of `stratlab/regular_sensex.py`
  (`stratlab/REGULAR_SENSEX.md`; real 1-minute BSE option prices, 144 expiry days 2023-08..2026-07; +Rs 79 k PF 1.67 /
  +Rs 93 k PF 2.21 at 1 lot, FINAL PF 2.29 / 2.02; short history, DSR 0 -> NOT PROVEN). SENSEX ATM straddle sold at 10:30
  (30 % leg stops) / 12:00 (40 %), BOTH out at 15:15.
- `ExpiryStraddleAgent` now takes its underlying from class attributes (`UNDERLYING`, `EXCHANGE`, `SPOT_EXCHANGE`,
  `SPOT_QUOTE`) and hooks (`_atm`, `_qty`, `_default_lot`, `_settle_close`); NIFTY's values are the defaults, its behaviour
  is unchanged. SENSEX: contracts from Kite's BFO master (`options_resolver._instruments("BFO")`, only for
  `listed_expiries` / `resolve_exact`), spot `BSE:SENSEX`, 100-point grid, 1,000 units a leg at most. An empty BFO master is
  an error (`no_contract`), never "not an expiry day".
- Jobs `validated_reg4_opt_sensex_1030` / `_1200` (`REG4_LATE`), stops and exit with `validated_stc_str_*`. Settings
  `VALIDATED_SENSEX_1030_ENABLED` / `VALIDATED_SENSEX_1200_ENABLED` (default false), `_DD_KILL` 50,000 each. PAPER only.
  Tests `t_sensex_*`.

#### Candidate agent: SENSEX expiry-day option after a sudden move (`agents/candidate_sensexmove.py`, key `opt_sensex_move`)

- Added 1 Jan 2027 at the owner's request ("Create a new rule for this type of moving and trade"). THE ONE AGENT WHOSE STUDY
  FAILED: rule I_H of `stratlab/regular_batch38.py` on SENSEX (`stratlab/REGULAR_BATCH38.md`: 66 trades at Rs 1 L +Rs 7.8 L, PF
  1.23, but -Rs 11.2 L without its 3 best, 27 % winners, 13 losses in a row, negative on NIFTY). Never read its existence as a
  pass; it is a small paper measurement.
- On a SENSEX expiry day the first completed 1-minute index bar 11:30-14:45 that is >= 0.25 % away from the close 15 bars before
  (the study's own `sig_i`, fingerprint pinned): buy the call / put 0.25 % out of the money at the ask, once a day, out 15:15 at
  the bid, no stop. Job `validated_xmv_entry` (:05 and :25 of every minute 11:00-14:59; no request while the flag is off); a
  signal more than 3 minutes old is not traded (`signal_missed`); exit with `validated_stc_str_exit`.
- Settings `VALIDATED_SENSEX_MOVE_ENABLED` (default false), `_PREMIUM` 10,000 (rupees paid a trade = its largest loss before
  charges; one lot dearer = no trade), `_DD_KILL` 100,000. PAPER only. Tests `t_xmv_*`.
- `ExpiryStraddleAgent._buy_back` / `settle_due` now close a position against its own side (shorts exactly as before).

#### Candidate agent: GF3_8 gap fade to the close (`agents/candidate_gapclose.py`, key `gap_close`)

- Added 23 Dec 2026 at the owner's request ("find like auc fade more" -> "Yes build both and deploy"): GF3_8 of
  `stratlab/regular_batch5.py` (`stratlab/REGULAR_BATCH5.md`; 2013-2026 Yahoo daily bars of the 97, verified against
  NSE bhavcopies: 3,303 trades +Rs 20 L at Rs 1 L a trade, PF 1.55, FINAL PF 1.43, 14/14 years positive; DSR 0 -> NOT
  PROVEN). 09:15:05 (in `_validated_open`, auc_fade's quote): fade every 3 % <= |gap| <= 8 % (gap = auction print /
  the previous session's last 1-minute close - 1, |gap| <= 20 %), the 10 largest |gap| (ties by symbol), MIS at the
  auction price, Rs 1 lakh x `VALIDATED_GAP_CLOSE_NOTIONAL_SCALE`; exit 15:15:00 at the touch (job
  `validated_gfc_exit`, retries to 15:24:50; the study exits at the official close). Positions are `overnight=True`
  so the 15:15 square-off leaves them to the agent. Subclass of `AuctionFadeAgent` (CA guard, stale-store refusal,
  SEBI, fills); pure `plan_gap_close` = `regular_batch5.plan("GF3_8")` + its ranking (parity
  `t_gfc_selection_equals_the_study`, fingerprint pinned). Same bet as auc_fade, held longer. Settings
  `VALIDATED_GAP_CLOSE_ENABLED` (default false), `_MAX_GROSS` 12 L, `_DAILY_LOSS_STOP` 50,000, `_DD_KILL` 150,000.
  PAPER only.

#### Candidate agent: SP_D1_5 intraday short after a split (`agents/candidate_splitshort.py`, key `split_short`)

- Added 25 Dec 2026 (owner: "Yes build the split short agent"): SP_D1_5 of `stratlab/regular_split_short.py`
  (`stratlab/REGULAR_BATCH17.md`; NSE daily files 2013-2026: 2,273 trades +Rs 13.8 L at Rs 1 L a trade, PF 1.68, FINAL PF
  1.84; the idea was found in the same data; DSR 0 -> NOT PROVEN). On each of the five sessions after a split or bonus
  (open / previous close within 7 % of 1/2, 1/3, 1/4, 1/5, 1/10, 2/3 and Rs 5 crore traded that session): short, MIS,
  Rs 1 lakh, no stop, out 15:15.
- Events: pure `split_events` on the last six sessions of `builder_data`'s `nse/delivery.csv.gz` (parity test,
  fingerprint pinned); the previous trading day missing = `no_data:nse_stale`, no trades. `prepare` (08:55 preflight)
  builds the day's list and keeps only shares on Zerodha's public intraday list (`not_mis`; no list = no trades).
- Entry 09:15:05 (last in `_validated_open`) at the quote's BID, never the opening price; skips `no_bid`, `locked_upper`,
  `held_by_other_agent`. Exit with `validated_gfc_exit` at the ASK; no seller = retried to 15:24:50, then booked at the last
  price as a `late_exit` deviation (a real short would be settled in the auction). Subclass of `GapCloseAgent`.
- Settings `VALIDATED_SPLIT_SHORT_ENABLED` (default false), `_NOTIONAL_SCALE`, `_MAX_GROSS` 10 L, `_DAILY_LOSS_STOP` 40,000,
  `_DD_KILL` 80,000. PAPER only. Tests `t_sps_*`.

#### Candidate agents: the settlement average at 15:20 on expiry day (`agents/candidate_settle.py`, keys `opt_settle_nifty`, `opt_settle_sensex`)

- Added 1 Jan 2027 (owner: yes to "the 3:20 PM expiry-day strategy, paper only, about Rs 5 lakh margin per trade"): SELL_1520 and BUY_1520
  of `stratlab/regular_batch45.py` (`stratlab/REGULAR_BATCH45.md`). Passed the study on both indices, DSR 0: NOT proven. Data end in
  May 2026; the settlement rule changed on 3 Aug and back on 7 Dec 2026: compare our average with the exchange's final settlement price.
- On the index's own expiry day at 15:20:05 the index and its options within 1 % come in ONE quote request. Fair value = the study's model;
  sell the dearest (at the bid), buy the cheapest (at the ask), at most one of each, only if the study's gap is also there at the touch.
  Missing index bars or quotes are asked for again until 15:22, with that minute's closes (`late_entry`).
- Size: one short leg's Rs 5 L margin for both sides. No stop, no 15:15 exit: NOT in `REG_STRADDLES`; `validated_vrp_settle` books the
  settlement from 15:31 as a normal exit. A sold option has no fixed largest loss.
- Jobs `validated_svx_<agent>` (15:20-15:22, three times a minute). Tags `VAL-SVN-*`, `VAL-SVX-*`. Settings
  `VALIDATED_SETTLE_NIFTY_ENABLED` / `VALIDATED_SETTLE_SENSEX_ENABLED` (default false), `_DD_KILL` 20,000 each. Tests `t_set_*`.

#### Candidate agent: PANIC_WEAK, the largest fallers after a market panic (`agents/candidate_panicbuy.py`, key `panic_buy`)

- Added 1 Jan 2027 (owner: yes to building it in paper, switched off; 20 shares of Rs 1 lakh): PANIC_WEAK of `stratlab/regular_batch52.py`
  (`stratlab/REGULAR_BATCH52.md`). Its study did NOT pass: 878 trades in 41 panics, +0.89 % a trade over holding the 500 shares, the early
  half below zero; the worst panic lost 24 %. About three panics a year.
- 08:55 `prepare`: when the 500 most traded shares of the month fell 3 % or more on average yesterday, the 20 largest fallers are bought at
  09:15:05 (ask) and sold ten sessions later at 09:15:05 (bid). CNC, overnight, no stop, 20 places. No seller by 09:25 = not bought; no buyer
  (lower limit) = the next job or session, `late_exit`.
- Prices: `nse/delivery.csv.gz` (285 sessions); ETFs out by `pead_data`'s equity list, renamed shares by its symbol changes. Yesterday missing
  = `no_data:nse_stale`, no trade. `fallers` uses the study's own `the_list` and was compared with it on 95 past days: the same shares.
- A split or bonus while held: on the ex-date the quantity and buying price are adjusted by opening / last close (`corporate_action_adjusted`).
- Job `validated_pan` (09:15, 09:26, 09:40: exits, then entry). Tags `VAL-PAN-*`. Settings `VALIDATED_PANIC_BUY_ENABLED` (default false),
  `_DD_KILL` 500,000. Tests `t_pan_*`. No drift reference: trades of one panic are one bet.

#### Holding for comparison: NEXT50_GOLD (`agents/holding_next50gold.py`, key `next50_gold`)

- Added 2 Jan 2027 (owner: yes to building it in paper, switched off): Rs 1 crore x scale, 70 % JUNIORBEES, 30 % GOLDBEES, rebalanced on the
  first session of a month. Rule, history and the pure `orders`: `stratlab/next50_gold.py`, `stratlab/NEXT50_GOLD.md`. Weights chosen after
  seeing the data: not a proven edge (t of the lead over NIFTY 0.51, worst fall -25 %).
- Job `validated_n50_*` (10:00:05, 10:20:05, 11:00:05): at most Rs 9 lakh an order (`pre_order_check` refuses more than Rs 10 lakh), nothing while
  a price is missing or the spread is above 0.5 %. What is left of a month's orders stays in `flags["plan"]` and goes on at the next job.
- Each order is a position of its own; a sale closes the oldest units first, a part of a purchase as `<order id>-<k>` (the ledger closes whole
  ids). Charges `etf_cnc` in `costs.py`.
- A split is found by the price against the last session's; any other jump beyond a third stops trading (`price_jump`).
- It never sells out by itself and has no stop. Switching it off keeps the holding without rebalancing; `VALIDATED_NEXT50_GOLD_SELL=true` (with the
  agent still on) sells all. `VALIDATED_NEXT50_GOLD_ENABLED` default false, `_DD_KILL` 2,500,000 counts sold units only, as the portfolio brake does.
  Tests `t_n50_*`. Its unrealised profit is part of the dashboard's total.

#### Candidate agent: EXPIRY_WEEK, one NIFTY future for the week after the monthly expiry (`agents/candidate_expiryweek.py`, key `fut_expiry_week`)

- Added 1 Jan 2027 (owner: "Build nifty future ideas also"; PAPER, 1 lot): EXPIRY_WEEK of `stratlab/regular_batch33.py`
  (`stratlab/REGULAR_BATCH33.md`). Its study did NOT pass (2005-2011: 83 trades, +0.75 % over costs and an ordinary week, t 1.62).
  On the real NIFTY future 2012-2026 only +0.36 % a trade after costs (176 trades), below zero since Sep 2025: weaker than the study's basket.
- Buys the NEXT month's future at 09:15:05 (ask) on the day the near future expires (instrument master, so holidays are right), sells at
  09:15:05 seven calendar days later or the next session (bid). NRML, held overnight, no stop, no filter. No entry after 09:25.
- Job `validated_exw` (09:15, 09:26, 09:40); `settle_due` with the option settle job makes up a missed exit (`late_exit`) or settles a
  future past its own expiry (`missed_exit`). Tags `VAL-EXW-*`; costs "future"; orders checked against `MAX_FUTURES_ORDER_VALUE`
  (Rs 25 lakh: one lot fits, two do not).
- Settings `VALIDATED_EXPIRY_WEEK_ENABLED` (default false), `_LOTS` 1, `_DD_KILL` 200,000 a lot. Tests `t_exw_*`. No drift reference:
  the study is in percent on a basket of shares.

#### Candidate agent: A90_S intraday short at the end of an IPO's 90-day lock-in (`agents/candidate_iposhort.py`, key `ipo_short`)

- Added 1 Jan 2027 (owner: yes to building it for paper trading, Rs 1 lakh a trade): A90_S of `stratlab/regular_batch44.py`
  (`stratlab/REGULAR_BATCH44.md`; 744 trades of 259 listings, +Rs 3.02 L, PF 1.44, FINAL 1.35). It passed its frozen tests, DSR 0.06:
  not proven. The edge needs the opening price (one minute later it is nearly gone).
- **It is not expected to trade:** on 1 Jan 2027 none of the 89 listings younger than 200 days was on Zerodha's intraday list, so every pick
  ends as `not_mis`. Never drop that guard to make it trade: the paper profit would be one a real account cannot earn.
- Short, MIS, no stop, out 15:15, on the sessions before, of and after allotment + 90 days; allotment = 2 sessions before the listing (3
  before Dec 2023). First day in EQ with Rs 50 crore traded, last five sessions' mean Rs 5 crore or more.
- Listing dates: EQUITY_L.csv, one request at 08:55 while switched on (`no_data:listings`); values `nse/delivery.csv.gz`
  (`no_data:nse_stale`). Pure `lock_offset` / `listing_dates`, `load_day`; fingerprint pinned.
- Subclass of `SplitShortAgent` (bid entry, ask exit, skips; `not_mis` is a result here); own tags `VAL-IPO-*`.
- Settings `VALIDATED_IPO_SHORT_ENABLED` (default false), `_NOTIONAL_SCALE`, `_MAX_GROSS` 10 L, `_DAILY_LOSS_STOP` 62,000,
  `_DD_KILL` 90,000. PAPER only. Tests `t_ips_*`; drift reference `A90_S` in `lab_drift.json`.

#### Candidate agent: RIGHTS_S intraday short after a rights issue (`agents/candidate_rightsshort.py`, key `rights_short`)

- Added 1 Jan 2027 (owner: yes to building it for paper trading, switched off, Rs 1 lakh a trade): RIGHTS_S of
  `stratlab/regular_batch40.py` (`stratlab/REGULAR_BATCH40.md`; 2013-2026: 594 trades of 120 rights issues, +Rs 2.32 L, PF 1.46).
  It did NOT pass its study: FINAL is slightly negative at doubled slippage or with entries 0.3 % worse than the open; 87 % of the
  profit sits in trades whose open was the day's best price; DSR 0. The paper run (`fill_vs_open_bps`) measures the real entry.
- On each of the five sessions after the share's first session on or after the ex-date (Rs 5 crore traded that session; no split
  or bonus in the 5 sessions before, no demerger or buyback the same session): short, MIS, no stop, out 15:15.
- Ex-dates: the data layer's stored feed (`flow/raw/ca`), worded by the study's own `kind_of`; prices `nse/delivery.csv.gz`.
  `no_data:nse_stale` / `no_data:ca_stale` (feed older than 5 days) = no trades. Pure `rights_events` = the study's trades
  (parity test, fingerprint pinned; on the real files all 594 and no other).
- Subclass of `SplitShortAgent` (same 08:55 list, 09:15:05 bid entry, 15:15 ask exit, skips); own tags `VAL-RTS-*`.
- Settings `VALIDATED_RIGHTS_SHORT_ENABLED` (default false), `_NOTIONAL_SCALE`, `_MAX_GROSS` 10 L, `_DAILY_LOSS_STOP` 28,000,
  `_DD_KILL` 95,000. PAPER only. Tests `t_rts_*`; drift reference `RIGHTS_S` in `lab_drift.json`.

#### Candidate agent: BANIN_S intraday short on the first F&O ban day (`agents/candidate_banshort.py`, key `ban_short`)

- Added 27 Dec 2026 (owner: "Yes build both agents and merge and deploy"): BANIN_S of `stratlab/regular_batch21.py`
  (`stratlab/REGULAR_BATCH21.md`; NSE daily files and the exchange's ban files 2013-2026: 1,919 trades +Rs 9.94 L at Rs 1 L a
  trade, PF 1.52, FINAL PF 1.56, 2025 and 2026 slightly negative; DSR 0 -> NOT PROVEN). On the first session a share is on the
  exchange's F&O ban list (on today's list, not on the previous session's): short, MIS, Rs 1 lakh, no stop, out 15:15; at most
  10 a day, the larger traded value of the previous session first.
- The study sells at the official open. Its edge is about 0.5 % a trade, three quarters of it in the 218 trades that opened at
  the day's high, and its FINAL profit is gone when every entry is 0.5 % worse than the open (REGULAR_BATCH21.md, "Does the
  profit need the opening price?"). The paper run at the bid (`fill_vs_open_bps` in each position) is the test of that.
- Lists: `prepare` (08:55 preflight; again at the entry when that failed) reads today's list with ONE request to the exchange's
  archive (published the evening before) and the previous session's from the data layer's stored copy (`nse/raw_part/ban`; else
  a second request 1.5 s later). A missing list or one carrying another date = `no_data:ban_list`; the previous trading day
  missing in `nse/delivery.csv.gz` = `no_data:nse_stale`; no trades either way. Pure `parse_ban` / `ban_entries` / `ban_picks`
  = the study's picks (parity test against `regular_batch21.run`, fingerprint pinned; on the real files 2013-2026 they are the
  study's 1,919 trades exactly).
- Entry 09:15:05 (last in `_validated_open`) at the quote's BID. A guard only drops a pick, its place is never given to another
  share: `not_mis` (Zerodha's intraday list; no list = `no_data:mis_list`), `no_bid`, `locked_upper`, `held_by_other_agent`,
  `no_open`. Exit with `validated_gfc_exit` at the ASK (retried to 15:24:50, then the last price as a `late_exit` deviation).
  Subclass of `GapCloseAgent`; the builder's `_held_syms` counts its shorts as it counts `split_short`'s.
- Settings `VALIDATED_BAN_SHORT_ENABLED` (default false), `_NOTIONAL_SCALE`, `_MAX_GROSS` 10 L, `_DAILY_LOSS_STOP` 60,000,
  `_DD_KILL` 280,000. PAPER only. Tests `t_ban_*`; drift reference `BANIN_S` in `lab_drift.json`.
- Not built the same day: the small-company gap fade (batch 16's SG_3_8). Its result came from a wrong price floor and the
  registered rule failed its one re-test (`stratlab/REGULAR_BATCH22.md`, erratum in `REGULAR_BATCH16.md`).
- Order tags -> agents (`validated_base._agent_of`, used by the trading-state check and the drift monitor's fill log): the
  LONGEST prefix wins since 27 Dec 2026. Before, `VAL-ICW-...` (`opt_icwide_exp`) was read as `VAL-IC` (`opt_ic2510`); fills
  logged before that date stay under the wrong name.

#### Candidate agent: AF2_HALF gap fade to half the gap (`agents/candidate_gaphalf.py`, key `gap_half`)

- Added 23 Dec 2026 (owner: "Yes build the opening-minutes scalping test"; the one rule of the 18 in
  `stratlab/open_scalp.py` that met its frozen add rule, `stratlab/OPEN_SCALP.md`: 1-minute bars of the builder
  store's 225 stocks 2016-2026, 13,156 trades +Rs 133.9 L at Rs 5 L a trade, PF 1.36, FINAL PF 1.15; FINAL only
  +Rs 0.3 L at 10 bps a side; DSR 0 -> NOT PROVEN). 09:15:05 (in `_validated_open`, own quotes): fade every
  2 % <= |gap| <= 8 % among the builder minute store's stocks (`builder_promoted.universe_names` / `prev_closes`: the
  previous session's last close, only when that session is the previous trading day with >= 200 bars; none at all =
  `no_data:store_stale`), the 10 largest |gap| (ties by symbol), MIS at the auction price, Rs 5 lakh x
  `VALIDATED_GAP_HALF_NOTIONAL_SCALE`. Target = (auction price + previous close) / 2: job `validated_gfh_check`
  (every minute 09:16:25-09:29:25) books it AT the target once a COMPLETED Kite minute bar of 09:15-09:29 traded
  through it (pure `target_hit`); the rest leave at the 09:30:05 touch (job `validated_gfh_exit`, the 09:29 bar's
  target first, retries to 09:39:50; the study: the 09:30 bar's open). No stop. Subclass of `AuctionFadeAgent`; pure
  `plan_gap_half` = open_scalp's AF2_HALF selection (parity `t_gfh_equals_the_study`: picks and exit prices, 200
  random days; fingerprint pinned). Overlaps auc_fade / gap_close on gaps above 3 % (they add up in a stock).
  Settings `VALIDATED_GAP_HALF_ENABLED` (default false), `_MAX_GROSS` 55 L, `_DAILY_LOSS_STOP` 150,000, `_DD_KILL`
  500,000. PAPER only.

#### Candidate agents: regular batch 9 multi-day strangles (`agents/candidate_multistrangle.py`, keys `opt_strangle_k2`, `opt_strangle_k3`)

- Added 24 Dec 2026 at the owner's request ("Yes build both strangle agents and deploy"): NK_K2 / NK_K3 of
  `stratlab/regular_batch9.py` (`stratlab/REGULAR_BATCH9.md`; real 1-minute NIFTY option prices 2021-26, 259 / 254
  trades +Rs 2.23 L PF 1.49 / +Rs 2.68 L PF 1.57, FINAL PF 1.69 / 1.22; DSR ~0 -> NOT PROVEN). 10:20 on the session
  exactly K = 2 / 3 trading sessions before Kite's nearest NIFTY expiry (`sessions_left`; other days `not_entry_day`):
  sell the 1 sd strangle (`strangle_strikes` = the study's `legs_of`, VIX = the quote's previous close, fallback Kite day
  candle), Rs 5 L margin (`straddle_qty`), NRML, held overnight. Stop: BOTH legs out once a completed 1-minute close
  puts the summed price at >= 2 x the entry's (loss = the credit): `candidate_straddle.comb_trigger` on one minute axis
  over all held sessions (`abs_minute`, `leg_closes` from the entry day), so a trigger missed while the app was down still
  counts; the live LTP sum decides only while a leg has no bar of today; a leg whose stop fill failed stays owed
  (`stopping`). Else 15:15 on the expiry day; after 15:30 intrinsic settlement (`settle_due`).
- UNLIMITED RISK, no stop while the market is closed (worst study trades 6-7 x the credit). The VIX brake is not applied
  (not in the tested rule). The other rule that passed (ON_STG_T1, overnight strangle) was not built: thinnest edge.
- Subclass of `ExpiryStraddleAgent` (hooks `_expiry_today`, `NOT_DAY`, `_pick_legs(today, k, spot)`; legs carry their
  contract's own expiry). Jobs `validated_nks_entry` 10:20:01, `validated_nks_stops` every market minute :40,
  `validated_nks_exit` 15:15-15:25 (`platform_scheduler.NK_STRANGLES`); in `OPTION_AGENTS`. Tests `t_nks_*` (300 random
  multi-day paths against `regular_batch9.walk`). Settings `VALIDATED_STRANGLE_K2_ENABLED` / `_K3_ENABLED` (default
  false), `_DD_KILL` 85,000. PAPER only.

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
  still exit by its rule; the status lists it `paused: true`); `VALIDATED_BUILDER_ONE_PER_SYMBOL` (default true,
  owner's request 17 Dec 2026): at most one open builder position per STOCK across all rules / tiers / sides — a pick
  in a held stock is skipped `symbol_held` (09:15 gap, all-day minute and swing entries), and `drop_duplicates` (run
  at the 09:15 entry after the swing exits) closes leftover extras at the open as RECONCILE, keeping the best tier,
  then the oldest, then the higher rank; index futures and option legs are exempt; `VALIDATED_BUILDER_ONE_PER_SYMBOL_SCOPE` (28 Dec 2026, default `all` = unchanged; `product`: only a position in the same product row refuses an entry, so a same-day MIS pick is no longer refused because another rule holds a multi-day CNC position in that stock, and `drop_duplicates` judges duplicates per row; another agent's short always refuses); the entry summaries count the skip reasons (`why_text`) and one line names the picks refused as `symbol_held` (`_log_blocked`); `VALIDATED_BUILDER_PROMOTED_NOTIONAL_SCALE` sizes trades. Open positions are listed in
  `overnight_holdings()` so the 15:15 square-off leaves them to their own exit. OPTION rules (11 Dec 2026; `is_option`:
  options-agent rules on NIFTY / BANKNIFTY, every structure incl. long_otm / credit_spread / short_otm / short_straddle / iron_fly): the 07:05
  builder forward run writes `options[rule]` = `stratlab.builder_options.live_step` (the engine's own decision for the
  day on data cut before it: entry legs + expiry, or the held structure's exit_today expiry / hold / manage;
  parity-tested against the engine one session later in test_builder); job `validated_bld_options` 15:24:30 (+ 15:27
  retry) = `trade_options`: exits first (the engine's exit; the expiry day / a missed expiry always closes, a missing
  or stale plan never closes early; a structure the engine does not hold closes as deviation `not_in_engine`; never
  gated), then entries (entry gates, operator pause; one structure per rule; no entry on a rule's exit day):
  `options_resolver.resolve_exact` per leg, two-sided quotes, lots = `builder_options.option_lots` on the quote fills
  and Kite's lot x the agent scale, SEBI per leg, buys first then sells (NRML, NFO, unwound on failure), one group
  `BLD-<rule>-<day>`. Fills at the
  15:24 touch vs the engine's EOD close (a known gap); a short leg that cannot be bought back keeps its wings on (never a
  naked short); expiry legs settle after 15:31 at intrinsic against the expiry fixing (mean 15:00-15:29 index closes,
  `settle_due`, in `OPTION_AGENTS`), never at a quote. `VALIDATED_BUILDER_PROMOTED_ENABLED`
  default false. WATCHLIST TIER (11 Dec 2026, `VALIDATED_BUILDER_WATCHLIST_ENABLED` default false): `watchlist_rules()`
  = the best `VALIDATED_BUILDER_WATCHLIST_PER_CELL` (1) watchlist records per (agent, market type) by proof DSR that
  `supported()` accepts and that were not promoted, tier "watchlist"; `all_rules()` = promoted + those, used by `enter`
  and `trade_options`; each tier follows its own forward plan (`forward_plan` = `forward/work`, `watch_plan` =
  `forward_watch/work`), its swing exit pass touches only its own tier's positions (`out["swing_watchlist"]`); size:
  stock trades `VALIDATED_BUILDER_WATCHLIST_TRADE_RS` (Rs 1 lakh) x the agent scale, options 1 lot x the scale;
  every position / ledger row / status rule carries `tier`; shares the gross cap, gates and pause list. Unproven near
  misses (DSR 0.80-0.95): a labelled PAPER candidate tier, never a promotion. BENCH TIER (11 Dec 2026,
`VALIDATED_BUILDER_BENCH_ENABLED` default false, not a rule change): every candidate that passed VALIDATION but was
not proven (`final_rejected` / `final_confirmed`) becomes a `bench` record at ingest (`Builder._bench_batch`;
`bench_scanned` per batch, earlier batches back-filled by `reconcile_bench`), scored by its VALIDATION DSR at the
batch's own validation N (`builder.bench_score`); the best `builder.bench_per_agent()` per agent (`BUILDER_BENCH_PER_AGENT`, 0 = `builder.BENCH_PER_AGENT` 10; production 30
from 15 Dec 2026, owner's request), plus the best `BUILDER_BENCH_PER_CELL` (default 0 = off; `builder.bench_per_cell`, 16 Dec 2026, owner's request: a rule trades only in its own market type, and the per-agent top held no RISING all-day rule, so 15-16 Dec traded nothing after 09:15) of every (agent, market type), never promoted / watchlist ones (`builder.bench_top`), are registered with their own forward family `<root>/forward_bench`
(`builder.BENCH_DIR`, run by the 07:05 job after the watchlist family, `out["bench"]`); a better candidate later
pushes a weaker one out of the top (the forward family only grows). `bench_rules()` = those registered top ones that
`supported()` accepts, after promoted + watchlist (one tier per strategy), tier "bench", plan `bench_plan` =
`forward_bench/work`, size `VALIDATED_BUILDER_BENCH_TRADE_RS` (Rs 1 lakh) per stock trade, options 1 lot,
`VALIDATED_BUILDER_BENCH_PER_AGENT` (10); swing exits per tier (`out["swing_bench"]`). Out-of-sample passers only, far
from proven: a labelled PAPER tier, never a promotion. ALL-DAY / INDEX PATHS (11 Dec 2026,
  `stratlab/builder_live.py`, both tiers): (1) INDEX FUTURES `is_idx_daily` (futures agent, NIFTY / BANKNIFTY,
  idx_daily grid): the 07:05 forward run writes `pending` = `builder_live.pending_next_open` (the engine's signal on
  the last session, one per day), entered in `_swing` at 09:15:05 at the index open (`NIFTY 50` / `NIFTY BANK`
  quote), one lot (`sim.LOT_SIZES`) x the scale, NRML, futures costs, SEBI `is_future` (Rs 25 lakh limit), meta
  `esym` = the engine's name; exits = the engine's own trade like every swing rule. (2) ALL-DAY MINUTE RULES
  `is_minute_rule` (minute-grid stock rules, NIFTY / BANKNIFTY idx_minute intraday rules, entries `BL.LIVE_ENTRIES`
  09:15 09:20 09:30 09:45 11:00 14:30, every walk exit) and NEXT-MORNING rules (prev_eod: the intraday agent's daily
  blocks, 09:15 / 09:20): job `validated_bld_minute` (every minute 09:00-14:59, :08) -> `enter_minute` acts right
  after an entry minute (at most `MINUTE_LATE` 4 minutes late, once a day per entry minute; an entry minute that trades nothing logs why: "[bld_promoted] minute entries ...: 0 entered - <reason>", skip `no_rule_for_market`): minute rules = the
  engine's own block function on a live panel (`minute_history`: the forward run's last `HIST` 30 sessions of the
  engine's minute fields of the rule universes, plan key `minute_hist`; + today's column `today_fields` from Kite
  1-minute bars cut at the entry minute, a field reading bars at / after the cut is NaN; `minute_signal`), prev_eod
  rules = the plan's pending list; previous session's market type; engine order, MAX_PER_DAY (1 for an index rule)
  after the live guards (no entry bar, corporate action, already held); entry at the entry bar's open (`BAR_OPEN`,
  paper slippage applies), MIS stocks / NRML index (index level, one lot, futures costs); exits by `exit_due`
  (the engine's walk; jobs every minute 09:16-15:25; index bars with `index_tick`). LIVE STOPS (18 Dec 2026, owner's request): before the deadline every minute `early_exit` walks the COMPLETED bars of the moment and a bracket / trail / ATR trail / VWAP exit the engine has already reached is booked at once at the engine's own price (`EARLY_EXIT_KINDS`; the walk is causal, so the result equals the whole-session walk: parity test_builder `test_live_early_exit_equals_the_engines_walk`); an ATR trail's distance is resolved once and kept in the position (`meta["walk"]`); time exits still wait for their minute. Parity: test_builder
  `test_live_minute_signal_equals_the_engine`, `test_live_next_open_entries_equal_the_engines_next_session_plan`.
  Not live (forward-tested only): 15:21 entries with overnight / hold_m exits. Parity: `parity_builder_promoted.py` (own process; `t_bp_lab_parity`): 20,320 engine entries of the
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
