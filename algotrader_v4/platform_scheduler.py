"""
platform_scheduler.py — the server's only scheduler (APScheduler, IST), started with FastAPI.

Jobs (IST):
  08:45 / 08:55 / 09:05   Kite daily login (user id + password + TOTP from the vault); also at startup when today's
                          token is missing
  08:55                   validated preflight: session store + corporate-action calendar, agents set running
  09:00:20 - 09:13:50     expected opening prices every 30 s, compared with the paper trades at 15:34
                          (preopen_recorder.py, PREOPEN_RECORDER_ENABLED; no orders)
  09:06:45 … 09:20        forward test of the opening-auction fade (forward_test.py; AUC readiness reads it)
  09:15:00                daily reset of the agents' day counters (and the paper book's session)
  09:15:05                attention exits at the open, auction-fade entries          (validated_open)
  09:15:10                PEAD entries (only with VALIDATED_PEAD_ENABLED)
  09:20:00                auction-fade exit; with VALIDATED_AUCTION_TRAIL_PCT its winners stay in: trailing stop checked
                          every minute at :10, the rest out at 15:15:00
  10:20:00                strangle entry; 15:01-16:51 every 10 min: strangle settlement; every 5 min: leg marks
  15:15 (SQUAREOFF_TIME)  paper square-off of leftover MIS / NRML rows (validated overnight holdings untouched)
  15:21:00                attention entry
  15:35                   daily scoreboard (ledger snapshot vs NIFTY 50, Telegram; [scoreboard] log lines per agent)
  15:40                   session-store refresh + parity audits
  16:10                   option-bar archive (OPTION_BAR_ARCHIVER_ENABLED)
  16:45                   forward lab: every lab strategy on today's bars, no orders (FORWARD_LAB_ENABLED)
  17:05                   shadow registry (SHADOW_REGISTRY_ENABLED)
  17:15                   drift & fill-quality monitor (warnings only)
  19:35-22:35, 08:20      PEAD evening / morning input refresh (VALIDATED_PEAD_ENABLED)
  23:05, 05:30 (+10:05, 15:05 Sat-Sun)  builder NSE archives; 18:40, 23:45 (+11:40, 14:40 Sat-Sun)  builder Kite
                          minute backfill (BUILDER_DATA_ENABLED)
  17:30, 02:30            automatic strategy builder (builder/v28): frozen batches of 480 candidates, one after the
                          other until 06:45 / BUILDER_NIGHT_BATCHES / the grammar is exhausted (BUILDER_ENABLED); the
                          02:30 start is skipped while the 17:30 run is still going
  07:05                   builder/v1 forward family: pending sessions of promoted builder strategies (BUILDER_ENABLED)
  08:00 / 08:35           builder forward retry, only when a plan of today is missing
  every minute            portfolio drawdown brake (risk_budget.py)

Validated jobs run every day of the week and gate on ist_clock.is_trading_day (weekend Budget sessions included).
The legacy jobs (AI allocator, regime reads, universe refresh, pre-market report, morning data refresh, master's
nightly / weekly reviews, momentum rotation, bot auto-start of the tick agents) were removed in the core rebuild.
"""
from __future__ import annotations

import asyncio
from datetime import timedelta

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from loguru import logger

from agents.base_agent import send_telegram
from config import settings
from kite_client import kite_client  # noqa: F401  (tests patch it here)
from ist_clock import now_ist as _now_ist   # tz-aware IST: the container clock is UTC

OPTION_AGENTS = ("vrp_winged", "vrp_naked", "opt_ic2510", "opt_wcfri",
                 "opt_straddle_exp", "opt_straddle_cost", "opt_straddle_re", "opt_straddle_late",
                 "opt_straddle_comb", "opt_st30_sell", "opt_jade_exp", "opt_icwide_exp",
                 "opt_straddle_1030", "opt_straddle_1200", "opt_prem10", "opt_strangle_k2", "opt_strangle_k3",
                 "opt_sensex_1030", "opt_sensex_1200", "opt_sensex_move",
                 "opt_settle_nifty", "opt_settle_sensex", "fut_expiry_week", "bld_promoted")   # option agents: settle_due + mark (validated_strangle.py + candidate_straddle.py)
REG_0920 = ("opt_straddle_cost", "opt_straddle_re", "opt_straddle_comb",
            "opt_jade_exp", "opt_icwide_exp", "opt_prem10")                    # 09:20 expiry-day entries (+ structures)
REG4_LATE = {"opt_straddle_1030": (10, 30), "opt_straddle_1200": (12, 0),       # batch 4: entry at (hour, minute)
             "opt_sensex_1030": (10, 30), "opt_sensex_1200": (12, 0)}           # the same on SENSEX expiry days
REG_STRADDLES = REG_0920 + ("opt_straddle_late", "opt_sensex_move") + tuple(REG4_LATE)         # their stops + exits (and 14:30 stl's)
SETTLE_1520 = ("opt_settle_nifty", "opt_settle_sensex")                     # batch 45: held from 15:20 to the settlement
NK_STRANGLES = ("opt_strangle_k2", "opt_strangle_k3")                        # batch 9: held 2 / 3 sessions to expiry
VALIDATED_DOW = "mon-sun"    # validated jobs gate on is_trading_day (weekend Budget sessions included)


def _trading_today() -> bool:
    from ist_clock import is_trading_day
    return is_trading_day(_now_ist().date())


def open_marks() -> dict:
    """Every agent's open positions at the last price the paper book has: {agent: {n, unrealised, unmarked}} (agents
    with none are left out). Display only."""
    from agents.strategy_agents import ALL_AGENTS
    out = {}
    for name, a in ALL_AGENTS.items():
        try:
            ps = list(a.positions())
            marks = [a._mark(p) for p in ps]
        except Exception:
            continue
        if ps:
            out[name] = {"n": len(ps), "unrealised": round(sum(m for m in marks if m is not None), 2),
                         "unmarked": sum(m is None for m in marks)}
    return out


def scoreboard_lines(breakdown: dict, day: str | None, marks: dict | None = None) -> list[str]:
    """The day's result as log lines, one per agent (best first) and a last line for all of them (display only):
    closed trades, the money they traded, the net after costs; the same net with every opening-price entry re-priced
    at the market's touch of that moment where it was measured (performance.day_breakdown); open positions and their
    unrealised P&L (open_marks)."""
    breakdown, marks = breakdown or {}, marks or {}

    def one(label: str, r: dict | None, m: dict | None) -> str:
        parts = []
        if r and r.get("trades"):
            pct = f" = {r['net'] / r['traded'] * 100:+.2f} % of it" if r.get("traded") else ""
            parts.append(f"{r['trades']} closed trade(s), {r['wins']} won, Rs {r['traded']:,.0f} traded, "
                         f"net Rs {r['net']:+,.0f}{pct}")
            if r.get("touch_trades"):
                parts.append(f"at the entry touch Rs {r['net'] - r['touch_cost_rs']:+,.0f} "
                             f"({r['touch_trades']} of {r['trades']} entries measured)")
        else:
            parts.append("no closed trade")
        if m and m.get("n"):
            parts.append(f"open: {m['n']} position(s), unrealised Rs {m['unrealised']:+,.0f}"
                         + (f" ({m['unmarked']} without a price)" if m.get("unmarked") else ""))
        return f"{day} {label}: " + " | ".join(parts)

    names = sorted((set(breakdown) | set(marks)) - {"_total"},
                   key=lambda k: (-float((breakdown.get(k) or {}).get("net", 0.0)), k))
    lines = [one(k, breakdown.get(k), marks.get(k)) for k in names]
    tot = ({"n": sum(m["n"] for m in marks.values()), "unrealised": sum(m["unrealised"] for m in marks.values()),
            "unmarked": sum(m.get("unmarked", 0) for m in marks.values())} if marks else None)
    lines.append(one("ALL AGENTS", breakdown.get("_total"), tot))
    return lines


