# Regular batch 40: shares around the ex-dates of dividends, rights issues, buybacks and demergers (1 Jan 2027)

Owner's request: "Let's find a good idea for shares". `stratlab/regular_batch40.py` was committed and pushed (df3da03) before any
result was computed and run once. Research only; nothing trades. The question: does the fall that `split_short` earns after a split
or bonus also follow other ex-dates, and is there buying just before them? The idea comes from a result on the same years, so a
pass would be no independent proof.

Daily files 2012-01-02 - 2026-12-28 (3,715 sessions, 1,100 - 2,461 shares a day). Rs 1 lakh a trade, 0.15 % slippage a side,
N = 351,296. **None of the six passes. RIGHTS_S comes close: it passes everything but the doubled slippage.**

| Rule | Trades | Wins | Net | PF | DISCOVERY halves | Slippage x2 | Entry 0.3 % worse | Verdict |
|---|---:|---:|---:|---:|---|---:|---:|---|
| DIV_S after a dividend of 2 % or more | 4,680 | 50 % | -3.21 L | 0.92 | -0.85 / -0.09 L | -17.17 L | -17.21 L | fails the screen |
| RIGHTS_S after a rights ex-date | 594 | 60 % | +2.32 L | 1.46 | +0.47 / +0.90 L | +0.55 L | +0.55 L | passes the screen; fails the add rule |
| BUYBACK_S after a buyback record date | 1,045 | 49 % | -1.27 L | 0.86 | -0.59 / -0.08 L | -4.37 L | -4.39 L | fails the screen |
| DEMERGER_S after a demerger | 190 | 57 % | +1.08 L | 1.76 | +0.46 / +0.52 L | +0.52 L | +0.52 L | fails: 131 discovery trades, 150 needed |
| BUYBACK_RUN three sessions before | 204 | 46 % | -0.20 L | 0.90 | -0.09 / -0.14 L | -0.80 L | -0.80 L | fails the screen |
| RIGHTS_RUN three sessions before | 96 | 48 % | +0.59 L | 1.41 | +0.20 / +0.15 L | +0.30 L | +0.30 L | fails: 43 discovery trades, 60 needed |

(The two RUN rows: excess over holding the 500 most traded shares meanwhile.)

RIGHTS_S: 120 events; FINAL 339 trades, +0.94 L, PF 1.29, without its three best +0.70 L, but -0.07 L at doubled slippage and with entries
0.3 % worse. 12 of 14 years are positive, 2026 is not. 14 % of the trades, those whose open was the day's best price, hold 87 % of the
profit: it depends on a fill very near the opening price. DSR 0.

Reading: the fall after an ex-date belongs to events that give NEW CHEAP SHARES (splits, bonuses, rights, perhaps demergers), not to cash
(dividends, buybacks). After a demerger most shares trade delivery-only for about ten sessions: 39 events of 169 remain.
Do not retest with other holds, dividend sizes, floors, universes or the reverse. Only new real entry prices can change the view of
RIGHTS_S.
