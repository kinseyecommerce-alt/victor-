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
only from the address registered with it), the app in PAPER mode, a trading day inside the entry window, no earlier
try today, no real structure open, nothing unfinished, the kill switch not set, the loss stops not reached, and a
readable state file.

How an entry goes (`mirror_entry`), and what can never happen (tests: test_live_pilot.py):
  1. Every leg needs a fresh two-sided quote with a normal spread, and the account must hold nothing in the four
     contracts, else no order at all.
  2. Before the first order: the worst loss at the limit prices <= LIVE_PILOT_MAX_LOSS and <= what is left of
     LIVE_PILOT_TOTAL_LOSS_STOP (that limit, plus the real result so far as the stops count it, minus the worst loss
     of everything not ended: no entry is planned that could take the pilot's total real result below minus that
     limit). "Worst loss" here is `worst_partial`: the largest loss at expiry of ANY part of the structure the pilot
     can be left holding, because an entry can stop anywhere and what is held then may have to stay to expiry. And
     the broker's own margin figure for the four orders <= 90 % of the free balance; no figure = no order.
  3. The try is written to the state file before the first order, so one day never gets a second try (restart included).
  4. The bought options first, then the sold ones: each a LIMIT order a little past the best price (never a market
     order), followed to its end; what has not filled within TRACK_S seconds is cancelled. The sold ones go out only
     after the broker's own positions show both bought options.
  5. A leg that did not fill completely ends the entry: every option sold is bought back FIRST, the bought ones are
     sold only when the broker's positions show no sold option left. A condor never turns into a bare sold option on
     the way in or out.
  6. An order whose fate is unknown (the answer to the request never came) is never sent again. It is looked for by
     its own tag in the broker's order list, and nothing more is sent for that structure until the broker shows the
     order. The pilot never concludes by itself that an order "was probably not placed": it could appear later and
     fill. If the day ends and the app has not seen how one of its orders ended, its records of that structure may
     be incomplete, and the pilot sends NOTHING more for it, ever (`hands_off`): what the account holds of it then is
     bought options, or sold options with their bought ones behind them (rule 5), so it can stay to its expiry. The
     owner is told and decides; the result is booked as unknown unless the broker's positions were seen to equal
     the app's records afterwards.
  7. Before every step of a way out the broker's positions must equal the app's own records. If they differ, the pilot
     sends nothing and reports: the broker is the truth, and a person decides. (With complete records a wrong or late
     answer of the broker can only stop the pilot. That is why rule 6 ends the pilot's part when they may not be.)
  8. At most MAX_ORDERS_DAY real orders a day and MAX_LOTS lots a structure - both fixed in this file.
The 15:00 structure is not managed afterwards (the tested rule holds it to expiry). `minute` (every market minute)
reads the orders that have not ended and finishes an unfinished way out (`tick`), compares with the broker's
positions every 5 minutes (`reconcile`) and books an ESTIMATE of the result at expiry (`settle_due`; the broker's
contract note is the truth).

Stopping it:
  * LIVE_PILOT_ENABLED=false: no new real entry and no connection test. A way out that is under way is still finished.
  * The kill switch (sebi_compliance, state KILLED): no real order of any kind, a way out included. What is left then
    is never a bare sold option (rule 5), so it can stay until its expiry.
  * The owner can always close a real position in the broker's own app. The pilot sees that the broker's positions
    differ from its records and sends nothing more for that structure; once every leg is gone it books the result from
    the broker's own trades of that day (`closed_outside`). When those cannot be found the result is unknown, and it
    counts as the structure's worst loss for the loss stops.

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
from ist_clock import is_trading_day, now_ist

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
MARGIN_SHARE = 0.90
MARKET_OPEN, MARKET_CLOSE = dtime(9, 15), dtime(15, 29, 30)
SETTLE_T = dtime(15, 45)
AGREE_TRIES = 5                 # looks at the broker's positions (a second apart) before they count as different
GONE_S = 300.0                  # every leg gone at the broker on two looks this far apart = closed by the owner
RECONCILE_EVERY_MIN = 5
WAY_OUT = (True, False)         # a way out: the options sold first (True), then the bought ones - never the other way
FINAL = ("COMPLETE", "CANCELLED", "REJECTED", "LAPSED")        # LAPSED: a day order of an earlier day
DONE = ("aborted", "settled", "closed_outside")         # no real position left and nothing pending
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
            raise NotSent(f"no broker session: {str(exc)[:160]}") from exc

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
        net = (self._session().positions() or {}).get("net") or []
        return {(str(p.get("tradingsymbol")), str(p.get("product"))): int(p.get("quantity") or 0) for p in net}

    def trades(self) -> list[dict]:
        """Every trade of today in the account, the owner's own included."""
        return [{"oid": str(t.get("order_id") or ""), "symbol": str(t.get("tradingsymbol")),
                 "product": str(t.get("product")), "side": str(t.get("transaction_type") or "").upper(),
                 "qty": int(t.get("quantity") or 0), "price": float(t.get("average_price") or 0.0)}
                for t in self._session().trades() or []]

    def available(self) -> float:
        return float((self._session().margins("equity") or {}).get("net") or 0.0)

    def basket_margin(self, orders: list[dict]) -> float:
        r = self._session().basket_order_margins(orders, consider_positions=True, mode="compact") or {}
        return float((r.get("final") or {}).get("total") or 0.0)


_broker = Broker()


def _definite(exc: Exception) -> bool:
    """The order certainly does NOT exist: nothing left this machine, no connection was made, or the broker itself
    answered that the request was bad or not allowed. Anything else - a timeout while waiting for the answer, a 5xx,
    a broken connection, an error of the relay, an order error - leaves the order's fate unknown."""
    return isinstance(exc, NotSent) or type(exc).__name__ in (
        "InputException", "TokenException", "PermissionException", "ConnectTimeout")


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


def _err(exc: Exception, n: int = 240) -> str:
    return _scrub(f"{type(exc).__name__}: {str(exc)[:n]}")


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
        raise PilotError(f"state file unreadable: {str(exc)[:120]}") from exc
    for k, v in _empty().items():
        st.setdefault(k, v)
    return st


def _save(st: dict) -> None:
    p = _file()
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=p.parent, prefix=".live_pilot.")
    with os.fdopen(fd, "w") as fh:
        json.dump(st, fh, indent=1)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, p)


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


