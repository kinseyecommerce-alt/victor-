"""
stratlab/regular_batch25.py - regular batch 25 (daily search, 29 Dec 2026; owner 25 Dec 2026: "Continually find new like
this"): BIG ONE-DAY MOVES WITH AND WITHOUT COMPANY NEWS, and ORDER WINS. Research only: nothing here trades.

WHY     published evidence elsewhere: after a big one-day move that comes with public news the price drifts on, after one without
        news it turns back (Chan 2003, Journal of Financial Economics; Savor 2012, same journal; Drienko and Sault 2011 / 2013 on
        the Australian exchange's price queries). Regular batch 16 tested big one-day moves on NSE WITHOUT knowing whether there
        was news: about zero before costs. Nobody was found who split them by news on NSE's daily data. The information is new
        here: no earlier study and no builder block read the exchange's whole announcement feed.
DATA    regular_batch21's price panel (NSE daily files from 2012-01, EQ prices, splits removed); the exchange's public feeds of
        company announcements (kind, text, time of publication), board-meeting notices and corporate actions, one file a month
        from 2012-01; membership of the F&O segment from the exchange's combined open-interest file of every second Wednesday
        (the latest file dated on or before the session of the move). An announcement carries the company's symbol of today:
        it is matched through every symbol the company ever had, then through its ISIN. The feed still holds the companies that
        have left the exchange since (checked on the 500 most traded shares of early 2012: 491 found at once, the others had been
        renamed or did not file with NSE). A filing counts from the time it was published where the feed has that time (from
        2020-21 on; later by more than an hour in under 1 % of the rows, and those leave an S mark at their first time too).
KINDS   every announcement has a kind, sorted by kind_class into five groups. The table was written from the names of the 468
        kinds and samples of their texts, before any price was read:
          R  results: financial results, the outcome of a board meeting, audit reports; also the day of a board meeting that
             was called for results
          N  news: press releases, media reports the exchange asked about, deals, orders, capital raising, buybacks, dividends,
             monthly sales, plants, licences, insolvency, defaults, "material issue"; also a board-meeting notice whose purpose
             is a bonus, split, buyback, fund raising, merger or the like
          Q  the exchange's own letter about a jump in the price or the volume
          P  paperwork: newspaper copies, meetings of shareholders, trading window, share certificates, registrar, record dates,
             notices and transcripts of investor calls, ownership disclosures, allotments ...
          S  unclear: everything else ("Updates", ratings, resignations, presentations, small orders of authorities ...)
        An ORDER WIN is a filing of the kind for received orders (2022, 2024 on), or a press release / update / agreement whose
        text says that the company won, bagged, secured or received an order or a contract (is_order; orders of courts, tax
        offices and regulators are none).
LIST    ranks 1-500 by the value traded in the last 126 sessions, rebuilt monthly from the past only
        (regular_momrot_pit.the_list).
SHOCK   session e, for a LIST share: r = close(e) / close(e-1) - 1, x = r minus the LIST's median r of that session; a shock has
        |x| >= 7 % (batch 16's size) and |r| <= 40 %. None on a session whose overnight ratio is outside +-20 % (split, bonus,
        demerger) or that is an ex-date of the share. UP / DN = the sign of x.
        Its class, from filings alone (all known before the open of j = e+1, the session of the entry):
          RESULTS  an R filing from 00:00 of the day of e-1 until 09:00 of j: left out (drift after results is another study)
          NEWS     else an N filing after 15:30 of e-1 and not after 15:30 of e
          NONE     else no N and no S filing from 00:00 of the day of e-1 until 09:00 of j, by a company that filed something
                   within the 120 days before (some shares are only permitted to trade and never file with NSE)
          UNCLEAR  the rest: left out
QUERY   the exchange's letter (Q) after 09:00 of j-1 and before 09:00 of j, no R filing in the same hours, share in the LIST,
        close(j-1) below close(j-6). The mirror, a short after a rise, was dropped before the freeze: only 149 letters since
        2013 went to companies whose share had futures that day.
ORDER   an order win after 09:00 of j-1 and before 09:00 of j, no R filing in the same hours, share in the LIST.
PRE-REGISTERED (fixed in this file and committed before any result was computed; do not tune to results). Rs 1 lakh a trade,
entry at the open of j. The direction of every rule is the one of the literature. Shorts only in F&O shares. At most 10
positions a day rule, 20 a held rule, one a company; the largest |x| first (QUERY, ORDER: the larger traded value of j-1), then
the name.
     NEWS_UP_DAY   up shock with news: buy, out at the close of j (MIS)
     NEWS_UP_5     the same, hold 5                           NEWS_UP_20    the same, hold 20
     NEWS_DN_DAY_S down shock with news: short, out at the close of j (MIS)
     NEWS_DN_5_S   the same: short the future, hold 5
     NONE_DN_DAY   down shock without news: buy, out at the close of j (MIS)
     NONE_DN_5     the same, hold 5                           NONE_DN_20    the same, hold 20
     NONE_UP_DAY   up shock without news: short, out at the close of j (MIS)
     NONE_UP_5_S   the same: short the future, hold 5
     QUERY_DN_5    the exchange asked after a fall: buy, hold 5
     ORDER_DAY     order win: buy, out at the close of j (MIS)
     ORDER_5       order win: buy, hold 5                     ORDER_20      the same, hold 20
   => N_STUDY = 14.  "Hold h" = out at the open of j+h. Slippage 0.15 % a side for buys (ranks 1-500, as batches 16 and 22), 0.10 %
      for shorts in F&O shares. The cash price stands in for the stock future (futures costs).
LOCKS   a session with one single price 1.5 % or more above (below) the last close is locked at its price band: a buy does not
        fill at an upper lock; a held share is sold at the first open that is not a lower lock, within 21 sessions; a day trade
        in a share locked down all day is sold that way too. A share moved to the trade-for-trade series (BE) in the meantime
        is sold there. No open left (suspended, merged): regular_batch21.leave's penalty, a buy gets half the last close; the
        report counts these trades (`gone`).
JUDGE   day rules and shorts: raw net. Held buys: excess over the equal-weight LIST for the same money and opens. As batches 17,
        21 and 23: regular_options.judge (DISCOVERY = first 70 %, both halves > 0, PF >= 1.15, >= 150 trades), one FINAL look, DSR
        at N = 351,099 + 14.
ADD     screen; FINAL net > 0, PF >= 1.10; half the years positive; FINAL > 0 with doubled slippage, without its 3 best trades and
        in raw net.
OPEN    every rule enters at the day's opening price, so for every rule that passes the screen the standing check is part of the
        report: the share of trades and profit from days whose open was the best price of the day, the result with entries 0.1 /
        0.2 / 0.3 / 0.5 % worse, and the result with the entry at the session's average price (value / quantity).
DESCRIBE the average move of the LIST's shocks by class and direction (overnight, open to close of j, next 5 and 20 sessions, over
        the LIST), without costs, slots or the F&O condition. It explains the result and is no rule.
KNOWN LIMITS  the feed holds what companies filed with NSE, not the press: a move explained only by newspapers, a peer or a rule of
        the government counts as "no news"; kinds changed their names over the years, most of all in 2022-24; a filing of a
        company without any price row is counted (`no_company`), not used; the opening price may not be available for Rs 1 lakh; a
        cash short needs the share to be allowed for MIS that day; a stock future is a lot of Rs 5-10 lakh; dividends are not
        added to held positions.

    cd algotrader_v4
    python -m stratlab.regular_batch25 <dir of bhavcopy zips> <dir with ann/ bm/ ca/ oi/> [--out report.json]
"""
from __future__ import annotations

