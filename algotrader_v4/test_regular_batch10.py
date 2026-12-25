"""Tests of the whole-day stock study (synthetic bars only; no real data, no result)."""
import tempfile
from datetime import datetime
from pathlib import Path

import numpy as np

import forward_lab_store as FS
import open_scalp_job as J
from config import settings
from stratlab import regular_batch10 as S
from test_open_scalp import _days


def _z(days, seed, revert=0.0, mid=0.0, bars=375, vol=0.0007, trend=0.0):
    """Random sessions, 2-decimal prices. revert = share of the opening gap given back evenly until 11:45; mid = share of
    the 09:15-12:00 move given back between 12:00 and 15:15; trend = a random daily drift per minute."""
    r = np.random.default_rng(seed)
    D, T, O, H, L, C, V = [], [], [], [], [], [], []
    last = 1000.0
    for d in days:
        o0 = last * (1 + r.choice([0.0, 0.04, -0.04, 0.10, 0.01]) + r.normal(0, 0.002))
        p = o0 * np.exp(np.cumsum(r.normal(trend * r.choice([0, 1, -1]), vol, bars)))
        n = np.arange(1, bars + 1)
        p = p - revert * (o0 - last) * np.minimum(n / 150, 1)
        p = p - mid * (p[min(164, bars - 1)] - o0) * np.clip((n - 165) / 195, 0, 1)
        o = np.concatenate([[o0], p[:-1]])
        D += [d] * bars; T += list(range(555, 555 + bars)); O += list(o); C += list(p)
        H += list(np.maximum(o, p) * 1.0002); L += list(np.minimum(o, p) * 0.9998); V += list(r.integers(100, 900, bars))
        last = p[-1]
        if not 200 < last < 5000:                        # keep prices sane
            last = 1000.0
    f = lambda x: np.round(np.array(x, float), 2)
    return {"date": np.array(D, np.int32), "t": np.array(T, np.int16), "o": f(O), "h": f(H), "l": f(L), "c": f(C),
            "v": np.array(V, float)}


def _ctx(days, mv=0.001):
    return dict(zip(days[1:], days[:-1])), {en: {d: mv for d in days} for en in (S.M("12:00"), S.M("14:15"))}


def _slow(z, days, vid, mv=0.001):
    """The rule of the module header, minute by minute, for one symbol: {day: (side, entry, exit)}."""
    rule, en, xc, stop = S.RULES[vid]
    by = {d: {int(t) - 555: i for i, t in zip(np.flatnonzero(z["date"] == d), z["t"][z["date"] == d])} for d in days}
    out = {}
    for k, d in enumerate(days):
        b = by[d]
        if len(b) < 200 or en not in b or 0 not in b:
            continue
        o = lambda m: float(z["o"][b[m]])
        if en == 0:
            if k == 0 or len(by[days[k - 1]]) < 200:
                continue
            pc = float(z["c"][max(by[days[k - 1]].values())])
            x = o(0) / pc - 1
            lo, hi = {"G38": (.03, .08), "G38DN": (.03, .08), "G815": (.08, .15), "AUC": (.03, .20)}[rule]
            if not lo <= abs(x) <= hi or (rule == "G38DN" and x > 0):
                continue
        else:
            if en - 1 not in b:
                continue
            cl = float(z["c"][b[en - 1]])
            x, need = cl / o(0) - 1, .03
            if rule == "MI":
                x -= mv
            if rule == "MV":
                ix = [i for m, i in b.items() if m < en]
                vw = sum((z["h"][i] + z["l"][i] + z["c"][i]) / 3 * z["v"][i] for i in ix) / sum(z["v"][i] for i in ix)
                x, need = cl / vw - 1, .015
            if abs(x) < need:
                continue
        side = (1 if x > 0 else -1) * (1 if rule == "MG" else -1)
        e, px = o(en), None
        if stop:
            lvl = e * (1 - side * stop)
            for m in range(en, xc):
                if m in b and (float(z["l"][b[m]]) <= lvl + 1e-9 if side > 0 else float(z["h"][b[m]]) >= lvl - 1e-9):
                    px = min(o(m), lvl) if side > 0 else max(o(m), lvl)
                    break
        if px is None:
            later = [m for m in sorted(b) if m >= xc]
            px = o(later[0]) if later else float(z["c"][max(b.values())])
        out[d] = (side, e, px)
    return out


def test_every_rule_equals_a_slow_minute_loop():
    days = _days(130)
    n = {v: 0 for v in S.VARIANTS}
    stopped = 0
    for seed in range(3):
        z = _z(days, seed, vol=0.0012, trend=2e-4)
        keep = np.random.default_rng(seed).random(len(z["t"])) > 0.02        # missing bars
        keep |= z["t"] == 555
        keep &= ~((z["date"] == days[50]) & (z["t"] > 555 + 230))            # a short session
        keep &= z["date"] != days[80]                                        # a missing session
        z = {k: v[keep] for k, v in z.items()}
        got = S.symbol_trades(S.sessions_of(z), *_ctx(days))
        for vid in [*S.VARIANTS, "R_GAP", "R_AUC"]:
            g = {int(d): (int(s), a, b) for d, _k, s, a, b, _l in zip(*got[vid])}
            want = _slow(z, days, vid)
            assert set(g) == set(want), (vid, set(g) ^ set(want))
            for d in g:
                assert g[d][0] == want[d][0] and abs(g[d][1] - want[d][1]) < 1e-9 and abs(g[d][2] - want[d][2]) < 1e-9, (vid, d)
            if vid in n:
                n[vid] += len(g)
        a, b = got["G38_SL2"], got["R_GAP"]
        stopped += int(np.sum(np.abs(a[4] - b[4]) > 1e-9))
    assert min(n.values()) >= 10 and stopped >= 10, (n, stopped)


