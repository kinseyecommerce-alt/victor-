# Regular batch 47: NIFTY put insurance for the shares

Owner's yes 1 Jan 2027. Rules fixed in `regular_batch47.py` and committed (526633c) before any result; run once. Two moved expiry days
(Apr 2014, Jun 2023) were handled before the commit, after a data check without results. 178 months, 25 Jan 2012 - 23 Nov 2026, real closing prices of
the exchange. Book: Rs 1 crore in NIFTY every month. N = 351,354 + 3 = 351,357.

**None of the three passes: over the whole period it costs more than it saves, or it lives on March 2020 alone. No agent.**

| Insurance (2 % slippage) | premium a month | result of the insurance | months it paid | worst 5 % of months | deepest fall |
|---|---|---|---|---|---|
| none | - | - | - | -9.97 L | -30.0 L |
| P5: put 5 % below | Rs 46,200 | -30.3 L | 15 of 178 | -5.70 L (smaller book -8.31) | -26.4 L (smaller book **-25.0**) |
| P10: put 10 % below | Rs 16,100 | -9.0 L | 2 of 171 | -7.99 L (-9.47) | -25.9 L (-28.5) |
| S5_10: 5 % put bought, 10 % put sold | Rs 31,900 | -21.2 L | 15 of 171 | -7.60 L (-8.81) | -26.3 L (-26.5) |

"Smaller book" = simply holding less NIFTY (83 %, 95 %, 88 %) so that it earns the same a month as the insured book.

- P5 fails on the deepest fall: long slow falls are not insured by a new 5 % put each month, the premiums add to them.
- P10 and S5_10 are better than the smaller book over all months, but not without their best month. P10's two payouts: Mar 2020 (+15.8 L) and
  Mar 2026 (+2.5 L). S5_10 misses by 1 % of the deepest fall, and passes with no slippage.
- March 2020 (NIFTY -25.7 % from expiry to expiry, -Rs 25.7 L): left after P5 -5.5 L, after P10 -9.9 L, after S5_10 -21.4 L.
- P10 had no traded strike near the level in 7 months, 6 of them since Oct 2024.
- Limits: expiry to expiry only, shares are not NIFTY, two big falls in 15 years. The option sellers were not part of the test.
- Do not retest: no other distances, spreads or monthly timing. Insurance can still be a choice of the owner's, at a known price.