# ── settings ──────────────────────────────────────────────────────────────────────────────────────────────────────────
def listed() -> tuple:
    return tuple(x.strip() for x in str(getattr(settings, "live_pilot_strategies", "") or "").split(",") if x.strip())


def wanted(agent: str) -> bool:
    """Cheap: could the pilot act for this agent at all (on, listed, supported)?"""
    return bool(getattr(settings, "live_pilot_enabled", False)) and agent in SUPPORTED and agent in listed()


def lots() -> int:
    try:
        return max(0, min(int(getattr(settings, "live_pilot_lots", 1)), MAX_LOTS))
    except (TypeError, ValueError):
        return 0


def _until() -> Optional[date]:
    try:
        return date.fromisoformat(str(getattr(settings, "live_pilot_until", "") or "").strip())
    except ValueError:
        return None


def _fixed_address_ok() -> bool:
    from live_readiness import _ip_ok
    return _ip_ok(getattr(settings, "kite_static_ip", ""))


def _sebi_state() -> str:
    try:
        from sebi_compliance import sebi_compliance
        return str(sebi_compliance.status().get("state") or "")
    except Exception:
        return ""


def _limit(name: str) -> float:
    try:
        return float(getattr(settings, name, 0.0))
    except (TypeError, ValueError):
        return 0.0


def _realised(st: dict, day: Optional[str] = None, stop: bool = False) -> float:
    """Rs: the booked real results (of one day). stop=True: as the loss stops count them - a structure closed outside
    the app whose closing trades were not found counts as its worst loss."""
    return float(sum((r.get("stop_as", r.get("net", 0.0)) if stop else r.get("net", 0.0))
                     for r in st["trades"] if day is None or r.get("day") == day))


def _worst_of(s: dict) -> float:
    """Rs: the most this structure can still lose: an open, complete one at its real prices; any other at the worst
    of any part of it (`worst_partial`)."""
    if s.get("status") == "open" and s.get("worst_real"):
        return float(s["worst_real"])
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
    add("trading_day", is_trading_day(now.date()))
    t0 = SUPPORTED.get(agent, {}).get("entry")
    start = datetime.combine(now.date(), t0) if t0 else None
    add("entry_window", start is not None and start <= _naive(now) < start + timedelta(seconds=ENTRY_LATE_S),
        f"{t0.strftime('%H:%M:%S') if t0 else '-'} + {ENTRY_LATE_S} s")
    try:
        st = _load()
    except PilotError as exc:
        add("state_readable", False, str(exc))
        return out
    add("state_readable", True)
    add("first_try_today", not st["attempts"].get(agent, {}).get(day), "one try a day")
    add("no_structure_open", not any(s["agent"] == agent and s["status"] not in DONE for s in st["structures"].values()))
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


def _sign(leg: dict) -> int:
    return 1 if leg["side"] == "BUY" else -1