def test_no_look_ahead():
    """Bars at / after a rule's entry minute never change whether, which way or how strongly it trades."""
    days = _days(60)
    for vid, (_r, en, _x, _s) in S.RULES.items():
        z1, z2 = (_z(days, 3, vol=0.0015) for _ in range(2))
        m = (z2["date"] == days[-1]) & (z2["t"] >= 555 + en)
        op = z2["o"][m][0]
        for k in "ohlc":
            z2[k][m] = np.round(z2[k][m] * 1.07, 2)
        z2["o"][np.flatnonzero(m)[0]] = op
        z2["v"][m] *= 50
        a, b = (S.symbol_trades(S.sessions_of(z), *_ctx(days))[vid] for z in (z1, z2))
        assert all(np.array_equal(a[i], b[i]) for i in range(4)), vid


def test_verdicts():
    mk = lambda i, net, pf, corr=0.1, ok=True: {"id": i, "passes": ok, "final": {"net": net, "pf": pf},
                                                "corr": {"R_GAP": corr, "R_AUC": 0.0, "R_HALF": 0.0}}
    refs = {"R_GAP": {"final_net": 100.0, "final_pf": 1.4}}
    res = [mk("G38_1400", 120, 1.5), mk("G38_1230", 120, 1.3), mk("G38_SL2", 90, 1.5), mk("G38_SL3", 80, 1.6),
           mk("G38_DN", 90, 1.8), mk("G815", 50, 1.5), mk("MIDF_1515", 50, 1.3, 0.75), mk("LHF", 50, 1.3, ok=False),
           mk("MIDI_1515", 50, 1.2), mk("MIDV_1515", 50, 1.6)]
    S._verdict(res, refs, {r["id"]: r["id"] for r in res}, [],
               lambda a, b, s: 0.9 if {a, b} == {"MIDI_1515", "MIDV_1515"} else 0.0)
    assert [r["verdict"] for r in res] == [
        "better gap_close", "passes, gap_close's own trades", "safer gap_close", "passes, gap_close's own trades",
        "passes, gap_close's own trades", "ADD", "passes, same bet", "fails", "passes, same bet", "ADD"]
    assert len(S.CHANGE) == 7 and S.N_STUDY == 18 and S.N_LAB == 350814


def test_whole_study_and_job_gates():
    days = _days(420)
    old = (settings.regular_batch10_study_enabled, settings.trading_mode)
    with tempfile.TemporaryDirectory() as td:
        root = Path(td) / "builder_data"
        st = FS.Store(root / "minute", cap_root=root)
        st.write_sessions("_NIFTY50_min", _z(days, 99))
        for i in range(10):
            st.write_sessions(f"PLANT{i:02d}", _z(days, i, revert=0.7) if i % 2 else _z(days, i, mid=0.8, vol=0.0015))
        evening = datetime(2026, 12, 23, 16, 0)
        run = lambda now: J.run(now, root, study="batch10")
        try:
            settings.regular_batch10_study_enabled = False
            assert "REGULAR_BATCH10_STUDY_ENABLED is off" in run(evening)["skipped"]
            settings.regular_batch10_study_enabled = True
            assert "off" in J.run(evening, root)["skipped"]                      # the other study keeps its own flag
            assert "market hours" in run(datetime(2026, 12, 23, 11, 0))["skipped"]
            res = run(evening)
            assert "report" in res, res
            by = {r["id"]: r for r in res["report"]["results"]}
            assert len(by) == 18 and len(res["lines"]) == 19
            assert by["G815"]["passes"] and by["MIDF_1515"]["passes"]            # the planted reversals are found
            assert by["MIDG_1515"]["verdict"] == by["LHG"]["verdict"] == "fails", res["lines"]
            assert not set(res["report"]["add"]) & set(S.CHANGE)
            assert "already exists" in run(evening)["skipped"]
            settings.trading_mode = "LIVE"
            assert "off" in run(evening)["skipped"]
        finally:
            settings.regular_batch10_study_enabled, settings.trading_mode = old


def test_unplanted_data_does_not_pass():
    days = _days(420)
    with tempfile.TemporaryDirectory() as td:
        st = FS.Store(Path(td) / "minute", cap_root=Path(td))
        st.write_sessions("_NIFTY50_min", _z(days, 99))
        for i in range(8):
            st.write_sessions(f"RAND{i:02d}", _z(days, 50 + i, vol=0.0015))
        cal, n, picks = S.collect(st, log=lambda m: None)
        rep = S.evaluate(cal, picks)
        assert n == 8 and not rep["add"] and not rep["gap_close_changes"], [r["verdict"] for r in rep["results"]]


def test_scheduler_only_with_the_flag():
    import asyncio
    import inspect
    import platform_scheduler as PS
    src = inspect.getsource(PS.PlatformScheduler.start)
    assert src.index("self._batch10_study") > src.index("regular_batch10_study_enabled")
    assert type(settings).model_fields["regular_batch10_study_enabled"].default is False
    ps, calls, old = PS.PlatformScheduler(), [], J.run
    J.run = lambda *a, **k: calls.append(k) or {"skipped": "test"}
    try:
        ps._builder_busy = True
        asyncio.run(ps._batch10_study())
        assert not calls
        ps._builder_busy = False
        asyncio.run(ps._batch10_study())
        assert calls == [{"study": "batch10"}]
    finally:
        J.run = old
