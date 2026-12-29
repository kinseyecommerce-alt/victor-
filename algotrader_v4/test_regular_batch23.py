"""Tests of stratlab/regular_batch23.py on made-up prices and made-up open-interest files (no market data)."""
import datetime as dt
import zipfile

import numpy as np

import costs
from stratlab import regular_batch23 as R

T = 420
DAYS = [str(dt.date(2020, 1, 1) + dt.timedelta(days=k)) for k in range(T)]
IDX = {d: j for j, d in enumerate(DAYS)}
BASE = 0.30                                                     # every company's u unless a test says otherwise
HEAD = "Date, ISIN, Scrip Name, NSE Symbol, MWPL, Open Interest, Limit for Next Day\n"


def _world(n=24):
    """n flat companies at 100: open = close, a range of 99-101, Rs 10 crore a day, all in EQ."""
    x = {"o": 100.0, "h": 101.0, "l": 99.0, "c": 100.0, "v": 1e8}
    return {k: np.full((n, T), v) for k, v in x.items()}


def _level(W, i, j, p):
    """Company i trades flat at p from session j on."""
    for k, f in (("o", 1.0), ("c", 1.0), ("h", 1.01), ("l", 0.99)):
        W[k][i, j:] = p * f


def _move(W, i, j, pct):
    """Company i closes session j at 100 x (1 + pct) and is back at 100 from the next open."""
    W["c"][i, j] = 100.0 * (1 + pct)
    W["h"][i, j], W["l"][i, j] = max(101.0, W["c"][i, j]), min(99.0, W["c"][i, j])


def _panel(W):
    return R.RB21.panel(DAYS, lambda d: [(f"S{i}", f"INE{i}", "EQ", *(float(W[k][i, IDX[d]]) for k in "ohlcv"), 1000.0)
                                         for i in range(len(W["o"]))])


def _run(W, oi=None, mw=None, nofile=(), full=False):
    """oi {session: {company: u | None (ban mark) | "x" (no row)}}, mw {session: {company: MWPL}}; nofile: sessions
    without a file. A company not named has u = BASE and an MWPL of 1,000,000."""
    oi, mw = oi or {}, mw or {}
    names, A, _be, _g, sym = _panel(W)

    def oi_of(d):
        j = IDX[d]
        if j in nofile:
            return None
        return {f"S{i}": (mw.get(j, {}).get(i, 1e6), oi.get(j, {}).get(i, BASE))
                for i in range(len(W["o"])) if oi.get(j, {}).get(i, BASE) != "x"}
    out = R.run(DAYS, names, A, sym, oi_of)
    return (out, A) if full else out[0]


def _from(j, i, u):
    """Company i's u from session j's file on."""
    return {k: {i: u} for k in range(j, T)}


def _keys(ts):
    return [(t["symbol"], t["j0"], t["j1"], t["side"]) for t in ts]