import csv
import datetime as dt
import gzip
import io
import json
import os
import re
import sys
import zipfile
from collections import Counter

import numpy as np

from . import regular_batch2 as B2
from . import regular_batch5_open as B5O
from . import regular_batch14 as B14
from . import regular_batch17 as B17
from . import regular_batch21 as RB21
from . import regular_batch23 as RB23
from . import regular_momrot_pit as P
from . import regular_options as RO

N_LAB = 351099
#        rule: (event, side, hold: "day" or sessions, only F&O shares)
RULES = {"NEWS_UP_DAY": ("news_up", 1, "day", False), "NEWS_UP_5": ("news_up", 1, 5, False),
         "NEWS_UP_20": ("news_up", 1, 20, False),
         "NEWS_DN_DAY_S": ("news_dn", -1, "day", True), "NEWS_DN_5_S": ("news_dn", -1, 5, True),
         "NONE_DN_DAY": ("none_dn", 1, "day", False), "NONE_DN_5": ("none_dn", 1, 5, False),
         "NONE_DN_20": ("none_dn", 1, 20, False),
         "NONE_UP_DAY": ("none_up", -1, "day", True), "NONE_UP_5_S": ("none_up", -1, 5, True),
         "QUERY_DN_5": ("query_dn", 1, 5, False),
         "ORDER_DAY": ("order", 1, "day", False), "ORDER_5": ("order", 1, 5, False), "ORDER_20": ("order", 1, 20, False)}
