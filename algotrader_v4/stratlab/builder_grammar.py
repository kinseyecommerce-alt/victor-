"""
stratlab/builder_grammar.py — the GRAMMAR of the automatic strategy builder. Pure: no data, no returns.
Two frozen versions live side by side (a version is never edited, only added):
  bg1 (rule builder/v1)  agent x market type x signal block (+ its round parameters) x entry timing x exit rule x
                         instrument — the stock universe is implicit (minute grid: the 97 NIFTY-100 names; daily grid:
                         the point-in-time top 500)
  bg2 (rule builder/v2)  the same sentence x UNIVERSE (UNIVERSES below; a dimension of the draw):
                           NIFTY100  the 97 NIFTY-100 names of the lab (forward_test.UNIVERSE)
                           NIFTY200  NIFTY100 + the data layer's added NIFTY 200 names (the current NIFTY 200 list and
                                     the historical NIFTY 100 members still listed); on the minute grid only the added
                                     names with COMPLETE minute data over the candidate's whole split (engine rule)
                           TOP500    the point-in-time top 500 by traded value (daily-grid stock blocks only)
                           INDEX     NIFTY / BANKNIFTY instruments (no stock universe)
                         A bg2 sentence whose universe is the one bg1 used implicitly IS the bg1 sentence: it is never
                         drawn when its bg1 key was drawn (Candidate.v1_key); every other bg2 sentence is a NEW candidate
                         (e.g. the NIFTY200 versions of the two proven lab rules get no credit from their NIFTY-100 proof)
  bg3 (rule builder/v3)  bg2's sentences under the SIZE regime "c10" (Rs 10 lakh capital per agent): a sentence whose
                         trades the engine books at a size builder/v3 changed (size_regime(): every MIS stock sentence
                         of intraday / scalping, every stock sentence at futures costs = the futures agent's stock
                         sentences and the swing sentences that can go short; every options sentence, whose lots
                         now follow the capital) carries size "c10" and a NEW key (['bg3', ..., universe, 'c10']): it
                         can be drawn again and every draw is a new trial in N. A sentence whose size is unchanged
                         (swing long-only = CNC delivery at proportional fees; index futures at 1 real lot) IS its
                         bg2 sentence (same key, same JSON; through it its bg1 twin): never drawn again once that
                         key (or its bg1 twin) was drawn - its existing result IS its Rs 10 lakh result. The size
                         numbers live in the engine (stratlab/builder_engine.SIZE_TABLES, builder_options.OPTION_SIZES)
                         and in builder_rule_v3.json costs.size_rs.
Building blocks come from the lab's own data only (stratlab/datagen_features.py: opening auction gap / path, volume
shocks, index expiries, India VIX, delivery %, participant OI, the F&O ban list, futures OI quadrants, bulk / block
deals by client class, results timing, corporate actions) plus the NIFTY / VIX daily series. The DIRECTION of every
block is fixed by its economic story (written next to it); the builder never chooses a side from returns.

AGENTS (product, horizon)
  intraday  NIFTY-100 stocks, MIS, minute grid; entry at a decision minute of the session, exit by 15:15 (time exit,
            fixed stop + target incl. a 1:3 bracket, or a signal exit = a 1-minute close back through the session
            VWAP); signals = the minute blocks and the previous evening's end-of-day blocks
  scalping  NIFTY-100 stocks, MIS, 1-5-minute signals of the opening; exit <= 30 minutes after entry
  swing     stocks of the point-in-time top-500 universe, decided in the evening, entered at the next open; long = CNC
            delivery, short = stock futures (F&O names only); 2-60 sessions (time, bracket on daily high / low,
            signal = close through its 10-session mean, or the event's own date)
  options   NIFTY / BANKNIFTY options on REAL end-of-day prices (nsedata's option simulator: strike chosen on the
            previous session's chain, filled at the entry session's official close, expiry settlement at intrinsic)
  futures   NIFTY / BANKNIFTY futures (index spot stands in, as in the lab) and stock futures (cash price, futures
            costs): overnight / positional rules of both directions

MARKET TYPES (point-in-time, frozen; stratlab/builder_engine.market_types)
  RISING    NIFTY 50 close > its 50-session SMA and the SMA above its value 10 sessions earlier
  FALLING   close < SMA and the SMA below its value 10 sessions earlier
  SIDEWAYS  neither
  HIGH_VOL  India VIX close in the top quartile (>= 75th percentile) of its previous 252 sessions; overrides the three
A candidate trades only on sessions whose market type (known at its decision time) is its own.

THE DRAW (deterministic, no replacement across batches): each (agent, market type) cell's full grammar list is
ordered by sha256(<grammar version> | batch id | cell | candidate key); a batch takes, in that order, the first 20 whose
key (bg2: and whose bg1-equivalent key) was never drawn in an earlier batch and that is not a near-duplicate of one
already taken in this batch.
NEAR-DUPLICATE (fixed): same agent, market type, block, exit kind and instrument, and at most ONE other field of the
signature (each block parameter, the entry time, each exit parameter; bg2: also the universe) differs.
"""
from __future__ import annotations

import dataclasses
import hashlib
import itertools
import json
import re

GRAMMAR_V1 = "bg1"
GRAMMAR_V2 = "bg2"
GRAMMAR_V3 = "bg3"
GRAMMAR_V4 = "bg4"
GRAMMAR_V5 = "bg5"
GRAMMAR_V6 = "bg6"
GRAMMAR_V7 = "bg7"
GRAMMAR_V8 = "bg8"
GRAMMAR_V9 = "bg9"
GRAMMAR_V10 = "bg10"
GRAMMAR_V11 = "bg11"
GRAMMAR_V12 = "bg12"
GRAMMAR_V13 = "bg13"
GRAMMAR_V14 = "bg14"
GRAMMAR_V15 = "bg15"
GRAMMAR_V16 = "bg16"
GRAMMAR_V17 = "bg17"
GRAMMAR_V18 = "bg18"
GRAMMAR_V19 = "bg19"
GRAMMAR_V20 = "bg20"
GRAMMAR_V21 = "bg21"
GRAMMAR_V22 = "bg22"
GRAMMAR_V23 = "bg23"
GRAMMAR_V24 = "bg24"
GRAMMAR_V25 = "bg25"
GRAMMAR_V26 = "bg26"
GRAMMAR_V27 = "bg27"
GRAMMAR_V28 = "bg28"
GRAMMAR_V29 = "bg29"
GRAMMAR_V30 = "bg30"
GRAMMAR_V31 = "bg31"
VERSIONS = (GRAMMAR_V1, GRAMMAR_V2, GRAMMAR_V3, GRAMMAR_V4, GRAMMAR_V5, GRAMMAR_V6, GRAMMAR_V7, GRAMMAR_V8,
            GRAMMAR_V9, GRAMMAR_V10, GRAMMAR_V11, GRAMMAR_V12, GRAMMAR_V13, GRAMMAR_V14, GRAMMAR_V15,
            GRAMMAR_V16, GRAMMAR_V17, GRAMMAR_V18, GRAMMAR_V19, GRAMMAR_V20, GRAMMAR_V21, GRAMMAR_V22, GRAMMAR_V23,
            GRAMMAR_V24, GRAMMAR_V25, GRAMMAR_V26, GRAMMAR_V27, GRAMMAR_V28, GRAMMAR_V29, GRAMMAR_V30,
            GRAMMAR_V31)
GRAMMAR_VERSION = GRAMMAR_V31             # the current version (new batches); bg1 / bg2 / bg3 stay reproducible byte for byte
# bg4 (builder/v4, 25 Nov 2026): bg3 + TRAILING-STOP exits for every minute-grid stock sentence of intraday and scalping
#   trail / trail_min        a stop x % behind the best price since entry (long: the highest high; short: the lowest
#                            low), moved after each bar closes (never inside a bar)
#   trail_be / trail_be_min  a fixed stop x % from entry until the price has moved x % in favour, then the stop goes to
#                            the entry price (breakeven) and trails x % behind the best price
#   every trailing exit keeps the agent's hard time limit (intraday 15:15, scalping 30 minutes after entry)
TRAIL_KINDS = ("trail", "trail_min", "trail_be", "trail_be_min")
# bg5 (builder/v5, 26 Nov 2026): bg4 + ATR TRAILING-STOP exits for the same sentences: the trailing distance is
#   k x ATR(14) / previous close, ATR(14) = the mean true range of the 14 sessions before the entry day (session high /
#   low / close from the symbol's own 1-minute bars; special sessions skipped); a trade without 15 earlier sessions is
#   not taken. Fills exactly as the bg4 kinds (builder_engine.walk_session): trail_atr = trail, trail_be_atr =
#   trail_be, trail_atr_min = trail_min, trail_be_atr_min = trail_be_min, at that distance.
ATR_KINDS = ("trail_atr", "trail_atr_min", "trail_be_atr", "trail_be_atr_min")
ATR_BASE = {"trail_atr": "trail", "trail_atr_min": "trail_min", "trail_be_atr": "trail_be",
            "trail_be_atr_min": "trail_be_min"}
SIZE_LEGACY = ""                         # bg1 / bg2: Rs 1 lakh per stock trade
SIZE_C10 = "c10"                         # bg3: Rs 10 lakh capital per agent (builder_engine.SIZE_TABLES)
SIZE_TEXT = {SIZE_C10: "Rs 5 lakh per trade (Rs 10 lakh capital per agent)"}
OPTION_SIZE_TEXT = {SIZE_C10: ("lots from Rs 10 lakh capital: Rs 1 lakh of premium (long / debit) or of maximum loss "
                               "(iron condor), Rs 5 lakh of margin (naked strangle)")}
UNIVERSES = ("NIFTY100", "NIFTY200", "TOP500", "INDEX")
MINUTE_UNIVERSES = ("NIFTY100", "NIFTY200")
DAILY_UNIVERSES = ("TOP500", "NIFTY100", "NIFTY200")
UNIVERSE_TEXT = {"NIFTY100": "NIFTY 100 stocks (the lab's 97)",
                 "NIFTY200": "NIFTY 200 stocks (the 97 + the added NIFTY 200 names)",
                 "TOP500": "the point-in-time top-500 stocks", "INDEX": "index"}
AGENT_BN = "banknifty"          # builder/v27: the BANKNIFTY agent (index futures + options on BANK NIFTY's own signals)
AGENTS = ("intraday", "scalping", "swing", "options", "futures", AGENT_BN)
AGENTS_V1 = AGENTS[:5]          # the agents of bg1 .. bg26 (their grammars, fingerprints and draws never change)


def agents_of(version: str | None = None) -> tuple:
    """The agents a grammar version has: bg1 .. bg26 the first five, bg27 on (bg28 too) adds the BANKNIFTY agent."""
    version = version or GRAMMAR_VERSION
    return AGENTS if VERSIONS.index(version) >= VERSIONS.index(GRAMMAR_V27) else AGENTS_V1


def is_opt(c) -> bool:
    """An options sentence (the options agent's, and the BANKNIFTY agent's option sentences): product "opt"."""
    return c.product == "opt"
MARKET_TYPES = ("RISING", "FALLING", "SIDEWAYS", "HIGH_VOL")
PER_CELL = 20
BATCH_SIZE = len(AGENTS) * len(MARKET_TYPES) * PER_CELL          # 400

ENTRY_MIN = {"o0915": 555, "o0920": 560, "o0930": 570, "o0945": 585, "o1430": 870, "o1515": 915, "o1521": 921}
HHMM = {k: f"{v // 60:02d}:{v % 60:02d}" for k, v in ENTRY_MIN.items()}
# bg15: an extra 11:00 entry for the 30-minute opening-range block. Kept out of ENTRY_MIN (which the live agent
# fingerprints); the engine and the grammar's time-exit filter read ENTRY_ALL.
EXTRA_ENTRY_MIN = {"o1100": 660}
ENTRY_ALL = {**ENTRY_MIN, **EXTRA_ENTRY_MIN}
HHMM.update({k: f"{v // 60:02d}:{v % 60:02d}" for k, v in EXTRA_ENTRY_MIN.items()})


# ══════════════════════════════════════════════════════════════════════════
# signal blocks
# ══════════════════════════════════════════════════════════════════════════
@dataclasses.dataclass(frozen=True)
class Block:
    name: str
    grid: str                 # minute | daily | idx_daily | idx_minute | prev_eod (daily block read on the minute grid)
    fn: str                   # function in datagen_features or builder_engine (prefix "be:")
    params: tuple             # ((name, (values...)), ...) : the round grid
    ready: str                # minute grid: the earliest entry field (decision taken at the close of the bar before)
    side: str                 # the story's direction: long | short | with | against | neutral (options premium)
    story: str
    text: str                 # plain English template, {param} placeholders

    def combos(self):
        names = [p[0] for p in self.params]
        vals = [p[1] for p in self.params]
        for v in itertools.product(*vals) if vals else [()]:
            yield tuple(zip(names, v))


def _b(name, grid, fn, params, ready, side, story, text):
    return Block(name, grid, fn, tuple((k, tuple(v)) for k, v in params.items()), ready, side, story, text)


S_GAP = "Opening call-auction imbalances overshoot; the first five minutes tell information (continues) from imbalance."
S_VOL = "Abnormal volume is attention / news; attention-driven pressure moves prices and partly reverts."
S_DEL = ("Delivery % separates investors who take shares home from intraday speculators: a delivery-heavy move is "
         "informed and drifts; a delivery-light spike is churn and fades.")
S_OI = ("Futures OI tells new positions from closed ones: build-ups are new money (continue), short covering / long "
        "unwinding are forced closes (revert).")
S_BAN = ("The F&O ban forbids new positions until OI falls below 80 % of the limit: entry forces a crowded trade to "
         "unwind; exit re-opens speculation.")
S_DEALS = "Large bulk / block trades by a client class reveal who accumulates; block price pressure partly reverts."
S_RES = "Results move prices; under-reaction drifts, over-reaction reverts."
S_VIX = "A VIX spike is forced de-risking; the fear premium is paid to whoever supplies liquidity."
S_FII = "FIIs are the large, informed index-futures players; retail (Client) positioning is the contrarian side."
S_EXP = "Option writers' hedging and its unwinding around index expiries move the index."
S_CA = "Splits / bonuses draw retail attention to 'cheaper' shares before the ex-date."
S_PREM = "Option premium is richest after fear spikes; selling it collects the variance risk premium."

BLOCKS = [
    # ── minute grid (stocks) ──
    _b("gap_go", "minute", "r_gap_path", {"g": (0.01, 0.02, 0.03), "mode": ("go",)}, "o0920", "with", S_GAP,
       "the stock opens >= {g:%} away from yesterday's close and the first five minutes move further the same way"),
    _b("gap_rev", "minute", "r_gap_path", {"g": (0.01, 0.02, 0.03), "mode": ("revfollow",)}, "o0920", "against", S_GAP,
       "the stock opens >= {g:%} away from yesterday's close and the first five minutes move back against the gap"),
    _b("gap_fade", "minute", "r_gap_path", {"g": (0.01, 0.02, 0.03), "mode": ("fade_day",)}, "o0915", "against", S_GAP,
       "the stock opens >= {g:%} away from yesterday's close (call auction)"),
    _b("open5", "minute", "r_open5_shock", {"r": (0.01, 0.02), "mode": ("cont", "fade")}, "o0920", "mode", S_GAP,
       "no real gap but the first five minutes move >= {r:%} ({mode})"),
    _b("idio_gap", "minute", "r_idio_gap", {"g": (0.01, 0.02)}, "o0915", "against", S_GAP,
       "the stock gaps >= {g:%} against NIFTY 50's own opening gap"),
    _b("early_vol", "minute", "r_early_vol", {"k": (3.0, 5.0), "mode": ("cont", "fade")}, "o0945", "mode", S_VOL,
       "09:15-09:44 volume >= {k}x its 20-session mean with a >= 0.5 % move ({mode})"),
    _b("gap_volume", "minute", "r_gap_volume", {"mode": ("lowvol_fade", "hivol_go")}, "o0930", "mode", S_VOL,
       "a >= 2 % gap with first-15-minute volume {mode}"),
    _b("results_gap", "minute", "r_results_gap", {"g": (0.02, 0.04), "mode": ("cont", "fade")}, "o0915", "mode", S_RES,
       "results came out after yesterday's close and the stock gaps >= {g:%} ({mode})"),
    _b("lasthour_vol", "minute", "r_lasthour_vol", {"k": (3.0, 5.0), "mode": ("cont", "fade")}, "o1521", "mode", S_VOL,
       "last-hour volume >= {k}x normal with a >= 0.5 % last-hour move ({mode})"),
    _b("down_attention", "minute", "r_down_attention", {"mode": ("rev", "cont")}, "o1521", "mode", S_VOL,
       "volume >= 3x normal on a down day ({mode})"),
    _b("attention_swing", "minute", "r_attention_swing", {"day": ("up", "down")}, "o1521", "long", S_VOL,
       "volume >= 3x normal on an {day} day"),
    # ── daily grid (stocks), decided in the evening ──
    _b("deliv_up", "daily", "r_delivery_shock", {"pp": (15.0, 25.0), "day": ("up",)}, "", "long", S_DEL,
       "delivery % >= its 20-day mean + {pp:g} points on >= 2x volume and a >= 2 % up day"),
    _b("deliv_down", "daily", "r_delivery_shock", {"pp": (15.0, 25.0), "day": ("down",)}, "", "short", S_DEL,
       "delivery % >= its 20-day mean + {pp:g} points on >= 2x volume and a >= 2 % down day"),
    _b("low_deliv", "daily", "r_low_delivery_spike", {}, "", "against", S_DEL,
       "delivery % >= 15 points below normal on >= 3x volume and a >= 3 % move"),
    _b("deliv_trend", "daily", "r_delivery_trend", {}, "", "long", S_DEL,
       "5-day delivery % >= its 60-day mean + 10 points and a positive 20-day return"),
    _b("oi_long_buildup", "daily", "r_oi_quadrant", {"quad": ("long_buildup",), "thr": (0.10, 0.20)}, "", "long", S_OI,
       "price up >= 2 % and stock-futures OI up >= {thr:%} (long build-up)"),
    _b("oi_short_buildup", "daily", "r_oi_quadrant", {"quad": ("short_buildup",), "thr": (0.10, 0.20)}, "", "short",
       S_OI, "price down >= 2 % and stock-futures OI up >= {thr:%} (short build-up)"),
    _b("oi_short_covering", "daily", "r_oi_quadrant", {"quad": ("short_covering",), "thr": (0.10, 0.20)}, "", "short",
       S_OI, "price up >= 2 % and stock-futures OI down >= {thr:%} (short covering)"),
    _b("oi_long_unwinding", "daily", "r_oi_quadrant", {"quad": ("long_unwinding",), "thr": (0.10, 0.20)}, "", "long",
       S_OI, "price down >= 2 % and stock-futures OI down >= {thr:%} (long unwinding)"),
    _b("ban_entry_short", "daily", "r_ban", {"event": ("entry",), "side": (-1,)}, "", "short", S_BAN,
       "the stock enters the F&O ban list for the next session"),
    _b("ban_entry_long", "daily", "r_ban", {"event": ("entry",), "side": (1,)}, "", "long", S_BAN,
       "the stock enters the F&O ban list for the next session (rebound after the forced unwinding)"),
    _b("ban_exit_long", "daily", "r_ban", {"event": ("exit",), "side": (1,)}, "", "long", S_BAN,
       "the stock leaves the F&O ban list for the next session"),
    _b("ban_exit_short", "daily", "r_ban", {"event": ("exit",), "side": (-1,)}, "", "short", S_BAN,
       "the stock leaves the F&O ban list for the next session (speculation re-opens on the short side)"),
    _b("inst_buy", "daily", "r_deals", {"cls": ("inst",), "flow": ("buy",), "side": (1,)}, "", "long", S_DEALS,
       "institutions net-bought >= Rs 10 crore in bulk / block deals today"),
    _b("inst_sell_rev", "daily", "r_deals", {"cls": ("inst",), "flow": ("sell",), "side": (1,)}, "", "long", S_DEALS,
       "institutions net-sold >= Rs 10 crore in bulk / block deals today (block pressure reverts)"),
    _b("other_buy", "daily", "r_deals", {"cls": ("other",), "flow": ("buy",), "side": (1,)}, "", "long", S_DEALS,
       "other clients net-bought >= Rs 10 crore in bulk / block deals today"),
    _b("other_sell", "daily", "r_deals", {"cls": ("other",), "flow": ("sell",), "side": (-1,)}, "", "short", S_DEALS,
       "other clients net-sold >= Rs 10 crore in bulk / block deals today"),
    _b("results_up", "daily", "r_results_reaction", {"a": (0.04, 0.08), "mode": ("up",)}, "", "long", S_RES,
       "on its results reaction day the stock beats NIFTY by >= {a:%}"),
    _b("results_down", "daily", "r_results_reaction", {"a": (0.04, 0.08), "mode": ("down",)}, "", "short", S_RES,
       "on its results reaction day the stock lags NIFTY by >= {a:%}"),
    _b("results_fade", "daily", "r_results_reaction", {"a": (0.08,), "mode": ("fade",)}, "", "against", S_RES,
       "on its results reaction day the stock moves >= {a:%} against NIFTY (over-reaction)"),
    _b("vix_spike_losers", "daily", "r_vix_spike_losers", {"x": (0.10, 0.15)}, "", "long", S_VIX,
       "India VIX rises >= {x:%} today: the day's biggest losers"),
    _b("vix_high_losers", "daily", "r_vix_high_losers", {}, "", "long", S_VIX,
       "India VIX is in the top decile of its last year and the stock fell >= 5 % in 5 sessions"),
    _b("vol_shock", "daily", "be:r_vol_shock", {"k": (3.0, 5.0), "day": ("up", "down")}, "", "day", S_VOL,
       "volume >= {k}x its 20-day mean on a >= 2 % {day} day"),
    _b("split_runup", "daily", "r_split_bonus", {"mode": ("runup",)}, "", "long", S_CA,
       "a split / bonus became known today (hold to the session before the ex-date)"),
    # ── index blocks ──
    _b("fii_flow", "idx_daily", "r_fii_flow", {"z": (1.0, 1.5)}, "", "with", S_FII,
       "FIIs' net index-futures position changes by >= {z} standard deviations today"),
    _b("client_contra", "idx_daily", "r_client_contrarian", {}, "", "against", S_FII,
       "retail (Client) index-futures long share is in the top / bottom decile of its last year"),
    _b("vix_high_index", "idx_daily", "r_vix_high_index", {}, "", "long", S_VIX,
       "India VIX is in the top decile of its last year"),
    _b("vix_spike_index", "idx_daily", "be:r_vix_spike_index", {"x": (0.10, 0.15)}, "", "long", S_VIX,
       "India VIX rises >= {x:%} today"),
    _b("nifty_drop", "idx_daily", "be:r_nifty_move", {"x": (0.015, 0.025), "mode": ("rebound",)}, "", "against",
       S_VIX, "NIFTY 50 falls >= {x:%} today"),
    _b("expiry", "idx_minute", "r_expiry", {"when": ("on", "pre"), "side": (1, -1)}, "o1521", "side", S_EXP,
       "{when} the index's weekly / monthly expiry session"),
    _b("idx_gap", "idx_minute", "be:r_index_gap", {"g": (0.005, 0.01), "mode": ("fade", "go")}, "o0915", "mode",
       S_GAP, "the index opens >= {g:%} away from yesterday's close ({mode})"),
]
S_PRICE = ("Price-history anomalies documented in many markets: one-week extremes revert (liquidity providers are "
           "paid to absorb over-reaction); 52-week highs and 12-1 month winners keep drifting (anchoring, slow "
           "diffusion of news); trend crosses and range breakouts on volume continue (time-series momentum).")
# builder/v6 (bg6): NEW daily stock blocks. Kept OUT of BLOCKS so bg1 .. bg5 stay byte for byte; their sentences are
# generated by the same bg1 -> bg2 -> bg3 rules (swing: every exit; futures: the short-side blocks) and appended.
BLOCKS_BG6 = [
    _b("st_rev_losers", "daily", "be:r_st_reversal", {"x": (0.08, 0.12), "mode": ("losers",)}, "", "long", S_PRICE,
       "the stock fell >= {x:%} over the last 5 sessions (one-week loser)"),
    _b("st_rev_winners", "daily", "be:r_st_reversal", {"x": (0.08, 0.12), "mode": ("winners",)}, "", "short", S_PRICE,
       "the stock rose >= {x:%} over the last 5 sessions (one-week winner)"),
    _b("high52", "daily", "be:r_high52", {"x": (0.01, 0.03)}, "", "long", S_PRICE,
       "the stock closes within {x:%} of its 52-week closing high"),
    _b("mom12_1", "daily", "be:r_mom12_1", {"m": (0.5, 1.0)}, "", "long", S_PRICE,
       "the stock rose >= {m:%} from 12 months to 1 month ago (12-1 momentum)"),
    _b("ma200_up", "daily", "be:r_ma200", {"k": (1.0, 2.0), "mode": ("up",)}, "", "long", S_PRICE,
       "the stock closes above its 200-day average after closing below it, on >= {k}x its 20-day volume"),
    _b("ma200_down", "daily", "be:r_ma200", {"k": (1.0, 2.0), "mode": ("down",)}, "", "short", S_PRICE,
       "the stock closes below its 200-day average after closing above it, on >= {k}x its 20-day volume"),
    _b("breakout20", "daily", "be:r_breakout20", {"k": (1.5, 2.5), "mode": ("up",)}, "", "long", S_PRICE,
       "the stock closes above its 20-day high on >= {k}x its 20-day volume"),
    _b("breakdown20", "daily", "be:r_breakout20", {"k": (1.5, 2.5), "mode": ("down",)}, "", "short", S_PRICE,
       "the stock closes below its 20-day low on >= {k}x its 20-day volume"),
]
S_MR = ("Short-term over-reaction inside a long-term uptrend reverts (RSI(2) / internal bar strength / down-streak "
        "dips above the 200-day mean); a volatility contraction or a gap that holds through the session resolves in "
        "its direction.")