def worst_loss(legs: list[dict], prices: list[float], qty: int) -> float:
    """Rs: the largest loss at expiry of option legs traded at `prices`; inf when it has no limit. The payoff is a
    straight line between strikes, so its lowest point is at 0, at a strike, or above the highest strike - and there
    only when more calls are sold than bought."""
    if sum(_sign(leg) for leg in legs if leg["opt"] == "CE") < 0:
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
            o["msg"] = _scrub(str(r["msg"])[:300])
    except Exception as exc:
        o["msg"] = "read failed: " + _err(exc, 200)


def _follow(st: dict, o: dict, wait: float = TRACK_S) -> None:
    """Follow one order to its end: read it every second; what is still open after `wait` seconds is cancelled."""
    end = _mono() + wait
    while True:
        _read(o)
        if o["status"] in FINAL or _mono() >= end:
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
    _save(st)


def _send(st: dict, leg: dict, side: str, qty: int, limit: float, purpose: str) -> dict:
    """One real LIMIT order, written to the state file before it leaves and followed to its end."""
    if _sebi_state() == "KILLED":
        raise PilotError("the kill switch is set: no real order is sent")
    day = now_ist().date().isoformat()
    n = int(st["orders_by_day"].get(day, 0))
    if n >= MAX_ORDERS_DAY:
        raise PilotError(f"the day's limit of {MAX_ORDERS_DAY} real orders is reached")
    if int(qty) <= 0 or not float(limit) > 0:
        raise PilotError(f"no order for {qty} at {limit}")
    o = {"tag": _tag(purpose, leg.get("i", 0)), "oid": "", "side": side, "qty": int(qty), "limit": float(limit),
         "purpose": purpose, "status": "SENDING", "filled": 0, "avg": 0.0, "msg": "", "t": _iso(now_ist())}
    leg["orders"].append(o)
    st["orders_by_day"][day] = n + 1
    _save(st)
    try:
        o["oid"] = _broker.place(leg["symbol"], leg["exchange"], side, int(qty), leg["product"], float(limit), o["tag"])
        o["status"] = "SENT"
    except Exception as exc:
        o["status"] = "REJECTED" if _definite(exc) else "UNKNOWN"
        o["msg"] = _err(exc)
    _save(st)
    if o["status"] != "REJECTED":
        _follow(st, o)
    _event(st, f"{purpose} {side} {qty} {leg['symbol']} limit {limit:.2f}: {o['status']} filled {o['filled']} at "
               f"{o['avg']:.2f}{' - ' + o['msg'] if o['msg'] and o['status'] != 'COMPLETE' else ''}",
           error=o["status"] not in ("COMPLETE", "CANCELLED"))
    _save(st)
    return o


def _market_open(now: datetime) -> bool:
    return is_trading_day(now.date()) and MARKET_OPEN <= now.time() < MARKET_CLOSE


def _agrees(s: dict, tries: int = AGREE_TRIES) -> Optional[bool]:
    """Do the broker's positions in the structure's contracts equal the app's own records? True / False, or None when
    the broker's positions cannot be read. A difference counts only after `tries` looks a second apart (a fill can
    reach the positions a moment after the order's status); it is kept in s["broker_diff"]."""
    want = {(leg["symbol"], leg["product"]): _net(leg) for leg in s["legs"]}
    have = None
    for i in range(max(1, tries)):
        try:
            pos = _broker.positions()
            have = {k: int(pos.get(k, 0)) for k in want}
            if have == want:
                s.pop("broker_diff", None)
                return True
        except Exception as exc:
            have = None
            logger.warning("[REAL] the broker's positions are unavailable: {}", _err(exc))
        if i + 1 < tries:
            _sleep(POLL_S)
    if have is None:
        return None
    s["broker_diff"] = [{"symbol": k[0], "app": want[k], "broker": have[k]} for k in want if want[k] != have[k]]
    return False


def _attention(st: dict, s: dict, why: str) -> bool:
    s["status"] = "needs_attention"
    s["tries"] = int(s.get("tries") or 0) + 1
    s["retry_at"] = _iso(now_ist() + timedelta(minutes=min(15, s["tries"])))
    s["attention"] = why
    held = {leg["symbol"]: _net(leg) for leg in s["legs"] if _net(leg)}
    _event(st, f"{s['rid']} NEEDS ATTENTION: {why}. Real position by the app's records: {held or 'none'}. Next try "
               f"{s['retry_at'][11:16]}; it can also be closed in the broker's own app.", error=True)
    _save(st)
    return False


