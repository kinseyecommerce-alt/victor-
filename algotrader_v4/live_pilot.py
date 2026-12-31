"""
live_pilot.py - REAL-MONEY PILOT: the only code in this app that sends a real order to the broker.

Owner's request, 30 Dec 2026: "From Jan 1 st onwards I need complete app to live live money trading". No strategy of
this app is proven (agents.strategy_agents.PROVEN is empty), so this is a pilot at the smallest size, not a switch of
the app to LIVE:

  * The app's mode stays PAPER. Every agent keeps trading the paper account exactly as before, and every agent and
    paper helper still refuses LIVE. No agent, the base or the data layer calls this module or knows about it.
  * For an agent named in LIVE_PILOT_STRATEGIES (and in SUPPORTED) the pilot REPEATS, with real orders, the paper
    structure that agent has just opened: the same contracts, LIVE_PILOT_LOTS lots, at the real book. The scheduler
    calls `mirror_entry` right after the agent's paper entry (`platform_scheduler._live_pilot_entry`).
  * SUPPORTED today: `opt_wcfri` only, a NIFTY iron condor (two options sold, two bought further out), held to expiry
    and settled in cash by the exchange. Its worst loss is known before the first order. A structure whose loss has
    no limit is refused whatever the settings say.

OFF by default. LIVE_PILOT_ENABLED is the master switch: without it no real order starts, a connection test
included. A real entry needs ALL of (`checks`): LIVE_PILOT_ENABLED, the agent in LIVE_PILOT_STRATEGIES, a last
day LIVE_PILOT_UNTIL that has not passed, the fixed address KITE_STATIC_IP (the broker takes orders from a program
only from the address registered with it), a relay address that is a whole address (or none), the app in PAPER mode,
a trading day inside the entry window, no other program running the pilot on the same records, a state file that can
be read and written, no earlier try today, no real structure open, nothing unfinished, the kill switch not set and
the loss stops not reached.

How an entry goes (`mirror_entry`), and what can never happen (tests: test_live_pilot.py):
  1. Every leg needs a fresh two-sided quote with a normal spread, and the account must hold nothing in the four
     contracts, else no order at all. (The broker answers one quote request a second and the paper agents ask at
     the same moment: the pilot's own requests are QUOTE_GAP_S apart and one that fails is asked again, QUOTE_TRIES
     in all.)
  2. Before the first order: the worst loss at the limit prices <= LIVE_PILOT_MAX_LOSS and <= what is left of
     LIVE_PILOT_TOTAL_LOSS_STOP (that limit, plus the real result so far as the stops count it, minus the worst loss
     of everything not ended: no entry is planned that could take the pilot's total real result below minus that
     limit). "Worst loss" here is `worst_partial`: the largest loss at expiry of ANY part of the structure the pilot
     can be left holding, because an entry can stop anywhere and what is held then may have to stay to expiry. And
     the broker's own margin figure for the four orders, PLUS what the exchange asks more on the expiry day for the
     options sold (`expiry_margin`: EXPIRY_MARGIN_PCT of their contract value, bought options behind them or not),
     <= 90 % of the free balance; no figure = no order.
  3. The try is written to the state file before the first order, so one day never gets a second try (restart included).
  4. The bought options first, then the sold ones: each a LIMIT order a little past the best price (never a market
     order), followed to its end; what has not filled within TRACK_S seconds is cancelled. Before EVERY order of an
     entry and of a way out the pilot looks at the broker's positions in all four contracts: they must equal its own
     records (never one look for several orders). An entry goes on only when the positions show each fill within
     about AGREE_TRIES seconds; a broker that is slower than that = the entry is given up and undone (after the
     LAST sale nothing is undone: the condor is open, the owner is told and it is compared every minute). Trades of
     the same day made in these contracts BEFORE the entry are read first and are not the structure's; without the
     broker's trade list no entry starts. Trades under another product (MIS) are the owner's own and not counted.
  5. A leg that did not fill completely ends the entry: every option sold is bought back FIRST, the bought ones are
     sold only when the broker's positions show no sold option left. A condor never turns into a bare sold option on
     the way in or out. An option sold is never bought back for more than it can lose behind its bought one
     (`_buy_back_cap`): above that it stays, covered, to its expiry.
  6. An order whose fate is unknown (the answer to the request never came) is never sent again. It is looked for by
     its own tag in the broker's order list, and nothing more is sent for that structure until the broker shows the
     order. The pilot never concludes by itself that an order "was probably not placed": it could appear later and
     fill. What such an order traded is found in the broker's positions and trade list (rule 9).
  7. ORDERS ONLY ON THE ENTRY DAY, UNTIL ORDER_UNTIL (15:29). A structure that is not finished then - an entry given
     up whose way out did not end, an order still open, an order of unknown fate - is handed over to the owner for
     good (`hands_off`, message "NEEDS YOU"): the pilot never sends an order for it again, on no later day. What the
     account holds of it then is bought options, or sold options with their bought ones behind them (rule 5), so it
     can stay to its expiry. A complete condor is never traded by the pilot at all. So after the entry day no order
     of the pilot's can cross a trade the owner makes by hand.
     ONE EXCEPTION, off by default (LIVE_PILOT_STOP, owner's decision of 30 Dec 2026): a structure opened while the
     paper condor had a loss limit carries that limit (`stop_x`). When the paper structure is stopped, the real one
     is closed the same minute by the same way out (the options sold first), on whatever day that is; what is not
     finished by ORDER_UNTIL of THAT day is handed over as above. A structure opened without a limit is never
     closed by the pilot. With it on the owner must not trade the four contracts by hand while the structure is
     open: a stop can start in any market minute. A stop never loses more than the worst loss on file: of the two
     options sold the cheap one is bought back first and the dear one only when no other is left sold
     (`_buy_back_cap`); when that cannot be done the condor stays whole, to its expiry. A stop starts only while
     LIVE_PILOT_ENABLED and LIVE_PILOT_STOP are on, and a stop day on which nothing could be sent (kill switch, the
     broker out of reach) ends in the hand-over like every unfinished way: the limit is then gone for good.
  8. At most MAX_ORDERS_DAY real orders a day and MAX_LOTS lots a structure - both fixed in this file. A limit that
     is not a finite positive number (a typing mistake in a setting) allows nothing.
  9. The comparison with the broker (`reconcile`; it reports, it never trades): every 5 minutes until COMPARE_UNTIL
     (16:00), and every minute while something is unclear. EVERY comparison also reads the broker's trade list of
     the day: a trade in the structure's contracts that is not one of the app's own orders is put on file, said to
     the owner and COUNTED IN THE RESULT - also a sale and its buy-back between two looks, which leave the positions
     as they were. A difference counts only when a second look at least CONFIRM_S later finds it again (one wrong
     answer of the broker proves nothing); it is said once a day and nothing is sent while it lasts. A sold option
     that the broker's positions show without its bought one is said at once and again every day.
 10. Booking (`settle_due`, `closed_outside`; always an ESTIMATE, the broker's contract note is the truth): the
     app's own fills plus the outside trades on file. A result is booked as KNOWN only when the broker's positions
     were seen to equal the records after the last order, and no difference was ever seen that trades of a session
     that had already ended may be behind (`mismatch_day`: yesterday's trade list can no longer be read), and - at
     the expiry - a comparison that read the trade list was made after the close of its last session. Otherwise
     it is booked as unknown, with net 0, and counts as the structure's worst loss for the loss stops.
The 15:00 structure is not managed afterwards (the tested rule holds it to expiry). `minute` (every market minute)
reads the orders that have not ended, finishes an unfinished way out on the entry day and hands over what is left at
15:29 (`tick`), compares with the broker (`reconcile`), looks once a day at the broker's contract list and - on the
session before the expiry and on the expiry morning - at the free balance (`watch`), and books the result at expiry
(`settle_due`).

THE OWNER'S RULE. On the entry day, from 15:00 until the pilot's last message about that entry, do not trade the
structure's four contracts by hand: an order of the pilot's that is already at the exchange cannot be taken back, and
a hand trade in the same contract while it rests there can leave an option sold without its cover (the pilot says so
at once and sends nothing more; test `test_an_order_already_at_the_exchange_cannot_be_taken_back`). After that the
pilot never trades that position again and the owner can close it, or any leg of it, whenever they like: the trades
are found in the broker's trade list and counted. Known limit: when the app does not run to the end of a session
(the comparison goes on until COMPARE_UNTIL), a sale and its buy-back by hand in one contract between its last look
and that session's close cannot be seen (positions equal before and after, the trade list of that day is gone): the
stretch is put on file (`unwatched`, also in the booked row). A hand trade that changes the positions in such a
stretch makes the result unknown.

Exactly one program: the pilot takes a lock file beside its records at its first use and keeps it for the life of the
process. A second copy of the app (a second deployment, a script) gets nothing: it reads nothing, sends nothing and
tells the owner. Two programs working from one state file could each send the same way out.

An expiry the exchange moves: the day on file is not trusted blindly. A day that is not a session by the app's
calendar expires on the last session before it (`_expiry_day`); the broker's contract list is read once a day and a
different expiry day there is taken over; contracts that left the list are reported and such a structure is never
booked as "closed by the owner"; an expiry day that had no session at all settles on the last session before it.

The owner is told (alerts.send_now: Telegram when it is set up; always the log and the state file's events): an entry
that opened, was given up or stopped on an error; a structure that needs attention (once a day for each kind of
reason) and the end of that; a day an entry was due and did not happen, with the reason; records that cannot be read;
another copy of the app; a difference with the broker's positions; a free balance that does not cover the expiry
day; an expiry that moved; every booked result; every connection test.

Stopping it:
  * LIVE_PILOT_ENABLED=false: no new real entry and no connection test. A way out that is under way is still finished.
  * The kill switch (sebi_compliance, state KILLED; one that cannot be read counts as set): no real order of any
    kind, a way out included. What is left then is never a bare sold option (rule 5), so it can stay until its expiry.
  * After 15:29 of the entry day the pilot sends nothing for that structure anyway (rule 7).
  * The owner can always close a real position in the broker's own app (see THE OWNER'S RULE for the entry day). Once
    every leg is gone - seen at two looks GONE_S apart - the result is booked from the app's fills and the broker's
    own trades (`closed_outside`). When those do not add up to the position it stays open and unequal, and at its
    expiry the result is booked as unknown and counts as the structure's worst loss for the loss stops.

LIVE_PILOT_PROXY (optional): orders and cancels leave through this relay - a small machine of the owner's whose
address is the one registered with the broker - when the app's own host has no address of its own. Reading (quotes,
order status, positions, margin) always goes direct.

State: <dir of PERFORMANCE_FILE>/live_pilot.json (LIVE_PILOT_FILE), written before and after every order. The real
results live there and in `GET /api/v2/live-pilot`, never in the paper ledger.
"""
from __future__ import annotations

import json
import math
import os
import tempfile
import threading
import time
import uuid
from datetime import date, datetime, time as dtime, timedelta
from pathlib import Path
from typing import Optional

from loguru import logger

from config import settings
from ist_clock import is_trading_day, next_trading_day, now_ist

# ── fixed in code: a setting can make these smaller, never larger ─────────────────────────────────────────────────────
SUPPORTED = {"opt_wcfri": {"entry": dtime(15, 0)}}      # agents whose paper structure can be repeated (defined risk only)
MAX_LOTS = 2                    # lots a structure, whatever LIVE_PILOT_LOTS says
MAX_ORDERS_DAY = 20             # every real order of a day: an entry 4, its full way out 12 at most, the tests 4
ENTRY_ROOM = 16                 # an entry starts only with room for itself and its full way out
ENTRY_LATE_S = 150              # the real orders may start this long after the agent's entry time
TRACK_S = 20.0                  # an order not filled after this is cancelled
POLL_S = 1.0
CANCEL_WAIT_S = 10.0
ENTRY_BAND = 0.03               # an entry's limit: this far past the best price (at least two ticks)
UNWIND_BANDS = (0.05, 0.15, 0.30)   # a way out is tried three times, each limit further past the best price
TICK = 0.05
MAX_SPREAD_ABS, MAX_SPREAD_PCT = 0.5, 0.05      # a leg's ask - bid above both = no normal book = no order
QUOTE_MAX_AGE_S = 120
QUOTE_TRIES = 3                 # a quote request that fails is tried again: reading twice does no harm
QUOTE_GAP_S = 1.1               # the broker answers one quote request a second; the pilot's own are this far apart
MARGIN_SHARE = 0.90
EXPIRY_MARGIN_PCT = 0.02        # on its expiry day the exchange asks this much more of the contract value as margin
#                                 for every index option SOLD (since 20 Nov 2024), bought options behind it or not
MARKET_OPEN, MARKET_CLOSE = dtime(9, 15), dtime(15, 29, 30)
ORDER_UNTIL = dtime(15, 29)     # no real order starts from here on: one lives up to TRACK_S + CANCEL_WAIT_S seconds
COMPARE_UNTIL = dtime(16, 0)    # the comparison with the broker goes on after the close, to the minute job's last run
SETTLE_T = dtime(15, 45)
WATCH_T = dtime(9, 20)          # the day's look at the contract list and the free balance, not before this
WATCH_AGAIN_MIN = 30            # a look the broker did not answer is repeated after 1, 2, 4, 8, 16, then every 30 min
AGREE_TRIES = 5                 # looks at the broker's positions (a second apart) before they count as different
WATCH_BLIND = 2                 # looks in a row without the broker's positions before an open order is cancelled
RESUME_S = 45.0                 # after a difference a way out goes on only once the comparison found none for this long
RECONCILE_LOOKS = 3             # looks (a second apart) before the 5-minute comparison counts a difference
CONFIRM_S = 45.0                # ... and a comparison at least this much later must find it again before it sticks
GONE_S = 300.0                  # every leg gone at the broker on two looks this far apart = closed by the owner
RECONCILE_EVERY_MIN = 5
WAY_OUT = (True, False)         # a way out: the options sold first (True), then the bought ones - never the other way
FINAL = ("COMPLETE", "CANCELLED", "REJECTED", "LAPSED")        # LAPSED: a day order of an earlier day
DONE = ("aborted", "settled", "closed_outside", "stopped")   # no real position left and nothing pending
UNSAFE = ("opening", "unwinding", "needs_attention")    # an unfinished entry or way out
TEST_SYMBOLS = ("ITC", "NTPC", "POWERGRID", "SBIN", "TATASTEEL")    # the connection test trades ONE share of the first
TEST_MAX_PRICE = 1_000.0                                             # of these under this price with a normal book
TEST_FROM, TEST_TO = dtime(9, 40), dtime(15, 0)
TEST_KINDS = ("cancel", "fill")

_LOCK = threading.RLock()
_sleep = time.sleep             # tests replace both with a made-up clock
_mono = time.monotonic


class PilotError(RuntimeError):
    """The pilot cannot go on safely (unreadable state file, the day's order limit, not a structure it may repeat)."""


class NotSent(RuntimeError):
    """Nothing left this machine (no broker session): the order certainly does not exist."""


