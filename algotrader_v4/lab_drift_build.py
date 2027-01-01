"""
lab_drift_build.py - builds lab_drift.json, the lab reference the drift monitor (drift_monitor.py) uses for the agents that
came from the REGULAR studies (10-25 Dec 2026). Research-data step, run by hand; the app only reads the JSON.

    python lab_drift_build.py --b20 <regular_batch20 result> --b9 <regular_batch9 result> --sensex <regular_sensex result>
                              --b5 <regular_batch5 result> --split <regular_split_short result>
                              --b21 <regular_batch21 result> --b40 <regular_batch40 result>
                              --b44 <regular_batch44 result>
                              --b24 <regular_batch24 result> --b24-days <its work directory's rows.json> [--out lab_drift.json]
    A result file that is not given keeps its strategies' present entries (--sensex needs --b20 for the calendar).

WHY (27 Dec 2026): lab_risk.json covers the 7 agents of the first lab. The 19 agents added later had nothing to be compared
with, so the monitor could not warn when one of them stopped behaving as tested.
WHY A SECOND FILE: lab_risk.json also feeds the risk-budget allocator (risk_budget.scale divides a budget by the lab's daily
volatility). These references must never change a trade size, so they live in a file that only the drift monitor opens and
carry no daily volatility.

Each result file is the study's own `--out` (trades at the study's size and costs):
  --b20     stratlab/regular_batch20.py: table `ref` = the 11 NIFTY intraday option rules that are agents, one row a session
            (the regular option engine's replay, the same rows its correlation checks used; STRADDLE920-sl50-expiry is
            its STR0920_SL50-exp: the 259 trades and +Rs 1.55 L of stratlab/STRADDLE920.md), and `ts` = the calendar
  --b9      stratlab/regular_batch9.py: NK_K2 / NK_K3, one row a structure
  --sensex  stratlab/regular_sensex.py: A_1030 / A_1200, one row an expiry day
  --b5      stratlab/regular_batch5.py: GF3_8, one row a stock and day
  --split   stratlab/regular_split_short.py: SP_D1_5, one row a stock and day
  --b21     stratlab/regular_batch21.py: BANIN_S, one row a stock and day
  --b40     stratlab/regular_batch40.py: RIGHTS_S, one row a stock and day
  --b44     stratlab/regular_batch44.py: A90_S, one row a stock and day
  --b24     stratlab/regular_batch24.py: auc_fade with its trailing stop (RUN_2), one row a stock and day at the study's
            Rs 50 lakh a trade, here divided by 50 = the agent's Rs 1 lakh at scale 1.0; --b24-days = the study's sessions.
            Used only while VALIDATED_AUCTION_TRAIL_PCT is on (the agent's LAB_ID is then AUC-FADE-2PCT-RUN_2); the
            present 09:20 exit keeps its lab_risk.json reference
AF2_HALF (gap_half) ran on the server (open_scalp_job.py), which kept no trade table: its entry holds only what the study's
own log line gives (stratlab/OPEN_SCALP.md), so that agent is checked for trade frequency and entry slippage only.
`builder/promoted` (bld_promoted) has no entry: it is not one rule; the builder's forward family follows each of its rules.

For every rule:
  * bet: what the study counts as ONE trade - "day" (every leg and re-entry of a session), "group" (the legs of one
    structure) or "row" (a ledger row) - so the monitor counts live trades the same way;
  * fixed_size: the agent sizes by the study's own rule (Rs 5 L of margin / Rs 1 L of maximum loss) and ignores the
    notional scale, so its money figures are compared at factor 1.0;
  * trades, sessions, trades per session; net per bet (mean, std), win %, total; the worst day and the largest drawdown
    of the whole study;
  * mean20_band: percentiles of the mean of 20 CONSECUTIVE bets, from a stationary block bootstrap of the study's bets
    in time order (mean block 10 bets; not lab_risk.json's i.i.d. draw: a stock rule's trades of one day rise and fall
    together, and an i.i.d. band would be too narrow for them);
  * block_dd / block_total: stationary block bootstrap (mean block 10 sessions) of the daily net over HORIZON sessions =
    the length of lab_risk.json's calendar, so a drawdown band means the same for every agent: three years of trading;
  * ref_slippage_bps: the study's slippage per fill in bps of the price (the stock rules 5 / 15; options 100 = 1 % of
    the price, with slip_floor_rs 0.05: the option engine takes at least Rs 0.05, so an option under Rs 5 costs more
    than 100 bps - the monitor works the reference out on the prices the live fills had).
SENSEX: regular_sensex's result does not list its sessions (682, the days its BSE files cover). Its expiry days are
laid on NIFTY's sessions between its first and last day (707), which only adds days without a trade; trades per
session uses the study's own 682.
Nothing here changes a lab verdict or touches the trials ledger.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import date

import numpy as np

from stratlab import regular_momrot_pit as P
from stratlab import regular_swing as RS
from stratlab import robustness as R

HORIZON, MEAN_BLOCK, WINDOW = 726, 10.0, 20
FILES = ("b20", "b9", "sensex", "b5", "split", "b21", "b40", "b44", "b45", "b24")     # the result files, one argument each
OPT_FILL = ("sold at the open of the entry minute's bar less 1 % of the price (at least Rs 0.05), bought back the same way; "
            "a stop fills at the stop price, or the bar's open if that is worse (stratlab/regular_opt_engine)")
OPT = {"cal": "nifty", "bet": "day", "fixed_size": True, "slip": 100.0, "floor": 0.05, "fill": OPT_FILL}
SETTLE_FILL = ("sold / bought at the open of the 15:20 bar, 1 % of the price worse (at least Rs 0.05), settled at the option's value "
               "against the index's 15:00-15:30 average (live: the bid / ask)")
B20 = {**OPT, "src": "b20", "day": "entry_date"}
SOURCES = {
    "STRADDLE920-sl50-expiry": {**B20, "table": ("ref", "STR0920_SL50-exp"), "study": "stratlab/STRADDLE920.md"},
    "STRCOST_SL50-exp": {**B20, "table": ("ref", "STRCOST_SL50-exp"), "study": "stratlab/REGULAR_OPTIONS.md"},
    "STRRE1230-exp": {**B20, "table": ("ref", "STRRE1230-exp"), "study": "stratlab/REGULAR_OPTIONS.md"},
    "STR1430_SL40-exp": {**B20, "table": ("ref", "STR1430_SL40-exp"), "study": "stratlab/REGULAR_OPTIONS.md"},
    "STRCOMBSL30-exp": {**B20, "table": ("ref", "STRCOMBSL30-exp"), "study": "stratlab/REGULAR_OPTIONS.md"},
    "SELL_ST_30": {**B20, "table": ("ref", "SELL_ST_30"), "study": "stratlab/REGULAR_OPTIONS.md"},
    "JADE-exp": {**B20, "table": ("ref", "JADE-exp"), "study": "stratlab/REGULAR_BATCH2.md"},
    "IC_WIDE-exp": {**B20, "table": ("ref", "IC_WIDE-exp"), "study": "stratlab/REGULAR_BATCH2.md"},
    "STR1030_SL30-exp": {**B20, "table": ("ref", "STR1030_SL30-exp"), "study": "stratlab/REGULAR_BATCH4.md"},
    "STR1200_SL40-exp": {**B20, "table": ("ref", "STR1200_SL40-exp"), "study": "stratlab/REGULAR_BATCH4.md"},
    "PREM10_SL100-exp": {**B20, "table": ("ref", "PREM10_SL100-exp"), "study": "stratlab/REGULAR_BATCH4.md"},
    "NK_K2": {**OPT, "src": "b9", "table": ("trades", "NK_K2"), "day": "exit_date", "bet": "group",
              "study": "stratlab/REGULAR_BATCH9.md"},
    "NK_K3": {**OPT, "src": "b9", "table": ("trades", "NK_K3"), "day": "exit_date", "bet": "group",
              "study": "stratlab/REGULAR_BATCH9.md"},
    "SENSEX_A_1030": {**OPT, "src": "sensex", "table": ("trades", "A_1030"), "day": "entry_date", "cal": "sensex",
                      "study": "stratlab/REGULAR_SENSEX.md"},
    "SENSEX_A_1200": {**OPT, "src": "sensex", "table": ("trades", "A_1200"), "day": "entry_date", "cal": "sensex",
                      "study": "stratlab/REGULAR_SENSEX.md"},
    "GF3_8": {"src": "b5", "table": ("trades", "GF3_8"), "cal": "j", "warm": RS.WARM, "bet": "row", "fixed_size": False,
              "slip": 5.0, "study": "stratlab/REGULAR_BATCH5.md",
              "fill": "entry = the official open, exit = the official close, 5 bps slippage a side (live: out at 15:15)"},
    "SP_D1_5": {"src": "split", "table": ("trades", "SP_D1_5"), "cal": "j", "warm": P.WARM, "bet": "row",
                "fixed_size": False, "slip": 15.0, "study": "stratlab/REGULAR_BATCH17.md",
                "fill": "short at the official open, cover at the official close, 15 bps slippage a side (live: the bid "
                        "at 09:15:05, out at 15:15)"},
    "BANIN_S": {"src": "b21", "table": ("trades", "BANIN_S"), "cal": "j", "warm": P.WARM, "bet": "row",
                "fixed_size": False, "slip": 10.0, "study": "stratlab/REGULAR_BATCH21.md",
                "fill": "short at the official open, cover at the official close, 10 bps slippage a side (live: the bid "
                        "at 09:15:05, out at 15:15)"},
    "RIGHTS_S": {"src": "b40", "table": ("trades", "RIGHTS_S"), "cal": "j", "warm": P.WARM, "bet": "row",
                "fixed_size": False, "slip": 15.0, "study": "stratlab/REGULAR_BATCH40.md",
                "fill": "short at the official open, cover at the official close, 15 bps slippage a side (live: the bid "
                        "at 09:15:05, out at 15:15)"},
    "A90_S": {"src": "b44", "table": ("trades", "A90_S"), "cal": "j", "warm": 2623, "bet": "row",
              "fixed_size": False, "slip": 15.0, "study": "stratlab/REGULAR_BATCH44.md",
              "fill": "short at the official open, cover at the official close, 15 bps slippage a side (live: the bid "
                      "at 09:15:05, out at 15:15)"},
    "NIFTY_SETTLE_1520": {**OPT, "src": "b45", "table": ("NIFTY", "NIFTY_SETTLE_1520"), "cal": "b45", "bet": "row",
                          "study": "stratlab/REGULAR_BATCH45.md", "fill": SETTLE_FILL},
    "SENSEX_SETTLE_1520": {**OPT, "src": "b45", "table": ("SENSEX", "SENSEX_SETTLE_1520"), "cal": "b45", "bet": "row",
                           "study": "stratlab/REGULAR_BATCH45.md", "fill": SETTLE_FILL},
    "AUC-FADE-2PCT-RUN_2": {"src": "b24", "table": ("auc_fade", "RUN_2"), "cal": "b24", "size": 50.0, "bet": "row",
                            "fixed_size": False, "slip": 5.0, "study": "stratlab/REGULAR_BATCH24.md",
                            "fill": "entry = the 09:15 bar's open, exit = the 09:20 bar's open, or for a winner the open of "
                                    "the bar after the one that reached the stop / the 15:15 bar's open, 5 bps slippage a side"},
}
# open_scalp/v1's own log line of 23 Dec 2026 (the study kept no trade table): 13,156 trades in 2,705 sessions
# 2016-01-01..2026-12-22, net Rs 13,389,623 = Rs 1,017.8 a trade at Rs 5 lakh a trade
SUMMARY_ONLY = {
    "AF2_HALF": {"trades": 13156, "sessions": 2705, "net_total": 13389623.0, "net_mean": 1017.8, "first": "2016-01-01",
                 "last": "2026-12-22", "bet": "row", "fixed_size": False, "ref_slippage_bps": 5.0,
                 "study": "stratlab/OPEN_SCALP.md",
                 "fill_model": "entry = the 09:15 bar's open, exit = half the gap closed (at the target) or the 09:30 "
                               "bar's open, 5 bps slippage a side",
                 "partial": "summary only: the study ran on the server and kept no trade table, so there is no "
                            "20-trade band and no drawdown band"},
}


def _pct(a, ps=(5, 50, 95, 99)) -> dict:
    return {f"p{p}": round(float(np.percentile(a, p)), 2) for p in ps}


def window_means(nets, k: int = WINDOW, n_mc: int = 2000, seed: int = 1) -> np.ndarray:
    """Means of k consecutive bets of n_mc stationary-bootstrap paths of the bets in time order."""
    x = np.asarray(nets, float)
    idx = R.stationary_bootstrap_indices(len(x), n_mc, MEAN_BLOCK, np.random.default_rng(seed))[:, :min(k, len(x))]
    return x[idx].mean(axis=1)


def block_bands(daily, horizon: int = HORIZON, n_mc: int = 2000, seed: int = 0) -> tuple[dict, dict]:
    """(max-drawdown percentiles, total-net percentiles) of stationary-bootstrap paths of `horizon` sessions."""
    d = np.asarray(daily, float)
    h = min(horizon, len(d))
    idx = R.stationary_bootstrap_indices(len(d), n_mc, MEAN_BLOCK, np.random.default_rng(seed))[:, :h]
    return _pct(np.array([R.max_drawdown(d[r]) for r in idx])), _pct(d[idx].sum(axis=1))


def stats(nets, daily, n_mc: int = 2000, sessions: int | None = None) -> dict:
    """`sessions`: the study's own session count when `daily` was laid on a longer calendar."""
    nets, daily = np.asarray(nets, float), np.asarray(daily, float)
    dd, tot = block_bands(daily, n_mc=n_mc)
    sessions = int(sessions or len(daily))
    return {"trades": int(len(nets)), "sessions": sessions, "trades_per_session": round(len(nets) / sessions, 4),
            "net_mean": round(float(nets.mean()), 2), "net_std": round(float(nets.std(ddof=1)), 2),
            "win_pct": round(100 * float((nets > 0).mean()), 1), "net_total": round(float(nets.sum()), 2),
            "worst_day": round(float(daily.min()), 2), "observed_max_dd": round(R.max_drawdown(daily), 2),
            "mean20_band": _pct(window_means(nets, n_mc=n_mc)), "block_dd": dd, "block_total": tot,
            "horizon": int(min(HORIZON, len(daily)))}


