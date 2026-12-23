"""Tests of the opening-minutes scalping study (synthetic bars only; no real data, no result)."""
import tempfile
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np

import forward_lab_store as FS
import open_scalp_job as J
from config import settings
from stratlab import open_scalp as S


def _days(n, start=date(2024, 1, 1)):
    out = []
    while len(out) < n:
        if start.weekday() < 5:
            out.append(start.year * 10000 + start.month * 100 + start.day)
        start += timedelta(1)
    return out


def _z(days, seed, revert=0.0, bars=210):
    """Random sessions with 2-decimal prices; revert = the share of the gap given back over the first 3 minutes."""
    r = np.random.default_rng(seed)
    D, T, O, H, L, C, V = [], [], [], [], [], [], []
    last = 1000.0
    for d in days:
        g = r.choice([0.0, 0.03, -0.03, 0.015]) + r.normal(0, 0.002)
        o0 = last * (1 + g)
        p = o0 * np.exp(np.cumsum(r.normal(0, 0.0008, bars)))
        p -= revert * (o0 - last) * np.minimum(np.arange(1, bars + 1) / 3, 1)
        o = np.concatenate([[o0], p[:-1]])
        D += [d] * bars; T += list(range(555, 555 + bars)); O += list(o); C += list(p)
        H += list(np.maximum(o, p) * 1.0002); L += list(np.minimum(o, p) * 0.9998); V += list(r.integers(100, 900, bars))
        last = p[-1]
    f = lambda x: np.round(np.array(x, float), 2)
    return {"date": np.array(D, np.int32), "t": np.array(T, np.int16), "o": f(O), "h": f(H), "l": f(L), "c": f(C),
            "v": np.array(V, float)}


def _ctx(days):
    return dict(zip(days[1:], days[:-1])), {d: 0.001 for d in days}