# ── the real broker ───────────────────────────────────────────────────────────────────────────────────────────────────
class Broker:
    """Kite, for real, on the app's own session. Orders and cancels go through LIVE_PILOT_PROXY when it is set (a
    second client with the same access token); everything that only reads goes direct."""

    def __init__(self) -> None:
        self._px = None
        self._px_key = None

    def _session(self):
        from kite_client import kite_client, _rest_bucket
        _rest_bucket.acquire()
        return kite_client.ensure_session()

    def _orders_client(self):
        try:
            k = self._session()
            proxy = (getattr(settings, "live_pilot_proxy", "") or "").strip()
            if not proxy:
                return k
            tok = getattr(k, "access_token", None)
            if not tok:
                raise RuntimeError("no access token")
            if self._px is None or self._px_key != (tok, proxy):
                from kiteconnect import KiteConnect
                c = KiteConnect(api_key=settings.kite_api_key, proxies={"http": proxy, "https": proxy}, timeout=15)
                c.set_access_token(tok)
                self._px, self._px_key = c, (tok, proxy)
            return self._px
        except Exception as exc:
            raise NotSent(f"no broker session: {_short(exc, 160)}") from exc

    def quotes(self, instruments: list[str]) -> dict:
        """{bare symbol: {bid, ask, ltp, ts, ...}} (forward_test._compact, the quote reader every agent uses)."""
        from forward_test import _compact
        raw = self._session().quote(list(instruments)) or {}
        return {(k.split(":", 1)[1] if ":" in k else k): _compact(q) for k, q in raw.items()}

    def place(self, symbol: str, exchange: str, side: str, qty: int, product: str, price: float, tag: str) -> str:
        c = self._orders_client()
        return str(c.place_order(variety="regular", exchange=exchange, tradingsymbol=symbol, transaction_type=side,
                                 quantity=int(qty), product=product, order_type="LIMIT", price=float(price),
                                 validity="DAY", tag=tag))

    def cancel(self, oid: str) -> None:
        self._orders_client().cancel_order("regular", oid)

    def order(self, oid: str) -> dict:
        h = self._session().order_history(oid) or []
        o = h[-1] if h else {}
        return {"status": str(o.get("status") or "").upper(), "filled": int(o.get("filled_quantity") or 0),
                "avg": float(o.get("average_price") or 0.0), "msg": str(o.get("status_message") or "")}

    def orders(self) -> list[dict]:
        return [{"oid": str(o.get("order_id") or ""), "tag": str(o.get("tag") or "")}
                for o in self._session().orders() or []]

    def positions(self) -> dict:
        """{(exchange, symbol, product): net quantity}: the broker keeps one row for each of these. An answer without
        its list of net positions, or a row without its contract or quantity, is no answer (it raises): it must never
        read as "the account holds nothing"."""
        raw = self._session().positions()
        net = raw.get("net") if isinstance(raw, dict) else None
        if not isinstance(net, list):
            raise RuntimeError("the broker's positions answer has no list of net positions")
        out = {}
        for row in net:
            if not isinstance(row, dict) or not row.get("tradingsymbol") or row.get("quantity") is None:
                raise RuntimeError("the broker's positions answer has a row without its contract or quantity")
            out[(str(row.get("exchange")), str(row["tradingsymbol"]), str(row.get("product")))] = int(row["quantity"])
        return out

    def trades(self) -> list[dict]:
        """Every trade of today in the account, the owner's own included."""
        return [{"oid": str(t.get("order_id") or ""), "tid": str(t.get("trade_id") or ""),
                 "exchange": str(t.get("exchange")), "symbol": str(t.get("tradingsymbol")),
                 "product": str(t.get("product")), "side": str(t.get("transaction_type") or "").upper(),
                 "qty": int(t.get("quantity") or 0), "price": float(t.get("average_price") or 0.0)}
                for t in self._session().trades() or []]

    def available(self) -> float:
        return float((self._session().margins("equity") or {}).get("net") or 0.0)

    def basket_margin(self, orders: list[dict]) -> float:
        r = self._session().basket_order_margins(orders, consider_positions=True, mode="compact") or {}
        return float((r.get("final") or {}).get("total") or 0.0)

    def listed(self, exchange: str) -> dict:
        """{symbol: expiry day} of every contract the broker lists on `exchange` today; {} when the list is not there."""
        from kite_client import kite_client
        out = {}
        for r in kite_client.get_instruments(exchange) or []:
            exp = r.get("expiry")
            out[str(r.get("tradingsymbol"))] = exp.isoformat() if hasattr(exp, "isoformat") else str(exp or "")
        return out


_broker = Broker()


NEVER_CONNECTED = ("NewConnectionError", "ConnectTimeoutError", "ConnectTimeout",        # no connection was made
                   "InvalidProxyURL", "InvalidURL", "InvalidSchema", "MissingSchema",       # the address is not one:
                   "LocationParseError", "ProxySchemeUnknown")                              # nothing was even tried


def _wrapped(exc: BaseException) -> list:
    """`exc` and every error inside it: the network libraries wrap the error that tells what happened two or three
    deep (cause, context, reason, original_error, arguments)."""
    out, todo = [], [exc]
    while todo and len(out) < 40:
        e = todo.pop(0)
        if not isinstance(e, BaseException) or any(e is x for x in out):
            continue
        out.append(e)
        todo += [getattr(e, "__cause__", None), getattr(e, "__context__", None), getattr(e, "reason", None),
                 getattr(e, "original_error", None)] + [a for a in getattr(e, "args", ()) if isinstance(a, BaseException)]
    return out


def _definite(exc: Exception) -> bool:
    """The order certainly does NOT exist: nothing left this machine (no session; the relay's or the broker's machine
    could not be connected to at all, or the relay refused to pass the request on), or the broker itself answered that
    the request was bad or not allowed. Anything else - a timeout while waiting for the answer, a 5xx, "too many
    requests", a connection that broke after it was made, an order error - leaves the order's fate unknown."""
    if isinstance(exc, NotSent) or type(exc).__name__ in ("InputException", "TokenException", "PermissionException"):
        return True
    for e in _wrapped(exc):
        if any(c.__name__ in NEVER_CONNECTED for c in type(e).__mro__):
            return True
        if isinstance(e, OSError) and str(e).startswith("Tunnel connection failed"):
            return True                        # the relay answered "no" to the request to open the way to the broker
    return False


def _scrub(text) -> str:
    """Text fit for the log, the state file and the status page: the relay's address and password and the fixed
    address never appear in it."""
    text = str(text)
    hide = [str(getattr(settings, "kite_static_ip", "") or "").strip()]
    proxy = str(getattr(settings, "live_pilot_proxy", "") or "").strip()
    if proxy:
        hide.append(proxy)
        try:
            from urllib.parse import urlsplit
            u = urlsplit(proxy)
            hide += [u.password or "", u.hostname or ""]
        except ValueError:
            pass
    for part in sorted({h for h in hide if len(h) >= 4}, key=len, reverse=True):
        text = text.replace(part, "***")
    return text


def _clean(x):
    if isinstance(x, dict):
        return {k: _clean(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_clean(v) for v in x]
    return _scrub(x) if isinstance(x, str) else x


def _short(x, n: int = 120) -> str:
    """Hidden first, cut afterwards: a secret cut in two at the end of a text would not be recognised."""
    return _scrub(x)[:n]


def _err(exc: Exception, n: int = 240) -> str:
    return f"{type(exc).__name__}: {_short(exc, n)}"


def _trace(what: str) -> None:
    """An unforeseen error with its traceback, in the log. Call it inside an except block."""
    import traceback
    logger.error("[REAL] {}\n{}", _scrub(what), _scrub(traceback.format_exc()))


# ── state file ────────────────────────────────────────────────────────────────────────────────────────────────────────
def _file() -> Path:
    return Path(os.getenv("LIVE_PILOT_FILE")
                or Path(os.getenv("PERFORMANCE_FILE") or Path(__file__).resolve().parent / "data" / "performance.json")
                .parent / "live_pilot.json")


def _empty() -> dict:
    return {"version": 1, "structures": {}, "attempts": {}, "orders_by_day": {}, "trades": [], "tests": {},
            "events": [], "last_reconcile": {}}


def _load() -> dict:
    """The state, or an empty one when there is no file yet. An unreadable file raises: starting from nothing would
    forget today's try and the open real positions."""
    p = _file()
    if not p.exists():
        return _empty()
    try:
        with open(p) as fh:
            st = json.load(fh)
        if not isinstance(st, dict) or not isinstance(st.get("structures"), dict):
            raise ValueError("not a pilot state")
    except Exception as exc:
        raise PilotError(f"state file unreadable: {_short(exc)}") from exc
    for k, v in _empty().items():
        st.setdefault(k, v)
    return st


def _save(st: dict) -> None:
    """The whole state, written beside the file and put in its place in one step: a write that fails or a process that
    dies half-way leaves the old file as it was."""
    p = _file()
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=p.parent, prefix=".live_pilot.")
    try:
        with os.fdopen(fd, "w") as fh:
            json.dump(st, fh, indent=1)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, p)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    try:                                       # the new name itself must survive a power cut
        dfd = os.open(p.parent, os.O_RDONLY)
        try:
            os.fsync(dfd)
        finally:
            os.close(dfd)
    except OSError:
        pass


def _save_soft(st: dict) -> None:
    """After an order has left: a state file that cannot be written must not stop the order from being followed and
    cancelled. The error is logged; the next write that matters (before the next order) fails loudly."""
    try:
        _save(st)
    except OSError as exc:
        logger.error("[REAL] the state file could not be written ({}): the order in flight is still followed", _err(exc))


def _writable() -> bool:
    """Can a file be made beside the state file? (A full or read-only disk: no real order is started.)"""
    try:
        d = _file().parent
        d.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=d, prefix=".live_pilot.")
        try:
            os.write(fd, b"ok")
            os.fsync(fd)
        finally:
            os.close(fd)
            os.unlink(tmp)
        return True
    except OSError:
        return False


_PROGRAM = {"path": None, "fd": None}
_PROGRAM_LOCK = threading.Lock()


def _only_program() -> bool:
    """True while THIS process holds the pilot's lock file (beside the state file). Exactly one program may run the
    pilot on a state file: two would each read the file, and each send the same way out. The lock is taken at the first
    use and kept until the process ends; a second program gets False and sends nothing."""
    path = str(_file().with_suffix(".lock"))
    with _PROGRAM_LOCK:
        if _PROGRAM["fd"] is not None and _PROGRAM["path"] == path:
            return True
        try:
            import fcntl
            os.makedirs(os.path.dirname(path), exist_ok=True)
            fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                os.close(fd)
                return False
            old = _PROGRAM["fd"]
            _PROGRAM.update(path=path, fd=fd)
            if old is not None:                # the state file moved: let the old lock go
                os.close(old)
            return True
        except Exception:
            return False


def has_state() -> bool:
    return _file().exists()


def _iso(t: datetime) -> str:
    return t.isoformat(timespec="seconds")


def _naive(t: datetime) -> datetime:
    return t.replace(tzinfo=None)


def _when(text) -> Optional[datetime]:
    try:
        return datetime.fromisoformat(str(text)[:19])
    except ValueError:
        return None


def _event(st: dict, msg: str, error: bool = False) -> None:
    msg = _scrub(msg)
    st["events"].append({"t": _iso(now_ist()), "msg": msg, "error": bool(error)})
    del st["events"][:-300]
    (logger.error if error else logger.info)("[REAL] {}", msg)


def _tell(text: str) -> None:
    """One message to the owner about a real trade (Telegram when it is set up). Never raises."""
    try:
        import alerts
        alerts.send_now("REAL MONEY: " + _scrub(text))
    except Exception:
        pass


_TOLD: dict = {}


def _tell_once(key, text: str) -> None:
    """The same thing is said to the owner once a day (and once more after a restart)."""
    day = now_ist().date().isoformat()
    if _TOLD.get(key) == day:
        return
    _TOLD[key] = day
    _tell(text)


def _mine() -> bool:
    """May this process work on the pilot's records? False, said once a day, while another program holds the lock."""
    if _only_program():
        return True
    logger.error("[REAL] another program holds the pilot's lock file: this one reads and sends nothing")
    _tell_once("program", "another copy of the app is running the pilot on the same records, so this one sends nothing "
                          "and looks after nothing. Only one copy of the app may run.")
    return False


# ── settings ──────────────────────────────────────────────────────────────────────────────────────────────────────────
def listed() -> tuple:
    return tuple(x.strip() for x in str(getattr(settings, "live_pilot_strategies", "") or "").split(",") if x.strip())


def wanted(agent: str) -> bool:
    """Cheap: could the pilot act for this agent at all (on, listed, supported)?"""
    return bool(getattr(settings, "live_pilot_enabled", False)) and agent in SUPPORTED and agent in listed()


def lots() -> int:
    try:
        return max(0, min(int(getattr(settings, "live_pilot_lots", 1)), MAX_LOTS))
    except (TypeError, ValueError, OverflowError):
        return 0


def _until() -> Optional[date]:
    try:
        return date.fromisoformat(str(getattr(settings, "live_pilot_until", "") or "").strip())
    except ValueError:
        return None


def _fixed_address_ok() -> bool:
    from live_readiness import _ip_ok
    return _ip_ok(getattr(settings, "kite_static_ip", ""))


def _relay_ok() -> bool:
    """LIVE_PILOT_PROXY is empty (orders leave from this machine) or a whole address, http://name:password@host:port.
    Anything else - a comment left behind the '=' in a settings file, a host without its port - would make every order
    fail on its way out."""
    proxy = str(getattr(settings, "live_pilot_proxy", "") or "").strip()
    if not proxy:
        return True
    try:
        from urllib.parse import urlsplit
        u = urlsplit(proxy)
        return (u.scheme in ("http", "https") and bool(u.hostname) and u.port is not None and not u.path.strip("/")
                and not u.query and not u.fragment and not any(c.isspace() for c in proxy))
    except ValueError:
        return False


def _sebi_state() -> str:
    try:
        from sebi_compliance import sebi_compliance
        return str(sebi_compliance.status().get("state") or "")
    except Exception:
        return ""


def _limit(name: str) -> float:
    """Rs: a loss limit from the settings. One that cannot be read, is no number, is not finite or is not above zero
    is 0 = nothing is allowed ("inf" would be no limit at all, so it is not taken as one)."""
    try:
        x = float(getattr(settings, name, 0.0))
    except (TypeError, ValueError, OverflowError):
        return 0.0
    return x if math.isfinite(x) and x > 0 else 0.0


def _stop_on() -> bool:
    """May the pilot close a structure when its paper structure's loss limit is reached? (LIVE_PILOT_STOP)"""
    return bool(getattr(settings, "live_pilot_stop", False))


def _paper_structure(agent: str, gid: str) -> Optional[dict]:
    """The paper agent's own record of structure `gid`; None when it cannot be read."""
    try:
        sp = (getattr(_agent(agent), "structures", None) or {}).get(gid)
        return dict(sp) if isinstance(sp, dict) else None
    except Exception:
        return None


def _stop_x(sp: Optional[dict]) -> float:
    """The loss limit written into a paper structure when it was opened (multiples of the credit); 0 = none."""
    try:
        x = float((sp or {}).get("stop_x") or 0.0)
    except (TypeError, ValueError):
        return 0.0
    return x if math.isfinite(x) and x > 0 else 0.0


def _work_day(s: dict) -> str:
    """The one day the pilot sends orders for this structure's unfinished way: the day its stop began, else its
    entry day."""
    return str((s.get("stop") or {}).get("day") or s.get("day") or "")


def _realised(st: dict, day: Optional[str] = None, stop: bool = False) -> float:
    """Rs: the booked real results (of one day). stop=True: as the loss stops count them - a structure closed outside
    the app whose closing trades were not found counts as its worst loss."""
    return float(sum((r.get("stop_as", r.get("net", 0.0)) if stop else r.get("net", 0.0))
                     for r in st["trades"] if day is None or r.get("day") == day))


def _worst_of(s: dict) -> float:
    """Rs: the most this structure can still lose: an open, complete one at its real prices; any other at the worst
    of any part of it (`worst_partial`)."""
    if s.get("status") == "open" and s.get("worst_real") and not _stop_x(s):     # one with a loss limit can be closed
        return float(s["worst_real"])                                             # on the way, at worse prices
    return max(float(s.get(k) or 0.0) for k in ("worst_partial", "worst_at_limits", "worst_real"))


