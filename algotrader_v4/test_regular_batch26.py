"""Tests of stratlab/regular_batch26.py on made-up prices, bars and announcements (no market data)."""
import csv
import datetime as dt
import gzip
import io
import json
import math
import zipfile

import numpy as np

import costs
from stratlab import regular_batch14 as B14
from stratlab import regular_batch24 as B24
from stratlab import regular_batch25 as B25
from stratlab import regular_batch26 as R
from stratlab import regular_gap_pit as GP
from stratlab import regular_momrot_pit as P
from stratlab import regular_options as RO

THU, FRI, SAT, MON, TUE = "2024-02-29", "2024-03-01", "2024-03-02", "2024-03-04", "2024-03-05"


def _at(day, clock):
    """Minute number of 'HH:MM' on an ISO day."""
    h, m = clock.split(":")
    return R.midnight(day) + int(h) * 60 + int(m)


def _book(filed, sym=None):
    """filed: (symbol, day, 'HH:MM', group)."""
    return B25.Book([(s, "", _at(d, c), g, False) for s, d, c, g in filed], sym or {"S0": 0}, {})


def _cls(*filed, quiet=True):
    """The class of S0's gap on Monday; quiet = it also filed paperwork a month earlier."""
    b = _book([("S0", *f) for f in filed] + [("S0", "2024-02-01", "12:00", "P")] * quiet)
    return R.gap_class(b, 0, R.midnight(FRI), R.midnight(MON))


# ── the class of a gap ────────────────────────────────────────────────────────────────────────────────────────────────
def test_trials():
    assert R.N_LAB == 351113 and R.N_STUDY == 10
    assert R.CLASSES == ("results", "news", "unclear", "none")
    assert R.VERSIONS == {"NO_RESULTS": ("results",), "NO_NEWS": ("results", "news"), "SILENT": ("results", "news", "unclear")}
    assert R.JUDGED == ("auc_fade", "gap_half", "gap_close")


def test_the_windows_of_the_classes():
    assert _cls() == "none"
    for group, cases in {
        "R": {(THU, "23:59"): "none", (FRI, "00:00"): "results", (FRI, "12:00"): "results", (SAT, "12:00"): "results",
              (MON, "08:59"): "results", (MON, "09:00"): "none", (MON, "12:00"): "none"},
        "N": {(THU, "23:59"): "none", (FRI, "00:00"): "unclear", (FRI, "11:00"): "unclear", (FRI, "15:30"): "unclear",
              (FRI, "15:31"): "news", (SAT, "12:00"): "news", (MON, "08:59"): "news", (MON, "09:00"): "none"},
        "S": {(THU, "23:59"): "none", (FRI, "00:00"): "unclear", (FRI, "18:00"): "unclear", (MON, "08:59"): "unclear",
              (MON, "09:00"): "none"},
        "P": {(FRI, "00:00"): "none", (FRI, "18:00"): "none", (MON, "08:59"): "none"},
        "Q": {(FRI, "18:00"): "none"}}.items():
        for (day, clock), want in cases.items():
            assert _cls((day, clock, group)) == want, (group, day, clock)


def test_the_first_class_that_applies():
    news, results, unsure = (FRI, "19:00", "N"), (FRI, "10:00", "R"), (FRI, "18:00", "S")
    assert _cls(news, unsure) == "news" and _cls(news, results) == "results" and _cls(unsure, results) == "results"
    assert _cls((FRI, "10:00", "N"), news) == "news"


def test_silence_only_counts_from_a_company_that_files():
    b = R.midnight(MON) + 540
    for t, want in ((b - B25.SILENT, "none"), (b - B25.SILENT - 1, "unclear"), (b - 1, "none"), (b, "unclear")):
        book = B25.Book([("S0", "", t, "P", False)], {"S0": 0}, {})
        assert R.gap_class(book, 0, R.midnight(FRI), R.midnight(MON)) == want
    assert _cls(quiet=False) == "unclear" and _cls((FRI, "19:00", "N"), quiet=False) == "news"


