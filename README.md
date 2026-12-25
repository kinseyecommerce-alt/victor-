# AlgoTrader Pro

Paper trading of rule-based strategies on NSE and BSE, with prices from Zerodha Kite. **Paper only**: no real orders are
placed, and the strategies refuse to run in LIVE mode.

## What it does
- **Strategy agents** (`algotrader_v4/agents/`) trade at fixed times each day: opening-gap rules, option selling and
  intraday shorts after a split, plus holds after quarterly results. Each is switched on by its own setting.
- **Strategy builder** (`builder.py`) tests new rules every night on stored market data and paper-trades the best ones.
- **Research** (`stratlab/`) holds the studies behind each agent. Rules are fixed before a study is run, and the failed
  studies are kept so that the same idea is not tested twice.
- **Dashboard** (`frontend/`) shows positions, profit after costs, and each agent's state.

No strategy is proven yet. Paper results do not promise real profits.

## Run it on your computer
```bash
cd algotrader_v4
cp .env.example .env            # then fill in your own values; never commit this file
pip install -r requirements.txt
uvicorn main:app --host 0.0.0.0 --port 8000
```
Health check: `http://localhost:8000/health`. For the dashboard: `cd frontend && npm install && npm run dev`.

## Test
```bash
cd algotrader_v4
python test_pipeline.py         # the full suite; the builder tests make it slow
python test_rebuild.py
```

## Deploy
Railway builds `algotrader_v4/deploy/Dockerfile` from the `main` branch, so every merge to `main` goes live. Data that must
survive a restart is on the volume at `/data`. Deploy outside market hours (09:00-15:30 IST).

## Read more
| File | About |
|---|---|
| [algotrader_v4/CLAUDE.md](algotrader_v4/CLAUDE.md) | every module, agent, setting and safety rule |
| [algotrader_v4/API_V2.md](algotrader_v4/API_V2.md) | the dashboard API |
| [algotrader_v4/TESTING.md](algotrader_v4/TESTING.md) | testing |
| [algotrader_v4/REBUILD.md](algotrader_v4/REBUILD.md) | what the November 2026 rebuild removed |
| [algotrader_v4/stratlab/README.md](algotrader_v4/stratlab/README.md) | the strategy research |