def loss_room(st: dict) -> float:
    """Rs: what is left of LIVE_PILOT_TOTAL_LOSS_STOP for a new structure's worst loss: the limit, plus the real result
    so far as the stops count it, minus the worst loss of every structure that has not ended."""
    at_risk = sum(_worst_of(s) for s in st["structures"].values() if s["status"] not in DONE)
    return round(_limit("live_pilot_total_loss_stop") + _realised(st, stop=True) - at_risk, 2)


def checks(agent: str, now: Optional[datetime] = None) -> list[dict]:
    """Every condition of a real entry for `agent`, in order: [{check, ok, detail}]."""
    now = now or now_ist()
    day = now.date().isoformat()
    out = []

    def add(key, ok, detail=""):
        out.append({"check": key, "ok": bool(ok), "detail": detail})

    add("on", getattr(settings, "live_pilot_enabled", False), "LIVE_PILOT_ENABLED")
    add("app_in_paper_mode", settings.trading_mode == "PAPER", "the pilot runs beside the paper app only")
    add("agent_supported", agent in SUPPORTED, f"supported: {', '.join(SUPPORTED)}")
    add("agent_listed", agent in listed(), "LIVE_PILOT_STRATEGIES")
    until = _until()
    add("last_day", until is not None and now.date() <= until,
        f"LIVE_PILOT_UNTIL={getattr(settings, 'live_pilot_until', '') or '(unset)'}")
    add("lots", lots() >= 1, f"LIVE_PILOT_LOTS={getattr(settings, 'live_pilot_lots', 0)} (at most {MAX_LOTS})")
    add("fixed_address", _fixed_address_ok(), "KITE_STATIC_IP: the address registered with the broker")
    add("relay_address", _relay_ok(), "LIVE_PILOT_PROXY: empty, or a whole address http://name:password@host:port")
    add("trading_day", is_trading_day(now.date()))
    t0 = SUPPORTED.get(agent, {}).get("entry")
    start = datetime.combine(now.date(), t0) if t0 else None
    add("entry_window", start is not None and start <= _naive(now) < start + timedelta(seconds=ENTRY_LATE_S),
        f"{t0.strftime('%H:%M:%S') if t0 else '-'} + {ENTRY_LATE_S} s")
    on = bool(getattr(settings, "live_pilot_enabled", False))       # the two that touch the disk: only while it is on
    add("only_program", on and _only_program(), "no other program runs the pilot on these records")
    try:
        st = _load()
    except PilotError as exc:
        add("state_readable", False, str(exc))
        return out
    add("state_readable", True)
    add("state_writable", on and _writable(), "a file can be written beside the records")
    add("first_try_today", not st["attempts"].get(agent, {}).get(day), "one try a day")
    add("no_structure_open", not any(s["agent"] == agent and s["status"] not in DONE for s in st["structures"].values()))
    try:                                                   # a paper rule with a loss limit is repeated only with LIVE_PILOT_STOP
        limit = float(getattr(_agent(agent), "stop_x", lambda: 0.0)() or 0.0)
    except Exception:
        limit = 1.0
    add("loss_limit", not limit or _stop_on(), "the paper agent's loss limit is off, or LIVE_PILOT_STOP is on (the real "
                                               "structure is then closed when the paper one is stopped)")
    add("nothing_unfinished", not any(s["status"] in UNSAFE for s in st["structures"].values()),
        "an unfinished entry or way out comes first")
    used = int(st["orders_by_day"].get(day, 0))
    add("order_room", used + ENTRY_ROOM <= MAX_ORDERS_DAY, f"{used} of {MAX_ORDERS_DAY} real orders used today")
    add("kill_switch_clear", _sebi_state() == "ACTIVE")
    add("day_loss_stop", -_realised(st, day, stop=True) < _limit("live_pilot_day_loss_stop"),
        f"real result today, as the stop counts it: Rs {_realised(st, day, stop=True):,.0f}")
    add("total_loss_stop", -_realised(st, stop=True) < _limit("live_pilot_total_loss_stop"),
        f"real result so far, as the stop counts it: Rs {_realised(st, stop=True):,.0f}")
    return out


def gate(agent: str, now: Optional[datetime] = None) -> Optional[str]:
    """None = a real entry for `agent` may start now; else the first condition that fails."""
    for c in checks(agent, now):
        if not c["ok"]:
            return c["check"]
    return None


# ── prices ────────────────────────────────────────────────────────────────────────────────────────────────────────────
def _up(x: float) -> float:
    return round(math.ceil(round(x / TICK, 6)) * TICK, 2)


def _down(x: float) -> float:
    return round(math.floor(round(x / TICK, 6)) * TICK, 2)


def limit_price(side: str, q: dict, band: float) -> Optional[float]:
    """The LIMIT of an order that should fill at once: a buy sits `band` (at least two ticks) above the best offer, a
    sale as far below the best bid, on the exchange's tick. The last price stands in for a missing side. None without
    any price."""
    q = q or {}
    ref = float((q.get("ask") or q.get("ltp") or 0) if side == "BUY" else (q.get("bid") or q.get("ltp") or 0))
    if not (math.isfinite(ref) and ref > 0):
        return None
    pad = max(2 * TICK, band * ref)
    return _up(ref + pad) if side == "BUY" else max(TICK, _down(ref - pad))


def quote_ok(q: Optional[dict], now: datetime) -> Optional[str]:
    """None when the quote is a normal two-sided book of this minute, else why it is not."""
    q = q or {}
    bid, ask = float(q.get("bid") or 0), float(q.get("ask") or 0)
    if not (math.isfinite(bid) and math.isfinite(ask) and bid > 0 and ask > 0):
        return "one_sided"
    if ask < bid:
        return "crossed"
    if ask - bid > max(MAX_SPREAD_ABS, MAX_SPREAD_PCT * (ask + bid) / 2):
        return "wide_spread"
    ts = _when(str(q.get("ts") or "").strip())
    if ts is None:
        return "no_time"
    if abs((_naive(now) - ts).total_seconds()) > QUOTE_MAX_AGE_S:
        return "stale"
    return None


_quote_at = [float("-inf")]


def _quotes(instruments: list[str]) -> dict:
    """The pilot's one quote reader. The broker answers one quote request a second, and at 15:00:00 the paper agents
    ask too: the pilot's own requests are QUOTE_GAP_S apart, and one that fails is tried again (QUOTE_TRIES in all;
    reading twice does no harm). Raises the last error."""
    err: Optional[Exception] = None
    for i in range(QUOTE_TRIES):
        wait = min(QUOTE_GAP_S, _quote_at[0] + QUOTE_GAP_S - _mono())     # never longer than the gap, whatever the clock
        if wait > 0:
            _sleep(wait)
        _quote_at[0] = _mono()
        try:
            return _broker.quotes(instruments)
        except Exception as exc:
            err = exc
            logger.warning("[REAL] a quote request failed ({}): {}", _err(exc, 120),
                           "it is tried again" if i + 1 < QUOTE_TRIES else f"that was try {QUOTE_TRIES} of {QUOTE_TRIES}")
    raise err


def expiry_margin(sold: list) -> float:
    """Rs: what the exchange asks MORE on the expiry day for options sold, [(strike, units)]: EXPIRY_MARGIN_PCT of the
    contract value of each. The highest strike sold stands in for the index level: a little too much, never too
    little, for a call sold above the market."""
    if not sold:
        return 0.0
    return round(EXPIRY_MARGIN_PCT * max(float(k) for k, _ in sold) * sum(int(u) for _, u in sold), 2)


def _expiry_day(s: dict) -> date:
    """The day the structure's contracts expire: the day on file or, when that day has no session (a holiday declared
    after the entry), the last session before it - the exchange's own rule."""
    d = date.fromisoformat(s["expiry"])
    for _ in range(10):
        if is_trading_day(d):
            break
        d -= timedelta(days=1)
    return d


def _sign(leg: dict) -> int:
    return 1 if leg["side"] == "BUY" else -1


def _is_price(x) -> bool:
    try:
        return math.isfinite(float(x)) and float(x) >= 0
    except (TypeError, ValueError):
        return False


def worst_loss(legs: list[dict], prices: list[float], qty: int) -> float:
    """Rs: the largest loss at expiry of option legs traded at `prices`; inf when it has no limit. The payoff is a
    straight line between strikes, so its lowest point is at 0, at a strike, or above the highest strike - and there
    only when more calls are sold than bought. A price that is no price (missing, not finite, below zero) or a
    quantity that is none: the loss is not known, so it has no limit either."""
    if sum(_sign(leg) for leg in legs if leg["opt"] == "CE") < 0:
        return math.inf
    if not _is_price(qty) or not qty > 0 or len(prices) != len(legs) or not all(_is_price(x) for x in prices):
        return math.inf

    def pay(S):
        return sum(_sign(leg) * ((max(0.0, S - leg["strike"]) if leg["opt"] == "CE" else max(0.0, leg["strike"] - S)) - p)
                   for leg, p in zip(legs, prices))

    return round(max(0.0, -min(pay(S) for S in [0.0] + [float(leg["strike"]) for leg in legs])) * qty, 2)


def worst_partial(legs: list[dict], prices: list[float], qty: int) -> float:
    """Rs: the largest loss at expiry of ANY part of the structure that the pilot can be left holding: every set of
    its legs in which each option sold has its bought one behind it. An entry or a way out can stop anywhere, and what
    is held then may have to stay to expiry (kill switch, an order whose end was never seen, the broker out of reach).
    The loss is a straight line in every leg's quantity, so part-filled legs lose no more than one of these sets."""
    worst = 0.0
    for mask in range(1, 1 << len(legs)):
        part = [i for i in range(len(legs)) if mask >> i & 1]
        if any(sum(_sign(legs[i]) for i in part if legs[i]["opt"] == opt) < 0 for opt in ("CE", "PE")):
            continue                                    # a sold option without its bought one: the pilot never holds it
        worst = max(worst, worst_loss([legs[i] for i in part], [prices[i] for i in part], qty))
    return round(worst, 2)


def order_cost(side: str, value: float) -> float:
    """Rs: the estimated charges of one filled option order (costs.py's rates: brokerage, STT on a sale, exchange,
    SEBI, stamp duty on a purchase, GST)."""
    import costs
    if value <= 0:
        return 0.0
    r = costs._RATES["option"]
    bro = r["bro"][2]
    exch, sebi = value * r["exch"], value * costs.SEBI
    stt = value * (r["stt_sell"] if side == "SELL" else r["stt_buy"])
    stamp = value * r["stamp"] if side == "BUY" else 0.0
    return round(bro + stt + exch + sebi + stamp + costs.GST * (bro + exch + sebi), 2)


# ── orders ────────────────────────────────────────────────────────────────────────────────────────────────────────────
def _tag(purpose: str, i: int) -> str:
    """Letters and digits only, 16 characters, never used twice: the order can be found at the broker by it."""
    return f"RP{purpose[:1].upper()}{int(i) % 10}{uuid.uuid4().hex[:12]}"


def _net(leg: dict) -> int:
    """The leg's real position from its own orders' fills: bought minus sold."""
    return sum((1 if o["side"] == "BUY" else -1) * int(o.get("filled") or 0) for o in leg["orders"])


def _pending(s: dict) -> bool:
    return any(o["status"] not in FINAL for leg in s["legs"] for o in leg["orders"])


def _in_flight(s: dict) -> bool:
    """An order the app can follow (it has the broker's number) has not ended: what it fills will be read from the
    order itself, so until then the broker's positions say nothing about the app's records. An order WITHOUT a number
    (its answer was lost) is different: the app cannot read its fills at all, so what it traded can only be found in
    the broker's positions and trades."""
    return any(o["status"] not in FINAL and o.get("oid") for leg in s["legs"] for o in leg["orders"])


def _read(o: dict) -> None:
    """Bring one order record up to date from the broker. A record without an order id (the answer to the request
    never came) is looked for by its tag; until the broker's order list shows it, its fate stays unknown."""
    if o["status"] in FINAL:
        return
    try:
        if not o.get("oid"):
            found = next((x["oid"] for x in _broker.orders() if x.get("tag") == o["tag"] and x.get("oid")), "")
            if not found:
                o["looks"] = int(o.get("looks") or 0) + 1
                return
            o["oid"] = found
        r = _broker.order(o["oid"])
        if not r.get("status"):
            return                             # the broker has no row for it (yet, or any more): nothing learned
        o["status"] = r["status"]
        if int(r.get("filled") or 0) >= int(o.get("filled") or 0):      # a filled quantity never shrinks
            o["filled"], o["avg"] = int(r.get("filled") or 0), float(r.get("avg") or 0.0)
        if r.get("msg"):
            o["msg"] = _short(r["msg"], 300)
    except Exception as exc:
        o["msg"] = "read failed: " + _err(exc, 200)


def _follow(st: dict, o: dict, wait: float = TRACK_S, guard=None) -> None:
    """Follow one order to its end: read it every second; what is still open after `wait` seconds is cancelled.
    `guard` (an order of an entry or a way out): asked after every read that finds the order still open. When it names
    a reason - the broker's positions show a trade that is not the app's - the order is cancelled at once."""
    end = _mono() + wait
    while True:
        _read(o)
        if o["status"] in FINAL or _mono() >= end:
            break
        why = guard() if guard is not None else None
        if o["status"] in FINAL:               # the guard reads the order once more itself
            break
        if why:
            o["early"] = _short(why, 200)
            break
        _sleep(POLL_S)
    if o["status"] not in FINAL and o.get("oid"):
        try:
            _broker.cancel(o["oid"])
        except Exception as exc:
            o["msg"] = "cancel failed: " + _err(exc, 200)
        end = _mono() + CANCEL_WAIT_S
        while True:
            _read(o)
            if o["status"] in FINAL or _mono() >= end:
                break
            _sleep(POLL_S)
    _save_soft(st)


def _stray(s: dict, leg: dict, o: dict, base: int, seen: dict) -> Optional[str]:
    """One look at the broker's positions while the order `o` of `leg` is open; `base` is what the leg held before it.
    A reason when they show a trade in the structure's contracts that is not the app's - the order must not stay open
    then: filled, it could leave an option sold without its bought one, or buy what somebody has bought back already -
    or when they could not be read WATCH_BLIND times in a row. The order's own contract can show its fills a moment
    before or after the order's status does: there only a move in the order's own direction beyond its fills counts,
    and only after the order was read once more."""
    try:
        pos = _broker.positions()
    except Exception as exc:
        seen["blind"] = seen.get("blind", 0) + 1
        logger.warning("[REAL] the broker's positions are unavailable while an order is open: {}", _err(exc))
        return "the broker's positions cannot be read while the order is open" if seen["blind"] >= WATCH_BLIND else None
    seen["blind"] = 0
    sign = 1 if o["side"] == "BUY" else -1
    for other in s["legs"]:
        have = int(pos.get(_leg_key(other), 0))
        if other is not leg:
            if have != _net(other):
                return f"{other['symbol']}: the app's records hold {_net(other)}, the broker shows {have}"
        elif sign * (have - base - sign * int(o.get("filled") or 0)) > 0:
            _read(o)
            if o["status"] not in FINAL and sign * (have - base - sign * int(o.get("filled") or 0)) > 0:
                return (f"{leg['symbol']}: the broker shows {have}, the app's own orders account for "
                        f"{base + sign * int(o.get('filled') or 0)}")
    return None