VARIANTS = tuple(RULES)
N_STUDY = len(VARIANTS)
SLIP = {1: 0.0015, -1: 0.0010}
SLOTS = {"day": 10, 5: 20, 20: 20}
RANKS = 500
SHOCK, MAX_MOVE = 0.07, 0.40
LOCK = 0.015
OPEN_T, CLOSE_T, DAY_T = 9 * 60, 15 * 60 + 30, 24 * 60           # minutes after midnight
SILENT = 120 * DAY_T                                              # a company without any filing for so long is not covered

# ── kinds ─────────────────────────────────────────────────────────────────────────────────────────────────────────────
# (group, pattern on the kind in lower case with single blanks); the first match decides, no match: "S".
KINDS = tuple((g, re.compile(p)) for g, p in (
    ("Q", r"^(price movement|spurt in (volume|price)|price & volume movement)$"),
    ("S", r"^(outcome of )?committee meeting|^change in directors/"),
    # the exchange's questions about the form of a filing, and other paperwork whose name also holds a word of R or N
    ("P", r"newspaper|^(clarification|rel?p?ly to clarification sought)$|(clarification|reply to clarification) ?- ?financial|"
          r"reply to clarification sought- financial|option to submit|submission of standalone|date of payment|"
          r"confirmation of payment|post buyback|closure of buy|daily buy ?back|post offer|dividend updates|"
          r"record date|book closure|(annual|extra.?ordinary|general|shareholders?|unitholder)\b.*meeting|"
          r"withdrawal of (rights|nomination)|allotment|court convened|esop|esos|integrated filing- governance|"
          r"board meeting (postponed|adjourned|deferred|rescheduled|cancelled|intimation)|intimation of board meeting|"
          r"reg(ulation)? ?30\b.*xbrl|material subsidiar"),
    ("R", r"financial results?\b|results? update|^results\b|\baudited financial|publish audited|limited review|"
          r"auditor'?s'? report|audit reports|audit qualif|integrated filing- financial|outcome of (board )?meeting|"
          r"^board meeting$|(annual|half yearly) financial information|revision of financial statements|"
          r"consolidated result"),
    ("N", r"press release|^news (clarification|verification)|rumour|acquisition|amalgamation|merger|scheme|slump sale|"
          r"restructuring|joint venture|open offer|delisting|buy ?back|bonus|split\b|split/|rights issue|qualified institutional|"
          r"institutional placement|preferential|fccb|^gdrs?\b|^adrs?\b|follow-on|offer for sale|raising of funds|"
          r"warrants|memorandum of understanding|agreements|arrangements for strategic|bagging|awarding|"
          r"(commencement|postponement).*(production|operations)|capacity addition|product launch|new line|disruption|"
          r"closure of operations|strikes|licen[cs]es|business updates|insolvency|^cirp|liquidation|^bifr$|"
          r"^defaults? on payment|fraud|forensic|one time settlement|material issue|upsi|sale or disposal|"
          r"disinvestment|assets sale|^(interim |final )?dividend$|cancellation of dividend|change in management control|"
          r"regulatory framework|rescission|termination of awards"),
    ("P", r"share certificate|postal ballot|extra ordinary meeting|^agm|meeting updates|meeting$|general meeting|"
          r"notice of|trading window|trading plan|certificate under sebi|takeover regulations|insider trading|sast|"
          r"\(pit\)|under pit|code of conduct|pledged shares|shareholding|voting pattern|regulation 44|"
          r"issue of (securities|debentures|equity)|debentures|redemption|interest/principal|^conversion$|related party|"
          r"secretarial compliance|governance|statement of deviation|monitoring agency|utili[sz]ation|"
          r"company secretary|compliance officer|registrar|share transfer agent|address|name change|name (and|&) symbol|"
          r"symbol|aoa/moa|memorandum & articles|financial year|authorised capital|e-mail id|structural digital|"
          r"annual disclosure|communication to shareholders|brsr|media agreement|idr holding|interest rates? updates|"
          r"analysts?\b|suspension|z category|extinguishment|forfeiture|nomination|reconstitution of committee|"
          r"complaints|cancellation of (securities|extra)|purchase of shares")))


