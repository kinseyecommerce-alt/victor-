# Regular search: what is tested, what data exist, how a study is done

Working notes of the daily strategy search. Keep them up to date after every batch; the newest REGULAR_BATCHn.md holds the next number and N.

## Already tested, do not retest with other levels, stops, filters, floors or holds

- batch 21 (F&O ban list: BANIN_S passed and is the PAPER agent ban_short)
- batch 22 (small-company gap rules SG_*)
- batch 23 (open interest against the market-wide limit, surges and drops of open interest, "long / short build-up")
- batch 24 (72 trailing-stop exits: only auc_fade takes one, RUN_2, live since 29 Dec; no further exit versions on this history)
- batch 25 (big one-day moves with and without company news, exchange letters, order wins; 14 rules, none passed; not the opposite trades either)
- batch 26 (opening-gap strategies split by company news before 09:00; 10 trials, none passed; no other time windows or kinds of news)
- batch 27 (loss limit of 1 / 2 / 3 times the credit for the four hold-to-expiry option structures; 12 trials, used as a guard; no other multiples, not another judging line)
- batch 28 (attn_on's trades split by company news; 3 trials, none passed; not the opposite version)
- batch 29 (index-futures cover on the three hold-to-expiry structures; 12 trials, none passed; no other trigger, share or buy-back distance)
- batch 30 (attn_on carried in the share's monthly future; 1 trial, failed; no other contract, exit minute, basis limit or slippage, and NOT "only shares without futures")
- batch 31 (buys after buyback, QIP, preferential and rating-upgrade filings, buys before investor meetings, shorts after a CEO / MD / CFO / auditor leaves; 10 rules, none passed; not their reverse either)
- batch 32 (monthly rollover share of stock futures, 4 rules, and buying the share while selling its future; none passed; not the reverse, no other ranking or yield limit)
- batch 33 (buying the market for the week after the monthly expiry; did not pass, t 1.62; it runs as the PAPER agent fut_expiry_week on the user's yes; no other entry day, hold, basket, filter or stop)
- batch 34 (level and change of the amounts financed in the exchange's margin-trading report, forced selling; 7 rules, none passed; not the reverse, no other ranking or window)
- batch 35 (company yearly accounts: value, return on equity, magic formula, profit growth, accruals; 7 rules, none passed; no other number of shares, hold or quarter month)
- batch 36 (seven held shorts of batches 25-34 paired with NIFTY; none passed; no other hedge, ratio or hold)
- batch 37 (67 old held share rules on the 500 most traded companies of the time; none passed)
- batch 38 (following a sudden move later in the day: cheap SENSEX / NIFTY options on expiry day, "hero zero", one index future, shares moving 1.5 % in 15 minutes with volume, followed or faded; 25 rules, none passed; SENSEX I_H runs as the PAPER agent opt_sensex_move at the user's request; no other threshold, strike, stop, target or hour)
- batch 39 (news during the session)
- batch 40 (ex-dates of company events; RIGHTS_S runs as the PAPER agent rights_short; only real entry prices can change it); batches 41 and 42 (expiry-day option pullback buying: no other depths, candles, stops, targets, strikes, hours, constructions or filters)
- batch 43 (shares: jump and then pullback, turn or flag: no other jumps, depths, waits, holds, stops, universes or market filter)
- batch 44 (IPO lock-in: A90_S runs as the PAPER agent ipo_short; no other windows, holds, hours or sizes)
- batch 45 (settlement average on expiry day: SELL_1520 / BUY_1520 run as the PAPER agents opt_settle_nifty / opt_settle_sensex; sold straddles of 15-60 minutes lose; no other minutes, gaps, strikes, volatility windows or holds; only real bid and ask prices can add something)
- batch 46 (buying a cheap out-of-the-money NIFTY / SENSEX option in the morning; all 8 lose; no other opening windows, premiums, targets, stops, sides or days to expiry)
- batch 47 (monthly NIFTY put insurance; no other distances, spreads or timing)
- batch 48 (collar, put spread collar, put backspread, futures sold below the 10-month mean or last year's value; none passed; no other distances, ratios, means or look-backs for a monthly NIFTY cover)
- batch 49 (one option position per expiry instead of three; 5 versions, none passed; no other choice, order or split of the three).
- batch 50 (six rules that trade every day: options sold overnight 15:20 to 09:20, NIFTY held overnight, the last half hour with the first half hour / the day; none passed; no other hours, strikes, wings, filters or directions; the overnight sellers belong on the one re-test with real quotes)
- batch 51 (when not to sell options: VIX jumps, NIFTY's volatility above VIX; 5 trials, none passed; no other jump, window or comparison; not the opposite)
- batch 52 (shares: 3-year losers, illiquid shares, strongest industries, shares behind their industry's leaders, largest / smallest fallers after a -3 % day; 6 rules, none passed; no other panic size, hold, look-back or count; not the reverse). Also done long ago under other names: SEAS12 = same calendar month, buying 5 sessions before results, low-volatility 30, dividend month, promoter buying, index additions. PANIC_WEAK is the PAPER agent panic_buy
- batch 53 (futures: NIFTY before and over holidays, on the day of and after a US Fed decision, after a falling Monday, after a market panic; stock futures against their industry, weekly and monthly; 8 rules, none passed; not the reverse)
- batch 54 (NIFTY, Next 50 and gold funds moved monthly: dual momentum, 10-month mean, inverse volatility; 3 rules, none passed; no other look-backs, funds or cash rules)
- batch 55 (quick trades of 10-30 minutes: shares behind or ahead of a market move, 1 % moves without volume, the 15:10-15:23 square-off, the same half hour of the last 20 days, NIFTY against BANKNIFTY; 6 rules, none passed: 0.05-0.10 % before costs against 0.145 % costs; not the reverse)

## Data and what is of no use

The printed OPENING price of the NIFTY fund (NIFTYBEES) is often wrong, in 2020-2022 on every second day: use stratlab/nifty_open.levels, never regular_batch36.fund_opens (batch 53).

Of no use, looked at: the short-selling report (a handful of rows a day). Too few events: the first F&O session. The exchange: one request stream at a time, at least 1.5 s between starts (3 s on www.nseindia.com), three refusals in a row = stop. If still on this machine, data are in the scratchpad: b25/cm (daily files), b25/ann, bm, ca, oi (feeds; readers in stratlab/regular_batch25.py and regular_batch31.py), ts/min (1-minute bars of every share 2022-26, with volume), ts/opt (1-minute index and option bars, NIFTY / SENSEX), ts/work24/vix.json (daily India VIX), b33f/raw + pairs.txt (the exchange's whole F&O files, all strikes, of 179 monthly expiry days and one week later, 2012-26; reader in regular_batch48.read), fut18/fo + b30/fo (stock futures of 988 days, 97 shares), b32/eve (stock futures of all shares, day before each monthly expiry 2012-26), b33/cm (daily files around the expiries of 2005-2011), b34/mtf (260 weekly margin-trading reports), b35/doc + plan.json (5,964 yearly accounts 2018-26), b30/ban (748 ban lists). The 1-minute share prices are ADJUSTED for later splits, bonuses and dividends (up to 20 times): before mixing them with futures, options or official prices, scale them as regular_batch30 does (its SCALE paragraph). GitHub: only the attached repository may be read; look for ideas from public repositories by ordinary web search, never through the GitHub API.

## "Proven" strategies with a public record (looked at 1 Jan 2027, no trial, no rule)

Real funds from the exchange's daily closing prices, before tax and broker charges, against the NIFTY fund over the same months (to Dec 2026):
- Nifty Next 50 fund, 179 months: 14.8 % a year against 12.0 %, ahead in 10 of 15 years, worst fall -32 % / -29 % (month ends); t of the lead 1.2.
- Gold fund, 179 months: 9.3 %. Next 50 / gold 70 / 30, rebalanced monthly: 13.9 %, worst fall -17 %; t of the lead 0.5. Mix chosen after seeing the data.
- Midcap 150 (54 months) and enhanced value (51 months) funds: far ahead in the first half only. Momentum fund, 57 months: 8.8 % against 9.4 %.
  The Nifty200 Momentum 30 index's large lead is mostly the back-calculated part before its launch in August 2020.
Next 50 / gold runs as the PAPER holding next50_gold (off; NEXT50_GOLD.md: worst fall by day -25 %).
None proves a lead over NIFTY at t 2 with a long record; funds that closed are not in the comparison.

## Protocol

about 5-12 rules, the data, costs, slippage and the add rule frozen in stratlab/regular_batchN.py with tests on made-up prices, committed and pushed BEFORE any result; run once; never tune. Before the run, check that EVERY input file is read with a plausible number of rows. The next batch number and N_LAB stand in the newest report. Stocks: point-in-time lists (regular_momrot_pit) and a limit on open positions; options: real prices. YARDSTICK (REGULAR_BATCH36.md): a held buy is judged against REALLY HOLDING the list's shares from the same price to the same price (regular_batch35.fair or regular_batch37.money), never against regular_batch17.bench, which is too high; a held short is judged as a pair with NIFTY bought for the same money (regular_batch36.pair); 60 trades are the minimum for held trades, 150 for day trades. A pass of a held rule must also beat the list and the NIFTY fund as a portfolio of 20 slots (regular_batch37.portfolio). Never use this to turn an old rejection into a pass. A profit factor above about 3 on many trades means a fault first: check that every position is booked, losers included (batch 37's V20). A share held for days can be moved to the trade-for-trade series (BE) in the meantime: sell it there (regular_batch25.prices gives those opens as X, `run` shows how); never use regular_momrot_pit.exit_price or regular_batch21.leave on the ordinary series alone, they book half the last close. For every option rule also report its result before the assumed slippage (1 % of the price on every fill, never measured) and say how much of the verdict depends on it. Do NOT re-test a rejected option rule with a lower slippage: that re-test is planned once, on the cost measured by index_quote_recorder.py (after 30 recorded sessions including 6 expiry days), and only when the user asks for it. Standing check for every rule that enters at the day's OPENING price on daily bars: report (a) how many trades, and how much of the profit, come from days where the open was the best price of the day for the trade (within 0.1 %), and (b) the result when every entry is 0.3 % and 0.5 % worse than the open; say plainly when the profit depends on the exact opening price (regular_batch25.open_check and average_entry). When a study needs a price floor or any other number from unadjusted prices, read the printed prices directly and test that reading. After a pass, check it: realistic capital, without its best trades, recent years, late entry where data exists, correlation < 0.70 with existing agents.