def _send(st: dict, leg: dict, side: str, qty: int, limit: float, purpose: str, s: Optional[dict] = None) -> dict:
    """One real LIMIT order, written to the state file before it leaves and followed to its end. `s` (the structure
    the leg belongs to): while the order is open the broker's positions in the structure's contracts are watched, and
    the order is cancelled at once when they show a trade that is not the app's (`_stray`)."""
    state = _sebi_state()
    if state == "KILLED":
        raise PilotError("the kill switch is set: no real order is sent")
    if state not in ("ACTIVE", "PAUSED"):
        raise PilotError("the kill switch cannot be read: no real order is sent")
    if not _order_time(now_ist()):
        raise PilotError(f"no real order starts outside {MARKET_OPEN:%H:%M}-{ORDER_UNTIL:%H:%M} on a trading day")
    day = now_ist().date().isoformat()
    n = int(st["orders_by_day"].get(day, 0))
    if n >= MAX_ORDERS_DAY:
        raise PilotError(f"the day's limit of {MAX_ORDERS_DAY} real orders is reached")
    if int(qty) <= 0 or not float(limit) > 0:
        raise PilotError(f"no order for {qty} at {limit}")
    base = _net(leg)
    o = {"tag": _tag(purpose, leg.get("i", 0)), "oid": "", "side": side, "qty": int(qty), "limit": float(limit),
         "purpose": purpose, "status": "SENDING", "filled": 0, "avg": 0.0, "msg": "", "t": _iso(now_ist())}
    leg["orders"].append(o)
    st["orders_by_day"][day] = n + 1
    try:
        _save(st)
    except OSError as exc:                     # not on file = not sent: no order the records do not know of
        leg["orders"].remove(o)
        st["orders_by_day"][day] = n
        raise PilotError(f"the state file cannot be written ({_short(exc)}): no real order is sent") from exc
    try:
        o["oid"] = _broker.place(leg["symbol"], leg["exchange"], side, int(qty), leg["product"], float(limit), o["tag"])
        o["status"] = "SENT"
    except Exception as exc:
        o["status"] = "REJECTED" if _definite(exc) else "UNKNOWN"
        o["msg"] = _err(exc)
    _save_soft(st)                             # from here on the order is followed, written or not
    if o["status"] != "REJECTED":
        seen: dict = {}
        _follow(st, o, guard=(lambda: _stray(s, leg, o, base, seen)) if s is not None else None)
    _event(st, f"{purpose} {side} {qty} {leg['symbol']} limit {limit:.2f}: {o['status']} filled {o['filled']} at "
               f"{o['avg']:.2f}{' - ' + o['msg'] if o['msg'] and o['status'] != 'COMPLETE' else ''}"
               f"{' - cancelled early: ' + o['early'] if o.get('early') else ''}",
           error=o["status"] not in ("COMPLETE", "CANCELLED") or bool(o.get("early")))
    _save_soft(st)
    return o


def _market_open(now: datetime) -> bool:
    return is_trading_day(now.date()) and MARKET_OPEN <= now.time() < MARKET_CLOSE


def _order_time(now: datetime) -> bool:
    """May a real order start now? A trading day, from the open until ORDER_UNTIL: an order lives up to TRACK_S +
    CANCEL_WAIT_S seconds, and none may still be open when the pilot's own day ends (MARKET_CLOSE)."""
    return is_trading_day(now.date()) and MARKET_OPEN <= now.time() < ORDER_UNTIL


def _compare_time(now: datetime) -> bool:
    return is_trading_day(now.date()) and MARKET_OPEN <= now.time() < COMPARE_UNTIL


def _leg_key(leg: dict) -> tuple:
    return leg["exchange"], leg["symbol"], leg["product"]


def _bare(legs: list[dict], have: dict) -> list[str]:
    """The kinds (CE / PE) of which the positions `have` hold more options sold than bought among `legs`' contracts:
    a sold option without its bought one."""
    return [opt for opt in ("CE", "PE")
            if sum(int(have.get(_leg_key(leg), 0)) for leg in legs if leg.get("opt") == opt) < 0]


BARE = " BY THE BROKER'S POSITIONS AN OPTION SOLD IS WITHOUT ITS BOUGHT ONE ({}): look at the broker's own app NOW."


def _agrees(s: dict, tries: int = AGREE_TRIES) -> Optional[bool]:
    """Do the broker's positions in the structure's contracts equal the app's own records? True / False, or None when
    the broker's positions cannot be read. A difference counts only after `tries` looks a second apart (a fill can
    reach the positions a moment after the order's status); it is kept in s["broker_diff"]."""
    want = {_leg_key(leg): _net(leg) for leg in s["legs"]}
    have = None
    for i in range(max(1, tries)):
        try:
            pos = _broker.positions()
            have = {k: int(pos.get(k, 0)) for k in want}
            if have == want:
                for k in ("broker_diff", "broker_bare"):
                    s.pop(k, None)
                return True
        except Exception as exc:
            have = None
            logger.warning("[REAL] the broker's positions are unavailable: {}", _err(exc))
        if i + 1 < tries:
            _sleep(POLL_S)
    if have is None:
        return None
    s["broker_diff"] = [{"symbol": k[1], "app": want[k], "broker": have[k]} for k in want if want[k] != have[k]]
    s["broker_bare"] = _bare(s["legs"], have)
    if not s["broker_bare"]:
        s.pop("broker_bare")
    return False


def _attention(st: dict, s: dict, why: str) -> bool:
    """An entry's way out could not be finished now. It is tried again, further and further apart, until ORDER_UNTIL
    on the entry day; after that the pilot takes its hands off the structure (`tick`). The owner is told what is
    held and asked NOT to trade these contracts by hand before then: the pilot's next order and theirs could cross."""
    s["status"] = "needs_attention"
    s["tries"] = int(s.get("tries") or 0) + 1
    again = now_ist() + timedelta(minutes=min(15, s["tries"]))
    s["retry_at"] = _iso(again)
    s["attention"] = why
    held = {leg["symbol"]: _net(leg) for leg in s["legs"] if _net(leg)}
    text = (f"{s['rid']} NEEDS ATTENTION: {why}. Real position by the app's records: {held or 'none'}"
            f"{' (' + ('' if s.get('stop') else 'entry given up: ') + str(s['why']) + ')' if s.get('why') else ''}. "
            + (f"The pilot tries again at {s['retry_at'][11:16]}" if again.time() < ORDER_UNTIL else
               "The pilot does not try again today")
            + f"; after {ORDER_UNTIL:%H:%M} {'today' if s.get('stop') else 'on the entry day'} it never trades this "
              "structure again and tells you what "
              "is left. Until then do NOT trade these contracts yourself in the broker's own app: the pilot's orders "
              "and yours could cross.")
    _event(st, text, error=True)
    said = [now_ist().date().isoformat(), why.split("(")[0].split(":")[0].strip()]
    tell = s.get("told") != said               # the same kind of reason is said once a day, however often it is tried
    s["told"] = said
    _save(st)
    if tell:
        _tell(text)
    return False


def _hands_off(st: dict, s: dict, orders: list[str], why: str = "") -> None:
    """The pilot takes its hands off a structure for good: it sends nothing more for it, ever. Two reasons.
    `orders`: a day ended and the app has not seen how these orders of the structure ended. They may have traded, so
    its records may be incomplete. `why`: its entry day is over and the entry or its way out is not finished - the
    pilot trades a structure on its entry day only, so that from then on none of its orders can cross the owner's.
    What the account holds of it is bought options, or sold options with their bought ones behind them; it stays to
    its expiry unless the owner closes it."""
    s["hands_off"] = True
    s["status"] = "needs_attention"
    for k in ("retry_at", "differed") + (("agree_seen", "agree_last", "gone_seen", "diff_seen") if orders else ()):
        s.pop(k, None)
    should = _held(s)                          # the app's own orders and the trades made outside it
    held = {k[1]: v for k, v in should.items() if v}
    bare = sorted(set(_bare(s["legs"], should)) | set(s.get("broker_bare") or []))
    if orders:
        s["unseen"] = list(orders)
        s["attention"] = (f"the app never saw how {', '.join(orders)} ended, so its records may be incomplete: it "
                          "sends nothing more for this structure. Look at it in the broker's own app")
        text = (f"{s['rid']} NEEDS YOU: {s['attention']}. By the app's records the account holds {held or 'nothing'} "
                f"of it; what is really there is covered (no sold option without its bought one) and can stay to its "
                f"expiry on {s['expiry']}, or be closed in the broker's own app.")
    else:
        s["attention"] = (f"{why}: the pilot "
                          + ("works on a way out on the day it began only" if s.get("stop") else
                             "trades a structure on its entry day only") + " and sends nothing more for this one")
        text = (f"{s['rid']} NEEDS YOU: {s['attention']}. By the app's records the account holds "
                f"{held or 'nothing'} of it"
                + (": check that in the broker's own app" if not held or bare else
                   f"; that is covered (no sold option without its bought one) and can stay to its expiry on "
                   f"{s['expiry']}, or you can close it in the broker's own app")
                + ". From now on no order of the pilot's can cross yours."
                + (BARE.format(", ".join(bare)) if bare else ""))
    _event(st, text, error=True)
    _save(st)
    _tell(text)


def _differs(st: dict, s: dict, ok: Optional[bool]) -> bool:
    """The look before an order did not find the broker's positions equal to the app's records: nothing is sent. After
    a difference the way out goes on only when the 5-minute comparison has found them equal again (`tick`)."""
    if ok is None:
        return _attention(st, s, "the broker's positions cannot be read: nothing is sent")
    s["differed"] = _iso(now_ist())
    s.pop("agree_seen", None)
    bare = ("." + BARE.format(", ".join(s["broker_bare"])).rstrip(".")) if s.get("broker_bare") else ""
    return _attention(st, s, f"the broker's positions differ from the app's records ({s.get('broker_diff')}): nothing "
                             f"is sent{bare}")


def _settle_low(held: list) -> float:
    """Rs: the lowest value at expiry of the holdings [(CE / PE, strike, units; sold = below zero)]: at 0 or at a
    strike; -inf when more calls are sold than bought."""
    if sum(n for opt, _k, n in held if opt == "CE") < 0:
        return -math.inf

    def value(S):
        return sum(n * (max(0.0, S - k) if opt == "CE" else max(0.0, k - S)) for opt, k, n in held)

    return min(value(S) for S in [0.0] + [k for _opt, k, _n in held])


def _buy_back_cap(s: dict, leg: dict) -> float:
    """Rs a unit: the most a way out pays to buy back this option sold. Its bought option stays behind it, so held to
    the expiry the pair loses at most the distance between the two strikes. And after the purchase the structure must
    not be able to lose more than the worst loss on file: what was paid so far, this purchase, and the worst that the
    REST can still lose at its expiry. So while the other option sold is still held, only little may be paid (the rest
    can still lose a whole pair): of two options sold the cheap one goes first, and the dear one only when no other is
    left sold. Paying more would turn a loss with a limit into a larger one: above it the option stays, covered, to
    its expiry."""
    units = -_net(leg)
    cover = [x for x in s["legs"] if x is not leg and x.get("opt") == leg.get("opt") and x.get("side") == "BUY"]
    if units <= 0 or not cover:
        return 0.0
    top = abs(float(cover[0]["strike"]) - float(leg["strike"]))
    worst = _worst_of(s)
    if worst > 0:
        rest = [(str(x.get("opt")), float(x["strike"]), _net(x)) for x in s["legs"] if x is not leg]
        top = min(top, (worst + _cash(s)[0] + _settle_low(rest)) / units)
    return max(0.0, _down(top)) if math.isfinite(top) else 0.0


def _flatten(st: dict, s: dict) -> bool:
    """Bring every leg's real position to zero. Options sold are bought back first; the bought ones are sold only when
    none is left sold - by the app's records AND by the broker's positions. Nothing is sent while an order's fate is
    unknown or while the broker's positions differ from the app's records, and nothing at all for a structure whose
    records may be incomplete (`hands_off`). True when the structure is flat."""
    if s.get("hands_off"):
        return False
    s["status"] = "unwinding"
    _save(st)
    for leg in s["legs"]:
        for o in leg["orders"]:
            if o["status"] not in FINAL:
                _follow(st, o, wait=0.0)
    if _pending(s):
        return _attention(st, s, "an order's fate is not known yet: nothing more is sent until the broker shows it "
                                 "or the day has ended")
    late = f"it is {ORDER_UNTIL:%H:%M} or later: no further order is sent today"
    dear = ""
    for short in WAY_OUT:
        for band in UNWIND_BANDS:
            todo = [leg for leg in s["legs"] if (_net(leg) < 0 if short else _net(leg) > 0)]
            if not todo:
                break
            if not _order_time(now_ist()):
                return _attention(st, s, late)
            ok = _agrees(s)
            if ok is not True:
                return _differs(st, s, ok)
            try:
                q = _quotes([f"{leg['exchange']}:{leg['symbol']}" for leg in todo])
            except Exception as exc:
                return _attention(st, s, f"no quotes for the way out ({_short(exc)}): nothing is sent")
            if short:                          # of two options sold the cheap one first (`_buy_back_cap`)
                todo.sort(key=lambda leg: float((q.get(leg["symbol"]) or {}).get("ask") or math.inf))
            for leg in todo:
                if not _order_time(now_ist()):
                    return _attention(st, s, late)
                ok = _agrees(s)                # a look at the broker before EVERY order: never one look for several
                if ok is not True:
                    return _differs(st, s, ok)
                side = "BUY" if short else "SELL"
                book = q.get(leg["symbol"]) or {}
                px = limit_price(side, book, band)
                if px is None:
                    continue
                if short:
                    top, ask = _buy_back_cap(s, leg), float(book.get("ask") or book.get("ltp") or 0)
                    if not top >= ask:
                        dear = (f" ({leg['symbol']} costs Rs {ask:,.2f} a unit to buy back; "
                                + ("while the other option sold is still held, paying that could lose more than the "
                                   "structure's worst loss" if any(_net(x) < 0 for x in s["legs"] if x is not leg) else
                                   f"held to its expiry it can lose no more than Rs {top:,.2f}") + ")")
                        continue
                    px = min(px, top)
                try:
                    o = _send(st, leg, side, abs(_net(leg)), px, "unwind", s)
                except PilotError as exc:
                    return _attention(st, s, str(exc))
                if o["status"] not in FINAL:
                    return _attention(st, s, "an order's fate is not known yet: nothing more is sent until the broker "
                                             "shows it or the day has ended")
        if short and any(_net(leg) < 0 for leg in s["legs"]):
            return _attention(st, s, f"an option sold could not be bought back{dear}: the bought options stay as its "
                                     "cover")
    if any(_net(leg) != 0 for leg in s["legs"]):
        return _attention(st, s, "a bought option could not be sold")
    ok = _agrees(s)
    if ok is not True:
        return _differs(st, s, ok)
    trades = _trades_today()                   # a sale and its buy-back by hand meanwhile are only in the day's trades
    if trades is None:
        return _attention(st, s, "nothing is held any more, but the broker's trade list cannot be read: the result is "
                                 "booked when it can")
    _take_outside(s, trades, now_ist().date().isoformat())
    stop = bool(s.get("stop"))
    s["status"] = "stopped" if stop else "aborted"
    for k in ("retry_at", "attention", "differed"):
        s.pop(k, None)
    if stop:                                   # trades the app could not read may be behind an earlier difference
        _book(st, s, "stopped", unknown=bool(s.get("mismatch_day")),
              note=(f"the broker's positions differed from the app's records on {s['mismatch_day']}: the result is "
                    "unknown (see the broker's contract notes) and counts as the worst loss for the stops")
              if s.get("mismatch_day") else "")
    elif _outside_rows(s) or any(int(o.get("filled") or 0) for leg in s["legs"] for o in leg["orders"]):
        _book(st, s, "aborted")
    _event(st, f"{s['rid']}: no real position is left ({'' if stop else 'entry given up: '}{s.get('why', '')})")
    _save(st)
    return True


def _ended(s: dict) -> str:
    """What the owner is told when a way out has ended with nothing held."""
    if not s.get("stop"):
        return f"{s['rid']}: the unfinished entry was undone ({s.get('why', '')}). No real position is left."
    row = s.get("result") or {}
    return (f"{s['rid']} STOPPED ({s.get('why', '')}). No real position is left. "
            + ("The real result is unknown: " + str(row.get("note") or "") if row.get("unknown") else
               f"Estimated real result Rs {float(row.get('net') or 0.0):,.0f} (after Rs "
               f"{float(row.get('cost') or 0.0):,.0f} charges)."))