# builder/v7 (bg7): NEW daily stock blocks, buy and sell side (swing longs in CNC, shorts in stock futures; the
# futures agent takes the sell-side ones): tradeable live in PAPER by bld_promoted the day they pass. Kept out of BLOCKS / BLOCKS_BG6 so every earlier grammar stays byte for byte.
BLOCKS_BG7 = [
    _b("rsi2_dip", "daily", "be:r_rsi2_dip", {"thr": (5.0, 10.0)}, "", "long", S_MR,
       "RSI(2) <= {thr} while the stock closes above its 200-day average"),
    _b("ibs_low", "daily", "be:r_ibs_low", {"x": (0.1, 0.2)}, "", "long", S_MR,
       "the stock closes in the bottom {x:%} of its day's range while above its 200-day average"),
    _b("down_streak", "daily", "be:r_down_streak", {"n": (3, 4)}, "", "long", S_MR,
       "{n} lower closes in a row while the stock is above its 200-day average"),
    _b("nr7_up", "daily", "be:r_nr7_up", {"p": (0.5, 0.75)}, "", "long", S_MR,
       "the narrowest day of the last 7 (NR7) with the close in the top part of the range (>= {p:%})"),
    _b("gap_up_hold", "daily", "be:r_gap_up_hold", {"g": (0.03, 0.05)}, "", "long", S_MR,
       "the stock opens >= {g:%} above yesterday's close and closes at or above its open"),
    # the SELL side: mirror images (swing shorts in stock futures; also the futures agent's short-side rule)
    _b("rsi2_spike", "daily", "be:r_rsi2_spike", {"thr": (5.0, 10.0)}, "", "short", S_MR,
       "RSI(2) >= 100 - {thr} while the stock closes below its 200-day average"),
    _b("ibs_high", "daily", "be:r_ibs_high", {"x": (0.1, 0.2)}, "", "short", S_MR,
       "the stock closes in the top {x:%} of its day's range while below its 200-day average"),
    _b("up_streak", "daily", "be:r_up_streak", {"n": (3, 4)}, "", "short", S_MR,
       "{n} higher closes in a row while the stock is below its 200-day average"),
    _b("nr7_down", "daily", "be:r_nr7_down", {"p": (0.5, 0.75)}, "", "short", S_MR,
       "the narrowest day of the last 7 (NR7) with the close in the bottom part of the range"),
    _b("gap_down_hold", "daily", "be:r_gap_down_hold", {"g": (0.03, 0.05)}, "", "short", S_MR,
       "the stock opens >= {g:%} below yesterday's close and closes at or below its open"),
]
S_IDX = ("Index-level versions of the same effects: short-term index over-reaction inside its trend reverts, trend "
         "crosses / breakouts and a gap that holds continue, month-end / month-start flows lift the index, a VIX drop "
         "is fear unwinding.")
S_MOM = ("Intraday momentum: the market's move over the day so far predicts the last hour, as late traders and "
         "hedgers trade in the same direction (Gao, Han, Li and Zhou 2018).")
# bg7 index blocks (options and index futures, NIFTY / BANKNIFTY on NIFTY 50's signal) and the 14:30 intraday
# momentum block (intraday / scalping); plus every bg6 / bg7 daily stock block traded INTRADAY the next morning.
BLOCKS_BG7_IDX = [
    _b("idx_rsi2_dip", "idx_daily", "be:r_idx_rsi2", {"thr": (5.0, 10.0), "mode": ("dip",)}, "", "long", S_IDX,
       "NIFTY 50's RSI(2) <= {thr} while it closes above its 200-day average"),
    _b("idx_rsi2_spike", "idx_daily", "be:r_idx_rsi2", {"thr": (5.0, 10.0), "mode": ("spike",)}, "", "short", S_IDX,
       "NIFTY 50's RSI(2) >= 100 - {thr} while it closes below its 200-day average"),
    _b("idx_down_streak", "idx_daily", "be:r_idx_streak", {"n": (3, 4), "mode": ("down",)}, "", "long", S_IDX,
       "NIFTY 50 closes lower {n} days in a row while above its 200-day average"),
    _b("idx_up_streak", "idx_daily", "be:r_idx_streak", {"n": (3, 4), "mode": ("up",)}, "", "short", S_IDX,
       "NIFTY 50 closes higher {n} days in a row while below its 200-day average"),
    _b("idx_tom", "idx_daily", "be:r_idx_tom", {}, "", "long", S_IDX,
       "today is the last session of the month (turn of the month)"),
    _b("idx_ma200_up", "idx_daily", "be:r_idx_ma200", {"mode": ("up",)}, "", "long", S_IDX,
       "NIFTY 50 closes above its 200-day average after closing below it"),
    _b("idx_ma200_down", "idx_daily", "be:r_idx_ma200", {"mode": ("down",)}, "", "short", S_IDX,
       "NIFTY 50 closes below its 200-day average after closing above it"),
    _b("idx_breakout", "idx_daily", "be:r_idx_breakout", {"mode": ("up",)}, "", "long", S_IDX,
       "NIFTY 50 closes above its highest close of the last 20 sessions"),
    _b("idx_breakdown", "idx_daily", "be:r_idx_breakout", {"mode": ("down",)}, "", "short", S_IDX,
       "NIFTY 50 closes below its lowest close of the last 20 sessions"),
    _b("idx_gap_up_hold", "idx_daily", "be:r_idx_gap_hold", {"g": (0.005, 0.01), "mode": ("up",)}, "", "long", S_IDX,
       "NIFTY 50 opens >= {g:%} up and closes at or above its open"),
    _b("idx_gap_down_hold", "idx_daily", "be:r_idx_gap_hold", {"g": (0.005, 0.01), "mode": ("down",)}, "", "short",
       S_IDX, "NIFTY 50 opens >= {g:%} down and closes at or below its open"),
    _b("vix_drop", "idx_daily", "be:r_vix_drop", {"x": (0.10, 0.15)}, "", "long", S_IDX,
       "India VIX falls >= {x:%} today"),
]
BLOCKS_BG7_MIN = [
    _b("halfhour_mom", "minute", "be:r_halfhour_mom", {"x": (0.005, 0.01), "src": ("open30", "day")}, "o1430", "with",
       S_MOM, "the stock is >= {x:%} away from yesterday's close at {src} (open30 = 09:44, day = 14:29)"),
]
S_EVT = ("Scheduled corporate events draw attention and demand before they happen: stocks earn a premium in the days "
         "before a results announcement (Frazzini and Lamont 2007) and are bid up before a sizeable dividend's ex-date.")
# builder/v8 (bg8): scheduled-event blocks (swing CNC longs: tradeable live by bld_promoted the day they pass)
BLOCKS_BG8 = [
    _b("pre_results", "daily", "be:r_pre_results", {"lead": (5, 10)}, "", "long", S_EVT,
       "a results board meeting is at most {lead} weekdays away (notice public by today's close)"),
    _b("div_runup", "daily", "be:r_div_runup", {"y": (0.01, 0.02)}, "", "long", S_EVT,
       "a dividend of at least {y:%} of the price is known and the ex-date is 6 weekdays away"),
]
S_PAIR = ("Statistical arbitrage: two stocks that have moved together for a year are tied by common business drivers; "
          "when the gap between them stretches to an unusual width it tends to close (Gatev, Goetzmann and Rouwenhorst "
          "2006): the laggard catches up, the leader gives back.")
S_VRP = ("The volatility risk premium: option buyers pay for insurance, so implied volatility (India VIX) usually sits "
         "above the volatility that is then realised; selling premium when the gap is unusually wide collects it.")
# builder/v9 (bg9): pairs reversion (swing both sides, futures-agent sell side) and the volatility risk premium
# (options, neutral structures). Kept out of every earlier list so bg1 .. bg8 stay byte for byte.
BLOCKS_BG9 = [
    _b("pair_laggard", "daily", "be:r_pair_rev", {"z": (2.0, 2.5), "mode": ("laggard",)}, "", "long", S_PAIR,
       "the stock's log-price gap to its most correlated peer (250 sessions, chosen monthly) is <= -{z} standard "
       "deviations of its last 60 sessions (laggard)"),
    _b("pair_leader", "daily", "be:r_pair_rev", {"z": (2.0, 2.5), "mode": ("leader",)}, "", "short", S_PAIR,
       "the stock's log-price gap to its most correlated peer (250 sessions, chosen monthly) is >= {z} standard "
       "deviations of its last 60 sessions (leader)"),
]
BLOCKS_BG9_IDX = [
    _b("vrp_rich", "idx_daily", "be:r_vrp_rich", {"s": (3.0, 6.0), "lvl": ("any", "high")}, "", "long", S_VRP,
       "India VIX is >= {s} points above NIFTY 50's 20-session realised volatility ({lvl}: high = VIX also in the "
       "top half of its last 252 sessions)"),
]
S_REL = ("Relative opening strength: a stock that beats or lags the index over the first half hour carries "
         "stock-specific order flow that continues (informed trading) or over-shoots and reverts (liquidity demand).")
S_ON = ("Overnight vs intraday returns are a tug of war between investor clienteles (Lou, Polk and Skouras 2019): "
        "stocks whose gains come overnight keep earning them; a recent extreme one-day jump marks a lottery-like "
        "stock that investors over-pay for and that under-performs (Bali, Cakici and Whitelaw 2011).")
# builder/v10 (bg10): relative opening strength (intraday / scalping) and two daily return-anatomy blocks (swing,
# futures sell side, intraday next morning). Kept out of every earlier list so bg1 .. bg9 stay byte for byte.
BLOCKS_BG10 = [
    _b("overnight_mom", "daily", "be:r_overnight_mom", {"x": (0.03, 0.06), "mode": ("tug", "any")}, "", "long", S_ON,
       "the last 20 sessions' overnight (close -> open) returns sum to >= {x:%} ({mode}: tug = while the intraday "
       "returns sum to <= 0)"),
    _b("max_lottery", "daily", "be:r_max_lottery", {"x": (0.08, 0.12)}, "", "short", S_ON,
       "the stock's largest one-day return of the last 21 sessions is >= {x:%} (lottery-like)"),
]
BLOCKS_BG10_MIN = [
    _b("rel_open30", "minute", "be:r_rel_open30", {"x": (0.005, 0.01), "mode": ("cont", "fade")}, "o0945", "mode",
       S_REL, "the stock's 09:15-09:44 return beats or lags NIFTY 50's by >= {x:%} ({mode} from 09:45)"),
]
BLOCK = {b.name: b for b in BLOCKS + BLOCKS_BG6 + BLOCKS_BG7 + BLOCKS_BG7_IDX + BLOCKS_BG7_MIN + BLOCKS_BG8
         + BLOCKS_BG9 + BLOCKS_BG9_IDX + BLOCKS_BG10 + BLOCKS_BG10_MIN}
BG10_BLOCKS = frozenset(b.name for b in BLOCKS_BG10 + BLOCKS_BG10_MIN)
S_TA = ("Classic chart indicators widely used by Indian retail and algo traders (EMA crossovers, MACD, Supertrend, "
        "Bollinger bands): trend followers say a cross / flip starts a move that continues; Bollinger reversion says a "
        "band breach inside the long-term trend over-shoots. Included because they are popular, judged by the same "
        "gates as every other sentence: no published result is relied on.")
# builder/v12 (bg12): the classic indicators, both sides (swing, futures both sides, intraday the next morning).
BLOCKS_BG12 = [
    _b("ema_cross_up", "daily", "be:r_ema_cross", {"pair": ("10_30", "20_50"), "mode": ("up",)}, "", "long", S_TA,
       "EMA({pair}) fast crosses above slow today"),
    _b("ema_cross_down", "daily", "be:r_ema_cross", {"pair": ("10_30", "20_50"), "mode": ("down",)}, "", "short", S_TA,
       "EMA({pair}) fast crosses below slow today"),
    _b("macd_up", "daily", "be:r_macd_cross", {"zero": ("any", "trend"), "mode": ("up",)}, "", "long", S_TA,
       "MACD(12, 26) crosses above its 9-day signal today ({zero}: trend = MACD above zero)"),
    _b("macd_down", "daily", "be:r_macd_cross", {"zero": ("any", "trend"), "mode": ("down",)}, "", "short", S_TA,
       "MACD(12, 26) crosses below its 9-day signal today ({zero}: trend = MACD below zero)"),
    _b("supertrend_up", "daily", "be:r_supertrend", {"m": (2.0, 3.0), "mode": ("up",)}, "", "long", S_TA,
       "Supertrend(10, {m}) flips up today"),
    _b("supertrend_down", "daily", "be:r_supertrend", {"m": (2.0, 3.0), "mode": ("down",)}, "", "short", S_TA,
       "Supertrend(10, {m}) flips down today"),
    _b("boll_lower", "daily", "be:r_bollinger", {"k": (2.0, 2.5), "mode": ("lower",)}, "", "long", S_TA,
       "the close is below the lower Bollinger band (20, {k}) while above the 200-day average"),
    _b("boll_upper", "daily", "be:r_bollinger", {"k": (2.0, 2.5), "mode": ("upper",)}, "", "short", S_TA,
       "the close is above the upper Bollinger band (20, {k}) while below the 200-day average"),
]
BG12_BLOCKS = frozenset(b.name for b in BLOCKS_BG12)
BLOCK.update({b.name: b for b in BLOCKS_BG12})
S_IDXTREND = ("Index trend rules: an EMA cross or MACD turn on NIFTY starts a move that continues; time-series momentum "
              "(Moskowitz, Ooi and Pedersen 2012): an index whose 3 / 6 / 12-month return turns up keeps rising for "
              "weeks, and one that turns down keeps falling.")
# builder/v14 (bg14): index-futures trend rules for the futures agent (NIFTY / BANKNIFTY on NIFTY 50's daily close)
BLOCKS_BG14 = [
    _b("idx_ema_up", "idx_daily", "be:r_idx_ema_cross", {"pair": ("10_30", "20_50"), "mode": ("up",)}, "", "long",
       S_IDXTREND, "NIFTY 50's EMA({pair}) fast crosses above slow today"),
    _b("idx_ema_down", "idx_daily", "be:r_idx_ema_cross", {"pair": ("10_30", "20_50"), "mode": ("down",)}, "",
       "short", S_IDXTREND, "NIFTY 50's EMA({pair}) fast crosses below slow today"),
    _b("idx_macd_up", "idx_daily", "be:r_idx_macd", {"zero": ("any", "trend"), "mode": ("up",)}, "", "long",
       S_IDXTREND, "NIFTY 50's MACD(12, 26) crosses above its 9-day signal today ({zero})"),
    _b("idx_macd_down", "idx_daily", "be:r_idx_macd", {"zero": ("any", "trend"), "mode": ("down",)}, "", "short",
       S_IDXTREND, "NIFTY 50's MACD(12, 26) crosses below its 9-day signal today ({zero})"),
    _b("idx_tsmom_up", "idx_daily", "be:r_idx_tsmom", {"L": (63, 126, 252), "mode": ("up",), "vol": ("any", "calm")},
       "", "long", S_IDXTREND, "NIFTY 50's {L}-session return turns positive today ({vol}: calm = VIX below its 80th pct)"),
    _b("idx_tsmom_down", "idx_daily", "be:r_idx_tsmom", {"L": (63, 126, 252), "mode": ("down",), "vol": ("any", "calm")},
       "", "short", S_IDXTREND, "NIFTY 50's {L}-session return turns negative today ({vol}: calm = VIX below its 80th pct)"),
]
BG14_BLOCKS = frozenset(b.name for b in BLOCKS_BG14)
BLOCK.update({b.name: b for b in BLOCKS_BG14})
TSMOM_EXITS = [("hold", 20), ("hold", 40), ("hold", 60), ("signal_d", "sma10", 60)]
S_ORB = ("The opening range (the first 15 / 30 minutes' high and low) is where overnight orders clear; a break of it "
         "on the stock's own momentum continues (the most common Indian intraday rule) or, when it fails, reverts. "
         "VWAP is the session's fair price: a stock stretched far from it either keeps running (informed flow) or "
         "snaps back (liquidity demand).")
# builder/v15 (bg15): opening-range breakout and VWAP-deviation blocks (minute grid; intraday + scalping) on the
# optional minute fields datagen_features.EXTRA_MIN_FIELDS
BLOCKS_BG15 = [
    _b("orb15", "minute", "be:r_orb", {"rng": ("15",), "buf": (0.0, 0.002), "mode": ("cont", "fade")}, "o0945",
       "mode", S_ORB, "the 09:44 close is beyond the 09:15-09:29 range by >= {buf:%} ({mode} from 09:45)"),
    _b("orb30", "minute", "be:r_orb", {"rng": ("30",), "buf": (0.0, 0.002), "mode": ("cont", "fade")}, "o1100",
       "mode", S_ORB, "the 10:59 close is beyond the 09:15-09:44 range by >= {buf:%} ({mode} from 11:00)"),
    _b("vwap_dev", "minute", "be:r_vwap_dev", {"x": (0.005, 0.01), "mode": ("cont", "fade")}, "o0945", "mode", S_ORB,
       "the 09:44 close is >= {x:%} away from the 09:15-09:44 VWAP ({mode} from 09:45)"),
]
BG15_BLOCKS = frozenset(b.name for b in BLOCKS_BG15)
BLOCK.update({b.name: b for b in BLOCKS_BG15})
S_TA2 = ("More of the classic indicators found in public Indian algo-trading repositories (Donchian / Turtle channel "
         "breakouts, Stochastic, CCI, ADX / DI, Keltner channels, inside-bar breakouts, the narrow central pivot "
         "range): trend followers say a break / cross starts a move that continues, the oscillators say an extreme "
         "turning back reverts. Included because they are popular, judged by the same gates as every other sentence: "
         "no published result is relied on.")
# builder/v16 (bg16): more classic indicators, both sides (swing, futures both sides, intraday the next morning).
BLOCKS_BG16 = [
    _b("donchian_up", "daily", "be:r_donchian", {"n": (20, 55), "mode": ("up",)}, "", "long", S_TA2,
       "the close is above the highest high of the previous {n} sessions"),
    _b("donchian_down", "daily", "be:r_donchian", {"n": (20, 55), "mode": ("down",)}, "", "short", S_TA2,
       "the close is below the lowest low of the previous {n} sessions"),
    _b("stoch_up", "daily", "be:r_stoch", {"lvl": (20.0, 30.0), "mode": ("up",)}, "", "long", S_TA2,
       "Stochastic(14, 3, 3) %K crosses above %D at or below {lvl}"),
    _b("stoch_down", "daily", "be:r_stoch", {"lvl": (20.0, 30.0), "mode": ("down",)}, "", "short", S_TA2,
       "Stochastic(14, 3, 3) %K crosses below %D at or above 100 - {lvl}"),
    _b("cci_up", "daily", "be:r_cci", {"thr": (100.0, 200.0), "mode": ("up",)}, "", "long", S_TA2,
       "CCI(20) crosses back above -{thr} today"),
    _b("cci_down", "daily", "be:r_cci", {"thr": (100.0, 200.0), "mode": ("down",)}, "", "short", S_TA2,
       "CCI(20) crosses back below +{thr} today"),
    _b("adx_di_up", "daily", "be:r_adx_di", {"adx": (20.0, 25.0), "mode": ("up",)}, "", "long", S_TA2,
       "+DI crosses above -DI today while ADX(14) >= {adx}"),
    _b("adx_di_down", "daily", "be:r_adx_di", {"adx": (20.0, 25.0), "mode": ("down",)}, "", "short", S_TA2,
       "-DI crosses above +DI today while ADX(14) >= {adx}"),
    _b("keltner_up", "daily", "be:r_keltner", {"m": (1.5, 2.0), "mode": ("up",)}, "", "long", S_TA2,
       "the close breaks above EMA(20) + {m} x ATR(10) today"),
    _b("keltner_down", "daily", "be:r_keltner", {"m": (1.5, 2.0), "mode": ("down",)}, "", "short", S_TA2,
       "the close breaks below EMA(20) - {m} x ATR(10) today"),
    _b("inside_bar_up", "daily", "be:r_inside_bar", {"trend": ("any", "ma50"), "mode": ("up",)}, "", "long", S_TA2,
       "after an inside bar the close breaks the mother bar's high (trend {trend})"),
    _b("inside_bar_down", "daily", "be:r_inside_bar", {"trend": ("any", "ma50"), "mode": ("down",)}, "", "short",
       S_TA2, "after an inside bar the close breaks the mother bar's low (trend {trend})"),
    _b("cpr_narrow_up", "daily", "be:r_cpr_narrow", {"x": (0.001, 0.0025), "mode": ("up",)}, "", "long", S_TA2,
       "the next session's central pivot range is <= {x:%} wide and the close is above it"),
    _b("cpr_narrow_down", "daily", "be:r_cpr_narrow", {"x": (0.001, 0.0025), "mode": ("down",)}, "", "short", S_TA2,
       "the next session's central pivot range is <= {x:%} wide and the close is below it"),
]
BG16_BLOCKS = frozenset(b.name for b in BLOCKS_BG16)
BLOCK.update({b.name: b for b in BLOCKS_BG16})
S_OPEN2 = ("The first minutes after the open carry the overnight order flow: a stock that outruns or lags NIFTY 50 in "
           "the first 5 / 15 minutes, or moves sharply without a gap, either keeps going (informed flow) or snaps "
           "back (liquidity demand) - the shorter windows of bg10's rel_open30 and datagen's open5 shock.")
S_TA3 = ("Williams %R, an oscillator common in public Indian algo repositories: an extreme reading inside the long-term "
         "trend over-shoots and reverts. Included because it is popular; no published result is relied on.")
S_IDX2 = ("More NIFTY 50 rules from public repositories: RSI(14) leaving oversold / overbought, a Bollinger band "
          "breach against the 200-day trend, and long (55 / 100-session) close breakouts.")
# builder/v17 (bg17): something new for EVERY agent.
BLOCKS_BG17 = [   # daily stock: swing, futures (both sides), intraday next morning (bg12's layout)
    _b("willr_low", "daily", "be:r_willr", {"thr": (5.0, 10.0), "mode": ("low",)}, "", "long", S_TA3,
       "Williams %R(14) <= -100 + {thr} while the close is above its 200-day average"),
    _b("willr_high", "daily", "be:r_willr", {"thr": (5.0, 10.0), "mode": ("high",)}, "", "short", S_TA3,
       "Williams %R(14) >= -{thr} while the close is below its 200-day average"),
]
BLOCKS_BG17_MIN = [   # minute: intraday + scalping from each block's ready time (bg15's layout)
    _b("rel_open5", "minute", "be:r_rel_open", {"win": ("5",), "x": (0.003, 0.006), "mode": ("cont", "fade")},
       "o0920", "mode", S_OPEN2, "the stock's 09:15-09:19 return beats or lags NIFTY 50's by >= {x:%} ({mode} from 09:20)"),
    _b("rel_open15", "minute", "be:r_rel_open", {"win": ("15",), "x": (0.005, 0.01), "mode": ("cont", "fade")},
       "o0930", "mode", S_OPEN2, "the stock's 09:15-09:29 return beats or lags NIFTY 50's by >= {x:%} ({mode} from 09:30)"),
    _b("open15", "minute", "be:r_open15", {"r": (0.01, 0.02), "mode": ("cont", "fade")}, "o0930", "mode", S_OPEN2,
       "no real gap but the first 15 minutes move >= {r:%} ({mode} from 09:30)"),
]
BLOCKS_BG17_IDX = [   # NIFTY 50 daily: options (directional structures) + index futures
    _b("idx_rsi14_up", "idx_daily", "be:r_idx_rsi14", {"lvl": (25.0, 30.0), "mode": ("up",)}, "", "long", S_IDX2,
       "NIFTY 50's RSI(14) crosses back above {lvl} today"),
    _b("idx_rsi14_down", "idx_daily", "be:r_idx_rsi14", {"lvl": (25.0, 30.0), "mode": ("down",)}, "", "short", S_IDX2,
       "NIFTY 50's RSI(14) crosses back below 100 - {lvl} today"),
    _b("idx_boll_low", "idx_daily", "be:r_idx_boll", {"k": (2.0, 2.5), "mode": ("low",)}, "", "long", S_IDX2,
       "NIFTY 50 closes below its lower Bollinger band (20, {k}) while above its 200-day average"),
    _b("idx_boll_high", "idx_daily", "be:r_idx_boll", {"k": (2.0, 2.5), "mode": ("high",)}, "", "short", S_IDX2,
       "NIFTY 50 closes above its upper Bollinger band (20, {k}) while below its 200-day average"),
    _b("idx_donchian_up", "idx_daily", "be:r_idx_donchian", {"n": (55, 100), "mode": ("up",)}, "", "long", S_IDX2,
       "NIFTY 50 closes above its highest close of the previous {n} sessions"),
    _b("idx_donchian_down", "idx_daily", "be:r_idx_donchian", {"n": (55, 100), "mode": ("down",)}, "", "short",
       S_IDX2, "NIFTY 50 closes below its lowest close of the previous {n} sessions"),
]
BG17_BLOCKS = frozenset(b.name for b in BLOCKS_BG17 + BLOCKS_BG17_MIN + BLOCKS_BG17_IDX)
BLOCK.update({b.name: b for b in BLOCKS_BG17 + BLOCKS_BG17_MIN + BLOCKS_BG17_IDX})
S_GH = ("Rules found most often in public Indian algo-trading repositories (GitHub survey, 10 Dec 2026): "
        "consolidation / VCP / Darvas-box breakouts, Minervini's trend template, momentum-gainer candles, RSI against "
        "its own average, bounces off a moving average, Ichimoku cloud breaks, Parabolic SAR flips with ADX and "
        "Heikin-Ashi turns. Included because they are popular; judged by the same gates as every sentence, no "
        "published result relied on.")
S_GH_MIN = ("The repositories' intraday rules on our minute fields: open = low / open = high in the first 15 minutes "
            "(the opening auction found its extreme and the stock left it), and the morning surge by 11:00 (fade it: "
            "'morning surge short', or ride it).")
