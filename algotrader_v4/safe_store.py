"""
safe_store.py — small JSON state files that survive a damaged or half-written file.

write()  atomic (temporary file, flush to disk, replace) and keeps an identical second copy `<name>.bak`. Raises on
         failure (disk full ...): the caller decides what to tell the operator. No temporary file is left behind.
read()   the file when it is readable and `valid`, else the second copy. A damaged file is never thrown away: a copy
         stays next to it as `<stem>.damaged-<time><suffix>`.
"""
from __future__ import annotations

import json
import os
import shutil
import tempfile
from pathlib import Path
from typing import Callable, Optional

from loguru import logger

from ist_clock import now_ist


class Damaged(RuntimeError):
    """The file exists but neither it nor its second copy can be used."""


def backup_path(p: Path) -> Path:
    return p.with_name(p.name + ".bak")


def _replace(p: Path, text: str) -> None:
    fd, tmp = tempfile.mkstemp(dir=p.parent, prefix=f".{p.stem}.")
    try:
        with os.fdopen(fd, "w") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, p)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def write(p: Path, text: str) -> None:
    p = Path(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    _replace(p, text)
    try:
        _replace(backup_path(p), text)
    except Exception as exc:                      # the file itself is saved; only the second copy is missing
        logger.error("[store] second copy of {} not written: {}", p.name, exc)


def remove(p: Path) -> None:
    """Delete the file and its second copy (the copy first: a leftover copy must not bring the file back)."""
    backup_path(Path(p)).unlink(missing_ok=True)
    Path(p).unlink(missing_ok=True)


def _parse(p: Path, valid: Callable[[object], bool]):
    d = json.loads(p.read_text())
    if not valid(d):
        raise ValueError("unexpected contents")
    return d


def read(p: Path, valid: Callable[[object], bool]) -> Optional[object]:
    """The parsed contents; None when nothing was ever saved; raises Damaged when there is a file but no good copy."""
    p = Path(p)
    bak = backup_path(p)
    if not p.exists() and not bak.exists():
        return None
    try:
        return _parse(p, valid)
    except Exception as exc:
        why = "missing" if isinstance(exc, FileNotFoundError) else str(exc)[:160]
    if p.exists():
        keep = p.with_name(f"{p.stem}.damaged-{now_ist():%Y%m%d-%H%M%S}{p.suffix}")
        try:
            shutil.copy2(p, keep)
        except Exception as exc:
            logger.error("[store] could not keep a copy of the damaged {}: {}", p.name, exc)
    try:
        d = _parse(bak, valid)
    except Exception as exc:
        raise Damaged(f"{p.name} is damaged ({why}) and its second copy is not usable ({str(exc)[:120]})") from exc
    logger.error("[store] {} was damaged ({}): restored from its second copy", p.name, why)
    return d