def _stop_due(s: dict, today: str) -> Optional[dict]:
    """The paper structure's record when the real structure `s` must be closed now, else None: s is a complete, open
    structure that carries a loss limit, is still the pilot's to trade, and its paper structure has been stopped."""
    if (s.get("status") != "open" or not _stop_x(s) or s.get("stop") or s.get("hands_off") or s.get("differed")
            or s.get("diff_seen") or s.get("unequal")      # a difference with the broker comes first (`reconcile`)
            or _pending(s) or _taken_over(s) or _expiry_day(s).isoformat() < today):
        return None
    sp = _paper_structure(s["agent"], s["paper_gid"])
    if sp is None:                             # right after a restart the paper book may not be back yet
        _PAPER_MISS[s["rid"]] = _PAPER_MISS.get(s["rid"], 0) + 1
        if _PAPER_MISS[s["rid"]] == PAPER_MISS_TELL:
            _tell_once((s["rid"], "paper", today), f"{s['rid']}: the paper structure it follows cannot be read, so "
                       "its loss limit is not watched until it can. It stays covered to its expiry unless you close "
                       "it.")
        return None
    _PAPER_MISS.pop(s["rid"], None)
    if not (sp.get("stopping") or sp.get("status") == "stopped"):
        return None
    if not (getattr(settings, "live_pilot_enabled", False) and _stop_on()):    # switched off = no new way out starts
        _tell_once((s["rid"], "stop_off", today), f"{s['rid']}: the paper structure was stopped at its loss limit, "
                   "but the pilot or its loss limit is switched off: the real one is NOT closed. It stays covered to "
                   "its expiry unless you close it.")
        return None
    return sp


PAPER_MISS_TELL = 5                 # minutes in a row without the paper structure before the owner is told
_PAPER_MISS: dict = {}


def _cash(s: dict) -> tuple[float, float]:
    """(Rs received minus paid over every filled order, estimated charges of those orders)."""
    cash = cost = 0.0
    for leg in s["legs"]:
        for o in leg["orders"]:
            v = float(o.get("avg") or 0.0) * int(o.get("filled") or 0)
            if v > 0:
                cash += v if o["side"] == "SELL" else -v
                cost += order_cost(o["side"], v)
    return round(cash, 2), round(cost, 2)


def _book(st: dict, s: dict, kind: str, settle: float = 0.0, extra_cost: float = 0.0, S: Optional[float] = None,
          note: str = "", unknown: bool = False) -> dict:
    """The real result of a finished structure, an ESTIMATE (the broker's contract note is the truth): the cash of
    the app's own filled orders + the cash of the trades made in its contracts outside the app that are on file
    + `settle` (the value at expiry of what was still held) - the charges of all of them. unknown=True: what was
    traded is not known completely - the row counts as nothing in the totals and, for the loss stops, as the
    structure's worst loss or what these figures show, whichever is worse."""
    cash, cost = _cash(s)
    more, more_cost = _outside_cash(s)
    cash, cost = round(cash + more, 2), round(cost + more_cost, 2)
    gross = round(cash + settle, 2)
    row = {"t": _iso(now_ist()), "day": now_ist().date().isoformat(), "rid": s["rid"], "agent": s["agent"],
           "paper_gid": s["paper_gid"], "kind": kind, "lots": s["lots"], "qty": s["qty"], "gross": gross,
           "cost": round(cost + extra_cost, 2), "net": round(gross - cost - extra_cost, 2), "estimate": True}
    if unknown:
        worst = max(float(s.get(k) or 0.0) for k in ("worst_partial", "worst_at_limits", "worst_real"))
        row.update(unknown=True, own_orders_net=row["net"], gross=0.0, cost=0.0, net=0.0,
                   stop_as=round(min(-abs(worst), row["net"]), 2))
    if S is not None:
        row["S"] = round(float(S), 2)
    if _outside_rows(s):
        row["outside_trades"] = len(_outside_rows(s))
    if s.get("unwatched"):                     # stretches up to a session's end in which the app did not compare
        row["unwatched"] = list(s["unwatched"])
    if note:
        row["note"] = note
    st["trades"].append(row)
    s["result"] = row
    return row


# ── the entry ─────────────────────────────────────────────────────────────────────────────────────────────────────────
def _agent(name: str):
    from agents.strategy_agents import ALL_AGENTS
    return ALL_AGENTS.get(name)


def paper_legs(agent: str, gid: str, today: date) -> tuple[list[dict], int, str]:
    """The legs of the paper structure `gid` the agent holds, as plain records: (legs in the agent's own order, the
    contract's lot, the expiry). Raises PilotError when it is not a structure the pilot may repeat."""
    a = _agent(agent)
    sp = (getattr(a, "structures", None) or {}).get(gid) or {}
    if a is None or sp.get("status") != "open":
        raise PilotError("no_paper_structure")
    pos = None
    for _ in range(3):                         # the agent lives on the event loop's thread; this runs beside it
        try:
            pos = sorted(list(a._legs_of(gid)), key=lambda p: p.meta.get("leg", 0))
            break
        except RuntimeError:
            continue
    if pos is None:
        raise PilotError("no_paper_structure")
    legs = [{"i": i, "symbol": p.symbol, "exchange": p.exchange, "product": p.product, "side": p.side,
             "opt": str(p.meta.get("opt") or ""), "strike": float(p.meta.get("strike") or 0),
             "expiry": str(p.meta.get("expiry") or ""), "orders": []} for i, p in enumerate(pos)]
    try:
        lot = int(sp.get("lot") or 0)
    except (TypeError, ValueError):
        lot = 0
    ok = (len(legs) == 4 and lot > 0 and all(leg["exchange"] == "NFO" and leg["product"] == "NRML"
                                             and leg["opt"] in ("CE", "PE") and leg["strike"] > 0
                                             and leg["symbol"].startswith("NIFTY") for leg in legs)
          and len({leg["expiry"] for leg in legs}) == 1 and len({leg["symbol"] for leg in legs}) == 4
          and sorted((leg["opt"], leg["side"]) for leg in legs) == [("CE", "BUY"), ("CE", "SELL"),
                                                                    ("PE", "BUY"), ("PE", "SELL")])
    if not ok:
        raise PilotError("not_a_condor")
    try:
        expires = date.fromisoformat(legs[0]["expiry"])
    except ValueError:
        raise PilotError("not_a_condor") from None
    if expires <= today:
        raise PilotError("expires_today")
    if math.isinf(worst_loss(legs, [0.0] * 4, 1)):
        raise PilotError("unlimited_risk")
    return legs, lot, legs[0]["expiry"]


def mirror_entry(agent: str, gid: str, now: Optional[datetime] = None) -> dict:
    """REAL MONEY: repeat the paper structure `gid` that `agent` has just opened with real orders. Returns what was
    done; never raises. Called by the scheduler right after the agent's own (paper) entry."""
    with _LOCK:
        out = {"agent": agent, "paper_gid": gid, "status": "skipped", "reason": ""}
        try:
            return _clean(_mirror_entry(agent, gid, now or now_ist(), out))
        except Exception as exc:               # anything unforeseen: stop, report, leave the rest to tick()
            _trace(f"{agent}: the real entry stopped")
            out.update(status="error", reason=_err(exc, 200))
            _tell(f"{agent}: the real entry stopped on an error ({out['reason']}). If an order had left, a real position "
                  "may be open: the next minute's check undoes it. Look at the broker's own app, but do NOT trade "
                  f"these contracts yourself before {ORDER_UNTIL:%H:%M} today: the pilot's orders and yours could cross.")
            return _clean(out)


def _skip(out: dict, why: str, st: Optional[dict] = None) -> dict:
    out["reason"] = why
    if why != "on":                            # switched off = silent
        if st is not None:
            _event(st, f"{out['agent']}: no real entry ({why})")
            _save(st)
        else:
            logger.info("[REAL] {}: no real entry ({})", out["agent"], _scrub(why))
        _tell_once((out["agent"], "no_entry"), f"{out['agent']}: no real entry today ({why})")
    return out


QUIET = ("not_cycle_day", "not_trading_day", "weekend")     # the paper agent's words for "no entry is due today"


def no_paper_entry(agent: str, out) -> Optional[str]:
    """The agent's paper entry opened nothing, so there is nothing to repeat. On a day an entry was due the owner is
    told why, once, and it is put on file when there is one. Returns what was said. Never raises, never an order."""
    try:
        why = str(out.get("reason") or "") if isinstance(out, dict) else "the paper entry failed, see the log"
        if not wanted(agent) or why in QUIET:
            return None
        text = f"{agent}: no real entry today - the paper strategy opened nothing ({why or 'no reason given'})"
        with _LOCK:
            try:
                if has_state() and _only_program():
                    st = _load()
                    _event(st, text)
                    _save(st)
                else:
                    logger.info("[REAL] {}", _scrub(text))
            except (PilotError, OSError) as exc:       # said all the same
                logger.error("[REAL] {} (not put on file: {})", _scrub(text), _err(exc))
        _tell_once((agent, "no_entry"), text)
        return _scrub(text)
    except Exception:
        _trace(f"{agent}: no_paper_entry")
        return None


def _mirror_entry(agent: str, gid: str, now: datetime, out: dict) -> dict:
    why = gate(agent, now)
    if why:
        return _skip(out, why)
    st = _load()
    day = now.date().isoformat()
    try:
        legs, lot, expiry = paper_legs(agent, gid, now.date())
    except PilotError as exc:
        return _skip(out, str(exc), st)
    limit_x = _stop_x(_paper_structure(agent, gid))
    if limit_x and not _stop_on():             # the paper structure has a loss limit the pilot may not repeat
        return _skip(out, "loss_limit", st)
    n_lots = lots()
    qty = n_lots * lot
    # 1. quotes: every leg a normal two-sided book of this minute; the account holds nothing in these contracts
    try:
        q = _quotes([f"{leg['exchange']}:{leg['symbol']}" for leg in legs])
    except Exception as exc:
        return _skip(out, f"no_quotes: {_short(exc)}", st)
    for leg in legs:
        bad = quote_ok(q.get(leg["symbol"]), now)
        if bad:
            return _skip(out, f"quote_{bad}: {leg['symbol']}", st)
    try:
        pos = _broker.positions()
    except Exception as exc:
        return _skip(out, f"positions_unknown: {_short(exc)}", st)
    held = {leg["symbol"]: int(pos.get((leg["exchange"], leg["symbol"], leg["product"]), 0)) for leg in legs}
    if any(held.values()):
        return _skip(out, f"account_holds_these_contracts: { {k: v for k, v in held.items() if v} }", st)
    limits = [limit_price(leg["side"], q[leg["symbol"]], ENTRY_BAND) for leg in legs]
    touch = [float(q[leg["symbol"]]["ask" if leg["side"] == "BUY" else "bid"]) for leg in legs]
    credit_touch = round(sum(-_sign(leg) * p for leg, p in zip(legs, touch)), 2)
    if credit_touch <= 0:
        return _skip(out, "no_credit", st)
    credit = sum(-_sign(leg) * px for leg, px in zip(legs, limits)) * qty      # what the limit prices leave, in Rs ...
    fees = sum(order_cost(leg["side"], px * qty) for leg, px in zip(legs, limits))       # ... against the four orders'
    if not credit > fees:                                                                # own charges
        return _skip(out, f"no_credit: Rs {credit:,.0f} at the limit prices against about Rs {fees:,.0f} of charges", st)
    # 2. the worst loss if every order fills at its limit - of the whole structure and of any part of it the pilot can
    #    be left holding - and the broker's own margin figure, plus what the exchange asks more on the expiry day
    whole = worst_loss(legs, limits, qty)
    worst = worst_partial(legs, limits, qty)
    cap = _limit("live_pilot_max_loss")
    if not worst <= cap:
        return _skip(out, f"max_loss: worst loss Rs {worst:,.0f} above the limit Rs {cap:,.0f}", st)
    room = loss_room(st)
    if not worst <= room:
        return _skip(out, f"loss_budget: worst loss Rs {worst:,.0f}, but Rs {max(room, 0.0):,.0f} is left of the total "
                          f"loss limit Rs {_limit('live_pilot_total_loss_stop'):,.0f}", st)
    try:
        need = _broker.basket_margin([{"exchange": leg["exchange"], "tradingsymbol": leg["symbol"],
                                       "transaction_type": leg["side"], "variety": "regular", "product": leg["product"],
                                       "order_type": "LIMIT", "quantity": qty, "price": px, "trigger_price": 0}
                                      for leg, px in zip(legs, limits)])
        free = _broker.available()
    except Exception as exc:
        return _skip(out, f"margin_unknown: {_short(exc)}", st)
    if not need > 0 or not free > 0:
        return _skip(out, "margin_unknown", st)
    extra = expiry_margin([(leg["strike"], qty) for leg in legs if leg["side"] == "SELL"])
    if need + extra > MARGIN_SHARE * free:
        return _skip(out, f"margin_short: needs Rs {need:,.0f} now and about Rs {extra:,.0f} more on the expiry day, "
                          f"free Rs {free:,.0f}", st)
    before = _trades_today()                   # trades of today in these contracts made BEFORE the structure exists
    if before is None:                         # are not its trades; without the list they could not be told apart
        return _skip(out, "trades_unknown: the broker's trade list cannot be read", st)
    # 3. the try is on file before the first order
    rid = f"REAL-{agent}-{day.replace('-', '')}"
    s = {"rid": rid, "agent": agent, "paper_gid": gid, "day": day, "expiry": expiry, "lots": n_lots, "lot": lot,
         "qty": qty, "status": "opening", "legs": legs, "credit_touch": credit_touch, "worst_at_limits": whole,
         "worst_partial": worst,
         "margin_needed": round(need, 2), "margin_expiry_extra": extra, "margin_free": round(free, 2),
         "started": _iso(now)}
    if limit_x:                                # closed when the paper structure is stopped (`tick`)
        s["stop_x"] = limit_x
    s["trades_before"] = [t["key"] for t in _take_outside(dict(s, legs=legs), before, day)]
    st["structures"][rid] = s
    st["attempts"].setdefault(agent, {})[day] = rid
    _event(st, f"{rid}: real entry starts - {n_lots} lot(s) x {lot}, credit at the book {credit_touch:.2f}, worst loss "
               f"Rs {whole:,.0f} (Rs {worst:,.0f} if it stops half-way), margin Rs {need:,.0f} of Rs {free:,.0f} free "
               f"(about Rs {extra:,.0f} more on the expiry day)")
    _save(st)
    out.update(rid=rid)
    # 4. the bought options first, a look at the broker before EVERY order (while an order is open the broker's
    #    positions are watched, `_stray`: they must have been seen equal to the records before it left) ...
    for leg in [x for x in legs if x["side"] == "BUY"]:
        ok = _agrees(s)
        if ok is not True:
            return _give_up(st, s, out, "before a purchase the broker's positions "
                            + ("could not be read" if ok is None else f"differed from the app's records "
                                                                      f"({s.get('broker_diff')})"))
        why = _entry_order(st, leg, "BUY", qty, limits[leg["i"]], s)
        if why:
            return _give_up(st, s, out, why)
    ok = _agrees(s)                            # ... and only when the broker shows both, the sold ones
    if ok is not True:
        return _give_up(st, s, out, "the broker's positions do not show the bought options"
                        + ("" if ok is None else f" ({s.get('broker_diff')})"))
    sold = [x for x in legs if x["side"] == "SELL"]
    try:                                       # on a fresh quote: the purchases took time
        q2 = _quotes([f"{leg['exchange']}:{leg['symbol']}" for leg in sold])
    except Exception as exc:
        return _give_up(st, s, out, f"no quotes for the options to sell ({_short(exc)})")
    for leg in sold:
        bad = quote_ok(q2.get(leg["symbol"]), now_ist())
        if bad:
            return _give_up(st, s, out, f"quote_{bad}: {leg['symbol']}")
        limits[leg["i"]] = limit_price("SELL", q2[leg["symbol"]], ENTRY_BAND)
    paid = sum(_avg(leg) for leg in legs if leg["side"] == "BUY")
    if not sum(float(q2[leg["symbol"]]["bid"]) for leg in sold) - paid > 0:
        return _give_up(st, s, out, "no credit is left after the purchases")
    credit = (sum(limits[leg["i"]] for leg in sold) - paid) * qty
    fees = (sum(order_cost("BUY", _avg(leg) * qty) for leg in legs if leg["side"] == "BUY")
            + sum(order_cost("SELL", limits[leg["i"]] * qty) for leg in sold))
    if not credit > fees:
        return _give_up(st, s, out, f"no credit is left after the purchases: Rs {credit:,.0f} at the limit prices "
                                    f"against about Rs {fees:,.0f} of charges")
    after = [_avg(leg) if leg["side"] == "BUY" else limits[leg["i"]] for leg in legs]
    worst2 = worst_partial(legs, after, qty)
    if not worst2 <= min(cap, room):
        return _give_up(st, s, out, f"worst loss Rs {worst2:,.0f} above the limit Rs {min(cap, room):,.0f} after the "
                                    f"purchases")
    s["worst_partial"] = max(float(s["worst_partial"]), worst2)        # what it can lose from here on, on file with
    s["worst_at_limits"] = max(float(s["worst_at_limits"]), worst_loss(legs, after, qty))    # the first sale's record
    for leg in sold:
        ok = _agrees(s)                        # a look at the broker before EACH sale: its bought option must be there
        if ok is not True:
            return _give_up(st, s, out, "before a sale the broker's positions "
                            + ("could not be read" if ok is None else f"differed from the app's records "
                                                                      f"({s.get('broker_diff')})"))
        why = _entry_order(st, leg, "SELL", qty, limits[leg["i"]], s)
        if why:
            return _give_up(st, s, out, why)
    # 5. open - and one more look: is the account what the app's records say?
    ok = _agrees(s)
    if ok is True:
        s["agree_seen"] = s["agree_last"] = _iso(now_ist())
    fills = [_avg(leg) for leg in legs]
    s.update(status="open", fills=fills, opened=_iso(now_ist()),
             credit_real=round(sum(-_sign(leg) * p for leg, p in zip(legs, fills)), 2),
             worst_real=worst_loss(legs, fills, qty))
    text = (f"{rid} OPEN: {n_lots} lot(s), credit {s['credit_real']:.2f} a unit = Rs {s['credit_real'] * qty:,.0f}, "
            f"worst loss Rs {s['worst_real']:,.0f}, expiry {expiry}")
    _event(st, text)
    _save(st)
    _tell(text)
    if ok is False:                            # somebody else traded these contracts while the last order was open,
        text = (f"{rid}: OPEN by the app's records, but the broker's positions differ from them: "    # or they lag
                f"{s.get('broker_diff')}." + (BARE.format(", ".join(s["broker_bare"])) if s.get("broker_bare") else "")
                + " The pilot sends nothing for it and compares again every minute; look at the position in the "
                  "broker's own app.")
        _event(st, text, error=True)
        _save(st)
        _tell(text)
    out.update(status="open", reason="", credit=s["credit_real"], worst_loss=s["worst_real"])
    return out


