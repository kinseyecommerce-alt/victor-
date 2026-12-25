"""Damaged files, a full disk, strangers on the web address, password guessing, drift counted per bet."""
import json
import os
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("PERFORMANCE_FILE", os.path.join(tempfile.mkdtemp(), "performance.json"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import auth  # noqa: E402
import bot_state  # noqa: E402
import main  # noqa: E402
import paper_book  # noqa: E402
import performance as P  # noqa: E402
import safe_store  # noqa: E402
import trading_state as TS  # noqa: E402
from agents.strategy_agents import ALL_AGENTS  # noqa: E402
from config import settings  # noqa: E402
from ist_clock import now_ist  # noqa: E402
from sebi_compliance import SEBICompliance  # noqa: E402
from test_rebuild import _attn_pos, isolated_book  # noqa: E402

BAD = ["", '{"trades": [{"t": "2026-12-', "[]", '{"trades": null}', '{"trades": [1]}', "\x00\x01"]
FULL = patch("safe_store._replace", side_effect=OSError(28, "No space left on device"))


@pytest.fixture
def app():
    saved = (settings.api_key, settings.view_key, settings.jwt_secret_key, settings.admin_username,
             settings.admin_password, settings.admin_password_hash, dict(bot_state._agent_enabled),
             bot_state.operator_stopped())
    settings.api_key, settings.view_key, settings.jwt_secret_key = "k-full", "k-view", "j" * 40
    settings.admin_username, settings.admin_password, settings.admin_password_hash = "admin", "right-pass", ""
    main._rate_store.clear()
    auth.login_guard.__init__()
    with isolated_book() as d:
        yield TestClient(main.app), d
    (settings.api_key, settings.view_key, settings.jwt_secret_key, settings.admin_username, settings.admin_password,
     settings.admin_password_hash) = saved[:6]
    for n, v in saved[6].items():
        bot_state.set_agent_enabled(n, v)
    bot_state.set_operator_stopped(saved[7])
    auth.login_guard.__init__()
    main._rate_store.clear()


@pytest.mark.parametrize("bad", BAD)
def test_damaged_trade_history_comes_back_and_is_never_thrown_away(tmp_path, bad):
    f = tmp_path / "performance.json"
    with patch.object(P, "FILE", f):
        p = P.Performance()
        p.trades = [{"strategy": "attn_on", "net": 5.0, "t": "2026-12-01"}]
        p._save()
        f.write_text(bad)
        q = P.Performance()
        assert q.trades == p.trades
        q._save()
        assert P.Performance().trades == p.trades
        kept = list(tmp_path.glob("performance.damaged-*.json"))
        assert len(kept) == 1 and kept[0].read_text() == bad
        f.write_text(bad); safe_store.backup_path(f).write_text(bad)
        assert P.Performance().trades == []                       # both gone: starts, empty
        assert list(tmp_path.glob("performance.damaged-*.json"))


def test_damaged_position_book_is_restored_from_its_second_copy():
    for bad in ('{"validated": {"vrp', "[]", '{"kite": {"orders": 5}}', '{"validated": {"attn_on": []}}'):
        with isolated_book():
            a = ALL_AGENTS["attn_on"]
            p = _attn_pos()
            a._positions[p.oid] = p
            paper_book._restore_attempted = True
            assert paper_book.save(force=True)
            a._positions.clear()
            paper_book.path().write_text(bad)
            assert paper_book.restore()["restored"], bad
            assert [x.symbol for x in a.positions()] == ["NHPC"], bad


def test_damaged_trading_state_keeps_the_halt_or_halts():
    with isolated_book():
        TS.set_strategy("attn_on", "HALTED", "x")
        for bad in ("\x00", '{"global": {"state": "banana"}}', '{"global": 3}'):
            TS.path().write_text(bad); TS.reload()
            assert TS.strategy_state("attn_on") == "HALTED" and TS.global_state() == "ACTIVE"
        TS.path().write_text("{"); safe_store.backup_path(TS.path()).write_text("{"); TS.reload()
        assert TS.global_state() == "HALTED"
        TS.reload()
        assert TS.global_state() == "HALTED", "still halted after another restart"
        TS.set_global("ACTIVE"); TS.reload()
        assert TS.global_state() == "ACTIVE"


def test_damaged_switches_are_reported(tmp_path):
    f = tmp_path / "agent_enables.json"
    with patch.object(bot_state, "_FILE", f), patch.object(bot_state, "_STOP_FILE", tmp_path / "s.json"), \
            patch.object(bot_state, "damaged", []):
        assert bot_state._load() == bot_state._DEFAULTS and not bot_state.damaged, "first start: nothing saved yet"
        f.write_text("[1]"); (tmp_path / "s.json").write_text("zz")
        bot_state._load(); bot_state._load_stopped()
        assert len(bot_state.damaged) == 2


def test_kill_switch_survives_a_damaged_file_and_a_reset_is_final(tmp_path):
    with patch.dict(os.environ, {"KILL_SWITCH_FILE": str(tmp_path / "kill.json")}), \
            patch.object(settings, "kill_switch_reset_secret", ""):
        s = SEBICompliance()
        assert s.trigger_kill_switch("x") is True
        (tmp_path / "kill.json").write_text("{bad")
        assert SEBICompliance().load_persisted_kill()
        s.reset_kill_switch()
        assert not SEBICompliance().load_persisted_kill(), "the second copy must not bring a reset switch back"


def test_full_disk_is_said_and_leaves_no_litter(app):
    c, d = app
    h = {"X-API-Key": "k-full"}
    body = {"scope": "global", "state": "HALTED", "reason": "x"}
    with patch.dict(os.environ, {"KILL_SWITCH_FILE": str(d / "kill.json")}), FULL:
        r = c.post("/v2/trading-state", json=body, headers=h)
        assert r.status_code == 507 and "NOT be saved" in r.json()["detail"] and TS.global_state() == "HALTED"
        assert c.post("/v2/strategies/attn_on/enable", json={"enabled": False}, headers=h).status_code == 507
        assert not bot_state.is_agent_enabled("attn_on")
        with patch("sebi_compliance.sebi_compliance.trigger_kill_switch", return_value=False):
            assert c.post("/sebi/kill-switch", headers=h).status_code == 507
        assert c.post("/bot/stop", headers=h).status_code == 507 and bot_state.operator_stopped()
    assert c.post("/v2/trading-state", json=body, headers=h).status_code == 200
    with patch("os.replace", side_effect=OSError(28, "full")):
        with pytest.raises(OSError):
            safe_store.write(d / "x.json", "{}")
    assert not list(d.glob(".x.*"))


def test_only_a_few_pages_are_open_to_strangers(app):
    c, _ = app
    is_open = {"/", "/login", "/dashboard", "/health", "/health/strict", "/v2/health", "/openapi.json",
               "/auth/kite/callback", "/auth/login"}
    n = 0
    for path, ops in main.app.openapi()["paths"].items():
        for m in ops:
            if path in is_open:
                continue
            n += 1
            for p in (path, "/api" + path):
                p = p.replace("{", "").replace("}", "")
                assert c.request(m.upper(), p).status_code == 401, (m, p)
                assert c.request(m.upper(), p, headers={"X-API-Key": "nope"}).status_code == 401, (m, p)
                if m != "get":
                    assert c.request(m.upper(), p, headers={"X-API-Key": "k-view"}).status_code == 401, (m, p)
    assert n > 60
    for p in ("/validated", "/performance/trades", "/bot/status", "/v2/overview"):
        assert c.get(p, headers={"X-API-Key": "k-view"}).status_code == 200, p
    pub = c.get("/health").json()
    assert "agents" not in pub and "agent_enabled" not in pub and pub["agents_on"] >= 0 and pub["open_positions"] == 0
    assert "agents" in c.get("/health", headers={"X-API-Key": "k-view"}).json()
    settings.view_key = ""
    assert c.get("/validated", headers={"X-API-Key": ""}).status_code == 401, "an unset view key opens nothing"


def test_a_stranger_cannot_use_up_the_owners_limit(app):
    c, _ = app
    for _i in range(50):
        assert c.post("/v2/trading-state", json={}).status_code == 401
        assert c.post("/orders/squareoff").status_code == 401
    h = {"X-API-Key": "k-full"}
    assert c.post("/v2/trading-state", json={"scope": "global", "state": "HALTED"}, headers=h).status_code == 200
    assert c.post("/orders/squareoff", headers=h).status_code == 200
    got = [c.post("/orders/squareoff", headers=h).status_code for _i in range(10)]
    assert 429 in got, "the limit still holds for a signed-in caller"


def test_password_guessing_is_stopped_but_the_owner_gets_in(app):
    c, _ = app

    def login(pw, ip):
        return c.post("/auth/login", data={"username": "admin", "password": pw}, headers={"X-Real-IP": ip}).status_code
    assert login("right-pass", "1.1.1.1") == 200
    got = [login("bad", "9.9.9.9") for _i in range(30)]
    assert got[:8] == [401] * 8 and set(got[8:]) == {429}
    assert login("right-pass", "9.9.9.9") == 429 and login("right-pass", "1.1.1.1") == 200
    for i in range(300):
        login("bad", f"10.0.{i // 250}.{i % 250}")
    assert login("bad", "8.8.8.8") == 429, "many callers together"
    assert login("right-pass", "1.1.1.1") == 200, "strangers cannot lock the owner out"
    later = time.monotonic() + 901
    with patch("auth.time.monotonic", return_value=later):
        assert login("right-pass", "9.9.9.9") == 200


def test_wrong_username_takes_as_long_as_a_wrong_password():
    saved = (settings.admin_username, settings.admin_password_hash)
    try:
        settings.admin_username, settings.admin_password_hash = "admin", auth.hash_password("from-hash")
        assert auth.authenticate("admin", "from-hash") and not auth.authenticate("nobody", "from-hash")
        with patch("auth.verify_password", return_value=True) as v:
            assert not auth.authenticate("nobody", "x") and v.call_count == 1

        def t(u):
            t0 = time.perf_counter(); auth.authenticate(u, "bad"); return time.perf_counter() - t0
        a, b = min(t("admin") for _i in range(3)), min(t("nobody") for _i in range(3))
        assert 0.5 < a / b < 2.0, (a, b)
    finally:
        settings.admin_username, settings.admin_password_hash = saved


def test_drift_counts_a_weekly_option_structure_once():
    import drift_monitor as DM
    a = ALL_AGENTS["vrp_winged"]
    day = now_ist().date().isoformat()
    rows = [{"t": f"{day}T15:31:0{leg}", "group": f"g{g}", "oid": f"{g}{leg}", "net": net}
            for g in range(5) for leg, net in enumerate((-900.0, 500.0, 500.0, 0.0))]
    with patch.object(a, "ledger_rows", return_value=rows), patch.object(a, "drawdown", return_value=900.0):
        d = DM.strategy_drift("vrp_winged", a)
    assert d["trades"] == 5 and d["frequency"]["live_per_session"] <= 5
    assert d["expectancy"]["last20_mean"] == 100.0 and d["drawdown"]["live"] == 0.0
    with patch("risk_budget.lab_stats", return_value={}):
        d = DM.strategy_drift("attn_on")
    assert d["status"] == "no_reference" and not d["warnings"]


def test_low_disk_space_fails_the_health_check():
    import alerts
    import shutil
    with patch("shutil.disk_usage", return_value=shutil._ntuple_diskusage(1, 1, 10)):
        assert "storage" in alerts.health_summary()["failing"]