def test_parse_oi_formats(tmp_path):
    a = HEAD + ("27-JUN-2024,INE769A01020,AARTI INDUSTRIES LTD,AARTIIND,41012842,15451000,23511199\n"
                "27-JUN-2024,INE1,FOO, BAR LTD,foobar,1000,400,550\n"
                "27-JUN-2024,INE2,IN BAN LTD,INBAN,1000,990,No Fresh Positions\n"
                "27-JUN-2024,INE769A01020,AARTI AGAIN,AARTIIND,1000,1,1\n"
                "27-JUN-2024,INE3,BAD LTD,BAD,abc,1,1\n\n")
    got = R.parse_oi(a, "2024-06-27")
    assert set(got) == {"AARTIIND", "FOOBAR", "INBAN"} and got["INBAN"] == (1000.0, None)
    assert abs(got["AARTIIND"][1] - 15451000 / 41012842) < 1e-6 and got["AARTIIND"][0] == 41012842.0
    assert abs(got["FOOBAR"][1] - 0.40) < 1e-12                 # a comma inside the name: the later columns shift
    assert R.parse_oi(a, "2024-06-28") is None                  # another day's file
    b = HEAD + "15-Mar-17,INE180K01011,BHARAT FIN INCLUSION LTD,BHARATFIN,27123760,24984000,No Fresh Positions\n"
    assert R.parse_oi(b, "2017-03-15") == {"BHARATFIN": (27123760.0, None)}
    c = ("Date, ISIN, Scrip Name, NSE Symbol, MWPL, Open Interest, Future Equivalent Open Interest, Limit for Next Day\n"
         "11-DEC-2026,INE528G01035,YES BANK LIMITED,YESBANK,2431427314,2010272900,1290747521.7931185,1019108426\n")
    (m, u), = R.parse_oi(c, "2026-12-11").values()
    assert m == 2431427314.0 and abs(u - 1290747521.7931185 / 2431427314) < 1e-6    # the exchange counts the delta-weighted one
    d = (HEAD.rstrip("\n") + ",,,\n" + "10-OCT-2013,INE1,A LTD,AAA,1000,300,650,,,\n10-OCT-2013,INE2,B LTD,BBB,1000,300,650\n"
         "10-OCT-2013,INE3,C LTD,CCC,1000,300,\n,,,\n")           # commas at the end of the lines, an empty limit
    assert {k: round(u, 9) for k, (_m, u) in R.parse_oi(d, "2013-10-10").items()} == {"AAA": 0.3, "BBB": 0.3}
    for text in ("", HEAD, "<!DOCTYPE html>\n<html>\n", "Date, ISIN, Scrip Name, NSE Symbol, MWPL, NSE Open Interest\n"
                 "03-JAN-2012,INE1,X LTD,X,100,50\n"):
        assert R.parse_oi(text, "2012-01-03") is None
    z = tmp_path / "2024-06-27.zip"
    with zipfile.ZipFile(z, "w") as f:
        f.writestr("combineoi_27062024.xml", "<x/>")
        f.writestr("combineoi_27062024.csv", a)
    assert R.read_oi(str(z), "2024-06-27") == got and R.read_oi(str(z), "2024-06-26") is None
    (tmp_path / "bad.zip").write_text("not a zip")
    with zipfile.ZipFile(tmp_path / "nocsv.zip", "w") as f:
        f.writestr("a.xml", "<x/>")
    assert all(R.read_oi(str(tmp_path / n), "2024-06-27") is None for n in ("bad.zip", "nocsv.zip", "missing.zip"))


def test_eleven_rules_and_the_trial_count():
    assert R.N_STUDY == 11 == len(set(R.VARIANTS)) and R.N_LAB == 351016
    assert {h for _e, _s, h in R.RULES.values()} == {"day", 5}
    assert {e for e, _s, _h in R.RULES.values()} <= set(R.EVENTS)


def test_crossing_rules_trade_the_next_session_open_to_close():
    W = _world()
    W["c"][1, 300] = W["h"][1, 300] = 102.0                     # the session after the crossing: 100 -> 102
    _level(W, 1, 301, 102.0)
    tr = _run(W, {299: {1: 0.85}})                              # 0.30 in session 298's file, 0.85 in 299's
    (a,), (b,) = tr["CROSS80_L"], tr["CROSS80_S"]
    assert _keys([a]) == [("S1", 300, 300, 1)] and a["gross"] > 0
    assert _keys([b]) == [("S1", 300, 300, -1)] and b["gross"] < 0
    assert not tr["CROSS90_L"] and not tr["CROSS90_S"] and not tr["CROSS90_5_S"]
    cost = costs.round_trip_cost(a["entry"] * a["qty"], a["exit"] * a["qty"], "equity_mis")
    assert abs(a["gross"] - a["net"] - cost) < 0.02
    tr = _run(W, {299: {1: 0.92}})                              # through both levels in one session
    assert _keys(tr["CROSS80_S"]) == _keys(tr["CROSS90_S"]) == [("S1", 300, 300, -1)]
    assert _keys(tr["CROSS90_L"]) == [("S1", 300, 300, 1)]