def kind_class(kind):
    k = " ".join((kind or "").lower().split())
    return next((g for g, p in KINDS if p.search(k)), "S")


# ── order wins ────────────────────────────────────────────────────────────────────────────────────────────────────────
ORDER_KIND = re.compile(r"^bagging")
ORDER_FROM = re.compile(r"press release|updates?$|^others$|agreements|memorandum of understanding|material issue|upsi")
_THING = r"(?:orders?|contracts?|letters? of (?:award|intent|acceptance)|lo[ai]s?|work[- ]orders?|purchase[- ]orders?)"
_WON = (r"(?:wins?|won|winning|bags?|bagged|bagging|secures?|secured|securing|receives?|received|receiving|receipt of|"
        r"awarded|gets|got|clinch\w*|obtains?|obtained|new|fresh|repeat|export)")
ORDER_YES = re.compile(rf"\b{_WON}\b[^.;]{{0,90}}?\b{_THING}\b|\b{_THING}\b (?:\w+ ){{0,3}}?"
                       r"(?:worth|valued?|aggregating|bagged|received|secured|won|awarded|from)\b", re.I)
# legal and tax wording of a filing about an ordinary order: taken out before ORDER_NO looks for courts and authorities
ORDER_FORM = re.compile(
    r"\bsebi\b[^.;']{0,20}?\(? ?listing[^;']{0,90}?regulations?,? ?\(?(?:2015)?\)?|\bsebi\b[ ,(]*(?:lodr|listing)\b|"
    r"\blisting regulations\b|\b(?:excl\w*|incl\w*|net|plus|with|without)\b(?: of)?(?: \w+){0,2}? \(?(?:gst|tax(?:es)?)\b|"
    r"\btrading window[^;]*", re.I)
ORDER_NO = re.compile(
    r"\b(court|tribunal|nclt|nclat|cestat|itat|sat|sebi|rbi|reserve bank|income[- ]tax|[csi]?gst|tax(es|ation)?|excise|customs|"
    r"penalty|fine|demand|assessment|adjudicat\w*|appeals?|petition|writ|stay|injunction|arbitra\w*|litigation|show cause|"
    r"cci|competition commission|enforcement|cirp|insolvency|interim order|ex[- ]parte|cancel\w*|terminat\w*|withdraw\w*|"
    r"postal ballot|appointment|appointed|re-?appoint\w*|director|commercial paper|debentures?|ministry of corporate|"
    r"company law|commissioner|deputy|authority under|police|labour|wage|union|lockout|trading window|"
    r"clarification|news item|in order to|dividend|rating|additional charge)\b", re.I)


def is_order(kind, text):
    k = " ".join((kind or "").lower().split())
    if ORDER_KIND.search(k):
        return True
    if not ORDER_FROM.search(k):
        return False
    s = " ".join((text or "").split())
    return bool(ORDER_YES.search(s)) and not ORDER_NO.search(ORDER_FORM.sub(" ", s))


# ── the feeds ─────────────────────────────────────────────────────────────────────────────────────────────────────────
MON = {m: k + 1 for k, m in enumerate(RB21.MONTHS)}
STAMP = re.compile(r"^\s*(\d{1,2})-([A-Za-z]{3})-(\d{4})(?:\s+(\d{1,2}):(\d{2}))?")
BOARD_R = re.compile(r"\bresults?\b|annual accounts|audited", re.I)
BOARD_N = re.compile(r"bonus|split|sub-? ?division|buy ?-?back|fund|raising|preferential|rights|qip|placement|merger|"
                     r"amalgamation|arrangement|demerger|acqui|delist|restructur|warrant", re.I)


def minute(text):
    """'15-Dec-2026 23:56:50' -> minutes since day 0 (no time of day: 00:00); None when the text is no such stamp."""
    m = STAMP.match(text or "")
    if not m or m.group(2).lower() not in MON:
        return None
    day = dt.date(int(m.group(3)), MON[m.group(2).lower()], int(m.group(1))).toordinal()
    return day * DAY_T + int(m.group(4) or 0) * 60 + int(m.group(5) or 0)