S_GH_IDX = ("NIFTY 50 rules from the same repositories on daily closes: RSI(14) crossing its own 9-session average "
            "from an extreme, and a breakout from a tight 20-session range.")
# builder/v18 (bg18): the GitHub survey's testable rules, for every agent.
BLOCKS_BG18 = [   # daily stock: swing, futures (both sides), intraday next morning (bg12's layout)
    _b("consol_up", "daily", "be:r_consol", {"x": (0.08, 0.12), "mode": ("up",)}, "", "long", S_GH,
       "the previous 20 sessions span <= {x:%} and the close breaks above their high"),
    _b("consol_down", "daily", "be:r_consol", {"x": (0.08, 0.12), "mode": ("down",)}, "", "short", S_GH,
       "the previous 20 sessions span <= {x:%} and the close breaks below their low"),
    _b("trend_template", "daily", "be:r_trend_template", {"near": (0.15, 0.25), "mode": ("up",)}, "", "long", S_GH,
       "Minervini's trend template turns true today (within {near:%} of the 250-session high)"),
    _b("mom3_up", "daily", "be:r_mom3", {"vol": ("any", "rising"), "mode": ("up",)}, "", "long", S_GH,
       "3 green sessions in a row, rising closes, each open >= the previous close (volume {vol})"),
    _b("mom3_down", "daily", "be:r_mom3", {"vol": ("any", "rising"), "mode": ("down",)}, "", "short", S_GH,
       "3 red sessions in a row, falling closes, each open <= the previous close (volume {vol})"),
    _b("rsi_sma_up", "daily", "be:r_rsi_sma", {"lvl": (40.0, 50.0), "mode": ("up",)}, "", "long", S_GH,
       "RSI(14) crosses above its 9-session average at or below {lvl}"),
    _b("rsi_sma_down", "daily", "be:r_rsi_sma", {"lvl": (40.0, 50.0), "mode": ("down",)}, "", "short", S_GH,
       "RSI(14) crosses below its 9-session average at or above 100 - {lvl}"),
    _b("ma_bounce_up", "daily", "be:r_ma_bounce", {"n": (20, 50), "mode": ("up",)}, "", "long", S_GH,
       "3 closes within 1.5 % of SMA({n}), today's close above it and up on the day"),
    _b("ma_bounce_down", "daily", "be:r_ma_bounce", {"n": (20, 50), "mode": ("down",)}, "", "short", S_GH,
       "3 closes within 1.5 % of SMA({n}), today's close below it and down on the day"),
    _b("ichimoku_up", "daily", "be:r_ichimoku", {"tk": ("any", "cross"), "mode": ("up",)}, "", "long", S_GH,
       "the close breaks above the Ichimoku cloud (9, 26, 52; Tenkan / Kijun {tk})"),
    _b("ichimoku_down", "daily", "be:r_ichimoku", {"tk": ("any", "cross"), "mode": ("down",)}, "", "short", S_GH,
       "the close breaks below the Ichimoku cloud (9, 26, 52; Tenkan / Kijun {tk})"),
    _b("psar_up", "daily", "be:r_psar", {"adx": (20.0, 25.0), "mode": ("up",)}, "", "long", S_GH,
       "Parabolic SAR (0.02, 0.2) flips up today while ADX(14) >= {adx}"),
    _b("psar_down", "daily", "be:r_psar", {"adx": (20.0, 25.0), "mode": ("down",)}, "", "short", S_GH,
       "Parabolic SAR (0.02, 0.2) flips down today while ADX(14) >= {adx}"),
    _b("heikin_up", "daily", "be:r_heikin", {"k": (1, 2), "mode": ("up",)}, "", "long", S_GH,
       "a green Heikin-Ashi candle without a lower wick after {k} red ones"),
    _b("heikin_down", "daily", "be:r_heikin", {"k": (1, 2), "mode": ("down",)}, "", "short", S_GH,
       "a red Heikin-Ashi candle without an upper wick after {k} green ones"),
]
BLOCKS_BG18_MIN = [   # minute: intraday + scalping from each block's ready time (bg15's layout)
    _b("ohl", "minute", "be:r_ohl", {"tol": (0.0005, 0.001), "mode": ("cont", "fade")}, "o0930", "mode", S_GH_MIN,
       "the open is within {tol:%} of the 09:15-09:29 low (high) and the 09:29 close is above (below) it ({mode} from 09:30)"),
    _b("surge", "minute", "be:r_surge", {"x": (0.03, 0.05), "mode": ("cont", "fade")}, "o1100", "mode", S_GH_MIN,
       "by 10:59 the stock is >= {x:%} from the previous close ({mode} from 11:00)"),
]
BLOCKS_BG18_IDX = [   # NIFTY 50 daily: options (directional structures) + index futures
    _b("idx_rsi_sma_up", "idx_daily", "be:r_idx_rsi_sma", {"lvl": (40.0, 50.0), "mode": ("up",)}, "", "long",
       S_GH_IDX, "NIFTY 50's RSI(14) crosses above its 9-session average at or below {lvl}"),
    _b("idx_rsi_sma_down", "idx_daily", "be:r_idx_rsi_sma", {"lvl": (40.0, 50.0), "mode": ("down",)}, "", "short",
       S_GH_IDX, "NIFTY 50's RSI(14) crosses below its 9-session average at or above 100 - {lvl}"),
    _b("idx_consol_up", "idx_daily", "be:r_idx_consol", {"x": (0.04, 0.06), "mode": ("up",)}, "", "long", S_GH_IDX,
       "NIFTY 50's previous 20 closes span <= {x:%} and today's close breaks above them"),
    _b("idx_consol_down", "idx_daily", "be:r_idx_consol", {"x": (0.04, 0.06), "mode": ("down",)}, "", "short",
       S_GH_IDX, "NIFTY 50's previous 20 closes span <= {x:%} and today's close breaks below them"),
]
BG18_BLOCKS = frozenset(b.name for b in BLOCKS_BG18 + BLOCKS_BG18_MIN + BLOCKS_BG18_IDX)
BLOCK.update({b.name: b for b in BLOCKS_BG18 + BLOCKS_BG18_MIN + BLOCKS_BG18_IDX})
S_GH2 = ("The rest of the GitHub survey's rules that our daily bars can test: Minervini's volatility contraction "
         "(VCP), the volume dry-up before a breakout, Camarilla pivot breakouts / rejections, the position against "
         "today's central pivot range, the BankNifty 'golden ratio' range move and the previous day's high / low break. "
         "Popular, not proven: judged by the same gates as every sentence.")
S_GH2_MIN = ("The repositories' second-candle rule: the 09:30-09:44 candle takes out the first candle's high (low) but "
             "closes back below (above) its close - sell (buy) the failed break, or trade against it.")
S_GH2_IDX = ("NIFTY 50 versions of the repositories' momentum-gainer candles and moving-average bounces, on daily "
             "opens / closes.")
# builder/v19 (bg19): the rest of the GitHub survey's testable rules, for every agent (bg18's layout).
BLOCKS_BG19 = [   # daily stock: swing, futures (both sides), intraday next morning
    _b("vcp_up", "daily", "be:r_vcp", {"x": (0.06, 0.10), "mode": ("up",)}, "", "long", S_GH2,
       "three 10-session ranges contract, the newest <= {x:%}, and the close breaks above the 30 sessions' high"),
    _b("vol_dry_up", "daily", "be:r_vol_dry", {"n": (20, 30), "mode": ("up",)}, "", "long", S_GH2,
       "yesterday's volume was the lowest of {n} sessions and today closes above yesterday's high on more volume"),
    _b("vol_dry_down", "daily", "be:r_vol_dry", {"n": (20, 30), "mode": ("down",)}, "", "short", S_GH2,
       "yesterday's volume was the lowest of {n} sessions and today closes below yesterday's low on more volume"),
    _b("camarilla_up", "daily", "be:r_camarilla", {"kind": ("brk", "rev"), "mode": ("up",)}, "", "long", S_GH2,
       "Camarilla pivots from yesterday: {kind} (brk: close crosses above H4; rev: the low tags L3, a green close above it)"),
    _b("camarilla_down", "daily", "be:r_camarilla", {"kind": ("brk", "rev"), "mode": ("down",)}, "", "short", S_GH2,
       "Camarilla pivots from yesterday: {kind} (brk: close crosses below L4; rev: the high tags H3, a red close below it)"),
    _b("cpr_pos_up", "daily", "be:r_cpr_pos", {"w": (0.005, 0.01), "mode": ("up",)}, "", "long", S_GH2,
       "today's central pivot range (from yesterday's bar, width <= {w:%}): opened at or below its top, closed above it"),
    _b("cpr_pos_down", "daily", "be:r_cpr_pos", {"w": (0.005, 0.01), "mode": ("down",)}, "", "short", S_GH2,
       "today's central pivot range (from yesterday's bar, width <= {w:%}): opened at or above its bottom, closed below it"),
    _b("golden_up", "daily", "be:r_golden", {"k": (0.618, 1.0), "mode": ("up",)}, "", "long", S_GH2,
       "today's close is >= {k} x yesterday's range above yesterday's close"),
    _b("golden_down", "daily", "be:r_golden", {"k": (0.618, 1.0), "mode": ("down",)}, "", "short", S_GH2,
       "today's close is >= {k} x yesterday's range below yesterday's close"),
    _b("pdhl_up", "daily", "be:r_pdhl", {"trend": ("any", "sma50"), "mode": ("up",)}, "", "long", S_GH2,
       "opened at or below yesterday's high and closed above it (trend {trend})"),
    _b("pdhl_down", "daily", "be:r_pdhl", {"trend": ("any", "sma50"), "mode": ("down",)}, "", "short", S_GH2,
       "opened at or above yesterday's low and closed below it (trend {trend})"),
]
BLOCKS_BG19_MIN = [   # minute: intraday + scalping from 09:45
    _b("candle2", "minute", "be:r_candle2", {"buf": (0.0, 0.002), "mode": ("cont", "fade")}, "o0945", "mode",
       S_GH2_MIN, "the 09:30-09:44 candle takes out the first candle's high (low) by >= {buf:%} and closes back below "
       "(above) its close ({mode} the failed break from 09:45)"),
]
BLOCKS_BG19_IDX = [   # NIFTY 50 daily: options (directional structures) + index futures
    _b("idx_mom3_up", "idx_daily", "be:r_idx_mom3", {"trend": ("any", "sma50"), "mode": ("up",)}, "", "long",
       S_GH2_IDX, "NIFTY 50: 3 green sessions, rising closes, each open >= the previous close (trend {trend})"),
    _b("idx_mom3_down", "idx_daily", "be:r_idx_mom3", {"trend": ("any", "sma50"), "mode": ("down",)}, "", "short",
       S_GH2_IDX, "NIFTY 50: 3 red sessions, falling closes, each open <= the previous close (trend {trend})"),
    _b("idx_ma_bounce_up", "idx_daily", "be:r_idx_ma_bounce", {"n": (20, 50), "mode": ("up",)}, "", "long",
       S_GH2_IDX, "NIFTY 50: 3 closes within 1 % of SMA({n}), today's close above it and up on the day"),
    _b("idx_ma_bounce_down", "idx_daily", "be:r_idx_ma_bounce", {"n": (20, 50), "mode": ("down",)}, "", "short",
       S_GH2_IDX, "NIFTY 50: 3 closes within 1 % of SMA({n}), today's close below it and down on the day"),
]
BG19_BLOCKS = frozenset(b.name for b in BLOCKS_BG19 + BLOCKS_BG19_MIN + BLOCKS_BG19_IDX)
BLOCK.update({b.name: b for b in BLOCKS_BG19 + BLOCKS_BG19_MIN + BLOCKS_BG19_IDX})
S_REG = ("Regular calendar and anomaly effects that fire every month or week: the turn of the month (stock returns "
         "concentrate around the month change), the Monday reversal of a large Friday move, and the low-volatility "
         "anomaly (calm stocks earn more per unit of risk than their volatility implies). Judged by the same gates.")
S_REG_MIN = ("The afternoon trend: a stock that moved steadily from 09:44 to 14:29 tends to keep (or give back) the move "
             "in the last hour.")
S_REG_IDX = ("NIFTY 50: the Monday reversal of a large Friday move, and a trend entry when India VIX falls into the calm "
             "end of its year.")
# builder/v20 (bg20): regular calendar / anomaly rules for every agent (bg18's layout).
BLOCKS_BG20 = [   # daily stock: swing, futures (both sides), intraday next morning
    _b("tom_stock", "daily", "be:r_tom_stock", {"off": (1, 3), "trend": ("any", "sma200")}, "", "long", S_REG,
       "{off} weekday(s) of the month are left after today (trend {trend}): ride the turn of the month"),
    _b("weekend_rev_down", "daily", "be:r_weekend_rev", {"x": (0.02, 0.04), "mode": ("down",)}, "", "long", S_REG,
       "the stock fell >= {x:%} on Friday: buy Monday's open (Monday reversal)"),
    _b("weekend_rev_up", "daily", "be:r_weekend_rev", {"x": (0.02, 0.04), "mode": ("up",)}, "", "short", S_REG,
       "the stock rose >= {x:%} on Friday: sell Monday's open (Monday reversal)"),
    _b("low_vol", "daily", "be:r_low_vol", {"q": (0.1, 0.2), "mode": ("up",)}, "", "long", S_REG,
       "60-session volatility enters the calmest {q:%} of all stocks, close above its 200-session mean"),
]
BLOCKS_BG20_MIN = [   # minute: intraday + scalping from 14:30
    _b("aft_trend", "minute", "be:r_aft_trend", {"x": (0.01, 0.02), "mode": ("cont", "fade")}, "o1430", "mode",
       S_REG_MIN, "09:44 -> 14:29 the stock moved >= {x:%} on the day's side ({mode} from 14:30)"),
]
BLOCKS_BG20_IDX = [   # NIFTY 50 daily: options (directional structures) + index futures
    _b("idx_weekend_rev_down", "idx_daily", "be:r_idx_weekend_rev", {"x": (0.01, 0.015), "mode": ("down",)}, "", "long",
       S_REG_IDX, "NIFTY 50 fell >= {x:%} on Friday: long from Monday's open"),
    _b("idx_weekend_rev_up", "idx_daily", "be:r_idx_weekend_rev", {"x": (0.01, 0.015), "mode": ("up",)}, "", "short",
       S_REG_IDX, "NIFTY 50 rose >= {x:%} on Friday: short from Monday's open"),
    _b("idx_calm", "idx_daily", "be:r_idx_calm", {"p": (0.1, 0.2), "mode": ("up",)}, "", "long", S_REG_IDX,
       "India VIX falls into its calmest {p:%} of the year while NIFTY 50 is above its 50-session mean"),
]
BG20_BLOCKS = frozenset(b.name for b in BLOCKS_BG20 + BLOCKS_BG20_MIN + BLOCKS_BG20_IDX)
BLOCK.update({b.name: b for b in BLOCKS_BG20 + BLOCKS_BG20_MIN + BLOCKS_BG20_IDX})
S_WEB_EVT = ("Board meetings that consider a buyback or a bonus issue draw buyers in the days before (Indian "
             "practitioner rule: buy about a week before, sell before or just after the meeting).")
S_WEB = ("Two published cross-sectional anomalies: frog-in-the-pan momentum (winners whose gain came in many small "
         "steps keep winning, Da-Gurun-Warachka 2014) and the illiquidity premium (illiquid stocks earn more, Amihud "
         "2002), both found in Indian samples too; judged here by the same gates as every rule.")
S_WEB_IDX = ("NIFTY: the monthly expiry week (a common Indian practitioner long) and the overnight premium (index returns "
             "accrue mostly between the close and the next open).")
# builder/v21 (bg21): rules from the wider internet survey (10 Dec 2026; rules only, no published result used).
BLOCKS_BG21_EVT = [   # scheduled board meetings: swing CNC longs (event exit) + intraday next morning
    _b("pre_buyback", "daily", "be:r_pre_meeting", {"kind": ("buyback",), "lead": (5, 10), "mode": ("pre", "post")},
       "", "long", S_WEB_EVT, "a board meeting on a buyback is at most {lead} weekdays away (sell {mode} the meeting)"),
    _b("pre_bonus", "daily", "be:r_pre_meeting", {"kind": ("bonus",), "lead": (5, 10), "mode": ("pre", "post")},
       "", "long", S_WEB_EVT, "a board meeting on a bonus issue is at most {lead} weekdays away (sell {mode} the meeting)"),
]
BLOCKS_BG21 = [   # daily stock: swing + futures-agent stock-futures longs
    _b("fip_mom", "daily", "be:r_fip_mom", {"q": (0.1, 0.2), "idt": (-0.05, -0.1)}, "", "long", S_WEB,
       "the 12-1 month return enters the top {q:%} with information discreteness <= {idt} (frog in the pan)"),
    _b("illiq", "daily", "be:r_illiq", {"q": (0.1, 0.2), "mv": (1e7, 5e7)}, "", "long", S_WEB,
       "first session of the month: among the most illiquid {q:%} by Amihud's measure, trading >= Rs {mv:,.0f} a day"),
]
BLOCKS_BG21_IDX = [   # NIFTY 50 daily: options (directional structures) + index futures
    _b("idx_expiry_week", "idx_daily", "be:r_idx_expiry_week", {"off": (3, 5)}, "", "long", S_WEB_IDX,
       "{off} weekdays to this month's expiry: long NIFTY from the next open"),
]
BLOCKS_BG21_IDXMIN = [   # index minute: NIFTY / BANKNIFTY futures overnight
    _b("idx_overnight", "idx_minute", "be:r_idx_overnight", {"f": ("any", "up")}, "o1521", "long", S_WEB_IDX,
       "buy the index future at 15:21 and sell at the next open (filter {f}: up = the index is up on the day)"),
]
BG21_BLOCKS = frozenset(b.name for b in BLOCKS_BG21_EVT + BLOCKS_BG21 + BLOCKS_BG21_IDX + BLOCKS_BG21_IDXMIN)
BLOCK.update({b.name: b for b in BLOCKS_BG21_EVT + BLOCKS_BG21 + BLOCKS_BG21_IDX + BLOCKS_BG21_IDXMIN})
S_CHART = ("Chart and volume rules found on most Indian screener and charting sites (Chartink, TradingView, "
           "StockCharts): reversal candles after a move, volume that leads price (pocket pivots, on-balance volume, "
           "money flow), relative strength against NIFTY 50 and volatility squeezes. Rules only; judged by the same "
           "gates as every rule.")
S_CHART_IDX = "NIFTY 50: an engulfing day after a move, and a breakout from a Bollinger squeeze."
# builder/v22 (bg22): common screener / chart rules still missing (bg18's layout).
BLOCKS_BG22 = [   # daily stock: swing, futures (both sides), intraday next morning
    _b("engulf_up", "daily", "be:r_engulf", {"x": (0.03, 0.06), "mode": ("up",)}, "", "long", S_CHART,
       "a bullish engulfing day after a 5-session fall of >= {x:%}"),
    _b("engulf_down", "daily", "be:r_engulf", {"x": (0.03, 0.06), "mode": ("down",)}, "", "short", S_CHART,
       "a bearish engulfing day after a 5-session rise of >= {x:%}"),
    _b("hammer", "daily", "be:r_hammer", {"x": (0.03, 0.06), "mode": ("up",)}, "", "long", S_CHART,
       "a hammer after a 5-session fall of >= {x:%}"),
    _b("shooting_star", "daily", "be:r_hammer", {"x": (0.03, 0.06), "mode": ("down",)}, "", "short", S_CHART,
       "a shooting star after a 5-session rise of >= {x:%}"),
    _b("pocket_pivot", "daily", "be:r_pocket_pivot", {"n": (10, 50)}, "", "long", S_CHART,
       "an up day on more volume than any down day of the last 10, above the {n}-session mean"),
    _b("rs_high", "daily", "be:r_rs_line", {"n": (55, 120), "mode": ("up",), "lead": ("any", "lead")}, "", "long",
       S_CHART, "the stock / NIFTY 50 line makes a fresh {n}-session high ({lead}: lead = before the price does)"),
    _b("rs_low", "daily", "be:r_rs_line", {"n": (55, 120), "mode": ("down",)}, "", "short", S_CHART,
       "the stock / NIFTY 50 line makes a fresh {n}-session low below the 50-session mean"),
    _b("squeeze_up", "daily", "be:r_squeeze", {"look": (60, 120), "mode": ("up",)}, "", "long", S_CHART,
       "after the tightest Bollinger band of {look} sessions, a close above the upper band"),
    _b("squeeze_down", "daily", "be:r_squeeze", {"look": (60, 120), "mode": ("down",)}, "", "short", S_CHART,
       "after the tightest Bollinger band of {look} sessions, a close below the lower band"),
    _b("mfi_up", "daily", "be:r_mfi", {"lvl": (20.0, 30.0), "mode": ("up",)}, "", "long", S_CHART,
       "Money Flow Index(14) crosses back above {lvl}"),
    _b("mfi_down", "daily", "be:r_mfi", {"lvl": (20.0, 30.0), "mode": ("down",)}, "", "short", S_CHART,
       "Money Flow Index(14) crosses back below 100 - {lvl}"),
    _b("obv_up", "daily", "be:r_obv", {"n": (20, 55), "mode": ("up",)}, "", "long", S_CHART,
       "on-balance volume makes a fresh {n}-session high before the price"),
    _b("obv_down", "daily", "be:r_obv", {"n": (20, 55), "mode": ("down",)}, "", "short", S_CHART,
       "on-balance volume makes a fresh {n}-session low before the price"),
]
BLOCKS_BG22_IDX = [   # NIFTY 50 daily: options (directional structures) + index futures
    _b("idx_engulf_up", "idx_daily", "be:r_idx_engulf", {"x": (0.01, 0.02), "mode": ("up",)}, "", "long",
       S_CHART_IDX, "NIFTY 50: a bullish engulfing day after a 5-session fall of >= {x:%}"),
    _b("idx_engulf_down", "idx_daily", "be:r_idx_engulf", {"x": (0.01, 0.02), "mode": ("down",)}, "", "short",
       S_CHART_IDX, "NIFTY 50: a bearish engulfing day after a 5-session rise of >= {x:%}"),
    _b("idx_squeeze_up", "idx_daily", "be:r_idx_squeeze", {"look": (60, 120), "mode": ("up",)}, "", "long",
       S_CHART_IDX, "NIFTY 50: after the tightest Bollinger band of {look} sessions, a close above the upper band"),
    _b("idx_squeeze_down", "idx_daily", "be:r_idx_squeeze", {"look": (60, 120), "mode": ("down",)}, "", "short",
       S_CHART_IDX, "NIFTY 50: after the tightest Bollinger band of {look} sessions, a close below the lower band"),
]
BG22_BLOCKS = frozenset(b.name for b in BLOCKS_BG22 + BLOCKS_BG22_IDX)
BLOCK.update({b.name: b for b in BLOCKS_BG22 + BLOCKS_BG22_IDX})
S_OPT = ("Option-chain positioning, the most watched sentiment gauge of Indian traders: an extreme put-call ratio "
         "(open interest) is read contrarian, and the strikes with the largest call / put open interest act as "
         "resistance / support until the price breaks through them (writers then cover). From the NSE F&O bhavcopy, "
         "end of day; rules only, judged by the same gates as every rule.")
# builder/v23 (bg23): option-chain sentiment (PCR, OI walls) from the stored F&O bhavcopy parts (bg18's layout).
BLOCKS_BG23 = [   # daily stock (F&O names): swing, futures (both sides), intraday next morning
    _b("stk_pcr_high", "daily", "be:r_stk_pcr", {"p": (0.9, 0.95), "mode": ("high",)}, "", "long", S_OPT,
       "the stock's put-call ratio (OI) rises into the top {p:%} of its last 120 sessions (contrarian long)"),
    _b("stk_pcr_low", "daily", "be:r_stk_pcr", {"p": (0.9, 0.95), "mode": ("low",)}, "", "short", S_OPT,
       "the stock's put-call ratio (OI) falls into the bottom {p:%} of its last 120 sessions (contrarian short)"),
    _b("stk_oi_break_up", "daily", "be:r_stk_oi_wall", {"mode": ("break_up",), "x": (0.0, 0.01)}, "", "long", S_OPT,
       "the close moves more than {x:%} above the nearest expiry's largest-call-OI strike"),
    _b("stk_oi_break_down", "daily", "be:r_stk_oi_wall", {"mode": ("break_down",), "x": (0.0, 0.01)}, "", "short",
       S_OPT, "the close moves more than {x:%} below the nearest expiry's largest-put-OI strike"),
]
BLOCKS_BG23_IDX = [   # NIFTY options sentiment: options (directional structures) + index futures
    _b("idx_pcr_high", "idx_daily", "be:r_idx_pcr", {"p": (0.9, 0.95), "mode": ("high",)}, "", "long", S_OPT,
       "NIFTY's put-call ratio (OI) rises into the top {p:%} of its last 252 sessions (contrarian long)"),
    _b("idx_pcr_low", "idx_daily", "be:r_idx_pcr", {"p": (0.9, 0.95), "mode": ("low",)}, "", "short", S_OPT,
       "NIFTY's put-call ratio (OI) falls into the bottom {p:%} of its last 252 sessions (contrarian short)"),
    _b("idx_oi_support", "idx_daily", "be:r_idx_oi_wall", {"x": (0.005, 0.01), "mode": ("support",)}, "", "long",
       S_OPT, "NIFTY closes within {x:%} above the nearest expiry's largest-put-OI strike"),
    _b("idx_oi_resist", "idx_daily", "be:r_idx_oi_wall", {"x": (0.005, 0.01), "mode": ("resist",)}, "", "short",
       S_OPT, "NIFTY closes within {x:%} below the nearest expiry's largest-call-OI strike"),
    _b("idx_oi_break_up", "idx_daily", "be:r_idx_oi_wall", {"x": (0.0,), "mode": ("break_up",)}, "", "long", S_OPT,
       "NIFTY closes above the nearest expiry's largest-call-OI strike"),
    _b("idx_oi_break_down", "idx_daily", "be:r_idx_oi_wall", {"x": (0.0,), "mode": ("break_down",)}, "", "short",
       S_OPT, "NIFTY closes below the nearest expiry's largest-put-OI strike"),
]
BG23_BLOCKS = frozenset(b.name for b in BLOCKS_BG23 + BLOCKS_BG23_IDX)
# builder/v26 (bg26, 12 Dec 2026): more FUTURES and OPTIONS sentences.
#   futures  the intraday minute blocks on NIFTY / BANKNIFTY futures (index rows of the minute grid, the stock functions
#            unchanged on the index's own 1-minute bars: builder_engine.r_idx_min_*), thresholds scaled to index
#            volatility; entry at each block's ready time, the index-minute exits (15:15 / 0.5 % and 0.25 % stops 1:3 /
#            VWAP), 1 real lot
#   options  ATM short straddle and iron fly (OPTION_STRUCTURES_BG26: a twin of every short_strangle / iron_condor
#            sentence) and NEUTRAL premium-selling sentences on index blocks that describe a calm or range-bound
#            market (NEUTRAL_BG26_BLOCKS: VIX falling, VIX calm, expiry week, near the option-OI support / resistance)
S_IDX_MIN = ("The intraday minute rules (opening range, first-15-minute moves, open = high / low, the failed second "
             "candle, intraday momentum into the close, the afternoon trend) on the index itself: index futures are the "
             "cheapest instrument to trade intraday and intraday index momentum is documented for broad indices "
             "(Gao-Han-Li-Zhou 2018).")
