# Regular batch 38: sudden moves later in the day (`stratlab/regular_batch38.py`)

Owner's requests 1 Jan 2027 ("Find same like this move what we missed", "All types of trading also") after a SENSEX call rose from
Rs 9 to Rs 200 within an hour of the expiry afternoon of 31 Dec 2026, while the app only sells options. Rules committed before any
result; run once, not tuned. Research only. N = 351,282.

**None of the 25 rules passes; all 25 fail the DISCOVERY screen, so no FINAL window was opened.**

## Such moves are common, and seen only afterwards

| | sessions | a cheap option rose 5 x within 60 minutes | 10 x | 20 x |
|---|---:|---:|---:|---:|
| SENSEX expiry days, Aug 2023 - May 2026 | 144 | 102 | 49 (24 calls, 25 puts) | 19 |
| NIFTY expiry days, May 2021 - May 2026 | 259 | 160 | 70 (34 calls, 36 puts) | 31 |

This is the best of all strikes and both sides, bought at the low: nobody can trade it. Calls and puts are equally frequent, so the
side can't be guessed. Index moves of 1 % within an hour after 11:00: NIFTY 54 of 1,254 sessions, BANKNIFTY 136 of 1,256. Shares: 1,498
of 226,615 share-days moved 5 % within an hour.

## The rules

P = an option at three times its low, I = index 0.25 % in 15 minutes, B = new day's high / low after 12:00, Z = call and put of Rs 10
(NIFTY Rs 4) bought at 12:15; _H held to 15:15, _S half price / three times the price. F_ = the same index signals with one futures lot.
S_ = share moves of 1.5 % in 15 minutes to a new day's extreme on 3 x volume, followed (GO) or faded.

| rule | trades | wins | net Rs L (PF) | without slippage / 3 x | DISCOVERY half 1 / half 2 | without 3 best | verdict |
|---|---:|---:|---:|---:|---:|---:|---|
| SENSEX opt P_H | 108 | 26 % | +1.4 (1.02) | +3.1 / -1.9 | -14.5 / +6.3 | -19.4 | screen fails |
| SENSEX opt P_S | 108 | 19 % | +2.1 (1.06) | +3.7 / -1.2 | -5.9 / +4.2 | -4.7 | screen fails |
| SENSEX opt I_H | 66 | 27 % | +7.8 (1.23) | +8.9 / +5.5 | -8.3 / +7.6 | -11.2 | screen fails |
| SENSEX opt I_S | 66 | 23 % | +1.3 (1.06) | +2.3 / -0.8 | -2.2 / +1.8 | -5.1 | screen fails |
| SENSEX opt B_H | 107 | 18 % | -7.9 (0.82) | -6.8 / -10.2 | -8.2 / +1.6 | -23.2 | screen fails |
| SENSEX opt B_S | 107 | 18 % | -1.7 (0.93) | -0.6 / -4.1 | -5.3 / +1.6 | -8.1 | screen fails |
| SENSEX opt Z_H | 144 | 6 % | -14.2 (0.47) | -13.6 / -15.3 | -6.2 / -8.4 | -23.8 | screen fails |
| NIFTY opt P_H | 190 | 25 % | -11.0 (0.80) | -9.5 / -14.1 | -1.9 / -6.7 | -19.3 | screen fails |
| NIFTY opt P_S | 190 | 18 % | -0.8 (0.97) | +0.8 / -3.9 | +0.7 / -5.2 | -6.0 | screen fails |
| NIFTY opt I_H | 135 | 20 % | -11.8 (0.72) | -10.6 / -14.2 | -6.4 / -0.4 | -22.0 | screen fails |
| NIFTY opt I_S | 135 | 20 % | +0.0 (1.00) | +1.3 / -2.4 | -0.2 / -0.8 | -5.6 | screen fails |
| NIFTY opt B_H | 198 | 20 % | -7.7 (0.82) | -6.4 / -10.4 | -4.0 / +0.1 | -16.2 | screen fails |
| NIFTY opt B_S | 198 | 16 % | -3.0 (0.89) | -1.7 / -5.6 | -2.9 / +2.2 | -7.8 | screen fails |
| NIFTY opt Z_H | 259 | 8 % | -20.6 (0.36) | -19.5 / -22.6 | -8.0 / -4.5 | -25.5 | screen fails |
| NIFTY fut F_I_H | 604 | 42 % | -3.8 (0.76) | -1.0 / -9.5 | -2.0 / -0.3 | -4.7 | screen fails |
| NIFTY fut F_I_S | 604 | 37 % | -3.2 (0.75) | -0.3 / -8.8 | -1.0 / -0.4 | -3.5 | screen fails |
| NIFTY fut F_B_H | 929 | 39 % | -10.2 (0.54) | -5.7 / -19.2 | -2.9 / -2.1 | -10.8 | screen fails |
| NIFTY fut F_B_S | 929 | 33 % | -9.4 (0.51) | -4.9 / -18.4 | -2.3 / -2.1 | -9.8 | screen fails |
| BANKNIFTY fut F_I_H | 884 | 42 % | -9.2 (0.66) | -5.4 / -16.9 | -4.3 / -1.7 | -10.3 | screen fails |
| BANKNIFTY fut F_I_S | 884 | 32 % | -7.4 (0.63) | -3.6 / -15.1 | -2.7 / -1.7 | -7.8 | screen fails |
| BANKNIFTY fut F_B_H | 863 | 40 % | -9.8 (0.57) | -5.9 / -17.5 | -3.6 / -0.9 | -10.5 | screen fails |
| BANKNIFTY fut F_B_S | 863 | 34 % | -7.6 (0.59) | -3.7 / -15.3 | -2.2 / -1.4 | -7.9 | screen fails |
| SHARES S_GO_H | 5108 | 38 % | -10.6 (0.76) | -5.5 / -20.7 | -5.6 / -2.7 | -11.1 | screen fails |
| SHARES S_GO_S | 5108 | 32 % | -9.9 (0.72) | -4.8 / -20.0 | -5.2 / -3.0 | -10.0 | screen fails |
| SHARES S_FADE_H | 5108 | 52 % | -8.0 (0.80) | -2.9 / -18.2 | -2.2 / -4.3 | -8.4 | screen fails |