def _entry_order(st: dict, leg: dict, side: str, qty: int, limit: float, s: Optional[dict] = None) -> Optional[str]:
    """Send one order of an entry. None when it filled completely, else why the entry ends here."""
    try:
        o = _send(st, leg, side, qty, limit, "entry", s)
    except PilotError as exc:
        return str(exc)
    if o["status"] != "COMPLETE" or int(o["filled"]) != int(qty):
        return (f"{leg['symbol']} was not {'bought' if side == 'BUY' else 'sold'} completely "
                f"({o['status']}, {o['filled']} of {qty}{', ' + o['msg'] if o['msg'] else ''}"
                f"{', cancelled early: ' + o['early'] if o.get('early') else ''})")
    return None


def _avg(leg: dict) -> float:
    """The average price of the leg's filled ENTRY orders."""
    n = sum(int(o["filled"]) for o in leg["orders"] if o["purpose"] == "entry")
    v = sum(float(o["avg"]) * int(o["filled"]) for o in leg["orders"] if o["purpose"] == "entry")
    return round(v / n, 4) if n else 0.0


def _give_up(st: dict, s: dict, out: dict, why: str) -> dict:
    s["why"] = why
    _event(st, f"{s['rid']}: entry given up - {why}", error=True)
    _save(st)
    flat = _flatten(st, s)
    out.update(status=s["status"], reason=why)
    if flat:                                   # else the owner has just been told what needs attention, and why
        _tell(f"{s['rid']}: the entry was given up ({why}). No real position is left.")
    return out


# ── afterwards ────────────────────────────────────────────────────────────────────────────────────────────────────────
def tick(now: Optional[datetime] = None) -> dict:
    """Read every order that has not ended, finish an unfinished entry or way out in market hours (an entry is never
    continued: it is unwound), and take the pilot's hands off a structure with an order of an earlier day whose end
    the app never saw. Does nothing without a state file."""
    with _LOCK:
        now = now or now_ist()
        out = {"worked": []}
        if not has_state() or not _mine():
            return out
        try:
            st = _load()
        except PilotError as exc:
            logger.error("[REAL] {}", exc)
            _tell_once("state", f"the pilot cannot read its records ({exc}): it sends nothing, and real positions are "
                                "not looked after until this is put right.")
            return out
        today = now.date().isoformat()
        changed = False
        for s in st["structures"].values():
            unseen = []
            for leg in s["legs"]:
                for o in leg["orders"]:
                    if o["status"] in FINAL:
                        continue
                    _read(o)                           # also after the close: the day's last word on an order
                    changed = True
                    if o["status"] not in FINAL and str(o.get("t", ""))[:10] < today:
                        o["status"] = "LAPSED"         # a day order ends with its day ...
                        unseen.append(f"{o['side']} {o['qty']} {leg['symbol']} of {str(o.get('t', ''))[:10]}")
            if unseen and s["status"] not in DONE:
                _hands_off(st, s, unseen)              # ... and the app never saw how it ended
        if changed:
            _save(st)
        for s in st["structures"].values():            # a structure is traded on its entry day only
            if (s["status"] in UNSAFE and not s.get("hands_off") and not _pending(s)
                    and _expiry_day(s).isoformat() >= today
                    and (_work_day(s) < today or now.time() >= ORDER_UNTIL)):
                was = s.get("attention") or ("its entry was interrupted" if s["status"] == "opening" else
                                             "its way out was not finished")
                _hands_off(st, s, [], (f"the day its loss limit was reached is over and its way out is not finished "
                                       f"({was})") if s.get("stop") else
                           f"its entry day is over and it is not finished ({was})")
        if not _order_time(now):
            return out
        for s in list(st["structures"].values()):
            if s["status"] not in UNSAFE or _expiry_day(s).isoformat() < today or s.get("hands_off"):
                continue
            if _taken_over(s):                         # trades outside the app changed what is held: it is the owner's
                continue
            due = _when(s.get("retry_at"))
            if due is not None and _naive(now) < due:
                continue
            if s.get("differed"):                      # the broker's positions differed from the records: the way out
                seen = _when(s.get("agree_seen"))      # goes on only when the comparison has found them equal again
                if seen is None or (_naive(now) - seen).total_seconds() < RESUME_S:
                    continue
                s.pop("differed", None)
            if s["status"] == "opening":
                s["why"] = s.get("why") or "the entry was interrupted"
            try:
                if _flatten(st, s):
                    _tell(_ended(s))
            except Exception as exc:
                _trace(f"{s['rid']}: the way out failed")
                _attention(st, s, _err(exc, 160))
            out["worked"].append((s["rid"], s["status"]))
        for s in list(st["structures"].values()):      # a loss limit: the paper structure was stopped, so is the real one
            sp = _stop_due(s, today)
            if sp is None:
                continue
            x = _stop_x(s)
            s["stop"] = {"day": today, "t": _iso(now), "x": x, "paper": str(sp.get("stopped_at") or sp.get("status"))}
            s["why"] = f"its loss limit of {x:g} x the credit was reached, as the paper structure's"
            s["status"] = "unwinding"                  # on file before anything else: a restart goes on with it
            text = (f"{s['rid']}: LOSS LIMIT REACHED ({x:g} x the credit; the paper structure was stopped). The pilot "
                    "closes the real one now, the options sold first. Do NOT trade these contracts yourself until its "
                    "next message.")
            _event(st, text, error=True)
            _save(st)
            _tell(text)
            try:
                if _flatten(st, s):
                    _tell(_ended(s))
            except Exception as exc:
                _trace(f"{s['rid']}: the stop failed")
                _attention(st, s, _err(exc, 160))
            out["worked"].append((s["rid"], s["status"]))
        return out


# ── what the account holds: the app's own orders and the trades made outside the app ───────────────────────────────────
def _outside_rows(s: dict) -> list[dict]:
    """The trades on file that were made in the structure's contracts outside the app (s["outside"]). One that belongs
    to an order of the app's whose number became known later is that order's fill, and no longer counted here."""
    own = {o["oid"] for leg in s["legs"] for o in leg["orders"] if o.get("oid")}
    return [t for t in s.get("outside") or [] if t.get("oid") not in own]


def _outside_net(s: dict) -> dict:
    """{symbol: bought minus sold} over the trades made in the structure's contracts outside the app."""
    out: dict = {}
    for t in _outside_rows(s):
        out[t["symbol"]] = out.get(t["symbol"], 0) + (1 if t["side"] == "BUY" else -1) * int(t["qty"])
    return out


def _taken_over(s: dict) -> bool:
    """Trades made outside the app have changed what the account holds of the structure: it is the owner's now, and
    the pilot sends nothing for it. (A hand trade that was undone again has changed nothing.)"""
    return any(_outside_net(s).values())


def _held(s: dict) -> dict:
    """{(exchange, symbol, product): quantity} the account should hold of the structure: the fills of the app's own
    orders plus the trades made outside the app that are on file."""
    extra = _outside_net(s)
    return {_leg_key(leg): _net(leg) + extra.get(leg["symbol"], 0) for leg in s["legs"]}


def _shown(s: dict, pos: dict) -> dict:
    return {_leg_key(leg): int(pos.get(_leg_key(leg), 0)) for leg in s["legs"]}


def _trades_today() -> Optional[list]:
    """Every trade of today in the account, or None when the broker's list cannot be read."""
    try:
        return list(_broker.trades())
    except Exception as exc:
        logger.warning("[REAL] the broker's trades are unavailable: {}", _err(exc))
        return None


def _take_outside(s: dict, trades: list[dict], day: str) -> list[dict]:
    """Put on file (s["outside"]) every trade of today in the structure's contracts that is not one of the app's own
    orders: the owner trading in the broker's own app. They are kept, because the broker lists a day's trades on
    that day only. A trade already on file is not taken twice; one that belongs to an order of the app's whose
    number became known later is dropped again. Returns the new ones."""
    own = {o["oid"] for leg in s["legs"] for o in leg["orders"] if o.get("oid")}
    keys = {_leg_key(leg) for leg in s["legs"]}
    kept = _outside_rows(s)
    have = {t["key"] for t in kept} | set(s.get("trades_before") or [])    # ... or made before the structure existed
    new, n = [], {}
    for t in trades:
        try:
            qty, price = int(t.get("qty") or 0), float(t.get("price") or 0)
        except (TypeError, ValueError):
            continue
        if ((t.get("exchange"), t.get("symbol"), t.get("product")) not in keys or t.get("oid") in own
                or t.get("side") not in ("BUY", "SELL") or not qty > 0 or not (math.isfinite(price) and price > 0)):
            continue
        if t.get("tid"):
            key = f"{day}:{t['tid']}"
        else:                                  # no number of its own: the n-th such trade of its order
            base = f"{t.get('oid')}:{t['side']}:{qty}:{price}"
            n[base] = n.get(base, 0) + 1
            key = f"{day}:{base}:{n[base]}"
        if key not in have:
            row = {"key": key, "day": day, "oid": str(t.get("oid") or ""), "symbol": t["symbol"], "side": t["side"],
                   "qty": qty, "price": price}
            kept.append(row)
            new.append(row)
            have.add(key)
    if kept or s.get("outside"):
        s["outside"] = kept
    return new


def _outside_cash(s: dict) -> tuple[float, float]:
    """(Rs received minus paid, estimated charges) of the trades made outside the app; one order's trades together."""
    by_order: dict = {}
    for t in _outside_rows(s):
        k = (t.get("day"), t.get("oid"), t["side"])
        by_order[k] = by_order.get(k, 0.0) + int(t["qty"]) * float(t["price"])
    cash = sum(v if k[2] == "SELL" else -v for k, v in by_order.items())
    return round(cash, 2), round(sum(order_cost(k[2], v) for k, v in by_order.items()), 2)


def _compared(s: dict, today: str) -> bool:
    """Is the structure compared with the broker today? One that is open or unfinished, has not expired, and has no
    order in flight that the app can follow (`_in_flight`)."""
    return (s["status"] in ("open", "needs_attention") and _expiry_day(s).isoformat() >= today
            and not _in_flight(s))


def _unclear(now: datetime) -> bool:
    """Is there a structure whose account the comparison has not found equal to the records, or did not at the last
    look? Then the minute job compares every minute instead of every fifth."""
    try:
        st = _load()
    except PilotError:
        return False
    today = now.date().isoformat()
    return any(_compared(s, today) and not s.get("unlisted")
               and (not s.get("agree_seen") or s.get("diff_seen") or s.get("unequal") or s.get("differed"))
               for s in st["structures"].values())


def _blind_order(s: dict, today: str) -> bool:
    """Has the structure an order of today whose fills the app cannot read from the order itself (the answer to the
    request was lost and the broker's order list has not shown it)? What it traded is only in the day's trades."""
    return any(not o.get("oid") and o["status"] != "REJECTED" and str(o.get("t", ""))[:10] == today
               for leg in s["legs"] for o in leg["orders"])


def _last_close(now: datetime) -> datetime:
    """The close of the last session before today: between it and today's open nothing is traded."""
    d = now.date() - timedelta(days=1)
    for _ in range(15):
        if is_trading_day(d):
            break
        d -= timedelta(days=1)
    return datetime.combine(d, MARKET_CLOSE)


def _gap(s: dict, now: datetime) -> bool:
    """Could trades have been made in the structure's contracts that today's trade list does not hold? The broker
    lists a day's trades on that day only. Up to the last comparison that found the account equal to the records
    (s["agree_last"]) nothing is in doubt; when that was after the close of the last session before today, every
    trade since then is one of today's."""
    last = _when(s.get("agree_last")) or _when(s.get("started"))      # before its start it held nothing
    return last is None or last < _last_close(now)


