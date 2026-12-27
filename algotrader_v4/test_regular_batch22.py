"""Tests of stratlab/regular_batch22.py on made-up prices (no market data)."""
from datetime import date, timedelta

import numpy as np

from stratlab import regular_batch16 as B16
from stratlab import regular_batch22 as R
from stratlab import regular_momrot_pit as P

T = 340
DAYS = [(date(2015, 1, 1) + timedelta(days=i)).isoformat() for i in range(T)]
IDX = {d: j for j, d in enumerate(DAYS)}
N = 420


def _world():
    """420 flat companies; traded value falls with the company number, so numbers 200-399 are the small list."""
    o = np.full((N, T), 100.0)
    return o, o.copy(), np.repeat((1e9 - np.arange(N) * 1e5)[:, None], T, axis=1)


def _rows(o, c, v, name=lambda k, j: f"S{k:03d}"):
    return lambda d: [(name(k, IDX[d]), f"INE{k:03d}", float(o[k, IDX[d]]), float(c[k, IDX[d]]), 0.0, float(v[k, IDX[d]]))
                      for k in range(N) if o[k, IDX[d]] > 0]


def _tables(o, c, v, **kw):
    rows = _rows(o, c, v, **kw)
    names, O, C, V = P.panel(DAYS, rows)
    return rows, names, O, C, V, R.raw_opens(DAYS, rows)


def test_three_rules_and_the_trial_count():
    assert R.VARIANTS == ("SG_3_8", "SG_3_8_DN", "SG_8_15_DN") and R.N_STUDY == 3 and R.N_LAB + R.N_STUDY == 351016


def test_raw_opens_are_the_printed_prices_in_the_panels_order():
    o, c, v = _world()
    o[5, 100:], c[5, 100:] = 50.0, 50.0                              # company 5: a 1:2 split at session 100
    o[7, 200], c[7, 200] = 0.0, 0.0                                  # company 7: no trade that session
    rows, names, O, _C, _V, raw = _tables(o, c, v, name=lambda k, j: f"NEW{k:03d}" if k == 9 and j >= 150 else f"S{k:03d}")
    assert raw.shape == O.shape == (N, T) and names[9] == "NEW009"   # the rename is one company, as in the panel
    assert raw[5, 99] == 100.0 and raw[5, 100] == 50.0 and O[5, 100] == 100.0   # printed 50, split-adjusted 100
    assert np.isnan(raw[7, 200]) and np.isnan(O[7, 200])
    assert np.array_equal(raw, R.panel_unadjusted(DAYS, rows), equal_nan=True)
    assert np.array_equal(np.isfinite(raw), np.isfinite(O)) and P.BAND == 0.20


def test_the_floor_is_judged_on_the_printed_price():
    o, c, v = _world()
    o[250, 100:], c[250, 100:] = 40.0, 40.0                          # small company 250: 2:5 split, printed 40, adjusted 100
    o[250, 310], c[250, 310] = 38.0, 39.0                            # gap down 5 % at a printed Rs 38: below the floor
    o[260, :], c[260, :] = 60.0, 59.4                                # small company 260: printed 60, -1 % every session
    o[260, 310], c[260, 310] = 56.5, 59.4                            # gap down 4.9 % at a printed Rs 56.5: allowed
    rows, names, O, C, V, raw = _tables(o, c, v)
    got = R.run(DAYS, names, O, C, V, raw)
    assert [(t["symbol"], t["j0"], t["side"]) for t in got["SG_3_8"]] == [("S260", 310, 1)]
    assert [t["symbol"] for t in got["SG_3_8_DN"]] == ["S260"] and not got["SG_8_15_DN"] and got["SG_3_8"][0]["net"] > 0
    assert set(got) == set(R.VARIANTS) and B16.RAWPX is None         # the patched floor is put back

    as_run = R.floor_as_run(DAYS, rows)                              # batch 16's number: neither company's price
    assert as_run[250, 310] > 50 > raw[250, 310] and as_run[260, 310] < 50 < raw[260, 310]
    keep, B16.RAWPX = B16.RAWPX, as_run
    try:
        old = B16.run(DAYS, names, O, C, V, [], np.ones(T))
    finally:
        B16.RAWPX = keep
    assert [t["symbol"] for t in old["SG_3_8"]] == ["S250"]           # what batch 16 traded instead
    n = R.signal_counts(DAYS, O, C, V, raw, as_run)
    assert n["2015"] == [2, 1, 1, 0]


def test_without_splits_it_is_batch_16s_own_rule():
    rng = np.random.default_rng(7)
    o, c, v = _world()
    c[:] = 100.0 * np.exp(np.cumsum(rng.normal(0, 0.01, (N, T)), axis=1))
    o[:, 1:] = c[:, :-1] * (1 + rng.choice([0.0, 0.04, -0.05, 0.1, -0.12], (N, T - 1), p=[.9, .03, .03, .02, .02]))
    o[:, 0] = 100.0
    _rows_, names, O, C, V, raw = _tables(o, c, v)
    assert np.array_equal(raw, O, equal_nan=True)                    # no gap leaves the 20 % band: nothing was adjusted
    a = R.run(DAYS, names, O, C, V, raw)
    b = B16.run(DAYS, names, O, C, V, [], np.ones(T))                # RAWPX None: the floor on the same opens
    assert all(a[k] == b[k] for k in R.VARIANTS) and len(a["SG_3_8"]) > 100 and len(a["SG_8_15_DN"]) > 20