BLOCKS_BG26_IDXMIN = [   # index minute: NIFTY / BANKNIFTY futures, intraday from each block's ready time
    _b("idx_halfhour_mom", "idx_minute", "be:r_idx_min_halfhour", {"x": (0.003, 0.006), "src": ("open30", "day")},
       "o1430", "with", S_IDX_MIN, "the index is >= {x:%} away from yesterday's close at {src} (open30 = 09:44, day = "
       "14:29): with it from 14:30"),
    _b("idx_orb15", "idx_minute", "be:r_idx_min_orb", {"rng": ("15",), "buf": (0.0, 0.001), "mode": ("cont", "fade")},
       "o0945", "mode", S_IDX_MIN, "the index's 09:44 close is beyond its 09:15-09:29 range by >= {buf:%} ({mode} "
       "from 09:45)"),
    _b("idx_orb30", "idx_minute", "be:r_idx_min_orb", {"rng": ("30",), "buf": (0.0, 0.001), "mode": ("cont", "fade")},
       "o1100", "mode", S_IDX_MIN, "the index's 10:59 close is beyond its 09:15-09:44 range by >= {buf:%} ({mode} "
       "from 11:00)"),
    _b("idx_open15", "idx_minute", "be:r_idx_min_open15", {"r": (0.004, 0.008), "mode": ("cont", "fade")}, "o0930",
       "mode", S_IDX_MIN, "no real gap but the index's first 15 minutes move >= {r:%} ({mode} from 09:30)"),
    _b("idx_ohl", "idx_minute", "be:r_idx_min_ohl", {"tol": (0.0005, 0.001), "mode": ("cont", "fade")}, "o0930",
       "mode", S_IDX_MIN, "the index opens within {tol:%} of its 09:15-09:29 low (high) and the 09:29 close is above "
       "(below) the open ({mode} from 09:30)"),
    _b("idx_candle2", "idx_minute", "be:r_idx_min_candle2", {"buf": (0.0, 0.001), "mode": ("cont", "fade")}, "o0945",
       "mode", S_IDX_MIN, "the index's 09:30-09:44 candle takes out the first candle's high (low) by >= {buf:%} and "
       "closes back below (above) its close ({mode} the failed break from 09:45)"),
    _b("idx_aft_trend", "idx_minute", "be:r_idx_min_aft_trend", {"x": (0.004, 0.008), "mode": ("cont", "fade")},
       "o1430", "mode", S_IDX_MIN, "09:44 -> 14:29 the index moved >= {x:%} on the day's side ({mode} from 14:30)"),
]
IDX_MIN_EXITS = [("time", "o1515"), ("bracket", 0.005, 3.0), ("bracket", 0.0025, 3.0), ("signal", "vwap")]
BG26_BLOCKS = frozenset(b.name for b in BLOCKS_BG26_IDXMIN)
BLOCK.update({b.name: b for b in BLOCKS_BG26_IDXMIN})
OPTION_STRUCTURES_BG26 = ("short_straddle", "iron_fly")
BG26_TWIN = {"short_strangle": "short_straddle", "iron_condor": "iron_fly"}
IRON_FLY_WING_PCT = 0.03
NEUTRAL_BG26_BLOCKS = ("vix_drop", "idx_calm", "idx_expiry_week", "idx_oi_support", "idx_oi_resist")

# builder/v27 (bg27, 12 Dec 2026): the BANKNIFTY AGENT (the owner's request) - every sentence trades BANK NIFTY only
# (BANKNIFTY futures 1 real lot, BANKNIFTY options c10) on BANK NIFTY's OWN signals; until bg26 every index block read
# NIFTY 50's close for both indices:
#   daily  BLOCKS_BN_DAILY: each NIFTY-close index block (RSI(2), streaks, 200-day cross, breakouts, gaps that hold,
#          EMA / MACD / time-series momentum, RSI(14), Bollinger, Donchian, RSI vs its mean, consolidation breaks,
#          3-session momentum, MA bounce, weekend reversal, calm, engulfing, squeeze) recomputed on BANK NIFTY's daily
#          bars (builder_engine.r_bn_*), and bn_rel (BANK NIFTY vs NIFTY 50 relative return) - as futures (every
#          futures exit; time-series momentum its TSMOM_EXITS) and options (directional structures long ATM / debit
#          spread / long OTM / credit spread / naked short OTM; bn_idx_calm also the neutral strangle / condor /
#          straddle / iron fly), weekly / monthly, every options exit
#   minute BLOCKS_BN_MIN: BANK NIFTY's first 5 / 15 / 30 minutes vs NIFTY 50's (relative opening strength, cont / fade,
#          index-minute + scalping exits) and bg26's index minute blocks on BANK NIFTY with SCALPING exits (time 5-25
#          minutes, 0.3 / 0.5 % stops 1:2 / 1:3 within 30 minutes, VWAP within 30 minutes)
S_BN = ("BANK NIFTY is the most traded Indian derivative underlying and moves on its own drivers (rates, credit, a "
        "dozen heavyweight banks): its own trend, reversal and range signals can differ from NIFTY 50's, which every "
        "earlier index block read for both indices.")
S_BN_REL = ("Leadership between banks and the broad market persists (sector momentum) or mean-reverts (pairs-style "
            "spread reversion) - the relative move of BANK NIFTY against NIFTY 50 decides the trade.")
BN_DAILY_FNS = ("be:r_idx_rsi2", "be:r_idx_streak", "be:r_idx_ma200", "be:r_idx_breakout", "be:r_idx_gap_hold",
                "be:r_idx_ema_cross", "be:r_idx_macd", "be:r_idx_tsmom", "be:r_idx_rsi14", "be:r_idx_boll",
                "be:r_idx_donchian", "be:r_idx_rsi_sma", "be:r_idx_consol", "be:r_idx_mom3", "be:r_idx_ma_bounce",
                "be:r_idx_weekend_rev", "be:r_idx_calm", "be:r_idx_engulf", "be:r_idx_squeeze")
BLOCKS_BN_DAILY = [dataclasses.replace(b, name="bn_" + b.name, fn="be:r_bn_" + b.fn[5:], story=S_BN,
                                       text=re.sub(r"(?<!BANK )NIFTY(?: 50)?", "BANK NIFTY", b.text))
                   for b in list(BLOCK.values()) if b.grid == "idx_daily" and b.fn in BN_DAILY_FNS]
BLOCKS_BN_DAILY.append(_b("bn_rel", "idx_daily", "be:r_bn_rel", {"n": (1, 5), "x": (0.01, 0.02), "mode": ("cont", "fade")},
                          "", "mode", S_BN_REL, "BANK NIFTY's {n}-session return minus NIFTY 50's is >= {x:%} in size "
                          "({mode}, from the next open)"))
BLOCKS_BN_MIN = [
    _b("bn_rel_open5", "idx_minute", "be:r_idx_min_rel_open", {"win": ("5",), "x": (0.002, 0.004),
                                                               "mode": ("cont", "fade")}, "o0920", "mode", S_BN_REL,
       "BANK NIFTY's 09:15 -> 09:19 return minus NIFTY 50's is >= {x:%} in size ({mode} from 09:20)"),
    _b("bn_rel_open15", "idx_minute", "be:r_idx_min_rel_open", {"win": ("15",), "x": (0.003, 0.006),
                                                                "mode": ("cont", "fade")}, "o0930", "mode", S_BN_REL,
       "BANK NIFTY's 09:15 -> 09:29 return minus NIFTY 50's is >= {x:%} in size ({mode} from 09:30)"),
    _b("bn_rel_open30", "idx_minute", "be:r_idx_min_rel_open30", {"x": (0.004, 0.008), "mode": ("cont", "fade")},
       "o0945", "mode", S_BN_REL, "BANK NIFTY's 09:15 -> 09:44 return minus NIFTY 50's is >= {x:%} in size ({mode} "
       "from 09:45)"),
]
BN_BLOCKS = frozenset(b.name for b in BLOCKS_BN_DAILY + BLOCKS_BN_MIN)
BLOCK.update({b.name: b for b in BLOCKS_BN_DAILY + BLOCKS_BN_MIN})
BLOCK.update({b.name: b for b in BLOCKS_BG23 + BLOCKS_BG23_IDX})

# builder/v31 (bg28, 19 Dec 2026): PARTICIPANT positioning beyond FII / Client index futures (FII long share, FII index
# options, FII stock futures, Pro index futures; stratlab/part_extra.py reads the same participant-wise OI files as
# datagen_features.build_participant, which stays pinned) and two daily stock blocks on data the bundle already holds
# (delivery % with stock-futures OI; institutional bulk / block deal streaks). Decided in the evening of t from
# end-of-day data dated <= t, entered at the next open. Kept out of every earlier block list.
S_PART = ("NSE's participant-wise open interest splits every derivative position by client class: FIIs are the large "
          "informed players, proprietary desks (Pro) are fast flow, and FIIs' index-option and stock-futures books show "
          "their hedging and risk appetite; a large daily shift or an extreme long share tells the index's next move "
          "(or, for a crowded extreme, its reversal).")
S_DELOI = ("A delivery-heavy move on which stock-futures open interest also jumps is new informed money on both the "
           "cash and the derivatives side: it continues.")
S_INST = ("Institutions buying (selling) on several of the last sessions in bulk / block deals are accumulating "
          "(distributing) over days, not trading one block: the flow continues.")
BLOCKS_BG28_IDX = [   # index (market-wide participant data): options, NIFTY / BANKNIFTY futures, the BANKNIFTY agent
    _b("fii_long_share", "idx_daily", "be:r_fii_long_share", {"q": (0.1, 0.2), "mode": ("with", "against")}, "",
       "mode", S_PART, "the FII index-futures long share L / (L + S) enters the top / bottom {q:%} of its previous 250 "
       "sessions ({mode} the FIIs: with = long at the top, short at the bottom)"),
    _b("fii_opt_bias", "idx_daily", "be:r_fii_opt_bias", {"z": (1.0, 1.5)}, "", "with", S_PART,
       "the FII index-options net bullish position (call long - call short) - (put long - put short) changes by >= "
       "{z} standard deviations of its previous 250 daily changes (with the FIIs)"),
    _b("fii_stk_fut", "idx_daily", "be:r_fii_stk_fut", {"z": (1.0, 1.5)}, "", "with", S_PART,
       "the FII stock-futures net position (long - short) changes by >= {z} standard deviations of its previous 250 "
       "daily changes (risk appetite: trade the index with it)"),
    _b("pro_flow", "idx_daily", "be:r_pro_flow", {"z": (1.0, 1.5), "mode": ("with", "against")}, "", "mode", S_PART,
       "the Pro (proprietary) index-futures net position changes by >= {z} standard deviations of its previous 250 "
       "daily changes ({mode} it)"),
]
BLOCKS_BG28 = [   # daily stock: swing, futures (both sides), intraday next morning
    _b("deliv_oi_up", "daily", "be:r_deliv_oi", {"pp": (10.0, 15.0), "day": ("up",)}, "", "long", S_DELOI,
       "delivery % >= its 20-day mean + {pp:g} points, stock-futures OI up >= 10 % and a >= 2 % up day"),
    _b("deliv_oi_down", "daily", "be:r_deliv_oi", {"pp": (10.0, 15.0), "day": ("down",)}, "", "short", S_DELOI,
       "delivery % >= its 20-day mean + {pp:g} points, stock-futures OI up >= 10 % and a >= 2 % down day"),
    _b("inst_accum", "daily", "be:r_inst_streak", {"k": (2, 3), "mode": ("accum",)}, "", "long", S_INST,
       "institutions net-bought in bulk / block deals on >= {k} of the last 5 sessions, 5-session net >= Rs 20 crore"),
    _b("inst_distrib", "daily", "be:r_inst_streak", {"k": (2, 3), "mode": ("distrib",)}, "", "short", S_INST,
       "institutions net-sold in bulk / block deals on >= {k} of the last 5 sessions, 5-session net <= -Rs 20 crore"),
]
BG28_BLOCKS = frozenset(b.name for b in BLOCKS_BG28 + BLOCKS_BG28_IDX)
BLOCK.update({b.name: b for b in BLOCKS_BG28 + BLOCKS_BG28_IDX})

# builder/v32 (bg29, 20 Dec 2026): multi-day price patterns, volatility-regime and relative-strength filters, the monthly
# expiry, intraday variations around the opening and trailing / ATR-trailing exits on the bg7-bg20 minute blocks, all on
# data every bundle already holds (daily OHLCV, India VIX, NIFTY 50 / BANK NIFTY closes, the minute fields). Kept out of
# every earlier block list.
S_PULL = ("A short, sharp pullback inside an established trend (close above a rising 50 / 200-day structure) is "
          "liquidity demand, not news: the trend's buyers return (and the mirror for sell-offs in a down-trend).")
S_NRB = ("Volatility clusters and contracts before it expands (Crabel): the break of a narrow-range day's high / low "
         "starts the expansion in its direction.")
S_GAPU = ("A gap that stays open for two sessions is a breakaway gap: the price was re-set by information and the "
          "move continues; ordinary gaps are filled within a day.")
S_RSX = ("Cross-sectional relative strength over one to three months persists (Jegadeesh-Titman): stocks entering the "
         "top tail of the market keep beating it, those entering the bottom tail keep lagging.")
S_VREG = ("Breakouts follow through when volatility agrees: a new high in a calm, calming market is accumulation; a "
          "new low while fear rises is forced selling that continues.")
S_EXPS = ("Index expiry settlement ends the option writers' pinning and delta hedging: after the expiry the roll "
          "carries the expiry week's move on, or the pressure that made it reverses.")
S_VPK = ("India VIX falling from a one-year extreme marks fear peaking: forced de-risking is over and the index "
         "recovers the fear premium.")
S_OPEN3 = ("The intraday winners' variations (09:15-11:00 entries): an opening gap in the direction of the multi-day "
           "trend, an opening-range break that also beats NIFTY 50, a drive that the market carries or defies, a "
           "breakout from an unusually narrow opening range, multi-day leaders that lead again at the open, closing-hour "
           "flow carried into the next open, and the opening dip in a trend: each separates informed order flow "
           "(continues) from liquidity demand (reverts).")
BLOCKS_BG29 = [   # daily stock: swing, futures (both sides), intraday next morning
    _b("pullback3", "daily", "be:r_pullback3", {"x": (0.04, 0.06), "mode": ("up",)}, "", "long", S_PULL,
       "close > SMA(50) > SMA(200) and the stock fell >= {x:%} over the last 3 sessions (buy the dip)"),
    _b("rally3", "daily", "be:r_pullback3", {"x": (0.04, 0.06), "mode": ("down",)}, "", "short", S_PULL,
       "close < SMA(50) < SMA(200) and the stock rose >= {x:%} over the last 3 sessions (sell the rally)"),
    _b("nr_break_up", "daily", "be:r_nr_break", {"n": (4, 7), "mode": ("up",)}, "", "long", S_NRB,
       "yesterday was the narrowest range of {n} sessions (NR{n}) and today closes above yesterday's high"),
    _b("nr_break_down", "daily", "be:r_nr_break", {"n": (4, 7), "mode": ("down",)}, "", "short", S_NRB,
       "yesterday was the narrowest range of {n} sessions (NR{n}) and today closes below yesterday's low"),
    _b("gap_unfilled_up", "daily", "be:r_gap_unfilled", {"g": (0.02, 0.04), "mode": ("up",)}, "", "long", S_GAPU,
       "yesterday gapped up >= {g:%}, the gap is still open after today and today closes at / above yesterday's close"),
    _b("gap_unfilled_down", "daily", "be:r_gap_unfilled", {"g": (0.02, 0.04), "mode": ("down",)}, "", "short", S_GAPU,
       "yesterday gapped down >= {g:%}, the gap is still open after today and today closes at / below yesterday's "
       "close"),
    _b("rs_rank_up", "daily", "be:r_rs_rank", {"n": (20, 60), "q": (0.05, 0.1), "mode": ("up",)}, "", "long", S_RSX,
       "the stock's {n}-session return minus NIFTY 50's enters the top {q:%} of all members today (own return > 0)"),
    _b("rs_rank_down", "daily", "be:r_rs_rank", {"n": (20, 60), "q": (0.05, 0.1), "mode": ("down",)}, "", "short",
       S_RSX, "the stock's {n}-session return minus NIFTY 50's enters the bottom {q:%} of all members today (own "
       "return < 0)"),
    _b("brk_vix_up", "daily", "be:r_brk_vix", {"n": (20, 50), "mode": ("up",)}, "", "long", S_VREG,
       "the close tops the highest close of the previous {n} sessions while India VIX is at / below its 1-year median "
       "and below its level 5 sessions ago"),
    _b("brk_vix_down", "daily", "be:r_brk_vix", {"n": (20, 50), "mode": ("down",)}, "", "short", S_VREG,
       "the close breaks the lowest close of the previous {n} sessions while India VIX is at / above its 1-year median "
       "and above its level 5 sessions ago"),
]
BLOCKS_BG29_IDX = [   # NIFTY 50 / India VIX daily: options (directional structures) + NIFTY / BANKNIFTY futures
    _b("idx_pullback3", "idx_daily", "be:r_idx_pullback3", {"x": (0.015, 0.025), "mode": ("up",)}, "", "long", S_PULL,
       "NIFTY 50 closes above SMA(50) > SMA(200) after a 3-session fall of >= {x:%}"),
    _b("idx_rally3", "idx_daily", "be:r_idx_pullback3", {"x": (0.015, 0.025), "mode": ("down",)}, "", "short",
       S_PULL, "NIFTY 50 closes below SMA(50) < SMA(200) after a 3-session rise of >= {x:%}"),
    _b("idx_brk_vix_up", "idx_daily", "be:r_idx_brk_vix", {"n": (20, 50), "mode": ("up",)}, "", "long", S_VREG,
       "NIFTY 50 tops its highest close of the previous {n} sessions while India VIX is calm (<= its 1-year median) "
       "and falling (below its level 5 sessions ago)"),
    _b("idx_brk_vix_down", "idx_daily", "be:r_idx_brk_vix", {"n": (20, 50), "mode": ("down",)}, "", "short", S_VREG,
       "NIFTY 50 breaks its lowest close of the previous {n} sessions while India VIX is elevated (>= its 1-year "
       "median) and rising (above its level 5 sessions ago)"),
    _b("idx_post_expiry", "idx_daily", "be:r_idx_post_expiry", {"x": (0.01, 0.02), "mode": ("cont", "fade")}, "",
       "mode", S_EXPS, "today is the nominal monthly expiry and NIFTY 50 moved >= {x:%} over its last 5 sessions "
       "({mode})"),
    _b("vix_peak", "idx_daily", "be:r_vix_peak", {"q": (0.1, 0.2), "x": (0.05, 0.08)}, "", "long", S_VPK,
       "India VIX was in the top {q:%} of its last 252 sessions yesterday and falls >= {x:%} today"),
]
BLOCKS_BG29_BN = [   # the BANKNIFTY agent: the price / expiry index blocks on BANK NIFTY's own closes (VIX unchanged)
    dataclasses.replace(b, name="bn_" + b.name, fn="be:r_bn_" + b.fn[5:],
                        text=b.text.replace("NIFTY 50", "BANK NIFTY"))
    for b in BLOCKS_BG29_IDX if b.name != "vix_peak"]
BLOCKS_BG29_MIN = [   # minute (stocks): intraday + scalping from each block's ready time
    _b("gap_trend", "minute", "be:r_gap_trend", {"g": (0.01, 0.02), "n": (5, 10), "mode": ("with", "against")},
       "o0920", "with", S_OPEN3, "the previous close is >= 2 x {g:%} from the close {n} sessions earlier, today's gap "
       "of >= {g:%} is {mode} that trend and the first five minutes move with the trend: trade with the trend"),
    _b("orb_rs", "minute", "be:r_orb_rs", {"x": (0.003, 0.006), "mode": ("cont", "fade")}, "o0945", "mode", S_OPEN3,
       "the 09:44 close breaks the 09:15-09:29 range and the stock's move since the open beats / lags NIFTY 50's by "
       ">= {x:%} in the break's direction ({mode} from 09:45)"),
    _b("open_idx", "minute", "be:r_open_idx", {"x": (0.01, 0.015), "idx": ("aligned", "divergent"),
                                               "mode": ("cont", "fade")}, "o0945", "mode", S_OPEN3,
       "the stock moves >= {x:%} from the 09:15 open to 09:44 while NIFTY 50 moves >= 0.2 % the same way (aligned) / "
       "the other way (divergent): {idx} ({mode} from 09:45)"),
    _b("orb_narrow", "minute", "be:r_orb_narrow", {"k": (0.5, 0.75), "mode": ("cont", "fade")}, "o1100", "mode",
       S_OPEN3, "the 09:15-09:44 range is <= {k} x its 20-session mean and the 10:59 close breaks it ({mode} from "
       "11:00)"),
    _b("rs_open_lead", "minute", "be:r_rs_open_lead", {"x": (0.03, 0.05), "mode": ("cont", "fade")}, "o0930", "mode",
       S_OPEN3, "the stock beat (lagged) NIFTY 50 by >= {x:%} over the last 5 sessions and beats (lags) it again "
       "09:15-09:29 ({mode} from 09:30)"),
    _b("lasthour_gap", "minute", "be:r_lasthour_gap", {"x": (0.005, 0.01), "mode": ("cont", "fade")}, "o0920", "mode",
       S_OPEN3, "yesterday's last hour moved >= {x:%}, today gaps >= 0.25 % the same way and the first five minutes "
       "hold it ({mode} from 09:20)"),
    _b("open_dip_trend", "minute", "be:r_open_dip_trend", {"x": (0.05, 0.1), "mode": ("cont", "fade")}, "o0945",
       "mode", S_OPEN3, "a 10-session trend of >= {x:%}, an opening gap against it and by 09:44 the price back across "
       "the previous close ({mode} from 09:45)"),
]
BLOCKS_BG29_IDXMIN = [   # index minute (NIFTY / BANKNIFTY futures; the BANKNIFTY agent on BANKNIFTY)
    _b("idx_gap_trend", "idx_minute", "be:r_idx_min_gap_trend",
       {"g": (0.004, 0.008), "n": (5, 10), "mode": ("with", "against")}, "o0920", "with", S_OPEN3,
       "the index's previous close is >= 2 x {g:%} from the close {n} sessions earlier, today's gap of >= {g:%} is "
       "{mode} that trend and the first five minutes move with the trend: trade with the trend"),
    _b("idx_orb_narrow", "idx_minute", "be:r_idx_min_orb_narrow", {"k": (0.5, 0.75), "mode": ("cont", "fade")},
       "o1100", "mode", S_OPEN3, "the index's 09:15-09:44 range is <= {k} x its 20-session mean and the 10:59 close "
       "breaks it ({mode} from 11:00)"),
    _b("idx_lasthour_gap", "idx_minute", "be:r_idx_min_lasthour_gap", {"x": (0.003, 0.006), "mode": ("cont", "fade")},
       "o0920", "mode", S_OPEN3, "the index's last hour yesterday moved >= {x:%}, today gaps >= 0.25 % the same way "
       "and the first five minutes hold it ({mode} from 09:20)"),
    _b("idx_open_dip_trend", "idx_minute", "be:r_idx_min_open_dip_trend", {"x": (0.02, 0.04), "mode": ("cont", "fade")},
       "o0945", "mode", S_OPEN3, "a 10-session index trend of >= {x:%}, an opening gap against it and by 09:44 the "
       "index back across the previous close ({mode} from 09:45)"),
]
BG29_BLOCKS = frozenset(b.name for b in BLOCKS_BG29 + BLOCKS_BG29_IDX + BLOCKS_BG29_BN + BLOCKS_BG29_MIN
                        + BLOCKS_BG29_IDXMIN)
BLOCK.update({b.name: b for b in BLOCKS_BG29 + BLOCKS_BG29_IDX + BLOCKS_BG29_BN + BLOCKS_BG29_MIN + BLOCKS_BG29_IDXMIN})
# the minute blocks added after bg5 (bg7 - bg20) never had the trailing / ATR-trailing exits of bg4 / bg5: bg29 adds them
BG29_TRAIL_BLOCKS = frozenset(("halfhour_mom", "rel_open30", "orb15", "orb30", "vwap_dev", "rel_open5", "rel_open15",
                               "open15", "ohl", "surge", "candle2", "aft_trend"))
