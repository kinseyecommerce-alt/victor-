# Regular batch 6 - rules from public GitHub repositories (23 Dec 2026)

Owner's request: "Find more regular agent in entire git hub and implement here". Rules, data, judge and sources are in
`regular_batch6.py`, committed (d9063b4) before any result was computed. GitHub cannot be searched exhaustively: six web
searches limited to github.com, four public repositories read (Yash141414/Portfolio, KalyaniDD/the-overnight-divide,
Dhirajdas18/pca-stat-arb, asavinov/awesome-systematic-trading).

**Result: 23 trials, 1 meets the add rule (OVR2), 0 proven (DSR 0 at N = 327,023). OVR2 is NOT recommended (section 2).**

## 1. Results (net of costs and slippage; stocks weekly / monthly = excess over the equal-weight basket)

| Rule | Market | Trades | Net Rs | PF | Discovery PF | Screen | FINAL |
| --- | --- | --- | --- | --- | --- | --- | --- |
| FCS_T1 | NIFTY options | 259 | 185,859 | 1.09 | 1.07 | fail | not looked at |
| FCS_T1_S100 | NIFTY options | 259 | 181,403 | 1.08 | 1.08 | fail | not looked at |
| FCS_OP12 | NIFTY options | 259 | -84,833 | 0.95 | 0.88 | fail | not looked at |
| FCS_OP15 | NIFTY options | 259 | -614,691 | 0.82 | 0.79 | fail | not looked at |
| WCS_FAR | NIFTY options | 722 | -1,853,003 | 0.58 | 0.54 | fail | not looked at |
| FBUY_T1 | NIFTY options | 259 | -58,674 | 0.99 | 0.96 | fail | not looked at |
| FDS_OP12 | NIFTY options | 259 | -891,068 | 0.85 | 0.90 | fail | not looked at |
| FCS_T1 | BANKNIFTY options | 60 | -101,699 | 0.85 | 0.74 | fail | not looked at |
| FCS_T1_S100 | BANKNIFTY options | 60 | -38,987 | 0.94 | 0.82 | fail | not looked at |
| FCS_OP12 | BANKNIFTY options | 61 | 48,939 | 1.12 | 0.98 | fail | not looked at |
| FCS_OP15 | BANKNIFTY options | 61 | -81,742 | 0.92 | 1.01 | fail | not looked at |
| WCS_FAR | BANKNIFTY options | 409 | -2,794,713 | 0.29 | 0.25 | fail | not looked at |
| FBUY_T1 | BANKNIFTY options | 60 | 100,123 | 1.07 | 1.16 | fail | not looked at |
| FDS_OP12 | BANKNIFTY options | 61 | 2,735 | 1.00 | 0.92 | fail | not looked at |
| TOW_DAY | Stocks | 34,100 | -3,150,878 | 0.88 | 0.89 | fail | not looked at |
| TOW_NIGHT | Stocks | 17,045 | -1,290,808 | 0.79 | 0.82 | fail | not looked at |
| PDR | Stocks | 34,100 | -6,024,066 | 0.81 | 0.82 | fail | not looked at |
| OVR2 | Stocks | 4,735 | 1,340,337 | 1.26 | 1.29 | pass | PF 1.15, 164,074 |
| STR_W | Stocks | 7,230 | -985,388 | 0.91 | 0.94 | fail | not looked at |
| PCAR_W | Stocks | 7,230 | -1,404,832 | 0.87 | 0.90 | fail | not looked at |
| SEAS12 | Stocks | 1,430 | 93,245 | 1.02 | 1.05 | fail | not looked at |
| LOWBETA | Stocks | 1,660 | -887,619 | 0.81 | 0.91 | fail | not looked at |
| MOMREVV | Stocks | 1,660 | 148,247 | 1.03 | 1.10 | fail | not looked at |

- FCS_T1 (NIFTY day-before-expiry fade spread), the only rule its author found positive in every period from 2023, is
  positive here from 2023 to 2025 too, but loses in 2022 (-1.87 lakh) and slightly in 2026: first half negative, screen
  failed.
- BANKNIFTY has only about 60 expiries in this data, so no expiry-day / t1 rule could reach the 150-trade minimum there.
- TOW_NIGHT earns 27.5 lakh before costs and loses 12.9 lakh after delivery costs: the overnight effect exists and costs
  consume it. STR_W and PCAR_W do not beat the equal-weight basket after costs.

## 2. OVR2 - checks made AFTER the result (not part of the judge)

Fade a gap of 1-8 % that continues yesterday's move of 3 % or more, open to close: 4,735 trades, +13.4 lakh, PF 1.26, FINAL
PF 1.15 (+1.64 lakh), 12 of 14 years positive, correlation 0.52 with GF3_8.

| Check | Result |
| --- | --- |
| Trades also taken by GF3_8 (`gap_close`) | 717; they make 1.04 of the 1.64 lakh FINAL profit |
| Trades GF3_8 does not take | 4,018, PF 1.20; FINAL PF 1.07, +0.60 lakh |
| FINAL without its best 5 of 471 days | -0.12 lakh |
| FINAL with 5 bps / 10 bps more slippage a side | +0.58 lakh / -0.49 lakh |
| FINAL, trades GF3_8 does not take, 5 bps more | -0.27 lakh |
| Short side in FINAL | PF 1.01 |
| 2026 to date | -0.44 lakh |

Decision: not built. What is new in it is thin and does not survive a small rise in slippage; its good part is already
traded by `gap_close` (GF3_8: PF 1.55, FINAL PF 1.43, 14 of 14 years positive).

Limits: today's NIFTY-100 members (survivorship); the study exits at the official close, a live agent would exit 15:15.
