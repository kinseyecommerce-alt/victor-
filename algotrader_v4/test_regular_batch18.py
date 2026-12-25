"""Tests of stratlab/regular_batch18.py on made-up prices (no market data)."""
import datetime as dt
import io
import zipfile

import numpy as np

from stratlab import regular_batch18 as R

T = 420
DAYS = [str(dt.date(2020, 1, 1) + dt.timedelta(days=k)) for k in range(T)]


def _world(n=4):
    """n flat companies at 100: open = close, a range of 99-101, Rs 10 crore a day, all in EQ."""
    x = {"o": 100.0, "h": 101.0, "l": 99.0, "c": 100.0, "v": 1e8}
    return {k: np.full((n, T), v) for k, v in x.items()}, np.ones((n, T), np.int8)


def _panel(W, Z):
    ser = {v: k for k, v in R.SERIES.items()}
    assert ser[1] == "EQ"
    return R.panel(DAYS, lambda d: [(f"S{i}", f"INE{i}", int(Z[i, DAYS.index(d)]), *(W[k][i, DAYS.index(d)] for k in "ohlcv"))
                                    for i in range(len(Z)) if Z[i, DAYS.index(d)]])


def _run(W, Z):
    return R.run(DAYS, *_panel(W, Z))


def _lock(W, i, j, pct, h=None):
    p = 100 * (1 + pct)
    W["o"][i, j], W["c"][i, j] = 100.0, p
    W["h"][i, j], W["l"][i, j] = max(p, 100), min(p, 100)
    for k in "ohlc":
        W[k][i, j + 1:] = p * {"h": 1.01, "l": 0.99}.get(k, 1.0)


def test_locked_up_enters_next_open():
    W, Z = _world()
    _lock(W, 1, 300, 0.0998)
    tr = _run(W, Z)
    for v in ("LU_DAY", "LU_DAY_S", "LU_5"):
        (t,) = tr[v]
        assert (t["symbol"], t["j0"], t["j1"]) == ("S1", 301, 306 if v == "LU_5" else 301)
    assert tr["LU_DAY"][0]["gross"] < 0 and tr["LU_DAY_S"][0]["gross"] < 0          # flat day: only the slippage is lost
    assert not tr["LU20_5"] and not tr["LU2_5"] and not tr["LD_5"]


def test_not_a_lock():
    for close, high in ((109.0, 109.0), (109.98, 112.0), (110.2, 110.2)):
        W, Z = _world()
        W["c"][1, 300], W["h"][1, 300] = close, high
        assert not _run(W, Z)["LU_5"]
    W, Z = _world()                                                                 # too little traded
    _lock(W, 1, 300, 0.0998)
    W["v"][1, 300] = 4e7
    assert not _run(W, Z)["LU_5"]


def test_no_fill_when_the_next_open_is_locked():
    for o, h, l in ((115.4, 116.0, 110.0), (110.0, 110.0, 110.0)):
        W, Z = _world()
        _lock(W, 1, 300, 0.0998)
        W["o"][1, 301], W["h"][1, 301], W["l"][1, 301], W["c"][1, 301] = o, h, l, 110.0
        assert not _run(W, Z)["LU_5"]


def test_two_locks_and_twenty_percent():
    W, Z = _world()
    _lock(W, 1, 300, 0.1998)
    p = float(W["c"][1, 300])
    W["o"][1, 301], W["l"][1, 301] = p, p
    W["c"][1, 301] = W["h"][1, 301] = p * 1.0499
    for k in "ohlc":
        W[k][1, 302:] = p * 1.0499 * {"h": 1.01, "l": 0.99}.get(k, 1.0)
    tr = _run(W, Z)
    assert [t["j0"] for t in tr["LU20_5"]] == [301] and [t["j0"] for t in tr["LU2_5"]] == [302]


def test_a_long_is_trapped_in_a_down_lock():
    W, Z = _world()
    _lock(W, 1, 300, -0.0998)
    p = float(W["c"][1, 300])
    W["c"][1, 301] = W["l"][1, 301] = p * 0.90                                      # locked down again at the close
    for k in "ohlc":
        W[k][1, 302] = p * 0.81                                                     # one price, down: no sale
        W[k][1, 303:] = p * 0.80 * {"h": 1.01, "l": 0.99}.get(k, 1.0)
    (t,) = _run(W, Z)["LD_DAY"]
    assert t["j0"] == 301 and t["j1"] == 303 and abs(t["exit"] - p * 0.80 * 0.998) < 0.01


def test_move_to_the_main_board_long_halt_and_be():
    W, Z = _world(6)
    Z[1, :300] = 4                                                                  # SME until 299
    Z[2, 250:300] = 0                                                               # halted for 50 sessions
    Z[3, 300:] = 2                                                                  # into trade-to-trade
    Z[4, 280:300] = 0                                                               # 20 sessions: too short
    tr = _run(W, Z)
    for v, s, h in (("MIG_20", "S1", 20), ("MIG_60", "S1", 60), ("RESUME_20", "S2", 20), ("BEIN_20", "S3", 20)):
        (t,) = tr[v]
        assert (t["symbol"], t["j0"], t["j1"]) == (s, 301, 301 + h), v


def test_the_future_does_not_change_a_trade_and_slots_hold():
    W, Z = _world(14)
    for i in range(12):
        _lock(W, i, 300, 0.0998)
        W["v"][i, 300] = 1e8 + i
    a = _run(W, Z)["LU_5"]
    assert len(a) == R.SLOTS and [t["symbol"] for t in a][:2] == ["S11", "S10"]
    for k in "ohlc":
        W[k][:, 310:] *= 1.1
    assert [(t["symbol"], t["gross"]) for t in _run(W, Z)["LU_5"]] == [(t["symbol"], t["gross"]) for t in a]


def test_read_takes_the_first_series(tmp_path):
    h = "SYMBOL,SERIES,OPEN,HIGH,LOW,CLOSE,LAST,PREVCLOSE,TOTTRDQTY,TOTTRDVAL,TIMESTAMP,TOTALTRADES,ISIN\n"
    rows = "A,BL,9,9,9,9,9,9,1,1,x,1,INE1\nA,BE,2,3,1,2,2,2,1,50,x,1,INE1\nA,EQ,5,6,4,5,5,5,1,70,x,1,INE1\nF,EQ,1,1,1,1,1,1,1,1,x,1,INF1\n"
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("a.csv", h + rows)
    p = tmp_path / "d.zip"
    p.write_bytes(b.getvalue())
    assert R.read(str(p)) == [("A", "INE1", 1, 5.0, 6.0, 4.0, 5.0, 70.0)]