class PlatformScheduler:
    def __init__(self) -> None:
        self._sched = AsyncIOScheduler(timezone="Asia/Kolkata")
        self._token_ok = False

    # ── job table ──
    def start(self) -> None:
        # Keys may arrive later through the dashboard vault, so the scheduler always runs and each job checks
        # what it needs when it fires.
        kr = self._kite_token_refresh
        self._sched.add_job(kr, "cron", hour=8, minute="45,55", day_of_week="*", id="kite_refresh")
        self._sched.add_job(kr, "cron", hour=9, minute=5, day_of_week="*", id="kite_refresh_last")
        self._sched.add_job(self._kite_login_at_startup, "date", id="kite_login_startup")
        # live paper forward test of the opening-auction fade (forward_test.py)
        for _stage, (_h, _m, _s) in (("indicative_early", (9, 6, 45)), ("indicative", (9, 7, 30)),
                                     ("auction", (9, 8, 45)), ("open", (9, 15, 5)), ("exit", (9, 20, 0))):
            self._sched.add_job(self._forward_test, "cron", args=[_stage], hour=_h, minute=_m, second=_s,
                                day_of_week="mon-fri", id=f"forward_{_stage}", misfire_grace_time=20)
        for _fn, _id, _t, _grace in ((self._validated_preflight, "validated_preflight", (8, 55, 0), 300),
                                     (self._validated_open, "validated_open", (9, 15, 5), 50),
                                     (self._validated_auc_exit, "validated_auc_exit", (9, 20, 0), 60),
                                     (self._validated_auc_trail_exit, "validated_auc_trail_exit", (15, 15, 0), 300),
                                     (self._validated_gfc_exit, "validated_gfc_exit", (15, 15, 0), 300),
                                     (self._validated_gfh_exit, "validated_gfh_exit", (9, 30, 5), 120),
                                     (self._validated_attn_entry, "validated_attn_entry", (15, 21, 0), 150),
                                     (self._validated_store, "validated_store", (15, 40, 0), 600)):
            self._sched.add_job(_fn, "cron", hour=_t[0], minute=_t[1], second=_t[2], day_of_week=VALIDATED_DOW,
                                id=_id, misfire_grace_time=_grace)
        self._sched.add_job(self._validated_vrp_entry, "cron", hour=10, minute=20, second=0, day_of_week=VALIDATED_DOW,
                            id="validated_vrp_entry", misfire_grace_time=50)
        # AUC-FADE's trailing stop on the winners held past 09:20. Its two jobs exist whatever the setting says: a trade
        # kept before a restart must be watched to its exit
        self._sched.add_job(self._validated_auc_trail, "cron", hour="9-15", minute="*", second=10,
                            day_of_week=VALIDATED_DOW, id="validated_auc_trail", misfire_grace_time=40)
        # EXPIRY_WEEK: the NIFTY future bought on the monthly expiry morning and sold a week later (later minutes: an exit without a price)
        self._sched.add_job(self._validated_exw, "cron", hour=9, minute="15,26,40", second=5,
                            day_of_week=VALIDATED_DOW, id="validated_exw", misfire_grace_time=120)
        self._sched.add_job(self._validated_pan, "cron", hour=9, minute="15,26,40", second=5,
                            day_of_week=VALIDATED_DOW, id="validated_pan", misfire_grace_time=120)
        # NEXT50_GOLD: the monthly look at the holding (later times: no good price before)
        for hh, mm in ((10, 0), (10, 20), (11, 0)):
            self._sched.add_job(self._validated_n50, "cron", hour=hh, minute=mm, second=5,
                                day_of_week=VALIDATED_DOW, id=f"validated_n50_{hh}{mm:02d}", misfire_grace_time=300)
        # AF2_HALF (gap_half): its half-gap target on completed minute bars, every minute until the 09:30:05 exit
        self._sched.add_job(self._validated_gfh_check, "cron", hour=9, minute="16-29", second=25,
                            day_of_week=VALIDATED_DOW, id="validated_gfh_check", misfire_grace_time=25)
        # the builder's promoted strategies: entry 09:15:05 (in _validated_open), exits on their own clock
        self._sched.add_job(self._validated_bld_exit, "cron", hour="9", minute="16-59", second=20,
                            day_of_week=VALIDATED_DOW, id="validated_bld_exit", misfire_grace_time=50)
        self._sched.add_job(self._validated_bld_exit, "cron", hour="10-14", minute="*", second=20,
                            day_of_week=VALIDATED_DOW, id="validated_bld_exit_day", misfire_grace_time=50)
        self._sched.add_job(self._validated_bld_exit, "cron", hour=15, minute="0-25", second=20,
                            day_of_week=VALIDATED_DOW, id="validated_bld_exit_eod", misfire_grace_time=120)
        # all-day minute rules (09:15 .. 14:30 entries on today's bars, prev_eod next-morning rules): every minute,
        # the agent acts only right after an entry minute (enter_minute)
        self._sched.add_job(self._validated_bld_minute, "cron", hour="9-14", minute="*", second=8,
                            day_of_week=VALIDATED_DOW, id="validated_bld_minute", misfire_grace_time=50)
        # the builder's promoted OPTION rules: exits + entries at 15:24 (forward plan), a retry for unquoted legs 15:27
        self._sched.add_job(self._validated_bld_options, "cron", hour=15, minute="24,27", second=30,
                            day_of_week=VALIDATED_DOW, id="validated_bld_options", misfire_grace_time=60)
        # STRADDLE920-sl50-expiry candidate: 09:20 entry on a NIFTY expiry day, leg stops every minute, 15:15 exit
        self._sched.add_job(self._validated_stx_entry, "cron", hour=9, minute=20, second=0, day_of_week=VALIDATED_DOW,
                            id="validated_stx_entry", misfire_grace_time=50)
        self._sched.add_job(self._validated_stx_stops, "cron", hour="9-15", minute="*", second=15,
                            day_of_week=VALIDATED_DOW, id="validated_stx_stops", misfire_grace_time=40)
        self._sched.add_job(self._validated_stx_exit, "cron", hour=15, minute="15,17,20,25", second=0,
                            day_of_week=VALIDATED_DOW, id="validated_stx_exit", misfire_grace_time=120)
        # regular expiry-day straddles (REGULAR_OPTIONS.md): STRCOST_SL50-exp (stc) and STRRE1230-exp (str)
        self._sched.add_job(self._validated_reg_entry, "cron", hour=9, minute=20, second=2, day_of_week=VALIDATED_DOW,
                            id="validated_stc_str_entry", misfire_grace_time=50)
        self._sched.add_job(self._validated_reg_stops, "cron", hour="9-15", minute="*", second=15,
                            day_of_week=VALIDATED_DOW, id="validated_stc_str_stops", misfire_grace_time=40)
        self._sched.add_job(self._validated_str_reentry, "cron", hour=12, minute=30, second=20,
                            day_of_week=VALIDATED_DOW, id="validated_str_reentry", misfire_grace_time=60)
        self._sched.add_job(self._validated_reg_exit, "cron", hour=15, minute="6,8,11,15,17,20,22,25", second=0,
                            day_of_week=VALIDATED_DOW, id="validated_stc_str_exit", misfire_grace_time=120)
        # regular batch 2 (REGULAR_BATCH2.md): opt_jade_exp / opt_icwide_exp enter with validated_stc_str_entry (REG_0920),
        # jade's combined stop rides the stops job, their 15:15 / 15:20 exits the exit job
        # second regular set (REGULAR_OPTIONS.md section 4): STRCOMBSL30-exp (stm) rides the jobs above; STR1430_SL40-exp
        # (stl) enters at 14:30 on an expiry day, its stops and 15:20 exit ride the stc/str stop and exit jobs
        self._sched.add_job(self._validated_stl_entry, "cron", hour=14, minute=30, second=0, day_of_week=VALIDATED_DOW,
                            id="validated_stl_entry", misfire_grace_time=50)
        # regular batch 4 (REGULAR_BATCH4.md): opt_prem10 enters with validated_stc_str_entry (REG_0920); the 10:30 /
        # 12:00 straddles have their own entry jobs; all three ride the stc/str stop and exit jobs
        for n, (h, mi) in REG4_LATE.items():
            self._sched.add_job(self._validated_reg4_entry, "cron", hour=h, minute=mi, second=0,
                                day_of_week=VALIDATED_DOW, id=f"validated_reg4_{n}", args=[n], misfire_grace_time=50)
        # regular batch 38 (REGULAR_BATCH38.md): one SENSEX option bought after a sudden index move on an expiry day; the
        # second run of a minute catches an index bar that came late. Out with validated_stc_str_exit at 15:15
        self._sched.add_job(self._validated_reg4_entry, "cron", hour="11-14", minute="*", second="5,25",
                            day_of_week=VALIDATED_DOW, id="validated_xmv_entry", args=["opt_sensex_move"], misfire_grace_time=15)
        # regular batch 45 (REGULAR_BATCH45.md): options mispriced against the settlement average, 15:20 on the index's expiry day; the
        # later runs ask again when a price was missing. No exit job: validated_vrp_settle books the settlement from 15:31
        for n in SETTLE_1520:
            self._sched.add_job(self._validated_reg4_entry, "cron", hour=15, minute="20-22", second="5,20,40",
                                day_of_week=VALIDATED_DOW, id=f"validated_svx_{n}", args=[n], misfire_grace_time=10)
        # regular batch 9 (REGULAR_BATCH9.md): strangles sold at 10:20 two / three sessions before a NIFTY expiry, their
        # combined stop every market minute on every held day (:40, off the other stop jobs), 15:15 out on expiry day
        self._sched.add_job(self._validated_nks_entry, "cron", hour=10, minute=20, second=1, day_of_week=VALIDATED_DOW,
                            id="validated_nks_entry", misfire_grace_time=50)
        self._sched.add_job(self._validated_nks_stops, "cron", hour="9-15", minute="*", second=40,
                            day_of_week=VALIDATED_DOW, id="validated_nks_stops", misfire_grace_time=30)
        self._sched.add_job(self._validated_nks_exit, "cron", hour=15, minute="15,17,20,25", second=0,
                            day_of_week=VALIDATED_DOW, id="validated_nks_exit", misfire_grace_time=120)
        # SELL_ST_30 (REGULAR_OPTIONS.md section 5): a decision after every completed 30-minute NIFTY bar (09:45 ..
        # 14:45), the 30 % stop every minute while a leg is open, the 15:15 exit
        # (:16 / :46 retry a decision the :15 / :45 run could not take - no warm-up / index minutes yet; once
        # decided a bar is never decided again)
        self._sched.add_job(self._validated_st30_decide, "cron", hour="9-14", minute="15,16,45,46", second=20,
                            day_of_week=VALIDATED_DOW, id="validated_st30_decide", misfire_grace_time=60)
        self._sched.add_job(self._validated_st30_stops, "cron", hour="9-15", minute="*", second=12,
                            day_of_week=VALIDATED_DOW, id="validated_st30_stops", misfire_grace_time=40)
        self._sched.add_job(self._validated_st30_exit, "cron", hour=15, minute="15,17,20,25", second=0,
                            day_of_week=VALIDATED_DOW, id="validated_st30_exit", misfire_grace_time=120)
        # r3_options_wc_fri decides at 15:00 on the last session of the week (its own job; off unless enabled)
        self._sched.add_job(self._validated_wcfri_entry, "cron", hour=15, minute=0, second=0,
                            day_of_week=VALIDATED_DOW, id="validated_vrp_wcfri_entry", misfire_grace_time=50)
        self._sched.add_job(self._validated_vrp_settle, "cron", hour="15-16", minute="1,11,21,31,41,51",
                            day_of_week=VALIDATED_DOW, id="validated_vrp_settle", misfire_grace_time=300)
        # REAL-MONEY PILOT (live_pilot.py, off by default): the job exists whatever the settings say, so a way out that
        # is under way is finished after the pilot was switched off; without a state file or a test due it does nothing
        self._sched.add_job(self._live_pilot_minute, "cron", hour="9-15", minute="*", second=30,
                            day_of_week=VALIDATED_DOW, id="live_pilot_minute", misfire_grace_time=20)
        self._sched.add_job(self._validated_vrp_stops, "cron", hour="9-15", minute="*", second=45,
                            day_of_week=VALIDATED_DOW, id="validated_vrp_stops", misfire_grace_time=30)
        self._sched.add_job(self._validated_vrp_mark, "cron", hour="9-15", minute="*/5", day_of_week=VALIDATED_DOW,
                            id="validated_vrp_mark", misfire_grace_time=120)
        # EV-PEAD-LONG-H60 candidate: ONLY with VALIDATED_PEAD_ENABLED=true (default off) or while it still holds
        # positions / a plan from before the flag went off; PAPER only
        if self._pead_wanted():
            self._sched.add_job(self._validated_pead_evening, "cron", hour="19-22", minute=35, second=0,
                                day_of_week=VALIDATED_DOW, id="validated_pead_evening", misfire_grace_time=1800)
            self._sched.add_job(self._validated_pead_evening, "cron", hour=8, minute=20, second=0,
                                day_of_week=VALIDATED_DOW, id="validated_pead_morning", misfire_grace_time=1200)
            self._sched.add_job(self._validated_pead_entry, "cron", hour=9, minute=15, second=10,
                                day_of_week=VALIDATED_DOW, id="validated_pead_entry", misfire_grace_time=60)
        self._sched.add_job(self._validated_catch_up, "date", id="validated_catch_up",
                            run_date=_now_ist() + timedelta(seconds=60))
        # day counters and the paper square-off (formerly master's jobs; master existed only after a bot start)
        self._sched.add_job(self._daily_reset, "cron", hour=9, minute=15, second=0, day_of_week=VALIDATED_DOW,
                            id="daily_reset", misfire_grace_time=600)
        sq_h, sq_m = (int(x) for x in settings.squareoff_time.split(":"))
        self._sched.add_job(self._squareoff, "cron", hour=sq_h, minute=sq_m, day_of_week=VALIDATED_DOW,
                            id="squareoff", misfire_grace_time=300)
        self._sched.add_job(self._daily_scoreboard, "cron", hour=15, minute=35, day_of_week="mon-fri",
                            id="daily_scoreboard", misfire_grace_time=3600)
        if getattr(settings, "shadow_registry_enabled", False) and settings.trading_mode == "PAPER":
            self._sched.add_job(self._shadow_registry, "cron", hour=17, minute=5, day_of_week=VALIDATED_DOW,
                                id="shadow_registry", misfire_grace_time=3600)
        if self._option_archiver_on():
            self._sched.add_job(self._option_bar_archive, "cron", hour=16, minute=10, day_of_week=VALIDATED_DOW,
                                id="option_bar_archive", misfire_grace_time=3 * 3600)
        if self._forward_lab_on():
            self._sched.add_job(self._forward_lab, "cron", hour=16, minute=45, day_of_week=VALIDATED_DOW,
                                id="forward_lab", misfire_grace_time=3 * 3600, max_instances=1, coalesce=True)
        if self._builder_data_on():
            # strategy-builder data layer: NSE archives outside the PEAD fetch windows, Kite minute backfill outside
            # market hours (both jobs re-check the flag and their time guards)
            for _id, _h, _m, _dow in (("builder_nse", 23, 5, "*"), ("builder_nse_early", 5, 30, "*"),
                                      ("builder_nse_wkend", "10,15", 5, "sat,sun")):
                self._sched.add_job(self._builder_nse, "cron", hour=_h, minute=_m, day_of_week=_dow, id=_id,
                                    misfire_grace_time=1800, max_instances=1, coalesce=True)
            for _id, _h, _m, _dow in (("builder_minute", 18, 40, "*"), ("builder_minute_late", 23, 45, "*"),
                                      ("builder_minute_wkend", "11,14", 40, "sat,sun")):
                self._sched.add_job(self._builder_minute, "cron", hour=_h, minute=_m, day_of_week=_dow, id=_id,
                                    misfire_grace_time=1800, max_instances=1, coalesce=True)
        if self._builder_on():
            # automatic strategy builder (builder/v3 schedule): every night at 02:30 IST, after the data layer's 23:45
            # Kite run and outside market hours, batch after batch (builder.nightly_job: each one frozen, evaluated and
            # ingested before the next; stops at BUILDER_NIGHT_BATCHES, at 06:45 IST (builder/v28; 05:15 under v3-v27),
            # when the grammar is exhausted or when a batch does not complete (builder/v29: a batch recorded failed is skipped, 3 in a row stop); every batch re-checks the flag, PAPER and market hours and holds the
            # builder data layer's lock while it freezes / evaluates). A start later than 04:30 is skipped
            self._sched.add_job(self._builder_nightly, "cron", hour=2, minute=30, id="builder_nightly",
                                misfire_grace_time=2 * 3600, max_instances=1, coalesce=True)
            # builder/v28 (schedule only): a second start every evening at 17:30 IST, after the evening observers
            # (16:10 archive, 16:45 forward lab, 17:05 shadow registry, 17:15 drift); batches start until 06:45 IST.
            # The two starts never overlap (_builder_busy): 02:30 is skipped while the 17:30 run is still going
            self._sched.add_job(self._builder_nightly, "cron", hour=17, minute=30, id="builder_evening",
                                misfire_grace_time=3600, max_instances=1, coalesce=True)
            # builder/v30 (owner's request 19 Dec 2026: the market is closed for two days, use them for testing): on
            # a day that is not a trading day the window is open all day; a start every hour at :10 keeps the run
            # going (a run that stopped at its BUILDER_NIGHT_BATCHES budget continues; a running one is left alone)
            self._sched.add_job(self._builder_holiday, "cron", minute=10, id="builder_holiday",
                                misfire_grace_time=1800, max_instances=1, coalesce=True)
            # resume after a restart (owner's request 18 Dec 2026): a deploy / restart inside the night window used to
            # leave the builder idle until the next 17:30 / 02:30 start (17 Dec: stopped 17:41, idle until 02:30).
            # Started inside the window (BUILDER_RESUME_ON_START, default on), a one-shot run begins 3 minutes later;
            # nightly_job resumes the unfinished batch first; _builder_busy keeps it from overlapping a cron start
            if self.builder_resume_due(_now_ist()):
                self._sched.add_job(self._builder_nightly, "date", id="builder_resume",
                                    run_date=_now_ist() + timedelta(minutes=3), misfire_grace_time=600)
                logger.info("[builder] started inside the night window: the run resumes in 3 minutes")
            # the builder/v1 forward family on its own flag (independent of FORWARD_LAB_ENABLED): every morning at
            # 07:05 IST, after the data layer's overnight NSE (05:30) and Kite (23:45) runs, so the previous session
            # is complete in both; holds the data layer's lock; also registers promotions whose registration failed
            self._sched.add_job(self._builder_forward, "cron", hour=7, minute=5, id="builder_forward",
                                misfire_grace_time=6 * 3600, max_instances=1, coalesce=True)
            # retries before the open (18 Dec 2026: the 07:05 run left no plan and nothing traded the plan's swing /
            # minute rules): only when a family's plan of today is still missing; never inside market hours
            self._sched.add_job(self._builder_forward_retry, "cron", hour=8, minute="0,35", id="builder_forward_retry",
                                misfire_grace_time=600, max_instances=1, coalesce=True)
        if bool(getattr(settings, "open_scalp_study_enabled", False)):
            # one-off research study (open_scalp_job.py): 4 minutes after a start, else 16:20 IST; a no-op in market
            # hours and once its result exists
            self._sched.add_job(self._open_scalp_study, "date", id="open_scalp_study",
                                run_date=_now_ist() + timedelta(minutes=4), misfire_grace_time=600)
            self._sched.add_job(self._open_scalp_study, "cron", hour=16, minute=20, id="open_scalp_study_daily",
                                misfire_grace_time=3600, max_instances=1, coalesce=True)
        if bool(getattr(settings, "regular_batch10_study_enabled", False)):
            # one-off whole-day stock study (stratlab/regular_batch10.py): same rules, 1 minute after a
            # start (before a resumed builder run takes the machine at 3 minutes: on a holiday that runs all day) or 16:30
            self._sched.add_job(self._batch10_study, "date", id="batch10_study",
                                run_date=_now_ist() + timedelta(minutes=1), misfire_grace_time=600)
            self._sched.add_job(self._batch10_study, "cron", hour=16, minute=30, id="batch10_study_daily",
                                misfire_grace_time=3600, max_instances=1, coalesce=True)
        if bool(getattr(settings, "stock_quote_recorder_enabled", False)):
            # stock-option bid / ask every 5 minutes 09:20-15:15 (stock_quote_recorder.py), at second 40: after the
            # agents' entries (0-2 s) and stop checks (15 s); a missed run is skipped
            for jid, hh, mm in (("stock_quotes_first", 9, "20-55/5"), ("stock_quotes", "10-14", "*/5"),
                                ("stock_quotes_last", 15, "0-15/5")):
                self._sched.add_job(self._stock_quotes, "cron", hour=hh, minute=mm, second=40, id=jid,
                                    day_of_week=VALIDATED_DOW, misfire_grace_time=30, max_instances=1, coalesce=True)
            self._sched.add_job(self._stock_quotes_summary, "cron", hour=15, minute=32, day_of_week=VALIDATED_DOW,
                                id="stock_quotes_summary", misfire_grace_time=3600)
        if bool(getattr(settings, "index_quote_recorder_enabled", False)):
            # NIFTY option bid / ask every minute 09:15-15:29 (index_quote_recorder.py), at second 50: no agent job
            # starts at that second; a run more than 8 s late is skipped
            for jid, hh, mm in (("index_quotes_first", 9, "15-59"), ("index_quotes", "10-14", "*"),
                                ("index_quotes_last", 15, "0-29")):
                self._sched.add_job(self._index_quotes, "cron", hour=hh, minute=mm, second=50, id=jid,
                                    day_of_week=VALIDATED_DOW, misfire_grace_time=8, max_instances=1, coalesce=True)
            self._sched.add_job(self._index_quotes_summary, "cron", hour=15, minute=33, day_of_week=VALIDATED_DOW,
                                id="index_quotes_summary", misfire_grace_time=3600)
        if bool(getattr(settings, "preopen_recorder_enabled", False)):
            # expected opening prices every 30 s 09:00:20-09:13:50 (preopen_recorder.py): 5 s or more from the forward
            # test's quotes, over before the 09:15:05 entries; a run more than 8 s late is skipped
            self._sched.add_job(self._preopen, "cron", hour=9, minute="0-13", second="20,50", id="preopen",
                                day_of_week=VALIDATED_DOW, misfire_grace_time=8, max_instances=1, coalesce=True)
            self._sched.add_job(self._preopen_summary, "cron", hour=15, minute=34, day_of_week=VALIDATED_DOW,
                                id="preopen_summary", misfire_grace_time=3600)
        if bool(getattr(settings, "builder_data_enabled", False)):
            # yesterday's booked share prices against the exchange's daily file (price_check.py; reads the data layer's
            # copy, no request): after its 05:30 run, before the 07:05 forward run
            self._sched.add_job(self._price_check, "cron", hour=6, minute=50, id="price_check",
                                misfire_grace_time=6 * 3600, max_instances=1, coalesce=True)
        # engine upgrades: drawdown brake (every minute), drift monitor (after the last settlement retry)
        if self._alerts_on():
            self._sched.add_job(self._alert_morning, "cron", hour=8, minute=58, day_of_week=VALIDATED_DOW,
                                id="alert_morning", misfire_grace_time=300)
            self._sched.add_job(self._alert_evening, "cron", hour=15, minute=50, day_of_week=VALIDATED_DOW,
                                id="alert_evening", misfire_grace_time=600)
        self._sched.add_job(self._risk_brake, "interval", minutes=1, id="risk_brake", misfire_grace_time=60)
        self._sched.add_job(self._drift_monitor, "cron", hour=17, minute=15, day_of_week=VALIDATED_DOW,
                            id="drift_monitor", misfire_grace_time=3600)
        self._sched.start()
        try:
            n_jobs = len(self._sched.get_jobs())
        except Exception:
            n_jobs = "?"
        logger.info("[platform] scheduler started ({} jobs)", n_jobs)

    async def stop(self) -> None:
        try:
            self._sched.shutdown(wait=False)
        except Exception:
            pass

    def jobs(self) -> list[dict]:
        """The scheduled jobs with their next run time (IST), soonest first."""
        out = []
        try:
            for j in self._sched.get_jobs():
                nrt = getattr(j, "next_run_time", None)
                out.append({"id": j.id, "next_run": nrt.isoformat() if nrt else None})
        except Exception:
            return []
        return sorted(out, key=lambda r: r["next_run"] or "9999")

    # ── bot control (formerly master_agent.start / stop) ──
    @staticmethod
    def bot_running() -> bool:
        import bot_state
        return not bot_state.operator_stopped()

    def bot_start(self) -> dict:
        """Operator Start: clears the persisted Stop and sets every enabled validated agent running."""
        import bot_state
        bot_state.set_operator_stopped(False)
        try:
            import paper_book
            paper_book.roll_day_if_due()
        except Exception as exc:
            logger.error("[platform] paper book day rollover failed: {}", exc)
        out = {}
        for name, a in self._validated_agents().items():
            if bot_state.is_agent_enabled(name):
                a.start()
            out[name] = {"running": a.state.running, "enabled": bot_state.is_agent_enabled(name)}
        return out

    async def bot_stop(self) -> dict:
        """Operator Stop (persisted until the next Start): no new entries; open positions still exit by rule."""
        import bot_state
        bot_state.set_operator_stopped(True)
        for a in self._validated_agents().values():
            a.stop()
        await send_telegram("<b>AlgoTrader Pro stopped</b> — no new entries until Start (open positions exit by rule)")
        return {n: {"running": a.state.running} for n, a in self._validated_agents().items()}

    async def _daily_reset(self) -> None:
        if not _trading_today():
            return
        for a in self._validated_agents().values():
            a.reset_daily()
        try:
            import paper_book
            paper_book.mark_day_reset()
        except Exception as exc:
            logger.error("[platform] paper book day mark failed: {}", exc)

    @staticmethod
    def squareoff_book() -> list[str]:
        """Flatten leftover intraday (MIS) / NRML paper rows; validated overnight holdings stay."""
        from agents.base_agent import overnight_hold_qty
        try:
            hold = overnight_hold_qty()
        except Exception as exc:
            logger.error("[platform] overnight holdings unavailable: {}", exc)
            hold = {}
        return kite_client.squareoff_all_positions(hold=hold)

    async def _squareoff(self) -> None:
        if not _trading_today() or settings.trading_mode != "PAPER":
            return
        ids = self.squareoff_book()
        if ids:
            logger.warning("[platform] square-off closed {} leftover row(s)", len(ids))
            await send_telegram(f"<b>Auto square-off</b>\n{len(ids)} positions closed")

    async def _daily_scoreboard(self) -> None:
        """After the close: store today's net P&L next to the NIFTY close, tell the owner."""
        try:
            from performance import performance
            snap = await asyncio.to_thread(performance.snapshot_today)
            try:                                                 # the day's result per agent, readable from the log
                for line in scoreboard_lines(performance.day_breakdown(snap.get("date")), snap.get("date"),
                                             open_marks()):
                    logger.info("[scoreboard] {}", line)
            except Exception as exc:
                logger.warning("[platform] scoreboard log lines failed: {}", exc)
            sb = performance.scoreboard()
            p = sb["periods"]
            await send_telegram(
                f"<b>Scoreboard</b> {snap['date']}\n"
                f"Today: ₹{snap['net']:,.0f} net ({p['today']['account_pct']:+.2f}% vs NIFTY "
                f"{p['today'].get('nifty50_pct') if p['today'].get('nifty50_pct') is not None else '?'}%)\n"
                f"Month: {p['month']['account_pct']:+.2f}% vs NIFTY {p['month'].get('nifty50_pct')}%\n"
                f"{sb['verdict']}")
        except Exception as exc:
            logger.error("[platform] daily scoreboard failed: {}", exc)

    @staticmethod
    def _alerts_on() -> bool:
        try:
            import alerts
            return alerts.enabled()
        except Exception:
            return False

    async def _alert_morning(self) -> None:
        """08:58 on trading days: the all-clear (or what is failing). A missing message is itself the alarm."""
        try:
            import alerts
            from ist_clock import is_trading_day
            if is_trading_day(_now_ist().date()):
                await asyncio.to_thread(alerts.send_now, alerts.morning_text())
        except Exception as exc:
            logger.warning("[alerts] morning message failed: {}", exc)

    async def _alert_evening(self) -> None:
        try:
            import alerts
            from ist_clock import is_trading_day
            if is_trading_day(_now_ist().date()):
                await asyncio.to_thread(alerts.send_now, alerts.evening_text())
        except Exception as exc:
            logger.warning("[alerts] evening message failed: {}", exc)

    async def _risk_brake(self) -> None:
        try:
            import risk_budget
            risk_budget.apply_brake()
        except Exception as exc:
            logger.error("[platform] risk brake check failed: {}", exc)

    async def _drift_monitor(self) -> None:
        try:
            import drift_monitor
            await drift_monitor.daily_job()
        except Exception as exc:
            logger.error("[platform] drift monitor failed: {}", exc)

    # ── lab-validated agents (PAPER) ──────────────────────────────────────────
    @staticmethod
    def _validated_agents() -> dict:
        from agents.strategy_agents import ALL_AGENTS
        return {n: a for n, a in ALL_AGENTS.items() if getattr(a, "scheduled", False)}

    async def _validated_call(self, name: str, method: str, *args):
        """Run one agent job; an exception is logged and counted in the agent's state.errors."""
        a = self._validated_agents().get(name)
        if a is None or not hasattr(a, method):
            return None
        try:
            r = getattr(a, method)(*args)
            return await r if asyncio.iscoroutine(r) else r
        except Exception as exc:
            a.state.errors.append(f"{method}: {str(exc)[:200]}")
            logger.exception("[validated] {}.{} failed: {}", name, method, exc)
            return None

    async def _validated_preflight(self) -> None:
        if not _trading_today():
            return
        import validated_data as VD
        try:
            if not VD.store_fresh(_now_ist().date()):
                await asyncio.to_thread(VD.refresh_store)
        except Exception as exc:
            logger.error("[validated] session store refresh failed: {}", exc)
        try:
            import event_calendar
            await event_calendar.refresh_calendar()
        except Exception as exc:
            logger.error("[validated] corporate-action calendar refresh failed: {}", exc)
        import approvals
        for name, a in self._validated_agents().items():
            a.auto_start()                       # not after an operator Stop (persisted until the next Start)
            block = a.entry_block_reason_readonly()
            if approvals.mode_on() and block in (None, "awaiting_approval") and a.enabled_by_setting():
                approvals.request(name, by="preflight")       # semi-auto mode: today's ticket, pending
                block = a.entry_block_reason_readonly()
            logger.info("[validated] {} preflight: entries {}", name, block or "allowed")
        await self._validated_call("split_short", "prepare")      # today's list of split / bonus shares
        await self._validated_call("rights_short", "prepare")     # today's list of shares after a rights issue
        await self._validated_call("ipo_short", "prepare")     # today's list of shares at the end of the 90 days
        await self._validated_call("ban_short", "prepare")        # today's new names on the F&O ban list
        await self._validated_call("panic_buy", "prepare")        # was yesterday a market panic?

    async def _validated_open(self) -> None:
        """09:15:05: one quote of the universe; attention exits at the open, then the auction fade enters."""
        if not _trading_today():
            return
        import validated_data as VD
        q = await asyncio.to_thread(VD.quotes, [f"NSE:{s}" for s in VD.UNIVERSE])
        await self._validated_call("attn_on", "exit_at_open", q)
        await self._validated_call("auc_fade", "enter", q)
        await self._validated_call("gap_close", "enter", q)       # GF3_8: the same quote, held to 15:15
        await self._validated_call("gap_half", "enter")           # AF2_HALF: the builder store's universe (own quotes)
        await self._validated_call("bld_promoted", "enter")       # the builder's promoted gap fades (own quotes)
        await self._validated_call("split_short", "enter")        # SP_D1_5: at the bid, own quotes
        await self._validated_call("rights_short", "enter")       # RIGHTS_S: at the bid, own quotes
        await self._validated_call("ipo_short", "enter")       # A90_S: at the bid, own quotes
        await self._validated_call("ban_short", "enter")          # BANIN_S: at the bid, own quotes

    async def _validated_auc_exit(self) -> None:
        """09:20:00: the auction fade's exit (it retries inside until 09:29:50)."""
        if _trading_today():
            await self._validated_call("auc_fade", "exit")

    async def _validated_auc_trail(self) -> None:
        """Every minute at :10: the trailing stop of the auction fade's winners (nothing to do without one)."""
        a = self._validated_agents().get("auc_fade")
        if a is not None and a.trailing() and _trading_today():
            await self._validated_call("auc_fade", "check_trail")

    async def _validated_auc_trail_exit(self) -> None:
        """15:15:00: the winners the trailing stop still holds leave (it retries inside until 15:24:50)."""
        a = self._validated_agents().get("auc_fade")
        if a is not None and a.trailing() and _trading_today():
            await self._validated_call("auc_fade", "trail_exit")

    async def _validated_gfc_exit(self) -> None:
        """15:15:00: GF3_8's exit (its positions are held out of the square-off; it retries until 15:24:50)."""
        if _trading_today():
            # side by side: a gap_close share without a quote is retried for minutes and must not hold up the shorts' cover
            await asyncio.gather(self._validated_call("gap_close", "exit"),
                                 self._validated_call("split_short", "exit"),
                                 self._validated_call("rights_short", "exit"),
                                 self._validated_call("ipo_short", "exit"),
                                 self._validated_call("ban_short", "exit"))

    async def _validated_exw(self) -> None:
        """09:15:05: EXPIRY_WEEK sells the future due today, else buys one on the monthly expiry day."""
        if _trading_today():
            await self._validated_call("fut_expiry_week", "exit_due")
            await self._validated_call("fut_expiry_week", "enter")

    async def _validated_pan(self) -> None:
        """09:15:05: PANIC_WEAK sells the shares due today, then buys the largest fallers when yesterday was a panic."""
        if _trading_today():
            await self._validated_call("panic_buy", "exit_due")
            await self._validated_call("panic_buy", "enter")

    async def _validated_n50(self) -> None:
        """10:00:05: NEXT50_GOLD's first purchase, else its monthly rebalance; nothing to do on most days."""
        if _trading_today():
            await self._validated_call("next50_gold", "rebalance")

    async def _validated_gfh_check(self) -> None:
        """09:16:25 .. 09:29:25: AF2_HALF's half-gap target on the completed minute bars."""
        a = self._validated_agents().get("gap_half")
        if a is not None and a.positions() and _trading_today():
            await self._validated_call("gap_half", "check_targets")

    async def _validated_gfh_exit(self) -> None:
        """09:30:05: AF2_HALF's time exit (the 09:29 bar's target first; retries until 09:39:50)."""
        if _trading_today():
            await self._validated_call("gap_half", "exit")

    async def _validated_attn_entry(self) -> None:
        if _trading_today():
            await self._validated_call("attn_on", "decide_and_enter")

    async def _validated_store(self) -> None:
        if not _trading_today():
            return
        import validated_data as VD
        try:
            await asyncio.to_thread(VD.refresh_store)
        except Exception as exc:
            logger.error("[validated] session store refresh failed: {}", exc)
            return
        for name, a in self._validated_agents().items():
            if hasattr(a, "parity_audit"):
                await self._validated_call(name, "parity_audit")

    async def _validated_vrp_entry(self) -> None:
        if _trading_today():
            for n in ("vrp_winged", "vrp_naked", "opt_ic2510"):          # the 10:20 option structures
                await self._validated_call(n, "decide_and_enter")

    async def _validated_bld_exit(self) -> None:
        a = self._validated_agents().get("bld_promoted")
        if a is not None and a.positions():
            await self._validated_call("bld_promoted", "exit_due")

    async def _validated_bld_minute(self) -> None:
        if _trading_today():
            await self._validated_call("bld_promoted", "enter_minute")

    async def _validated_bld_options(self) -> None:
        if _trading_today():
            await self._validated_call("bld_promoted", "trade_options")

    async def _validated_stx_entry(self) -> None:
        if _trading_today():
            await self._validated_call("opt_straddle_exp", "decide_and_enter")

    async def _validated_stx_stops(self) -> None:
        a = self._validated_agents().get("opt_straddle_exp")
        if a is not None and a.positions() and _trading_today():
            await self._validated_call("opt_straddle_exp", "check_stops")

    async def _validated_stx_exit(self) -> None:
        a = self._validated_agents().get("opt_straddle_exp")
        if a is not None and a.positions():
            await self._validated_call("opt_straddle_exp", "exit_due")

    async def _validated_reg_entry(self) -> None:
        if _trading_today():
            for n in REG_0920:
                await self._validated_call(n, "decide_and_enter")

    async def _validated_reg_stops(self) -> None:
        if not _trading_today():
            return
        for n in REG_STRADDLES:
            a = self._validated_agents().get(n)
            if a is not None and a.positions():
                await self._validated_call(n, "check_stops")

    async def _validated_stl_entry(self) -> None:
        if _trading_today():
            await self._validated_call("opt_straddle_late", "decide_and_enter")

    async def _validated_reg4_entry(self, name: str) -> None:
        if _trading_today():
            await self._validated_call(name, "decide_and_enter")

    async def _validated_nks_entry(self) -> None:
        if _trading_today():
            await asyncio.gather(*(self._validated_call(n, "decide_and_enter") for n in NK_STRANGLES))

    async def _validated_nks_stops(self) -> None:
        if not _trading_today():
            return
        for n in NK_STRANGLES:
            a = self._validated_agents().get(n)
            if a is not None and a.positions():
                await self._validated_call(n, "check_stops")

    async def _validated_nks_exit(self) -> None:
        for n in NK_STRANGLES:
            a = self._validated_agents().get(n)
            if a is not None and a.positions():
                await self._validated_call(n, "exit_due")

    async def _validated_st30_decide(self) -> None:
        if _trading_today():
            await self._validated_call("opt_st30_sell", "decide")

    async def _validated_st30_stops(self) -> None:
        a = self._validated_agents().get("opt_st30_sell")
        if a is not None and a.positions() and _trading_today():
            await self._validated_call("opt_st30_sell", "check_stops")

    async def _validated_st30_exit(self) -> None:
        a = self._validated_agents().get("opt_st30_sell")
        if a is not None and a.positions():
            await self._validated_call("opt_st30_sell", "exit_due")

    async def _validated_str_reentry(self) -> None:
        if _trading_today():
            await self._validated_call("opt_straddle_re", "reenter")

    async def _validated_reg_exit(self) -> None:
        for n in REG_STRADDLES:
            a = self._validated_agents().get(n)
            if a is not None and a.positions():
                await self._validated_call(n, "exit_due")

    async def _validated_wcfri_entry(self) -> None:
        if _trading_today():
            out = await self._validated_call("opt_wcfri", "decide_and_enter")
            await self._live_pilot_entry("opt_wcfri", out)

    async def _live_pilot_entry(self, name: str, out) -> None:
        """REAL MONEY (live_pilot.py, off by default): repeat the paper structure `name` has just opened with real
        orders. The agent's own (paper) entry is over when this runs; nothing here can change it."""
        try:
            import live_pilot
            if not live_pilot.wanted(name):
                return
            if not isinstance(out, dict) or not out.get("gid") or not out.get("opened"):
                # nothing to repeat: on a day an entry was due the owner hears why (once), never an order
                await asyncio.to_thread(live_pilot.no_paper_entry, name, out)
                return
            r = await asyncio.to_thread(live_pilot.mirror_entry, name, out["gid"])
            logger.info("[REAL] {}: {}", name, r)
        except Exception as exc:
            logger.exception("[REAL] {}: the real entry failed: {}", name, exc)

    async def _live_pilot_minute(self) -> None:
        if not _trading_today():
            return
        try:
            import live_pilot
            await asyncio.to_thread(live_pilot.minute)
        except Exception as exc:
            logger.exception("[REAL] the minute job failed: {}", exc)

    async def _validated_vrp_settle(self) -> None:
        # not gated on is_trading_day: an expiry's settlement is booked whenever its closes are available
        for n in OPTION_AGENTS:
            await self._validated_call(n, "settle_due")

    async def _validated_vrp_stops(self) -> None:
        # the loss limit of the hold-to-expiry structures: nothing unless a structure was opened with one
        if not _trading_today():
            return
        for n in OPTION_AGENTS:
            a = self._validated_agents().get(n)
            if a is not None and hasattr(a, "stop_groups") and a.stop_groups():
                await self._validated_call(n, "check_stops")

    async def _validated_vrp_mark(self) -> None:
        if _trading_today():
            for n in OPTION_AGENTS:
                await self._validated_call(n, "mark")

    def _pead_wanted(self) -> bool:
        a = self._validated_agents().get("pead_h60")
        return bool(a is not None and settings.trading_mode == "PAPER" and a.wanted())

    async def _validated_pead_evening(self) -> None:
        # not gated on is_trading_day: the agent works out the last complete session (and any it missed) itself
        await self._validated_call("pead_h60", "evening")

    async def _validated_pead_entry(self) -> None:
        if _trading_today():
            await self._validated_call("pead_h60", "enter_at_open")

    async def _validated_catch_up(self) -> None:
        """A process started after 08:55 lacks what the preflight prepared: the session store (refreshed when it
        misses the previous trading day) and the in-memory corporate-action calendar; then each agent's catch_up
        (serialised with the scheduled jobs by the agent's stage lock)."""
        from ist_clock import is_trading_day
        import validated_data as VD
        today = _now_ist().date()
        if is_trading_day(today):
            try:
                if not VD.store_fresh(today):
                    await asyncio.to_thread(VD.refresh_store)
            except Exception as exc:
                logger.error("[validated] catch-up store refresh failed: {}", exc)
            if not await VD.ensure_ca_calendar():
                logger.warning("[validated] catch-up: corporate-action calendar unavailable")
        for name in self._validated_agents():
            await self._validated_call(name, "catch_up", _now_ist())
        try:                                  # last: book-keeping must never delay a trading stage
            import ledger_errata
            await asyncio.to_thread(ledger_errata.apply)
        except Exception as exc:
            logger.error("[platform] ledger corrections failed: {}", exc)

    @staticmethod
    async def _price_check() -> None:
        """06:50: could the share prices booked yesterday have existed? A check only."""
        try:
            import price_check
            await asyncio.to_thread(price_check.run, _now_ist().date())
        except Exception as exc:
            logger.error("[platform] price check failed: {}", exc)

    async def _forward_test(self, stage: str) -> None:
        """One stage of the opening-auction forward test; the 09:20 stage builds the day's paper trades."""
        if not _trading_today():
            return
        try:
            import forward_test
            r = await asyncio.to_thread(forward_test.record, stage)
            # under VALIDATED_ONLY the auc_fade agent is the official record: no forward-test Telegram summary
            if stage == "exit" and r.get("net") and not getattr(settings, "validated_only", False):
                lines = "\n".join(f"{k}: {r['trades'][k]} trades, ₹{v:+,.0f}" for k, v in r["net"].items())
                await send_telegram(f"🧪 <b>Auction-fade forward test</b>\n{lines}")
        except Exception as exc:
            logger.error("[platform] forward test ({}) failed: {}", stage, exc)

    async def _shadow_registry(self) -> None:
        """Daily shadow-registry sync + evaluation (shadow_registry.daily_job re-checks the flag and PAPER)."""
        try:
            import shadow_registry
            await asyncio.to_thread(shadow_registry.daily_job)
        except Exception as exc:
            logger.error("[platform] shadow registry job failed: {}", exc)

    @staticmethod
    def _option_archiver_on() -> bool:
        try:
            import option_bar_archiver
            return option_bar_archiver.enabled()
        except Exception:
            return False

    async def _option_bar_archive(self) -> None:
        """Daily option / future minute-bar archive (option_bar_archiver.daily_job re-checks the flag)."""
        try:
            import option_bar_archiver
            await asyncio.to_thread(option_bar_archiver.daily_job)
        except Exception as exc:
            logger.error("[platform] option bar archive job failed: {}", exc)

    @staticmethod
    def _forward_lab_on() -> bool:
        try:
            import forward_lab
            return forward_lab.enabled()
        except Exception:
            return False

    async def _forward_lab(self) -> None:
        """Forward lab (forward_lab.daily_job re-checks the flag and PAPER; the engine runs in its own process).
        At most one Telegram summary per day, only with FORWARD_LAB_TELEGRAM=true."""
        try:
            import forward_lab
            await asyncio.to_thread(forward_lab.daily_job)
            if getattr(settings, "forward_lab_telegram", False):
                text = await asyncio.to_thread(forward_lab.telegram_once)
                if text:
                    await send_telegram(text)
        except Exception as exc:
            logger.error("[platform] forward lab job failed: {}", exc)

    async def _stock_quotes(self) -> None:
        import stock_quote_recorder
        await asyncio.to_thread(stock_quote_recorder.run_snapshot)

    async def _stock_quotes_summary(self) -> None:
        import stock_quote_recorder
        await asyncio.to_thread(stock_quote_recorder.run_summary)

    async def _index_quotes(self) -> None:
        import index_quote_recorder
        await asyncio.to_thread(index_quote_recorder.run_snapshot)

    async def _index_quotes_summary(self) -> None:
        import index_quote_recorder
        await asyncio.to_thread(index_quote_recorder.run_summary)

    async def _preopen(self) -> None:
        import preopen_recorder
        await asyncio.to_thread(preopen_recorder.run_snapshot)

    async def _preopen_summary(self) -> None:
        import preopen_recorder
        await asyncio.to_thread(preopen_recorder.run_summary)

    async def _batch10_study(self) -> None:
        await self._open_scalp_study("batch10")

    async def _open_scalp_study(self, study: str = "open_scalp") -> None:
        """A one-off study (open_scalp_job.run: own process, reads the minute store, no order)."""
        if getattr(self, "_builder_busy", False):
            logger.info("[{}] skipped: a builder run is going (next try after 16:20 IST)", study)
            return
        try:
            import open_scalp_job
            res = await asyncio.to_thread(open_scalp_job.run, study=study)
            if res.get("error"):
                logger.error("[{}] study failed: {}", study, res["error"])
            elif res.get("skipped"):
                logger.info("[{}] skipped: {}", study, res["skipped"])
            for line in res.get("lines") or []:
                logger.info("[{}] {}", study, line)
        except Exception as exc:
            logger.error("[{}] study job failed: {}", study, exc)

    @staticmethod
    def _builder_data_on() -> bool:
        try:
            import builder_data
            return builder_data.enabled()
        except Exception:
            return False

    async def _builder_nse(self) -> None:
        """Strategy-builder NSE archives (builder_data.nse_job re-checks the flag, PAPER and the PEAD window)."""
        try:
            import builder_data
            await asyncio.to_thread(builder_data.nse_job)
        except Exception as exc:
            logger.error("[platform] builder NSE job failed: {}", exc)

    async def _builder_minute(self) -> None:
        """Strategy-builder Kite minute backfill (builder_data.minute_job re-checks the flag and market hours)."""
        try:
            import builder_data
            await asyncio.to_thread(builder_data.minute_job)
        except Exception as exc:
            logger.error("[platform] builder minute job failed: {}", exc)

    @staticmethod
    def _builder_on() -> bool:
        try:
            import builder
            return builder.enabled()
        except Exception:
            return False

    @staticmethod
    def builder_resume_due(now) -> bool:
        """A start at `now` resumes the builder night: BUILDER_RESUME_ON_START on and `now` inside the night window
        (builder.night_window_open: 17:30 .. 06:45 IST, never market hours), and not past 06:30 (no time left for a
        batch)."""
        if not bool(getattr(settings, "builder_resume_on_start", True)):
            return False
        try:
            import builder
            m = now.hour * 60 + now.minute
            if not builder._trading_day(now.date()):          # builder/v30: a non-trading day has no window
                return bool(builder.night_window_open(now))
            return bool(builder.night_window_open(now)) and not (6 * 60 + 30 <= m < 17 * 60 + 30)
        except Exception:
            return False

    async def _builder_holiday(self) -> None:
        """builder/v30: the hourly start on a non-trading day (weekend, exchange holiday). Nothing on a trading day
        (its 17:30 / 02:30 starts cover the night) or while a run is going (quietly: no log line every hour)."""
        try:
            import builder
            if builder._trading_day(_now_ist().date()) or getattr(self, "_builder_busy", False):
                return
        except Exception:
            return
        await self._builder_nightly()

    async def _builder_nightly(self) -> None:
        """Strategy builder nightly batches (builder.nightly_job; every batch = builder.weekly_job, which re-checks
        the flag, PAPER and market hours; the evaluation runs in its own process). Never touches orders, agents or
        risk."""
        if getattr(self, "_builder_busy", False):
            logger.info("[builder] night start skipped: the earlier run is still going")
            return
        self._builder_busy = True
        try:
            import builder
            res = await asyncio.to_thread(builder.nightly_job_locked)
            night = (res or {}).get("night") or {}
            logger.info("[builder] night: {} batches {}{} — stopped: {}{} — undrawn {} of {}",
                        night.get("batches_run"), night.get("batches"),
                        f" (failed, skipped: {night['failed']})" if night.get("failed") else "",
                        night.get("stopped") or res.get("skipped"),
                        f" ({res.get('reason') or res.get('error')})" if res.get("reason") or res.get("error") else "",
                        (night.get("undrawn") or {}).get("undrawn"), (night.get("undrawn") or {}).get("total"))
            if night.get("pruned") or night.get("prune_error"):
                logger.info("[builder] pruned evaluated work files: {}{}", night.get("pruned"),
                            f" (error: {night['prune_error']})" if night.get("prune_error") else "")
            if night.get("results"):
                def _n(v):
                    return len(v) if isinstance(v, (list, tuple, dict)) else int(v or 0)
                rs = night["results"].values()
                logger.info("[builder] night results: discovery passers {}, validation passers {}, FINAL confirmed {},"
                            " proven {} {} — N {}", sum(_n(r.get("discovery_passers")) for r in rs),
                            sum(_n(r.get("validation_passers")) for r in rs),
                            sum(_n(r.get("final_confirmed")) for r in rs), len(night.get("proven") or []),
                            night.get("proven") or [], night.get("n_used"))
        except Exception as exc:
            logger.error("[platform] builder nightly job failed: {}", exc)
        finally:
            self._builder_busy = False

    async def _builder_forward(self) -> None:
        """builder/v1 forward family (builder_forward.run_pending_locked re-checks BUILDER_ENABLED and PAPER; the
        trade computation runs in its own process)."""
        try:
            import builder_forward
            res = await asyncio.to_thread(builder_forward.run_pending_locked)
            line, bad = builder_forward.summary(res or {})
            (logger.error if bad else logger.info)("[builder] forward run: {}", line)
            missing = await asyncio.to_thread(builder_forward.missing_plans)
            if missing and not (res or {}).get("skipped"):
                logger.error("[builder] forward run left no plan of today for {} (retry 08:00 / 08:35)",
                             ", ".join(missing))
        except Exception as exc:
            logger.error("[platform] builder forward job failed: {}", exc)

    async def _builder_forward_retry(self) -> None:
        """08:00 / 08:35: run the forward job again only when a family's plan of today is missing."""
        try:
            import builder, builder_forward
            if not builder.enabled():
                return
            missing = await asyncio.to_thread(builder_forward.missing_plans)
        except Exception as exc:
            logger.error("[platform] builder forward retry check failed: {}", exc)
            return
        if not missing:
            return
        logger.warning("[builder] forward plan of today missing for {}: running the forward job again",
                       ", ".join(missing))
        await self._builder_forward()

    async def _kite_login_at_startup(self) -> None:
        """Server (re)started on a trading day without a working token → log in now."""
        import kite_auto_login
        try:
            if await asyncio.to_thread(kite_auto_login.needed_now):
                await self._kite_token_refresh()
        except Exception as exc:
            logger.debug("[platform] startup Kite login check: {}", exc)

    async def _kite_token_refresh(self) -> None:
        import kite_auto_login
        if not kite_auto_login.credentials_ready():
            logger.info("[platform] Kite auto-login skipped: {} not set (log in from the dashboard)",
                        ", ".join(kite_auto_login.missing_credentials()))
            return
        if self._token_ok and await asyncio.to_thread(kite_auto_login.token_valid_today):
            return                                   # an earlier attempt today already succeeded
        logger.info("[platform] Kite daily login starting…")
        try:
            from kite_auto_login import refresh_kite_token_async
            token = await refresh_kite_token_async()
            self._token_ok = True
            await send_telegram(
                f"✅ <b>Kite token refreshed</b>\n"
                f"Token: <code>{token[:8]}…</code>\n"
                + ("Market opens in 25 minutes." if _now_ist().weekday() < 5 else "Weekend login (research/data only).")
            )
        except Exception as exc:
            self._token_ok = False
            logger.error("[platform] Kite token refresh failed: {}", exc)
            login_url = f"https://{settings.kite_redirect_url.split('/')[2]}/login" \
                        if settings.kite_redirect_url else "/login"
            await send_telegram(
                f"⚠️ <b>Kite auto-login failed</b>\n"
                f"Reason: {exc}\n\n"
                f"Renew manually before 09:15:\n{login_url}"
            )


platform_scheduler = PlatformScheduler()