# builder/v33 (bg30, 22 Dec 2026): the classic indicators still missing from the grammar (Aroon, TRIX, Vortex, Hull
# moving average, Chaikin Money Flow, Elder's force index) on the daily stock grid, and TRIX / Hull / rate-of-change
# turns on the index closes (NIFTY 50; BANK NIFTY's own closes for the BANKNIFTY agent). Daily OHLCV and index closes
# only (every bundle already holds them); decided in the evening of t from data dated <= t, entered at the next open.
S_IND30 = ("Trend-following indicator turns (Aroon, TRIX, Vortex, Hull) mark the start of a new swing; volume-weighted "
           "flow (Chaikin Money Flow, Elder's force index) separates accumulation that continues from noise. Common "
           "rules of public Indian algo repositories; no published result used.")
BLOCKS_BG30 = [   # daily stock: swing, futures (both sides), intraday next morning
    _b("aroon_up", "daily", "be:r_aroon", {"n": (14, 25), "lvl": (70, 90), "mode": ("up",)}, "", "long", S_IND30,
       "Aroon({n}) up crosses above Aroon down today with Aroon up >= {lvl}"),
    _b("aroon_down", "daily", "be:r_aroon", {"n": (14, 25), "lvl": (70, 90), "mode": ("down",)}, "", "short", S_IND30,
       "Aroon({n}) down crosses above Aroon up today with Aroon down >= {lvl}"),
    _b("trix_up", "daily", "be:r_trix", {"n": (9, 15), "zero": ("any", "trend"), "mode": ("up",)}, "", "long",
       S_IND30, "TRIX({n}) crosses above its 9-session signal today (zero {zero}: trend = only while TRIX > 0)"),
    _b("trix_down", "daily", "be:r_trix", {"n": (9, 15), "zero": ("any", "trend"), "mode": ("down",)}, "", "short",
       S_IND30, "TRIX({n}) crosses below its 9-session signal today (zero {zero}: trend = only while TRIX < 0)"),
    _b("vortex_up", "daily", "be:r_vortex", {"n": (14, 21), "trend": ("any", "sma50"), "mode": ("up",)}, "", "long",
       S_IND30, "Vortex({n}) VI+ crosses above VI- today (trend {trend}: sma50 = close above its 50-session mean)"),
    _b("vortex_down", "daily", "be:r_vortex", {"n": (14, 21), "trend": ("any", "sma50"), "mode": ("down",)}, "",
       "short", S_IND30, "Vortex({n}) VI- crosses above VI+ today (trend {trend}: sma50 = close below its 50-session "
       "mean)"),
    _b("hull_up", "daily", "be:r_hull", {"n": (20, 50), "trend": ("any", "sma200"), "mode": ("up",)}, "", "long",
       S_IND30, "the Hull moving average HMA({n}) turns up today (rising after falling) with the close above it (trend "
       "{trend}: sma200 = close above its 200-session mean)"),
    _b("hull_down", "daily", "be:r_hull", {"n": (20, 50), "trend": ("any", "sma200"), "mode": ("down",)}, "", "short",
       S_IND30, "HMA({n}) turns down today with the close below it (trend {trend}: sma200 = close below its "
       "200-session mean)"),
    _b("cmf_up", "daily", "be:r_cmf", {"thr": (0.05, 0.1), "trend": ("any", "sma50"), "mode": ("up",)}, "", "long",
       S_IND30, "Chaikin Money Flow(20) crosses above +{thr} today (trend {trend})"),
    _b("cmf_down", "daily", "be:r_cmf", {"thr": (0.05, 0.1), "trend": ("any", "sma50"), "mode": ("down",)}, "",
       "short", S_IND30, "Chaikin Money Flow(20) crosses below -{thr} today (trend {trend})"),
    _b("force_up", "daily", "be:r_force", {"n": (22, 50), "k": (2, 13), "mode": ("up",)}, "", "long", S_IND30,
       "Elder: EMA({n}) of the close is rising and the {k}-session EMA of the force index ((close - previous close) x "
       "volume) crosses back above zero today (buy the dip in an up-trend)"),
    _b("force_down", "daily", "be:r_force", {"n": (22, 50), "k": (2, 13), "mode": ("down",)}, "", "short", S_IND30,
       "Elder: EMA({n}) of the close is falling and the {k}-session EMA of the force index crosses back below zero "
       "today (sell the rally in a down-trend)"),
]
BLOCKS_BG30_IDX = [   # NIFTY 50 closes: options (directional structures) + NIFTY / BANKNIFTY futures
    _b("idx_trix_up", "idx_daily", "be:r_idx_trix", {"n": (9, 15), "zero": ("any", "trend"), "mode": ("up",)}, "",
       "long", S_IND30, "NIFTY 50 TRIX({n}) crosses above its 9-session signal today (zero {zero})"),
    _b("idx_trix_down", "idx_daily", "be:r_idx_trix", {"n": (9, 15), "zero": ("any", "trend"), "mode": ("down",)},
       "", "short", S_IND30, "NIFTY 50 TRIX({n}) crosses below its 9-session signal today (zero {zero})"),
    _b("idx_hull_up", "idx_daily", "be:r_idx_hull", {"n": (20, 50), "trend": ("any", "sma200"), "mode": ("up",)}, "",
       "long", S_IND30, "NIFTY 50's HMA({n}) turns up today with the close above it (trend {trend})"),
    _b("idx_hull_down", "idx_daily", "be:r_idx_hull", {"n": (20, 50), "trend": ("any", "sma200"), "mode": ("down",)},
       "", "short", S_IND30, "NIFTY 50's HMA({n}) turns down today with the close below it (trend {trend})"),
    _b("idx_roc_up", "idx_daily", "be:r_idx_roc", {"n": (10, 20), "trend": ("any", "sma200"), "mode": ("up",)}, "",
       "long", S_IND30, "NIFTY 50's {n}-session rate of change crosses above zero today (trend {trend})"),
    _b("idx_roc_down", "idx_daily", "be:r_idx_roc", {"n": (10, 20), "trend": ("any", "sma200"), "mode": ("down",)},
       "", "short", S_IND30, "NIFTY 50's {n}-session rate of change crosses below zero today (trend {trend})"),
]
BLOCKS_BG30_BN = [   # the BANKNIFTY agent: the same index blocks on BANK NIFTY's own closes
    dataclasses.replace(b, name="bn_" + b.name, fn="be:r_bn_" + b.fn[5:],
                        text=b.text.replace("NIFTY 50", "BANK NIFTY"))
    for b in BLOCKS_BG30_IDX]
BG30_BLOCKS = frozenset(b.name for b in BLOCKS_BG30 + BLOCKS_BG30_IDX + BLOCKS_BG30_BN)
BLOCK.update({b.name: b for b in BLOCKS_BG30 + BLOCKS_BG30_IDX + BLOCKS_BG30_BN})
# builder/v34 (bg31, 24 Dec 2026): more classic oscillators and bar patterns still missing from the grammar - Stochastic
# RSI, Awesome Oscillator, True Strength Index, Ultimate Oscillator, Kaufman's adaptive moving average, key-reversal
# days, volume climaxes and wide-range bars on the daily stock grid; Stochastic RSI / TSI / KAMA on the index closes
# (NIFTY 50; BANK NIFTY's own closes for the BANKNIFTY agent). Daily OHLCV and index closes only (every bundle already
# holds them); decided in the evening of t from data dated <= t, entered at the next open.
S_IND31 = ("Oscillator turns out of an extreme (Stochastic RSI, Ultimate Oscillator) and momentum crossovers (Awesome "
           "Oscillator, True Strength Index, an adaptive average) mark where a swing starts; a key-reversal day, a "
           "volume climax and a wide-range bar show one side exhausted or taking control. Common rules of public "
           "trading repositories and textbooks; no published result used.")
BLOCKS_BG31 = [   # daily stock: swing, futures (both sides), intraday next morning
    _b("stochrsi_up", "daily", "be:r_stochrsi", {"lvl": (20, 30), "trend": ("any", "sma200"), "mode": ("up",)}, "",
       "long", S_IND31, "Stochastic RSI(14, 14, 3) %K crosses back above {lvl} today (trend {trend}: sma200 = close "
       "above its 200-session mean)"),
    _b("stochrsi_down", "daily", "be:r_stochrsi", {"lvl": (20, 30), "trend": ("any", "sma200"), "mode": ("down",)},
       "", "short", S_IND31, "Stochastic RSI(14, 14, 3) %K crosses back below 100 - {lvl} today (trend {trend}: sma200 "
       "= close below its 200-session mean)"),
    _b("awesome_up", "daily", "be:r_awesome", {"kind": ("zero", "saucer"), "trend": ("any", "sma50"), "mode": ("up",)},
       "", "long", S_IND31, "Awesome Oscillator (SMA5 - SMA34 of the bar midpoint), kind {kind}: zero = crosses above "
       "zero today; saucer = above zero, two falling sessions, then up today (trend {trend})"),
    _b("awesome_down", "daily", "be:r_awesome", {"kind": ("zero", "saucer"), "trend": ("any", "sma50"),
                                                 "mode": ("down",)},
       "", "short", S_IND31, "Awesome Oscillator, kind {kind}: zero = crosses below zero today; saucer = below zero, "
       "two rising sessions, then down today (trend {trend})"),
    _b("tsi_up", "daily", "be:r_tsi", {"sig": (7, 13), "zero": ("any", "trend"), "mode": ("up",)}, "", "long",
       S_IND31, "True Strength Index(25, 13) crosses above its {sig}-session signal today (zero {zero}: trend = only "
       "while the TSI > 0)"),
    _b("tsi_down", "daily", "be:r_tsi", {"sig": (7, 13), "zero": ("any", "trend"), "mode": ("down",)}, "", "short",
       S_IND31, "True Strength Index(25, 13) crosses below its {sig}-session signal today (zero {zero}: trend = only "
       "while the TSI < 0)"),
    _b("uo_up", "daily", "be:r_uo", {"lvl": (30, 35), "trend": ("any", "sma200"), "mode": ("up",)}, "", "long",
       S_IND31, "Ultimate Oscillator(7, 14, 28) crosses back above {lvl} today (trend {trend})"),
    _b("uo_down", "daily", "be:r_uo", {"lvl": (30, 35), "trend": ("any", "sma200"), "mode": ("down",)}, "", "short",
       S_IND31, "Ultimate Oscillator(7, 14, 28) crosses back below 100 - {lvl} today (trend {trend})"),
    _b("kama_up", "daily", "be:r_kama", {"n": (10, 20), "trend": ("any", "sma200"), "mode": ("up",)}, "", "long",
       S_IND31, "the close crosses above Kaufman's adaptive moving average KAMA({n}, 2, 30) today (trend {trend})"),
    _b("kama_down", "daily", "be:r_kama", {"n": (10, 20), "trend": ("any", "sma200"), "mode": ("down",)}, "", "short",
       S_IND31, "the close crosses below KAMA({n}, 2, 30) today (trend {trend})"),
    _b("keyrev_up", "daily", "be:r_keyrev", {"n": (5, 10), "conf": ("close", "high"), "mode": ("up",)}, "", "long",
       S_IND31, "key-reversal day: today's low is below the lowest low of the previous {n} sessions and the close is "
       "above yesterday's {conf}"),
    _b("keyrev_down", "daily", "be:r_keyrev", {"n": (5, 10), "conf": ("close", "high"), "mode": ("down",)}, "",
       "short", S_IND31, "key-reversal day: today's high is above the highest high of the previous {n} sessions and "
       "the close is below yesterday's close (conf close) / yesterday's low (conf high); conf {conf}"),
    _b("climax_up", "daily", "be:r_climax", {"n": (50, 100), "pos": (0.5, 0.67), "mode": ("up",)}, "", "long",
       S_IND31, "selling climax: today's volume is above each of the previous {n} sessions', the close is below "
       "yesterday's and at least {pos} of the day's range above the low"),
    _b("climax_down", "daily", "be:r_climax", {"n": (50, 100), "pos": (0.5, 0.67), "mode": ("down",)}, "", "short",
       S_IND31, "buying climax: today's volume is above each of the previous {n} sessions', the close is above "
       "yesterday's and at least {pos} of the day's range below the high"),
    _b("wide_range_up", "daily", "be:r_wide_range", {"n": (7, 20), "trend": ("any", "sma50"), "mode": ("up",)}, "",
       "long", S_IND31, "wide-range bar: today's range is wider than each of the previous {n} sessions', the close is "
       "in its top quarter and above yesterday's high (trend {trend})"),
    _b("wide_range_down", "daily", "be:r_wide_range", {"n": (7, 20), "trend": ("any", "sma50"), "mode": ("down",)},
       "", "short", S_IND31, "wide-range bar: today's range is wider than each of the previous {n} sessions', the "
       "close is in its bottom quarter and below yesterday's low (trend {trend})"),
]
BLOCKS_BG31_IDX = [   # NIFTY 50 closes: options (directional structures) + NIFTY / BANKNIFTY futures
    _b("idx_stochrsi_up", "idx_daily", "be:r_idx_stochrsi", {"lvl": (20, 30), "trend": ("any", "sma200"),
                                                             "mode": ("up",)},
       "", "long", S_IND31, "NIFTY 50's Stochastic RSI(14, 14, 3) %K crosses back above {lvl} today (trend {trend})"),
    _b("idx_stochrsi_down", "idx_daily", "be:r_idx_stochrsi", {"lvl": (20, 30), "trend": ("any", "sma200"),
                                                               "mode": ("down",)},
       "", "short", S_IND31, "NIFTY 50's Stochastic RSI(14, 14, 3) %K crosses back below 100 - {lvl} today (trend "
       "{trend})"),
    _b("idx_tsi_up", "idx_daily", "be:r_idx_tsi", {"sig": (7, 13), "zero": ("any", "trend"), "mode": ("up",)}, "",
       "long", S_IND31, "NIFTY 50's True Strength Index(25, 13) crosses above its {sig}-session signal today (zero "
       "{zero})"),
    _b("idx_tsi_down", "idx_daily", "be:r_idx_tsi", {"sig": (7, 13), "zero": ("any", "trend"), "mode": ("down",)},
       "", "short", S_IND31, "NIFTY 50's True Strength Index(25, 13) crosses below its {sig}-session signal today "
       "(zero {zero})"),
    _b("idx_kama_up", "idx_daily", "be:r_idx_kama", {"n": (10, 20), "trend": ("any", "sma200"), "mode": ("up",)}, "",
       "long", S_IND31, "NIFTY 50's close crosses above KAMA({n}, 2, 30) today (trend {trend})"),
    _b("idx_kama_down", "idx_daily", "be:r_idx_kama", {"n": (10, 20), "trend": ("any", "sma200"), "mode": ("down",)},
       "", "short", S_IND31, "NIFTY 50's close crosses below KAMA({n}, 2, 30) today (trend {trend})"),
]
BLOCKS_BG31_BN = [   # the BANKNIFTY agent: the same index blocks on BANK NIFTY's own closes
    dataclasses.replace(b, name="bn_" + b.name, fn="be:r_bn_" + b.fn[5:],
                        text=b.text.replace("NIFTY 50", "BANK NIFTY"))
    for b in BLOCKS_BG31_IDX]
BG31_BLOCKS = frozenset(b.name for b in BLOCKS_BG31 + BLOCKS_BG31_IDX + BLOCKS_BG31_BN)
BLOCK.update({b.name: b for b in BLOCKS_BG31 + BLOCKS_BG31_IDX + BLOCKS_BG31_BN})
# builder/v11 (bg11): the futures agent's BUY side. Until bg10 the futures agent took only the sell / against / day
# side of the daily stock blocks; every long-only daily stock block (bg1 .. bg10; scheduled-event blocks excluded:
# a stock future carries no dividend and the event exits are CNC-specific) is added as a stock-FUTURES long.
BG11_FUT_LONG = frozenset(b.name for b in BLOCKS + BLOCKS_BG6 + BLOCKS_BG7 + BLOCKS_BG9 + BLOCKS_BG10
                          if b.grid == "daily" and b.side == "long"
                          and b.name not in ("split_runup", "pre_results", "div_runup"))
BG9_BLOCKS = frozenset(b.name for b in BLOCKS_BG9 + BLOCKS_BG9_IDX)
BG8_BLOCKS = frozenset(b.name for b in BLOCKS_BG8)
BG6_BLOCKS = frozenset(b.name for b in BLOCKS_BG6)
BG7_BLOCKS = frozenset(b.name for b in BLOCKS_BG7 + BLOCKS_BG7_IDX + BLOCKS_BG7_MIN)

PREV_EOD_FOR_INTRADAY = ("deliv_up", "deliv_down", "oi_long_buildup", "oi_short_buildup", "oi_short_covering",
                         "oi_long_unwinding", "ban_entry_short", "ban_entry_long", "inst_buy", "other_sell",
                         "results_up", "results_down", "vix_spike_losers", "vol_shock")


# ══════════════════════════════════════════════════════════════════════════
# exits
# ══════════════════════════════════════════════════════════════════════════
def _exits(agent: str) -> list:
    """(kind, params...) — params are round values; every exit has a hard time limit."""
    if agent == "intraday":
        out = [("time", "o1430"), ("time", "o1515")]
        out += [("bracket", s, rr) for s in (0.005, 0.01, 0.015) for rr in (1.5, 2.0, 3.0)]
        out += [("signal", "vwap")]
        return out
    if agent == "scalping":
        out = [("time_min", m) for m in (5, 10, 15, 25)]
        out += [("bracket_min", s, rr, 30) for s in (0.003, 0.005) for rr in (2.0, 3.0)]
        out += [("signal_min", "vwap", 30)]
        return out
    if agent == "swing":
        out = [("hold", h) for h in (2, 3, 5, 10, 20, 40, 60)]
        out += [("bracket_d", s, rr, mh) for s in (0.03, 0.05, 0.08) for rr in (2.0, 3.0) for mh in (20, 60)]
        out += [("signal_d", "sma10", 60)]
        return out
    if agent == "futures":
        out = [("hold", h) for h in (1, 2, 3, 5, 10)]
        out += [("bracket_d", s, rr, 10) for s in (0.015, 0.03) for rr in (2.0, 3.0)]
        out += [("signal_d", "sma10", 10)]
        return out
    if agent == "options":
        out = [("opt_hold", h) for h in (1, 3, 5)] + [("opt_expiry",)]
        out += [("opt_bracket", "1:3")]
        out += [("opt_signal", "sma10")]
        return out
    raise KeyError(agent)


FUT_MINUTE_EXITS = [("overnight",), ("hold_m", 5), ("time", "o1515"), ("bracket", 0.005, 3.0), ("signal", "vwap")]
OPTION_STRUCTURES = {"directional": ("long_atm", "debit_spread"), "neutral": ("short_strangle", "iron_condor")}
# bg24 (builder/v24, 11 Dec 2026): OUT-OF-THE-MONEY option buying - every long_atm sentence of bg23 gets a twin that
#   buys the strike nearest spot x (1 +- OTM_PCT) instead (call if bullish, put if bearish), same block, expiry, exit
#   and size (Rs 1 lakh of premium); the highest-convexity directional structure our end-of-day chains can test.
#   Kept out of OPTION_STRUCTURES so bg1-bg23 never change.
OPTION_STRUCTURES_BG24 = ("long_otm",)
OTM_PCT = 0.02
# bg25 (builder/v25, 11 Dec 2026): DIRECTIONAL OPTION SELLING - every long_atm sentence also gets two selling twins:
#   credit_spread  bullish: sell the put nearest spot x (1 - OTM_PCT), buy the put nearest spot x (1 - CREDIT_WING_PCT)
#                  (bull put spread); bearish: the call mirror (bear call spread); defined risk, Rs 1 lakh max loss
#   short_otm      bullish: sell the put nearest spot x (1 - OTM_PCT); bearish: sell the call nearest spot x (1 + OTM_PCT)
#                  (naked, unlimited risk), Rs 5 lakh of margin at the lab's 12 % of spot notional
OPTION_STRUCTURES_BG25 = ("credit_spread", "short_otm")
CREDIT_WING_PCT = 0.05
OPTION_EXPIRY = ("weekly", "monthly")


# ══════════════════════════════════════════════════════════════════════════
# candidates
# ══════════════════════════════════════════════════════════════════════════
@dataclasses.dataclass(frozen=True)
class Candidate:
    agent: str
    mtype: str
    block: str
    params: tuple             # ((name, value), ...)
    entry: str                # entry field (minute grid), "next_open" (daily), "close" (options)
    exit: tuple               # (kind, params...)
    instrument: str           # STOCKS | NIFTY | BANKNIFTY
    product: str              # mis | cnc | fut | opt (side-dependent for swing: "cnc/fut")
    structure: str = ""       # options: long_atm | debit_spread | short_strangle | iron_condor (+ expiry)
    universe: str = ""        # bg2 / bg3 (UNIVERSES); "" = a bg1 sentence (its implicit universe: implied_universe())
    size: str = ""            # bg3 only: the size regime of a sentence whose trade size builder/v3 changed (SIZE_C10);
    #                           "" = Rs 1 lakh per stock trade (every bg1 / bg2 sentence and bg3's unchanged twins)

    @property
    def version(self) -> str:
        if self.block in BG31_BLOCKS:
            return GRAMMAR_V31                # a bg31 block exists only in bg31 (every agent): always a new candidate
        if self.block in BG30_BLOCKS:
            return GRAMMAR_V30                # a bg30 block exists only in bg30 (every agent): always a new candidate
        if self.block in BG29_BLOCKS or (self.exit and self.exit[0] in TRAIL_KINDS + ATR_KINDS
                                         and self.block in BG29_TRAIL_BLOCKS):
            return GRAMMAR_V29                # a bg29 block, or a (ATR) trailing exit on a bg7-bg20 minute block: new
        if self.block in BG28_BLOCKS:
            return GRAMMAR_V28                # a bg28 block exists only in bg28 (every agent): always a new candidate
        if self.agent == AGENT_BN:
            return GRAMMAR_V27                # the BANKNIFTY agent exists only from bg27: always new
        st = self.structure.split(":")[0]
        if self.block in BG26_BLOCKS or (self.agent == "options" and st in OPTION_STRUCTURES_BG26) or (
                self.agent == "options" and self.block in NEUTRAL_BG26_BLOCKS and st in OPTION_STRUCTURES["neutral"]):
            return GRAMMAR_V26                # a bg26 sentence exists only in bg26: always new
        if self.agent == "options" and self.structure.split(":")[0] in OPTION_STRUCTURES_BG25:
            return GRAMMAR_V25                # a directional option-selling sentence exists only in bg25: always new
        if self.agent == "options" and self.structure.split(":")[0] in OPTION_STRUCTURES_BG24:
            return GRAMMAR_V24                # an OTM option-buying sentence exists only in bg24: always new
        if self.block in BG23_BLOCKS:
            return GRAMMAR_V23                # a bg23 block exists only in bg23: always a new candidate
        if self.block in BG22_BLOCKS:
            return GRAMMAR_V22                # a bg22 block exists only in bg22: always a new candidate
        if self.block in BG21_BLOCKS:
            return GRAMMAR_V21                # a bg21 block exists only in bg21: always a new candidate
        if self.block in BG20_BLOCKS:
            return GRAMMAR_V20                # a bg20 block exists only in bg20: always a new candidate
        if self.block in BG19_BLOCKS:
            return GRAMMAR_V19                # a bg19 block exists only in bg19: always a new candidate
        if self.block in BG18_BLOCKS:
            return GRAMMAR_V18                # a bg18 block exists only in bg18: always a new candidate
        if self.block in BG17_BLOCKS or (self.agent == "options" and self.block in BG14_BLOCKS):
            return GRAMMAR_V17                # a bg17 block / an options sentence on a bg14 index block: always new
        if self.block in BG16_BLOCKS:
            return GRAMMAR_V16                # a bg16 block exists only in bg16: always a new candidate
        if self.block in BG15_BLOCKS:
            return GRAMMAR_V15                # a bg15 block exists only in bg15: always a new candidate
        if self.block in BG14_BLOCKS:
            return GRAMMAR_V14                # a bg14 block exists only in bg14: always a new candidate
        if self.block in BG8_BLOCKS and self.agent == "intraday":
            return GRAMMAR_V13                # an intraday event sentence exists only in bg13: always a new candidate
        if self.block in BG12_BLOCKS:
            return GRAMMAR_V12                # a bg12 block exists only in bg12: always a new candidate
        if self.agent == "futures" and self.instrument == "STOCKS" and self.block in BG11_FUT_LONG:
            return GRAMMAR_V11                # a futures-agent LONG stock sentence exists only in bg11: always new
        if self.block in BG10_BLOCKS:
            return GRAMMAR_V10                # a bg10 block exists only in bg10: always a new candidate
        if self.block in BG9_BLOCKS:
            return GRAMMAR_V9                 # a bg9 block exists only in bg9: always a new candidate
        if self.block in BG8_BLOCKS:
            return GRAMMAR_V8                 # a bg8 block exists only in bg8: always a new candidate
        if self.block in BG7_BLOCKS or (self.block in BG6_BLOCKS and self.agent == "intraday"):
            return GRAMMAR_V7                 # bg7 blocks, and bg6 blocks traded intraday: only in bg7, always new
        if self.block in BG6_BLOCKS:
            return GRAMMAR_V6                 # a bg6 block exists only in bg6: always a new candidate
        if self.exit and self.exit[0] in ATR_KINDS:
            return GRAMMAR_V5                 # an ATR-trailing sentence exists only in bg5: always a new candidate
        if self.exit and self.exit[0] in TRAIL_KINDS:
            return GRAMMAR_V4                 # a trailing-exit sentence exists only in bg4: always a new candidate
        if self.size:
            return GRAMMAR_V3
        return GRAMMAR_V2 if self.universe else GRAMMAR_V1

    def _key(self, version: str, universe: str, size: str = "") -> str:
        body = [version, self.agent, self.mtype, self.block, [list(p) for p in self.params], self.entry,
                list(self.exit), self.instrument, self.product, self.structure]
        if universe:
            body.append(universe)
        if size:
            body.append(size)
        return json.dumps(body, separators=(",", ":"))

    @property
    def key(self) -> str:
        """The identity across batches (never re-tested). A bg1 / bg2 sentence keeps its key byte for byte; a bg3
        sentence of unchanged size IS its bg2 sentence (size ""), a re-sized one has its own bg3 key."""
        return self._key(self.version, self.universe, self.size)

    @property
    def v1_key(self) -> str | None:
        """The bg1 key of the SAME sentence: a bg2 candidate whose universe is the one bg1 used implicitly is the bg1
        candidate (never drawn again once its bg1 key was drawn). None when the universe is new (no bg1 twin)."""
        if self.structure.split(":")[0] in OPTION_STRUCTURES_BG24 + OPTION_STRUCTURES_BG25 or \
                self.version in (GRAMMAR_V26, GRAMMAR_V27, GRAMMAR_V28, GRAMMAR_V29, GRAMMAR_V30,
                                 GRAMMAR_V31):
            return None                      # bg24 OTM option buying is new: no twin in bg1 / bg2
        if self.size or (self.exit and self.exit[0] in TRAIL_KINDS + ATR_KINDS) or self.block in BG6_BLOCKS | BG7_BLOCKS | BG8_BLOCKS | BG9_BLOCKS | BG10_BLOCKS | BG12_BLOCKS | BG14_BLOCKS | BG15_BLOCKS | BG16_BLOCKS | BG17_BLOCKS | BG18_BLOCKS | BG19_BLOCKS | BG20_BLOCKS | BG21_BLOCKS | BG22_BLOCKS | BG23_BLOCKS or (
                self.agent == "futures" and self.instrument == "STOCKS" and self.block in BG11_FUT_LONG):
            return None                      # a re-sized bg3 / a bg4 trailing sentence is new: no twin in bg1 / bg2
        if not self.universe:
            return self.key
        if self.universe != implied_universe(self.agent, self.block, self.instrument):
            return None
        return self._key(GRAMMAR_V1, "")

    @property
    def stock_universe(self) -> str:
        """The universe the engine applies (bg1: the implicit one)."""
        return self.universe or implied_universe(self.agent, self.block, self.instrument)

    @property
    def cell(self) -> str:
        return f"{self.agent}|{self.mtype}"

    @property
    def kw(self) -> dict:
        return dict(self.params)

    @property
    def grid(self) -> str:
        return BLOCK[self.block].grid if not (self.agent == "intraday" and BLOCK[self.block].grid == "daily") \
            else "prev_eod"

    @property
    def horizon(self) -> str:
        return "intraday" if self.agent in ("intraday", "scalping") or self.exit[0] in ("time", "bracket", "signal") \
            or (self.agent == AGENT_BN and self.grid == "idx_minute") else "positional"

    @property
    def single(self) -> bool:
        return self.instrument in ("NIFTY", "BANKNIFTY")

    def signature(self) -> tuple:
        """Fields compared by the near-duplicate rule (besides the fixed agent / market / block / exit kind)."""
        sig = tuple(v for _k, v in self.params) + (self.entry, self.structure) + tuple(self.exit[1:])
        return sig + (self.universe,) if self.universe else sig

    def to_json(self) -> dict:
        d = {"agent": self.agent, "mtype": self.mtype, "block": self.block, "params": [list(p) for p in self.params],
             "entry": self.entry, "exit": list(self.exit), "instrument": self.instrument, "product": self.product,
             "structure": self.structure}
        if self.universe:                    # a bg1 candidate's JSON is unchanged
            d["universe"] = self.universe
        if self.size:                        # a bg1 / bg2 candidate's JSON is unchanged
            d["size"] = self.size
        return d

    @staticmethod
    def from_json(d: dict) -> "Candidate":
        return Candidate(d["agent"], d["mtype"], d["block"], tuple(tuple(p) for p in d["params"]), d["entry"],
                         tuple(d["exit"]), d["instrument"], d["product"], d.get("structure", ""),
                         d.get("universe", "") or "", d.get("size", "") or "")


