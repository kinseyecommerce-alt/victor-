# Regular batch 7: rules from public "Claude trading skills" (23 Dec 2026)

Owner's request: "can we add trading skills to this app, find GitHub". Research only; nothing trades.

## Source

`github.com/tradermonty/claude-trading-skills` (MIT licence, commit 0135577, read 23 Dec 2026): 87 skills for US
stocks. A skill is a checklist with helper scripts that an assistant follows; it is not a strategy that trades. Most
need paid US data feeds (FMP, Finviz, Alpaca) and none has NSE support. Two India-specific collections found by search
could not be opened from this session and were not read.

Only the skills with a concrete daily-bar entry rule were testable on our data. Their rules were written down in
`stratlab/regular_batch7.py` and committed (cf8df73) before any result was computed.

## Result: 0 of 13 pass

Data: 97 NIFTY-100 stocks + NIFTY 50, daily bars, 3,410 sessions after warm-up (28 Jan 2013 to 14 Dec 2026). Rs 1 lakh a
trade, 5 bps slippage a side, full costs. Judge: `regular_options.judge` (first 70 % of sessions: both halves
positive, PF >= 1.15, >= 150 trades). No rule passed that screen, so the last 30 % was never looked at.

| Rule | From skill | Trades | Before costs | After costs | PF | Why it failed |
|---|---|---|---|---|---|---|
| MB4_H3 | momentum burst (4 % day, hold 3) | 5,927 | -5.29 L | -19.29 L | 0.82 | loses in both halves |
| MB4_H5 | same, hold 5 | 5,711 | +3.70 L | -9.80 L | 0.92 | loses after costs |
| MB4Q_H3 | + setup quality | 4,041 | +0.34 L | -9.21 L | 0.87 | loses after costs |
| MB4Q_H5 | + setup quality, hold 5 | 3,923 | +3.69 L | -5.59 L | 0.93 | loses after costs |
| MB4Q_UP_H5 | + NIFTY above its 50-day mean | 2,616 | +7.13 L | +0.94 L | 1.02 | first half -3.46 L, PF 1.11 |
| MBRX_H3 | range expansion | 10,338 | -17.66 L | -42.06 L | 0.72 | loses in both halves |
| EH_H3 | exhaustion hammer, hold 3 | 2,018 | +2.08 L | -2.69 L | 0.89 | loses after costs |
| EH_H5 | same, hold 5 | 2,011 | +4.56 L | -0.19 L | 0.99 | flat after costs |
| EH_NOUC_H3 | hammer without the undercut | 4,932 | +2.93 L | -8.72 L | 0.86 | loses after costs |
| PS15_DAY | parabolic short, next day | 519 | +1.69 L | +1.26 L | 1.22 | second half -0.56 L |
| PS10_DAY | same, lower levels | 1,351 | +1.92 L | +0.81 L | 1.06 | PF 0.99 in discovery |
| DD_SHORT5 | distribution days, short NIFTY 5 days | 102 | -0.41 L | -0.51 L | 0.50 | loses, under 150 trades |
| DD_SHORT10 | same, 10 days | 91 | -0.81 L | -0.90 L | 0.35 | loses, under 150 trades |

DSR 0 for all at N = 327,054. Global N is now 327,054.

## Reading

- Buying a 4 % up-day in a NIFTY-100 stock and holding 3-5 days does not pay here: delivery costs (about Rs 240 a
  round trip per Rs 1 lakh) are larger than the small gross edge. The market filter helps but not enough.
- Shorting the day after a parabolic run is the only idea with a positive total; it lost in 2018-2022 (the second
  discovery half), so it fails the screen. It is close to the builder's `max_lottery` / `rally3` blocks.
- A cluster of distribution days was a poor reason to short NIFTY in this period.

## Decision

Nothing is built. The skills' other content (screeners on US feeds, review checklists) cannot run inside this app.

    python -m stratlab.regular_batch7 <yahoo json dir> --out f.json