def reconcile(now: Optional[datetime] = None) -> dict:
    """Compare what the account should hold of every real structure - the fills of the app's own orders and the trades
    made outside the app that are on file - with the broker's positions: from the open until COMPARE_UNTIL, so also
    after the close. The broker is the truth; nothing is ever traded on it.
      * At EVERY comparison the day's trades are read, and those in the structure's contracts that are not an order
        the app knows are put on file (`_take_outside`: the owner trading in the broker's own app, or an order of the
        app's whose answer was lost) - also when the positions are equal: a sale and its buy-back by hand between two
        looks leave them as they were. When the trades explain a difference the structure goes on with them, and its
        result is booked from both.
      * They still differ: one comparison is no proof (the broker can give a wrong answer). A comparison at least
        CONFIRM_S later that finds it again makes it count: s["unequal"], said once a day, and from then on the result
        would be booked as unknown (s["agree_seen"], since when every comparison has found them equal, is gone).
      * They are equal again - after a counted difference or after one seen at a single look (s["diff_seen"]). On
        the same day, with a trade list that could be read, every trade made meanwhile is on file now (see above), so
        nothing is in doubt any more: the difference was the broker's answer, or trades that are counted. But when
        trades of an EARLIER day may be behind it (`_gap`) they cannot be read any more: the result stays unknown for
        good (s["mismatch_day"]).
      * An option sold without its bought one in the broker's positions is said at once, once a day.
      * Nothing is left of a structure and the trades outside the app account for that: after two looks GONE_S apart
        it is `closed_outside`, booked from the app's own orders and those trades.
    A difference counts only when RECONCILE_LOOKS looks a second apart all show it. After the close nobody can trade:
    a difference FIRST found then, with a trade list that holds no new trade of somebody else's in these contracts and
    no doubt about earlier days, is the broker's list changing (expired contracts leave it) and changes nothing. A
    structure whose every leg is gone WITHOUT trades that explain it is not taken for closed: wrong answers of the
    broker must never end a healthy structure."""
    with _LOCK:
        given = now is not None
        now = now or now_ist()
        out = {"ok": True, "diffs": [], "checked": 0}
        if not has_state() or not _compare_time(now) or not _mine():
            return out
        st = _load()
        today = now.date().isoformat()
        live = [s for s in st["structures"].values() if _compared(s, today)]
        if not live:
            return out
        pos: dict = {}
        for i in range(RECONCILE_LOOKS):
            try:
                pos = _broker.positions()
            except Exception as exc:
                logger.warning("[REAL] reconcile: the broker's positions are unavailable: {}", _err(exc))
                return {"ok": None, "diffs": [], "checked": 0}
            if i + 1 == RECONCILE_LOOKS or all(_shown(s, pos) == _held(s) for s in live if not s.get("unlisted")):
                break
            _sleep(POLL_S)                     # a difference counts only when every look shows it
        if not given:
            now = now_ist()                    # a look is as old as the broker's answer, not as the start of the job
        day_trades: list = []                  # the day's trades: read once, and only when something is in doubt

        def say(s: dict, key: str, text: str) -> None:
            if s.get(key) != today:            # each kind once a day
                s[key] = today
                _event(st, text, error=True)
                _tell(text)
        for s in live:
            out["checked"] += 1
            have, new, trades, listed_ = _shown(s, pos), [], None, not s.get("unlisted")
            if listed_:                        # every comparison: a sale and its buy-back by hand between two looks
                if not day_trades:             # leave the positions as they were and are only in the day's trades
                    day_trades.append(_trades_today())
                trades = day_trades[0]
                if trades is not None:
                    new = _take_outside(s, trades, today)
                if new:
                    text = (f"{s['rid']}: trades were made in its contracts that are not among the orders the app "
                            "knows: " + ", ".join(f"{t['side']} {t['qty']} {t['symbol']} at {t['price']:.2f}" for t in new)
                            + ". The app counts them in its result"
                            + (", and the pilot sends nothing more for this structure: it is yours now."
                               if _taken_over(s) else "."))
                    _event(st, text, error=True)
                    _tell(text)
            want = _held(s)
            diffs = [{"symbol": k[1], "app": want[k], "broker": have[k]} for k in want if want[k] != have[k]]
            bare = _bare(s["legs"], have) if listed_ else []
            if bare:
                say(s, "bare_told", f"{s['rid']}:" + BARE.format(", ".join(bare)))
            if diffs:
                out["ok"] = False
                out["diffs"] += diffs
                text = (f"{s['rid']}: the broker's positions differ from the app's records: {diffs}. The pilot sends "
                        "nothing for this structure while they differ; look at the position in the broker's own app.")
                if not listed_:                # under names that left the broker's list nothing can be compared
                    say(s, "differ_told", text)
                    continue
                s.pop("gone_seen", None)
                if (not _market_open(now) and trades is not None and not new and not s.get("diff_seen")
                        and not s.get("unequal") and not _gap(s, now)):
                    logger.warning("[REAL] {}: after the close the broker's positions differ from the app's records "
                                   "({}) and its contracts were not traded today: nothing is changed", s["rid"], diffs)
                    s["close_seen"] = _iso(now)
                    continue
                first = _when(s.get("diff_seen"))
                if first is None:
                    s["diff_seen"] = _iso(now)
                    logger.warning("[REAL] {}: the broker's positions differ from the app's records ({}); the next "
                                   "comparison decides", s["rid"], diffs)
                    continue
                if (_naive(now) - first).total_seconds() < CONFIRM_S:
                    continue
                s.pop("agree_seen", None)      # seen twice: the result is unknown while it lasts
                s.setdefault("unequal", s["diff_seen"])
                if _gap(s, now):               # trades of an earlier day may be behind it: unknown for good
                    s.setdefault("mismatch_day", today)
                say(s, "differ_told", text)
                continue
            if s.get("unequal") or s.get("diff_seen"):
                # equal again after a difference (seen once or confirmed): with today's trades read, nothing is in doubt
                # any more - unless a session has ended since the comparison last agreed, whose trades are gone
                if trades is None:
                    continue                   # they could not be read: asked again at the next comparison
                doubt = _gap(s, now) and not s.get("mismatch_day")
                if doubt:
                    s["mismatch_day"] = today
                s.pop("diff_seen", None)
                if s.pop("unequal", None) or doubt:
                    text = (f"{s['rid']}: the broker's positions equal the app's records again."
                            + (" Its real result stays unknown: trades of an earlier day may be behind the difference."
                               if s.get("mismatch_day") else
                               " The broker's trade list of today holds no trade in its contracts that the app has not "
                               "counted."))
                    _event(st, text)
                    _tell(text)
            if (trades is not None and (s.get("agree_last") or s.get("started")) and _gap(s, now)
                    and not s.get("mismatch_day")):
                # the app did not compare between its last look and the close of a session that has ended since: a
                # sale and its buy-back by hand in that time left the positions as they are and can no longer be read
                since = str(s.get("agree_last") or s["started"])[:16].replace("T", " ")
                s["unwatched"] = (s.get("unwatched") or []) + [since]
                _event(st, f"{s['rid']}: not compared with the broker from {since} to the end of that session. Hand "
                           "trades in its contracts in that time that left the positions unchanged are not in the "
                           "app's result: the broker's contract notes are the truth.", error=True)
            s.setdefault("agree_seen", _iso(now))      # since when every comparison has found them equal
            if trades is not None:                     # a look that could not read the day's trades proves nothing
                s["agree_last"] = _iso(now)            # about trades that left the positions as they were
                if not _market_open(now):
                    s["close_seen"] = _iso(now)        # ... and after the close nothing more can be traded today
            if any(want.values()) or _pending(s):
                s.pop("gone_seen", None)
                continue
            if any(_net(leg) for leg in s["legs"]):    # what the app's own orders hold was closed outside the app
                first = _when(s.get("gone_seen"))
                if first is None:
                    s["gone_seen"] = _iso(now)
                    _event(st, f"{s['rid']}: the broker shows none of its legs and trades outside the app account for "
                               "that; looked at again in a few minutes")
                elif (_naive(now) - first).total_seconds() >= GONE_S:
                    unknown = bool(s.get("mismatch_day"))
                    s["status"] = "closed_outside"
                    for k in ("retry_at", "attention", "gone_seen", "differed"):
                        s.pop(k, None)
                    row = _book(st, s, "closed_outside", unknown=unknown,
                                note="closed outside the app; closing trades taken from the broker's trades"
                                     + ("; the broker's positions differed from the app's records on the way: the "
                                        "result is unknown (see the broker's contract notes) and counts as the worst "
                                        "loss for the stops" if unknown else ""))
                    text = (f"{s['rid']}: closed outside the app. " + ("The real result is unknown: " + row["note"]
                            if unknown else f"Estimated real result Rs {row['net']:,.0f} (after Rs {row['cost']:,.0f} "
                                            "charges)."))
                    _event(st, text, error=unknown)
                    _tell(text)
            elif (s.get("hands_off") and trades is not None
                  and (_naive(now) - _when(s["agree_seen"])).total_seconds() >= GONE_S):
                s["status"] = "aborted"                # nothing by the records, nothing at the broker: it has ended
                for k in ("retry_at", "attention"):
                    s.pop(k, None)
                if s.get("mismatch_day"):              # trades the app could not read may be behind it
                    _book(st, s, "aborted", unknown=True,
                          note="the broker's positions differed from the app's records on the way and nothing is held "
                               "now: the result is unknown (see the broker's contract notes) and counts as the worst "
                               "loss for the stops")
                elif _outside_rows(s) or any(int(o.get("filled") or 0) for leg in s["legs"] for o in leg["orders"]):
                    _book(st, s, "aborted")
                text = (f"{s['rid']}: the broker shows none of its contracts and the app's records hold none: it "
                        "has ended." + (" Its real result is unknown." if s.get("mismatch_day") else ""))
                _event(st, text)
                _tell(text)
        st["last_reconcile"] = {"t": _iso(now), "ok": out["ok"], "checked": out["checked"], "diffs": out["diffs"]}
        _save(st)
        return out


def _expiry_level(s: dict) -> Optional[float]:
    """The index level the expiry is settled at, as the paper book has it: the paper twin's own settlement level, else
    the mean of the expiry day's 15:00-15:29 closes (only the full window on the expiry day itself). An expiry day
    that has passed without ANY price although a later session has them had no session (a holiday the app's calendar
    does not know): the exchange then settled on the last session before it, and so does this (s["level_day"])."""
    try:
        sp = (getattr(_agent(s["agent"]), "structures", None) or {}).get(s["paper_gid"]) or {}
        if sp.get("status") == "settled" and float(sp.get("settle_S") or 0) > 0:
            return float(sp["settle_S"])
    except Exception:
        pass
    from agents import validated_strangle as VS
    exp, now = _expiry_day(s), now_ist()
    closes = VS.expiry_closes(exp) or []
    if len(closes) >= VS.SETTLE_N_CLOSES or (closes and exp < now.date()):
        return sum(closes) / len(closes)
    if closes or exp >= now.date() or now.time() < SETTLE_T:
        return None
    later = exp + timedelta(days=1)            # does the price service answer for a session after it?
    while later <= now.date() and not (is_trading_day(later) and (VS.expiry_closes(later) or [])):
        later += timedelta(days=1)
    if later > now.date():
        return None
    d = exp
    for _ in range(7):
        d -= timedelta(days=1)
        closes = (VS.expiry_closes(d) or []) if is_trading_day(d) else []
        if closes:
            s["level_day"] = d.isoformat()
            return sum(closes) / len(closes)
    return None


def settle_due(now: Optional[datetime] = None) -> list[str]:
    """Book the ESTIMATED result of every real structure whose expiry has passed: what the account should hold of it
    (the app's own orders' fills and the trades made outside the app that are on file) at its value against the expiry
    level (the exchange settles the real one in cash; the contract note is the truth). Never an order. A structure
    that was still unfinished at its expiry is booked the same way, with a note. The result is KNOWN only when the
    last comparison with the broker found the account equal to that (s["agree_seen"]) and no difference was ever found
    that trades of an earlier day may be behind (s["mismatch_day"], see `reconcile`); otherwise it is unknown and
    counts as the structure's worst loss - or what the figures on file show, if that is worse - for the loss stops."""
    with _LOCK:
        now = now or now_ist()
        done = []
        if not has_state() or not _mine():
            return done
        today = now.date().isoformat()
        try:                                   # the last word on what was traded: a comparison after the close of the
            due = [s for s in _load()["structures"].values()       # expiry session, with that day's trade list
                   if _compared(s, today) and _expiry_day(s).isoformat() == today and now.time() >= SETTLE_T
                   and str(s.get("close_seen") or "")[:10] != today]
            if due and _compare_time(now):
                reconcile(now)
        except Exception as exc:
            logger.warning("[REAL] the comparison before the booking failed: {}", _err(exc))
        st = _load()
        import costs
        for s in st["structures"].values():
            if s["status"] in DONE or _pending(s):
                continue
            exp = _expiry_day(s).isoformat()
            if today < exp or (today == exp and now.time() < SETTLE_T):
                continue
            try:
                S = _expiry_level(s)
            except Exception as exc:
                logger.warning("[REAL] {}: expiry level unavailable: {}", s["rid"], _err(exc))
                S = None
            if S is None:
                if today > exp and now.time() >= WATCH_T:
                    _tell_once((s["rid"], "unbooked"), f"{s['rid']}: its expiry ({exp}) has passed and the app has no "
                               "settlement level yet, so its result is not booked. The broker's contract note has it.")
                continue
            held = _held(s)
            settle = stt = 0.0
            for leg in s["legs"]:
                value = max(0.0, S - leg["strike"]) if leg["opt"] == "CE" else max(0.0, leg["strike"] - S)
                n = held[_leg_key(leg)]
                settle += n * value
                if n > 0 and value > 0:
                    stt += costs.exercise_stt(n * value)
            outside = bool(_outside_rows(s))
            seen = _when(s.get("close_seen"))
            late = not s.get("unlisted") and (seen is None or seen < datetime.combine(_expiry_day(s), MARKET_CLOSE))
            note, unknown = "", not s.get("agree_seen") or bool(s.get("mismatch_day")) or late
            if unknown:
                note = (("the app never saw how one of its orders ended, and " if s.get("unseen") else "")
                        + (f"the broker's positions differed from the app's records on {s['mismatch_day']}"
                           if s.get("mismatch_day") else
                           "the broker's positions were not seen to equal the app's records at the last look"
                           if not s.get("agree_seen") else
                           "the broker's positions and trades were not compared with the app's records after the "
                           "close of its last session")
                        + ": the result is unknown (see the broker's contract notes) and counts as the worst loss for "
                          "the stops")
            elif s["status"] != "open":
                note = "was not a finished structure at its expiry" + ("" if outside else
                                                                         ": booked from the app's own records")
            elif s.get("unlisted"):
                note = "the broker's positions differed from the app's records: check the contract note"
            if outside:
                note = "; ".join(x for x in (note, "trades made outside the app are counted in it: check the contract "
                                                   "note") if x)
            if s.get("level_day"):
                note = "; ".join(x for x in (note, f"the expiry day had no session: settled at the level of "
                                                   f"{s['level_day']}, the last session before it") if x)
            row = _book(st, s, "settled", settle=round(settle, 2), extra_cost=round(stt, 2), S=S, note=note,
                        unknown=unknown)
            s["status"] = "settled"
            for k in ("retry_at", "attention"):
                s.pop(k, None)
            text = (f"{s['rid']} SETTLED at {S:.2f}: " + ("the real result is unknown" if unknown else
                    f"estimated real result Rs {row['net']:,.0f} (after Rs {row['cost']:,.0f} charges)")
                    + (" - " + note if note else ""))
            _event(st, text, error=bool(note))
            _tell(text)
            done.append(s["rid"])
        if done:
            _save(st)
        return done


def minute(now: Optional[datetime] = None) -> dict:
    """The scheduler's job, every minute of a trading day: a connection test that is due, an unfinished way out, the
    comparison with the broker, and the booking of an expiry. Without a state file and without a test due: nothing."""
    out = {}
    try:
        if test_due(now or now_ist()):
            out["test"] = connection_test(now)
        if not has_state():
            return out
        if not _mine():
            return {"error": "another program holds the pilot's lock: this one does nothing"}
        out["tick"] = tick(now)
        t = now or now_ist()                   # read again: the tick may have waited for an entry to end
        if t.minute % RECONCILE_EVERY_MIN == RECONCILE_EVERY_MIN // 2 or (_compare_time(t) and _unclear(t)):
            out["reconcile"] = reconcile(now)
        out["watch"] = watch(now)
        out["settled"] = settle_due(now)
    except Exception as exc:
        _trace("the minute job failed")
        out["error"] = _err(exc, 200)
        _tell_once("minute", f"the pilot's minute job failed ({out['error']}): real positions are not looked after "
                             "until this is put right.")
    return _clean(out)


