"""
bot_state.py — shared mutable runtime state (no circular imports).
Imported by main.py, the scheduler and the agents.

Agent enables are persisted (AGENT_ENABLES_FILE, default next to the performance ledger) so a
strategy switched off from the dashboard stays off across restarts and redeploys.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

_DEFAULTS = {"auc_fade": True, "attn_on": True, "vrp_winged": True, "pead_h60": True, "vrp_naked": True,
             "opt_ic2510": True, "opt_wcfri": True, "bld_promoted": True,
             "opt_straddle_exp": True, "opt_straddle_cost": True, "opt_straddle_re": True,
             "opt_straddle_late": True, "opt_straddle_comb": True,
             "opt_st30_sell": True, "opt_jade_exp": True, "opt_icwide_exp": True,
             "opt_straddle_1030": True, "opt_straddle_1200": True, "opt_prem10": True,
             "gap_close": True, "gap_half": True,
             "opt_strangle_k2": True, "opt_strangle_k3": True,
             "opt_sensex_1030": True, "opt_sensex_1200": True,
             "split_short": True}
# removed in the core rebuild; their keys in an existing agent_enables.json are kept on disk untouched but ignored
LEGACY_AGENTS = ("intraday", "scalping", "swing", "fno")
# lab-protocol agents (pre-registered DISCOVERY H1/H2 screen + one FINAL look), driven by platform_scheduler jobs
VALIDATED_AGENTS = ("auc_fade", "attn_on", "vrp_winged", "pead_h60", "vrp_naked", "opt_ic2510", "opt_wcfri",
                    "bld_promoted", "opt_straddle_exp", "opt_straddle_cost", "opt_straddle_re",
                    "opt_straddle_late", "opt_straddle_comb", "opt_st30_sell",
                    "opt_jade_exp", "opt_icwide_exp", "opt_straddle_1030", "opt_straddle_1200",
                    "opt_prem10", "gap_close", "gap_half",
                    "opt_strangle_k2", "opt_strangle_k3",
                    "opt_sensex_1030", "opt_sensex_1200",
                    "split_short")   # candidates have master flags
_FILE = Path(os.getenv("AGENT_ENABLES_FILE")
             or Path(os.getenv("PERFORMANCE_FILE") or Path(__file__).resolve().parent / "data" / "performance.json")
             .with_name("agent_enables.json"))


_extra_saved: dict = {}          # keys of removed agents found in the file: written back unchanged


def _load() -> dict[str, bool]:
    global _extra_saved
    try:
        saved = json.loads(_FILE.read_text())
        if not isinstance(saved, dict):
            return dict(_DEFAULTS)
        _extra_saved = {k: v for k, v in saved.items() if k not in _DEFAULTS}
        return {k: bool(saved.get(k, v)) for k, v in _DEFAULTS.items()}
    except Exception:
        return dict(_DEFAULTS)


_agent_enabled: dict[str, bool] = _load()


def _save() -> None:
    try:
        _FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = _FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps({**_extra_saved, **_agent_enabled}, indent=1))
        os.replace(tmp, _FILE)
    except Exception:
        pass                                   # in-memory state still applies for this process


def is_agent_enabled(name: str) -> bool:
    return _agent_enabled.get(name, True)


def set_agent_enabled(name: str, val: bool) -> None:
    if name in _agent_enabled:
        _agent_enabled[name] = bool(val)
        _save()


# An operator Stop (/bot/stop) of the whole bot, persisted until the next /bot/start. The validated agents are set
# running by platform_scheduler (08:55 preflight, restart catch-up), which honours it.
_STOP_FILE = Path(os.getenv("BOT_STOP_FILE") or _FILE.with_name("bot_stopped.json"))


def _load_stopped() -> bool:
    try:
        return bool(json.loads(_STOP_FILE.read_text()).get("stopped"))
    except Exception:
        return False


_operator_stopped: bool = _load_stopped()


def operator_stopped() -> bool:
    return _operator_stopped


def set_operator_stopped(val: bool) -> None:
    global _operator_stopped
    _operator_stopped = bool(val)
    try:
        _STOP_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = _STOP_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps({"stopped": _operator_stopped}))
        os.replace(tmp, _STOP_FILE)
    except Exception:
        pass