## Reading it

- **The purchases do catch the big days and give it all back on the others.** SENSEX P_H: +Rs 33.5 L on 47 days with a 10 x move,
  -Rs 32.1 L on the other 61. NIFTY P_H: +Rs 16.2 L against -Rs 27.2 L. Every option rule shows this pattern.
- The best line (SENSEX I_H, +Rs 7.8 L) loses in DISCOVERY, loses Rs 11.2 L without its three best trades, and the same rule loses
  Rs 11.8 L on NIFTY.
- "Hero zero" is the worst: 6 to 8 % of the days win.
- Index futures and shares lose in every rule, shares both with and against the move, and also without any slippage (charges
  included): after a sudden move there is no direction left that pays the costs.
- No option verdict hangs on the assumed 1 % slippage: with none, the NIFTY purchases at 3 x target turn slightly positive (P_S +0.8 L,
  I_S +1.3 L), both still negative in DISCOVERY and without the three best trades.

## Limits

Today's NIFTY 200 members (survivorship); the index stands for its future; a burst's real fills are worse than 1 %; the option data
end before 31 Dec 2026. Not to be repeated with other thresholds, strikes, stops, targets or hours.

## Built all the same, as a small paper measurement (1 Jan 2027)

The owner asked for it after this result ("Create a new rule for this type of moving and trade"): SENSEX I_H as the agent
`opt_sensex_move` (`agents/candidate_sensexmove.py`), paper only, off by default, Rs 10,000 of premium a trade. That does not
change the verdict above: the rule failed. At that size the study's 66 trades were about +Rs 78 k in total, -Rs 1.1 L without the
best three, worst drawdown about Rs 86 k, 13 losses in a row, and 48 of 66 trades lost.