def rows_of(path):
    """The rows of one month's file (a list, or the list under "data")."""
    with gzip.open(path, "rb") as f:
        d = json.loads(f.read())
    return d if isinstance(d, list) else d.get("data", [])


def _files(folder):
    return [os.path.join(folder, f) for f in sorted(os.listdir(folder)) if f.endswith(".json.gz")]


def filings(folder):
    """(symbol, ISIN, minute, group, order win) of every announcement, at the time it was published."""
    memo = {}
    for f in _files(folder):
        for x in rows_of(f):
            t, k = minute(x.get("an_dt")), x.get("desc") or ""
            if t is None:
                continue
            if k not in memo:
                memo[k] = kind_class(k)
            who = (x.get("symbol") or "").strip(), (x.get("sm_isin") or "").strip()
            out = minute(x.get("exchdisstime"))
            if out is not None and out > t + 60:                 # published late: until then nobody can tell what it was
                yield *who, t, "S", False
            yield *who, max(t, out or t), memo[k], is_order(k, x.get("attchmntText"))


def notices(folder):
    """Board-meeting notices: "N" at the time of the notice when its purpose is more than results and dividends, "R" at noon of
    the meeting's day when it was called for results."""
    for f in _files(folder):
        for x in rows_of(f):
            who = (x.get("bm_symbol") or "").strip(), (x.get("sm_isin") or "").strip()
            t, day = minute(x.get("bm_timestamp")), minute(x.get("bm_date"))
            why = f"{x.get('bm_purpose') or ''} {x.get('bm_desc') or ''}"
            if t is not None and BOARD_N.search(why):
                yield *who, t, "N", False
            if day is not None and BOARD_R.search(why):
                yield *who, day - day % DAY_T + DAY_T // 2, "R", False


def ex_dates(folder):
    """(symbol, ISIN, day number) of every corporate action's ex-date."""
    for f in _files(folder):
        for x in rows_of(f):
            t = minute(x.get("exDate"))
            if t is not None:
                yield (x.get("symbol") or "").strip(), (x.get("isin") or "").strip(), t // DAY_T


class Book:
    """The filings of every company: per group its sorted times (minutes since day 0); "O" = order wins, "*" = all."""

    def __init__(self, rows, sym, isn):
        raw, self.counts = {}, Counter()
        for s, i, t, g, order in rows:
            k = sym.get(s, isn.get(i))
            if k is None:
                self.counts["no_company"] += 1
                continue
            for q in (g, "*", *("O" * bool(order))):
                self.counts[q] += 1
                raw.setdefault((q, k), []).append(t)
        self.t = {k: np.array(sorted(v)) for k, v in raw.items()}

    def any(self, group, k, a, b):
        """A filing of the group at a time a <= t < b?"""
        v = self.t.get((group, k))
        return v is not None and bool(np.searchsorted(v, b) > np.searchsorted(v, a))

    def of(self, group):
        """(company, time) of every filing of the group."""
        return ((k, int(t)) for (g, k), v in self.t.items() if g == group for t in v)


# ── events ────────────────────────────────────────────────────────────────────────────────────────────────────────────
def day0(days):
    """Minute number of 00:00 of every session."""
    return np.array([dt.date.fromisoformat(d).toordinal() * DAY_T for d in days])


def label(book, k, z, e):
    """The class of company k's shock in session e (z = day0)."""
    a, b = z[e - 1], z[e + 1] + OPEN_T
    if book.any("R", k, a, b):
        return "results"
    if book.any("N", k, z[e - 1] + CLOSE_T + 1, z[e] + CLOSE_T + 1):
        return "news"
    quiet = not book.any("N", k, a, b) and not book.any("S", k, a, b)
    return "none" if quiet and book.any("*", k, b - SILENT, b) else "unclear"


