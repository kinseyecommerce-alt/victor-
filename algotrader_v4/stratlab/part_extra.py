"""
stratlab/part_extra.py — extra participant-wise open-interest fields for the builder (builder/v31, grammar bg28).
Kept OUT of datagen_features (whose code the pre-registered datagen_v1 study pins by sha256): its build_participant
reads only the FII and Client index-futures long / short; this module reads the SAME files the same way (the old era
<OLD_VIEW>/participant_oi.csv.gz up to OLD_END, the new era <NSE_NEW>/participant_oi.csv.gz after it; the module
paths are read at call time, so a data source that points datagen_features at its own files is followed) and returns
the further columns per session:

  <who>_<col>   who in fii / pro (client types FII / Pro), col in PART_COLS:
                fut_idx_long, fut_idx_short, fut_stk_long, fut_stk_short,
                opt_idx_call_long, opt_idx_put_long, opt_idx_call_short, opt_idx_put_short
                (contracts at the session's close, NSE's participant-wise OI file; dated D = usable from D's evening)

NaN where a session has no row, a file is missing or unreadable, or a column is absent (= no signal).
"""
from __future__ import annotations

import os

import numpy as np

from . import datagen_features as F

PART_WHO = ("FII", "Pro")
PART_COLS = ("fut_idx_long", "fut_idx_short", "fut_stk_long", "fut_stk_short",
             "opt_idx_call_long", "opt_idx_put_long", "opt_idx_call_short", "opt_idx_put_short")
PART_X_KEYS = tuple(f"{w.lower()}_{c}" for w in PART_WHO for c in PART_COLS)


def files() -> list:
    """[(path, first day, last day)] in build_participant's order (old era, then new era)."""
    return [(os.path.join(F.OLD_VIEW, "participant_oi.csv.gz"), 0, F.OLD_END),
            (os.path.join(F.NSE_NEW, "participant_oi.csv.gz"), F.OLD_END + 1, 99999999)]


def empty(T: int) -> dict:
    return {k: np.full(T, np.nan) for k in PART_X_KEYS}


def build_participant_extra(panel) -> dict:
    """{key: [T]} for every PART_X_KEYS on the panel's calendar (see the module docstring)."""
    import pandas as pd
    out = empty(len(panel.cal))
    tix = getattr(panel, "tix", None) or {int(d): i for i, d in enumerate(np.asarray(panel.cal, np.int64))}
    parts = []
    for path, lo, hi in files():
        try:
            df = pd.read_csv(path)
        except Exception:  # noqa: BLE001 - a missing / unreadable era: its sessions have no participant signal
            continue
        if "date" not in df.columns or "client_type" not in df.columns:
            continue
        df["day"] = df["date"].astype(str).str.replace("-", "").str.slice(0, 8)
        df["day"] = pd.to_numeric(df["day"], errors="coerce")
        df = df[df["day"].notna()]
        df["day"] = df["day"].astype(np.int64)
        df = df[(df["day"] >= lo) & (df["day"] <= hi)]
        parts.append(df)
    if not parts:
        return out
    df = pd.concat(parts)
    for who in PART_WHO:
        sub = df[df["client_type"].astype(str).str.strip().str.upper() == who.upper()].drop_duplicates("day", keep="last")
        for col in PART_COLS:
            if col not in sub.columns:
                continue                       # an older file without the column: NaN = no signal
            a = out[f"{who.lower()}_{col}"]
            for d, v in zip(sub["day"], pd.to_numeric(sub[col], errors="coerce")):
                t = tix.get(int(d))
                if t is not None:
                    a[t] = v
    return out
