# Regular batch 5: the opening-auction gap family (results, 23 Dec 2026)

Owner's request (23 Dec 2026): "find like auc fade more". `stratlab/regular_batch5.py` pre-registered 15 rules around
auc_fade's effect (the 09:15 call-auction gap) and was committed (841b59a) before any result was computed.

**Data.** Daily open / high / low / close of the forward lab's 97 NIFTY-100 stocks and NIFTY 50 (Yahoo chart JSON,
split-adjusted, not committed), 3,410 sessions 28 Jan 2013 - 14 Dec 2026. A stock's official daily open is the
auction print, so an auction entry is tested exactly; the exit is the official close (live: 15:15). Rs 1 lakh per MIS
trade, fills +- 0.05 %, full equity_mis costs, at most 10 trades a day. Judge: `regular_options.judge` on raw net,
DISCOVERY 70 % (both halves > 0, PF >= 1.15, >= 150 trades), one FINAL look, half the calendar years positive; the
docstring's stricter FINAL PF >= 1.10 is applied on top (the shared judge uses 1.05). DSR at N = 210,139.

**Data check.** 200 random GF3_8 trades were re-priced from NSE's official bhavcopy (open, close, previous close):
184 found, all 184 within 0.3 % of the Yahoo open -> close return (mean fade return 0.865 % Yahoo vs 0.863 % NSE).
10 of the 184 (5 %) were adjustment artefacts (NSE's own gap < 2.5 %); the 174 real gaps averaged +0.88 % gross.

## Results (whole period, after costs, Rs 1 lakh per trade)

| Rule | Trades | Net | PF | DISC h1 / h2 | FINAL net / PF | Years + | Add |
|---|---|---|---|---|---|---|---|
| GF3_8 fade 3-8 % gaps to the close | 3,303 | +Rs 20.0 L | 1.55 | 5.98 L / 10.04 L | +3.99 L / 1.43 | 14/14 | **yes** |
| GFI15 fade the idiosyncratic gap (vs NIFTY) 1.5-5 % | 9,757 | +Rs 46.7 L | 1.54 | 24.6 L / 17.3 L | +4.76 L / 1.20 | 13/14 | **yes** |
| GF2_5 fade 2-5 % | 7,236 | +Rs 30.9 L | 1.44 | 12.8 L / 14.3 L | +3.75 L / 1.20 | 13/14 | yes |
| GF_TOP3 GF1_3, 3 largest a day | 9,627 | +Rs 32.3 L | 1.42 | 18.8 L / 11.0 L | +2.43 L / 1.11 | 13/14 | yes |
| GF_LONG200 buy 1-4 % gap-downs above SMA200 | 6,416 | +Rs 18.3 L | 1.37 | 10.5 L / 6.4 L | +1.44 L / 1.11 | 13/14 | yes |
| GF_MKT GF1_3 when NIFTY > SMA200 | 16,636 | +Rs 40.8 L | 1.32 | 24.2 L / 13.8 L | +2.81 L / 1.09 | 13/14 | no (FINAL PF) |
| GF_VLOW GF1_3 after a low-volume day | 15,963 | +Rs 36.0 L | 1.30 | 22.3 L / 11.6 L | +2.04 L / 1.07 | 12/14 | no (FINAL PF) |
| GF1_3 fade 1-3 % | 23,478 | +Rs 54.0 L | 1.29 | 31.6 L / 19.8 L | +2.56 L / 1.05 | 13/14 | no (FINAL PF) |
| GF_SL1 GF1_3 with a 1 % stop | 23,478 | +Rs 47.9 L | 1.33 | 30.8 L / 15.2 L | +1.79 L / 1.05 | 13/14 | no |
| GF_QUIET GF1_3 on a quiet NIFTY open | 10,352 | +Rs 29.9 L | 1.38 | 21.9 L / 6.9 L | +1.13 L / 1.05 | 12/14 | no |
| GF_NOEXT GF1_3 without a news move the day before | 18,108 | +Rs 30.2 L | 1.22 | 22.3 L / 7.3 L | +0.63 L / 1.02 | 11/14 | no |
| GF_FILL GF1_3 with a gap-fill target | 23,478 | +Rs 33.6 L | 1.21 | 23.4 L / 10.8 L | -0.64 L / 0.99 | 12/14 | no |
| GF_SHORT200 short 1-4 % gap-ups below SMA200 | 7,454 | +Rs 10.6 L | 1.17 | 6.9 L / 4.6 L | -0.94 L / 0.94 | 13/14 | no |
| GGO3_8 gap-and-go control (WITH 3-8 % gaps) | 3,303 | -Rs 32.0 L | 0.50 | screen failed | - | 0/14 | no |
| IDX_GF NIFTY futures gap fade 0.5-2 % | 760 | -Rs 3.4 L | 0.83 | screen failed | - | 3/14 | no |

GF3_8 was positive in every calendar year 2013-2026 (smallest +Rs 25 k in 2023, largest +Rs 4.8 L in 2020); win rate
56 %, worst single trade -Rs 38 k. Its mirror image, the gap-and-go control, lost in every year. GFI15 weakened after
2021 (2022 +0.8 L, 2023 +0.3 L, 2026 flat).

**Verdict.** Gap fades held to the close are the strongest effect the regular studies have found on stocks: five rules
pass every gate. None is PROVEN (DSR 0 at N = 210,139, as every regular rule). The best candidate is **GF3_8** (biggest
gaps, every year positive, best FINAL PF), then GFI15. They are the SAME gaps auc_fade trades at the same auction price
(auc_fade: |gap| >= 2 %, exit 09:20), so a GF3_8 agent adds a longer holding of the same bet, not a new one.

Known gaps: the exit is the official close, live is 15:15; survivorship (today's members); no 1-minute check (the stock
minute bars are on the production server only).

Reproduce (the data stays in the scratchpad and is never committed):

    cd algotrader_v4
    python -m stratlab.regular_batch5 <yahoo json dir> --out rb5.json

## Does the profit need the opening price? (checked 28 Dec 2026; no rule changed)

Asked after the owner's "1.5 cr made 35 k, find mistakes" (28 Dec): the study enters AT the official open, the paper
agent `gap_close` decides about five seconds after that price printed, and a real order would trade at the market's
price of that moment. `stratlab/regular_batch5_open.py` reads the study's own trades again on the same bars. It tests
no rule, so N does not change.

GF3_8, all 3,303 trades:

| | Trades | Net | A trade |
|---|---:|---:|---:|
| the open was the day's best price for the trade (within 0.1 % of the low for a long, of the high for a short) | 746 (23 %) | +22.85 L | Rs 3,063 |
| every other trade | 2,557 | **-2.84 L** | -Rs 111 |

| Every entry worse than the open by | Net | PF | FINAL net | FINAL PF | Years positive |
|---|---:|---:|---:|---:|---|
| 0 (as tested) | +20.01 L | 1.55 | +3.99 L | 1.43 | 14 of 14 |
| 0.1 % | +16.72 L | 1.44 | +3.07 L | 1.32 | 14 of 14 |
| 0.2 % | +13.43 L | 1.34 | +2.15 L | 1.21 | 12 of 14 |
| 0.3 % | +10.15 L | 1.25 | +1.22 L | 1.12 | 12 of 14 |
| 0.5 % | +3.57 L | 1.08 | **-0.62 L** | 0.95 | 7 of 14 |

The two wider bands are more fragile: GF2_5's FINAL net is gone at 0.2 % (-0.11 L) and GF1_3's at 0.1 % (-3.35 L); the
trades that opened at the day's best price make 137 % and 183 % of their profit.

- **All of GF3_8's profit, and more, comes from the 23 % of trades that opened at the best price of the day.** On
  exactly those days a later order can only get a worse price. The other 77 % of the trades lose money together.
- GF3_8 still passes the study's FINAL gate (PF >= 1.10) with every entry 0.3 % worse and fails with 0.5 %. So the
  rule is real only if the fill a few seconds after the open is, on average, within about 0.3 % of the opening price.
- The paper agents book these entries AT the opening price. From 28 Dec 2026 `auc_fade`, `gap_close`, `gap_half` and
  the builder's opening entries record the market's touch at the moment of the order next to it (`touch_px`,
  `touch_cost_bps`, `touch_cost_rs` in the ledger; `validated_base.touch_of`), and the 15:35 log lines show each
  agent's day both ways. That measurement, not this table, decides which row live trading is in.
- Until it is known, `gap_close` should not be made bigger on the strength of its "0.6 % a trade".

Reproduce: `python -m stratlab.regular_batch5_open <yahoo json dir>`