def exec_grid(agent: str, block: str) -> str:
    """The grid a sentence EXECUTES on: an intraday sentence on a daily block runs on the minute grid (prev_eod)."""
    g = BLOCK[block].grid
    return "prev_eod" if (agent == "intraday" and g == "daily") else g


def implied_universe(agent: str, block: str, instrument: str) -> str:
    """The universe a bg1 sentence used implicitly: index instruments -> INDEX; stock sentences on the minute grid
    (incl. intraday on a daily block) -> NIFTY100 (the 97); stock sentences on the daily grid -> TOP500."""
    if instrument in ("NIFTY", "BANKNIFTY"):
        return "INDEX"
    return "NIFTY100" if exec_grid(agent, block) in ("minute", "prev_eod", "idx_minute") else "TOP500"


def universes_for(agent: str, block: str, instrument: str) -> tuple:
    """bg2's universe choices of a sentence."""
    if instrument in ("NIFTY", "BANKNIFTY"):
        return ("INDEX",)
    return MINUTE_UNIVERSES if exec_grid(agent, block) in ("minute", "prev_eod", "idx_minute") else DAILY_UNIVERSES


def size_regime(agent: str, block: str, params, instrument: str) -> str:
    """bg3: the size regime of a sentence, from how the engine BOOKS its trades (builder_engine.cost_kind):
      SIZE_C10  at least one trade is an MIS stock trade (intraday, scalping) or a stock trade at futures costs (the
                futures agent's stock sentences; swing shorts), or the sentence is an OPTIONS sentence (its lots
                follow the capital: builder_options.option_lots) - the sizes builder/v3 changed
      ""        every trade keeps its builder/v1 size: swing sentences that only go long (CNC delivery; the block's
                story side is "long", or a "day" block on an up day) and index FUTURES (1 real lot)."""
    if agent == "options":
        return SIZE_C10
    if instrument in ("NIFTY", "BANKNIFTY"):
        return SIZE_LEGACY
    if agent in ("intraday", "scalping", "futures"):
        return SIZE_C10
    b = BLOCK[block]
    kw = dict(params)
    long_only = b.side == "long" or (b.side == "day" and kw.get("day") == "up") or \
        (b.side == "side" and kw.get("side", 0) > 0)
    return SIZE_LEGACY if long_only else SIZE_C10


def _side_word(b: Block, params: dict) -> str:
    s = b.side
    if s == "mode":
        m = params.get("mode")
        return {"cont": "with", "fade": "against", "go": "with", "hivol_go": "with", "lowvol_fade": "against",
                "rev": "long", "rebound": "against"}.get(m, m)
    if s == "day":
        return "with"
    if s == "side":
        return "long" if params.get("side", 1) > 0 else "short"
    return s


def _entries(agent: str, b: Block) -> list:
    if agent == "intraday":
        if b.grid == "daily":
            return ["o0915", "o0920"]
        order = ["o0915", "o0920", "o0930", "o0945"]
        if b.ready not in order:
            return []
        i = order.index(b.ready)
        return order[i:i + 2]
    if agent == "scalping":
        order = ["o0915", "o0920", "o0930", "o0945"]
        if b.ready not in order:
            return []
        i = order.index(b.ready)
        return order[i:i + 2]
    return []


def grammar(agent: str, version: str | None = None) -> list:
    """Every sentence of one agent's grammar, without the market type (a fixed order). bg1: 7-tuples (instrument,
    product, block, params, entry, exit, structure); bg2: the same rows, each repeated once per universe choice
    (universes_for) with the universe appended (8-tuples); bg3: bg2's rows with the size regime appended (9-tuples,
    size_regime(): "c10" or "")."""
    version = version or GRAMMAR_VERSION
    if agent == AGENT_BN:
        return _grammar_bn(version)
    if version == GRAMMAR_V31:
        return _grammar_bg31(agent)
    if version == GRAMMAR_V30:
        return _grammar_bg30(agent)
    if version == GRAMMAR_V29:
        return _grammar_bg29(agent)
    if version == GRAMMAR_V28:
        return _grammar_bg28(agent)
    if version == GRAMMAR_V27:
        return grammar(agent, GRAMMAR_V26)        # bg27 adds only the BANKNIFTY agent: the five others are bg26's
    if version == GRAMMAR_V1:
        return _grammar_bg1(agent)
    if version == GRAMMAR_V4:
        return _grammar_bg4(agent)
    if version == GRAMMAR_V5:
        return _grammar_bg5(agent)
    if version == GRAMMAR_V6:
        return _grammar_bg6(agent)
    if version == GRAMMAR_V7:
        return _grammar_bg7(agent)
    if version == GRAMMAR_V8:
        return _grammar_bg8(agent)
    if version == GRAMMAR_V9:
        return _grammar_bg9(agent)
    if version == GRAMMAR_V10:
        return _grammar_bg10(agent)
    if version == GRAMMAR_V11:
        return _grammar_bg11(agent)
    if version == GRAMMAR_V12:
        return _grammar_bg12(agent)
    if version == GRAMMAR_V13:
        return _grammar_bg13(agent)
    if version == GRAMMAR_V14:
        return _grammar_bg14(agent)
    if version == GRAMMAR_V15:
        return _grammar_bg15(agent)
    if version == GRAMMAR_V16:
        return _grammar_bg16(agent)
    if version == GRAMMAR_V17:
        return _grammar_bg17(agent)
    if version == GRAMMAR_V18:
        return _grammar_bg18(agent)
    if version == GRAMMAR_V19:
        return _grammar_bg19(agent)
    if version == GRAMMAR_V20:
        return _grammar_bg20(agent)
    if version == GRAMMAR_V21:
        return _grammar_bg21(agent)
    if version == GRAMMAR_V22:
        return _grammar_bg22(agent)
    if version == GRAMMAR_V23:
        return _grammar_bg23(agent)
    if version == GRAMMAR_V24:
        return _grammar_bg24(agent)
    if version == GRAMMAR_V25:
        return _grammar_bg25(agent)
    if version == GRAMMAR_V26:
        return _grammar_bg26(agent)
    if version not in (GRAMMAR_V2, GRAMMAR_V3):
        raise KeyError(version)
    out = []
    for row in _grammar_bg1(agent):
        for u in universes_for(agent, row[2], row[0]):
            out.append(row + (u,))
    if version == GRAMMAR_V3:
        out = [row + (size_regime(agent, row[2], row[3], row[0]),) for row in out]
    return out


TRAIL_EXITS = {"intraday": [("trail", 0.005), ("trail", 0.01), ("trail_be", 0.005), ("trail_be", 0.01)],
               "scalping": [("trail_min", 0.003, 30), ("trail_min", 0.005, 30), ("trail_be_min", 0.003, 30),
                            ("trail_be_min", 0.005, 30)]}


def _grammar_bg4(agent: str) -> list:
    """bg3 byte for byte, then (intraday / scalping only) one row per distinct bg3 minute-grid sentence without its
    exit, for each trailing exit of TRAIL_EXITS, in bg3's order (first occurrence)."""
    base = grammar(agent, GRAMMAR_V3)
    if agent not in TRAIL_EXITS:
        return base
    seen, extra = set(), []
    for row in base:
        inst, prod, block, p, entry, _ex, st, u, size = row
        if BLOCK[block].grid != "minute" or inst != "STOCKS":
            continue
        k = (inst, prod, block, p, entry, st, u, size)
        if k in seen:
            continue
        seen.add(k)
        for ex in TRAIL_EXITS[agent]:
            extra.append((inst, prod, block, p, entry, ex, st, u, size))
    return base + extra


ATR_EXITS = {"intraday": [("trail_atr", 0.5), ("trail_atr", 1.0), ("trail_be_atr", 0.5), ("trail_be_atr", 1.0)],
             "scalping": [("trail_atr_min", 0.25, 30), ("trail_atr_min", 0.5, 30), ("trail_be_atr_min", 0.25, 30),
                          ("trail_be_atr_min", 0.5, 30)]}


def _grammar_bg5(agent: str) -> list:
    """bg4 byte for byte, then the same sentences as bg4's trailing block (one per distinct bg3 minute-grid stock
    sentence, bg3's order) with each ATR trailing exit of ATR_EXITS."""
    base = grammar(agent, GRAMMAR_V4)
    if agent not in ATR_EXITS:
        return base
    seen, extra = set(), []
    for row in grammar(agent, GRAMMAR_V3):
        inst, prod, block, p, entry, _ex, st, u, size = row
        if BLOCK[block].grid != "minute" or inst != "STOCKS":
            continue
        k = (inst, prod, block, p, entry, st, u, size)
        if k in seen:
            continue
        seen.add(k)
        for ex in ATR_EXITS[agent]:
            extra.append((inst, prod, block, p, entry, ex, st, u, size))
    return base + extra


BG8_EXITS = {"pre_results": [("event",)] + [("bracket_d", s, rr, 20) for s in (0.03, 0.05) for rr in (2.0, 3.0)],
             "div_runup": [("event",)]}


def _grammar_bg8(agent: str) -> list:
    """bg7 byte for byte, then the BLOCKS_BG8 swing sentences (CNC longs; exits BG8_EXITS: the event exit = sell at the
    close before the event, and for the results run-up also the 3 / 5 % brackets within 20 sessions), every universe."""
    base = grammar(agent, GRAMMAR_V7)
    if agent != "swing":
        return base
    extra = []
    for b in BLOCKS_BG8:
        for p in b.combos():
            for ex in BG8_EXITS[b.name]:
                row = ("STOCKS", "cnc/fut", b.name, p, "next_open", ex, "")
                for u in universes_for(agent, b.name, "STOCKS"):
                    extra.append(row + (u, size_regime(agent, b.name, p, "STOCKS")))
    return base + extra


def _grammar_bg9(agent: str) -> list:
    """bg8 byte for byte, then the bg9 sentences:
      swing, futures   BLOCKS_BG9 pairs reversion under bg1's daily rules (swing: both sides, every exit; futures:
                       the sell side), bg2's universes, bg3's size regime
      intraday         BLOCKS_BG9 traded intraday the next morning (entries 09:15 / 09:20, intraday exits: bg7's
                       previous-evening rule)
      options          BLOCKS_BG9_IDX vrp_rich on NIFTY / BANKNIFTY, NEUTRAL structures (short strangle, iron
                       condor) x weekly / monthly x every options exit (the signal exit = VIX back under its median)"""
    base = grammar(agent, GRAMMAR_V8)
    rows = []
    if agent in ("swing", "futures"):
        rows += _grammar_bg1(agent, BLOCKS_BG9)
    elif agent == "intraday":
        for b in BLOCKS_BG9:
            for p in b.combos():
                for en in ("o0915", "o0920"):
                    for ex in _exits(agent):
                        if ex[0] == "time" and ENTRY_MIN[ex[1]] <= ENTRY_MIN[en] + 30:
                            continue
                        rows.append(("STOCKS", "mis", b.name, p, en, ex, ""))
    elif agent == "options":
        for b in BLOCKS_BG9_IDX:
            for inst in ("NIFTY", "BANKNIFTY"):
                for p in b.combos():
                    for st in OPTION_STRUCTURES["neutral"]:
                        for exp in OPTION_EXPIRY:
                            for ex in _exits(agent):
                                if ex[0] == "opt_signal":
                                    ex = ("opt_signal", "vix_pct50")
                                rows.append((inst, "opt", b.name, p, "close", ex, f"{st}:{exp}"))
    extra = []
    for row in rows:
        for u in universes_for(agent, row[2], row[0]):
            extra.append(row + (u, size_regime(agent, row[2], row[3], row[0])))
    return base + extra


def _grammar_bn(version: str) -> list:
    """The BANKNIFTY agent's sentences (9-tuples, universe INDEX): none before bg27; bg27:
      futures  BLOCKS_BN_DAILY x every combo x the futures exits (time-series momentum: TSMOM_EXITS), next open
      options  BLOCKS_BN_DAILY x every combo x the directional structures (bn_idx_calm also the neutral ones) x
               weekly / monthly x every options exit (a neutral sentence's signal exit = VIX under its median)
      minute   BLOCKS_BN_MIN x every combo x (IDX_MIN_EXITS + the scalping exits), from the block's ready time, and
               bg26's BLOCKS_BG26_IDXMIN x the scalping exits (bg26's own index-minute exits stay the futures agent's)"""
    if VERSIONS.index(version) < VERSIONS.index(GRAMMAR_V27):
        return []
    if VERSIONS.index(version) >= VERSIONS.index(GRAMMAR_V31):
        return _grammar_bn(GRAMMAR_V30) + _grammar_bn_bg31()
    if VERSIONS.index(version) >= VERSIONS.index(GRAMMAR_V30):
        return _grammar_bn(GRAMMAR_V29) + _grammar_bn_bg30()
    if VERSIONS.index(version) >= VERSIONS.index(GRAMMAR_V29):
        return _grammar_bn(GRAMMAR_V28) + _grammar_bn_bg29()
    if VERSIONS.index(version) >= VERSIONS.index(GRAMMAR_V28):
        return _grammar_bn(GRAMMAR_V27) + _grammar_bn_bg28()
    fut, opt, mins = [], [], []
    direc = OPTION_STRUCTURES["directional"] + OPTION_STRUCTURES_BG24 + OPTION_STRUCTURES_BG25
    neutral = OPTION_STRUCTURES["neutral"] + OPTION_STRUCTURES_BG26
    for b in BLOCKS_BN_DAILY:
        fx = TSMOM_EXITS if b.fn == "be:r_bn_idx_tsmom" else _exits("futures")
        for p in b.combos():
            for ex in fx:
                fut.append(("BANKNIFTY", "fut", b.name, p, "next_open", ex, "", "INDEX", SIZE_LEGACY))
            for st in direc + (neutral if b.name == "bn_idx_calm" else ()):
                for exp in OPTION_EXPIRY:
                    for ex in _exits("options"):
                        if ex[0] == "opt_signal" and st in neutral:
                            ex = ("opt_signal", "vix_pct50")
                        opt.append(("BANKNIFTY", "opt", b.name, p, "close", ex, f"{st}:{exp}", "INDEX", SIZE_C10))
    scalp = _exits("scalping")
    for b in BLOCKS_BN_MIN:
        for p in b.combos():
            for ex in IDX_MIN_EXITS + scalp:
                mins.append(("BANKNIFTY", "fut", b.name, p, b.ready, ex, "", "INDEX", SIZE_LEGACY))
    for b in BLOCKS_BG26_IDXMIN:
        for p in b.combos():
            for ex in scalp:
                mins.append(("BANKNIFTY", "fut", b.name, p, b.ready, ex, "", "INDEX", SIZE_LEGACY))
    return fut + opt + mins


BG28_DIRECTIONAL = OPTION_STRUCTURES["directional"] + OPTION_STRUCTURES_BG24 + OPTION_STRUCTURES_BG25


def _bg28_idx_rows(agent: str, instruments: tuple) -> list:
    """BLOCKS_BG28_IDX as index futures (every futures exit, next open) and as options (the directional structures
    long ATM / debit spread / long OTM / credit spread / short OTM x weekly / monthly x every options exit), 7-tuples."""
    rows = []
    for b in BLOCKS_BG28_IDX:
        for inst in instruments:
            for p in b.combos():
                if agent in ("futures", AGENT_BN):
                    for ex in _exits("futures"):
                        rows.append((inst, "fut", b.name, p, "next_open", ex, ""))
                if agent in ("options", AGENT_BN):
                    for st in BG28_DIRECTIONAL:
                        for exp in OPTION_EXPIRY:
                            for ex in _exits("options"):
                                rows.append((inst, "opt", b.name, p, "close", ex, f"{st}:{exp}"))
    return rows


def _grammar_bn_bg28() -> list:
    """The BANKNIFTY agent's bg28 sentences: BLOCKS_BG28_IDX (market-wide participant signals) on BANKNIFTY futures (1
    lot) and options (c10), universe INDEX."""
    return [row + ("INDEX", SIZE_C10 if row[1] == "opt" else SIZE_LEGACY)
            for row in _bg28_idx_rows(AGENT_BN, ("BANKNIFTY",))]


def _grammar_bg28(agent: str) -> list:
    """bg27 byte for byte, then (builder/v31) participant positioning and delivery / deal-streak rules:
      swing      BLOCKS_BG28 under bg1's daily rules (both sides, every exit)
      futures    BLOCKS_BG28 sell side under bg1's rules + buy side as stock-futures longs, and BLOCKS_BG28_IDX as
                 NIFTY / BANKNIFTY futures (every futures exit, 1 real lot)
      intraday   BLOCKS_BG28 the next morning (09:15 / 09:20, every intraday exit)
      options    BLOCKS_BG28_IDX on NIFTY / BANKNIFTY, the directional structures, weekly / monthly, every exit
      scalping   nothing
    (the BANKNIFTY agent: _grammar_bn_bg28)"""
    base = grammar(agent, GRAMMAR_V27)
    rows = []
    if agent in ("swing", "futures"):
        rows += _grammar_bg1(agent, BLOCKS_BG28)
    if agent == "futures":
        for b in BLOCKS_BG28:
            if b.side != "long":
                continue
            for p in b.combos():
                for ex in _exits(agent):
                    rows.append(("STOCKS", "fut", b.name, p, "next_open", ex, ""))
    if agent in ("futures", "options"):
        rows += _bg28_idx_rows(agent, ("NIFTY", "BANKNIFTY"))
    if agent == "intraday":
        for b in BLOCKS_BG28:
            for p in b.combos():
                for en in ("o0915", "o0920"):
                    for ex in _exits(agent):
                        if ex[0] == "time" and ENTRY_MIN[ex[1]] <= ENTRY_MIN[en] + 30:
                            continue
                        rows.append(("STOCKS", "mis", b.name, p, en, ex, ""))
    extra = []
    for row in rows:
        for u in universes_for(agent, row[2], row[0]):
            extra.append(row + (u, size_regime(agent, row[2], row[3], row[0])))
    return base + extra


def _bg29_idx_rows(agent: str, blocks: list, instruments: tuple) -> list:
    """Index daily blocks as index futures (every futures exit, next open) and as options (BG28_DIRECTIONAL x weekly /
    monthly x every options exit), 7-tuples (the bg28 index layout)."""
    rows = []
    for b in blocks:
        for inst in instruments:
            for p in b.combos():
                if agent in ("futures", AGENT_BN):
                    for ex in _exits("futures"):
                        rows.append((inst, "fut", b.name, p, "next_open", ex, ""))
                if agent in ("options", AGENT_BN):
                    for st in BG28_DIRECTIONAL:
                        for exp in OPTION_EXPIRY:
                            for ex in _exits("options"):
                                rows.append((inst, "opt", b.name, p, "close", ex, f"{st}:{exp}"))
    return rows


def _bg29_minute_exits(agent: str, ready: str) -> list:
    """The agent's minute exits from `ready` (a time exit > 30 minutes after it) + its trailing and ATR-trailing exits."""
    out = [ex for ex in _exits(agent) if not (ex[0] == "time" and ENTRY_ALL[ex[1]] <= ENTRY_ALL[ready] + 30)]
    return out + TRAIL_EXITS[agent] + ATR_EXITS[agent]


def _grammar_bn_bg29() -> list:
    """The BANKNIFTY agent's bg29 sentences: BLOCKS_BG29_BN (BANK NIFTY's own closes) as BANKNIFTY futures (1 lot) and
    options (c10), and BLOCKS_BG29_IDXMIN on BANKNIFTY futures (index-minute + scalping exits, from the ready time)."""
    rows = [row + ("INDEX", SIZE_C10 if row[1] == "opt" else SIZE_LEGACY)
            for row in _bg29_idx_rows(AGENT_BN, BLOCKS_BG29_BN, ("BANKNIFTY",))]
    for b in BLOCKS_BG29_IDXMIN:
        for p in b.combos():
            for ex in IDX_MIN_EXITS + _exits("scalping"):
                rows.append(("BANKNIFTY", "fut", b.name, p, b.ready, ex, "", "INDEX", SIZE_LEGACY))
    return rows


def _grammar_bg29(agent: str) -> list:
    """bg28 byte for byte, then (builder/v32):
      swing      BLOCKS_BG29 under bg1's daily rules (both sides, every exit)
      futures    BLOCKS_BG29 sell side under bg1's rules + buy side as stock-futures longs; BLOCKS_BG29_IDX as NIFTY /
                 BANKNIFTY futures (every futures exit); BLOCKS_BG29_IDXMIN on NIFTY / BANKNIFTY futures (IDX_MIN_EXITS)
      intraday   BLOCKS_BG29 the next morning (09:15 / 09:20); BLOCKS_BG29_MIN from each block's ready time (every
                 intraday exit + the trailing / ATR-trailing exits); then the trailing / ATR-trailing exits for every
                 BG29_TRAIL_BLOCKS sentence of bg28 (one per distinct sentence without its exit, bg28's order)
      scalping   BLOCKS_BG29_MIN (scalping exits + trailing / ATR-trailing within 30 minutes) and the same trail rows
      options    BLOCKS_BG29_IDX on NIFTY / BANKNIFTY, BG28_DIRECTIONAL, weekly / monthly, every exit
    (the BANKNIFTY agent: _grammar_bn_bg29)"""
    base = grammar(agent, GRAMMAR_V28)
    rows = []
    if agent in ("swing", "futures"):
        rows += _grammar_bg1(agent, BLOCKS_BG29)
    if agent == "futures":
        for b in BLOCKS_BG29:
            if b.side != "long":
                continue
            for p in b.combos():
                for ex in _exits(agent):
                    rows.append(("STOCKS", "fut", b.name, p, "next_open", ex, ""))
        for b in BLOCKS_BG29_IDXMIN:
            for inst in ("NIFTY", "BANKNIFTY"):
                for p in b.combos():
                    for ex in IDX_MIN_EXITS:
                        rows.append((inst, "fut", b.name, p, b.ready, ex, ""))
    if agent in ("futures", "options"):
        rows += _bg29_idx_rows(agent, BLOCKS_BG29_IDX, ("NIFTY", "BANKNIFTY"))
    if agent == "intraday":
        for b in BLOCKS_BG29:
            for p in b.combos():
                for en in ("o0915", "o0920"):
                    for ex in _exits(agent):
                        if ex[0] == "time" and ENTRY_MIN[ex[1]] <= ENTRY_MIN[en] + 30:
                            continue
                        rows.append(("STOCKS", "mis", b.name, p, en, ex, ""))
    if agent in ("intraday", "scalping"):
        for b in BLOCKS_BG29_MIN:
            for p in b.combos():
                for ex in _bg29_minute_exits(agent, b.ready):
                    rows.append(("STOCKS", "mis", b.name, p, b.ready, ex, ""))
    extra = []
    for row in rows:
        for u in universes_for(agent, row[2], row[0]):
            extra.append(row + (u, size_regime(agent, row[2], row[3], row[0])))
    if agent in ("intraday", "scalping"):
        seen = set()
        for row in base:
            inst, prod, block, p, entry, _ex, st, u, size = row
            if block not in BG29_TRAIL_BLOCKS or inst != "STOCKS":
                continue
            k = (inst, prod, block, p, entry, st, u, size)
            if k in seen:
                continue
            seen.add(k)
            for ex in TRAIL_EXITS[agent] + ATR_EXITS[agent]:
                extra.append((inst, prod, block, p, entry, ex, st, u, size))
    return base + extra