def _hands_off(st: dict, s: dict, orders: list[str]) -> None:
    """A day ended and the app has not seen how these orders of the structure ended: they may have traded. Its records
    may be incomplete, so the pilot sends nothing more for it, ever. What the account holds of it is bought options,
    or sold options with their bought ones behind them; it stays to its expiry unless the owner closes it."""
    s["hands_off"] = True
    s["status"] = "needs_attention"
    for k in ("retry_at", "agree_seen", "gone_seen"):
        s.pop(k, None)
    held = {leg["symbol"]: _net(leg) for leg in s["legs"] if _net(leg)}
    s["attention"] = (f"the app never saw how {', '.join(orders)} ended, so its records may be incomplete: it sends "
                      "nothing more for this structure. Look at it in the broker's own app")
    text = (f"{s['rid']} NEEDS YOU: {s['attention']}. By the app's records the account holds {held or 'nothing'} of "
            f"it; what is really there is covered (no sold option without its bought one) and can stay to its expiry "
            f"on {s['expiry']}, or be closed in the broker's own app.")
    _event(st, text, error=True)
    _save(st)
    _tell(text)


def _differs(st: dict, s: dict, ok: Optional[bool]) -> bool:
    return _attention(st, s, "the broker's positions cannot be read: nothing is sent" if ok is None else
                      f"the broker's positions differ from the app's records ({s.get('broker_diff')}): nothing is sent")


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
    for short in WAY_OUT:
        for band in UNWIND_BANDS:
            todo = [leg for leg in s["legs"] if (_net(leg) < 0 if short else _net(leg) > 0)]
            if not todo:
                break
            if not _market_open(now_ist()):
                return _attention(st, s, "the market is closed: the way out goes on at the next open")
            ok = _agrees(s)
            if ok is not True:
                return _differs(st, s, ok)
            try:
                q = _broker.quotes([f"{leg['exchange']}:{leg['symbol']}" for leg in todo])
            except Exception as exc:
                q = {}
                _event(st, f"{s['rid']}: no quotes for the way out ({str(exc)[:120]})", error=True)
            for leg in todo:
                side = "BUY" if short else "SELL"
                px = limit_price(side, q.get(leg["symbol"]) or {}, band)
                if px is None:
                    continue
                try:
                    o = _send(st, leg, side, abs(_net(leg)), px, "unwind")
                except PilotError as exc:
                    return _attention(st, s, str(exc))
                if o["status"] not in FINAL:
                    return _attention(st, s, "an order's fate is not known yet: nothing more is sent until the broker "
                                             "shows it or the day has ended")
        if short and any(_net(leg) < 0 for leg in s["legs"]):
            return _attention(st, s, "an option sold could not be bought back: the bought options stay as its cover")
    if any(_net(leg) != 0 for leg in s["legs"]):
        return _attention(st, s, "a bought option could not be sold")
    ok = _agrees(s)
    if ok is not True:
        return _differs(st, s, ok)
    s["status"] = "aborted"
    for k in ("retry_at", "attention"):
        s.pop(k, None)
    if any(int(o.get("filled") or 0) for leg in s["legs"] for o in leg["orders"]):
        _book(st, s, "aborted")
    _event(st, f"{s['rid']}: no real position is left (entry given up: {s.get('why', '')})")
    _save(st)
    return True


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
    the app's own filled orders + `settle` (the value at expiry, or the cash of trades made outside the app) - the
    charges. unknown=True: the way it was closed is not known - the row counts as nothing in the totals and as the
    structure's worst loss for the loss stops."""
    cash, cost = _cash(s)
    gross = round(cash + settle, 2)
    row = {"t": _iso(now_ist()), "day": now_ist().date().isoformat(), "rid": s["rid"], "agent": s["agent"],
           "paper_gid": s["paper_gid"], "kind": kind, "lots": s["lots"], "qty": s["qty"], "gross": gross,
           "cost": round(cost + extra_cost, 2), "net": round(gross - cost - extra_cost, 2), "estimate": True}
    if unknown:
        worst = max(float(s.get(k) or 0.0) for k in ("worst_partial", "worst_at_limits", "worst_real"))
        row.update(unknown=True, own_orders_net=row["net"], gross=0.0, cost=0.0, net=0.0, stop_as=-abs(worst))
    if S is not None:
        row["S"] = round(float(S), 2)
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
            return _clean(out)