def watch(now: Optional[datetime] = None) -> dict:
    """Once a day for every structure that has not ended, in market hours from WATCH_T. Never an order.
      * The contract list: are its contracts still listed under their names, with the expiry day on file? An expiry
        the exchange moved is taken over. Contracts that left the list are reported, and such a structure is never
        booked as "closed by the owner" when the broker shows nothing under the old names.
      * The free balance, on the session before its expiry and on the expiry morning: the owner is told when it does
        not cover what the exchange asks more on the expiry day for the options sold (`expiry_margin`)."""
    with _LOCK:
        now = now or now_ist()
        out = {"said": []}
        if not has_state() or not _market_open(now) or now.time() < WATCH_T or not _mine():
            return out
        st = _load()
        day = now.date().isoformat()
        todo = [s for s in st["structures"].values()
                if s["status"] not in DONE and s.get("watched") != day and day <= _expiry_day(s).isoformat()]
        looked = False
        for s in todo:
            again = _when(s.get("watch_at")) if s.get("watch_day") == day else None
            if again is not None and _naive(now) < again:
                continue
            tries = int(s.get("watch_tries") or 0) + 1 if s.get("watch_day") == day else 1
            s["watch_day"], s["watch_tries"] = day, tries
            looked = True
            if all([_watch_listing(st, s, day, out), _watch_margin(st, s, now.date(), out)]):
                s["watched"] = day
                for k in ("watch_at", "watch_tries"):
                    s.pop(k, None)
            else:                              # the broker did not answer: looked at again, further and further apart
                s["watch_at"] = _iso(now + timedelta(minutes=min(WATCH_AGAIN_MIN, 2 ** (tries - 1))))
        if looked:
            _save(st)
        return out


def _say(st: dict, out: dict, text: str) -> None:
    _event(st, text, error=True)
    _tell(text)
    out["said"].append(text)


def _watch_listing(st: dict, s: dict, day: str, out: dict) -> bool:
    """False = the broker's contract list was not there: nothing learned, looked at again."""
    try:
        listed = _broker.listed(s["legs"][0]["exchange"])
    except Exception as exc:
        logger.warning("[REAL] {}: the contract list is unavailable: {}", s["rid"], _err(exc))
        return False
    if not listed:
        return False
    days = [str(listed.get(leg["symbol"]) or "") for leg in s["legs"]]
    gone = [leg["symbol"] for leg, d in zip(s["legs"], days) if _when(d + "T00:00:00") is None]
    if gone:
        if not s.get("unlisted"):
            s["unlisted"] = day
            _say(st, out, f"{s['rid']}: {len(gone)} of its contracts are no longer in the broker's contract list under "
                          f"their names ({', '.join(gone)}). The exchange may have moved the expiry or renamed them: "
                          "look at the position in the broker's own app. The pilot sends nothing for it and books it "
                          f"from its own records at the expiry on file ({s['expiry']}).")
        return True
    s.pop("unlisted", None)
    if min(days) != s["expiry"]:
        old, s["expiry"] = s["expiry"], min(days)
        s.setdefault("expiry_was", old)
        _say(st, out, f"{s['rid']}: the broker's contract list gives {s['expiry']} as the expiry of its contracts; on "
                      f"file was {old}. The pilot follows the list and books the result on {s['expiry']}.")
    return True


def _watch_margin(st: dict, s: dict, today: date, out: dict) -> bool:
    """False = the free balance could not be read: looked at again."""
    exp = _expiry_day(s)
    sold = [(leg["strike"], -_net(leg)) for leg in s["legs"] if _net(leg) < 0]
    looked = f"{today.isoformat()} for {exp.isoformat()}"      # once a day, and again when the expiry on file changed
    if not sold or exp not in (today, next_trading_day(today)) or s.get("margin_looked") == looked:
        return True
    extra = expiry_margin(sold)
    try:
        free = float(_broker.available())
    except Exception as exc:
        logger.warning("[REAL] {}: the free balance is unavailable: {}", s["rid"], _err(exc))
        return False
    s["margin_looked"] = looked                # whatever the contract list did
    tail = "Add money - otherwise the broker may charge a penalty or close the position itself."
    if exp == today and free < 0:
        _say(st, out, f"{s['rid']}: today is its expiry day, when the exchange asks about Rs {extra:,.0f} more margin "
                      f"for the options sold, and the account is Rs {-free:,.0f} short. {tail}")
    elif exp != today and free < extra:
        _say(st, out, f"{s['rid']}: its expiry day is {exp.isoformat()}. On that day the exchange asks about "
                      f"Rs {extra:,.0f} more margin for the options sold; the account has Rs {free:,.0f} free. {tail}")
    else:
        _event(st, f"{s['rid']}: free balance Rs {free:,.0f}; the expiry day ({exp.isoformat()}) asks about "
                   f"Rs {extra:,.0f} more margin for the options sold")
    return True


def _paper_state(agent: str) -> dict:
    """Read-only: may the agent's own paper entry start? (No paper structure = nothing for the pilot to repeat.)"""
    try:
        why = getattr(_agent(agent), "entry_block_reason_readonly", None)
        return {"known": False} if why is None else {"known": True, "blocked_by": why()}
    except Exception as exc:
        return {"known": False, "error": _err(exc, 120)}


def status(now: Optional[datetime] = None) -> dict:
    """Read-only: the pilot's switches, every condition of an entry, the real structures and results."""
    now = now or now_ist()
    out = {"enabled": bool(getattr(settings, "live_pilot_enabled", False)), "listed": list(listed()),
           "supported": list(SUPPORTED), "lots": lots(), "max_lots": MAX_LOTS,
           "until": str(getattr(settings, "live_pilot_until", "") or ""),
           "fixed_address_set": _fixed_address_ok(), "relay_address_ok": _relay_ok(), "kill_switch": _sebi_state(),
           "orders_leave": "through the relay" if getattr(settings, "live_pilot_proxy", "") else "from this machine",
           "paper": {a: _paper_state(a) for a in SUPPORTED},
           "stop": _stop_on(),
           "limits": {"max_loss": _limit("live_pilot_max_loss"), "day_loss_stop": _limit("live_pilot_day_loss_stop"),
                      "total_loss_stop": _limit("live_pilot_total_loss_stop"), "max_orders_day": MAX_ORDERS_DAY},
           "test": str(getattr(settings, "live_pilot_test", "") or ""),
           "checks": {a: checks(a, now) for a in SUPPORTED},
           "note": "real money; the app itself stays in PAPER mode. Results are estimates: the broker's contract note is "
                   "the truth."}
    try:
        st = _load()
    except PilotError as exc:
        out["error"] = str(exc)
        return _clean(out)
    out["structures"] = [{k: v for k, v in s.items() if k != "legs"}
                         | {"legs": [{"symbol": leg["symbol"], "side": leg["side"], "net": _net(leg),
                                      "entry": _avg(leg), "orders": len(leg["orders"])} for leg in s["legs"]]}
                         for s in st["structures"].values()]
    out["trades"] = st["trades"][-50:]
    out["real_net_total"] = round(_realised(st), 2)
    out["loss_room"] = loss_room(st)
    out["orders_today"] = int(st["orders_by_day"].get(now.date().isoformat(), 0))
    out["tests"] = st["tests"]
    out["last_reconcile"] = st["last_reconcile"]
    out["events"] = st["events"][-40:]
    return _clean(out)


# ── connection test: ONE share ────────────────────────────────────────────────────────────────────────────────────────
def _tests_asked() -> list[str]:
    """LIVE_PILOT_TEST as a list of "YYYY-MM-DD:kind" (comma separated), in the order given."""
    out = []
    for raw in str(getattr(settings, "live_pilot_test", "") or "").split(","):
        day, _, kind = raw.strip().partition(":")
        if kind in TEST_KINDS and len(day) == 10 and _when(day + "T00:00:00") is not None and f"{day}:{kind}" not in out:
            out.append(f"{day}:{kind}")
    return out


def test_due(now: Optional[datetime] = None) -> Optional[str]:
    """The connection test to run now ("YYYY-MM-DD:kind"), or None. LIVE_PILOT_TEST names the day and the kind; each
    runs once, in the order given, and a failed test stops the ones after it that day. It needs the master switch,
    the app in PAPER mode, the fixed address, a trading day between TEST_FROM and TEST_TO and a clear kill switch."""
    now = now or now_ist()
    today = now.date().isoformat()
    asked = [k for k in _tests_asked() if k.startswith(today + ":")]
    if not asked or not getattr(settings, "live_pilot_enabled", False):
        return None
    if settings.trading_mode != "PAPER" or not _fixed_address_ok() or not _relay_ok() or not is_trading_day(now.date()):
        return None
    if not TEST_FROM <= now.time() < TEST_TO or _sebi_state() != "ACTIVE" or not _only_program():
        return None
    try:
        ran = _load()["tests"]
    except PilotError:
        return None
    for key in asked:
        if key not in ran:
            return key
        if not ran[key].get("ok"):
            return None
    return None


def connection_test(now: Optional[datetime] = None) -> dict:
    """REAL MONEY, one share: prove every step a real entry needs before a strategy uses it.
    cancel: a buy order for 1 share 5 % under the market (it cannot fill) is placed, found again by its tag and
            cancelled; the broker's margin figures are read.
    fill:   1 share is bought and sold again at once (intraday); the broker's positions must show it and then show
            nothing again.
    Runs once for the day and kind LIVE_PILOT_TEST names; the result is kept in the state, logged and sent."""
    with _LOCK:
        now = now or now_ist()
        key = test_due(now)
        if not key:
            return {"ran": False}
        st = _load()
        kind = key.partition(":")[2]
        res = {"kind": kind, "t": _iso(now), "ok": False, "steps": {}, "orders": []}
        st["tests"][key] = res                       # on file first: a test never runs twice
        _save(st)
        try:
            _connection_test(st, res, kind, now)
        except Exception as exc:
            res["error"] = _err(exc, 200)
        _left_behind(res)                            # however it ended: what may it have left at the broker?
        res["ok"] = bool(res["steps"]) and all(res["steps"].values()) and not res.get("error")
        said = "; ".join(f"{k}: {'yes' if v else 'NO'}" for k, v in res["steps"].items())
        res["summary"] = "; ".join(x for x in (said, res.get("detail", ""), res.get("error", "")) if x)
        text = f"connection test ({kind}): {'PASSED' if res['ok'] else 'FAILED'} - {res['summary']}"
        _event(st, text, error=not res["ok"])
        _save(st)
        _tell(text)
        return _clean({"ran": True, **res})


def _left_behind(res: dict) -> None:
    """A test that ended with a share still held or an order still open says so, whatever stopped it."""
    leg = {"orders": res["orders"]}
    left, open_ = _net(leg), _pending({"legs": [leg]})
    if not left and not open_:
        return
    what = ([f"{left} share(s) of {res.get('symbol', '?')} still held by the app's records ({res.get('product', '?')})"]
            if left else []) + (["an order may still be open"] if open_ else [])
    res["steps"]["nothing left behind"] = False
    tail = ("the broker closes an intraday position itself before the close, for a fee" if res.get("product") == "MIS"
            else "a share bought this way stays in the account until it is sold, an open order ends with the day")
    res["detail"] = "; ".join(x for x in (res.get("detail", ""), " and ".join(what) + ": look at it in the broker's "
                                          f"own app today ({tail})") if x)


def _tag_seen(o: dict) -> bool:
    """Is the order in the broker's order list under its tag? (How an order of unknown fate is found again.)"""
    try:
        return any(x.get("tag") == o["tag"] for x in _broker.orders())
    except Exception:
        return False


def _said(o: dict) -> str:
    return f"{o['side']} {o['qty']} at {o['limit']:.2f}: {o['status']}{' - ' + o['msg'] if o['msg'] else ''}"


def _connection_test(st: dict, res: dict, kind: str, now: datetime) -> None:
    steps = res["steps"]
    product = "CNC" if kind == "cancel" else "MIS"
    q = _quotes([f"NSE:{s}" for s in TEST_SYMBOLS])
    pos = _broker.positions()                    # unreadable = the test ends here, before any order
    sym = next((s for s in TEST_SYMBOLS if quote_ok(q.get(s), now) is None and float(q[s]["ask"]) <= TEST_MAX_PRICE
                and not pos.get(("NSE", s, product))), None)
    if sym is None:
        res["detail"] = "no test share with a normal book"
        steps["test share found"] = False
        return
    leg = {"i": 0, "symbol": sym, "exchange": "NSE", "product": product, "orders": res["orders"]}
    res["symbol"], res["product"] = sym, product
    if kind == "cancel":
        px = _down(float(q[sym]["bid"]) * 0.95)
        try:
            need = _broker.basket_margin([{"exchange": "NSE", "tradingsymbol": sym, "transaction_type": "BUY",
                                           "variety": "regular", "product": product, "order_type": "LIMIT",
                                           "quantity": 1, "price": px, "trigger_price": 0}])
            steps["margin figures read"] = need > 0 and _broker.available() > 0
        except Exception as exc:
            steps["margin figures read"] = False
            res["detail"] = "margin: " + _err(exc, 160)
        o = _send(st, leg, "BUY", 1, px, "test")
        steps["order placed and cancelled"] = o["status"] == "CANCELLED" and int(o["filled"]) == 0 and bool(o["oid"])
        steps["order found again by its tag"] = _tag_seen(o)
        res["detail"] = "; ".join(x for x in (res.get("detail", ""), f"{sym} {_said(o)}") if x)
        if o["status"] in FINAL and int(o["filled"]) > 0:      # it filled against all odds: sell the share again
            _sell_back(st, leg, res)
        return
    o = _send(st, leg, "BUY", 1, limit_price("BUY", q[sym], 0.005), "test")
    steps["share bought"] = o["status"] == "COMPLETE" and int(o["filled"]) == 1
    steps["order found again by its tag"] = _tag_seen(o)
    res["detail"] = f"{sym} {_said(o)}"
    if steps["share bought"]:
        t0 = _mono()
        steps["the broker's positions show the share"] = _agrees({"legs": [leg]}, tries=10) is True
        res["positions_after_s"] = round(_mono() - t0, 1)
    if int(o["filled"]) > 0 or o["status"] not in FINAL:
        sold = _sell_back(st, leg, res)
        steps["share sold again"] = sold is not None
        if sold is not None:
            steps["the broker's positions show nothing again"] = _agrees({"legs": [leg]}, tries=10) is True
            res["result_rs"] = round(sold - float(o["avg"]), 2)
            res["detail"] += f"; bought at {o['avg']:.2f}, sold at {sold:.2f}: Rs {sold - o['avg']:+.2f} before charges"


def _sell_back(st: dict, leg: dict, res: dict) -> Optional[float]:
    """Sell what the test bought: up to three tries on fresh quotes, each limit further under the best bid. A try that
    fails (no quote, an order the pilot may not send) does not end the others. The sale price, or None: what is still
    held then is said by `_left_behind`."""
    price = None
    for band in (0.005, 0.02, 0.05):
        n = _net(leg)
        if n <= 0 or _pending({"legs": [leg]}):
            break
        try:
            q = _quotes([f"{leg['exchange']}:{leg['symbol']}"])
            px = limit_price("SELL", q.get(leg["symbol"]) or {}, band)
            if px is None:
                continue
            o = _send(st, leg, "SELL", n, px, "test")
        except Exception as exc:
            res["detail"] = "; ".join(x for x in (res.get("detail", ""), "selling it again: " + _err(exc, 120)) if x)
            continue
        if o["status"] == "COMPLETE":
            price = float(o["avg"])
    if _net(leg) != 0 or _pending({"legs": [leg]}):
        return None
    return price
