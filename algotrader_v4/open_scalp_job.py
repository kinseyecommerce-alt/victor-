"""
open_scalp_job.py - runs a one-off study of STUDIES (the opening-minutes scalping study stratlab/open_scalp.py, the
whole-day study stratlab/regular_batch10.py) ONCE on the server, in its own process, after market hours. PAPER research only: it reads the builder's minute store and writes one small JSON; no order,
no Kite call. Each study has its own flag (default false); an existing result of the same VERSION makes it a no-op.
"""
from __future__ import annotations

import importlib
import json
import os
import subprocess
import sys
from pathlib import Path

from config import settings

HERE = Path(__file__).resolve().parent
TIME_LIMIT_S = 3600
MEM_MB = 3072
# name (log prefix) -> (settings flag, module)
STUDIES = {"open_scalp": ("open_scalp_study_enabled", "stratlab.open_scalp"),
           "batch10": ("regular_batch10_study_enabled", "stratlab.regular_batch10")}


def enabled(study: str = "open_scalp") -> bool:
    return bool(getattr(settings, STUDIES[study][0], False)) and settings.trading_mode == "PAPER"


def run(now=None, data_root=None, study: str = "open_scalp") -> dict:
    """{"skipped": why} | {"error": text} | {"report": ..., "lines": [...]}"""
    flag, module = STUDIES[study]
    if not enabled(study):
        return {"skipped": f"{flag.upper()} is off or not PAPER"}
    import builder_data
    import ist_clock
    OS = importlib.import_module(module)
    now = now or ist_clock.now_ist().replace(tzinfo=None)
    if builder_data.in_market_hours(now):
        return {"skipped": "market hours (09:00-15:45 IST on a trading day)"}
    root = Path(data_root) if data_root is not None else builder_data.default_root()
    out = root.parent / "research" / (OS.VERSION.replace("/", "_") + ".json")
    if out.exists():
        return {"skipped": f"result of {OS.VERSION} already exists"}
    store = root / "minute"
    if not (store / "bars").exists():
        return {"skipped": "no minute store"}

    def limit():
        import resource
        os.nice(10)
        resource.setrlimit(resource.RLIMIT_AS, (MEM_MB << 20, MEM_MB << 20))
    env = dict(os.environ, OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1", MALLOC_ARENA_MAX="2")
    try:
        p = subprocess.run([sys.executable, "-W", "ignore", "-m", module, "--store", str(store), "--out",
                            str(out)], cwd=str(HERE), env=env, capture_output=True, text=True, timeout=TIME_LIMIT_S,
                           preexec_fn=limit)
    except subprocess.TimeoutExpired:
        return {"error": f"time limit {TIME_LIMIT_S} s"}
    if p.returncode != 0 or not out.exists():
        return {"error": f"exit {p.returncode}: {(p.stderr or '')[-1200:]}"}
    rep = json.loads(out.read_text())
    return {"report": rep, "lines": OS.lines(rep)}
