# Regular batch 48: five well-known fall strategies as a cover for the shares

Owner 1 Jan 2027: "Find more like this types of regular strategies". Rules fixed in `regular_batch48.py` and committed (4a8baae) before any
result; run once. 166 months, Jan 2013 - Nov 2026, real closing prices of the exchange. Book Rs 1 crore in NIFTY. N = 351,357 + 5 = 351,362.

**None passes and none earns on its own. No agent.** (Rs lakh, normal slippage)

| Cover | months on | months won | result | halves | best month | worst 5 % of months | deepest fall | smaller book with the same gain |
|---|---|---|---|---|---|---|---|---|
| none | - | - | - | - | - | 10.4 | 30.0 | - |
| COLLAR 5 % put, 5 % call sold | 166 | 37 | -49.8 | -19.0 / -30.8 | Mar 2020 +20.4 | 5.3 | 21.5 | 70 %: 7.3 / 20.9 |
| COLLAR_PS | 159 | 60 | -40.1 | -10.7 / -29.5 | Mar 2020 +4.6 | 7.5 | 25.6 | 76 %: 7.9 / 22.7 |
| BACK 1 x 2 put backspread | 166 | 109 | -22.2 | -17.1 / -5.1 | Mar 2020 +16.4 | 9.5 | 38.0 | 87 %: 9.0 / 26.0 |
| AVG10 future sold below the 10-month mean | 41 | 15 | -79.6 | -41.1 / -38.5 | Mar 2020 +25.6 | 7.9 | 24.6 | 52 %: 5.4 / 15.5 |
| YEAR12 future sold below last year's value | 35 | 12 | -106.1 | -18.1 / -88.0 | Aug 2026 +7.1 | 10.4 | 44.1 | 36 %: 3.7 / 10.7 |

- With no slippage COLLAR is just better than the smaller book (deepest fall 21.3 against 21.5), but not without March 2020. All others fail there too.
- The option covers cost about what the sold call gives up in the months in which NIFTY rises more than 5 %.
- Selling futures after a fall loses most: the sold future lost in 26 of 41 months below the mean and in 23 of 35 below last year's value. AVG10
  won 25.6 in the March 2020 crash and lost 13.8 in the month after.
- Limits: batch 47 had seen the index's path; expiry to expiry only; no margin cost for sold legs.
- Do not retest: no other distances, ratios, means or look-backs for a monthly NIFTY cover.
