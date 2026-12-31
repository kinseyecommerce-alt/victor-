# Regular batch 37: every old share rule that holds for days, tested again

31 Dec 2026. Owner: "Re test same way all till now finded regular strategies". Research only. Study `stratlab/regular_batch37.py`, frozen and
pushed (commit 1d145f3) before its result. N = 351,188 + 67 + 2 (the V20 repair) = **351,257**.

**None of the 67 rules passes.** They ran on the 500 most traded companies of each month (1,393 in all, vanished ones included) instead of 97 of
today's large ones, against really holding those shares. 21 of 67 beat the holding on average, 43 made plain money: mostly the market's rise.

## Two things to know

- **V20 looked like a jackpot and was a fault in our code.** The first run gave V20 a profit factor of 19 and an ADD. `regular_swing`'s loop ends
  before its own time exit, so a position that misses the target is never booked: every loser was left out, also in the first study of 14 Dec 2026
  (PF 18.5 there, rejected for too few trades). With the losers booked it fails. No agent uses V20.
- **WEINSTEIN is the best of them and still loses to simply holding.** Its average trade beats the holding by 3 %, because its signals crowd into
  the good times. As a portfolio since 21 Oct 2022: 20 slots 7.1 % a year (10.1 % with the market filter), all signals at once 7.6 % (7.9 %),
  the 500 shares 16 to 18 %, the NIFTY fund about 10 %. Batch 16 found the same.

## Results (sorted by the average excess of a trade, after costs)