def _grammar_bn_bg30() -> list:
    """The BANKNIFTY agent's bg30 sentences: BLOCKS_BG30_BN (BANK NIFTY's own closes) as BANKNIFTY futures (1 lot) and
    options (c10), the bg29 index layout."""
    return [row + ("INDEX", SIZE_C10 if row[1] == "opt" else SIZE_LEGACY)
            for row in _bg29_idx_rows(AGENT_BN, BLOCKS_BG30_BN, ("BANKNIFTY",))]


def _grammar_bg30(agent: str) -> list:
    """bg29 byte for byte, then (builder/v33):
      swing      BLOCKS_BG30 under bg1's daily rules (both sides, every exit)
      futures    BLOCKS_BG30 sell side under bg1's rules + buy side as stock-futures longs; BLOCKS_BG30_IDX as NIFTY /
                 BANKNIFTY futures (every futures exit)
      intraday   BLOCKS_BG30 the next morning (09:15 / 09:20, every intraday exit)
      options    BLOCKS_BG30_IDX on NIFTY / BANKNIFTY, BG28_DIRECTIONAL, weekly / monthly, every exit
      scalping   nothing
    (the BANKNIFTY agent: _grammar_bn_bg30)"""
    base = grammar(agent, GRAMMAR_V29)
    rows = []
    if agent in ("swing", "futures"):
        rows += _grammar_bg1(agent, BLOCKS_BG30)
    if agent == "futures":
        for b in BLOCKS_BG30:
            if b.side != "long":
                continue
            for p in b.combos():
                for ex in _exits(agent):
                    rows.append(("STOCKS", "fut", b.name, p, "next_open", ex, ""))
    if agent in ("futures", "options"):
        rows += _bg29_idx_rows(agent, BLOCKS_BG30_IDX, ("NIFTY", "BANKNIFTY"))
    if agent == "intraday":
        for b in BLOCKS_BG30:
            for p in b.combos():
                for en in ("o0915", "o0920"):
                    for ex in _exits(agent):
                        if ex[0] == "time" and ENTRY_MIN[ex[1]] <= ENTRY_MIN[en] + 30:
                            continue
                        rows.append(("STOCKS", "mis", b.name, p, en, ex, ""))
    extra = []
    for row in rows:
        for u in universes_for(agent, row[2], row[0]):
            extra.append(row + (u, size_regime(agent, row[2], row[3], row[0])))
    return base + extra


def _grammar_bn_bg31() -> list:
    """The BANKNIFTY agent's bg31 sentences: BLOCKS_BG31_BN (BANK NIFTY's own closes) as BANKNIFTY futures (1 lot) and
    options (c10), the bg29 index layout."""
    return [row + ("INDEX", SIZE_C10 if row[1] == "opt" else SIZE_LEGACY)
            for row in _bg29_idx_rows(AGENT_BN, BLOCKS_BG31_BN, ("BANKNIFTY",))]


def _grammar_bg31(agent: str) -> list:
    """bg30 byte for byte, then (builder/v34):
      swing      BLOCKS_BG31 under bg1's daily rules (both sides, every exit)
      futures    BLOCKS_BG31 sell side under bg1's rules + buy side as stock-futures longs; BLOCKS_BG31_IDX as NIFTY /
                 BANKNIFTY futures (every futures exit)
      intraday   BLOCKS_BG31 the next morning (09:15 / 09:20, every intraday exit)
      options    BLOCKS_BG31_IDX on NIFTY / BANKNIFTY, BG28_DIRECTIONAL, weekly / monthly, every exit
      scalping   nothing
    (the BANKNIFTY agent: _grammar_bn_bg31)"""
    base = grammar(agent, GRAMMAR_V30)
    rows = []
    if agent in ("swing", "futures"):
        rows += _grammar_bg1(agent, BLOCKS_BG31)
    if agent == "futures":
        for b in BLOCKS_BG31:
            if b.side != "long":
                continue
            for p in b.combos():
                for ex in _exits(agent):
                    rows.append(("STOCKS", "fut", b.name, p, "next_open", ex, ""))
    if agent in ("futures", "options"):
        rows += _bg29_idx_rows(agent, BLOCKS_BG31_IDX, ("NIFTY", "BANKNIFTY"))
    if agent == "intraday":
        for b in BLOCKS_BG31:
            for p in b.combos():
                for en in ("o0915", "o0920"):
                    for ex in _exits(agent):
                        if ex[0] == "time" and ENTRY_MIN[ex[1]] <= ENTRY_MIN[en] + 30:
                            continue
                        rows.append(("STOCKS", "mis", b.name, p, en, ex, ""))
    extra = []
    for row in rows:
        for u in universes_for(agent, row[2], row[0]):
            extra.append(row + (u, size_regime(agent, row[2], row[3], row[0])))
    return base + extra


def _grammar_bg26(agent: str) -> list:
    """bg25 byte for byte, then
      futures  BLOCKS_BG26_IDXMIN on NIFTY / BANKNIFTY futures: every parameter, entry at the block's ready time,
               IDX_MIN_EXITS
      options  an ATM short_straddle / iron_fly twin of every short_strangle / iron_condor sentence (same instrument,
               block, parameters, expiry, exit, universe, size), then NEUTRAL_BG26_BLOCKS with every neutral structure
               (short strangle, iron condor, short straddle, iron fly) x weekly / monthly x every options exit (the
               signal exit = VIX back under its median, as every neutral sentence)
      others   nothing"""
    base = grammar(agent, GRAMMAR_V25)
    rows = []
    if agent == "futures":
        for b in BLOCKS_BG26_IDXMIN:
            for inst in ("NIFTY", "BANKNIFTY"):
                for p in b.combos():
                    for ex in IDX_MIN_EXITS:
                        rows.append((inst, "fut", b.name, p, b.ready, ex, ""))
    if agent == "options":
        twins = [row[:6] + (BG26_TWIN[row[6].split(":")[0]] + ":" + row[6].split(":", 1)[1],) + row[7:]
                 for row in base if row[6].split(":")[0] in BG26_TWIN]
        for name in NEUTRAL_BG26_BLOCKS:
            b = BLOCK[name]
            for inst in ("NIFTY", "BANKNIFTY"):
                for p in b.combos():
                    for st in OPTION_STRUCTURES["neutral"] + OPTION_STRUCTURES_BG26:
                        for exp in OPTION_EXPIRY:
                            for ex in _exits(agent):
                                if ex[0] == "opt_signal":
                                    ex = ("opt_signal", "vix_pct50")
                                rows.append((inst, "opt", b.name, p, "close", ex, f"{st}:{exp}"))
        base = base + twins
    extra = []
    for row in rows:
        for u in universes_for(agent, row[2], row[0]):
            extra.append(row + (u, size_regime(agent, row[2], row[3], row[0])))
    return base + extra


def _grammar_bg25(agent: str) -> list:
    """bg24 byte for byte, then DIRECTIONAL OPTION SELLING for the options agent: for every bg23 long_atm sentence one
    credit_spread twin, then one short_otm twin (same instrument, block, parameters, expiry, exit, universe, size)."""
    base = grammar(agent, GRAMMAR_V24)
    if agent != "options":
        return base
    atm = [row for row in base if row[6].startswith("long_atm:")]
    extra = [row[:6] + (st + ":" + row[6].split(":", 1)[1],) + row[7:] for st in OPTION_STRUCTURES_BG25 for row in atm]
    return base + extra


def _grammar_bg24(agent: str) -> list:
    """bg23 byte for byte, then OUT-OF-THE-MONEY option buying for the options agent: one long_otm twin of every bg23
    long_atm sentence (same instrument, block, parameters, expiry, exit, universe and size). Other agents: nothing."""
    base = grammar(agent, GRAMMAR_V23)
    if agent != "options":
        return base
    extra = [row[:6] + ("long_otm:" + row[6].split(":", 1)[1],) + row[7:]
             for row in base if row[6].startswith("long_atm:")]
    return base + extra


def _grammar_bg23(agent: str) -> list:
    """bg22 byte for byte, then option-chain sentiment in bg18's layout (swing / futures / intraday next morning:
    BLOCKS_BG23; options and NIFTY / BANKNIFTY futures: BLOCKS_BG23_IDX; scalping: nothing)."""
    base = grammar(agent, GRAMMAR_V22)
    rows = []
    if agent in ("swing", "futures"):
        rows += _grammar_bg1(agent, BLOCKS_BG23)
    if agent == "futures":
        for b in BLOCKS_BG23:
            if b.side != "long":
                continue
            for p in b.combos():
                for ex in _exits(agent):
                    rows.append(("STOCKS", "fut", b.name, p, "next_open", ex, ""))
        for b in BLOCKS_BG23_IDX:
            for inst in ("NIFTY", "BANKNIFTY"):
                for p in b.combos():
                    for ex in _exits(agent):
                        rows.append((inst, "fut", b.name, p, "next_open", ex, ""))
    if agent == "intraday":
        for b in BLOCKS_BG23:
            for p in b.combos():
                for en in ("o0915", "o0920"):
                    for ex in _exits(agent):
                        if ex[0] == "time" and ENTRY_MIN[ex[1]] <= ENTRY_MIN[en] + 30:
                            continue
                        rows.append(("STOCKS", "mis", b.name, p, en, ex, ""))
    if agent == "options":
        rows += _grammar_bg1(agent, BLOCKS_BG23_IDX)
    extra = []
    for row in rows:
        for u in universes_for(agent, row[2], row[0]):
            extra.append(row + (u, size_regime(agent, row[2], row[3], row[0])))
    return base + extra


def _grammar_bg22(agent: str) -> list:
    """bg21 byte for byte, then common screener / chart rules in bg18's layout:
      swing      BLOCKS_BG22 under bg1's daily rules (both sides)
      futures    BLOCKS_BG22 sell side under bg1's rules + buy side as stock-futures longs, and BLOCKS_BG22_IDX as
                 NIFTY / BANKNIFTY futures (both sides, every futures exit, 1 real lot)
      intraday   BLOCKS_BG22 the next morning (09:15 / 09:20)
      options    BLOCKS_BG22_IDX, directional structures, every expiry and exit
      scalping   nothing (no new minute rule)"""
    base = grammar(agent, GRAMMAR_V21)
    rows = []
    if agent in ("swing", "futures"):
        rows += _grammar_bg1(agent, BLOCKS_BG22)
    if agent == "futures":
        for b in BLOCKS_BG22:
            if b.side != "long":
                continue
            for p in b.combos():
                for ex in _exits(agent):
                    rows.append(("STOCKS", "fut", b.name, p, "next_open", ex, ""))
        for b in BLOCKS_BG22_IDX:
            for inst in ("NIFTY", "BANKNIFTY"):
                for p in b.combos():
                    for ex in _exits(agent):
                        rows.append((inst, "fut", b.name, p, "next_open", ex, ""))
    if agent == "intraday":
        for b in BLOCKS_BG22:
            for p in b.combos():
                for en in ("o0915", "o0920"):
                    for ex in _exits(agent):
                        if ex[0] == "time" and ENTRY_MIN[ex[1]] <= ENTRY_MIN[en] + 30:
                            continue
                        rows.append(("STOCKS", "mis", b.name, p, en, ex, ""))
    if agent == "options":
        rows += _grammar_bg1(agent, BLOCKS_BG22_IDX)
    extra = []
    for row in rows:
        for u in universes_for(agent, row[2], row[0]):
            extra.append(row + (u, size_regime(agent, row[2], row[3], row[0])))
    return base + extra


BG21_EVT_EXITS = [("event",)] + [("bracket_d", s, rr, 20) for s in (0.03, 0.05) for rr in (2.0, 3.0)]


def _grammar_bg21(agent: str) -> list:
    """bg20 byte for byte, then the wider internet survey's testable rules:
      swing      BLOCKS_BG21_EVT (CNC longs; the event exit for both modes, the 3 / 5 % brackets within 20 sessions
                 once - mode "pre" - since a bracket ignores the mode) and BLOCKS_BG21 under bg1's daily rules
      futures    BLOCKS_BG21 as stock-futures longs, BLOCKS_BG21_IDX as NIFTY / BANKNIFTY futures (every futures
                 exit) and BLOCKS_BG21_IDXMIN overnight from 15:21 (bg1's index-minute rule: overnight / hold_m 5)
      intraday   BLOCKS_BG21_EVT the next morning (09:15 / 09:20, mode "pre" only: an intraday exit ignores it)
      options    BLOCKS_BG21_IDX, directional structures, every expiry and exit
      scalping   nothing: the survey found no minute rule our data can test that bg1-bg20 do not already have"""
    base = grammar(agent, GRAMMAR_V20)
    rows = []
    if agent == "swing":
        for b in BLOCKS_BG21_EVT:
            for p in b.combos():
                for ex in BG21_EVT_EXITS:
                    if ex[0] != "event" and dict(p)["mode"] != "pre":
                        continue
                    rows.append(("STOCKS", "cnc/fut", b.name, p, "next_open", ex, ""))
        rows += _grammar_bg1(agent, BLOCKS_BG21)
    if agent == "futures":
        for b in BLOCKS_BG21:
            for p in b.combos():
                for ex in _exits(agent):
                    rows.append(("STOCKS", "fut", b.name, p, "next_open", ex, ""))
        for b in BLOCKS_BG21_IDX:
            for inst in ("NIFTY", "BANKNIFTY"):
                for p in b.combos():
                    for ex in _exits(agent):
                        rows.append((inst, "fut", b.name, p, "next_open", ex, ""))
        rows += _grammar_bg1(agent, BLOCKS_BG21_IDXMIN)
    if agent == "intraday":
        for b in BLOCKS_BG21_EVT:
            for p in b.combos():
                if dict(p)["mode"] != "pre":
                    continue
                for en in ("o0915", "o0920"):
                    for ex in _exits(agent):
                        if ex[0] == "time" and ENTRY_MIN[ex[1]] <= ENTRY_MIN[en] + 30:
                            continue
                        rows.append(("STOCKS", "mis", b.name, p, en, ex, ""))
    if agent == "options":
        rows += _grammar_bg1(agent, BLOCKS_BG21_IDX)
    extra = []
    for row in rows:
        for u in universes_for(agent, row[2], row[0]):
            extra.append(row + (u, size_regime(agent, row[2], row[3], row[0])))
    return base + extra


def _grammar_bg20(agent: str) -> list:
    """bg19 byte for byte, then regular calendar / anomaly rules for every agent (bg18's layout):
      swing      BLOCKS_BG20 under bg1's daily rules
      futures    BLOCKS_BG20 sell side under bg1's rules + buy side as stock-futures longs, and BLOCKS_BG20_IDX as
                 NIFTY / BANKNIFTY futures (both sides, every futures exit, 1 real lot)
      intraday   BLOCKS_BG20 the next morning (09:15 / 09:20) and BLOCKS_BG20_MIN from each block's ready time
      scalping   BLOCKS_BG20_MIN from each block's ready time
      options    BLOCKS_BG20_IDX, directional structures, every expiry and exit"""
    base = grammar(agent, GRAMMAR_V19)
    rows = []
    if agent in ("swing", "futures"):
        rows += _grammar_bg1(agent, BLOCKS_BG20)
    if agent == "futures":
        for b in BLOCKS_BG20:
            if b.side != "long":
                continue
            for p in b.combos():
                for ex in _exits(agent):
                    rows.append(("STOCKS", "fut", b.name, p, "next_open", ex, ""))
        for b in BLOCKS_BG20_IDX:
            for inst in ("NIFTY", "BANKNIFTY"):
                for p in b.combos():
                    for ex in _exits(agent):
                        rows.append((inst, "fut", b.name, p, "next_open", ex, ""))
    if agent == "intraday":
        for b in BLOCKS_BG20:
            for p in b.combos():
                for en in ("o0915", "o0920"):
                    for ex in _exits(agent):
                        if ex[0] == "time" and ENTRY_MIN[ex[1]] <= ENTRY_MIN[en] + 30:
                            continue
                        rows.append(("STOCKS", "mis", b.name, p, en, ex, ""))
    if agent in ("intraday", "scalping"):
        for b in BLOCKS_BG20_MIN:
            for p in b.combos():
                for ex in _exits(agent):
                    if ex[0] == "time" and ENTRY_ALL[ex[1]] <= ENTRY_ALL[b.ready] + 30:
                        continue
                    rows.append(("STOCKS", "mis", b.name, p, b.ready, ex, ""))
    if agent == "options":
        rows += _grammar_bg1(agent, BLOCKS_BG20_IDX)
    extra = []
    for row in rows:
        for u in universes_for(agent, row[2], row[0]):
            extra.append(row + (u, size_regime(agent, row[2], row[3], row[0])))
    return base + extra


def _grammar_bg19(agent: str) -> list:
    """bg18 byte for byte, then the rest of the GitHub survey's testable rules for every agent (bg18's layout):
      swing      BLOCKS_BG19 under bg1's daily rules
      futures    BLOCKS_BG19 sell side under bg1's rules + buy side as stock-futures longs, and BLOCKS_BG19_IDX as
                 NIFTY / BANKNIFTY futures (both sides, every futures exit, 1 real lot)
      intraday   BLOCKS_BG19 the next morning (09:15 / 09:20) and BLOCKS_BG19_MIN from each block's ready time
      scalping   BLOCKS_BG19_MIN from each block's ready time
      options    BLOCKS_BG19_IDX, directional structures, every expiry and exit"""
    base = grammar(agent, GRAMMAR_V18)
    rows = []
    if agent in ("swing", "futures"):
        rows += _grammar_bg1(agent, BLOCKS_BG19)
    if agent == "futures":
        for b in BLOCKS_BG19:
            if b.side != "long":
                continue
            for p in b.combos():
                for ex in _exits(agent):
                    rows.append(("STOCKS", "fut", b.name, p, "next_open", ex, ""))
        for b in BLOCKS_BG19_IDX:
            for inst in ("NIFTY", "BANKNIFTY"):
                for p in b.combos():
                    for ex in _exits(agent):
                        rows.append((inst, "fut", b.name, p, "next_open", ex, ""))
    if agent == "intraday":
        for b in BLOCKS_BG19:
            for p in b.combos():
                for en in ("o0915", "o0920"):
                    for ex in _exits(agent):
                        if ex[0] == "time" and ENTRY_MIN[ex[1]] <= ENTRY_MIN[en] + 30:
                            continue
                        rows.append(("STOCKS", "mis", b.name, p, en, ex, ""))
    if agent in ("intraday", "scalping"):
        for b in BLOCKS_BG19_MIN:
            for p in b.combos():
                for ex in _exits(agent):
                    if ex[0] == "time" and ENTRY_ALL[ex[1]] <= ENTRY_ALL[b.ready] + 30:
                        continue
                    rows.append(("STOCKS", "mis", b.name, p, b.ready, ex, ""))
    if agent == "options":
        rows += _grammar_bg1(agent, BLOCKS_BG19_IDX)
    extra = []
    for row in rows:
        for u in universes_for(agent, row[2], row[0]):
            extra.append(row + (u, size_regime(agent, row[2], row[3], row[0])))
    return base + extra


def _grammar_bg18(agent: str) -> list:
    """bg17 byte for byte, then the GitHub survey's testable rules for every agent (bg17's layout):
      swing      BLOCKS_BG18 under bg1's daily rules
      futures    BLOCKS_BG18 sell side under bg1's rules + buy side as stock-futures longs, and BLOCKS_BG18_IDX as
                 NIFTY / BANKNIFTY futures (both sides, every futures exit, 1 real lot)
      intraday   BLOCKS_BG18 the next morning (09:15 / 09:20) and BLOCKS_BG18_MIN from each block's ready time
      scalping   BLOCKS_BG18_MIN from each block's ready time
      options    BLOCKS_BG18_IDX, directional structures, every expiry and exit"""
    base = grammar(agent, GRAMMAR_V17)
    rows = []
    if agent in ("swing", "futures"):
        rows += _grammar_bg1(agent, BLOCKS_BG18)
    if agent == "futures":
        for b in BLOCKS_BG18:
            if b.side != "long":
                continue
            for p in b.combos():
                for ex in _exits(agent):
                    rows.append(("STOCKS", "fut", b.name, p, "next_open", ex, ""))
        for b in BLOCKS_BG18_IDX:
            for inst in ("NIFTY", "BANKNIFTY"):
                for p in b.combos():
                    for ex in _exits(agent):
                        rows.append((inst, "fut", b.name, p, "next_open", ex, ""))
    if agent == "intraday":
        for b in BLOCKS_BG18:
            for p in b.combos():
                for en in ("o0915", "o0920"):
                    for ex in _exits(agent):
                        if ex[0] == "time" and ENTRY_MIN[ex[1]] <= ENTRY_MIN[en] + 30:
                            continue
                        rows.append(("STOCKS", "mis", b.name, p, en, ex, ""))
    if agent in ("intraday", "scalping"):
        for b in BLOCKS_BG18_MIN:
            for p in b.combos():
                for ex in _exits(agent):
                    if ex[0] == "time" and ENTRY_ALL[ex[1]] <= ENTRY_ALL[b.ready] + 30:
                        continue
                    rows.append(("STOCKS", "mis", b.name, p, b.ready, ex, ""))
    if agent == "options":
        rows += _grammar_bg1(agent, BLOCKS_BG18_IDX)
    extra = []
    for row in rows:
        for u in universes_for(agent, row[2], row[0]):
            extra.append(row + (u, size_regime(agent, row[2], row[3], row[0])))
    return base + extra


def _grammar_bg17(agent: str) -> list:
    """bg16 byte for byte, then something new for every agent:
      swing      BLOCKS_BG17 (Williams %R) under bg1's daily rules
      futures    BLOCKS_BG17 sell side under bg1's rules + buy side as stock-futures longs, and BLOCKS_BG17_IDX as
                 NIFTY / BANKNIFTY futures (both sides, every futures exit, 1 real lot)
      intraday   BLOCKS_BG17 the next morning (09:15 / 09:20) and BLOCKS_BG17_MIN from each block's ready time
      scalping   BLOCKS_BG17_MIN from each block's ready time
      options    BLOCKS_BG14 (the index trend rules, until now futures only) and BLOCKS_BG17_IDX, directional
                 structures, every expiry and exit (bg7's index layout)"""
    base = grammar(agent, GRAMMAR_V16)
    rows = []
    if agent in ("swing", "futures"):
        rows += _grammar_bg1(agent, BLOCKS_BG17)
    if agent == "futures":
        for b in BLOCKS_BG17:
            if b.side != "long":
                continue
            for p in b.combos():
                for ex in _exits(agent):
                    rows.append(("STOCKS", "fut", b.name, p, "next_open", ex, ""))
        for b in BLOCKS_BG17_IDX:
            for inst in ("NIFTY", "BANKNIFTY"):
                for p in b.combos():
                    for ex in _exits(agent):
                        rows.append((inst, "fut", b.name, p, "next_open", ex, ""))
    if agent == "intraday":
        for b in BLOCKS_BG17:
            for p in b.combos():
                for en in ("o0915", "o0920"):
                    for ex in _exits(agent):
                        if ex[0] == "time" and ENTRY_MIN[ex[1]] <= ENTRY_MIN[en] + 30:
                            continue
                        rows.append(("STOCKS", "mis", b.name, p, en, ex, ""))
    if agent in ("intraday", "scalping"):
        for b in BLOCKS_BG17_MIN:
            for p in b.combos():
                for ex in _exits(agent):
                    if ex[0] == "time" and ENTRY_ALL[ex[1]] <= ENTRY_ALL[b.ready] + 30:
                        continue
                    rows.append(("STOCKS", "mis", b.name, p, b.ready, ex, ""))
    if agent == "options":
        rows += _grammar_bg1(agent, BLOCKS_BG14 + BLOCKS_BG17_IDX)
    extra = []
    for row in rows:
        for u in universes_for(agent, row[2], row[0]):
            extra.append(row + (u, size_regime(agent, row[2], row[3], row[0])))
    return base + extra


def _grammar_bg16(agent: str) -> list:
    """bg15 byte for byte, then the BLOCKS_BG16 sentences under bg12's layout:
      swing      every block under bg1's daily rules (longs CNC, shorts stock futures; every exit)
      futures    the sell-side blocks under bg1's rules, then the buy-side blocks as stock-futures longs (as bg11)
      intraday   every block traded the next morning (entries 09:15 / 09:20, bg7's previous-evening rule)"""
    base = grammar(agent, GRAMMAR_V15)
    rows = []
    if agent in ("swing", "futures"):
        rows += _grammar_bg1(agent, BLOCKS_BG16)
    if agent == "futures":
        for b in BLOCKS_BG16:
            if b.side != "long":
                continue
            for p in b.combos():
                for ex in _exits(agent):
                    rows.append(("STOCKS", "fut", b.name, p, "next_open", ex, ""))
    if agent == "intraday":
        for b in BLOCKS_BG16:
            for p in b.combos():
                for en in ("o0915", "o0920"):
                    for ex in _exits(agent):
                        if ex[0] == "time" and ENTRY_MIN[ex[1]] <= ENTRY_MIN[en] + 30:
                            continue
                        rows.append(("STOCKS", "mis", b.name, p, en, ex, ""))
    extra = []
    for row in rows:
        for u in universes_for(agent, row[2], row[0]):
            extra.append(row + (u, size_regime(agent, row[2], row[3], row[0])))
    return base + extra


