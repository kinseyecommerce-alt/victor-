"""Tests of stratlab/regular_batch21.py on made-up prices and made-up ban lists (no market data)."""
import datetime as dt

import numpy as np

import costs
from stratlab import regular_batch21 as R

T = 420
DAYS = [str(dt.date(2020, 1, 1) + dt.timedelta(days=k)) for k in range(T)]
IDX = {d: j for j, d in enumerate(DAYS)}


def _world(n=4):
    """n flat companies at 100: open = close, a range of 99-101, Rs 10 crore a day, all in EQ."""
    x = {"o": 100.0, "h": 101.0, "l": 99.0, "c": 100.0, "v": 1e8}
    return {k: np.full((n, T), v) for k, v in x.items()}


def _level(W, i, j, p):
    """Company i trades flat at p from session j on."""
    for k, f in (("o", 1.0), ("c", 1.0), ("h", 1.01), ("l", 0.99)):
        W[k][i, j:] = p * f


def _panel(W, name=lambda i, j: f"S{i}"):
    return R.panel(DAYS, lambda d: [(name(i, IDX[d]), f"INE{i}", "EQ", *(float(W[k][i, IDX[d]]) for k in "ohlcv"), 1000.0)
                                    for i in range(len(W["o"]))])


def _run(W, ban, full=False):
    """ban {session: [company numbers] or None (no file)}; a session not named has an empty list."""
    names, A, _be, _g, sym = _panel(W)

    def ban_of(d):
        b = ban.get(IDX[d], [])
        return None if b is None else [f"S{i}" for i in b]
    out = R.run(DAYS, names, A, sym, ban_of)
    return out if full else out[0]


SPELL = {j: [1] for j in range(300, 304)}                       # company 1 on the list for sessions 300 .. 303


def test_read_ban_formats(tmp_path):
    files = {"a": ("2012-01-03", "Securities in Ban For Trade Date 03-January-2012,\n1,RUCHISOYA\n"),
             "b": ("2018-03-15", "Securities in Ban For Trade Date 15-MAR-2018: \n1,ANDHRABANK\n2,BALRAMCHIN\n 3 , m&m \n"),
             "c": ("2020-03-23", "Securities in Ban For Trade Date 23-MAR-2020: NIL\n"),
             "d": ("2015-12-23", "Securities in Ban For Trade Date 23-DEC-2015:,,,\n1,INDIACEM,,,\n2,JINDALSTEL,,,\n"),
             "e": ("2014-02-19", "Securities in Ban For Trade Date 19-Mar-2014,\n1,L&TFH\n"),       # another day's file
             "f": ("2020-01-01", "<!DOCTYPE html>\n<html>\n1,NOTABAN\n"),
             "g": ("2020-01-01", "")}
    for k, (_day, text) in files.items():
        (tmp_path / k).write_text(text)
    got = {k: R.read_ban(str(tmp_path / k), day) for k, (day, _text) in files.items()}
    assert got == {"a": ["RUCHISOYA"], "b": ["ANDHRABANK", "BALRAMCHIN", "M&M"], "c": [], "d": ["INDIACEM", "JINDALSTEL"],
                   "e": None, "f": None, "g": None}
    assert R.read_ban(str(tmp_path / "e"), "2014-03-19") == ["L&TFH"]
    assert R.read_ban(str(tmp_path / "missing"), "2020-01-01") is None


def test_thirteen_rules_and_the_trial_count():
    assert R.N_STUDY == 13 == len(set(R.VARIANTS)) and R.N_LAB == 350996
    assert {h for _e, _s, h in R.RULES.values()} == {"day", 5, 20, "out"}


def test_day_rules_trade_open_to_close():
    W = _world()
    W["c"][1, 300] = W["h"][1, 300] = 102.0                     # the first ban day: 100 -> 102
    _level(W, 1, 301, 102.0)
    tr = _run(W, SPELL)
    (a,), (b,) = tr["BANIN_L"], tr["BANIN_S"]
    assert (a["symbol"], a["j0"], a["j1"], a["side"]) == ("S1", 300, 300, 1) and a["gross"] > 0
    assert (b["symbol"], b["j0"], b["j1"], b["side"]) == ("S1", 300, 300, -1) and b["gross"] < 0
    assert [t["j0"] for t in tr["BANON_L"]] == [300, 301, 302, 303] == [t["j0"] for t in tr["BANON_S"]]
    assert [(t["j0"], t["j1"], t["side"]) for t in tr["BANOUT_L"]] == [(304, 304, 1)]
    assert [(t["j0"], t["j1"], t["side"]) for t in tr["BANOUT_S"]] == [(304, 304, -1)]
    cost = costs.round_trip_cost(a["entry"] * a["qty"], a["exit"] * a["qty"], "equity_mis")
    assert abs(a["gross"] - a["net"] - cost) < 0.02


def test_fade_and_mom_follow_the_five_sessions_before():
    assert not _run(_world(), SPELL)["BANIN_FADE"] and not _run(_world(), SPELL)["BANIN_MOM"]       # no move, no side
    for p, fade in ((105.0, -1), (95.0, 1)):
        W = _world()
        _level(W, 1, 295, p)                                    # close 299 over close 294 = p / 100
        tr = _run(W, SPELL)
        assert [(t["j0"], t["side"]) for t in tr["BANIN_FADE"]] == [(300, fade)]
        assert [(t["j0"], t["side"]) for t in tr["BANIN_MOM"]] == [(300, -fade)]


