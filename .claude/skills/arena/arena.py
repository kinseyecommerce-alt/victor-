"""Rank the paper agents against each other. Read-only: one GET of the app's /validated page.
The page needs a sign-in: set ALGO_VIEW_KEY to the app's read-only VIEW_KEY, or let the session's network add it.

    python3 -I arena.py --url <app address>        (or the ALGO_URL environment variable)
    python3 -I arena.py --file validated.json      (a saved copy)
"""
import argparse
import json
import os
import re
import urllib.error
import urllib.request

MIN_LOSING = 30          # trades / days before a losing agent is more than bad luck
T_PAUSE = -1.65          # a loss this steady happens to a harmless agent about 1 time in 20
FALL_WATCH, FALL_PAUSE = 0.50, 0.75          # current fall from the best level / the agent's own loss limit
ORDER = {"PASSED": 0, "KEEP": 1, "WATCH": 2, "PAUSE?": 3, "NEW": 4, "OFF": 5}


def row(name: str, a: dict) -> dict:
    live, rd = a.get("live") or {}, a.get("live_readiness") or {}
    gate = rd.get("powered_gate") or {}
    n = int(live.get("n") or 0)
    # agents that sell several option legs a day book several rows for one bet: count days there
    sample = int(rd["days_traded"]) if rd.get("days_traded") is not None else n
    m = re.search(r">= (\d+) trades", str(gate.get("criteria") or ""))
    need = int(rd.get("target_days") or (m.group(1) if m else 100))
    cycles = "net_per_cycle" in live
    pos = a.get("positions") or []
    marks = [p.get("unrealised") for p in pos]
    closed, open_ = float(live.get("net") or 0), sum(float(x) for x in marks if x is not None)
    limit = float((a.get("limits") or {}).get("dd_kill") or 0)
    fall, t, total = float(a.get("drawdown") or 0), gate.get("t"), closed + open_
    used = fall / limit if limit > 0 else 0.0
    if not a.get("enabled"):
        verdict, why = "OFF", "switched off"
    elif a.get("dd_killed"):
        verdict, why = "PAUSE?", "hit its total loss limit"
    elif rd.get("ready"):
        verdict, why = "PASSED", "passed the live-readiness gate"
    elif not n and not pos:
        verdict, why = "NEW", "no trades yet"
    elif used >= FALL_PAUSE:
        verdict, why = "PAUSE?", f"used {used:.0%} of its loss limit"
    elif sample >= MIN_LOSING and t is not None and t <= T_PAUSE:
        verdict, why = "PAUSE?", "steady losses, unlikely to be bad luck"
    elif used >= FALL_WATCH:
        verdict, why = "WATCH", f"used {used:.0%} of its loss limit"
    elif total < 0 and sample >= MIN_LOSING:
        verdict, why = "WATCH", "losing over many trades"
    elif total < 0:
        verdict, why = "KEEP", "losing, but too few trades to judge"
    else:
        verdict, why = "KEEP", "in profit, not proven yet"
    return {"agent": name, "total": total, "closed": closed, "open": open_, "unpriced": marks.count(None), "sample": sample,
            "need": need, "unit": "days" if rd.get("days_traded") is not None else "cycles" if cycles else "trades", "win": live.get("win_pct"),
            # the ledger books a weekly option structure leg by leg: its fall mixes legs of one winning cycle
            "fall": None if cycles else fall, "per100": 100 * total / limit if limit > 0 else None, "verdict": verdict,
            "why": why}


def rank(data: dict) -> list[dict]:
    """Agents with trades by total profit after costs, best first; then new ones; then those switched off."""
    rows = [row(k, a) for k, a in (data.get("agents") or {}).items()]
    return sorted(rows, key=lambda r: (ORDER[r["verdict"]] >= 4, ORDER[r["verdict"]] if ORDER[r["verdict"]] >= 4 else 0,
                                       -r["total"], r["agent"]))


def inr(x: float) -> str:
    s, x = "-" if round(x) < 0 else "", abs(round(x))
    head, tail = str(x)[:-3], str(x)[-3:]
    while head:
        head, tail = head[:-2], head[-2:] + "," + tail
    return s + "₹" + tail


def table(rows: list[dict]) -> str:
    out = ["| # | Agent | Profit after costs | of which open | Win % | Fall from best | Per ₹100 of loss limit | Evidence | Verdict |",
           "|---|---|---|---|---|---|---|---|---|"]
    for i, r in enumerate((r for r in rows if ORDER[r["verdict"]] < 4), 1):
        win = "-" if r["win"] is None else f"{r['win']:.0f}"
        fall = "-" if r["fall"] is None else inr(r["fall"])
        per = "-" if r["per100"] is None else f"{r['per100']:+.0f}"
        out.append(f"| {i} | {r['agent']} | {inr(r['total'])} | {inr(r['open'])} | {win} | {fall} | {per} | "
                   f"{r['sample']} of {r['need']} {r['unit']} | {r['verdict']}: {r['why']} |")
    for v, text in (("NEW", "No trades yet"), ("OFF", "Switched off")):
        names = [r["agent"] for r in rows if r["verdict"] == v]
        if names:
            out.append(f"\n{text} ({len(names)}): " + ", ".join(names))
    out.append(f"\nAll agents: {inr(sum(r['total'] for r in rows))} after costs, of which "
               f"{inr(sum(r['open'] for r in rows))} is still open.")
    n = sum(r["unpriced"] for r in rows)
    if n:
        out.append(f"{n} open position(s) have no price now and are not counted.")
    return "\n".join(out)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default=os.environ.get("ALGO_URL", ""))
    ap.add_argument("--file")
    a = ap.parse_args()
    if a.file:
        with open(a.file, encoding="utf-8") as f:
            data = json.load(f)
    elif a.url:
        key = os.environ.get("ALGO_VIEW_KEY", "")
        req = urllib.request.Request(a.url.rstrip("/") + "/validated", headers={"X-API-Key": key} if key else {})
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                data = json.load(r)
        except urllib.error.HTTPError as exc:
            if exc.code == 401:
                raise SystemExit("The app wants its read-only key (VIEW_KEY); see SKILL.md")
            raise
    else:
        raise SystemExit("Give the app's address: --url or ALGO_URL")
    if not data.get("agents"):
        raise SystemExit("The app returned no agents (it may be restarting): try again in a minute")
    print(table(rank(data)))


if __name__ == "__main__":
    main()