def _grammar_bg15(agent: str) -> list:
    """bg14 byte for byte, then (intraday, scalping) the BLOCKS_BG15 minute sentences from each block's ready time
    (09:45 / 11:00) with the agent's exits (a time exit must be > 30 minutes after the entry; ENTRY_ALL), NIFTY100 /
    NIFTY200, c10."""
    base = grammar(agent, GRAMMAR_V14)
    if agent not in ("intraday", "scalping"):
        return base
    rows = []
    for b in BLOCKS_BG15:
        for p in b.combos():
            for ex in _exits(agent):
                if ex[0] == "time" and ENTRY_ALL[ex[1]] <= ENTRY_ALL[b.ready] + 30:
                    continue
                rows.append(("STOCKS", "mis", b.name, p, b.ready, ex, ""))
    extra = []
    for row in rows:
        for u in universes_for(agent, row[2], row[0]):
            extra.append(row + (u, size_regime(agent, row[2], row[3], row[0])))
    return base + extra


def _grammar_bg14(agent: str) -> list:
    """bg13 byte for byte, then (futures agent only) the BLOCKS_BG14 index-futures trend sentences on NIFTY and
    BANKNIFTY (NIFTY 50's signal, as every earlier index block), next open: EMA / MACD blocks with every futures exit,
    the time-series-momentum blocks with the long holds TSMOM_EXITS (20 / 40 / 60 sessions, the sma10 signal within
    60); universe INDEX, size: 1 real lot (index futures keep their builder/v1 size)."""
    base = grammar(agent, GRAMMAR_V13)
    if agent != "futures":
        return base
    extra = []
    for b in BLOCKS_BG14:
        exits = TSMOM_EXITS if b.name.startswith("idx_tsmom") else _exits(agent)
        for inst in ("NIFTY", "BANKNIFTY"):
            for p in b.combos():
                for ex in exits:
                    row = (inst, "fut", b.name, p, "next_open", ex, "")
                    for u in universes_for(agent, b.name, inst):
                        extra.append(row + (u, size_regime(agent, b.name, p, inst)))
    return base + extra


def _grammar_bg13(agent: str) -> list:
    """bg12 byte for byte, then (intraday only) the BLOCKS_BG8 scheduled-event blocks (pre_results, div_runup) traded
    INTRADAY the morning after the signal (entries 09:15 / 09:20, every intraday exit, NIFTY100 / NIFTY200, c10):
    the event run-up captured one session at a time, closed the same day (bg7's previous-evening rule)."""
    base = grammar(agent, GRAMMAR_V12)
    if agent != "intraday":
        return base
    rows = []
    for b in BLOCKS_BG8:
        for p in b.combos():
            for en in ("o0915", "o0920"):
                for ex in _exits(agent):
                    if ex[0] == "time" and ENTRY_MIN[ex[1]] <= ENTRY_MIN[en] + 30:
                        continue
                    rows.append(("STOCKS", "mis", b.name, p, en, ex, ""))
    extra = []
    for row in rows:
        for u in universes_for(agent, row[2], row[0]):
            extra.append(row + (u, size_regime(agent, row[2], row[3], row[0])))
    return base + extra


def _grammar_bg12(agent: str) -> list:
    """bg11 byte for byte, then the BLOCKS_BG12 sentences:
      swing      every block under bg1's daily rules (longs CNC, shorts stock futures; every exit)
      futures    the sell-side blocks under bg1's rules, then the buy-side blocks as stock-futures longs (as bg11)
      intraday   every block traded the next morning (entries 09:15 / 09:20, bg7's previous-evening rule)"""
    base = grammar(agent, GRAMMAR_V11)
    rows = []
    if agent in ("swing", "futures"):
        rows += _grammar_bg1(agent, BLOCKS_BG12)
    if agent == "futures":
        for b in BLOCKS_BG12:
            if b.side != "long":
                continue
            for p in b.combos():
                for ex in _exits(agent):
                    rows.append(("STOCKS", "fut", b.name, p, "next_open", ex, ""))
    if agent == "intraday":
        for b in BLOCKS_BG12:
            for p in b.combos():
                for en in ("o0915", "o0920"):
                    for ex in _exits(agent):
                        if ex[0] == "time" and ENTRY_MIN[ex[1]] <= ENTRY_MIN[en] + 30:
                            continue
                        rows.append(("STOCKS", "mis", b.name, p, en, ex, ""))
    extra = []
    for row in rows:
        for u in universes_for(agent, row[2], row[0]):
            extra.append(row + (u, size_regime(agent, row[2], row[3], row[0])))
    return base + extra


def _grammar_bg11(agent: str) -> list:
    """bg10 byte for byte, then (futures agent only) every BG11_FUT_LONG block as a stock-futures LONG: next open,
    every futures exit, TOP500 / NIFTY100 / NIFTY200 (F&O names only, as every futures stock sentence), size c10, in
    the blocks' grammar order (bg1, bg6, bg7, bg9, bg10)."""
    base = grammar(agent, GRAMMAR_V10)
    if agent != "futures":
        return base
    extra = []
    for b in BLOCKS + BLOCKS_BG6 + BLOCKS_BG7 + BLOCKS_BG9 + BLOCKS_BG10:
        if b.name not in BG11_FUT_LONG:
            continue
        for p in b.combos():
            for ex in _exits(agent):
                row = ("STOCKS", "fut", b.name, p, "next_open", ex, "")
                for u in universes_for(agent, b.name, "STOCKS"):
                    extra.append(row + (u, size_regime(agent, b.name, p, "STOCKS")))
    return base + extra


def _grammar_bg10(agent: str) -> list:
    """bg9 byte for byte, then the bg10 sentences:
      swing, futures   BLOCKS_BG10 under bg1's daily rules (swing: both blocks, every exit; futures: the sell side)
      intraday         BLOCKS_BG10 traded the next morning (entries 09:15 / 09:20, bg7's previous-evening rule) and
                       BLOCKS_BG10_MIN from 09:45 (every intraday exit; a time exit must be > 30 minutes after entry)
      scalping         BLOCKS_BG10_MIN from 09:45 with the scalping exits"""
    base = grammar(agent, GRAMMAR_V9)
    rows = []
    if agent in ("swing", "futures"):
        rows += _grammar_bg1(agent, BLOCKS_BG10)
    if agent == "intraday":
        for b in BLOCKS_BG10:
            for p in b.combos():
                for en in ("o0915", "o0920"):
                    for ex in _exits(agent):
                        if ex[0] == "time" and ENTRY_MIN[ex[1]] <= ENTRY_MIN[en] + 30:
                            continue
                        rows.append(("STOCKS", "mis", b.name, p, en, ex, ""))
    if agent in ("intraday", "scalping"):
        for b in BLOCKS_BG10_MIN:
            for p in b.combos():
                for ex in _exits(agent):
                    if ex[0] == "time" and ENTRY_MIN[ex[1]] <= ENTRY_MIN[b.ready] + 30:
                        continue
                    rows.append(("STOCKS", "mis", b.name, p, b.ready, ex, ""))
    extra = []
    for row in rows:
        for u in universes_for(agent, row[2], row[0]):
            extra.append(row + (u, size_regime(agent, row[2], row[3], row[0])))
    return base + extra


def _grammar_bg7(agent: str) -> list:
    """bg6 byte for byte, then, in this order, the new bg7 sentences of each agent under bg1's exits / bg2's universes
    / bg3's size regime:
      swing, futures   BLOCKS_BG7 (every block; the futures rule takes the sell side) and BLOCKS_BG7_IDX (futures:
                       NIFTY / BANKNIFTY futures, both sides)
      options          BLOCKS_BG7_IDX (NIFTY / BANKNIFTY options, directional structures, every expiry and exit)
      intraday         every BLOCKS_BG6 / BLOCKS_BG7 daily STOCK block traded intraday the next morning (entries
                       09:15 / 09:20, intraday exits: bg1's previous-evening rule) and BLOCKS_BG7_MIN from 14:30
                       (exits: 15:15 time, every bracket, the VWAP signal)
      scalping         BLOCKS_BG7_MIN from 14:30 (scalping exits, all within 30 minutes)"""
    base = grammar(agent, GRAMMAR_V6)
    rows = []
    if agent in ("swing", "futures"):
        rows += _grammar_bg1(agent, BLOCKS_BG7)
        if agent == "futures":
            rows += _grammar_bg1(agent, BLOCKS_BG7_IDX)
    elif agent == "options":
        rows += _grammar_bg1(agent, BLOCKS_BG7_IDX)
    elif agent == "intraday":
        for b in BLOCKS_BG6 + BLOCKS_BG7:
            for p in b.combos():
                for en in ("o0915", "o0920"):
                    for ex in _exits(agent):
                        if ex[0] == "time" and ENTRY_MIN[ex[1]] <= ENTRY_MIN[en] + 30:
                            continue
                        rows.append(("STOCKS", "mis", b.name, p, en, ex, ""))
    if agent in ("intraday", "scalping"):
        for b in BLOCKS_BG7_MIN:
            for p in b.combos():
                for ex in _exits(agent):
                    if ex[0] == "time" and ENTRY_MIN[ex[1]] <= ENTRY_MIN[b.ready] + 30:
                        continue
                    rows.append(("STOCKS", "mis", b.name, p, b.ready, ex, ""))
    extra = []
    for row in rows:
        for u in universes_for(agent, row[2], row[0]):
            extra.append(row + (u, size_regime(agent, row[2], row[3], row[0])))
    return base + extra


def _grammar_bg6(agent: str) -> list:
    """bg5 byte for byte, then the BLOCKS_BG6 sentences of the swing / futures agents under the same rules as every
    earlier block (bg1's exits, bg2's universes, bg3's size regime), in BLOCKS_BG6 order."""
    base = grammar(agent, GRAMMAR_V5)
    if agent not in ("swing", "futures"):
        return base
    extra = []
    for row in _grammar_bg1(agent, BLOCKS_BG6):
        for u in universes_for(agent, row[2], row[0]):
            extra.append(row + (u, size_regime(agent, row[2], row[3], row[0])))
    return base + extra


def _grammar_bg1(agent: str, blocks: list | None = None) -> list:
    """bg1 exactly as frozen in builder/v1 (never edited); `blocks` (bg6) runs the same rules over a new block list."""
    BLOCKS = blocks if blocks is not None else globals()["BLOCKS"]   # noqa: N806 - the frozen loop text below
    out = []
    if agent in ("intraday", "scalping"):
        for b in BLOCKS:
            if b.grid == "minute" and b.ready != "o1521":
                pass
            elif agent == "intraday" and b.name in PREV_EOD_FOR_INTRADAY:
                pass
            else:
                continue
            for p in b.combos():
                for en in _entries(agent, b):
                    for ex in _exits(agent):
                        if agent == "intraday" and ex[0] == "time" and ENTRY_MIN[ex[1]] <= ENTRY_MIN[en] + 30:
                            continue
                        out.append(("STOCKS", "mis", b.name, p, en, ex, ""))
        return out
    if agent == "swing":
        for b in BLOCKS:
            if b.grid != "daily":
                continue
            for p in b.combos():
                exits = _exits(agent)
                if b.name == "split_runup":
                    exits = [("event",)] + [("bracket_d", s, rr, 40) for s in (0.05, 0.08) for rr in (2.0, 3.0)]
                for ex in exits:
                    out.append(("STOCKS", "cnc/fut", b.name, p, "next_open", ex, ""))
        return out
    if agent == "futures":
        for b in BLOCKS:
            if b.grid == "daily" and b.side in ("short", "against", "day", "with") and b.name != "split_runup":
                for p in b.combos():
                    for ex in _exits(agent):
                        out.append(("STOCKS", "fut", b.name, p, "next_open", ex, ""))
            elif b.grid == "idx_daily":
                for inst in ("NIFTY", "BANKNIFTY"):
                    for p in b.combos():
                        for ex in _exits(agent):
                            out.append((inst, "fut", b.name, p, "next_open", ex, ""))
            elif b.grid == "minute" and b.ready == "o1521":
                for p in b.combos():
                    for ex in (("overnight",), ("hold_m", 5)):
                        out.append(("STOCKS", "fut", b.name, p, "o1521", ex, ""))
            elif b.grid == "idx_minute":
                for inst in ("NIFTY", "BANKNIFTY"):
                    for p in b.combos():
                        exits = [("overnight",), ("hold_m", 5)] if b.ready == "o1521" else \
                            [("time", "o1515"), ("bracket", 0.005, 3.0), ("bracket", 0.0025, 3.0), ("signal", "vwap")]
                        for ex in exits:
                            en = b.ready if b.ready == "o1521" else "o0920" if p and dict(p).get("mode") == "go" \
                                else "o0915"
                            out.append((inst, "fut", b.name, p, en, ex, ""))
        return out
    if agent == "options":
        for b in BLOCKS:
            if b.grid != "idx_daily" and b.name != "expiry":
                continue
            if b.name == "expiry":
                combos = [(("when", "pre"), ("side", 0))]
                kinds = ("neutral",)
            else:
                combos = list(b.combos())
                kinds = ("directional", "neutral") if b.name in ("vix_high_index", "vix_spike_index") else \
                    ("directional",)
            for inst in ("NIFTY", "BANKNIFTY"):
                for p in combos:
                    for kind in kinds:
                        for st in OPTION_STRUCTURES[kind]:
                            for exp in OPTION_EXPIRY:
                                for ex in _exits(agent):
                                    if ex[0] == "opt_signal" and kind == "neutral":
                                        ex = ("opt_signal", "vix_pct50")
                                    out.append((inst, "opt", b.name, p, "close", ex, f"{st}:{exp}"))
        return out
    raise KeyError(agent)


def cell_grammar(agent: str, mtype: str, version: str | None = None) -> list:
    return [Candidate(agent, mtype, row[2], row[3], row[4], row[5], row[0], row[1], row[6],
                      row[7] if len(row) > 7 else "", row[8] if len(row) > 8 else "")
            for row in grammar(agent, version)]


def grammar_sizes(version: str | None = None) -> dict:
    return {a: len(grammar(a, version)) for a in agents_of(version)}


def near_duplicate(a: Candidate, b: Candidate) -> bool:
    """The fixed similarity rule (module docstring)."""
    if (a.agent, a.mtype, a.block, a.exit[0], a.instrument) != (b.agent, b.mtype, b.block, b.exit[0], b.instrument):
        return False
    sa, sb = a.signature(), b.signature()
    if len(sa) != len(sb):
        return False
    return sum(1 for x, y in zip(sa, sb) if x != y) <= 1


def _order_key(batch_id: str, cell: str, key: str, version: str | None = None) -> str:
    return hashlib.sha256(f"{version or GRAMMAR_VERSION}|{batch_id}|{cell}|{key}".encode()).hexdigest()


def never_drawn(c: Candidate, drawn: set) -> bool:
    """True when neither the candidate's key nor the key of its bg1 twin was drawn in an earlier batch (bg2 and bg3's
    unchanged-size sentences; a re-sized bg3 sentence has no twin: only its own bg3 key counts)."""
    if c.key in drawn:
        return False
    v1 = c.v1_key
    return not (v1 is not None and v1 in drawn)


def draw_batch(batch_id: str, drawn_keys, per_cell: int = PER_CELL, version: str | None = None) -> list:
    """The batch's candidates: per (agent, market type) cell the first `per_cell` of the hash-ordered grammar list that
    were never drawn before (drawn_keys; bg2: nor their bg1 twin) and are not near-duplicates of one already taken.
    Deterministic."""
    version = version or GRAMMAR_VERSION
    drawn = set(drawn_keys)
    out = []
    for agent in agents_of(version):
        for mt in MARKET_TYPES:
            pool = cell_grammar(agent, mt, version)
            pool.sort(key=lambda c: _order_key(batch_id, c.cell, c.key, version))
            taken = []
            for c in pool:
                if len(taken) >= per_cell:
                    break
                if not never_drawn(c, drawn):
                    continue
                if any(near_duplicate(c, t) for t in taken):
                    continue
                taken.append(c)
            out.extend(taken)
    return out


def candidate_id(batch_id: str, c: Candidate, k: int) -> str:
    return f"bld{batch_id}_{c.agent[:3]}_{c.mtype[:3].lower()}_{k:02d}_{hashlib.sha1(c.key.encode()).hexdigest()[:6]}"


# ══════════════════════════════════════════════════════════════════════════
# plain English (generated from the grammar)
# ══════════════════════════════════════════════════════════════════════════
MT_TEXT = {"RISING": "in a RISING market (NIFTY above a rising 50-day average)",
           "FALLING": "in a FALLING market (NIFTY below a falling 50-day average)",
           "SIDEWAYS": "in a SIDEWAYS market (neither rising nor falling)",
           "HIGH_VOL": "in a HIGH-VOLATILITY market (India VIX in the top quarter of its last year)"}


MODE_TEXT = {"cont": "trade with it", "fade": "trade against it", "lowvol_fade": "at most half the normal (no news: fade)",
             "hivol_go": "at least 3x the normal (news: follow)", "rev": "buy (reversal)", "cont_short": "sell",
             "go": "follow", "rebound": "rebound", "on": "on", "pre": "the session before"}


def _fmt_params(b: Block, params: dict) -> str:
    t = b.text
    for k, v in params.items():
        if isinstance(v, float):
            t = t.replace(f"{{{k}:%}}", f"{v * 100:g}%")
        if k == "mode":
            t = t.replace("{mode}", MODE_TEXT.get(str(v), str(v)))
        if k == "when":
            t = t.replace("{when}", MODE_TEXT.get(str(v), str(v)))
    try:
        return t.format(**params)
    except Exception:
        return t


def _exit_text(c: Candidate) -> str:
    e = c.exit
    k = e[0]
    if k == "time":
        return f"exit at {HHMM[e[1]]}"
    if k == "time_min":
        return f"exit {e[1]} minutes after entry"
    if k == "bracket":
        return f"stop {e[1]:.2%} / target {e[1] * e[2]:.2%} from entry (1:{e[2]:g}), else exit at 15:15"
    if k == "bracket_min":
        return f"stop {e[1]:.2%} / target {e[1] * e[2]:.2%} (1:{e[2]:g}), else exit {e[3]} minutes after entry"
    if k == "signal":
        return "exit when a 1-minute close crosses back through the session VWAP, else at 15:15"
    if k == "trail":
        return f"trailing stop {e[1]:.2%} behind the best price since entry, else exit at 15:15"
    if k == "trail_min":
        return f"trailing stop {e[1]:.2%} behind the best price since entry, else exit {e[2]} minutes after entry"
    if k == "trail_be":
        return (f"stop {e[1]:.2%}; after a {e[1]:.2%} move in favour the stop goes to breakeven and trails {e[1]:.2%} "
                f"behind the best price, else exit at 15:15")
    if k == "trail_be_min":
        return (f"stop {e[1]:.2%}; after a {e[1]:.2%} move in favour the stop goes to breakeven and trails {e[1]:.2%} "
                f"behind the best price, else exit {e[2]} minutes after entry")
    if k in ATR_KINDS:
        be = "trail_be" in k
        lim = f"exit {e[2]} minutes after entry" if k.endswith("_min") else "exit at 15:15"
        d = f"{e[1]:g} x ATR(14)"
        if be:
            return (f"stop {d}; after a {d} move in favour the stop goes to breakeven and trails {d} behind the best "
                    f"price, else {lim}")
        return f"trailing stop {d} behind the best price since entry, else {lim}"
    if k == "signal_min":
        return f"exit when a 1-minute close crosses back through the session VWAP, at the latest {e[2]} minutes after entry"
    if k == "hold":
        return f"hold {e[1]} session{'s' if e[1] > 1 else ''}, exit at the close"
    if k == "bracket_d":
        return (f"stop {e[1]:.0%} / target {e[1] * e[2]:.0%} on the daily range (1:{e[2]:g}), at the latest after "
                f"{e[3]} sessions")
    if k == "signal_d":
        return f"exit at the next open after a close through its 10-day average, at the latest after {e[2]} sessions"
    if k == "event":
        return "exit at the close of the session before the ex-date"
    if k == "overnight":
        return "hold overnight, exit at the next 09:15 auction"
    if k == "hold_m":
        return f"exit at 15:21 {e[1]} sessions later"
    if k == "opt_hold":
        return f"close at the official close {e[1]} session{'s' if e[1] > 1 else ''} later (or settle at expiry)"
    if k == "opt_expiry":
        return "hold to expiry (settled at intrinsic value)"
    if k == "opt_bracket":
        return ("debit: stop at -50 % / target at +150 % of the premium (1:3); credit: stop when the value doubles / "
                "target at half the credit; checked on official closes")
    if k == "opt_signal":
        return ("close when NIFTY's close crosses its 10-day average against the position" if e[1] == "sma10"
                else "close when India VIX falls below the median of its last year")
    return str(e)


def describe(c: Candidate) -> str:
    """Plain English, generated from the grammar (no free text)."""
    b = BLOCK[c.block]
    p = c.kw
    cond = _fmt_params(b, p)
    side = _side_word(b, p)
    if is_opt(c):
        st, exp = c.structure.split(":")
        what = {"long_atm": "buy the at-the-money call (put if the signal is bearish)",
                "long_otm": f"buy the call {OTM_PCT * 100:.0f} % out of the money (the put if the signal is bearish)",
                "credit_spread": f"sell the put {OTM_PCT * 100:.0f} % out of the money and buy the put "
                                 f"{CREDIT_WING_PCT * 100:.0f} % out (bull put spread; the bear call spread if the "
                                 f"signal is bearish)",
                "short_otm": f"sell the put {OTM_PCT * 100:.0f} % out of the money, naked (the call if the signal "
                             f"is bearish)",
                "short_straddle": "sell the at-the-money call and put (short straddle, naked)",
                "iron_fly": f"sell the at-the-money straddle with {IRON_FLY_WING_PCT * 100:.0f} % wings (iron fly)",
                "debit_spread": "buy a 2 %-wide debit spread in the signal's direction (bull call / bear put)",
                "short_strangle": "sell a 4 %-out-of-the-money strangle",
                "iron_condor": "sell a 4 % strangle with 3 % wings (iron condor)"}[st]
        lots = f" ({OPTION_SIZE_TEXT[c.size]})" if c.size else ""
        return (f"{c.instrument} options {MT_TEXT[c.mtype]}: when {cond}, {what} on the {exp} expiry at the next "
                f"session's official close (strikes from the previous session's real chain){lots}; {_exit_text(c)}.")
    inst = {"STOCKS": "stock", "NIFTY": "NIFTY future", "BANKNIFTY": "BANKNIFTY future"}[c.instrument]
    if c.universe and c.instrument == "STOCKS":
        inst = f"stock (universe: {UNIVERSE_TEXT[c.universe]})"
    dirn = {"long": "buy", "short": "sell short", "with": "trade", "against": "trade"}.get(side, side)
    tail = {"with": " in the direction of the move", "against": " against the move"}.get(side, "")
    if c.agent in ("intraday", "scalping"):
        when = ("the previous evening's data show that " + cond) if c.grid == "prev_eod" else cond
        prod = "MIS"
        ent = f"at {HHMM[c.entry]}"
    elif c.entry in ENTRY_MIN:
        when, prod, ent = cond, "futures", f"at {HHMM[c.entry]}"
    else:
        when = cond
        prod = {"cnc/fut": "longs in delivery (CNC), shorts in stock futures", "fut": "futures"}.get(c.product,
                                                                                                    c.product)
        ent = "at the next session's open"
    if c.size and c.agent == "swing":        # delivery longs keep Rs 1 lakh; only the futures shorts are re-sized
        prod = ("longs in delivery (CNC, Rs 1 lakh per trade), shorts in stock futures (Rs 5 lakh per trade); "
                "Rs 10 lakh capital per agent")
    elif c.size:
        prod = f"{prod}; {SIZE_TEXT[c.size]}"
    return (f"{c.agent.capitalize()} {MT_TEXT[c.mtype]}: when {when}, {dirn} the {inst}{tail} {ent} ({prod}); "
            f"{_exit_text(c)}.")


def grammar_sha256(version: str | None = None) -> str:
    """Fingerprint of the whole grammar (every agent's list in order) of a version (default: the current one)."""
    version = version or GRAMMAR_VERSION
    h = hashlib.sha256(version.encode())
    for a in agents_of(version):
        for row in grammar(a, version):
            h.update(repr(row).encode())
    return h.hexdigest()


def proven_rule_twins() -> list:
    """The bg2 sentences that are the two proven lab rules widened to NIFTY200 (one per market type each): the 09:15
    auction gap fade of >= 2 % / >= 3 % exited at 09:20 (scalping, AUC-FADE-2PCT / -3PCT) and the 3x-volume up-day
    overnight long (futures carrier, SWING-ATTN-ON-3X). ORDINARY members of the grammar: drawn when the hash order
    reaches them, judged like every other candidate, no credit from their NIFTY-100 proof. (Listed for tests and
    reports only; the draw never looks at this list.)"""
    out = []
    for mt in MARKET_TYPES:
        for g in (0.02, 0.03):
            out.append(Candidate("scalping", mt, "gap_fade", (("g", g), ("mode", "fade_day")), "o0915",
                                 ("time_min", 5), "STOCKS", "mis", "", "NIFTY200"))
        out.append(Candidate("futures", mt, "attention_swing", (("day", "up"),), "o1521", ("overnight",), "STOCKS",
                             "fut", "", "NIFTY200"))
    return out