| Rule | Trades | Plain net | Excess net | Average | PF | DISCOVERY halves / PF | FINAL excess / PF |
|---|---:|---:|---:|---:|---:|---|---|
| WEINSTEIN_MKT | 5,328 | +721.6 L | +187.0 L | +3.54 % | 1.41 | +109.4 L / +44.9 L / 1.46 | +32.8 L / 1.28; 20 slots x1.50 |
| WEINSTEIN | 5,790 | +734.9 L | +170.3 L | +2.97 % | 1.34 | +102.8 L / +47.5 L / 1.42 | +20.0 L / 1.15; 20 slots x1.33 |
| IPO_BRK | 268 | +6.3 L | +6.2 L | +2.33 % | 1.59 | +1.1 L / -1.0 L / 1.02 | screen failed |
| VCP_MKT | 3,516 | +109.2 L | +31.8 L | +0.92 % | 1.21 | +19.1 L / +12.3 L / 1.29 | +0.4 L / 1.01; 20 slots x1.30 |
| VCP | 3,911 | +111.4 L | +27.2 L | +0.70 % | 1.16 | +15.1 L / +12.9 L / 1.23 | -0.8 L / 0.98; 20 slots x1.25 |
| V20 | 1,533 | +126.1 L | +10.4 L | +0.68 % | 1.06 | +17.0 L / -18.9 L / 0.99 | screen failed |
| MOMROT | 1,660 | +29.6 L | +8.7 L | +0.53 % | 1.10 | +1.1 L / +5.9 L / 1.12 | screen failed |
| DUALMOM | 1,660 | +28.7 L | +7.8 L | +0.47 % | 1.09 | +1.1 L / +5.0 L / 1.10 | screen failed |
| DUALMOM_MKT | 1,260 | +19.7 L | +5.1 L | +0.41 % | 1.08 | +1.7 L / +3.4 L / 1.11 | screen failed |
| MOMROT_MKT | 1,260 | +19.6 L | +5.0 L | +0.40 % | 1.08 | +1.7 L / +3.3 L / 1.11 | screen failed |
| TURTLE55_MKT | 10,882 | +374.5 L | +34.9 L | +0.32 % | 1.06 | +44.0 L / -5.8 L / 1.09 | screen failed |
| IPO_GO | 254 | +1.5 L | +0.8 L | +0.31 % | 1.08 | +0.3 L / -1.2 L / 0.80 | screen failed |
| SEAS12 | 1,430 | +20.8 L | +4.2 L | +0.30 % | 1.06 | -0.6 L / +5.7 L / 1.11 | screen failed |
| CRSI_MKT | 11,715 | +81.9 L | +25.6 L | +0.22 % | 1.14 | +11.3 L / +12.4 L / 1.19 | +1.8 L / 1.03; 20 slots x1.19 |
| CRSI | 14,146 | +81.7 L | +29.6 L | +0.21 % | 1.13 | +14.7 L / +16.3 L / 1.20 | -1.4 L / 0.98; 20 slots x1.18 |
| HIGH52_MKT | 10,113 | +172.8 L | +11.0 L | +0.11 % | 1.02 | +10.6 L / +5.2 L / 1.05 | screen failed |
| TURTLE55 | 12,080 | +409.7 L | +8.7 L | +0.07 % | 1.01 | +34.9 L / -11.9 L / 1.05 | screen failed |
| BTST | 15,508 | +53.2 L | +5.4 L | +0.04 % | 1.06 | +11.4 L / +14.0 L / 1.51 | -20.0 L / 0.39; 20 slots x0.78 |
| BTST_MKT | 11,806 | +36.3 L | +1.6 L | +0.01 % | 1.03 | +9.1 L / +5.4 L / 1.39 | -13.0 L / 0.44; 20 slots x0.91 |
| RSI2 | 26,430 | +58.5 L | +3.7 L | +0.01 % | 1.01 | +9.2 L / +7.3 L / 1.06 | screen failed |
| RSI2_MKT | 22,125 | +62.4 L | +2.6 L | +0.01 % | 1.01 | +7.4 L / +4.0 L / 1.05 | screen failed |
| MINERVINI_MKT | 8,469 | +216.6 L | -0.7 L | -0.01 % | 1.00 | +17.1 L / -6.8 L / 1.03 | screen failed |
| HIGH52 | 11,098 | +169.9 L | -1.8 L | -0.02 % | 1.00 | +8.5 L / +0.5 L / 1.03 | screen failed |
| GUPPY_MKT | 27,010 | +379.7 L | -10.8 L | -0.04 % | 0.99 | +25.2 L / -26.6 L / 1.00 | screen failed |
| ICHI_MKT | 14,688 | +116.8 L | -7.6 L | -0.05 % | 0.98 | -4.0 L / +8.9 L / 1.01 | screen failed |
| ICHI | 17,232 | +164.1 L | -12.2 L | -0.07 % | 0.98 | -6.3 L / +7.2 L / 1.00 | screen failed |
| GUPPY | 33,147 | +493.4 L | -49.6 L | -0.15 % | 0.96 | +10.9 L / -36.3 L / 0.97 | screen failed |
| STD_MKT | 15,068 | +324.8 L | -23.1 L | -0.15 % | 0.97 | +9.7 L / -33.7 L / 0.96 | screen failed |
| MINERVINI | 9,293 | +220.7 L | -14.5 L | -0.16 % | 0.97 | +8.1 L / -9.1 L / 1.00 | screen failed |
| DBL7 | 54,001 | +84.2 L | -116.9 L | -0.22 % | 0.90 | -39.1 L / -26.1 L / 0.92 | screen failed |
| DBL7_MKT | 46,405 | +85.6 L | -100.5 L | -0.22 % | 0.90 | -33.5 L / -26.3 L / 0.92 | screen failed |
| BBSQ_MKT | 2,993 | +16.8 L | -6.8 L | -0.23 % | 0.93 | -3.7 L / +3.9 L / 1.00 | screen failed |
| BBSQ | 3,510 | +23.2 L | -9.4 L | -0.27 % | 0.92 | -5.9 L / +3.5 L / 0.97 | screen failed |
| IBS | 110,287 | -302.2 L | -465.0 L | -0.43 % | 0.78 | -183.1 L / -134.7 L / 0.79 | screen failed |
| IBS_MKT | 94,215 | -263.8 L | -401.0 L | -0.43 % | 0.78 | -156.0 L / -119.4 L / 0.79 | screen failed |
| DARVAS_MKT | 12,074 | +130.8 L | -57.3 L | -0.48 % | 0.89 | -17.4 L / -19.0 L / 0.90 | screen failed |
| STD | 20,074 | +565.0 L | -95.9 L | -0.48 % | 0.92 | -3.8 L / -61.2 L / 0.93 | screen failed |
| MOMREVV | 1,660 | +12.3 L | -8.8 L | -0.53 % | 0.89 | -7.0 L / +0.9 L / 0.90 | screen failed |
| CR_5 | 3,495 | -9.0 L | -19.5 L | -0.56 % | 0.85 | -6.4 L / -8.8 L / 0.86 | screen failed |
| TURTLE20_MKT | 20,979 | +199.5 L | -118.8 L | -0.57 % | 0.88 | -20.2 L / -56.4 L / 0.89 | screen failed |
| EH_H3 | 7,217 | -33.3 L | -42.2 L | -0.59 % | 0.61 | -15.4 L / -13.2 L / 0.61 | screen failed |
| EH_H5 | 7,197 | -28.3 L | -43.0 L | -0.60 % | 0.66 | -15.7 L / -13.3 L / 0.66 | screen failed |
| DARVAS | 13,763 | +152.6 L | -83.0 L | -0.61 % | 0.86 | -21.4 L / -29.2 L / 0.88 | screen failed |
| MACD_D_MKT | 12,679 | +19.8 L | -77.6 L | -0.62 % | 0.81 | -31.8 L / -17.5 L / 0.83 | screen failed |
| UTBOT_MKT | 59,271 | -10.3 L | -366.1 L | -0.62 % | 0.78 | -152.2 L / -123.5 L / 0.78 | screen failed |
| EH_NOUC_H3 | 14,459 | -70.0 L | -94.5 L | -0.66 % | 0.58 | -37.3 L / -29.0 L / 0.58 | screen failed |
| UTBOT | 77,524 | +110.0 L | -523.1 L | -0.68 % | 0.76 | -215.2 L / -174.5 L / 0.77 | screen failed |
| MACD_D | 15,755 | +44.1 L | -106.6 L | -0.68 % | 0.79 | -48.0 L / -23.6 L / 0.80 | screen failed |
| TURTLE20 | 24,631 | +277.1 L | -181.8 L | -0.74 % | 0.84 | -42.9 L / -82.6 L / 0.85 | screen failed |
| MBRX_H3 | 16,130 | -143.7 L | -131.9 L | -0.82 % | 0.64 | -45.0 L / -51.0 L / 0.64 | screen failed |
| PCAR_W | 7,267 | -41.8 L | -61.9 L | -0.86 % | 0.68 | -25.4 L / -26.2 L / 0.65 | screen failed |
| SMA44_MKT | 28,415 | -117.2 L | -244.4 L | -0.87 % | 0.59 | -83.7 L / -89.5 L / 0.59 | screen failed |
| SMA44 | 33,916 | -129.7 L | -291.8 L | -0.87 % | 0.59 | -105.2 L / -98.0 L / 0.59 | screen failed |
| MB4Q_H3 | 14,643 | -132.3 L | -127.2 L | -0.87 % | 0.66 | -46.6 L / -50.0 L / 0.66 | screen failed |
| SU_5 | 6,351 | -19.0 L | -56.7 L | -0.90 % | 0.75 | -13.3 L / -31.2 L / 0.74 | screen failed |
| HOLYG | 20,107 | -58.2 L | -181.5 L | -0.91 % | 0.58 | -70.3 L / -70.3 L / 0.56 | screen failed |
| HOLYG_MKT | 17,230 | -47.4 L | -157.7 L | -0.92 % | 0.57 | -62.3 L / -60.2 L / 0.56 | screen failed |
| MB4Q_H5 | 14,571 | -131.6 L | -142.6 L | -0.98 % | 0.68 | -46.9 L / -61.0 L / 0.68 | screen failed |
| STR_W | 7,270 | -53.0 L | -73.0 L | -1.01 % | 0.69 | -35.5 L / -26.7 L / 0.67 | screen failed |
| MB4_H3 | 16,523 | -178.9 L | -167.8 L | -1.02 % | 0.64 | -63.8 L / -65.3 L / 0.62 | screen failed |
| MB4Q_UP_H5 | 9,960 | -94.1 L | -101.7 L | -1.03 % | 0.67 | -35.8 L / -40.1 L / 0.67 | screen failed |
| MB4_H5 | 16,481 | -181.1 L | -185.9 L | -1.13 % | 0.66 | -67.0 L / -79.8 L / 0.64 | screen failed |
| LOWBETA | 1,660 | -0.2 L | -21.0 L | -1.29 % | 0.68 | -6.1 L / -6.0 L / 0.74 | screen failed |
| V20_MKT | 1,346 | +89.0 L | -18.7 L | -1.39 % | 0.89 | -4.9 L / -22.3 L / 0.81 | screen failed |
| IPO_DIP | 254 | -1.2 L | -4.6 L | -1.83 % | 0.73 | -1.6 L / -2.2 L / 0.46 | screen failed |
| NIFTYSHOP | 1,254 | -6.2 L | -45.0 L | -3.61 % | 0.54 | -28.0 L / -18.7 L / 0.43 | screen failed |
| NIFTYSHOP_MKT | 1,153 | -9.9 L | -42.9 L | -3.73 % | 0.53 | -26.4 L / -15.9 L / 0.43 | screen failed |

FINAL growth to beat: the fund x1.50, the list x1.91.

## Covered elsewhere or not run

- Batches 17, 18, 23, 25, 31, 32, 34: 37 held buys judged again and 7 held shorts paired with NIFTY, no verdict changes (`REGULAR_BATCH36.md`).
- Batch 21's five held rules: not run, the early ban files are gone. The yardstick's error is at most about Rs 0.9 lakh for the four buys, which lost
  8.1 to 11.3 lakh; a NIFTY leg would give the short roughly Rs 4 lakh against its loss of 13.1. None can pass.
- One-day share rules, pairs, ETFs and all option rules: neither fault touches them; they hold no market overnight or were compared fairly.

Known limits: a share locked at its lower band is sold at the open anyway (favours the rules); positions still open on the last day are left out;
price jumps over 20 % at an open count as a split (favours buyers); dividends are not added on either side.
