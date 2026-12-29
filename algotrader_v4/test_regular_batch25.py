"""Tests of stratlab/regular_batch25.py on made-up prices and made-up announcements (no market data)."""
import csv
import datetime as dt
import gzip
import io
import json
import zipfile

import numpy as np

import costs
from stratlab import regular_batch25 as R

T = 420
DAYS = [str(dt.date(2020, 1, 1) + dt.timedelta(days=k)) for k in range(T)]
IDX = {d: j for j, d in enumerate(DAYS)}
Z = R.day0(DAYS)
N = 24


def _world(n=N):
    """n flat companies at 100: open = close, a range of 99-101, Rs 10 crore a day, all in EQ."""
    x = {"o": 100.0, "h": 101.0, "l": 99.0, "c": 100.0, "v": 1e8}
    return {k: np.full((n, T), v) for k, v in x.items()}


def _level(W, i, j, p):
    """Company i trades flat at p from session j on."""
    for k, f in (("o", 1.0), ("c", 1.0), ("h", 1.01), ("l", 0.99)):
        W[k][i, j:] = p * f


def _shock(W, i, e, pct):
    """Company i moves by pct during session e and stays there."""
    p = 100.0 * (1 + pct)
    _level(W, i, e + 1, p)
    W["c"][i, e], W["h"][i, e], W["l"][i, e] = p, max(101.0, p), min(99.0, p)


def _at(j, clock):
    """Minute number of 'HH:MM' on the day of session j."""
    h, m = clock.split(":")
    return int(Z[j]) + int(h) * 60 + int(m)