def _report_row(rep: dict, spec: dict) -> dict:
    """The study's own total of this rule, to check the table against."""
    rid = spec["table"][1]
    if spec["cal"] == "b24":
        r = ((rep["strategies"].get(spec["table"][0]) or {}).get("versions") or {}).get(rid) or {}
        return {"trades": r["trades"], "net": r["net"] / spec["size"]} if r else {}
    return (rep.get("refs") or {}).get(rid) or next((r for r in rep.get("results") or [] if r.get("id") == rid), {})


def series(spec: dict, files: dict) -> tuple[list, list, str, str, int]:
    """(net per bet in time order, net per session with the days without a trade as 0, first day, last day, the
    study's own number of sessions)."""
    j = files[spec["src"]]
    rep = j["report"]
    if spec["cal"] == "b24":                                 # rows = [strategy, symbol, day, {version: {"net": ..}}]
        cal = [f"{d // 10000}-{d // 100 % 100:02d}-{d % 100:02d}" for d in j["days"]]
        ses = rep["sessions"][spec["table"][0]]              # [first, first of FINAL, last, number]
        if [cal[0], cal[-1], len(cal)] != [ses[0], ses[2], ses[3]]:
            raise ValueError(f"{spec['table'][0]}: the list of sessions is not the study's ({ses})")
        pos, daily = {d: i for i, d in enumerate(cal)}, [0.0] * len(cal)
        rows = sorted((t[2], t[1], float(t[3][spec["table"][1]]["net"]) / spec["size"]) for t in j["rows"]
                      if t[0] == spec["table"][0])
        for d, _s, net in rows:
            daily[pos[d]] += net
        return [net for _d, _s, net in rows], daily, cal[0], cal[-1], len(cal)
    if spec["cal"] == "b45":                                 # one agent trades both 15:20 rules of its index
        sym = spec["table"][0]
        cal = j["days"][sym]
        pos, daily = {d: i for i, d in enumerate(cal)}, [0.0] * len(cal)
        rows = sorted((t["entry_date"], r, float(t["net"])) for r in ("SELL_1520", "BUY_1520") for t in j["trades"][f"{sym} set"][r])
        for d, _r, net in rows:
            daily[pos[d]] += net
        return [net for _d, _r, net in rows], daily, cal[0], cal[-1], len(cal)
    rows = j[spec["table"][0]][spec["table"][1]]
    if spec["cal"] == "j":                                   # stock studies: `j0` = the session's index, WARM = the first
        ses = rep["sessions"]
        n, first, last = (ses, rep["first"], rep["last"]) if isinstance(ses, int) else (ses[2], ses[0], ses[1])
        rows = sorted(rows, key=lambda t: (t["j0"], t["symbol"]))
        daily = [0.0] * n
        for t in rows:
            if not 0 <= t["j0"] - spec["warm"] < n:
                raise ValueError(f"{spec['table'][1]}: session index {t['j0']} is outside the study's {n} sessions")
            daily[t["j0"] - spec["warm"]] += float(t["net"])
        return [float(t["net"]) for t in rows], daily, first, last, n
    cal = [r[0] for r in files["b20"]["ts"]]                # NIFTY's sessions 2021-26
    n = len(cal)
    if spec["cal"] == "sensex":                              # see the module text: the study's own days are not listed
        cal, n = [d for d in cal if rep["first"] <= d <= rep["last"]], int(rep["sessions"])
        if not n <= len(cal):
            raise ValueError(f"SENSEX: the study has {n} sessions, NIFTY's calendar only {len(cal)} in its range")
    pos = {d: i for i, d in enumerate(cal)}
    rows = sorted(rows, key=lambda t: t[spec["day"]])
    daily = [0.0] * len(cal)
    for t in rows:
        if t[spec["day"]] not in pos:
            raise ValueError(f"{spec['table'][1]}: {t[spec['day']]} is not a session of the calendar")
        daily[pos[t[spec["day"]]]] += float(t["net"])
    return [float(t["net"]) for t in rows], daily, cal[0], cal[-1], n


