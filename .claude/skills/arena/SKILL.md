---
name: arena
description: >
  Agent arena for AlgoTrader Pro (PAPER only): ranks all paper agents against each
  other by profit after costs, with win rate, fall from the best level, a size-fair
  number and how much evidence there is, and a keep / watch / pause suggestion for
  each. Read-only: it never trades, pauses or changes anything. Use when the user
  types /arena or asks "which agent is best", "rank the agents", "which should we
  drop", "compare the agents".
---

# Arena: which paper agent is winning?

## Run

```bash
python3 -I .claude/skills/arena/arena.py            # reads ALGO_URL, or pass --url <app address>
```

It reads the app's `/validated` page, which needs the app's read-only `VIEW_KEY`: from the `ALGO_VIEW_KEY` variable, or added
to the request by the session's network credentials. Never ask for a key in chat, and never use the full `API_KEY`. If `ALGO_URL` is unset, use the app address already known in
the session, else ask the user. **This repository is public: never write the address into a file here.** If the page cannot be
read, say so; never fill in numbers from memory.

## Report

1. The answer first: who leads, who is worst, the total.
2. The table, with agent names as they are. Leave out columns that do not help the user.
3. Any `PAUSE?` or `WATCH` with its reason. A pause is only a suggestion: ask the user, never pause an agent yourself.
4. One line on evidence: almost every agent has too few trades, so today's leader may only be lucky.

## Read it correctly

- **Profit** = closed trades after costs plus open positions at their latest price. The agents use very different amounts of
  money, so rupee profit favours the big ones. **Per ₹100 of loss limit** compares them more fairly, but it depends on how
  each limit was set: a guide, not a second ranking.
- **Fall from best** is the current fall of closed profit from its highest level, not the worst one ever. The weekly option
  sellers show `-`: the app books each option leg separately, so the number would mislead.
- **Evidence** = trades (days for the expiry-day option agents, cycles for the weekly option sellers) out of the number the
  live-readiness gate needs.
- **Verdicts** are fixed rules in `arena.py`; do not change them to suit a result.
  - `PAUSE?`: hit its loss limit, used 75 % of it, or steady losses over 30+ trades (t <= -1.65)
  - `WATCH`: used half of its loss limit, or losing over 30+ trades
  - `KEEP`: everything else that has traded, including a loss over too few trades to judge
  - `PASSED`: the live-readiness gate is met. Tell the user; it is still PAPER and going live is a separate decision.
- `bld_promoted` is many builder strategies together, including the losses of its paused ones.

Changed the script? Run `python3 .claude/skills/arena/test_arena.py`.