def _run(W, news=(), ex=(), fno=None, full=False, mute=(), be=()):
    """news: (company, session, 'HH:MM', group, order win); ex: (company, session); fno: companies in F&O (all); be: the
    (company, session) cells of the trade-for-trade series. Every company files paperwork every 50 sessions, except mute."""
    n = len(W["o"])
    names, A, G, sym, _isn, X = R.prices(DAYS, lambda d: [
        (f"S{i}", f"INE{i}", "BE" if (i, IDX[d]) in be else "EQ", *(float(W[k][i, IDX[d]]) for k in "ohlcv"), 1000.0)
        for i in range(n) if np.isfinite(W["o"][i, IDX[d]])])
    book = R.Book([(f"S{i}", f"INE{i}", _at(j, c), g, *(o or [False])) for i, j, c, g, *o in news]
                  + [(f"S{i}", f"INE{i}", _at(j, "12:00"), "P", False) for i in range(n) if i not in mute for j in range(10, T, 50)], sym, {})
    lists = R.month_lists(DAYS, A)
    members = [set(range(n)) if fno is None else set(fno)] * T
    ev, sh = R.events(DAYS, names, A, G, lists, book, {(i, int(Z[e]) // 1440) for i, e in ex})
    tr = R.run(DAYS, names, A, X, lists, ev, members)
    return (tr, sh, A, X, lists) if full else tr


def _keys(ts):
    return [(t["symbol"], t["j0"], t["j1"], t["side"]) for t in ts]


def _traded(tr):
    return {v for v, ts in tr.items() if ts}


# ── the kinds and the texts ───────────────────────────────────────────────────────────────────────────────────────────
def test_kinds_fall_into_their_groups():
    for group, kinds in {
        "Q": ("Price movement", "Spurt in Volume", " spurt  in price ", "Price & Volume movement"),
        "R": ("Financial Result Updates", "Outcome of Board Meeting", "Outcome of meeting", "Results Update, Quarter ended, "
              "30-JUN-2012 (Standalone)", "Integrated Filing- Financial", "Limited Review Report", "Results/Dividend", "Results",
              "Declaration for audit reports with unmodified opinion(s)", "Publish Audited Results", "Un-audited Financial Results",
              "Reasons for Delayed/Non-submission of Financial Results"),
        "N": ("Press Release", "Press Release (Revised)", "News Verification", "News Clarification", "Acquisition", "Dividend",
              "Rumour Verification - Regulation 30(11)", "Bagging/Receiving of orders/contracts", "Buyback", "Bonus", "Stock split",
              "Open Offer", "Qualified Institutional Placement", "Monthly Business Updates",
              "Corporate Insolvency Resolution Process", "CIRP - others", "Defaults on Payment of Interest/Principal", "Agreements",
              "Disclosure of material issue", "Capacity addition", "Product launch", "Strikes/Lockouts/Disturbances", "Demerger",
              "Commencement of commercial production/operations", "Memorandum of Understanding/Agreements", "Share Split"),
        "P": ("Copy of Newspaper Publication", "Newspaper Advertisements", "Trading Window", "Loss of Share Certificates",
              "Shareholders meeting", "Analysts/Institutional Investor Meet/Con. Call Updates", "Record Date", "Book Closure",
              "Disclosure under SEBI Takeover Regulations", "Certificate under SEBI (Depositories and Participants) Regulations, "
              "2018", "Clarification", "Clarification - Financial Results", "Reply to Clarification- Financial results",
              "Reply to Clarification Sought", "Allotment of Securities", "ESOP/ESOS/ESPS", "Related Party Transactions",
              "Post Buyback Public Announcement", "Daily Buy Back of securities", "Date of payment of dividend", "Address Change",
              "Appointment of Company Secretary/Compliance Officer", "Integrated Filing- Governance", "Postal Ballot",
              "Annual General Meeting Updates", "Interest Rates Updates", "Statement of deviation(s) or variation(s) under Reg. 32",
              "Update-Acquisition/Scheme/Sale/Disposal/Reg30-XBRL", "Withdrawal of Rights Issue", "Issue of Securities"),
        "S": ("Updates", "General Updates", "General updates", "Investor Presentation", "Credit Rating", "Resignation",
              "Appointment", "Change in Director(s)", "Change in Management", "Action(s) taken or orders passed", "Demise",
              "Committee Meeting Updates", "Outcome of committee meeting", "Pendency of Litigation(s)/dispute(s) or the outcome "
              "impacting the Company", "Change in Directors/ Key Managerial Personnel/ Auditor/ Compliance Officer/ Share Transfer "
              "Agent", "a kind nobody has seen", "", None)}.items():
        for k in kinds:
            assert R.kind_class(k) == group, (k, R.kind_class(k), group)


def test_order_wins_are_told_from_other_orders():
    yes = (("Press Release", 'a press release dated July 18, 2014, titled "KEC International wins orders of Rs. 246 crore".'),
           ("Updates", "Ashoka Buildcon Limited has informed the Exchange that the Company has received Letters of Intent (LOIs) from DVVNL"),
           ("General Updates", "Arfin India Limited has informed the Exchange about receiving the supply order"),
           ("Press Release", 'titled "New Export Order worth Rs. 1140 Crores".'),
           ("Updates", "Disclosure pursuant to Regulation 30 of SEBI (Listing Obligations and Disclosure Requirements) Regulations, 2015 "
                       "Receipt of Letter of Acceptance for Construction of Road Over Bridge"),
           ("Updates", "Marine Electricals has informed regarding 'Receipt of orders amounting to total of Rs. 227 million (exclusive GST)'"),
           ("Updates", "Reg 30 of SEBI LODR- HIRECT secured orders of Rs. 51.81 crores in September 2020"),
           ("Bagging/Receiving of orders/contracts", "ABC Limited has informed the Exchange"), ("Bagging orders/contract", ""))
    no = (("Updates", "Zydus Wellness Limited has informed the Exchange regarding 'Receipt of Order under CGST Act'."),
          ("Updates", "Aries Agro Limited has informed the Exchange regarding 'Receipt of Income Tax Order and Demand Notice'."),
          ("Updates", "We have now received order from Chennai High Court - which has dismissed our appeal"),
          ("General Updates", "Receipt of Copy of Order of Scheme of Arrangement Obtained from the Hon'ble NCLT, Chennai Bench"),
          ("Updates", "the Company has received an adjudication order from SEBI, imposing a penalty of Rs. 55 Lacs"),
          ("Updates", "Moil Limited has received Government of India letter extending the additional charge of the post of Director by order"),
          ("Credit Rating", "wins orders of Rs. 246 crore"), ("Awarding of order(s)/contract(s)", "awarded a contract worth Rs 5 crore"),
          ("Press Release", 'titled "Record revenue in the quarter"'), ("Updates", None), (None, "wins order"))
    for k, t in yes:
        assert R.is_order(k, t), (k, t)
    for k, t in no:
        assert not R.is_order(k, t), (k, t)


# ── the files ─────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_minute_reads_the_exchanges_stamps():
    a = R.minute("15-Dec-2026 23:56:50")
    assert a == dt.date(2026, 12, 15).toordinal() * 1440 + 23 * 60 + 56 and R.minute("16-dec-2026") - a == 4
    assert all(R.minute(x) is None for x in ("", None, "-", "2026-12-15 10:00", "15-Foo-2026 10:00"))


def _gz(path, rows):
    with gzip.open(path, "wb") as f:
        f.write(json.dumps(rows).encode())


def test_the_feeds_files(tmp_path):
    for d in ("ann", "bm", "ca"):
        (tmp_path / d).mkdir()
    _gz(tmp_path / "ann" / "2020-01.json.gz", [
        {"an_dt": "02-Jan-2020 16:10:00", "desc": "Press Release", "symbol": "AAA", "sm_isin": "INE1", "attchmntText": "AAA wins order worth Rs 5 crore",
         "exchdisstime": "02-Jan-2020 16:11:07"},
        {"an_dt": "02-Jan-2020 17:00:00", "desc": "Acquisition", "symbol": "AAA", "sm_isin": "INE1", "attchmntText": "", "exchdisstime": "04-Jan-2020 10:00:00"},
        {"an_dt": "-", "desc": "Press Release", "symbol": "AAA", "sm_isin": "INE1", "attchmntText": ""}])
    _gz(tmp_path / "ann" / "2020-02.json.gz", {"data": [
        {"an_dt": "03-Feb-2020 09:10:00", "desc": "Trading Window", "symbol": None, "sm_isin": "INE2", "attchmntText": None}]})
    (tmp_path / "ann" / "log.txt").write_text("no feed file")
    assert list(R.filings(str(tmp_path / "ann"))) == [("AAA", "INE1", R.minute("02-Jan-2020 16:11"), "N", True),
                                                      ("AAA", "INE1", R.minute("02-Jan-2020 17:00"), "S", False),       # published two days
                                                      ("AAA", "INE1", R.minute("04-Jan-2020 10:00"), "N", False),       # later
                                                      ("", "INE2", R.minute("03-Feb-2020 09:10"), "P", False)]
    _gz(tmp_path / "bm" / "2020-01.json.gz", [
        {"bm_symbol": "AAA", "sm_isin": "INE1", "bm_purpose": "Bonus", "bm_desc": "to consider a bonus issue", "bm_timestamp": "02-Jan-2020 18:00:00"},
        {"bm_symbol": "AAA", "sm_isin": "INE1", "bm_purpose": "Results/Dividend", "bm_desc": "accounts", "bm_timestamp": "02-Jan-2020 18:00:00", "bm_date": "15-Jan-2020"},
        {"bm_symbol": "AAA", "sm_isin": "INE1", "bm_purpose": "Interim Dividend", "bm_desc": "a dividend", "bm_timestamp": "02-Jan-2020 18:00:00", "bm_date": "16-Jan-2020"},
        {"bm_symbol": "BBB", "sm_isin": "INE2", "bm_purpose": "Board Meeting Intimation", "bm_desc": "Raising funds by way of QIP", "bm_timestamp": None}])
    assert list(R.notices(str(tmp_path / "bm"))) == [("AAA", "INE1", R.minute("02-Jan-2020 18:00"), "N", False),
                                                     ("AAA", "INE1", R.minute("15-Jan-2020 12:00"), "R", False)]
    _gz(tmp_path / "ca" / "2020-01.json.gz", [{"symbol": "AAA", "isin": "INE1", "exDate": "05-Jan-2020", "subject": "Dividend"},
                                              {"symbol": "AAA", "isin": "INE1", "exDate": "-", "subject": "Dividend"}])
    assert list(R.ex_dates(str(tmp_path / "ca"))) == [("AAA", "INE1", dt.date(2020, 1, 5).toordinal())]


def test_book_finds_the_company_by_symbol_then_isin():
    b = R.Book([("NEW", "X", 10, "N", False), ("GONE", "INE7", 20, "N", True), ("??", "??", 5, "R", False), ("NEW", "X", 4, "N", False)],
               {"OLD": 3, "NEW": 3}, {"INE7": 7})
    assert dict(b.counts) == {"N": 3, "O": 1, "*": 3, "no_company": 1}
    assert b.any("N", 3, 4, 5) and b.any("N", 3, 10, 11) and not b.any("N", 3, 5, 10) and not b.any("R", 3, 0, 99)
    assert sorted(b.of("N")) == [(3, 4), (3, 10), (7, 20)] and list(b.of("O")) == [(7, 20)]


def _zip(path, rows, new):
    head = ["TckrSymb", "SctySrs", "ISIN", "OpnPric", "TtlTrfVal", "TtlTradgVol"] if new else \
        ["SYMBOL", "SERIES", "ISIN", "OPEN", "TOTTRDVAL", "TOTTRDQTY"]
    s = io.StringIO()
    w = csv.writer(s)
    w.writerows([head] + rows)
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("x.csv", s.getvalue())


def test_the_average_price_of_a_session(tmp_path):
    for new in (False, True):
        _zip(tmp_path / "a.zip", [["AAA", "EQ", "INE1", 100, 10200, 100], ["BBB", "BE", "INE2", 100, 1, 1], ["CCC", "EQ", "INE3", 5, 0, 0]], new)
        assert R.quantities(str(tmp_path / "a.zip")) == {"AAA": 1.02}
    t = {"entry_date": "2020-01-02", "co": 1, "side": 1, "entry": 100.0, "qty": 10, "net": 50.0}
    rep = R.average_entry([t, {**t, "side": -1, "entry_date": "2020-01-03"}, {**t, "co": 9}], {"AAA": 1}, lambda d: {"AAA": 1.02, "ZZZ": 3.0}, "2020-01-03")
    assert rep == {"net": 100, "final": 70, "no_price": 1}           # 2 % worse for the buy: -20, better for the short: +20


# ── the classes ───────────────────────────────────────────────────────────────────────────────────────────────────────
def _label(*news):
    b = R.Book([("S", "I", _at(j, c), g, False) for j, c, g in ((250, "12:00", "P"), *news)], {"S": 0}, {})
    return R.label(b, 0, Z, 300)


def test_silence_only_counts_from_a_company_that_files():
    """Some shares are only permitted to trade: their company never files with this exchange."""
    for j, c, want in ((181, "09:00", "none"), (181, "08:59", "unclear"), (301, "08:59", "none"), (301, "09:00", "unclear")):
        assert R.label(R.Book([("S", "I", _at(j, c), "P", False)], {"S": 0}, {}), 0, Z, 300) == want, (j, c)
    W = _world()
    _shock(W, 4, 299, -0.09)
    assert _traded(_run(W)) == {"NONE_DN_DAY", "NONE_DN_5", "NONE_DN_20"} and not _traded(_run(W, mute=(4,)))


def test_the_windows_of_the_classes():
    assert _label() == _label((300, "11:00", "P"), (300, "15:00", "Q")) == "none"
    for w in ((299, "15:31"), (300, "08:00"), (300, "15:30")):
        assert _label((*w, "N")) == "news", w
    for w in ((299, "00:00"), (299, "15:30"), (300, "15:31"), (301, "08:59")):
        assert _label((*w, "N")) == "unclear", w
        assert _label((*w, "S")) == "unclear", w
        assert _label((*w, "R"), (300, "11:00", "N")) == "results", w
    assert _label((300, "11:00", "S"), (300, "12:00", "N")) == "news"
    for w in ((298, "23:59"), (301, "09:00")):
        assert _label((*w, "N"), (*w, "S"), (*w, "R")) == "none", w


def test_a_shock_is_measured_against_the_list():
    W = _world()
    _shock(W, 1, 299, 0.08)
    _shock(W, 2, 299, -0.08)
    _shock(W, 3, 299, 0.06)
    _tr, sh, *_ = _run(W, full=True)
    assert [(i, round(x, 4), c) for i, x, c in sh[300]] == [(1, 0.08, "none"), (2, -0.08, "none")]
    assert not any(v for j, v in sh.items() if j != 300)
    W = _world()
    for i in range(N):
        _shock(W, i, 299, -0.09 if i else 0.0)                       # everybody falls 9 %, one share does not
    _tr, sh, *_ = _run(W, full=True)
    assert [(i, round(x, 4)) for i, x, _c in sh[300]] == [(0, 0.09)]


def test_no_shock_on_a_split_an_ex_date_or_beyond_the_limit():
    W = _world()
    _level(W, 1, 299, 50.0)                                          # opens at half the last close: a split, and 10 % up
    _level(W, 1, 300, 55.0)                                          # on the same day
    W["c"][1, 299] = W["h"][1, 299] = 55.0
    _shock(W, 2, 299, 0.45)                                          # more than 40 % in a day
    _shock(W, 3, 299, -0.08)
    assert not _run(W, ex=[(3, 299)], full=True)[1][300]
    assert [i for i, *_ in _run(W, ex=[(3, 300), (4, 299)], full=True)[1][300]] == [3]


# ── the rules ─────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_fourteen_rules_and_the_trial_count():
    assert R.N_STUDY == 14 == len(set(R.VARIANTS)) and R.N_LAB == 351099
    assert {h for _e, _s, h, _f in R.RULES.values()} == {"day", 5, 20} == set(R.SLOTS)
    assert all(only for _e, side, _h, only in R.RULES.values() if side < 0)      # shorts only in F&O shares
    assert not any(only for _e, side, _h, only in R.RULES.values() if side > 0)


def test_which_rules_trade_which_shock():
    W, news = _world(), [(1, 299, "11:00", "N"), (2, 299, "11:00", "N")]
    _shock(W, 1, 299, 0.08)
    _shock(W, 2, 299, -0.08)
    _shock(W, 3, 299, 0.09)
    _shock(W, 4, 299, -0.09)
    tr = _run(W, news)
    assert {v: _keys(ts) for v, ts in tr.items() if ts} == {
        "NEWS_UP_DAY": [("S1", 300, 300, 1)], "NEWS_UP_5": [("S1", 300, 305, 1)], "NEWS_UP_20": [("S1", 300, 320, 1)],
        "NEWS_DN_DAY_S": [("S2", 300, 300, -1)], "NEWS_DN_5_S": [("S2", 300, 305, -1)],
        "NONE_UP_DAY": [("S3", 300, 300, -1)], "NONE_UP_5_S": [("S3", 300, 305, -1)],
        "NONE_DN_DAY": [("S4", 300, 300, 1)], "NONE_DN_5": [("S4", 300, 305, 1)], "NONE_DN_20": [("S4", 300, 320, 1)]}
    assert not _traded(_run(W, [(i, 299, "12:00", "R") for i in range(1, 5)]))   # results: another study
    assert _traded(_run(W, news, fno=())) == {
        "NEWS_UP_DAY", "NEWS_UP_5", "NEWS_UP_20", "NONE_DN_DAY", "NONE_DN_5", "NONE_DN_20"}


def test_costs_and_slippage_of_each_side():
    W = _world()
    _shock(W, 3, 299, 0.09)
    _shock(W, 4, 299, -0.09)
    tr = _run(W)
    (a,), (b,), (c,), (d,) = (tr[v] for v in ("NONE_UP_DAY", "NONE_UP_5_S", "NONE_DN_DAY", "NONE_DN_5"))
    for t, p, slip, kind in ((a, 109.0, 0.0010, "equity_mis"), (b, 109.0, 0.0010, "future"), (c, 91.0, 0.0015, "equity_mis"), (d, 91.0, 0.0015, "equity_cnc")):
        assert abs(t["entry"] - p * (1 + t["side"] * slip)) < 1e-3 and abs(t["exit"] - p * (1 - t["side"] * slip)) < 1e-3
        buy, sell = (t["entry"], t["exit"]) if t["side"] > 0 else (t["exit"], t["entry"])
        cost = costs.round_trip_cost(buy * t["qty"], sell * t["qty"], kind)
        assert abs(t["gross"] - cost - t.get("net_raw", t["net"])) < 0.02 and t["qty"] == int(1e5 // p)
    assert "net_raw" in d and not any("net_raw" in t for t in (a, b, c))         # only a held buy is judged against the list


def test_in_at_the_open_out_at_the_close_or_a_later_open():
    W = _world()
    W["o"][1, 300], W["c"][1, 300], W["o"][1, 305], W["c"][1, 305] = 99.5, 100.5, 101.0, 99.2
    tr = _run(W, [(1, 299, "21:00", "N", [True])])
    for v, out in (("ORDER_DAY", 100.5), ("ORDER_5", 101.0)):
        (t,) = tr[v]
        assert abs(t["entry"] - 99.5 * 1.0015) < 1e-3 and abs(t["exit"] - out * 0.9985) < 1e-3, v


def test_a_held_buy_is_judged_against_the_list():
    W = _world()
    _shock(W, 4, 299, -0.09)
    for i in range(N):
        _level(W, i, 302, float(W["o"][i, 302]) * 1.01)              # everybody opens 1 % higher from session 302
    (t,) = _run(W)["NONE_DN_5"]
    assert t["net_raw"] > 0 > t["net"] and abs(t["net_raw"] - t["net"] - 0.01 * 91.0 * t["qty"]) < 1.0


def test_the_exchanges_letter():
    W = _world()
    _level(W, 1, 297, 105.0)                                         # up 5 % within the last five sessions
    _level(W, 2, 297, 95.0)
    for when, j in (((299, "09:00"), 300), ((299, "18:00"), 300), ((300, "08:59"), 300), ((300, "09:00"), 301)):
        tr = _run(W, [(1, *when, "Q"), (2, *when, "Q"), (3, *when, "Q")])
        assert {v: _keys(ts) for v, ts in tr.items() if ts} == {"QUERY_DN_5": [("S2", j, j + 5, 1)]}, when      # only after a fall
    assert not _traded(_run(W, [(2, 299, "18:00", "Q"), (2, 299, "12:00", "R")]))
    W["c"][2, 300], W["c"][3, 300] = 120.0, 80.0                     # the session of the entry itself decides nothing
    assert _keys(_run(W, [(2, 299, "18:00", "Q"), (3, 299, "18:00", "Q")])["QUERY_DN_5"]) == [("S2", 300, 305, 1)]


def test_an_order_win_is_bought_at_the_first_open():
    W = _world()
    for when, j in (((299, "09:00"), 300), ((299, "21:00"), 300), ((300, "08:59"), 300), ((300, "11:00"), 301)):
        tr = _run(W, [(1, *when, "N", [True]), (2, *when, "N")])
        assert {v: _keys(ts) for v, ts in tr.items() if ts} == {
            "ORDER_DAY": [("S1", j, j, 1)], "ORDER_5": [("S1", j, j + 5, 1)], "ORDER_20": [("S1", j, j + 20, 1)]}, when
    order = (1, 299, "21:00", "N", [True])
    assert not _traded(_run(W, [order, (1, 299, "09:00", "R")]))     # results in the same hours
    assert _traded(_run(W, [order, (1, 299, "08:59", "R")])) and _traded(_run(W, [order, (1, 300, "09:00", "R")]))
    assert len(_run(W, [order, (1, 299, "22:00", "N", [True])])["ORDER_DAY"]) == 1


def test_a_filing_of_a_company_outside_the_list_is_not_traded():
    W = _world(R.RANKS + 1)
    W["v"][0, :] = 1.0                                               # the smallest of 501 companies
    for i in (0, 7):
        _level(W, i, 297, 95.0)
    tr = _run(W, [(i, 299, "21:00", "N", [True]) for i in (0, 7)] + [(i, 299, "18:00", "Q") for i in (0, 7)])
    assert _keys(tr["ORDER_DAY"]) == [("S7", 300, 300, 1)] and _keys(tr["QUERY_DN_5"]) == [("S7", 300, 305, 1)]


def test_slots_and_the_order_of_picks():
    W = _world(70)                                                   # fewer than half of the list move: its median stays 0
    for i in range(30):
        _shock(W, i, 299, -(0.08 + i / 1000))
    tr = _run(W)
    assert [t["symbol"] for t in tr["NONE_DN_DAY"]] == [f"S{i}" for i in range(29, 19, -1)]     # the ten largest
    assert [t["symbol"] for t in tr["NONE_DN_5"]] == [f"S{i}" for i in range(29, 9, -1)] and len(tr["NONE_DN_20"]) == 20
    W = _world(60)
    for i in range(30):
        W["v"][i, 299] = (i + 1) * 1e7
    tr = _run(W, [(i, 299, "21:00", "N", [True]) for i in range(30)])
    assert [t["symbol"] for t in tr["ORDER_DAY"]] == [f"S{i}" for i in range(29, 19, -1)]


def test_one_position_a_company_and_free_slots_after_the_exit():
    W = _world()
    tr = _run(W, [(1, j, "21:00", "N", [True]) for j in (299, 301, 304)])
    assert [t["j0"] for t in tr["ORDER_DAY"]] == [300, 302, 305]
    assert [(t["j0"], t["j1"]) for t in tr["ORDER_5"]] == [(300, 305), (305, 310)] and len(tr["ORDER_20"]) == 1


def test_price_bands():
    W, order = _world(), [(1, 299, "21:00", "N", [True])]
    for k in "ohlc":
        W[k][1, 300] = 105.0                                         # one price all day, 5 % up: nobody sells
    assert not _traded(_run(W, order))
    W = _world()
    for k in "ohlc":
        W[k][1, 300], W[k][1, 305] = 95.0, 95.0                      # locked down on the day of the entry and of the exit
    tr = _run(W, order)
    (d,), (h,) = tr["ORDER_DAY"], tr["ORDER_5"]
    assert (d["j0"], d["j1"]) == (300, 301) and (h["j0"], h["j1"]) == (300, 306)
    W = _world()
    for k in "ohlc":
        W[k][1, 300] = 100.0                                         # one price without a move: no lock
    assert _keys(_run(W, order)["ORDER_DAY"]) == [("S1", 300, 300, 1)]


def test_a_share_moved_to_the_other_series_is_sold_there():
    W, order = _world(), [(1, 299, "21:00", "N", [True])]
    _level(W, 1, 290, 50.0)                                          # a split before: the panel's prices are twice the real ones
    _level(W, 1, 304, 52.0)
    be = [(1, j) for j in range(303, T)]
    (t,), (u,) = (_run(W, order, be=be)[v] for v in ("ORDER_5", "ORDER_20"))
    assert (t["j1"], u["j1"], t["gone"], u["gone"]) == (305, 320, False, False)
    assert abs(t["exit"] / t["entry"] - 1.04 * 0.9985 / 1.0015) < 1e-4
    for k in "ohlc":
        W[k][1, 305] = 49.4                                          # locked at the lower band there: sold one session later
    assert [t["j1"] for t in _run(W, order, be=be)["ORDER_5"]] == [306]
    assert not _run(W, order + [(1, 303, "21:00", "N", [True])], be=be)["ORDER_DAY"][1:]     # and nothing is bought there


def test_a_share_that_vanishes_is_booked_at_half_its_last_price():
    W, order = _world(), [(1, 299, "21:00", "N", [True])]
    for k in "ohlcv":
        W[k][1, 303:] = np.nan
    (t,) = _run(W, order)["ORDER_5"]
    assert t["gone"] and abs(t["exit"] - 50.0 * 0.9985) < 1e-3 and not _run(W, order)["ORDER_DAY"][0]["gone"]


def test_the_futures_list_is_the_latest_one_before_the_session():
    files = {DAYS[3]: {"AAA": 1, "BBB": 1, "NOPRICE": 1}, DAYS[6]: {"BBB": 1}, DAYS[8]: None}
    m = R.members(DAYS[:10], {"AAA": 0, "BBB": 1}, files.get)
    assert m == [set()] * 4 + [{0, 1}] * 3 + [{1}] * 3               # session 4 is the first that knows session 3's file


def test_a_rule_knows_nothing_after_nine_oclock_of_its_session():
    W, news = _world(), [(1, 299, "11:00", "N"), (2, 299, "11:00", "N"), (5, 299, "21:00", "N", [True]), (6, 299, "18:00", "Q")]
    for i, x in ((1, 0.08), (2, -0.08), (3, 0.09), (4, -0.09)):
        _shock(W, i, 299, x)
    _level(W, 6, 298, 96.0)
    a = _run(W, news)
    V = {k: v.copy() for k, v in W.items()}
    rng = np.random.default_rng(1)
    for k in "hlcv":
        V[k][:, 300] *= rng.uniform(0.9, 1.1, N)                     # the session itself, apart from its open
    for k in "ohlcv":
        V[k][:, 301:] *= rng.uniform(0.9, 1.1, (N, 1))
    b = _run(V, news + [(i, 300, "09:00", g, [True]) for i in range(N) for g in "RNSQ"])
    for v in R.VARIANTS:
        assert [(t["symbol"], t["side"], t["entry"]) for t in a[v] if t["j0"] <= 300] == \
            [(t["symbol"], t["side"], t["entry"]) for t in b[v] if t["j0"] <= 300], v
    assert _traded(a) == set(R.VARIANTS)


# ── the reports ───────────────────────────────────────────────────────────────────────────────────────────────────────
def test_describe_measures_the_stages():
    W = _world()
    _shock(W, 4, 299, -0.10)                                         # 90 at the close of 299
    W["o"][4, 300], W["c"][4, 300] = 91.8, 94.554                    # +2 % overnight, +3 % on the day
    _level(W, 4, 301, 90.0)
    _level(W, 4, 303, 93.0)                                          # in two steps, neither of them a shock
    _level(W, 4, 305, 96.39)                                         # 5 % above the open of 300
    k = (N - 1) / N                                                  # the share itself is one of the 24 of the list ...
    for be, after5 in (((), 5 * k), ([(4, 305)], 5 - 100 * (93 / 91.8 - 1) / N)):      # ... but not in the other series
        _tr, sh, A, X, lists = _run(W, full=True, be=be)
        out = R.describe(DAYS, A, X, lists, sh, DAYS[350])
        assert set(out) == {"none_dn"} and out["none_dn"]["final"]["events"] == 0 and out["none_dn"]["all"]["events"] == 1
        got = out["none_dn"]["all"]
        assert abs(got["night"] - 2 * k) < 0.01 and abs(got["day"] - 3 * k) < 0.01 and abs(got["5"] - after5) < 0.01, got


def test_open_check_reads_the_days_range():
    W, order = _world(), [(1, 299, "21:00", "N", [True])]
    W["l"][1, 300] = 100.0                                           # the open is the low of the day: the best price for a buy
    W["c"][1, 300] = W["h"][1, 300] = 102.0
    _level(W, 1, 301, 102.0)
    tr, _sh, A, _x, _lists = _run(W, order, full=True)
    rep, (t,) = R.open_check(tr["ORDER_DAY"], A, DAYS[350]), tr["ORDER_DAY"]
    assert rep["all"]["trades"] == 1 == rep["open_best"]["trades"] and rep["final"]["trades"] == 0
    assert abs(rep["worse_entry"]["0.5%"]["all"]["net"] - (t["net"] - 100.0 * t["qty"] * 0.005)) < 0.02


def test_the_whole_study_runs_on_made_up_files(tmp_path, capsys):
    prices, feeds = tmp_path / "cm", tmp_path / "f"
    for d in (prices, feeds, *(feeds / x for x in ("ann", "bm", "ca", "oi"))):
        d.mkdir()
    W = _world(6)
    _shock(W, 1, 290, 0.10)
    for d in DAYS[:330]:
        j = IDX[d]
        s = io.StringIO()
        w = csv.writer(s)
        w.writerow("SYMBOL SERIES OPEN HIGH LOW CLOSE TOTTRDQTY TOTTRDVAL TOTALTRADES ISIN".split())
        w.writerows([f"S{i}", "EQ", *(W[k][i, j] for k in "ohlc"), 1e6, W["v"][i, j], 10, f"INE{i}"] for i in range(6))
        with zipfile.ZipFile(prices / f"{d}.zip", "w") as z:
            z.writestr("x.csv", s.getvalue())
    stamp = dt.date.fromisoformat(DAYS[290]).strftime("%d-%b-%Y")
    _gz(feeds / "ann" / "a.json.gz", [{"an_dt": f"{stamp} 11:00:00", "desc": "Press Release", "symbol": "S1", "sm_isin": "INE1", "attchmntText": "x"},
                                      {"an_dt": f"{stamp} 19:00:00", "desc": "Updates", "symbol": "RENAMED", "sm_isin": "INE2", "attchmntText": "bags order worth Rs 9 crore"}])
    _gz(feeds / "bm" / "a.json.gz", [])
    _gz(feeds / "ca" / "a.json.gz", [])
    out = tmp_path / "r.json"
    assert R.main([str(prices), str(feeds), "--out", str(out)]) == 0
    capsys.readouterr()
    got = json.loads(out.read_text())
    assert got["report"]["counts"]["shocks"] == {"news_up": 1} and got["report"]["counts"]["events"]["order"] == 1
    assert [t["symbol"] for t in got["trades"]["NEWS_UP_5"]] == ["S1"] and [t["symbol"] for t in got["trades"]["ORDER_5"]] == ["S2"]
    assert got["report"]["n_trials"] == 351113 and got["report"]["add"] == []