def _skip(out: dict, why: str, st: Optional[dict] = None) -> dict:
    out["reason"] = why
    if why != "on":                            # switched off = silent
        if st is not None:
            _event(st, f"{out['agent']}: no real entry ({why})")
            _save(st)
        else:
            logger.info("[REAL] {}: no real entry ({})", out["agent"], why)
    return out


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
    n_lots = lots()
    qty = n_lots * lot
    # 1. quotes: every leg a normal two-sided book of this minute; the account holds nothing in these contracts
    try:
        q = _broker.quotes([f"{leg['exchange']}:{leg['symbol']}" for leg in legs])
    except Exception as exc:
        return _skip(out, f"no_quotes: {str(exc)[:120]}", st)
    for leg in legs:
        bad = quote_ok(q.get(leg["symbol"]), now)
        if bad:
            return _skip(out, f"quote_{bad}: {leg['symbol']}", st)
    try:
        pos = _broker.positions()
    except Exception as exc:
        return _skip(out, f"positions_unknown: {str(exc)[:120]}", st)
    held = {leg["symbol"]: int(pos.get((leg["symbol"], leg["product"]), 0)) for leg in legs}
    if any(held.values()):
        return _skip(out, f"account_holds_these_contracts: { {k: v for k, v in held.items() if v} }", st)
    limits = [limit_price(leg["side"], q[leg["symbol"]], ENTRY_BAND) for leg in legs]
    touch = [float(q[leg["symbol"]]["ask" if leg["side"] == "BUY" else "bid"]) for leg in legs]
    credit_touch = round(sum(-_sign(leg) * p for leg, p in zip(legs, touch)), 2)
    if credit_touch <= 0:
        return _skip(out, "no_credit", st)
    # 2. the worst loss if every order fills at its limit - of the whole structure and of any part of it the pilot can
    #    be left holding - and the broker's own margin figure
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
        return _skip(out, f"margin_unknown: {str(exc)[:120]}", st)
    if not need > 0 or not free > 0:
        return _skip(out, "margin_unknown", st)
    if need > MARGIN_SHARE * free:
        return _skip(out, f"margin_short: needs Rs {need:,.0f}, free Rs {free:,.0f}", st)
    # 3. the try is on file before the first order
    rid = f"REAL-{agent}-{day.replace('-', '')}"
    s = {"rid": rid, "agent": agent, "paper_gid": gid, "day": day, "expiry": expiry, "lots": n_lots, "lot": lot,
         "qty": qty, "status": "opening", "legs": legs, "credit_touch": credit_touch, "worst_at_limits": whole,
         "worst_partial": worst,
         "margin_needed": round(need, 2), "margin_free": round(free, 2), "started": _iso(now)}
    st["structures"][rid] = s
    st["attempts"].setdefault(agent, {})[day] = rid
    _event(st, f"{rid}: real entry starts - {n_lots} lot(s) x {lot}, credit at the book {credit_touch:.2f}, worst loss "
               f"Rs {whole:,.0f} (Rs {worst:,.0f} if it stops half-way), margin Rs {need:,.0f} of Rs {free:,.0f} free")
    _save(st)
    out.update(rid=rid)
    # 4. the bought options first ...
    for leg in [x for x in legs if x["side"] == "BUY"]:
        why = _entry_order(st, leg, "BUY", qty, limits[leg["i"]])
        if why:
            return _give_up(st, s, out, why)
    ok = _agrees(s)                            # ... and only when the broker shows both, the sold ones
    if ok is not True:
        return _give_up(st, s, out, "the broker's positions do not show the bought options"
                        + ("" if ok is None else f" ({s.get('broker_diff')})"))
    sold = [x for x in legs if x["side"] == "SELL"]
    try:                                       # on a fresh quote: the purchases took time
        q2 = _broker.quotes([f"{leg['exchange']}:{leg['symbol']}" for leg in sold])
    except Exception as exc:
        return _give_up(st, s, out, f"no quotes for the options to sell ({str(exc)[:120]})")
    for leg in sold:
        bad = quote_ok(q2.get(leg["symbol"]), now_ist())
        if bad:
            return _give_up(st, s, out, f"quote_{bad}: {leg['symbol']}")
        limits[leg["i"]] = limit_price("SELL", q2[leg["symbol"]], ENTRY_BAND)
    paid = sum(_avg(leg) for leg in legs if leg["side"] == "BUY")
    if not sum(float(q2[leg["symbol"]]["bid"]) for leg in sold) - paid > 0:
        return _give_up(st, s, out, "no credit is left after the purchases")
    worst2 = worst_partial(legs, [_avg(leg) if leg["side"] == "BUY" else limits[leg["i"]] for leg in legs], qty)
    if not worst2 <= min(cap, room):
        return _give_up(st, s, out, f"worst loss Rs {worst2:,.0f} above the limit Rs {min(cap, room):,.0f} after the "
                                    f"purchases")
    for leg in sold:
        why = _entry_order(st, leg, "SELL", qty, limits[leg["i"]])
        if why:
            return _give_up(st, s, out, why)
    # 5. open
    fills = [_avg(leg) for leg in legs]
    s.update(status="open", fills=fills, opened=_iso(now_ist()),
             credit_real=round(sum(-_sign(leg) * p for leg, p in zip(legs, fills)), 2),
             worst_real=worst_loss(legs, fills, qty))
    text = (f"{rid} OPEN: {n_lots} lot(s), credit {s['credit_real']:.2f} a unit = Rs {s['credit_real'] * qty:,.0f}, "
            f"worst loss Rs {s['worst_real']:,.0f}, expiry {expiry}")
    _event(st, text)
    _save(st)
    _tell(text)
    out.update(status="open", reason="", credit=s["credit_real"], worst_loss=s["worst_real"])
    return out