def test_ex_dates_and_unknown_companies_are_left_out():
    cal, sym = [THU, FRI, MON, TUE], {"S0": 0, "OLD0": 0, "S1": 1}
    book = _book([("S0", SAT, "10:00", "N"), ("S0", "2024-02-01", "10:00", "P"), ("S1", "2024-02-01", "10:00", "P")], sym)
    rows = [{"s": "auc_fade", "symbol": s, "entry_date": d, "net": 1.0} for s, d in
            (("S0", FRI), ("S0", MON), ("OLD0", MON), ("S1", MON), ("S1", TUE), ("XX", MON), ("S0", TUE))]
    out, lost = R.classify(rows, cal, book, sym, {(1, R.midnight(MON) // 1440), (0, R.midnight(FRI) // 1440)})
    assert [(r["symbol"], r["entry_date"], r["cls"]) for r in out] == [
        ("S0", MON, "news"), ("OLD0", MON, "news"), ("S1", TUE, "none"), ("S0", TUE, "none")]
    assert lost == {("auc_fade", "ex_date"): 2, ("auc_fade", "unknown"): 1} and all(r["net"] == 1.0 for r in out)


# ── the trades on minute bars ─────────────────────────────────────────────────────────────────────────────────────────
def _bars(rng, gap):
    c = 100 * (1 + gap) * np.cumprod(1 + rng.normal(0, .0012, 375))
    o = np.r_[100 * (1 + gap), c[:-1]]
    h, l = np.maximum(o, c) * (1 + abs(rng.normal(0, .0004, 375))), np.minimum(o, c) * (1 - abs(rng.normal(0, .0004, 375)))
    return np.array([o, h, l, c])


def test_minute_trades_are_batch_24s_own():
    rng, best = np.random.default_rng(26), set()
    use = {"auc_fade": {"auc_fade": "RUN_2", "auc_fade_0920": "now"}, "gap_half": {"gap_half": "now"}, "gap_close": {"gap_close_app": "now"}}
    for _ in range(60):
        gap = rng.choice([-1, 1]) * rng.uniform(.031, .075)
        b = _bars(rng, gap)
        for s, names in use.items():
            a = [s, abs(gap), "AAA", 20240304, -1 if gap > 0 else 1, 100.0], b
            _s, _sym, _day, want = B24.share_day(a)
            got = {r["s"]: r for r in R.minute_rows(a)}
            assert set(got) == set(names)
            for k, v in names.items():
                r, w = got[k], want[v]
                assert (r["symbol"], r["entry_date"], r["side"], r["rs"]) == ("AAA", MON, a[0][4], B24.SHARES[s][3])
                assert (r["net"], r["late"], r["in3"], r["in5"]) == (w["net"], *(w[x] or 0.0 for x in ("late", "in03", "in05")))
                assert r["best"] is want["now"]["open_best"] and r["free"] > r["net"]
                best.add(r["best"])
    assert best == {True, False}
    assert R.minute_rows((["split_short", 0.0, "AAA", 20240304, -1, math.nan], b)) == []


def test_a_minute_trade_by_hand():
    b = np.full((4, 375), 100.0)
    b[:, 0], b[2, 0] = 103.0, 100.0                                  # opens at 103, its high, and stands at 100 from the next minute on
    (r,) = R.minute_rows((["gap_close", .03, "AAA", 20240304, -1, 100.0], b))
    assert abs(r["move"] - 3 / 103) < 1e-12 and r["best"] is True
    assert r["free"] == 970 * 3.0 - costs.round_trip_cost(97000.0, 970 * 103.0, "equity_mis")
    e, z = 103 * .9995, 100 * 1.0005
    q = int(1e5 // e)
    assert abs(r["net"] - (q * (e - z) - costs.round_trip_cost(z * q, e * q, "equity_mis"))) < 1e-6
    assert r["late"] < 0 < r["net"]                                  # one minute later the gap is gone
    b[1, 200] = 103.2                                                # a better price than the open, later in the day
    assert R.minute_rows((["gap_close", .03, "AAA", 20240304, -1, 100.0], b))[0]["best"] is False


def test_a_target_already_passed_is_no_trade():
    b = np.full((4, 375), 101.0)
    b[:, 0] = 104.0
    (r,) = R.minute_rows((["gap_half", .04, "AAA", 20240304, -1, 100.0], b))
    assert r["net"] > 0 and r["late"] == 0.0


# ── the trades on daily files ─────────────────────────────────────────────────────────────────────────────────────────
def _daily(n=300):
    days = [(dt.date(2015, 1, 1) + dt.timedelta(days=k)).isoformat() for k in range(n)]
    return days, {d: [(f"S{k:03d}", f"INE{k}", 100.0, 100.0, 100.0, 1e6 - k) for k in range(210)] for d in days}


def _event(days, rows, k, j, o, c):
    """Company k opens at o and closes at c on day j and stays there."""
    for d in days[j:]:
        rows[d][k] = (f"S{k:03d}", f"INE{k}", c, c, c, 1e6 - k)
    rows[days[j]][k] = (f"S{k:03d}", f"INE{k}", o, c, 100.0, 1e6 - k)


def _world():
    days, rows = _daily()
    _event(days, rows, 5, 290, 105.0, 102.0)                         # large, up 5 %, falls back: the fade wins
    _event(days, rows, 6, 290, 95.0, 94.0)                           # large, down 5 %, falls on: the fade loses
    _event(days, rows, 7, 292, 96.0, 98.0)                           # large, down 4 %, two days later
    _event(days, rows, 150, 290, 95.0, 99.0)                         # one of the next hundred
    _event(days, rows, 8, 290, 110.0, 104.0)                         # 10 %: no rule of this study
    _event(days, rows, 205, 290, 95.0, 99.0)                         # too small
    hl = {(5, 290): (105.05, 101.0), (6, 290): (96.0, 93.0), (7, 292): (98.5, 95.95), (150, 290): (99.5, 94.8)}
    return days, rows, {(days[j], f"S{k:03d}"): v for (k, j), v in hl.items()}


def test_daily_trades_are_the_gap_studys_own():
    days, rows, hl = _world()
    rules, asked = dict(GP.RULES), []

    def ranges(need):
        asked.append(need)
        return {d: {s: hl[d, s] for s in names} for d, names in need.items()}
    got = R.daily_rows(days, rows.get, ranges)
    assert GP.RULES == rules and asked == [{days[290]: {"S005", "S006", "S150"}, days[292]: {"S007"}}]
    names, _O, C, V = P.panel(days, rows.get)
    want = GP.trades(days, rows.get, lambda d: {s: (100.0, 100.0) for s in names}, C, V, names)
    assert {(r["s"], r["symbol"], r["entry_date"]): r["net"] for r in got} == {
        (s, t["symbol"], t["entry_date"]): t["net"] for s, v in R.DAILY.items() for t in want[v]}
    r = {x["symbol"]: x for x in got}
    assert set(r) == {"S005", "S006", "S007", "S150"} and r["S150"]["s"] == "mid_3_8" and r["S007"]["j"] == 292
    assert [(s, r[s]["side"], r[s]["best"], r[s]["best_go"]) for s in sorted(r)] == [
        ("S005", -1, True, False), ("S006", 1, False, False), ("S007", 1, True, False), ("S150", 1, False, False)]
    q = int(1e5 // 105)
    assert abs(r["S005"]["move"] - 3 / 105) < 1e-6 and abs(r["S006"]["move"] + 1 / 95) < 1e-6
    assert abs(r["S005"]["free"] - (3.0 * q - costs.round_trip_cost(102.0 * q, 105.0 * q, "equity_mis"))) < 0.1
    for k, x in (("in3", .003), ("in5", .005)):
        assert abs(r["S005"]["net"] - r["S005"][k] - 105 * q * x) < 0.1


def test_the_rules_come_back_after_an_error():
    rules = dict(GP.RULES)
    try:
        with R.only("MID_3_8"):
            assert list(GP.RULES) == ["MID_3_8"]
            raise ValueError
    except ValueError:
        pass
    assert GP.RULES == rules


def test_go_news_trades_the_news_gaps_the_other_way():
    days, rows, hl = _world()
    got = R.daily_rows(days, rows.get, lambda need: {d: {s: hl[d, s] for s in names} for d, names in need.items()})
    cls = {"S005": "news", "S006": "news", "S007": "results", "S150": "news"}
    go = R.go_news([{**r, "cls": cls[r["symbol"]]} for r in got], days)
    assert [(t["symbol"], t["side"], t["entry_date"], t["exit_date"]) for t in go] == [("S005", 1, days[290], days[290]), ("S006", -1, days[290], days[290])]
    q, e, z = int(1e5 // 95), 95 * .9995, 94 * 1.0005
    t = go[1]
    assert abs(t["net"] - (q * (e - z) - costs.round_trip_cost(z * q, e * q, "equity_mis"))) < 0.1 and t["net_2x"] < t["net"]
    assert abs(t["net"] - t["in3"] - 95 * q * .003) < 0.1 and abs(t["net"] - t["in5"] - 95 * q * .005) < 0.1
    assert [x["best"] for x in go] == [False, False]


# ── the judge ─────────────────────────────────────────────────────────────────────────────────────────────────────────
SESS = [(dt.date(2014, 1, 1) + dt.timedelta(days=9 * k)).isoformat() for k in range(400)]       # about ten years


def _rows(news, none=lambda k: 100.0, free=lambda k, x: x + 20, s="auc_fade", cls="news", step=1):
    """One left-out candidate and one silent trade a session."""
    out = []
    for k in range(0, 400, step):
        for c, x in ((cls, news(k)), ("none", none(k))):
            out.append({"s": s, "symbol": "A", "entry_date": SESS[k], "side": 1, "rs": 1e5, "net": float(x), "free": float(free(k, x)), "cls": c,
                        "move": x / 1e5, "late": x - 1.0, "in3": x - 300.0, "in5": x - 500.0, "best": bool(k % 4 == 0)})
    return out


def _judge(rows, left=("results", "news")):
    return R.judge(rows, left, SESS, 1e-3)


def test_judge_by_hand():
    x = [-60.0 if k % 2 else -40.0 for k in range(400)]
    r = _judge(_rows(lambda k: x[k]))
    d = -np.array(x)
    assert (r["left_out"], r["gain"], r["h1"], r["h2"]) == (400, round(d.sum()), round(d[:140].sum()), round(d[140:280].sum()))
    assert r["t"] == round(d[:280].mean() / (d[:280].std(ddof=1) / math.sqrt(280)), 2) and r["t"] > 2.5
    assert (r["screen"], r["passes"], r["final_gain"], r["final_net"]) == (True, True, round(d[280:].sum()), 12000)
    assert (r["trades"], r["net"], r["gain_no_slippage"], r["half_the_years"]) == (400, 40000, 20000 - 400 * 20, True)
    assert r["years"]["2014"] == round(sum(d[k] for k in range(400) if SESS[k][:4] == "2014"))
    assert 0 <= r["dsr"] <= 1 and r["late"] == 40000 - 400


def test_judge_only_counts_the_classes_left_out():
    rows = _rows(lambda k: -60.0 + k % 2, cls="unclear")
    r = _judge(rows)
    assert (r["left_out"], r["gain"], r["screen"], r["passes"], r["trades"]) == (0, 0, False, False, 800)
    assert _judge(rows, R.VERSIONS["SILENT"])["passes"] and not _judge(rows, R.VERSIONS["NO_RESULTS"])["screen"]


def test_every_gate_can_fail_alone():
    ok = lambda k: -50.0 + 10 * (k % 2)
    cases = {
        "h1": _rows(lambda k: 1 + k % 2 if k < 140 else -200.0 + k % 2),
        "h2": _rows(lambda k: 1 + k % 2 if 140 <= k < 280 else -200.0 + k % 2),
        "t": _rows(lambda k: -5.0 + (4000 if k % 2 else -4000))}
    for name, rows in cases.items():
        r = _judge(rows)
        assert not r["screen"] and not r["passes"] and "final_gain" not in r and "final_net" not in r, name
    assert _judge(cases["h1"])["h1"] < 0 < _judge(cases["h1"])["h2"] and _judge(cases["h1"])["t"] > 2.5
    assert _judge(cases["h2"])["h2"] < 0 < _judge(cases["h2"])["h1"] and _judge(cases["h2"])["t"] > 2.5
    t = _judge(cases["t"])
    assert t["h1"] > 0 and t["h2"] > 0 and t["t"] < 2.5
    for name, rows in {
        "final gain": _rows(lambda k: ok(k) if k < 280 else 1.0),
        "final net": _rows(ok, none=lambda k: 100.0 if k < 280 else -1.0),
        "slippage": _rows(ok, free=lambda k, x: x + 60),
        "years": _rows(lambda k: -2000.0 + k % 2 if k % 20 == 0 and SESS[k][:4] in ("2014", "2015", "2018", "2023") else 1.0)}.items():
        r = _judge(rows)
        assert r["passes"] is False and (r["screen"] is True or name == "years"), (name, r)
    assert _judge(cases["h1"])["half_the_years"] and not _judge(rows)["half_the_years"]


def test_half_of_the_years_is_enough():
    pos = {str(y) for y in range(2014, 2024, 2)}
    r = _judge(_rows(lambda k: -900.0 - k % 2 if SESS[k][:4] in pos else 100.0))
    assert sum(v > 0 for v in r["years"].values()) == 5 and len(r["years"]) == 10 and r["half_the_years"] and r["passes"]


def test_a_day_counts_once():
    rows = _rows(lambda k: -60.0 + k % 2)
    twice = rows + [dict(r) for r in rows if r["cls"] == "news"]
    a, b = _judge(rows), _judge(twice)
    assert b["gain"] == 2 * a["gain"] and b["t"] == a["t"]           # two trades of one day are one observation


def test_shape():
    rows = [{"entry_date": d, "net": x} for d, x in ((MON, 100.0), (MON, -300.0), (FRI, 50.0), (TUE, 400.0), (THU, 20.0))]
    assert R.shape(rows) == {"trades": 5, "net": 270, "pf": 1.9, "win": 0.8, "worst_day": -200, "drawdown": 200}
    assert R.shape([]) == {"trades": 0, "net": 0, "pf": None, "win": None, "worst_day": 0, "drawdown": 0}


def test_describe_by_hand():
    base = {"rs": 2e5, "late": 0.0, "in3": 1.0, "in5": 2.0}
    rows = [{**base, "cls": "news", "entry_date": FRI, "move": .01, "net": 1000.0, "best": True},
            {**base, "cls": "news", "entry_date": FRI, "move": .03, "net": 3000.0, "best": False},
            {**base, "cls": "news", "entry_date": MON, "move": -.01, "net": -2000.0, "best": True},
            {**base, "cls": "none", "entry_date": MON, "move": .02, "net": 500.0, "best": False}]
    d = R.describe(rows, MON)
    assert list(d) == ["news", "none", "all"] and d["all"]["trades"] == 4 and d["none"]["open_best"] == {"share": 0.0, "net": 0}
    n = d["news"]
    assert (n["trades"], n["days"], n["move_pct"], n["net_pct"]) == (3, 2, 1.0, round(2000 / 3 / 2e5 * 100, 3))
    assert n["error"] == round(math.sqrt(2 ** 2 + 2 ** 2) / 3, 3)    # Friday's two trades are one group: (0 + 2), Monday: -2
    assert n["open_best"] == {"share": 0.667, "net": -1000} and n["late"] == 0 and n["in5"] == 6
    assert n["final"] == {"trades": 1, "move_pct": -1.0, "net_pct": -1.0, "net": -2000}
    assert R.describe(rows, TUE)["news"]["final"] == {"trades": 0, "move_pct": None, "net_pct": None, "net": 0}


def _all(news, results, go=-50.0):
    rows = []
    for s in (*R.MINUTE, *R.DAILY):
        rows += _rows(news, s=s) + [r for r in _rows(results, s=s, cls="results") if r["cls"] == "results"]
    g = [{"symbol": "A", "entry_date": d, "net": go + k % 3, "net_2x": go - 10 + k % 3, "gross": go + 40, "in3": go - 300, "in5": go - 500, "best": k % 2 == 0}
         for k, d in enumerate(SESS)]
    return R.evaluate(rows, g, {s: SESS for s in (*R.MINUTE, *R.DAILY)})


def test_a_strategy_takes_the_passing_version_with_the_largest_gain():
    RO.N_LAB, RO.N_STUDY = 1, 1
    a, b = _all(lambda k: -60.0 + k % 2, lambda k: -80.0 + k % 2), _all(lambda k: 60.0 + k % 2, lambda k: -80.0 + k % 2)
    c = _all(lambda k: 60.0 + k % 2, lambda k: 80.0 + k % 2)
    assert a["take"] == {s: "NO_NEWS" for s in R.JUDGED} and b["take"] == {s: "NO_RESULTS" for s in R.JUDGED} and c["take"] == {}
    v = a["versions"]["gap_half"]
    assert v["present"]["trades"] == 1200 and [v[k]["trades"] for k in R.VERSIONS] == [800, 400, 400] and v["SILENT"]["passes"]
    assert (RO.N_LAB, RO.N_STUDY) == (351113, 10)                    # what the shared judge counts as trials
    assert a["n_trials"] == 351123 and a["sessions"]["gap_close"] == [SESS[0], SESS[280], SESS[-1], 400]
    assert set(a["describe"]) == {*R.MINUTE, *R.DAILY} and a["describe"]["mid_3_8"]["news"]["final"]["trades"] == 120
    g = a["go_news"]
    assert (g["trades"], g["screen"], g["passes"], g["net"]) == (400, False, False, -50 * 400 + 399) and g["in3"] == -350 * 400
    assert g["open_best"] == {"share": 0.5, "net": sum(-50 + k % 3 for k in range(0, 400, 2))}
    json.dumps(a)
    assert _all(lambda k: 1.0, lambda k: 1.0, go=400.0)["go_news"]["passes"] is True


# ── the files ─────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_companies_are_linked_as_in_the_panel():
    days = [FRI, MON, TUE]
    rows = {FRI: [("AAA", "INE1", 1.0, 1.0, 1, 1), ("BAD", "INE9", 0.0, 1.0, 1, 1), ("BBB", "INE2", 1.0, 1.0, 1, 1)],
            MON: [("NEW", "INE1", 1.0, 1.0, 1, 1), ("BBB", "INE2X", 1.0, 1.0, 1, 1)], TUE: [("CCC", "INE2X", 1.0, 1.0, 1, 1), ("DDD", "INE4", 1.0, 1.0, 1, 1)]}
    sym, isn = R.companies(days, rows.get)
    assert sym == {"AAA": 0, "NEW": 0, "BBB": 1, "CCC": 1, "DDD": 2} and isn == {"INE1": 0, "INE2": 1, "INE2X": 1, "INE4": 2}
    assert P.panel(days, rows.get)[0] == ["NEW", "CCC", "DDD"]


def _zip(path, rows, hl):
    s = io.StringIO()
    w = csv.writer(s)
    w.writerow(["SYMBOL", "SERIES", "OPEN", "HIGH", "LOW", "CLOSE", "LAST", "PREVCLOSE", "TOTTRDQTY", "TOTTRDVAL", "TIMESTAMP", "TOTALTRADES", "ISIN"])
    for sym, isin, o, c, pc, v in rows:
        h, l = hl.get(sym, (max(o, c), min(o, c)))
        w.writerow([sym, "EQ", o, h, l, c, c, pc, 1, v, "", 1, isin])
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("cm.csv", s.getvalue())


def _stamp(day, clock):
    return dt.date.fromisoformat(day).strftime("%d-%b-%Y") + f" {clock}:00"


def _gz(path, rows):
    with gzip.open(path, "wb") as f:
        f.write(json.dumps(rows).encode())


def test_the_whole_study_runs_on_made_up_files(tmp_path, capsys):
    days, rows, hl = _world()
    prices, feeds, work, out = (tmp_path / x for x in ("cm", "feeds", "work", "out.json"))
    for d in (prices, work, *(feeds / x for x in ("ann", "bm", "ca"))):
        d.mkdir(parents=True)
    for d in days:
        _zip(prices / f"{d}.zip", rows[d], {s: v for (x, s), v in hl.items() if x == d})
    ann = [{"an_dt": _stamp(days[270], "12:00"), "desc": "Trading Window", "symbol": f"S{k:03d}", "sm_isin": f"INE{k}", "attchmntText": ""} for k in range(210)]
    ann += [{"an_dt": _stamp(d, c), "desc": x, "symbol": s, "sm_isin": "", "attchmntText": ""} for s, d, c, x in (
        ("S005", days[289], "20:00", "Press Release"), ("S006", days[289], "15:31", "Acquisition"),
        ("S150", days[289], "16:00", "Investor Presentation"), ("S001", days[288], "19:00", "Financial Result Updates"))]
    _gz(feeds / "ann" / "2015-10.json.gz", ann)
    _gz(feeds / "bm" / "2015-10.json.gz", [{"bm_symbol": "S007", "sm_isin": "INE7", "bm_date": _stamp(days[291], "00:00")[:11], "bm_timestamp":
                                           _stamp(days[280], "10:00"), "bm_purpose": "Financial Results", "bm_desc": ""}])
    _gz(feeds / "ca" / "2015-10.json.gz", [{"symbol": "S002", "isin": "", "exDate": _stamp(days[290], "00:00")[:11]},
                                           {"symbol": "RENAMED", "isin": "INE10", "exDate": _stamp(days[292], "00:00")[:11]}])
    cal = [int(d.replace("-", "")) for d in days[285:]]
    rng = np.random.default_rng(1)
    picks = [("auc_fade", "S001", 289, .04), ("auc_fade", "S002", 290, -.03), ("auc_fade", "S003", 291, .05), ("gap_half", "S001", 289, .04),
             ("gap_close", "S004", 292, -.05), ("gap_close", "S010", 292, .05), ("gap_half", "GONE", 290, .03), ("split_short", "S009", 290, .0)]
    (work / "rows.json").write_text(json.dumps({"cal": cal, "rows": [
        [s, abs(g), sym, int(days[j].replace("-", "")), -1 if g > 0 else 1, 100.0] for s, sym, j, g in picks]}))
    np.save(work / "bars.npy", np.array([_bars(rng, g) for _s, _sym, _j, g in picks]))
    where = [str(prices), str(feeds), str(work)]
    assert R.main(["check", *where, "--jobs", "2"]) == 0
    c = json.loads(capsys.readouterr().out)
    zero = dict.fromkeys(R.CLASSES, 0)
    assert {s: {k: v for k, v in x.items() if k != "every trade"} for s, x in c.items()} == {
        "auc_fade": {**zero, "ex_date": 1, "results": 1, "none": 1}, "auc_fade_0920": {**zero, "ex_date": 1, "results": 1, "none": 1},
        "gap_half": {**zero, "unknown": 1, "results": 1}, "gap_close_app": {**zero, "ex_date": 1, "none": 1},
        "gap_close": {**zero, "news": 2, "results": 1}, "mid_3_8": {**zero, "unclear": 1}}
    assert [c[s]["every trade"][0] for s in ("auc_fade", "gap_half", "gap_close_app", "gap_close", "mid_3_8")] == [3, 2, 2, 3, 1]
    assert R.main(["run", *where, "--out", str(out)]) == 0
    rep = json.loads(capsys.readouterr().out)
    res = json.loads(out.read_text())
    assert res["report"] == rep and rep["counts"] == c and rep["go_news"]["trades"] == 2 and rep["take"] == {}
    assert {(r["s"], r["symbol"], r["entry_date"], r["cls"]) for r in res["rows"] if r["s"] in R.JUDGED} == {
        ("auc_fade", "S001", days[289], "results"), ("auc_fade", "S003", days[291], "none"), ("gap_half", "S001", days[289], "results"),
        ("gap_close", "S005", days[290], "news"), ("gap_close", "S006", days[290], "news"), ("gap_close", "S007", days[292], "results")}
    assert rep["sessions"]["auc_fade"][3] == 15 and rep["sessions"]["gap_close"][3] == 300 - P.WARM
    v = rep["versions"]["gap_close"]
    assert v["present"]["trades"] == 3 and v["NO_NEWS"]["left_out"] == 3 and v["NO_RESULTS"]["left_out"] == 1
    want = B14.book(days, "S007", 292, 96.0, 292, 98.0, 1, 0.0005, "equity_mis", 1e5)["net"]
    assert v["NO_RESULTS"]["gain"] == -round(want)
