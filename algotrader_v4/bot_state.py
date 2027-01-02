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

from loguru import logger

import safe_store

_DEFAULTS = {"auc_fade": True, "attn_on": True, "vrp_winged": True, "pead_h60": True, "vrp_naked": True,
             "opt_ic2510": True, "opt_wcfri": True, "bld_promoted": True,
             "opt_straddle_exp": True, "opt_straddle_cost": True, "opt_straddle_re": True,
             "opt_straddle_late": True, "opt_straddle_comb": True,
             "opt_st30_sell": True, "opt_jade_exp": True, "opt_icwide_exp": True,
             "opt_straddle_1030": True, "opt_straddle_1200": True, "opt_prem10": True,
             "gap_close": True, "gap_half": True,
             "opt_strangle_k2": True, "opt_strangle_k3": True,
             "opt_sensex_1030": True, "opt_sensex_1200": True,
             "split_short": True, "rights_short": True, "ipo_short": True, "ban_short": True, "opt_sensex_move": True,
             "fut_expiry_week": True, "opt_settle_nifty": True, "opt_settle_sensex": True, "panic_buy": True,
             "next50_gold": True}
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
                    "split_short", "rights_short", "ipo_short", "ban_short", "opt_sensex_move",
                    "fut_expiry_week", "opt_settle_nifty", "opt_settle_sensex", "panic_buy", "next50_gold")   # candidates have master flags
_FILE = Path(os.getenv("AGENT_ENABLES_FILE")
             or Path(os.getenv("PERFORMANCE_FILE") or Path(__file__).resolve().parent / "data" / "performance.json")
             .with_name("agent_enables.json"))


damaged: list[str] = []          # switch files that could not be read: main.py then starts HALTED (exits still run)
_extra_saved: dict = {}          # keys of removed agents found in the file: written back unchanged


def _load() -> dict[str, bool]:
    global _extra_saved
    try:
        saved = safe_store.read(_FILE, lambda d: isinstance(d, dict))
        if saved is None:
            return dict(_DEFAULTS)
        _extra_saved = {k: v for k, v in saved.items() if k not in _DEFAULTS}
        return {k: bool(saved.get(k, v)) for k, v in _DEFAULTS.items()}
    except Exception as exc:
        damaged.append(str(exc)[:200])
        return dict(_DEFAULTS)


_agent_enabled: dict[str, bool] = _load()


saved_ok = True          # False after a change that could not be written: it applies now, but a restart forgets it


def _write(f: Path, d: dict) -> None:
    global saved_ok
    try:
        safe_store.write(f, json.dumps(d, indent=1))
        saved_ok = True
    except Exception as exc:
        saved_ok = False
        logger.error("[bot_state] {} not saved: {}", f.name, exc)


def _save() -> None:
    _write(_FILE, {**_extra_saved, **_agent_enabled})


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
        return bool((safe_store.read(_STOP_FILE, lambda d: isinstance(d, dict)) or {}).get("stopped"))
    except Exception as exc:
        damaged.append(str(exc)[:200])
        return False


_operator_stopped: bool = _load_stopped()


def operator_stopped() -> bool:
    return _operator_stopped


def set_operator_stopped(val: bool) -> None:
    global _operator_stopped
    _operator_stopped = bool(val)
    _write(_STOP_FILE, {"stopped": _operator_stopped})