def _entry_order(st: dict, leg: dict, side: str, qty: int, limit: float) -> Optional[str]:
    """Send one order of an entry. None when it filled completely, else why the entry ends here."""
    try:
        o = _send(st, leg, side, qty, limit, "entry")
    except PilotError as exc:
        return str(exc)
    if o["status"] != "COMPLETE" or int(o["filled"]) != int(qty):
        return (f"{leg['symbol']} was not {'bought' if side == 'BUY' else 'sold'} completely "
                f"({o['status']}, {o['filled']} of {qty}{', ' + o['msg'] if o['msg'] else ''})")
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
    _tell(f"{s['rid']}: the entry was given up ({why}). " + ("No real position is left." if flat else
                                                              "A real position may still be open: it needs attention."))
    return out


# ── afterwards ────────────────────────────────────────────────────────────────────────────────────────────────────────
def tick(now: Optional[datetime] = None) -> dict:
    """Read every order that has not ended, finish an unfinished entry or way out in market hours (an entry is never
    continued: it is unwound), and take the pilot's hands off a structure with an order of an earlier day whose end
    the app never saw. Does nothing without a state file."""
    with _LOCK:
        now = now or now_ist()
        out = {"worked": []}
        if not has_state():
            return out
        try:
            st = _load()
        except PilotError as exc:
            logger.error("[REAL] {}", exc)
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
        if not _market_open(now):
            return out
        for s in list(st["structures"].values()):
            if s["status"] not in UNSAFE or s["expiry"] < today or s.get("hands_off"):
                continue
            due = _when(s.get("retry_at"))
            if due is not None and _naive(now) < due:
                continue
            if s["status"] == "opening":
                s["why"] = s.get("why") or "the entry was interrupted"
            try:
                _flatten(st, s)
            except Exception as exc:
                _trace(f"{s['rid']}: the way out failed")
                _attention(st, s, _err(exc, 160))
            out["worked"].append((s["rid"], s["status"]))
        return out


def reconcile(now: Optional[datetime] = None) -> dict:
    """Compare the real positions the pilot believes it holds with the broker's, in market hours. The broker is the
    truth: a difference is reported (ERROR), nothing is traded. A structure whose every leg is gone at the broker on
    two looks GONE_S apart was closed by the owner: it is marked `closed_outside` and left alone."""
    with _LOCK:
        now = now or now_ist()
        out = {"ok": True, "diffs": [], "checked": 0}
        if not has_state() or not _market_open(now):
            return out
        st = _load()
        today = now.date().isoformat()
        live = [s for s in st["structures"].values()
                if s["status"] in ("open", "needs_attention") and s["expiry"] >= today and not _pending(s)]
        if not live:
            return out
        try:
            pos = _broker.positions()
        except Exception as exc:
            logger.warning("[REAL] reconcile: the broker's positions are unavailable: {}", _err(exc))
            return {"ok": None, "diffs": [], "checked": 0}
        for s in live:
            want = {(leg["symbol"], leg["product"]): _net(leg) for leg in s["legs"]}
            have = {k: int(pos.get(k, 0)) for k in want}
            out["checked"] += 1
            if have == want:
                s.setdefault("agree_seen", _iso(now))  # since when the broker shows what the app's records say
            else:
                s.pop("agree_seen", None)
            if any(want.values()) and not any(have.values()):
                first = _when(s.get("gone_seen"))
                if first is None:
                    s["gone_seen"] = _iso(now)
                    _event(st, f"{s['rid']}: the broker shows none of its legs; looked at again in a few minutes")
                elif (_naive(now) - first).total_seconds() >= GONE_S:
                    ext = _outside(s)
                    s["status"] = "closed_outside"
                    for k in ("retry_at", "attention", "gone_seen"):
                        s.pop(k, None)
                    if ext is None:
                        _book(st, s, "closed_outside", unknown=True,
                              note="closed outside the app; its closing trades were not found among the broker's "
                                   "trades of today: the result is unknown and counts as the worst loss for the stops")
                        text = (f"{s['rid']}: closed outside the app. The app does not know the closing prices: see "
                                "the broker's contract note. For the loss stops it counts as the worst case.")
                    else:
                        row = _book(st, s, "closed_outside", settle=ext[0], extra_cost=ext[1],
                                    note="closed outside the app; closing trades taken from the broker's trades of today")
                        text = (f"{s['rid']}: closed outside the app. Estimated real result Rs {row['net']:,.0f} "
                                f"(after Rs {row['cost']:,.0f} charges).")
                    _event(st, text)
                    _tell(text)
                continue
            s.pop("gone_seen", None)
            if s.get("hands_off") and have == want and not any(want.values()):
                if (_naive(now) - _when(s["agree_seen"])).total_seconds() >= GONE_S:
                    s["status"] = "aborted"            # nothing by the records, nothing at the broker: it has ended
                    for k in ("retry_at", "attention"):
                        s.pop(k, None)
                    if any(int(o.get("filled") or 0) for leg in s["legs"] for o in leg["orders"]):
                        _book(st, s, "aborted")
                    text = (f"{s['rid']}: the broker shows none of its contracts and the app's records hold none: it "
                            "has ended.")
                    _event(st, text)
                    _tell(text)
                continue
            diffs = [{"symbol": k[0], "app": want[k], "broker": have[k]} for k in want if want[k] != have[k]]
            if diffs:
                out["ok"] = False
                out["diffs"] += diffs
                if (s["status"] == "open" or s.get("hands_off")) and s.get("mismatch_day") != today:
                    s["mismatch_day"] = today
                    _event(st, f"{s['rid']}: the broker's positions differ from the app's records: {diffs}", error=True)
        st["last_reconcile"] = {"t": _iso(now), "ok": out["ok"], "checked": out["checked"], "diffs": out["diffs"]}
        _save(st)
        return out


