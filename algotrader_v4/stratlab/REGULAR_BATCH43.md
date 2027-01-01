# Regular batch 43: shares: buy the first pullback or flag after a jump, over days (1 Jan 2027)

Owner: "For shares any like this you have idea?" (after batches 41 and 42). `stratlab/regular_batch43.py` was committed and pushed
(5a26bd0) before any result and run once. Research only. N = 351,326. 500 most traded shares of each month, 2013 - Dec 2026, Rs 1 lakh a trade.

**None of the six rules passes; all fail the DISCOVERY screen.** "Excess" = against really holding the list from the same open to the same open.

| Rule | Trades | Plain profit | Excess | PF of the excess | DISCOVERY halves | Trades that beat the list |
|---|---:|---:|---:|---:|---:|---:|
| TURN_20 pullback, then the turn, 20 sessions | 1,701 | +17.4 L | -8.7 L | 0.90 | -5.2 / -4.8 L | 43 % |
| TURN_60 the same, 60 sessions | 1,686 | +63.5 L | -15.2 L | 0.90 | -7.5 / -5.8 L | 41 % |
| TURN_S the same with a stop below the pullback | 1,700 | +24.0 L | -10.1 L | 0.90 | -4.2 / -5.8 L | 25 % |
| HALF_20 the pullback itself | 2,722 | +39.0 L | +1.5 L | 1.01 | +1.7 / -6.4 L | 42 % |
| FLAG_20 the flag | 1,371 | +24.0 L | -0.4 L | 0.99 | +2.9 / -6.2 L | 44 % |
| NOW_20 the jump bought at once | 5,598 | +75.9 L | -21.8 L | 0.93 | +1.7 / -31.1 L | 42 % |

Reading: every rule earns plain money, because shares rose; holding the same list for the same days earned more or as much. Waiting
for the pullback beats buying the jump at once, waiting for the turn gives that back. HALF_20 loses at doubled slippage. Not to be repeated with
other jumps, depths, waits, holds, stops or universes, nor with a market filter.
