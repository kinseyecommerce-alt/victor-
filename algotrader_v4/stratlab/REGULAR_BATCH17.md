# Regular batch 17: splits, trade size, surveillance, reversal, persistence (25 Dec 2026)

Owner's request: "Continually find new like this". `stratlab/regular_batch17.py` was committed (9d38ec4) before any result was
computed. Research only; nothing trades. NSE's own files, fair monthly lists, 17 Jan 2013 - 14 Dec 2026, FINAL from 12 Oct 2022,
at most 10 positions a rule, N = 350,946. Net = excess over the equal-weight list (day rules: raw). **None of the ten passes.**

| Rule | Trades | Net | Raw net | PF | Gross a trade | DISC trades | DISC h1 / h2 / PF | Screen |
|---|---:|---:|---:|---:|---:|---:|---|---|
| SPLIT_5 | 457 | -22.31 L | -21.54 L | 0.16 | -4.48 % | 239 | -3.02 L / -5.45 L / 0.24 | fails |
| SPLIT_20 | 450 | -28.25 L | -25.10 L | 0.29 | -5.35 % | 239 | -4.63 L / -7.85 L / 0.33 | fails |
| T2T_20 | 479 | -19.89 L | -13.88 L | 0.57 | -2.66 % | 173 | -3.16 L / -1.47 L / 0.69 | fails |
| BIGTKT_5 | 1,034 | -2.75 L | +1.05 L | 0.88 | +0.34 % | 771 | -0.25 L / -0.95 L / 0.93 | fails |
| SMALLTKT_DAY | 1,882 | +1.21 L | +1.21 L | 1.04 | +0.15 % | 1,286 | -0.36 L / +0.87 L / 1.02 | fails |
| REV_W | 7,257 | -38.77 L | -19.35 L | 0.78 | -0.03 % | 5,089 | -18.58 L / -12.51 L / 0.76 | fails |
| CLV_DAY | 2,013 | -9.81 L | -9.81 L | 0.68 | -0.41 % | 1,286 | -2.97 L / -5.45 L / 0.63 | fails |
| INTRA_L | 17,061 | -74.39 L | -74.39 L | 0.68 | -0.35 % | 11,953 | -24.87 L / -26.95 L / 0.69 | fails |
| INTRA_S | 17,122 | -10.42 L | -10.42 L | 0.95 | +0.02 % | 11,986 | -1.22 L / -5.26 L / 0.96 | fails |
| JOIN_M | 325 | -3.26 L | +0.61 L | 0.82 | +0.42 % | 224 | -0.56 L / +0.90 L / 1.03 | fails |

Six split trades were compared with NSE's raw daily prices: the prices and the adjustment are right. Shares fall after a split.

> **ERRATUM (29 Dec 2026).** The held rules use the exit of `REGULAR_BATCH15.md`'s erratum: a share moved to the trade-for-trade
> series in the meantime was booked at half price (52 of their 77 exits without a price). With the real price there, on batch 25's
> files: SPLIT_5 -22.34 -> -20.30 L, SPLIT_20 -27.70 -> -25.37 L, T2T_20 -20.27 -> -4.74 L (PF 0.87), BIGTKT_5 -2.61 -> -1.63 L, REV_W
> -37.92 -> -36.89 L, JOIN_M -2.79 -> +0.69 L (PF 1.04, first half negative). All of them still fail the screen. The day rules and the
> split short below do not use it. No verdict changes.

## Follow-up: shorting intraday after a split (`stratlab/regular_split_short.py`, frozen in 8595936, N = 350,950)

The idea came from the table above, so FINAL is not an independent look at it.

| Rule | Trades | Net | PF | FINAL | FINAL, slippage x2 | Verdict |
|---|---:|---:|---:|---|---:|---|
| SP_D0 the split day itself | 465 | -5.58 L | 0.53 | - | - | fails |
| SP_D1 the next session | 459 | +3.38 L | 1.70 | - | - | fails the screen |
| SP_D1_5 each of the next 5 sessions | 2,273 | +13.82 L | 1.68 | 1,082 trades, +8.15 L, PF 1.84 | +4.98 L | passes |
| SP_D1_5_L the same, 400 largest companies | 1,154 | +3.66 L | 1.39 | 339 trades, +0.70 L, PF 1.23 | -0.28 L | fails |

Checks made after the result:

- On the 1,670 shares Zerodha allows intraday today: FINAL 942 trades, +5.60 L, PF 1.66 (slippage x2 +2.84 L); 2025-26: 487 trades,
  +2.12 L, PF 1.43. The list of the time is unknown.
- By event (one split = one observation, net in Rs):

```
all events 459 net 1382126 win 0.66 t 8.99 no best 5 1243368 no best 10 1134330 worst [-21457, -15400, -15024]
   by day after split [338458, 571352, 239102, 134720, 98494]
final events 220 net 815049 win 0.67 t 7.25 no best 5 679978 no best 10 581701 worst [-21457, -15400, -9840]
   by day after split [367742, 309601, 76636, 23191, 37879]
final allowed events 190 net 559815 win 0.65 t 5.70 no best 5 443405 no best 10 355281 worst [-21457, -15400, -9840]
   by day after split [287303, 212277, 69574, -22631, 13292]
```

The profit is in small companies, where the fill is least certain, and shrinks to nothing in the 400 largest. Upper circuits can
trap a short (worst trade -20 % of the position). Reasonable as a small PAPER agent restricted to shares allowed for MIS; not as more.