def _outside(s: dict) -> Optional[tuple[float, float]]:
    """(Rs received minus paid, estimated charges) of the trades that closed the structure outside the app, from the
    broker's trades of today. None unless, in every leg, they are exactly the opposite of the app's own position."""
    try:
        trades = _broker.trades()
    except Exception as exc:
        logger.warning("[REAL] {}: the broker's trades are unavailable: {}", s["rid"], _err(exc))
        return None
    own = {o["oid"] for leg in s["legs"] for o in leg["orders"] if o.get("oid")}
    cash = cost = 0.0
    for leg in s["legs"]:
        rows = [t for t in trades if t["symbol"] == leg["symbol"] and t["product"] == leg["product"]
                and t["oid"] not in own and t["side"] in ("BUY", "SELL") and t["qty"] > 0 and t["price"] > 0]
        if sum((1 if t["side"] == "BUY" else -1) * t["qty"] for t in rows) != -_net(leg):
            return None
        by_order: dict = {}
        for t in rows:
            by_order[(t["oid"], t["side"])] = by_order.get((t["oid"], t["side"]), 0.0) + t["qty"] * t["price"]
        for (_, side), value in by_order.items():
            cash += value if side == "SELL" else -value
            cost += order_cost(side, value)
    return round(cash, 2), round(cost, 2)


def _expiry_level(s: dict) -> Optional[float]:
    """The index level the expiry is settled at, as the paper book has it: the paper twin's own settlement level, else
    the mean of the expiry day's 15:00-15:29 closes (only the full window on the expiry day itself)."""
    try:
        sp = (getattr(_agent(s["agent"]), "structures", None) or {}).get(s["paper_gid"]) or {}
        if sp.get("status") == "settled" and float(sp.get("settle_S") or 0) > 0:
            return float(sp["settle_S"])
    except Exception:
        pass
    from agents import validated_strangle as VS
    exp = date.fromisoformat(s["expiry"])
    closes = VS.expiry_closes(exp) or []
    if len(closes) >= VS.SETTLE_N_CLOSES or (closes and exp < now_ist().date()):
        return sum(closes) / len(closes)
    return None


