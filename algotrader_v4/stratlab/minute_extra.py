"""
stratlab/minute_extra.py — extra per-session minute fields for the builder (builder/v15: opening range, VWAP, an 11:00
checkpoint). Kept OUT of datagen_features (whose code the pre-registered datagen_v1 study pins by sha256) and out of
datagen_features.MIN_FIELDS, so the lab's caches, the datagen tests and every bundle frozen before v15 keep their exact
layout; the builder carries these as optional fields.

  o1100            open of the bar starting 11:00 (within 10 minutes, else missing)
  c1059            close of the last bar starting at or before 10:59
  h0929 / l0929    high / low of 09:15-09:29     (needs the session's 09:15 bar)
  h0944 / l0944    high / low of 09:15-09:44     (needs the session's 09:15 bar)
  vw0944           volume-weighted typical price (h+l+c)/3 of 09:15-09:44 (needs the 09:15 bar and volume > 0)
"""
from __future__ import annotations

import numpy as np

from . import datagen_features as F

X_OPEN_FIELDS = {"o1100": 660}
X_CLOSE_FIELDS = {"c1059": 659}
RANGE_FIELDS = {"h0929": (555, 569, "h"), "l0929": (555, 569, "l"), "h0944": (555, 584, "h"), "l0944": (555, 584, "l")}
VWAP_FIELDS = {"vw0944": (555, 584)}
EXTRA_MIN_FIELDS = tuple(X_OPEN_FIELDS) + tuple(X_CLOSE_FIELDS) + tuple(RANGE_FIELDS) + tuple(VWAP_FIELDS)


def extra_summary(sd) -> dict:
    """Per session of one minute SymbolData: the EXTRA_MIN_FIELDS (NaN where missing)."""
    n = sd.n_sessions
    out = {k: np.full(n, np.nan) for k in EXTRA_MIN_FIELDS}
    for k in range(n):
        a, b = int(sd.starts[k]), int(sd.ends[k])
        tt = sd.t[a:b]
        for f, m in X_OPEN_FIELDS.items():
            j = int(np.searchsorted(tt, m))
            if j < len(tt) and tt[j] < m + 10:
                out[f][k] = float(sd.o[a + j])
        for f, m in X_CLOSE_FIELDS.items():
            j = int(np.searchsorted(tt, m, side="right")) - 1
            if j >= 0:
                out[f][k] = float(sd.c[a + j])
        for f, (lo, hi, which) in RANGE_FIELDS.items():
            j0, j1 = int(np.searchsorted(tt, lo)), int(np.searchsorted(tt, hi, side="right"))
            if j1 > j0 and tt[j0] == lo:
                seg = (sd.h if which == "h" else sd.l)[a + j0:a + j1].astype(float)
                out[f][k] = float(np.nanmax(seg) if which == "h" else np.nanmin(seg))
        for f, (lo, hi) in VWAP_FIELDS.items():
            j0, j1 = int(np.searchsorted(tt, lo)), int(np.searchsorted(tt, hi, side="right"))
            if j1 > j0 and tt[j0] == lo:
                sl = slice(a + j0, a + j1)
                tp = (sd.h[sl].astype(float) + sd.l[sl].astype(float) + sd.c[sl].astype(float)) / 3.0
                vv = sd.v[sl].astype(float)
                if np.nansum(vv) > 0:
                    out[f][k] = float(np.nansum(tp * vv) / np.nansum(vv))
    return out


def session_summary(sd) -> dict:
    """datagen_features.session_summary (unchanged) + the EXTRA_MIN_FIELDS."""
    out = F.session_summary(sd)
    out.update(extra_summary(sd))
    return out
