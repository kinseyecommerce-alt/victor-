# Opening-minutes scalping study: results (23 Dec 2026)

Owner's request: "Yes build the opening-minutes scalping test". Rules, fills and the pass rule were frozen in
`stratlab/open_scalp.py` (commit e2f8535) before any result existed. The study ran once on the production server at
15:53 IST on 23 Dec 2026 (`open_scalp_job.py`), reading the builder's 1-minute store; these are its log lines.

Data: 225 stocks, 2,705 sessions, 1 Jan 2016 to 22 Dec 2026. Rs 5 lakh a trade (MIS), 5 bps slippage a side, full costs,
at most 10 trades a day per rule. DISCOVERY = first 70 % of sessions; FINAL = from 5 Sep 2023, looked at once and only
for rules that passed the DISCOVERY screen. Reference: auc_fade's own rule at the same size, 6,734 trades,
+Rs 113.3 L, PF 1.55.

| Rule | Trades | Net (Rs L) | PF | Screen | FINAL net (Rs L) | FINAL PF | 10 bps | Without best 5 days | Late entry | Corr. with auc_fade | Verdict |
|---|---|---|---|---|---|---|---|---|---|---|---|
| AF2_M1 | 13,156 | +50.0 | 1.16 | pass | +1.1 | 1.01 | -16.8 | -5.6 | -11.8 | 0.58 | fails FINAL |
| AF2_M2 | 13,156 | +86.7 | 1.26 | pass | +9.4 | 1.09 | -8.6 | +2.7 | -3.5 | 0.64 | fails FINAL (PF < 1.10) |
| AF2_M3 | 13,156 | +109.5 | 1.33 | pass | +17.3 | 1.16 | -0.7 | +10.8 | +4.4 | 0.67 | fails at 10 bps |
| AF3_M10 | 6,399 | +120.4 | 1.60 | pass | +31.3 | 1.53 | +22.8 | +23.7 | +19.5 | 0.79 | passes, same bet as auc_fade |
| AF3_M15 | 6,399 | +133.0 | 1.64 | pass | +30.1 | 1.48 | +21.6 | +22.1 | +18.3 | 0.76 | passes, same bet as auc_fade |
| AF2_OPP | 3,893 | +27.0 | 1.21 | pass | -0.05 | 1.00 | -5.5 | -3.4 | +0.5 | 0.35 | fails FINAL |
| **AF2_HALF** | 13,156 | +133.9 | 1.36 | pass | +18.2 | 1.15 | +0.3 | +11.9 | +5.4 | 0.65 | **ADD** |
| REJ1_M5 | 8,243 | -25.1 | 0.86 | fail | | | | | | 0.27 | fails |
| REJ1_M15 | 8,233 | +58.7 | 1.28 | pass | +5.1 | 1.10 | -5.9 | +1.2 | +5.1 | 0.13 | fails FINAL (PF 1.096) |
| CONT1_M5 | 11,748 | -150.7 | 0.54 | fail | | | | | | -0.30 | fails |
| CONT1_M15 | 11,738 | -196.3 | 0.55 | fail | | | | | | -0.27 | fails |
| SPK1F_M5 | 23,209 | -80.4 | 0.84 | fail | | | | | | 0.09 | fails |
| SPK1F_M15 | 23,199 | -110.6 | 0.84 | fail | | | | | | -0.06 | fails |
| SPK1G_M5 | 23,209 | -255.5 | 0.57 | fail | | | | | | -0.10 | fails |
| SPK1G_M15 | 23,199 | -225.2 | 0.70 | fail | | | | | | 0.06 | fails |
| VOL5G_M10 | 12,125 | -70.0 | 0.76 | fail | | | | | | 0.01 | fails |
| VOL5F_M10 | 12,125 | -105.4 | 0.66 | fail | | | | | | -0.02 | fails |
| VWAP5_M10 | 13,966 | -60.6 | 0.83 | fail | | | | | | 0.01 | fails |

The 10 bps, best-5-days and late-entry columns are FINAL-window net in Rs lakh. DSR is 0 for every rule at
N = 327,041, so nothing is proven.

## Reading

- Every rule that enters at 09:16 or 09:20 on momentum, volume or VWAP loses, most of them before costs. The only
  opening edge in this data is fading the gap at the 09:15 auction price.
- Exits after 1-3 minutes are too early: the fade is still under way and costs take the small move. Profit per trade
  rises with the holding time up to 15 minutes.
- AF3_M10 / AF3_M15 (auc_fade's gaps held 10 / 15 minutes instead of 5) pass every check and beat the 5-minute
  reference on the same trades, but they are the same bet as auc_fade (correlation 0.76-0.79), so by the frozen
  rule they are reported, not added as a new agent.
- AF2_HALF (fade a 2-8 % gap; take profit when half the gap has closed, else out after 15 minutes) is the one ADD.
  Its margin is thin: FINAL net falls from Rs 18.2 L to Rs 0.3 L at 10 bps slippage and to Rs 5.4 L when entered at
  the middle of the first candle. Its target is assumed filled at the target price whenever a bar trades through it,
  which a live order may not get. It overlaps auc_fade on gaps above 3 % (correlation 0.65).

## Known limits

Today's NIFTY 200 members (survivorship). The backtest enters at the final auction print; live sees it seconds
later. The builder and the earlier auction studies already looked at 09:15 gap fades over these years, so FINAL is
not a clean window for the 09:15 family.