def settle_due(now: Optional[datetime] = None) -> list[str]:
    """Book the ESTIMATED result of every real structure whose expiry has passed: each leg at its value against the
    expiry level (the exchange settles the real one in cash; the contract note is the truth). Never an order. A
    structure that was still unfinished at its expiry is booked the same way, from the app's own records, with a note."""
    with _LOCK:
        now = now or now_ist()
        done = []
        if not has_state():
            return done
        st = _load()
        import costs
        today = now.date().isoformat()
        for s in st["structures"].values():
            if s["status"] in DONE or _pending(s):
                continue
            exp = s["expiry"]
            if today < exp or (today == exp and now.time() < SETTLE_T):
                continue
            try:
                S = _expiry_level(s)
            except Exception as exc:
                logger.warning("[REAL] {}: expiry level unavailable: {}", s["rid"], _err(exc))
                S = None
            if S is None:
                continue
            settle = stt = 0.0
            for leg in s["legs"]:
                value = max(0.0, S - leg["strike"]) if leg["opt"] == "CE" else max(0.0, leg["strike"] - S)
                n = _net(leg)
                settle += n * value
                if n > 0 and value > 0:
                    stt += costs.exercise_stt(n * value)
            note, unknown = "", False
            if s.get("hands_off") and (s.get("mismatch_day") or not s.get("agree_seen")):
                unknown = True
                note = ("the app never saw how one of its orders ended, and the broker's positions were not seen to "
                        "equal its records: the result is unknown (see the broker's contract notes) and counts as "
                        "the worst loss for the stops")
            elif s["status"] != "open":
                note = "was not a finished structure at its expiry: booked from the app's own records"
            elif s.get("mismatch_day"):
                note = "the broker's positions differed from the app's records: check the contract note"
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
    now = now or now_ist()
    out = {}
    try:
        if test_due(now):
            out["test"] = connection_test(now)
        if not has_state():
            return out
        out["tick"] = tick(now)
        if now.minute % RECONCILE_EVERY_MIN == RECONCILE_EVERY_MIN // 2:
            out["reconcile"] = reconcile(now)
        out["settled"] = settle_due(now)
    except Exception as exc:
        _trace("the minute job failed")
        out["error"] = _err(exc, 200)
    return _clean(out)


def status(now: Optional[datetime] = None) -> dict:
    """Read-only: the pilot's switches, every condition of an entry, the real structures and results."""
    now = now or now_ist()
    out = {"enabled": bool(getattr(settings, "live_pilot_enabled", False)), "listed": list(listed()),
           "supported": list(SUPPORTED), "lots": lots(), "max_lots": MAX_LOTS,
           "until": str(getattr(settings, "live_pilot_until", "") or ""),
           "fixed_address_set": _fixed_address_ok(), "kill_switch": _sebi_state(),
           "orders_leave": "through the relay" if getattr(settings, "live_pilot_proxy", "") else "from this machine",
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
    if settings.trading_mode != "PAPER" or not _fixed_address_ok() or not is_trading_day(now.date()):
        return None
    if not TEST_FROM <= now.time() < TEST_TO or _sebi_state() != "ACTIVE":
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
        res["ok"] = bool(res["steps"]) and all(res["steps"].values()) and not res.get("error")
        said = "; ".join(f"{k}: {'yes' if v else 'NO'}" for k, v in res["steps"].items())
        res["summary"] = "; ".join(x for x in (said, res.get("detail", ""), res.get("error", "")) if x)
        text = f"connection test ({kind}): {'PASSED' if res['ok'] else 'FAILED'} - {res['summary']}"
        _event(st, text, error=not res["ok"])
        _save(st)
        _tell(text)
        return _clean({"ran": True, **res})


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
    q = _broker.quotes([f"NSE:{s}" for s in TEST_SYMBOLS])
    pos = _broker.positions()                    # unreadable = the test ends here, before any order
    sym = next((s for s in TEST_SYMBOLS if quote_ok(q.get(s), now) is None and float(q[s]["ask"]) <= TEST_MAX_PRICE
                and not pos.get((s, product))), None)
    if sym is None:
        res["detail"] = "no test share with a normal book"
        steps["test share found"] = False
        return
    leg = {"i": 0, "symbol": sym, "exchange": "NSE", "product": product, "orders": res["orders"]}
    res["symbol"] = sym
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
        if o["status"] not in FINAL:
            res["detail"] += "; the order may still be open - look at it in the broker's own app"
        elif int(o["filled"]) > 0:                   # it filled against all odds: sell the share again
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
    """Sell what the test bought, up to three tries on fresh quotes. The sale price, or None (said in the result)."""
    price = None
    for band in (0.005, 0.02, 0.05):
        n = _net(leg)
        if n <= 0 or _pending({"legs": [leg]}):
            break
        q = _broker.quotes([f"NSE:{leg['symbol']}"])
        px = limit_price("SELL", q.get(leg["symbol"]) or {}, band)
        if px is None:
            continue
        o = _send(st, leg, "SELL", n, px, "test")
        if o["status"] == "COMPLETE":
            price = float(o["avg"])
    if _net(leg) != 0 or _pending({"legs": [leg]}):
        res["detail"] = "; ".join(x for x in (res.get("detail", ""), (
            f"{leg['symbol']}: {_net(leg)} share by the app's records and an order may still be open - look at it in "
            "the broker's own app")) if x)
        return None
    return price