def test_no_crossing_without_two_usable_files():
    W = _world()
    cases = [{298: {1: 0.85}, 299: {1: 0.86}},                  # already above
             {298: {1: None}, 299: {1: 0.85}},                  # the first day off the ban list: batch 21's event
             {298: {1: 0.70}, 299: {1: None}},                  # goes on the ban list for session 300: batch 21's event
             {298: {1: "x"}, 299: {1: 0.85}},                   # no row the session before
             {299: {1: 0.79}}]                                  # stays below the level
    for oi in cases:
        tr = _run(W, oi)
        assert not [t for v in ("CROSS80_L", "CROSS80_S", "CROSS90_L", "CROSS90_S") for t in tr[v] if t["j0"] == 300], oi
    for nofile in ({298}, {299}):
        tr = _run(W, {297: {1: 0.50}, 298: {1: 0.50}, 299: {1: 0.85}, 300: {1: 0.85}}, nofile=nofile)
        assert not tr["CROSS80_L"], nofile                      # a crossing needs the files of j-1 and j-2


def test_a_revised_limit_is_no_event():
    W = _world()
    assert not _run(W, {299: {1: 0.85}}, mw={299: {1: 1.05e6}})["CROSS80_L"]
    assert _keys(_run(W, {299: {1: 0.85}}, mw={299: {1: 1.01e6}})["CROSS80_L"]) == [("S1", 300, 300, 1)]


def test_surge_and_drop_follow_the_move_of_the_session_before():
    for pct, with_side in ((0.01, 1), (-0.01, -1)):
        W = _world()
        _move(W, 1, 299, pct)
        tr = _run(W, _from(299, 1, BASE + 0.06))
        assert _keys(tr["SURGE_WITH"]) == [("S1", 300, 300, with_side)]
        assert _keys(tr["SURGE_FADE"]) == [("S1", 300, 300, -with_side)]
        assert not tr["DROP_WITH"] and not tr["DROP_FADE"]
        tr = _run(W, _from(299, 1, BASE - 0.06))
        assert _keys(tr["DROP_WITH"]) == [("S1", 300, 300, with_side)]
        assert _keys(tr["DROP_FADE"]) == [("S1", 300, 300, -with_side)]
        assert not tr["SURGE_WITH"] and not tr["SURGE_FADE"] and not tr["SURGE_UP_5"] and not tr["SURGE_DN_5"]
    tr = _run(_world(), {299: {1: BASE + 0.06}})                # no move the session before: no side
    assert not any(tr[v] for v in ("SURGE_WITH", "SURGE_FADE", "SURGE_UP_5", "SURGE_DN_5"))
    W = _world()
    _move(W, 1, 299, 0.01)
    assert not _run(W, {299: {1: BASE + 0.04}})["SURGE_WITH"]   # under the 5 points


def test_the_sessions_median_change_is_taken_out():
    W = _world()
    _move(W, 1, 299, 0.01)
    everybody = {299: {i: BASE - 0.06 for i in range(24)}}      # an expiry day: every share's open interest falls
    assert not _run(W, everybody)["DROP_WITH"]
    everybody[299][1] = BASE                                    # ... but one share's does not: 6 points over the median
    assert _keys(_run(W, everybody)["SURGE_WITH"]) == [("S1", 300, 300, 1)]
    W4 = _world(4)
    _move(W4, 1, 299, 0.01)
    tr = _run(W4, {299: {1: BASE + 0.06}})
    assert not tr["SURGE_WITH"] and not tr["DROP_WITH"]         # fewer than 20 shares: no median, no event


def test_held_rules_leave_at_the_open_of_the_fifth_session():
    W = _world()
    (s,) = _run(W, {299: {1: 0.92}})["CROSS90_5_S"]
    assert _keys([s]) == [("S1", 300, 305, -1)] and "net_raw" not in s
    assert abs(s["gross"] - s["net"] - costs.round_trip_cost(s["exit"] * s["qty"], s["entry"] * s["qty"], "future")) < 0.02
    W = _world()
    _move(W, 1, 299, 0.01)
    tr = _run(W, {299: {1: BASE + 0.06}})
    (t,) = tr["SURGE_UP_5"]
    assert _keys([t]) == [("S1", 300, 305, 1)] and not tr["SURGE_DN_5"]
    assert t["net"] == t["net_raw"] < 0                         # a flat market: only costs, and the list earned nothing
    assert abs(t["gross"] - t["net_raw"] - costs.round_trip_cost(t["entry"] * t["qty"], t["exit"] * t["qty"], "equity_cnc")) < 0.02
    W = _world()
    _move(W, 1, 299, -0.01)
    tr = _run(W, {299: {1: BASE + 0.06}})
    (d,) = tr["SURGE_DN_5"]
    assert _keys([d]) == [("S1", 300, 305, -1)] and "net_raw" not in d and not tr["SURGE_UP_5"]


