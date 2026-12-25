"""python3 .claude/skills/arena/test_arena.py"""
import arena


def agent(n=0, net=0.0, t=None, dd=0.0, kill=100_000, pos=(), days=None, **kw):
    rd = {"ready": False, "powered_gate": {"criteria": ">= 100 trades; one-sided", "t": t}}
    if days is not None:
        rd.update(days_traded=days, target_days=26)
    return {"enabled": True, "live": {"n": n, "net": net, "win_pct": 50.0}, "drawdown": dd, "limits": {"dd_kill": kill},
            "positions": [{"unrealised": x} for x in pos], "live_readiness": rd, **kw}


A = {"win": agent(45, 5e4, 2.1), "open": agent(1, -10.0, None, pos=(9e4, None)), "few": agent(2, -500.0, -3.0),
     "many": agent(276, -2e4, -0.9), "steady": agent(40, -3e4, -2.0), "deep": agent(5, 1e3, 0.1, dd=8e4),
     "half": agent(5, 2e3, 0.1, dd=5e4), "killed": agent(9, -9e4, -1.0, dd=1e5, dd_killed="2026-12-01"), "new": agent(),
     "legs": agent(40, -900.0, -2.5, days=10), "off": {**agent(3, 7e5, 1.0), "enabled": False}}
A["passed"] = agent(120, 4e4, 3.0)
A["passed"]["live_readiness"]["ready"] = True
R = arena.rank({"agents": A})
assert {r["agent"]: r["verdict"] for r in R} == {
    "win": "KEEP", "open": "KEEP", "few": "KEEP", "many": "WATCH", "steady": "PAUSE?", "deep": "PAUSE?", "half": "WATCH",
    "killed": "PAUSE?", "new": "NEW", "legs": "KEEP", "off": "OFF", "passed": "PASSED"}
assert [r["agent"] for r in R][:3] == ["open", "win", "passed"] and [r["agent"] for r in R][-2:] == ["new", "off"]
assert R[0]["total"] == 89_990 and R[0]["unpriced"] == 1
assert [arena.inr(x) for x in (0, 999, -1234, 870078.29, 12345678, -0.2)] == ["₹0", "₹999", "-₹1,234", "₹8,70,078", "₹1,23,45,678", "₹0"]
A["win"]["live"]["net_per_cycle"] = 1.0
w = next(r for r in arena.rank({"agents": A}) if r["agent"] == "win")
assert (w["fall"], w["unit"]) == (None, "cycles")
assert "1 open position(s) have no price" in arena.table(R)
print("arena: all checks passed")