def test_hand_checked_trades():
    days = _days(3)
    z = _z(days, 1)
    a = z["date"] == days[1]
    last = z["c"][z["date"] == days[0]][-1]
    z["o"][np.flatnonzero(a)[0]] = round(last * 1.04, 2)              # a 4 % gap up on the second day
    out = S.symbol_trades(S.sessions_of(z), *_ctx(days))
    o = z["o"][a]
    for vid, m in (("AF2_M1", 1), ("AF2_M3", 3), ("AF3_M10", 10), ("AF3_M15", 15), (S.REF, 5)):
        i = list(out[vid][0]).index(days[1])
        assert (out[vid][2][i], out[vid][3][i], out[vid][4][i]) == (-1, o[0], o[m]), vid
    t = S.book("X", days[1], -1, 1000.0, 990.0, 0.0005)
    q = int(500000 // 999.5)
    assert abs(t["gross"] - (999.5 - 990.495) * q) < 1e-6 and t["net"] < t["gross"]


def test_no_look_ahead():
    """Bars at / after a rule's entry minute never change whether, which way or how strongly it trades."""
    days = _days(60)
    for vid, (_r, en, _h) in S.RULES.items():
        z1, z2 = _z(days, 3), _z(days, 3)
        # change everything on the LAST day after the entry open
        m = (z2["date"] == days[-1]) & (z2["t"] >= 555 + en)
        op = z2["o"][m][0]
        for k in "ohlc":
            z2[k][m] = np.round(z2[k][m] * 1.07, 2)
        z2["o"][np.flatnonzero(m)[0]] = op
        z2["v"][m] *= 50
        a, b = (S.symbol_trades(S.sessions_of(z), *_ctx(days))[vid] for z in (z1, z2))
        assert list(a[0]) == list(b[0]) and np.array_equal(a[1], b[1]) and np.array_equal(a[2], b[2]), vid
        assert np.array_equal(a[3], b[3]), vid


def test_a_missing_previous_session_is_no_trade():
    days = _days(40)
    z = _z(days, 4)
    keep = z["date"] != days[20]
    out = S.symbol_trades(S.sessions_of({k: v[keep] for k, v in z.items()}), *_ctx(days))
    assert all(days[21] not in set(a[0].tolist()) for a in out.values())


def test_pick_and_half_target():
    rows = [(1, k, s, 1, 1.0, 1.0, 1.0) for k, s in zip((3, 3, 2, 9) * 4, "BACDEFGHIJKLMNOP")]
    p = S.pick(rows + [(2, 1, "Z", 1, 1.0, 1.0, 1.0)])
    assert len(p) == 11 and [r[2] for r in p[:5]] == ["D", "H", "L", "P", "A"] and p[-1][0] == 2
    days = _days(200)
    out = S.symbol_trades(S.sessions_of(_z(days, 5, revert=0.9)), *_ctx(days))["AF2_HALF"]
    assert len(out[0]) > 20 and np.mean(out[2] * (out[4] / out[3] - 1)) > 0.01


def test_whole_study_and_job_gates(monkeypatch=None):
    days = _days(420)
    old = (settings.open_scalp_study_enabled, settings.trading_mode)
    with tempfile.TemporaryDirectory() as td:
        root = Path(td) / "builder_data"
        st = FS.Store(root / "minute", cap_root=root)
        st.write_sessions("_NIFTY50_min", _z(days, 99))
        for i in range(12):
            st.write_sessions(f"PLANT{i:02d}", _z(days, i, revert=0.6))
        evening = datetime(2026, 12, 23, 16, 0)
        try:
            settings.open_scalp_study_enabled = False
            assert "off" in J.run(evening, root)["skipped"]
            settings.open_scalp_study_enabled = True
            assert "market hours" in J.run(datetime(2026, 12, 23, 11, 0), root)["skipped"]
            res = J.run(evening, root)
            assert "report" in res, res
            by = {r["id"]: r for r in res["report"]["results"]}
            assert len(by) == S.N_STUDY == 18 and len(res["lines"]) == 19
            assert by["AF2_M3"]["screen"] and by["AF2_M3"]["passes"]            # the planted reversal is found
            assert not by["CONT1_M15"]["passes"] and not by["SPK1G_M15"]["passes"]   # going with the move is not
            assert "already exists" in J.run(evening, root)["skipped"]
            settings.trading_mode = "LIVE"
            assert "off" in J.run(evening, root)["skipped"]
        finally:
            settings.open_scalp_study_enabled, settings.trading_mode = old


def test_unplanted_data_does_not_pass():
    """No planted edge: costs and slippage make every variant with trades lose."""
    days = _days(420)
    with tempfile.TemporaryDirectory() as td:
        st = FS.Store(Path(td) / "minute", cap_root=Path(td))
        st.write_sessions("_NIFTY50_min", _z(days, 99))
        for i in range(8):
            st.write_sessions(f"RAND{i:02d}", _z(days, 50 + i))
        cal, n, picks = S.collect(st, log=lambda m: None)
        rep = S.evaluate(cal, picks)
        assert n == 8 and not rep["add"] and not any(r["passes"] for r in rep["results"])
        assert all(r["net"] < 0 for r in rep["results"] if r["trades"] > 300)
        assert any(r["trades"] > 300 for r in rep["results"])


def test_scheduler_waits_for_the_builder():
    import asyncio
    import platform_scheduler as PS
    ps, calls, old = PS.PlatformScheduler(), [], J.run
    J.run = lambda *a, **k: calls.append(1) or {"skipped": "test"}
    try:
        ps._builder_busy = True
        asyncio.run(ps._open_scalp_study())
        assert not calls
        ps._builder_busy = False
        asyncio.run(ps._open_scalp_study())
        assert calls == [1]
    finally:
        J.run = old


def test_scheduler_only_with_the_flag():
    import inspect
    import platform_scheduler as PS
    src = inspect.getsource(PS.PlatformScheduler.start)
    i = src.index("open_scalp_study_enabled")
    assert src.index("self._open_scalp_study") > i and settings.open_scalp_study_enabled is False