def shocks(days, A, G, lists, book, ex):
    """{j: [(company, x, class)]} of the shocks of session j-1; ex = {(company, day number)} of the ex-dates."""
    C, z, out = A["c"], day0(days), {}
    for j in range(P.WARM, len(days)):
        e, m = j - 1, lists[days[j][:7]]
        with np.errstate(invalid="ignore", divide="ignore"):
            r = C[m, e] / C[m, e - 1] - 1
            if not np.isfinite(r).any():
                continue
            x = r - np.nanmedian(r)
            hit = (np.abs(x) >= SHOCK) & (np.abs(r) <= MAX_MOVE) & (np.abs(G[m, e] - 1) <= P.BAND)
        out[j] = [(int(i), float(v), label(book, int(i), z, e)) for i, v in zip(m[hit], x[hit])
                  if (int(i), int(z[e]) // DAY_T) not in ex]
    return out


def filed(days, book, group):
    """{j: {companies with a filing of the group after 09:00 of j-1 and before 09:00 of j}}."""
    z, out = day0(days) + OPEN_T, {}
    for k, t in book.of(group):
        j = int(np.searchsorted(z, t, side="right"))            # the first session whose 09:00 is later than t
        if 0 < j < len(days):
            out.setdefault(j, set()).add(k)
    return out


def members(days, sym, oi_of):
    """[set of companies in F&O by the latest list dated on or before session j-1] for every session j."""
    out, now = [set()], set()
    for d in days[:-1]:
        rows = oi_of(d)
        if rows:
            now = {sym[s] for s in rows if s in sym}
        out.append(now)
    return out


def events(days, names, A, G, lists, book, ex):
    """({event: {j: [(company, rank key)]}}, {j: shocks}); the smallest rank key first."""
    C, V, z = A["c"], A["v"], day0(days) + OPEN_T
    sh = shocks(days, A, G, lists, book, ex)
    ev = {k: {} for k in ("news_up", "news_dn", "none_up", "none_dn", "query_dn", "order")}
    for j, rows in sh.items():
        for i, x, c in rows:
            if c in ("news", "none"):
                ev[f"{c}_{'up' if x > 0 else 'dn'}"].setdefault(j, []).append((i, (-abs(x), names[i])))
    inlist = {m: set(int(i) for i in v) for m, v in lists.items()}
    for group in "QO":
        for j, who in filed(days, book, group).items():
            for i in who if j >= P.WARM else ():
                if i not in inlist[days[j][:7]] or book.any("R", i, z[j - 1], z[j]):
                    continue
                if group == "Q" and not C[i, j - 1] < C[i, j - 6]:
                    continue
                size = -float(V[i, j - 1]) if np.isfinite(V[i, j - 1]) else 0.0
                ev["order" if group == "O" else "query_dn"].setdefault(j, []).append((i, (size, names[i])))
    return ev, sh


# ── prices and trades ─────────────────────────────────────────────────────────────────────────────────────────────────
def prices(days, rows_of):
    """regular_batch21.panel, {ISIN: company} and X = the opens of the trade-for-trade series (BE) in the panel's adjusted
    prices, without the sessions locked at the lower band: a held share can be sold there; no rule buys there."""
    isin, eq, prev, be, n = {}, {}, {}, [], [-1]

    def rows(d):
        n[0] += 1
        out = rows_of(d)
        for s, i, ser, o, h, l, c, *_ in out:
            isin[i] = s
            if o <= 0 or c <= 0:
                continue
            if ser == "EQ":
                eq[s] = eq[i] = c
            else:
                ref, last = eq.get(s, eq.get(i)), prev.get(s, prev.get(i))
                if ref and not (h == l and o <= last * (1 - LOCK)):
                    be.append((s, n[0], o / ref))               # against the last close in the ordinary series
            prev[s] = prev[i] = c
        return out
    names, A, _be, G, sym = RB21.panel(days, rows)
    X = np.full(A["o"].shape, np.nan)
    for s, j, q in be:
        e = np.nonzero(np.isfinite(A["c"][sym[s], :j]))[0]
        if len(e):
            X[sym[s], j] = A["c"][sym[s], e[-1]] * q
    return names, A, G, sym, {i: sym[s] for i, s in isin.items() if s in sym}, X


def locks(A):
    """(UP, DOWN): sessions with one single price 1.5 % or more above / below the share's last close."""
    O, H, L, C = (A[k] for k in "ohlc")
    last = np.full(O.shape, np.nan)
    for j in range(1, O.shape[1]):
        last[:, j] = np.where(np.isfinite(C[:, j - 1]), C[:, j - 1], last[:, j - 1])
    with np.errstate(invalid="ignore"):
        one = H == L
        return one & (O >= last * (1 + LOCK)), one & (O <= last * (1 - LOCK))


def month_lists(days, A):
    out = {}
    for j in range(P.WARM, len(days)):
        if days[j][:7] not in out:
            out[days[j][:7]] = np.array(P.the_list(A["c"], A["v"], j, 0, RANKS), int)
    return out


def run(days, names, A, X, lists, ev, fno):
    """{rule: trades}."""
    O, C, T = A["o"], A["c"], len(days)
    up, down = locks(A)
    sellable = np.where(np.isfinite(O), np.where(down, np.nan, O), X)       # the opens at which a held share can be sold
    ix, res = B17.bench(days, O, lists), {v: [] for v in VARIANTS}
    for v, (e, side, hold, only_fno) in RULES.items():
        busy = {}
        for j in range(P.WARM, T):
            busy = {i: b for i, b in busy.items() if b > j}
            for i, _key in sorted(ev[e].get(j, ()), key=lambda r: r[1]):
                if len(busy) >= SLOTS[hold]:
                    break
                if i in busy or not np.isfinite(O[i, j]) or (only_fno and i not in fno[j]) or (side > 0 and up[i, j]):
                    continue
                if hold == "day":
                    if not np.isfinite(C[i, j]):
                        continue
                    b, p1, kind = j, float(C[i, j]), "equity_mis"
                    if side > 0 and down[i, j]:                 # locked down all day: nobody bought it back at the close
                        if j + 1 >= T:
                            continue
                        (b, p1), kind = RB21.leave(sellable, C, i, j + 1, 1), "equity_cnc"
                else:
                    if j + hold >= T:
                        continue
                    (b, p1), kind = RB21.leave(sellable if side > 0 else O, C, i, j + hold, side), \
                        "equity_cnc" if side > 0 else "future"
                t = B14.book(days, names[i], j, float(O[i, j]), b, p1, side, SLIP[side], kind, 1e5)
                if t is None:
                    continue
                t["co"] = int(i)
                t["gone"] = bool(b > j and not np.isfinite((sellable if side > 0 else O)[i, b]))
                if hold != "day" and side > 0:
                    k = (ix[b] / ix[j] - 1) * O[i, j] * t["qty"]
                    t.update(net_raw=t["net"], net=round(t["net"] - k, 2), net_2x=round(t["net_2x"] - k, 2))
                busy[i] = max(b, j + 1)
                res[v].append(t)
    return res


# ── reports ───────────────────────────────────────────────────────────────────────────────────────────────────────────
def describe(days, A, X, lists, sh, cut):
    """{class_direction: {stage: average move in %, over the LIST}} of all shocks, whole period and from session `cut` on."""
    O, C, T, ix = A["o"], A["c"], len(days), B17.bench(days, A["o"], lists)
    later = np.where(np.isfinite(O), O, X)
    acc = {}
    for j, rows in sh.items():
        if j + 20 >= T:
            continue
        m = lists[days[j][:7]]
        with np.errstate(invalid="ignore"):
            night, day = np.nanmean(O[m, j] / C[m, j - 1]) - 1, np.nanmean(C[m, j] / O[m, j]) - 1
            for i, x, c in rows:
                y = (O[i, j] / C[i, j - 1] - 1 - night, C[i, j] / O[i, j] - 1 - day,
                     later[i, j + 5] / O[i, j] - ix[j + 5] / ix[j], later[i, j + 20] / O[i, j] - ix[j + 20] / ix[j])
                acc.setdefault(f"{c}_{'up' if x > 0 else 'dn'}", []).append((days[j] >= cut, *y))
    out = {}
    for k, v in sorted(acc.items()):
        a = np.array(v, float)
        out[k] = {nm: {"events": len(s), **{q: round(float(np.nanmean(s[:, n])) * 100, 3) if len(s) else None
                                            for n, q in enumerate(("night", "day", "5", "20"), 1)}}
                  for nm, s in (("all", a), ("final", a[a[:, 0] > 0]))}
    return out


def quantities(path):
    """{symbol: average price of the session / its opening price} of the EQ shares (value / quantity / open)."""
    z, out = zipfile.ZipFile(path), {}
    for r in csv.DictReader(io.TextIOWrapper(z.open(z.namelist()[0]), "utf-8", errors="replace")):
        old = "SYMBOL" in r
        if (r["SERIES"] if old else r["SctySrs"] or "").strip() != "EQ":
            continue
        s, o, v, q = (r[k] for k in (("SYMBOL", "OPEN", "TOTTRDVAL", "TOTTRDQTY") if old else
                                     ("TckrSymb", "OpnPric", "TtlTrfVal", "TtlTradgVol")))
        if float(o or 0) > 0 and float(q or 0) > 0:
            out[s.strip()] = float(v or 0) / float(q) / float(o)
    return out


def average_entry(trades, sym, ratio_of, cut):
    """The same trades entered at the session's average price instead of the open: FINAL and whole-period net."""
    memo, net, fin, lost = {}, 0.0, 0.0, 0
    for t in trades:
        d = t["entry_date"]
        if d not in memo:
            memo[d] = {sym[s]: x for s, x in ratio_of(d).items() if s in sym}
        q = memo[d].get(t["co"])
        if q is None:
            lost += 1
            continue
        n = t["net"] - t["side"] * (q - 1) * t["entry"] * t["qty"]
        net, fin = net + n, fin + (n if d >= cut else 0.0)
    return {"net": round(net), "final": round(fin), "no_price": lost}


class _Same(dict):
    def __missing__(self, k):
        return k


def open_check(trades, A, cut):
    """The standing opening-price check on this panel (regular_batch5_open.open_check; the company number is the row)."""
    return B5O.open_check([{**t, "symbol": t["co"]} for t in trades], A["o"], A["h"], A["l"], _Same(), cut)


def load(folder, feeds):
    """Everything the study needs from the two folders."""
    days = sorted(f[:-4] for f in os.listdir(folder) if f.endswith(".zip"))
    names, A, G, sym, isn, X = prices(days, lambda d: B17.read(os.path.join(folder, d + ".zip")))
    f = lambda *p: os.path.join(feeds, *p)
    book = Book((x for part in (filings(f("ann")), notices(f("bm"))) for x in part), sym, isn)
    ex = {(k, d) for s, i, d in ex_dates(f("ca")) for k in (sym.get(s, isn.get(i)),) if k is not None}
    fno = members(days, sym, lambda d: RB23.read_oi(f("oi", d + ".zip"), d))
    return days, names, A, G, X, sym, book, ex, fno


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    out = None
    if "--out" in argv:
        i = argv.index("--out")
        out = argv[i + 1]
        del argv[i:i + 2]
    days, names, A, G, X, sym, book, ex, fno = load(*argv[:2])
    lists = month_lists(days, A)
    ev, sh = events(days, names, A, G, lists, book, ex)
    tr = run(days, names, A, X, lists, ev, fno)
    sess = days[P.WARM:]
    RO.N_LAB, RO.N_STUDY = N_LAB, N_STUDY
    res = [B14.assess({v: ts}, sess, B2._var_sr(tr, sess), lambda _ts: {})[0] for v, ts in tr.items()]
    cut = sess[int(len(sess) * RO.P.DISCOVERY_FRAC)]
    for r in res:
        ts = tr[r["id"]]
        r["raw"], r["screen"] = round(sum(t.get("net_raw", t["net"]) for t in ts)), bool(r["screen"])
        r["gone"] = [sum(t["gone"] for t in ts), round(sum(t.get("net_raw", t["net"]) for t in ts if t["gone"]))]
        if r["screen"]:
            r["final_raw"] = round(sum(t.get("net_raw", t["net"]) for t in ts if t["entry_date"] >= cut))
            r["passes"] = bool(r["passes"] and r["final_raw"] > 0)
            r["open_check"] = open_check(ts, A, cut)
            r["average_entry"] = average_entry(ts, sym, lambda d: quantities(os.path.join(argv[0], d + ".zip")), cut)
    counts = {"filings": dict(book.counts), "ex_dates": len(ex), "fno_last": len(fno[-1]),
              "shocks": dict(Counter(f"{c}_{'up' if x > 0 else 'dn'}" for v in sh.values() for _i, x, c in v)),
              "events": {k: sum(len(x) for x in v.values()) for k, v in ev.items()}}
    rep = {"n_trials": N_LAB + N_STUDY, "sessions": [sess[0], sess[-1], len(sess), cut], "counts": counts,
           "describe": describe(days, A, X, lists, sh, cut), "results": res, "add": [r["id"] for r in res if r["passes"]]}
    print(json.dumps(rep, indent=1, default=str))
    if out:
        with open(out, "w") as f:
            json.dump({"report": rep, "trades": tr}, f, default=str)
    return 0


if __name__ == "__main__":
    sys.exit(main())