def test_held_rules_leave_at_the_open_of_the_exit_session():
    tr = _run(_world(), SPELL)
    assert [(t["j0"], t["j1"], t["side"]) for t in tr["BANIN_5"]] == [(300, 305, 1)]
    assert [(t["j0"], t["j1"], t["side"]) for t in tr["BANIN_OUT"]] == [(300, 304, 1)]
    assert [(t["j0"], t["j1"], t["side"]) for t in tr["BANOUT_5"]] == [(304, 309, 1)]
    assert [(t["j0"], t["j1"], t["side"]) for t in tr["BANOUT_20"]] == [(304, 324, 1)]
    (s,) = tr["BANOUT_5_S"]
    assert (s["j0"], s["j1"], s["side"]) == (304, 309, -1) and "net_raw" not in s
    assert abs(s["gross"] - s["net"] - costs.round_trip_cost(s["exit"] * s["qty"], s["entry"] * s["qty"], "future")) < 0.02
    for v in ("BANIN_5", "BANIN_OUT", "BANOUT_5", "BANOUT_20"):
        (t,) = tr[v]
        assert t["net"] == t["net_raw"] < 0                     # a flat market: only costs, and the list earned nothing
        cost = costs.round_trip_cost(t["entry"] * t["qty"], t["exit"] * t["qty"], "equity_cnc")
        assert abs(t["gross"] - t["net_raw"] - cost) < 0.02


def test_banin_out_stops_after_twenty_sessions_and_skips_a_missing_list():
    long = {j: [1] for j in range(300, 340)}                    # forty sessions on the list, one IN
    assert [(t["j0"], t["j1"]) for t in _run(_world(), long)["BANIN_OUT"]] == [(300, 320)]
    gap = dict(SPELL)
    gap[304] = None                                             # no file on the session the ban ended
    assert [(t["j0"], t["j1"]) for t in _run(_world(), gap)["BANIN_OUT"]] == [(300, 305)]


def test_a_held_buy_is_judged_against_the_list():
    W = _world()
    for i in range(4):
        _level(W, i, 302, 101.0)                                # every company opens 1 % higher from session 302
    (t,) = _run(W, SPELL)["BANIN_5"]
    assert t["net_raw"] > 0 > t["net"] and abs(t["net_raw"] - t["net"] - 0.01 * 100.0 * t["qty"]) < 0.5


def test_ten_positions_at_most_and_the_largest_traded_value_first():
    W = _world(12)
    for i in range(12):
        W["v"][i, 299] = (i + 1) * 1e7
    tr = _run(W, {300: list(range(12))})
    assert [t["symbol"] for t in tr["BANIN_L"]] == [f"S{i}" for i in range(11, 1, -1)]
    assert len(tr["BANON_S"]) == 10 and len(tr["BANIN_5"]) == 10


def test_one_position_a_company():
    ban = {j: [1] for j in (300, 302, 304)}                     # on, off, on, off, on: three INs inside five sessions
    tr = _run(_world(), ban)
    assert [t["j0"] for t in tr["BANIN_L"]] == [300, 302, 304]
    assert [(t["j0"], t["j1"]) for t in tr["BANIN_5"]] == [(300, 305)]


def test_no_file_means_no_event():
    tr, n = _run(_world(), {300: None, 301: [1], 302: [1]}, full=True)
    assert not tr["BANIN_L"] and not tr["BANIN_5"]              # 301 follows a session without a file
    assert [t["j0"] for t in tr["BANON_L"]] == [301, 302] and [t["j0"] for t in tr["BANOUT_L"]] == [303]
    assert n["sessions_without"] == 1 and n["sessions_with_a_list"] == T - R.P.WARM - 1
    assert (n["on"], n["in"], n["out"]) == (2, 0, 1)


def test_the_share_must_have_traded():
    W = _world()
    for k in "ohlc":
        W[k][1, 299] = 0.0                                      # no trade the session before
    assert not _run(W, SPELL)["BANIN_L"]
    W = _world()
    for k in "ohlc":
        W[k][1, 300] = 0.0                                      # no trade on the first ban day
    tr = _run(W, SPELL)
    assert not tr["BANIN_L"] and [t["j0"] for t in tr["BANON_L"]] == [302, 303]


def test_symbols_follow_a_rename_and_unknown_ones_are_counted():
    W = _world()
    names, A, _be, _g, sym = _panel(W, lambda i, j: ("OLD" if j < 200 else "NEW") if i == 1 else f"S{i}")
    assert names[1] == "NEW" and sym["OLD"] == sym["NEW"] == 1
    ban = {DAYS[300]: ["NEW", "GHOST"], DAYS[301]: ["OLD"]}
    tr, n = R.run(DAYS, names, A, sym, lambda d: ban.get(d, []))
    assert [(t["symbol"], t["j0"]) for t in tr["BANON_L"]] == [("NEW", 300), ("NEW", 301)]
    assert [t["j0"] for t in tr["BANIN_L"]] == [300] and n["no_price_row"] == 1


def test_leave_without_an_open():
    O = np.full((1, 60), np.nan)
    C = np.full((1, 60), np.nan)
    C[0, :10] = 80.0
    O[0, :10] = 80.0
    assert R.leave(O, C, 0, 12, 1) == (32, 40.0) and R.leave(O, C, 0, 12, -1) == (32, 120.0)
    O[0, 15] = 77.0
    assert R.leave(O, C, 0, 12, 1) == (15, 77.0)