def build(files: dict, n_mc: int = 2000, log=print) -> dict:
    out = {"built": date.today().isoformat(), "horizon": HORIZON,
           "source": "the regular studies' own result files, study size and costs (lab_drift_build.py)", "strategies": {}}
    for lab_id, spec in SOURCES.items():
        if spec["src"] not in files:
            continue
        nets, daily, first, last, sessions = series(spec, files)
        st = stats(nets, daily, n_mc, sessions)
        was = _report_row(files[spec["src"]]["report"], spec)
        if not was:                                          # the table must be the one the study reported on
            raise ValueError(f"{lab_id}: the study's report has no row for {spec['table'][1]}")
        if int(was["trades"]) != st["trades"] or abs(float(was["net"]) - st["net_total"]) > 1.0:
            raise ValueError(f"{lab_id}: {st['trades']} trades / {st['net_total']} are not the study's "
                             f"{was['trades']} / {was['net']}")
        out["strategies"][lab_id] = {**st, "first": first, "last": last, "bet": spec["bet"], "fixed_size": spec["fixed_size"],
                                     "ref_slippage_bps": spec["slip"], "fill_model": spec["fill"], "study": spec["study"]}
        if spec.get("floor"):
            out["strategies"][lab_id]["slip_floor_rs"] = spec["floor"]
        log(f"{lab_id}: {st['trades']} bets in {st['sessions']} sessions, mean {st['net_mean']:,.0f}, 20-bet p5 "
            f"{st['mean20_band']['p5']:,.0f}, dd p95 / p99 {st['block_dd']['p95']:,.0f} / {st['block_dd']['p99']:,.0f}")
    for lab_id, s in SUMMARY_ONLY.items():
        out["strategies"][lab_id] = {**s, "trades_per_session": round(s["trades"] / s["sessions"], 4)}
        log(f"{lab_id}: summary only, {s['trades']} trades in {s['sessions']} sessions")
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    for k in FILES:
        ap.add_argument(f"--{k}")
    ap.add_argument("--b24-days")
    ap.add_argument("--b45-days")                            # {"NIFTY": [every session of the data], "SENSEX": [...]}
    ap.add_argument("--out", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "lab_drift.json"))
    ap.add_argument("--mc", type=int, default=2000)
    a = ap.parse_args(argv)
    files = {}
    for k in FILES:
        if getattr(a, k):
            with open(getattr(a, k)) as fh:
                files[k] = json.load(fh)
    if "b40" in files:                                       # this study writes its report at the top level
        files["b40"]["report"] = {k: files["b40"][k] for k in ("sessions", "results")}
    if "b44" in files:                                       # judged from its first trade (session 2623 of 3715) on
        files["b44"]["report"] = {"sessions": ["2022-08-01", "2026-12-28", 3715 - 2623], "results": files["b44"]["results"]}
    if "b45" in files:
        with open(a.b45_days) as fh:
            files["b45"]["days"] = json.load(fh)
        files["b45"]["report"] = {"results": [{"id": f"{s}_SETTLE_1520", **{k: sum(files["b45"]["results"][f"{s} set {r}"][k]
                                  for r in ("SELL_1520", "BUY_1520")) for k in ("trades", "net")}} for s in ("NIFTY", "SENSEX")]}
    if "b24" in files:
        with open(a.b24_days) as fh:
            files["b24"]["days"] = json.load(fh)["cal"]
    res = build(files, a.mc)
    if len(files) < len(FILES):
        with open(a.out) as fh:
            res["strategies"] = {**json.load(fh)["strategies"], **res["strategies"]}
    with open(a.out, "w") as fh:
        json.dump(res, fh, indent=1, sort_keys=True)
    print("written", a.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