def test_the_held_buy_is_judged_against_the_list():
    W = _world()
    _move(W, 1, 299, 0.01)
    for i in range(24):
        _level(W, i, 302, 101.0)                                # every company opens 1 % higher from session 302
    (t,) = _run(W, {299: {1: BASE + 0.06}})["SURGE_UP_5"]
    assert t["net_raw"] > 0 > t["net"] and abs(t["net_raw"] - t["net"] - 0.01 * 100.0 * t["qty"]) < 0.5


def test_ten_positions_at_most_and_the_largest_traded_value_first():
    W = _world()
    for i in range(12):
        W["v"][i, 299] = (i + 1) * 1e7
    tr = _run(W, {299: {i: 0.92 for i in range(12)}})
    assert [t["symbol"] for t in tr["CROSS80_L"]] == [f"S{i}" for i in range(11, 1, -1)]
    assert len(tr["CROSS90_S"]) == 10 and len(tr["CROSS90_5_S"]) == 10


def test_one_position_a_company():
    oi = {299: {1: 0.92}, 300: {1: 0.85}, 301: {1: 0.92}, 302: {1: 0.92}}   # up through 0.90 for sessions 300 and 302
    tr = _run(_world(), oi)
    assert [t["j0"] for t in tr["CROSS90_S"]] == [300, 302]
    assert [(t["j0"], t["j1"]) for t in tr["CROSS90_5_S"]] == [(300, 305)]


def test_a_rule_never_reads_its_own_sessions_file():
    W = _world()
    _move(W, 1, 299, 0.01)
    oi = {299: {1: 0.92}}
    a, b = _run(W, oi), _run(W, {**oi, 300: {i: 0.99 for i in range(24)}, 301: {i: None for i in range(24)}})
    for v in R.VARIANTS:
        assert [t for t in a[v] if t["j0"] <= 300] == [t for t in b[v] if t["j0"] <= 300], v


def test_counts():
    oi = {298: {2: None, 3: "x"}, 299: {1: 0.92, 2: None}}
    (_tr, counts), _A = _run(_world(), oi, nofile={10, 11}, full=True)
    assert counts["files"] == T - 2 and counts["sessions_without"] == 2 and counts["no_price_row"] == 0
    assert counts["ban_marks"] == 2 and counts["x80"] == 1 == counts["x90"]
    assert counts["surge"] >= 1 and counts["drop"] >= 1         # company 1: +0.62 for session 300, back down for 301


def test_open_check_reads_the_days_range():
    W = _world()
    W["l"][1, 300] = 100.0                                      # the open is the low of the day: the best price for a buy
    W["c"][1, 300] = W["h"][1, 300] = 102.0
    _level(W, 1, 301, 102.0)
    (tr, _counts), A = _run(W, {299: {1: 0.85}}, full=True)
    rep = R.open_check(tr["CROSS80_L"], A, DAYS[350])
    (t,) = tr["CROSS80_L"]
    assert rep["all"]["trades"] == 1 == rep["open_best"]["trades"] and rep["open_not_best"]["trades"] == 0
    assert rep["final"]["trades"] == 0
    assert abs(rep["worse_entry"]["0.5%"]["all"]["net"] - (t["net"] - 100.0 * t["qty"] * 0.005)) < 0.02
    rep = R.open_check(tr["CROSS80_S"], A, DAYS[350])           # a short: the best price is the high, far above the open
    assert rep["open_best"]["trades"] == 0 and rep["open_not_best"]["trades"] == 1
