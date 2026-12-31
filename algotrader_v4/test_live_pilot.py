"""The real-money pilot (live_pilot.py). No test talks to a real broker: a made-up one plays every way a real order
can end, and after every fill it checks that no sold option is left without a bought one behind it."""
import asyncio
import json
import os
import random
import re
import sys
import tempfile
from contextlib import contextmanager
from datetime import date, datetime, time as dtime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
import math

os.environ.setdefault("PERFORMANCE_FILE", os.path.join(tempfile.mkdtemp(), "performance.json"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pytest  # noqa: E402
from loguru import logger  # noqa: E402

import costs  # noqa: E402
import live_pilot as LP  # noqa: E402
from agents.validated_base import ValidatedPosition  # noqa: E402
from config import Settings, settings  # noqa: E402
from ist_clock import now_ist  # noqa: E402

IST = now_ist().tzinfo
THU, FRI, SAT, MON, EXP, WED = (date(2026, 12, d) for d in (3, 4, 5, 7, 8, 9))     # EXP: the Tuesday expiry
REAL_AGENT = LP._agent
GID, RID = "WCF-20261204", "REAL-opt_wcfri-20261204"


def sym(opt, k, exp=EXP):
    return f"NIFTY{exp:%y%m%d}{k}{opt}"


SC, SP, WC, WP = sym("CE", 26_400), sym("PE", 25_600), sym("CE", 26_800), sym("PE", 25_200)   # sold, sold, bought, bought
BOOK = {SC: [12.00, 12.20], SP: [14.00, 14.25], WC: [3.00, 3.10], WP: [5.00, 5.15]}           # [best bid, best offer]
SHARES = {"ITC": [430.00, 430.05], "NTPC": [350.00, 350.05], "POWERGRID": [300.00, 300.05], "SBIN": [850.00, 850.10],
          "TATASTEEL": [160.00, 160.05]}
ON = {"live_pilot_enabled": True, "live_pilot_strategies": "opt_wcfri", "live_pilot_lots": 1,
      "live_pilot_until": "2026-12-31", "live_pilot_max_loss": 30_000.0, "live_pilot_day_loss_stop": 25_000.0,
      "live_pilot_total_loss_stop": 50_000.0, "live_pilot_proxy": "", "live_pilot_test": "", "live_pilot_stop": False,
      "kite_static_ip": "13.200.10.20", "trading_mode": "PAPER"}


def at(d, hh, mm, ss=0):
    return datetime.combine(d, dtime(hh, mm, ss), tzinfo=IST)


def charges(buys, sells, n_orders):
    """The broker's published option charges, written out a second time (Rs 20 an order, STT on sales, exchange,
    SEBI, stamp duty on purchases, GST)."""
    exch, sebi = (buys + sells) * 0.0003553, (buys + sells) * 1e-6
    return 20 * n_orders + sells * 0.0015 + exch + sebi + buys * 0.00003 + 0.18 * (20 * n_orders + exch + sebi)


# ── exceptions named as the broker library's and the network library's ────────────────────────────────────────────────
class InputException(Exception):
    pass


class TokenException(Exception):
    pass


class PermissionException(Exception):
    pass


class OrderException(Exception):
    pass


class NetworkException(Exception):
    pass


class DataException(Exception):
    pass


class ProxyError(Exception):
    pass


class ConnectTimeout(Exception):
    pass


class ReadTimeout(Exception):
    pass


class Crash(BaseException):
    """The process dies here."""


EXC = {c.__name__: c for c in (InputException, TokenException, PermissionException, OrderException, NetworkException,
                               ProxyError, ConnectTimeout, ReadTimeout, ConnectionError, LP.NotSent)}
FLAKY = ("order", "orders", "positions", "quotes", "cancel", "available", "basket_margin", "trades", "listed")


class Clock:
    def __init__(self, t):
        self.t, self.m = t, 1000.0

    def now(self):
        return self.t

    def mono(self):
        return self.m

    def sleep(self, s):
        self.t += timedelta(seconds=s)
        self.m += s

    def to(self, t):
        assert t >= self.t, "the clock only goes forward"
        self.sleep((t - self.t).total_seconds())


class Fake:
    """A broker with a book for every contract. `plan[(symbol, side)]` lists what happens to the next orders for that
    contract and side (none listed: `default`):
      fill           filled at once at the book (the offer for a buy, the bid for a sale) when the limit reaches it,
                     else it rests
      rest           rests until it is cancelled
      part:N         N filled (at most the order's quantity), the rest rests
      reject         accepted, then rejected by the broker; nothing filled
      refuse:Name    the request is refused with exception Name; no order exists
      lost:Name      exception Name; no order exists (the request never arrived)
      ghost:Name     exception Name, but the order exists and fills (the answer was lost)
      ghost_rest:Name  exception Name; the order exists and rests
      late           rests; a cancel comes too late: it fills completely instead
      stuck          rests; every cancel fails; it stays open until release() or the end of the day
      slow           rests; a cancel is accepted and the exchange confirms it four seconds later
      crash          the process dies before the answer; the order exists and fills
      crash_lost     the process dies; no order exists"""

    def __init__(self, clock):
        self.clock, self.today = clock, clock.t.date()
        self.book = {k: list(v) for k, v in {**BOOK, **SHARES}.items()}
        self.quote_patch, self.no_quote = {}, set()
        self.orders_, self.pos, self.trades_, self.log = {}, {}, [], []
        self.plan, self.default = {}, "fill"
        self.violations = []
        self.fail, self.fail_text = {}, ""          # method -> how many of the next calls fail (-1: every one)
        self.when = {}                                # method -> [None | function]: run at that call of the method
        self.flaky, self.drift, self.rnd = 0.0, 0.0, random.Random(0)
        self.pos_lag, self.frozen_pos = 0, None      # the positions show a fill this many seconds late
        self.seen = [(float("-inf"), {})]             # (when, the positions from then on)
        self.hide_s = 0                               # an order shows in the order list this long after it was placed
        self.free, self.margin = 500_000.0, 55_000.0
        self.kill = "ACTIVE"
        self.cap = None                               # the largest position a contract may ever have
        self.listing = None                           # the contract list; None: every NIFTY contract of the book
        self.tids = True                              # the broker's trades carry a number of their own
        self.n = 0

    # what the tests read
    def places(self):
        keys = ("symbol", "side", "qty", "price", "product", "exchange", "tag", "day")
        return [SimpleNamespace(**dict(zip(keys, c[1:]))) for c in self.log if c[0] == "place"]

    def names(self):
        return [c[0] for c in self.log]

    def held(self):
        return {k[1]: v for k, v in self.pos.items() if v}

    def open_orders(self):
        return [o for o in self.orders_.values() if o["status"] == "OPEN"]

    # the day
    def _roll(self):
        d = self.clock.t.date()
        if d != self.today:
            for o in self.orders_.values():
                if o["status"] == "OPEN":
                    o["status"] = "CANCELLED"         # a day order ends with its day
            self.today = d

    def _session_end(self):
        """15:30: the exchange cancels every day order that is still open; the broker shows that the same evening."""
        if self.clock.t.date() == self.today and self.clock.t.time() >= dtime(15, 30):
            for o in self.orders_.values():
                if o["status"] == "OPEN":
                    o["status"] = "CANCELLED"

    def _call(self, name, *what):
        self._roll()
        self._session_end()
        self.log.append((name,) + what)
        todo = self.when.get(name)
        if todo:
            fn = todo.pop(0)
            if fn:
                fn()
        k = self.fail.get(name, 0)
        if k:
            if k > 0:
                self.fail[name] = k - 1
            raise NetworkException(self.fail_text or f"made up: {name} failed")
        if self.flaky and name in FLAKY and self.rnd.random() < self.flaky:
            raise NetworkException(f"made up: {name} failed")

    def _fill(self, o, n, price):
        if n <= 0:
            return
        key = (o["exchange"], o["symbol"], o["product"])
        self.pos[key] = self.pos.get(key, 0) + (n if o["side"] == "BUY" else -n)
        self.seen.append((self.clock.m, dict(self.pos)))
        o["avg"] = round((o["avg"] * o["filled"] + price * n) / (o["filled"] + n), 4)
        o["filled"] += n
        if o["filled"] >= o["qty"]:
            o["status"] = "COMPLETE"
        self.trades_.append({"oid": o["oid"], "tid": f"T{len(self.trades_) + 1}", "exchange": o["exchange"],
                             "symbol": o["symbol"], "product": o["product"], "side": o["side"], "qty": n, "price": price,
                             "day": self.today})
        for opt in ("CE", "PE"):                      # THE check: a sold option always has a bought one behind it
            if sum(q for (_, s, _p), q in self.pos.items() if s.startswith("NIFTY") and s.endswith(opt)) < 0:
                self.violations.append(f"a bare sold {opt}: {self.held()}")
        if self.cap is not None and abs(self.pos[key]) > self.cap:
            self.violations.append(f"{o['symbol']}: position {self.pos[key]} beyond {self.cap}")

    def _price(self, o):
        bid, ask = self.book[o["symbol"]]
        if o["side"] == "BUY":
            return ask if 0 < ask <= o["limit"] else None
        return bid if bid > 0 and o["limit"] <= bid else None

    # the broker's interface (live_pilot.Broker)
    def quotes(self, instruments):
        self._call("quotes", tuple(i.split(":", 1)[1] for i in instruments))
        out = {}
        for ins in instruments:
            s = ins.split(":", 1)[1]
            if s in self.book and s not in self.no_quote:
                bid, ask = self.book[s]
                q = {"bid": bid, "ask": ask, "ltp": round((bid + ask) / 2, 2) if bid and ask else (bid or ask),
                     "ts": self.clock.t.strftime("%Y-%m-%d %H:%M:%S")}
                q.update(self.quote_patch.get(s, {}))
                out[s] = q
        return out

    def place(self, symbol, exchange, side, qty, product, price, tag):
        self._call("place", symbol, side, qty, price, product, exchange, tag, self.clock.t.date())
        if any(o["symbol"] == symbol and o["status"] == "OPEN" for o in self.orders_.values()):
            self.violations.append(f"two live orders in {symbol}")
        if any(o["tag"] == tag for o in self.orders_.values()):
            self.violations.append(f"tag used twice: {tag}")
        todo = self.plan.get((symbol, side)) or []
        how = todo.pop(0) if todo else self.default
        kind, _, arg = how.partition(":")
        if kind in ("refuse", "lost"):
            raise EXC[arg](self.fail_text or f"made up: {how}")
        if kind == "crash_lost":
            raise Crash()
        self.n += 1
        oid = f"26{self.n:07d}"
        o = {"oid": oid, "tag": tag, "exchange": exchange, "symbol": symbol, "product": product, "side": side,
             "qty": int(qty), "limit": float(price), "status": "OPEN", "filled": 0, "avg": 0.0, "msg": "", "mode": kind,
             "day": self.today, "seen_at": self.clock.m + self.hide_s}
        self.orders_[oid] = o
        if kind in ("fill", "ghost", "crash", "part"):
            px = self._price(o)
            if px is not None:
                self._fill(o, min(int(arg), int(qty)) if kind == "part" else int(qty), px)   # never more than asked
        elif kind == "reject":
            o["status"], o["msg"] = "REJECTED", "made up: the margin is not enough"
        if kind in ("ghost", "ghost_rest"):
            raise EXC[arg](self.fail_text or f"made up: {how}")
        if kind == "crash":
            raise Crash()
        return oid

    def cancel(self, oid):
        self._call("cancel", oid)
        o = self.orders_[oid]
        if o["status"] != "OPEN":
            raise OrderException("made up: the order is not open")
        if o["mode"] == "late":
            self._fill(o, o["qty"] - o["filled"], o["limit"])
            raise OrderException("made up: the order was just filled")
        if o["mode"] == "stuck":
            raise NetworkException("made up: the cancel did not go through")
        if o["mode"] == "slow":
            o.setdefault("cancel_at", self.clock.m + 4)
            return
        o["status"] = "CANCELLED"

    def release(self):
        """Every stuck order either fills or can be cancelled from now on."""
        for o in self.orders_.values():
            if o["status"] == "OPEN" and o["mode"] == "stuck":
                if self.rnd.random() < 0.5:
                    self._fill(o, o["qty"] - o["filled"], o["limit"])
                else:
                    o["mode"] = "rest"

    def order(self, oid):
        self._call("order", oid)
        o = self.orders_[oid]
        if o["day"] != self.today:
            raise DataException("made up: no such order today")
        if o["status"] == "OPEN" and self.clock.m >= o.get("cancel_at", float("inf")):
            o["status"] = "CANCELLED"                 # the exchange has confirmed the slow cancel
        if o["status"] == "OPEN" and o["mode"] != "stuck" and self.drift and self.rnd.random() < self.drift:
            left = o["qty"] - o["filled"]             # the market came to the resting order between two looks
            self._fill(o, self.rnd.choice([left, max(1, left // 2)]), o["limit"])
        return {"status": o["status"], "filled": o["filled"], "avg": o["avg"], "msg": o["msg"]}

    def orders(self):
        self._call("orders")
        return [{"oid": o["oid"], "tag": o["tag"]} for o in self.orders_.values()
                if o["day"] == self.today and self.clock.m >= o["seen_at"]]

    def positions(self):
        self._call("positions")
        if self.frozen_pos is not None:
            return dict(self.frozen_pos)
        return dict([p for t, p in self.seen if t <= self.clock.m - self.pos_lag][-1])

    def trades(self):
        self._call("trades")
        return [{k: v for k, v in t.items() if k != "tid" or self.tids} for t in self.trades_ if t["day"] == self.today]

    def available(self):
        self._call("available")
        return self.free

    def basket_margin(self, orders):
        self._call("basket_margin", [dict(o) for o in orders])
        return self.margin

    def listed(self, exchange):
        self._call("listed", exchange)
        if self.listing is not None:
            return dict(self.listing)
        return {s: EXP.isoformat() for s in self.book if s.startswith("NIFTY")}

    def by_hand(self, symbol, side, qty, price, product="NRML"):
        """The owner trades in the broker's own app."""
        self._roll()
        self.n += 1
        o = {"oid": f"H{self.n}", "tag": "", "exchange": "NFO" if symbol.startswith("NIFTY") else "NSE",
             "symbol": symbol, "product": product, "side": side, "qty": qty,
             "limit": price, "status": "OPEN", "filled": 0, "avg": 0.0, "msg": "", "mode": "hand", "day": self.today,
             "seen_at": self.clock.m}
        self.orders_[o["oid"]] = o
        self._fill(o, qty, price)

    def close_by_hand(self):
        for (_, s, product), q in list(self.pos.items()):
            if q < 0:
                self.by_hand(s, "BUY", -q, self.book[s][1], product)
        for (_, s, product), q in list(self.pos.items()):
            if q > 0:
                self.by_hand(s, "SELL", q, self.book[s][0], product)


class Paper:
    """The paper agent's side of it: one open structure with four legs, as agents/validated_strangle.py keeps them."""

    def __init__(self, legs=None, expiry=EXP, lot=65, status="open"):
        legs = legs or [("CE", 26_400, "SELL"), ("PE", 25_600, "SELL"), ("CE", 26_800, "BUY"), ("PE", 25_200, "BUY")]
        self.structures = {GID: {"gid": GID, "status": status, "lot": lot, "expiry": expiry.isoformat(), "qty": 27 * lot}}
        self.legs = [ValidatedPosition(oid=f"P{i}", agent="opt_wcfri", symbol=sym(opt, k, expiry), exchange="NFO",
                                       product="NRML", side=side, qty=27 * lot, entry_px=10.0, entry_ref=10.0,
                                       opened="2026-12-04T15:00:01", overnight=True, group=GID,
                                       meta={"opt": opt, "strike": k, "expiry": expiry.isoformat(), "leg": i})
                     for i, (opt, k, side) in enumerate(legs)]

    def _legs_of(self, gid):
        return [p for p in self.legs if p.group == gid]


@pytest.fixture
def env(tmp_path, monkeypatch):
    clock = Clock(at(FRI, 15, 0, 5))
    fake, told, logs, closes = Fake(clock), [], [], {}
    e = SimpleNamespace(clock=clock, fake=fake, paper=Paper(), told=told, logs=logs, closes=closes,
                        file=tmp_path / "live_pilot.json")
    monkeypatch.setenv("LIVE_PILOT_FILE", str(e.file))
    monkeypatch.setattr(LP, "_broker", fake)
    monkeypatch.setattr(LP, "now_ist", clock.now)
    monkeypatch.setattr(LP, "_sleep", clock.sleep)
    monkeypatch.setattr(LP, "_mono", clock.mono)
    monkeypatch.setattr(LP, "_sebi_state", lambda: fake.kill)
    monkeypatch.setattr(LP, "_tell", lambda text: told.append(LP._scrub(text)))
    monkeypatch.setattr(LP, "_TOLD", {})
    monkeypatch.setattr(LP, "_quote_at", [float("-inf")])
    monkeypatch.setattr(LP, "_agent", lambda name: e.paper if name == "opt_wcfri" else None)
    from agents import validated_strangle as VS
    monkeypatch.setattr(VS, "expiry_closes", lambda d: list(closes.get(d, [])))
    for k, v in ON.items():
        monkeypatch.setattr(settings, k, v)
    e.state = lambda: json.loads(e.file.read_text())
    e.s = lambda: e.state()["structures"][RID]
    e.entry = lambda: LP.mirror_entry("opt_wcfri", GID)
    sink = logger.add(lambda m: logs.append(str(m)), level="DEBUG")
    yield e
    logger.remove(sink)


def put(e, **parts):
    st = LP._empty()
    st.update(parts)
    e.file.write_text(json.dumps(st))


def structure(status="open", agent="opt_wcfri", day="2026-11-27", expiry="2026-12-01"):
    return {"rid": f"REAL-{agent}-{day.replace('-', '')}", "agent": agent, "paper_gid": "WCF-x", "day": day,
            "expiry": expiry, "lots": 1, "lot": 65, "qty": 65, "status": status, "legs": []}


def edit(e, fn):
    st = e.state()
    fn(st)
    e.file.write_text(json.dumps(st))


def shape(p):
    return (p.symbol[-7:], p.side, p.qty, p.price)


# ── switched off ──────────────────────────────────────────────────────────────────────────────────────────────────────
def test_everything_is_off_by_default():
    f = Settings.model_fields
    assert f["live_pilot_enabled"].default is False
    assert [f[k].default for k in ("live_pilot_strategies", "live_pilot_until", "live_pilot_proxy", "live_pilot_test")] \
        == ["", "", "", ""]
    assert (f["live_pilot_lots"].default, f["live_pilot_max_loss"].default, f["live_pilot_day_loss_stop"].default,
            f["live_pilot_total_loss_stop"].default) == (1, 30_000.0, 25_000.0, 50_000.0)
    assert LP.SUPPORTED == {"opt_wcfri": {"entry": dtime(15, 0)}} and LP.MAX_LOTS == 2 and LP.MAX_ORDERS_DAY == 20
    assert LP.WAY_OUT == (True, False), "a way out starts with the options sold"


def test_switched_off_it_touches_nothing(env, monkeypatch):
    for k, v in Settings.model_fields.items():
        if k.startswith("live_pilot_") or k == "kite_static_ip":
            monkeypatch.setattr(settings, k, v.default)
    assert LP.wanted("opt_wcfri") is False and LP.gate("opt_wcfri") == "on"
    out = env.entry()
    assert out == {"agent": "opt_wcfri", "paper_gid": GID, "status": "skipped", "reason": "on"}
    env.clock.to(at(FRI, 15, 7, 30))
    assert LP.minute() == {} and LP.tick() == {"worked": []} and LP.settle_due() == [] and LP.test_due() is None
    assert LP.reconcile() == {"ok": True, "diffs": [], "checked": 0} and LP.connection_test() == {"ran": False}
    assert env.fake.log == [] and not env.file.exists() and env.told == []
    st = LP.status()
    assert not env.file.with_suffix(".lock").exists(), "not even the lock file"
    assert st["enabled"] is False and st["structures"] == [] and st["real_net_total"] == 0.0 and st["listed"] == []


def test_the_conditions_of_a_real_entry_in_their_order(env):
    assert [c["check"] for c in LP.checks("opt_wcfri")] == [
        "on", "app_in_paper_mode", "agent_supported", "agent_listed", "last_day", "lots", "fixed_address",
        "relay_address", "trading_day", "entry_window", "only_program", "state_readable", "state_writable",
        "first_try_today", "no_structure_open", "loss_limit", "nothing_unfinished", "order_room", "kill_switch_clear",
        "day_loss_stop", "total_loss_stop"]
    assert all(c["ok"] for c in LP.checks("opt_wcfri")) and LP.gate("opt_wcfri") is None


@pytest.mark.parametrize("why,change", [
    ("on", {"live_pilot_enabled": False}),
    ("app_in_paper_mode", {"trading_mode": "LIVE"}),
    ("agent_listed", {"live_pilot_strategies": ""}),
    ("agent_listed", {"live_pilot_strategies": "vrp_winged, auc_fade"}),
    ("last_day", {"live_pilot_until": ""}),
    ("last_day", {"live_pilot_until": "2026-12-03"}),
    ("last_day", {"live_pilot_until": "always"}),
    ("lots", {"live_pilot_lots": 0}),
    ("lots", {"live_pilot_lots": -3}),
    ("fixed_address", {"kite_static_ip": ""}),
    ("fixed_address", {"kite_static_ip": "10.0.0.5"}),
    ("fixed_address", {"kite_static_ip": "127.0.0.1"}),
])
def test_a_setting_that_is_not_right_means_no_order(env, monkeypatch, why, change):
    for k, v in change.items():
        monkeypatch.setattr(settings, k, v)
    assert LP.gate("opt_wcfri") == why
    out = env.entry()
    assert (out["status"], out["reason"]) == ("skipped", why) and env.fake.log == [] and not env.file.exists()


def test_only_the_friday_condor_can_be_repeated(env, monkeypatch):
    monkeypatch.setattr(settings, "live_pilot_strategies", "vrp_naked,opt_wcfri,auc_fade")
    for name in ("vrp_naked", "auc_fade", "vrp_winged", "bld_promoted", ""):
        assert LP.gate(name) in ("agent_supported", "agent_listed") and LP.wanted(name) is False
        assert LP.mirror_entry(name, GID)["status"] == "skipped"
    assert LP.gate("vrp_naked") == "agent_supported" and LP.wanted("opt_wcfri") and env.fake.log == []


def test_the_day_and_the_minutes_of_an_entry(env):
    g = lambda t: LP.gate("opt_wcfri", t)                                       # noqa: E731
    assert g(at(SAT, 15, 0, 5)) == "trading_day" and g(at(date(2026, 12, 25), 15, 0, 5)) == "trading_day"
    assert g(at(FRI, 14, 59, 59)) == "entry_window" and g(at(FRI, 15, 2, 30)) == "entry_window"
    assert g(at(FRI, 10, 20)) == "entry_window" and g(at(FRI, 15, 0)) is None and g(at(FRI, 15, 2, 29)) is None
    assert g(at(date(2026, 12, 31), 15, 0, 5)) is None and g(at(date(2027, 1, 1), 15, 0, 5)) == "last_day"
    env.clock.to(at(FRI, 15, 2, 30))
    assert env.entry()["reason"] == "entry_window" and env.fake.log == []


@pytest.mark.parametrize("why,parts,ok", [
    ("first_try_today", {"attempts": {"opt_wcfri": {"2026-12-04": "x"}}}, False),
    ("first_try_today", {"attempts": {"opt_wcfri": {"2026-12-03": "x"}, "other": {"2026-12-04": "y"}}}, True),
    ("no_structure_open", {"structures": {"a": structure("open")}}, False),
    ("no_structure_open", {"structures": {"a": structure("settled"), "b": structure("aborted"),
                                          "c": structure("closed_outside")}}, True),
    ("nothing_unfinished", {"structures": {"a": structure("needs_attention", agent="other")}}, False),
    ("nothing_unfinished", {"structures": {"a": structure("opening", agent="other")}}, False),
    ("nothing_unfinished", {"structures": {"a": structure("unwinding", agent="other")}}, False),
    ("order_room", {"orders_by_day": {"2026-12-04": 5}}, False),
    ("order_room", {"orders_by_day": {"2026-12-04": 4, "2026-12-03": 20}}, True),
    ("day_loss_stop", {"trades": [{"day": "2026-12-04", "net": -25_000.0}]}, False),
    ("day_loss_stop", {"trades": [{"day": "2026-12-04", "net": -24_999.0}, {"day": "2026-12-03", "net": -20_000.0}]}, True),
    ("day_loss_stop", {"trades": [{"day": "2026-12-04", "net": 0.0, "stop_as": -25_000.0}]}, False),
    ("total_loss_stop", {"trades": [{"day": "2026-11-27", "net": -30_000.0}, {"day": "2026-11-20", "net": -20_000.0}]}, False),
    ("total_loss_stop", {"trades": [{"day": "2026-11-27", "net": -30_000.0}, {"day": "2026-11-20", "net": -20_000.0},
                                    {"day": "2026-11-13", "net": 900.0}]}, True),
    ("total_loss_stop", {"trades": [{"day": "2026-11-27", "net": 0.0, "unknown": True, "stop_as": -24_900.0},
                                    {"day": "2026-11-20", "net": -25_200.0}]}, False),
])
def test_what_is_on_file_decides_too(env, why, parts, ok):
    put(env, **parts)
    assert LP.gate("opt_wcfri") == (None if ok else why)
    if not ok:
        out = env.entry()
        assert (out["status"], out["reason"]) == ("skipped", why) and env.fake.log == []


@pytest.mark.parametrize("state", ["PAUSED", "KILLED", ""])
def test_the_kill_switch_stops_an_entry(env, state):
    env.fake.kill = state
    assert LP.gate("opt_wcfri") == "kill_switch_clear" and env.entry()["reason"] == "kill_switch_clear"
    assert env.fake.log == []


@pytest.mark.parametrize("text", ["", "{", "[]", '{"structures": 3}', "\x00\x01"])
def test_a_state_file_that_cannot_be_read_stops_everything(env, text):
    env.file.write_text(text)
    assert LP.gate("opt_wcfri") == "state_readable" and env.entry()["reason"] == "state_readable"
    env.clock.to(at(FRI, 15, 7, 30))
    assert LP.tick() == {"worked": []} and "error" in LP.minute() and "unreadable" in LP.status()["error"]
    assert env.fake.log == [] and env.file.read_text() == text, "never replaced by an empty state"


# ── the entry ─────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_a_real_entry_buys_the_cover_first_and_ends_as_the_paper_condor(env):
    out = env.entry()
    assert out == {"agent": "opt_wcfri", "paper_gid": GID, "status": "open", "reason": "", "rid": RID, "credit": 17.75,
                   "worst_loss": 24_846.25}
    f = env.fake
    assert [shape(p) for p in f.places()] == [("26800CE", "BUY", 65, 3.20), ("25200PE", "BUY", 65, 5.35),
                                              ("26400CE", "SELL", 65, 11.60), ("25600PE", "SELL", 65, 13.55)]
    assert all((p.product, p.exchange) == ("NRML", "NFO") for p in f.places())
    tags = [p.tag for p in f.places()]
    assert len(set(tags)) == 4 and all(re.fullmatch(r"RPE\d[0-9a-f]{12}", t) for t in tags), tags
    # before the first order: all four quotes, the account's positions, the broker's margin figure and the free balance;
    # before EVERY order a look at the broker's positions (they must equal the app's records); between the purchases and
    # the sales fresh quotes of the two options to sell; and a last look when all four are filled
    assert f.names() == ["quotes", "positions", "basket_margin", "available", "trades",
                         "positions", "place", "order", "positions", "place", "order",
                         "positions", "quotes",
                         "positions", "place", "order", "positions", "place", "order", "positions"]
    assert f.log[0][1] == (SC, SP, WC, WP) and f.log[12][1] == (SC, SP)
    basket = f.log[2][1]
    assert [(o["tradingsymbol"], o["transaction_type"], o["quantity"], o["price"], o["order_type"], o["product"],
             o["exchange"], o["variety"]) for o in basket] == [
        (SC, "SELL", 65, 11.60, "LIMIT", "NRML", "NFO", "regular"), (SP, "SELL", 65, 13.55, "LIMIT", "NRML", "NFO", "regular"),
        (WC, "BUY", 65, 3.20, "LIMIT", "NRML", "NFO", "regular"), (WP, "BUY", 65, 5.35, "LIMIT", "NRML", "NFO", "regular")]
    assert f.held() == {WC: 65, WP: 65, SC: -65, SP: -65} and f.violations == [] and f.open_orders() == []
    st, s = env.state(), env.s()
    assert (s["status"], s["lots"], s["lot"], s["qty"], s["expiry"], s["agent"], s["paper_gid"]) == \
        ("open", 1, 65, 65, "2026-12-08", "opt_wcfri", GID)
    assert (s["credit_touch"], s["worst_at_limits"], s["credit_real"], s["worst_real"]) == (17.75, 24_921.0, 17.75, 24_846.25)
    assert s["worst_partial"] == 25_801.75, "the cover and one sold option only: (400 - 11.60 + 3.20 + 5.35) x 65"
    assert s["fills"] == [12.0, 14.0, 3.1, 5.15] and (s["margin_needed"], s["margin_free"]) == (55_000.0, 500_000.0)
    assert st["attempts"] == {"opt_wcfri": {"2026-12-04": RID}} and st["orders_by_day"] == {"2026-12-04": 4}
    assert st["trades"] == [] and [o["status"] for leg in s["legs"] for o in leg["orders"]] == ["COMPLETE"] * 4
    assert len(env.told) == 1 and "OPEN" in env.told[0] and "24,846" in env.told[0]
    assert env.clock.t == at(FRI, 15, 0, 5) + timedelta(seconds=LP.QUOTE_GAP_S), "only the pause between two quote requests"
    assert s["agree_seen"] == s["agree_last"] == "2026-12-04T15:00:06+05:30", "the last look found the account equal to the records"
    # the same day again: nothing
    n = len(f.log)
    again = env.entry()
    assert (again["status"], again["reason"]) == ("skipped", "first_try_today") and len(f.log) == n
    assert LP.gate("opt_wcfri", at(date(2026, 12, 11), 15, 0, 5)) == "no_structure_open", "one structure at a time"


def test_the_lots_have_a_ceiling_in_the_code(env, monkeypatch):
    monkeypatch.setattr(settings, "live_pilot_lots", 9)
    monkeypatch.setattr(settings, "live_pilot_max_loss", 60_000.0)
    monkeypatch.setattr(settings, "live_pilot_total_loss_stop", 120_000.0)
    assert LP.lots() == 2 and env.entry()["status"] == "open"
    assert {p.qty for p in env.fake.places()} == {130} and env.s()["worst_real"] == 49_692.5
    assert env.fake.violations == []


def test_two_lots_do_not_pass_the_default_loss_limit(env, monkeypatch):
    monkeypatch.setattr(settings, "live_pilot_lots", 2)
    out = env.entry()
    assert out["status"] == "skipped" and out["reason"].startswith("max_loss") and env.fake.places() == []
    assert env.state()["attempts"] == {} and env.state()["structures"] == {}


@pytest.mark.parametrize("patch,why", [
    ({"bid": 0}, "quote_one_sided"), ({"ask": 0}, "quote_one_sided"), ({"bid": 12.5}, "quote_crossed"),
    ({"ask": 15.0}, "quote_wide_spread"), ({"ts": ""}, "quote_no_time"), ({"ts": "2026-12-04 14:57:00"}, "quote_stale"),
    ({"ts": "2026-12-03 15:00:05"}, "quote_stale"), ({"ts": "not a time"}, "quote_no_time"),
])
@pytest.mark.parametrize("leg", [SC, WP])
def test_one_leg_without_a_normal_book_means_no_order_at_all(env, patch, why, leg):
    env.fake.quote_patch[leg] = patch
    out = env.entry()
    assert out["status"] == "skipped" and out["reason"] == f"{why}: {leg}" and env.fake.places() == []
    assert env.state()["attempts"] == {} and env.state()["structures"] == {}


def test_no_quote_no_margin_figure_or_a_held_contract_mean_no_order(env):
    f = env.fake

    def hold(symbol, qty):                                # the account already has a position, made by hand
        f.pos.clear(), f.seen.clear()
        if qty:
            f.pos[("NFO", symbol, "NRML")] = qty
        f.seen.append((float("-inf"), dict(f.pos)))
    for setup, why in [(lambda: f.no_quote.add(WC), "quote_one_sided"),
                       (lambda: f.fail.update(quotes=3), "no_quotes"),            # every one of the three tries
                       (lambda: f.fail.update(positions=1), "positions_unknown"),
                       (lambda: hold(SP, 65), "account_holds_these_contracts"),
                       (lambda: hold(WC, -65), "account_holds_these_contracts"),
                       (lambda: f.fail.update(basket_margin=1), "margin_unknown"),
                       (lambda: f.fail.update(available=1), "margin_unknown"),
                       (lambda: setattr(f, "margin", 0.0), "margin_unknown"),
                       (lambda: setattr(f, "free", 0.0), "margin_unknown"),
                       (lambda: (setattr(f, "margin", 70_000.0), setattr(f, "free", 75_000.0)), "margin_short"),
                       # enough for Friday, not for the expiry day: 2 % of 26,400 x 65 more for each option sold
                       (lambda: (setattr(f, "margin", 55_000.0), setattr(f, "free", 137_000.0)), "margin_short")]:
        f.no_quote.clear(), f.fail.clear(), hold(SC, 0)
        f.margin, f.free = 55_000.0, 500_000.0
        setup()
        out = env.entry()
        assert out["status"] == "skipped" and out["reason"].startswith(why), (why, out)
    assert "needs Rs 55,000 now and about Rs 68,640 more on the expiry day, free Rs 137,000" in out["reason"]
    assert f.places() == [] and env.state()["attempts"] == {} and env.state()["structures"] == {}
    assert len(env.told) == 1 and "no real entry today (quote_one_sided" in env.told[0], "said once a day"
    hold(SC, 0)
    f.margin, f.free = 66_360.0, 150_000.0                # 66,360 + 68,640 = exactly 90 % of the free balance: enough
    f.fail["quotes"] = 2                                  # a quote request that fails twice is asked a third time
    assert env.entry()["status"] == "open" and f.names()[:3] == ["quotes"] * 3
    assert env.s()["margin_expiry_extra"] == 68_640.0 and "68,640 more on the expiry day" in env.state()["events"][-6]["msg"]


def test_no_credit_or_a_loss_above_the_limit_mean_no_order(env, monkeypatch):
    env.fake.book[WC], env.fake.book[WP] = [13.9, 14.0], [12.4, 12.5]
    assert env.entry()["reason"] == "no_credit"
    env.fake.book.update({k: list(v) for k, v in BOOK.items()})
    # the worst case at the limits: Rs 24,921 for the whole condor, Rs 25,801.75 for a part of it. The larger one counts
    monkeypatch.setattr(settings, "live_pilot_max_loss", 25_801.0)
    out = env.entry()
    assert out["reason"].startswith("max_loss") and "25,802" in out["reason"]
    monkeypatch.setattr(settings, "live_pilot_max_loss", 0.0)
    assert env.entry()["reason"].startswith("max_loss")
    assert env.fake.places() == [] and env.state()["attempts"] == {}
    monkeypatch.setattr(settings, "live_pilot_max_loss", 25_801.75)
    assert env.entry()["status"] == "open"


@pytest.mark.parametrize("paper,why", [
    (lambda: Paper(status="opening"), "no_paper_structure"),
    (lambda: Paper(status="settled"), "no_paper_structure"),
    (lambda: Paper(legs=[("CE", 26_400, "SELL"), ("PE", 25_600, "SELL")]), "not_a_condor"),              # a bare strangle
    (lambda: Paper(legs=[("CE", 26_400, "SELL"), ("PE", 25_600, "SELL"), ("CE", 26_800, "BUY")]), "not_a_condor"),
    (lambda: Paper(legs=[("CE", 26_400, "SELL"), ("PE", 25_600, "SELL"), ("PE", 25_400, "BUY"), ("PE", 25_200, "BUY")]),
     "not_a_condor"),                                                                                      # no bought call
    (lambda: Paper(legs=[("CE", 26_400, "SELL"), ("CE", 26_500, "SELL"), ("CE", 26_800, "BUY"), ("PE", 25_200, "BUY")]),
     "not_a_condor"),
    (lambda: Paper(legs=[("CE", 26_400, "SELL"), ("PE", 25_600, "SELL"), ("CE", 26_400, "BUY"), ("PE", 25_200, "BUY")]),
     "not_a_condor"),                                                                                      # one contract twice
    (lambda: Paper(lot=0), "not_a_condor"),
    (lambda: Paper(expiry=FRI), "expires_today"),
    (lambda: Paper(expiry=THU), "expires_today"),
])
def test_only_an_open_four_leg_condor_of_the_paper_agent_is_repeated(env, paper, why):
    env.paper = paper()
    for p in env.paper.legs:
        env.fake.book.setdefault(p.symbol, [10.0, 10.2])
    out = env.entry()
    assert (out["status"], out["reason"]) == ("skipped", why) and env.fake.log == []
    assert env.state()["attempts"] == {} and env.state()["structures"] == {}


def test_other_things_the_paper_side_can_hold_are_refused(env):
    assert LP.mirror_entry("opt_wcfri", "WCF-none")["reason"] == "no_paper_structure"
    for field, value in (("exchange", "BFO"), ("product", "MIS"), ("symbol", "BANKNIFTY26120856000CE")):
        env.paper = Paper()
        setattr(env.paper.legs[2], field, value)
        assert env.entry()["reason"] == "not_a_condor", field
    for key, value in (("opt", "FUT"), ("strike", 0), ("expiry", "2026-12-15"), ("expiry", "soon")):
        env.paper = Paper()
        env.paper.legs[1].meta[key] = value
        assert env.entry()["reason"] == "not_a_condor", key
    env.paper = None
    assert env.entry()["reason"] == "no_paper_structure" and env.fake.log == []


# ── an entry that does not go through ─────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("name", ["InputException", "TokenException", "PermissionException", "ConnectTimeout", "NotSent"])
def test_a_first_order_the_broker_refuses_ends_the_entry_with_nothing_held(env, name):
    env.fake.plan[(WC, "BUY")] = [f"refuse:{name}"]
    out = env.entry()
    assert out["status"] == "aborted" and "was not bought" in out["reason"] and name in out["reason"]
    assert [shape(p) for p in env.fake.places()] == [("26800CE", "BUY", 65, 3.20)]
    assert env.fake.names().count("order") == 0 and env.fake.names().count("orders") == 0, "a refusal is not looked up"
    s = env.s()
    assert s["status"] == "aborted" and s["legs"][2]["orders"][0]["status"] == "REJECTED"
    assert env.state()["trades"] == [] and env.fake.held() == {} and env.fake.violations == []
    assert len(env.told) == 1 and "No real position is left" in env.told[0]
    assert env.entry()["reason"] == "first_try_today", "one try a day"


def test_a_second_bought_option_that_does_not_fill_sells_the_first_again(env):
    env.fake.plan[(WP, "BUY")] = ["rest"]
    out = env.entry()
    assert out["status"] == "aborted" and "was not bought completely (CANCELLED, 0 of 65" in out["reason"]
    assert [shape(p) for p in env.fake.places()] == [("26800CE", "BUY", 65, 3.20), ("25200PE", "BUY", 65, 5.35),
                                                     ("26800CE", "SELL", 65, 2.85)]
    assert env.fake.names().count("cancel") == 1 and env.clock.t == at(FRI, 15, 0, 25), "cancelled after 20 seconds"
    assert env.fake.held() == {} and env.fake.violations == [] and env.fake.open_orders() == []
    row = env.state()["trades"][0]
    assert (row["kind"], row["rid"], row["gross"], row["estimate"]) == ("aborted", RID, -6.5, True)
    assert abs(row["cost"] - charges(201.5, 195.0, 2)) < 0.03 and row["net"] == round(row["gross"] - row["cost"], 2)
    assert abs(row["cost"] - costs.round_trip_cost(201.5, 195.0, "option")) < 0.03
    assert LP.status()["real_net_total"] == row["net"] < 0


def test_a_part_filled_bought_option_is_sold_again_too(env):
    env.fake.plan[(WP, "BUY")] = ["part:30"]
    out = env.entry()
    assert out["status"] == "aborted" and "30 of 65" in out["reason"]
    assert [shape(p) for p in env.fake.places()][2:] == [("26800CE", "SELL", 65, 2.85), ("25200PE", "SELL", 30, 4.75)]
    assert env.fake.held() == {} and env.fake.violations == []


def test_a_first_sale_the_broker_rejects_sells_both_bought_options_again(env):
    env.fake.plan[(SC, "SELL")] = ["reject"]
    out = env.entry()
    assert out["status"] == "aborted" and "was not sold completely (REJECTED" in out["reason"]
    assert [shape(p) for p in env.fake.places()][2:] == [("26400CE", "SELL", 65, 11.60), ("26800CE", "SELL", 65, 2.85),
                                                         ("25200PE", "SELL", 65, 4.75)]
    assert env.fake.held() == {} and env.fake.violations == []


def test_when_the_second_sale_fails_the_option_sold_is_bought_back_before_the_cover_is_sold(env):
    env.fake.plan[(SP, "SELL")] = ["rest"]
    out = env.entry()
    assert out["status"] == "aborted"
    assert [shape(p) for p in env.fake.places()][3:] == [
        ("25600PE", "SELL", 65, 13.55), ("26400CE", "BUY", 65, 12.85), ("26800CE", "SELL", 65, 2.85),
        ("25200PE", "SELL", 65, 4.75)]
    assert env.fake.held() == {} and env.fake.violations == []
    row = env.state()["trades"][0]
    assert row["gross"] == round((12.0 - 12.2 + 3.0 - 3.1 + 5.0 - 5.15) * 65, 2) == -29.25 and row["kind"] == "aborted"
    assert env.state()["orders_by_day"] == {"2026-12-04": 7}


def test_a_part_filled_sale_is_bought_back_too(env):
    env.fake.plan[(SP, "SELL")] = ["part:20"]
    assert env.entry()["status"] == "aborted"
    assert [shape(p) for p in env.fake.places()][4:] == [
        ("26400CE", "BUY", 65, 12.85), ("25600PE", "BUY", 20, 15.00), ("26800CE", "SELL", 65, 2.85),
        ("25200PE", "SELL", 65, 4.75)]
    assert env.fake.held() == {} and env.fake.violations == []


def test_an_order_that_fills_while_it_is_being_cancelled_counts_as_filled(env):
    env.fake.plan[(WC, "BUY")] = ["late"]
    assert env.entry()["status"] == "open" and env.fake.violations == []
    assert env.s()["legs"][2]["orders"][0]["status"] == "COMPLETE" and env.fake.held()[WC] == 65


def test_an_option_sold_that_cannot_be_bought_back_keeps_its_cover(env):
    f = env.fake
    f.plan[(SP, "SELL")] = ["rest"]
    f.plan[(SC, "BUY")] = ["rest", "rest", "rest"]
    out = env.entry()
    assert out["status"] == "needs_attention"
    assert [shape(p) for p in f.places()][4:] == [("26400CE", "BUY", 65, 12.85), ("26400CE", "BUY", 65, 14.05),
                                                  ("26400CE", "BUY", 65, 15.90)], "three tries, each limit further out"
    assert f.held() == {SC: -65, WC: 65, WP: 65} and f.violations == [], "the bought options stay"
    s = env.s()
    assert s["status"] == "needs_attention" and "stay as its cover" in s["attention"] and s["tries"] == 1
    assert len(env.told) == 1 and "NEEDS ATTENTION" in env.told[0] and "stay as its cover" in env.told[0]
    assert "entry given up: " + SP in env.told[0] and f"'{SC}': -65" in env.told[0], "why, and what is held"
    assert LP.gate("opt_wcfri", at(date(2026, 12, 11), 15, 0, 5)) == "no_structure_open"
    # before it is due again: nothing
    n = len(f.log)
    assert LP.tick() == {"worked": []} and len(f.log) == n
    env.clock.sleep(61)
    assert LP.tick() == {"worked": [(RID, "aborted")]}
    assert [shape(p) for p in f.places()][7:] == [("26400CE", "BUY", 65, 12.85), ("26800CE", "SELL", 65, 2.85),
                                                  ("25200PE", "SELL", 65, 4.75)]
    assert f.held() == {} and f.violations == [] and env.s()["status"] == "aborted"
    assert len(env.told) == 2 and "was undone" in env.told[1] and "No real position is left" in env.told[1]
    assert "retry_at" not in env.s() and len(env.state()["trades"]) == 1


def test_a_way_out_not_finished_by_1529_is_handed_to_the_owner_for_good(env):
    """The pilot sends orders for a structure on its entry day only, until 15:29. What is unfinished then is the
    owner's: from that moment no order of the pilot's can cross one the owner makes in the broker's own app."""
    f = env.fake
    f.plan[(SP, "SELL")] = ["rest"]
    f.plan[(SC, "BUY")] = ["rest"] * 3
    env.clock.to(at(FRI, 15, 2, 20))
    assert env.entry()["status"] == "needs_attention"            # the tries end near 15:04
    assert "do NOT trade these contracts yourself" in env.told[-1] and "after 15:29 on the entry day" in env.told[-1]
    edit(env, lambda st: st["structures"][RID].pop("retry_at", None))
    env.clock.to(at(FRI, 15, 29, 30))
    n, told = len(f.places()), len(env.told)
    assert LP.tick() == {"worked": []} and len(f.places()) == n == 7
    s = env.s()
    assert s["hands_off"] is True and s["status"] == "needs_attention" and "unseen" not in s
    assert "its entry day is over and it is not finished" in s["attention"]
    assert len(env.told) == told + 1 and "NEEDS YOU" in env.told[-1]
    assert f"{{'{SC}': -65, '{WC}': 65, '{WP}': 65}}" in env.told[-1] and "that is covered" in env.told[-1]
    assert "From now on no order of the pilot's can cross yours" in env.told[-1]
    assert LP.reconcile()["checked"] == 1, "the comparison goes on until 16:00"
    env.clock.to(at(FRI, 15, 45))
    assert LP.tick() == {"worked": []} and LP.reconcile() == {"ok": True, "diffs": [], "checked": 1}
    n = len(f.log)
    for t in (at(SAT, 10, 0), at(MON, 9, 14, 59)):
        env.clock.to(t)
        assert LP.tick() == {"worked": []} and LP.reconcile()["checked"] == 0
    assert len(f.log) == n, "nothing is asked or sent while the market is closed"
    for t in (at(MON, 9, 15), at(MON, 12, 0), at(EXP, 9, 15), at(EXP, 15, 20)):
        env.clock.to(t)
        assert LP.tick() == {"worked": []} and LP.reconcile()["ok"] is True
    assert len(f.places()) == 7 and f.held() == {SC: -65, WC: 65, WP: 65} and f.violations == []
    assert env.state()["orders_by_day"] == {"2026-12-04": 7} and len(env.told) == told + 1, "said once"
    env.closes[EXP] = [26_000.0] * 30
    env.clock.to(at(EXP, 15, 45))
    assert LP.settle_due() == [RID]
    row = env.state()["trades"][0]
    assert row["kind"] == "settled" and "unknown" not in row and row["gross"] == round((12.0 - 3.1 - 5.15) * 65, 2)
    assert "was not a finished structure at its expiry: booked from the app's own records" in row["note"]


# ── an order whose fate is not known ──────────────────────────────────────────────────────────────────────────────────
def test_an_order_placed_although_the_answer_was_lost_is_found_by_its_tag_and_never_sent_twice(env):
    env.fake.plan[(WC, "BUY")] = ["ghost:ReadTimeout"]
    assert env.entry()["status"] == "open"
    assert len(env.fake.places()) == 4 and env.fake.violations == [] and env.fake.held()[WC] == 65
    o = env.s()["legs"][2]["orders"][0]
    assert o["status"] == "COMPLETE" and o["oid"] and "ReadTimeout" in o["msg"] and env.fake.names().count("orders") == 1


@pytest.mark.parametrize("name", ["ReadTimeout", "ConnectionError", "NetworkException", "OrderException", "ProxyError"])
def test_an_order_whose_fate_is_not_known_blocks_everything_until_the_day_has_ended(env, name):
    f = env.fake
    f.plan[(SC, "SELL")] = [f"lost:{name}"]                       # the request never arrived, but who knows
    out = env.entry()
    assert out["status"] == "needs_attention" and "UNKNOWN" in out["reason"]
    assert len(f.places()) == 3 and f.held() == {WC: 65, WP: 65}, "nothing is sold and nothing is sent again"
    assert env.s()["legs"][0]["orders"][0]["status"] == "UNKNOWN"
    for t in (at(FRI, 15, 2), at(FRI, 15, 10), at(FRI, 15, 29)):
        env.clock.to(t)
        LP.tick()
    assert len(f.places()) == 3 and env.s()["status"] == "needs_attention" and "not known yet" in env.s()["attention"]
    assert f.names().count("orders") > 20, "looked for by its tag again and again"
    for t in (at(FRI, 15, 31), at(FRI, 15, 59)):                    # also after the close
        env.clock.to(t)
        k = f.names().count("orders")
        assert LP.tick() == {"worked": []} and f.names().count("orders") == k + 1
    # the day ended and the app never saw how that order ended: its records may be incomplete -> its part is over
    env.clock.to(at(MON, 9, 0, 30))
    told = len(env.told)
    assert LP.minute()["tick"] == {"worked": []}
    s = env.s()
    assert s["legs"][0]["orders"][0]["status"] == "LAPSED" and s["hands_off"] is True and s["status"] == "needs_attention"
    assert "never saw how SELL 65 " + SC + " of 2026-12-04 ended" in s["attention"] and "retry_at" not in s
    assert len(env.told) == told + 1 and "NEEDS YOU" in env.told[-1] and "is covered" in env.told[-1]
    for t in (at(MON, 9, 15), at(MON, 9, 17), at(MON, 9, 22), at(MON, 12, 0), at(EXP, 9, 15), at(EXP, 15, 27)):
        env.clock.to(t)
        assert LP.tick() == {"worked": []} and LP.reconcile()["ok"] is True
    assert len(f.places()) == 3 and f.held() == {WC: 65, WP: 65} and f.violations == [], "nothing is ever sent again"
    assert len(env.told) == told + 1, "said once"
    assert LP.gate("opt_wcfri", at(date(2026, 12, 11), 15, 0, 5)) == "no_structure_open"
    # the broker showed exactly what the app's records hold from Monday on: the order had not traded. Booked as known
    env.closes[EXP] = [26_000.0] * 30
    env.clock.to(at(EXP, 15, 45))
    assert LP.settle_due() == [RID]
    row = env.state()["trades"][0]
    assert row["gross"] == -536.25 and "unknown" not in row and "was not a finished structure" in row["note"]
    assert env.s()["status"] == "settled" and LP.gate("opt_wcfri", at(date(2026, 12, 11), 15, 0, 5)) is None


def test_an_order_the_broker_shows_late_is_adopted_and_undone(env):
    f = env.fake
    f.hide_s = 45
    f.plan[(SC, "SELL")] = ["ghost:NetworkException"]              # it exists and filled; the order list lags
    out = env.entry()
    assert out["status"] == "needs_attention" and f.held() == {SC: -65, WC: 65, WP: 65} and f.violations == []
    assert len(f.places()) == 3
    env.clock.sleep(70)
    assert LP.tick() == {"worked": [(RID, "aborted")]}
    assert [shape(p) for p in f.places()][3:] == [("26400CE", "BUY", 65, 12.85), ("26800CE", "SELL", 65, 2.85),
                                                  ("25200PE", "SELL", 65, 4.75)]
    assert f.held() == {} and f.violations == [] and env.s()["legs"][0]["orders"][0]["status"] == "COMPLETE"


def test_a_lost_answer_for_an_order_that_rests_is_cancelled_not_repeated(env):
    f = env.fake
    f.plan[(SC, "SELL")] = ["ghost_rest:NetworkException"]
    assert env.entry()["status"] == "aborted"
    assert f.names().count("cancel") == 1 and len(f.places()) == 5 and f.held() == {} and f.violations == []
    assert [o["status"] for o in f.orders_.values() if o["symbol"] == SC] == ["CANCELLED"]


@pytest.mark.parametrize("trades_readable", [True, False])
def test_a_sale_that_filled_unseen_is_never_followed_by_selling_the_cover(env, trades_readable):
    """The worst case: the order list never shows the order, the day ends, and the option was in fact sold."""
    f = env.fake
    f.hide_s = 10 ** 9
    f.plan[(SC, "SELL")] = ["ghost:ReadTimeout"]
    assert env.entry()["status"] == "needs_attention" and f.held() == {SC: -65, WC: 65, WP: 65}
    if not trades_readable:
        f.fail["trades"] = -1                                       # from the entry on
    for t in (at(FRI, 15, 20), at(MON, 9, 15), at(MON, 9, 17), at(MON, 9, 40), at(MON, 15, 0), at(EXP, 9, 15),
              at(EXP, 9, 17), at(EXP, 15, 20)):
        env.clock.to(t)
        LP.tick(), LP.reconcile()
    assert len(f.places()) == 3 and f.violations == [] and f.held() == {SC: -65, WC: 65, WP: 65}
    s = env.s()
    assert s["status"] == "needs_attention" and s["hands_off"] is True and "never saw" in s["attention"]
    differ = [e for e in env.state()["events"] if e["error"] and "differ from the app's records" in e["msg"]]
    found = [t for t in env.told if "not among the orders the app knows" in t]
    if trades_readable:
        # the first comparison of the entry day finds the sale in the broker's own trade list: it is counted from then on
        assert [(t["side"], t["qty"], t["symbol"], t["price"]) for t in s["outside"]] == [("SELL", 65, SC, 12.0)]
        assert len(found) == 1 and f"SELL 65 {SC} at 12.00" in found[0] and "it is yours now" in found[0]
        assert differ == [] and s["agree_seen"] and "mismatch_day" not in s
        assert env.state()["last_reconcile"]["diffs"] == []
    else:
        assert "outside" not in s and found == [] and "agree_seen" not in s
        assert env.state()["last_reconcile"]["diffs"] == [{"symbol": SC, "app": 0, "broker": -65}]
        assert len(differ) == 2, "reported once a day (Monday, Tuesday); Friday's single look was no proof yet"
        assert s["mismatch_day"] == "2026-12-07", "the trade list of Friday can never be read again"
    # the owner closes it in the broker's own app
    env.clock.to(at(EXP, 15, 21))
    f.close_by_hand()
    env.clock.to(at(EXP, 15, 22))
    LP.reconcile()
    env.clock.to(at(EXP, 15, 28))
    LP.reconcile()
    assert len(f.places()) == 3 and f.held() == {}
    if trades_readable:
        row = env.state()["trades"][0]
        assert env.s()["status"] == "closed_outside" and row["kind"] == "closed_outside" and "unknown" not in row
        assert row["gross"] == round((12.0 - 3.1 - 5.15 - 12.2 + 3.0 + 5.0) * 65, 2) == -29.25
        buys, sells = (3.1 + 5.15 + 12.2) * 65, (12.0 + 3.0 + 5.0) * 65
        assert abs(row["cost"] - charges(buys, sells, 6)) < 0.06 and row["outside_trades"] == 4
    else:
        # no trade list, so no made-up result: the structure stays, and counts as its worst case for the loss stops
        assert env.s()["status"] == "needs_attention" and env.state()["trades"] == []
        env.closes[EXP] = [26_000.0] * 30
        env.clock.to(at(EXP, 15, 45))
        assert LP.settle_due() == [RID]
        row = env.state()["trades"][0]
        assert row["kind"] == "settled" and row["unknown"] is True and row["net"] == 0.0 and row["stop_as"] < -20_000


def test_the_process_dying_in_the_middle_is_undone_after_the_restart(env):
    f = env.fake
    f.plan[(WP, "BUY")] = ["crash"]                                # the order went out and filled; the answer never came
    with pytest.raises(Crash):
        env.entry()
    s = env.s()
    assert s["status"] == "opening" and [o["status"] for leg in s["legs"] for o in leg["orders"]] == ["COMPLETE", "SENDING"]
    assert f.held() == {WC: 65, WP: 65}
    assert LP.gate("opt_wcfri") == "first_try_today", "the try was on file before the first order"
    env.clock.to(at(FRI, 15, 1, 30))
    assert LP.tick() == {"worked": [(RID, "aborted")]}
    assert [shape(p) for p in f.places()][2:] == [("26800CE", "SELL", 65, 2.85), ("25200PE", "SELL", 65, 4.75)]
    assert f.held() == {} and f.violations == [] and env.s()["why"] == "the entry was interrupted"


def test_the_process_dying_before_an_order_left_sells_nothing_until_that_is_certain(env):
    f = env.fake
    f.plan[(SC, "SELL")] = ["crash_lost"]
    with pytest.raises(Crash):
        env.entry()
    env.clock.to(at(FRI, 15, 1, 30))
    LP.tick()
    assert len(f.places()) == 3 and env.s()["status"] == "needs_attention" and f.held() == {WC: 65, WP: 65}
    assert env.s()["legs"][0]["orders"][0]["status"] == "SENDING" and "hands_off" not in env.s()
    for t in (at(MON, 9, 15), at(MON, 9, 17), at(MON, 9, 22), at(EXP, 15, 0)):
        env.clock.to(t)
        LP.tick(), LP.reconcile()
    s = env.s()
    assert s["status"] == "needs_attention" and s["hands_off"] is True and s["legs"][0]["orders"][0]["status"] == "LAPSED"
    assert len(f.places()) == 3 and f.held() == {WC: 65, WP: 65} and f.violations == []


def test_an_entry_that_stops_on_something_unforeseen_is_undone_by_the_next_minute(env, monkeypatch):
    real, calls = LP._agrees, []

    def agrees(*a, **k):
        calls.append(1)
        return 1 / 0 if len(calls) == 3 else real(*a, **k)       # the look after the two purchases blows up
    monkeypatch.setattr(LP, "_agrees", agrees)
    out = env.entry()
    assert out["status"] == "error" and "ZeroDivisionError" in out["reason"] and env.fake.held() == {WC: 65, WP: 65}
    assert env.s()["status"] == "opening" and any("Traceback" in x for x in env.logs)
    monkeypatch.setattr(LP, "_agrees", real)
    env.clock.to(at(FRI, 15, 0, 30))
    assert LP.minute()["tick"] == {"worked": [[RID, "aborted"]]} and env.fake.held() == {} and env.fake.violations == []


# ── the broker is the truth ───────────────────────────────────────────────────────────────────────────────────────────
def test_nothing_is_sold_until_the_broker_shows_the_bought_options(env):
    f = env.fake

    def freeze():
        f.frozen_pos = dict(f.pos)                                  # from here the broker's positions stand still
    f.when["positions"] = [None, None, freeze]                      # ... before the second purchase: they show the first only
    out = env.entry()
    assert out["status"] == "needs_attention" and "do not show the bought options" in out["reason"]
    assert [p.side for p in f.places()] == ["BUY", "BUY"] and f.held() == {WC: 65, WP: 65}
    assert env.s()["broker_diff"] == [{"symbol": WP, "app": 65, "broker": 0}]
    # the way out goes on only after the comparison has found the account equal to the records again
    env.clock.sleep(61)
    assert LP.tick() == {"worked": []} and len(f.places()) == 2
    f.frozen_pos = None
    assert LP.reconcile() == {"ok": True, "diffs": [], "checked": 1}
    assert LP.tick() == {"worked": []}, "not at once: the agreement must have lasted"
    env.clock.sleep(LP.RESUME_S)
    assert LP.tick() == {"worked": [(RID, "aborted")]} and f.held() == {} and f.violations == []


def test_positions_that_never_show_a_purchase_stop_the_entry_after_the_first_order(env):
    f = env.fake
    f.frozen_pos = {}                                               # the broker's positions never show a fill
    out = env.entry()
    assert out["status"] == "needs_attention" and "before a purchase the broker's positions" in out["reason"]
    assert [shape(p)[:2] for p in f.places()] == [("26800CE", "BUY")] and f.held() == {WC: 65}
    assert env.s()["broker_diff"] == [{"symbol": WC, "app": 65, "broker": 0}] and f.violations == []


def test_the_minute_job_resumes_a_way_out_by_itself_once_the_broker_agrees_again(env):
    f = env.fake
    f.frozen_pos = {}
    assert env.entry()["status"] == "needs_attention" and f.held() == {WC: 65}
    f.frozen_pos = None
    done = None
    for mm in range(1, 8):
        env.clock.to(at(FRI, 15, mm, 30))
        out = LP.minute()
        if env.s()["status"] == "aborted":
            done = mm
            break
        assert "reconcile" in out, "while a structure is unclear the comparison runs every minute"
    assert done == 2, "15:01:30 finds them equal, 15:02:30 goes on (45 seconds later)"
    assert f.held() == {} and f.violations == [] and "No real position is left" in env.told[-1]


def test_positions_that_come_a_few_seconds_late_do_not_stop_an_entry(env):
    env.fake.pos_lag = 3
    assert env.entry()["status"] == "open" and env.fake.violations == []
    assert env.clock.t == at(FRI, 15, 0, 17), "every order waits until the broker shows the fill before it: 4 x 3 s"
    env.fake.pos_lag = 0
    env.fake.fail["positions"] = 2
    assert LP._agrees(env.s()) is True
    env.fake.fail["positions"] = -1
    assert LP._agrees(env.s()) is None and LP._agrees(env.s(), tries=1) is None


def test_positions_that_come_more_than_four_seconds_late_end_the_entry_and_it_is_undone(env):
    f = env.fake
    f.pos_lag = 6
    out = env.entry()
    assert out["status"] == "needs_attention" and "before a purchase the broker's positions differed" in out["reason"]
    # the one option bought is sold again at once (the look before that sale came late enough to show it) ...
    assert [shape(p)[:2] for p in f.places()] == [("26800CE", "BUY"), ("26800CE", "SELL")] and f.held() == {}
    # ... but the broker still shows it for some seconds: the structure ends only when the comparison agrees
    assert env.s()["broker_diff"] == [{"symbol": WC, "app": 0, "broker": 65}]
    for mm in (1, 2):
        env.clock.to(at(FRI, 15, mm, 30))
        LP.minute()
    assert env.s()["status"] == "aborted" and f.held() == {} and f.violations == [] and len(f.places()) == 2
    assert "No real position is left" in env.told[-1]


def test_positions_that_cannot_be_read_stop_the_sales(env):
    f = env.fake
    f.fail["positions"] = -1
    out = env.entry()
    assert out["reason"].startswith("positions_unknown") and f.places() == []
    f.fail.clear()
    f.plan[(WP, "BUY")] = ["fill"]
    orig = f.positions
    calls = {"n": 0}

    def positions():
        calls["n"] += 1
        if calls["n"] > 3:                                          # readable up to the look before the second purchase
            raise NetworkException("made up")
        return orig()
    f.positions = positions
    out = env.entry()
    assert out["status"] == "needs_attention" and [p.side for p in f.places()] == ["BUY", "BUY"]
    assert "cannot be read" in env.s()["attention"] and f.held() == {WC: 65, WP: 65}


def test_a_position_the_owner_changed_by_hand_is_left_alone(env):
    f = env.fake
    f.plan[(SP, "SELL")] = ["rest"]
    f.plan[(SC, "BUY")] = ["rest"] * 3
    assert env.entry()["status"] == "needs_attention" and f.held() == {SC: -65, WC: 65, WP: 65}
    f.by_hand(SC, "BUY", 65, 12.2)                                 # the owner buys the sold option back by hand
    n = len(f.places())
    for _ in range(4):
        env.clock.sleep(1000)
        LP.tick()
    assert len(f.places()) == n and f.held() == {WC: 65, WP: 65}, "the pilot sends nothing: its records say -65"
    assert "differ" in env.s()["attention"] and f.violations == []


def test_the_days_order_limit_stops_a_way_out_and_never_the_cover_first(env):
    f = env.fake
    assert env.entry()["status"] == "open"

    def tamper(st):
        st["structures"][RID]["status"] = "needs_attention"
        st["orders_by_day"]["2026-12-04"] = 19
    edit(env, tamper)
    env.clock.sleep(60)
    assert LP.tick() == {"worked": [(RID, "needs_attention")]}
    assert [shape(p) for p in f.places()][4:] == [("26400CE", "BUY", 65, 12.85)], "one order was left for the day"
    assert "limit of 20 real orders" in env.s()["attention"] and f.held() == {SP: -65, WC: 65, WP: 65}
    env.clock.to(at(MON, 9, 15))                                    # the next day it is the owner's: nothing more is sent
    assert LP.tick() == {"worked": []} and env.s()["hands_off"] is True
    assert f.held() == {SP: -65, WC: 65, WP: 65} and f.violations == [] and len(f.places()) == 5
    assert env.state()["orders_by_day"] == {"2026-12-04": 20}


def test_the_kill_switch_stops_every_real_order_a_way_out_included(env):
    f = env.fake
    assert env.entry()["status"] == "open"
    edit(env, lambda st: st["structures"][RID].update(status="needs_attention"))
    f.kill = "KILLED"
    env.clock.sleep(60)
    assert LP.tick() == {"worked": [(RID, "needs_attention")]} and len(f.places()) == 4
    assert "kill switch" in env.s()["attention"] and f.held() == {WC: 65, WP: 65, SC: -65, SP: -65}
    f.kill = "PAUSED"                                               # a pause stops entries only
    env.clock.sleep(120)
    assert LP.tick() == {"worked": [(RID, "aborted")]} and f.held() == {} and f.violations == []


def test_switching_the_pilot_off_still_finishes_a_way_out(env, monkeypatch):
    f = env.fake
    f.plan[(SP, "SELL")] = ["rest"]
    f.plan[(SC, "BUY")] = ["rest"] * 3
    assert env.entry()["status"] == "needs_attention"
    monkeypatch.setattr(settings, "live_pilot_enabled", False)
    monkeypatch.setattr(settings, "live_pilot_strategies", "")
    env.clock.sleep(61)
    assert LP.minute()["tick"] == {"worked": [[RID, "aborted"]]} and f.held() == {} and f.violations == []


# ── whatever happens ──────────────────────────────────────────────────────────────────────────────────────────────────
HOWS = ["fill"] * 8 + ["rest", "rest", "part:20", "part:64", "reject", "refuse:InputException", "refuse:PermissionException",
                       "refuse:ConnectTimeout", "lost:ReadTimeout", "lost:ConnectionError", "lost:ProxyError",
                       "lost:OrderException", "ghost:ReadTimeout", "ghost:OrderException", "ghost_rest:NetworkException",
                       "late", "stuck"]
DAYS = [(FRI, (15, 0), (15, 35), (20, 45, 90)), (MON, (9, 10), (15, 35), (240, 900, 2400)),
        (EXP, (9, 10), (16, 0), (240, 900, 1800)), (WED, (9, 10), (9, 40), (300,))]


def play(env, seed):
    """One made-up story: an entry in which any order can end in any way, then a tick, the comparison with the broker
    and the booking at expiry at made-up times until the day after the expiry."""
    rnd, f = random.Random(seed), env.fake
    f.rnd, f.cap = rnd, 65
    for s in BOOK:
        for side in ("BUY", "SELL"):
            f.plan[(s, side)] = [rnd.choice(HOWS) for _ in range(rnd.randint(0, 4))]
    f.pos_lag = rnd.choice([0, 0, 0, 1, 3, 7])
    f.flaky = rnd.choice([0.0, 0.0, 0.05, 0.3])
    f.drift = rnd.choice([0.0, 0.0, 0.05, 0.3])
    f.hide_s = rnd.choice([0, 0, 0, 40, 2000, 10 ** 9])
    env.closes[EXP] = [rnd.choice([24_900.0, 25_600.0, 26_000.0, 26_450.0, 27_100.0])] * 30
    env.entry()
    if rnd.random() < 0.2:
        f.fail["trades"] = -1                                       # in some stories the broker's trade list cannot be read
    for d, (h0, m0), (h1, m1), steps in DAYS:
        t = at(d, h0, m0)
        while t < at(d, h1, m1):
            if t > env.clock.t:
                env.clock.to(t)
            if rnd.random() < 0.2:
                f.release()
            LP.tick(), LP.reconcile(), LP.settle_due()
            for s in (env.state()["structures"].values() if env.file.exists() else []):
                if s["status"] == "open":
                    assert f.held() == {WC: 65, WP: 65, SC: -65, SP: -65}, (seed, f.held())
                if s["status"] == "aborted":
                    assert f.held() == {} and f.open_orders() == [], (seed, f.held())
            t = env.clock.t + timedelta(seconds=rnd.choice(steps))
    return f


@pytest.mark.parametrize("seed", range(400))
def test_whatever_happens_no_sold_option_is_ever_left_without_its_cover(env, seed):
    f = play(env, seed)
    assert f.violations == [], (seed, f.violations[:3])
    by_day = {}
    for p in f.places():
        by_day[p.day] = by_day.get(p.day, 0) + 1
    assert all(n <= LP.MAX_ORDERS_DAY for n in by_day.values()), (seed, by_day)
    if env.file.exists():
        st = env.state()
        assert all(s["status"] in LP.DONE for s in st["structures"].values()), \
            (seed, [(s["status"], s.get("attention")) for s in st["structures"].values()])
        assert len(st["trades"]) <= 1 and all(r["estimate"] for r in st["trades"])
        assert not LP._scrub(json.dumps(st)).count("13.200.10.20")


def test_the_made_up_stories_reach_every_ending(env, tmp_path, monkeypatch):
    seen = {}
    for seed in range(120):
        env.file.unlink(missing_ok=True)
        env.clock.t, env.clock.m = at(FRI, 15, 0, 5), 1000.0
        env.fake = Fake(env.clock)
        monkeypatch.setattr(LP, "_broker", env.fake)
        monkeypatch.setattr(LP, "_sebi_state", lambda: "ACTIVE")
        play(env, seed)
        for s in (env.state()["structures"].values() if env.file.exists() else []):
            kind = s["result"]["kind"] if s.get("result") else s["status"]
            seen[kind] = seen.get(kind, 0) + 1
            if "tries" in s:
                seen["needed_attention"] = seen.get("needed_attention", 0) + 1
            if s.get("hands_off"):
                seen["hands_off"] = seen.get("hands_off", 0) + 1
            if (s.get("result") or {}).get("unknown"):
                seen["unknown"] = seen.get("unknown", 0) + 1
    assert seen.get("settled", 0) >= 10 and seen.get("aborted", 0) >= 10 and seen.get("needed_attention", 0) >= 10, seen
    assert seen.get("hands_off", 0) >= 5 and seen.get("unknown", 0) >= 3, seen


def test_the_checks_have_teeth(env, monkeypatch):
    """Two planted faults, each caught by the made-up broker: a way out that sells the cover first, and a way out that
    does not ask the broker what the account holds."""
    f = env.fake
    monkeypatch.setattr(LP, "WAY_OUT", (False, True))
    f.plan[(SP, "SELL")] = ["rest"]
    env.entry()
    assert any("a bare sold CE" in v for v in f.violations), "selling the cover first leaves a bare sold option"


@pytest.mark.parametrize("no_hands_off,no_look,bare", [(False, False, False), (True, False, False), (False, True, False),
                                                        (True, True, True)])
def test_two_layers_keep_an_unseen_sale_covered(env, monkeypatch, no_hands_off, no_look, bare):
    """An option was sold and the app never learned it. Either layer alone keeps the cover: the pilot's hands are off
    a structure whose records may be incomplete (and off any unfinished structure after its entry day), and it sends
    nothing while the broker's positions differ from its records. Only with BOTH taken out (the planted faults) is the
    cover sold, and the made-up broker says so."""
    f = env.fake
    f.hide_s = 10 ** 9
    f.plan[(SC, "SELL")] = ["ghost:ReadTimeout"]
    env.entry()
    if no_hands_off:
        monkeypatch.setattr(LP, "_hands_off", lambda *a, **k: None)
    if no_look:
        monkeypatch.setattr(LP, "_agrees", lambda s, tries=5: True)
    for t in (at(MON, 9, 15), at(MON, 9, 40), at(MON, 12, 0), at(EXP, 9, 15), at(EXP, 15, 20)):
        env.clock.to(t)
        LP.tick()
    assert any("a bare sold CE" in v for v in f.violations) is bare
    assert (f.held() == {SC: -65}) is bare and (f.held() == {SC: -65, WC: 65, WP: 65}) is not bare


# ── afterwards: the comparison with the broker ────────────────────────────────────────────────────────────────────────
def test_the_comparison_with_the_broker_reports_and_never_trades(env):
    f = env.fake
    assert env.entry()["status"] == "open"
    n = len(f.places())
    env.clock.to(at(FRI, 15, 7))
    assert LP.reconcile() == {"ok": True, "diffs": [], "checked": 1}
    assert env.state()["last_reconcile"] == {"t": "2026-12-04T15:07:00+05:30", "ok": True, "checked": 1, "diffs": []}
    f.by_hand(WC, "SELL", 65, 3.0)                                 # the owner sells one bought option
    env.clock.to(at(FRI, 15, 12))
    # the broker's own trade list explains the difference: the trade is put on file and counted from now on
    assert LP.reconcile() == {"ok": True, "diffs": [], "checked": 1}
    s = env.s()
    assert [(t["side"], t["qty"], t["symbol"], t["price"], t["oid"]) for t in s["outside"]] == [("SELL", 65, WC, 3.0, "H5")]
    errors = [e["msg"] for e in env.state()["events"] if e["error"]]
    assert len(errors) == 2 and errors == env.told[-2:]
    assert "not among the orders the app knows" in errors[0] and f"SELL 65 {WC} at 3.00" in errors[0]
    assert "the pilot sends nothing more for this structure: it is yours now" in errors[0]
    assert "AN OPTION SOLD IS WITHOUT ITS BOUGHT ONE (CE)" in errors[1], "the sold call has lost its cover: said at once"
    for mm in (17, 57):                                             # ... to the last comparison of the day
        env.clock.to(at(FRI, 15, mm))
        LP.reconcile()
    assert len([e for e in env.state()["events"] if e["error"]]) == 2, "each once a day"
    env.clock.to(at(MON, 9, 17))
    assert LP.reconcile()["ok"] is True
    errors = [e["msg"] for e in env.state()["events"] if e["error"]]
    assert len(errors) == 3 and "WITHOUT ITS BOUGHT ONE (CE)" in errors[2], "the bare option is said again the next day"
    assert len(f.places()) == n and env.s()["status"] == "open" and "mismatch_day" not in env.s()
    assert LP.tick() == {"worked": []} and len(f.places()) == n
    f.fail["positions"] = 1
    assert LP.reconcile() == {"ok": None, "diffs": [], "checked": 0}


def test_the_minute_job_compares_every_five_minutes_and_not_right_after_the_entry(env):
    f = env.fake
    assert env.entry()["status"] == "open"
    n = f.names().count("positions")
    for mm, looked in ((0, False), (1, False), (2, True), (3, False), (7, True), (11, False), (12, True)):
        env.clock.to(at(FRI, 15, mm, 30))
        out = LP.minute()
        assert ("reconcile" in out) is looked and out["tick"] == {"worked": []} and out["settled"] == []
    assert f.names().count("positions") == n + 3
    env.clock.to(at(FRI, 15, 32, 30))
    assert LP.minute()["reconcile"] == {"ok": True, "diffs": [], "checked": 1}, "also after the close, until 16:00"
    assert LP.reconcile(at(FRI, 16, 0)) == {"ok": True, "diffs": [], "checked": 0}
    assert LP.reconcile(at(MON, 9, 14, 59)) == {"ok": True, "diffs": [], "checked": 0}


def test_while_the_account_is_not_seen_equal_to_the_records_the_minute_job_compares_every_minute(env):
    f = env.fake
    assert env.entry()["status"] == "open"
    env.clock.to(at(MON, 11, 2, 30))
    f.frozen_pos = {}                                               # the broker's positions answer is empty for a while
    assert LP.minute()["reconcile"]["ok"] is False and env.s()["diff_seen"] and env.told[1:] == []
    for mm in (3, 4):
        env.clock.to(at(MON, 11, mm, 30))
        assert LP.minute()["reconcile"]["ok"] is False, "every minute now, not every fifth"
    assert env.s()["unequal"] and "agree_seen" not in env.s() and len(env.told) == 2
    f.frozen_pos = None
    env.clock.to(at(MON, 11, 5, 30))
    assert LP.minute()["reconcile"] == {"ok": True, "diffs": [], "checked": 1}
    env.clock.to(at(MON, 11, 6, 30))
    assert "reconcile" not in LP.minute(), "back to every fifth minute"


def test_a_structure_closed_by_hand_is_booked_from_the_brokers_own_trades(env):
    f = env.fake
    assert env.entry()["status"] == "open"
    env.clock.to(at(MON, 11, 0))
    f.book.update({SC: [30.0, 30.5], SP: [4.0, 4.2], WC: [8.0, 8.3], WP: [1.5, 1.6]})
    f.close_by_hand()
    env.clock.to(at(MON, 11, 2))
    assert LP.reconcile()["ok"] is True and env.s()["status"] == "open"
    assert env.s()["gone_seen"] == "2026-12-07T11:02:02+05:30", "three looks a second apart all showed it"
    assert "not among the orders the app knows" in env.told[-1] and len(env.s()["outside"]) == 4
    env.clock.to(at(MON, 11, 7))
    LP.reconcile()
    assert env.s()["status"] == "open", "the second look comes at least five minutes after the first"
    env.clock.to(at(MON, 11, 7, 2))
    LP.reconcile()
    s, row = env.s(), env.state()["trades"][0]
    assert s["status"] == "closed_outside" and "gone_seen" not in s and len(f.places()) == 4
    cash = round((17.75 - 30.5 - 4.2 + 8.0 + 1.5) * 65, 2)
    assert row["kind"] == "closed_outside" and row["gross"] == cash == -484.25 and "unknown" not in row
    assert row["outside_trades"] == 4 and "stop_as" not in row
    buys, sells = (3.1 + 5.15 + 30.5 + 4.2) * 65, (12.0 + 14.0 + 8.0 + 1.5) * 65
    assert abs(row["cost"] - charges(buys, sells, 8)) < 0.06 and row["net"] == round(row["gross"] - row["cost"], 2)
    assert "closed outside the app" in env.told[-1] and LP.gate("opt_wcfri", at(date(2026, 12, 11), 15, 0, 5)) is None
    assert LP.reconcile() == {"ok": True, "diffs": [], "checked": 0}


def test_a_hand_close_late_in_the_day_is_booked_from_the_trades_taken_at_the_first_look(env):
    """The broker lists a day's trades on that day only. The first comparison after a hand trade puts them on file, so
    the second look can come the next morning."""
    f = env.fake
    assert env.entry()["status"] == "open"
    env.clock.to(at(MON, 15, 25))
    f.close_by_hand()
    env.clock.to(at(MON, 15, 27))
    LP.reconcile()
    assert env.s()["status"] == "open" and len(env.s()["outside"]) == 4
    env.clock.to(at(EXP, 9, 17))                                   # Monday's trades are gone from the broker's list
    LP.reconcile()
    row = env.state()["trades"][0]
    assert env.s()["status"] == "closed_outside" and "unknown" not in row and row["gross"] == -45.5


@pytest.mark.parametrize("when", [(15, 25), (15, 29, 40), None])
def test_a_hand_close_just_before_the_close_is_still_found_the_same_evening(env, when):
    f = env.fake
    assert env.entry()["status"] == "open"
    for mm in range(20, 60):                                       # the minute job, as the scheduler runs it
        if when and at(MON, *when) <= at(MON, 15, mm, 30) and f.held():
            env.clock.to(at(MON, *when))
            f.close_by_hand()
        env.clock.to(at(MON, 15, mm, 30))
        LP.minute()
    if when:
        row = env.state()["trades"][0]
        assert env.s()["status"] == "closed_outside" and "unknown" not in row and row["gross"] == -45.5
    else:
        assert env.s()["status"] == "open" and env.state()["trades"] == [] and len(env.told) == 1


def test_a_hand_close_whose_trades_cannot_be_found_counts_as_the_worst_case_for_the_stops(env):
    f = env.fake
    assert env.entry()["status"] == "open"
    env.clock.to(at(FRI, 15, 57))
    assert LP.reconcile()["ok"] is True
    f.fail["trades"] = -1                                           # the broker's trade list cannot be read all Monday
    env.clock.to(at(MON, 15, 25))
    f.close_by_hand()
    env.clock.to(at(MON, 15, 27))
    assert LP.reconcile()["ok"] is False and env.told[1:] == [], "one look is no proof"
    env.clock.to(at(MON, 15, 28))
    assert LP.reconcile()["ok"] is False
    s = env.s()
    assert s["status"] == "open" and s["unequal"] and "agree_seen" not in s and "gone_seen" not in s
    assert len(env.told) == 2 and "differ from the app's records" in env.told[1]
    assert "look at the position in the broker's own app" in env.told[1]
    f.fail.clear()
    env.clock.to(at(EXP, 9, 17))                                   # Monday's trades are gone from the list for good
    assert LP.reconcile()["ok"] is False
    env.clock.to(at(EXP, 9, 18))
    assert LP.reconcile()["ok"] is False and env.s()["mismatch_day"] == "2026-12-08"
    assert env.s()["status"] == "open" and env.state()["trades"] == [], "no result is made up"
    env.closes[EXP] = [26_000.0] * 30
    env.clock.to(at(EXP, 15, 45))
    assert LP.settle_due() == [RID]
    row = env.state()["trades"][0]
    assert (row["kind"], row["unknown"], row["net"], row["gross"], row["cost"], row["stop_as"]) == \
        ("settled", True, 0.0, 0.0, 0.0, -25_801.75)
    assert row["own_orders_net"] > 1_000 and "worst" in row["note"] and "the real result is unknown" in env.told[-1]
    assert LP.status()["real_net_total"] == 0.0 and LP._realised(env.state(), stop=True) == -25_801.75
    assert LP.gate("opt_wcfri", at(date(2026, 12, 11), 15, 0, 5)) is None and LP.loss_room(env.state()) == 24_198.25
    edit(env, lambda st: st["trades"].append({"day": "2026-12-08", "net": -24_200.0}))
    assert LP.gate("opt_wcfri", at(date(2026, 12, 11), 15, 0, 5)) == "total_loss_stop"


def test_hand_trades_that_cancel_out_are_all_counted(env):
    f = env.fake
    assert env.entry()["status"] == "open"
    env.clock.to(at(MON, 11, 0))
    f.close_by_hand()
    f.by_hand(WC, "BUY", 65, 3.0), f.by_hand(WC, "SELL", 65, 3.0), f.by_hand(SP, "BUY", 65, 14.0)
    f.by_hand(SP, "SELL", 130, 14.0), f.by_hand(SP, "BUY", 65, 14.0)
    env.clock.to(at(MON, 11, 2))
    LP.reconcile()
    env.clock.to(at(MON, 11, 8))
    LP.reconcile()
    row = env.state()["trades"][0]
    assert env.s()["status"] == "closed_outside" and "unknown" not in row
    assert row["outside_trades"] == 9 and row["gross"] == -45.5, "the five extra trades cancel out"
    buys = (3.1 + 5.15 + 12.2 + 14.25 + 3.0 + 14.0 + 14.0) * 65
    sells = (12.0 + 14.0 + 3.0 + 5.0 + 3.0 + 2 * 14.0) * 65
    assert abs(row["cost"] - charges(buys, sells, 13)) < 0.1


@pytest.mark.parametrize("what", ["a trade missing", "half closed", "trades fail"])
def test_hand_trades_that_do_not_add_up_are_not_used(env, what):
    """The broker's positions and its trade list do not tell the same story: no result is made up from them."""
    f = env.fake
    assert env.entry()["status"] == "open"
    env.clock.to(at(FRI, 15, 57))
    assert LP.reconcile()["ok"] is True
    env.clock.to(at(MON, 11, 0))
    f.close_by_hand()
    if what == "a trade missing":
        f.by_hand(SP, "SELL", 65, 14.0), f.by_hand(SP, "BUY", 65, 14.0)
        f.trades_.pop()                                             # the last purchase is in the positions, not in the list
    if what == "half closed":
        f.trades_ = [t for t in f.trades_ if not (t["symbol"] == WP and t["oid"].startswith("H"))]
    if what == "trades fail":
        f.fail["trades"] = -1
    for mm in (2, 3, 8, 13):
        env.clock.to(at(MON, 11, mm))
        assert LP.reconcile()["ok"] is False
    s = env.s()
    assert s["status"] == "open" and env.state()["trades"] == [] and "gone_seen" not in s
    assert s["unequal"] and "agree_seen" not in s and "mismatch_day" not in s
    assert sum("differ from the app's records" in t for t in env.told) == 1 and len(f.places()) == 4
    env.closes[EXP] = [26_000.0] * 30
    env.clock.to(at(EXP, 15, 45))
    assert LP.settle_due() == [RID]
    row = env.state()["trades"][0]
    assert row["unknown"] is True and row["net"] == 0.0 and row["stop_as"] <= -25_801.75
    assert "the result is unknown (see the broker's contract notes)" in row["note"]


def test_legs_that_come_back_are_not_a_hand_close(env):
    f = env.fake
    assert env.entry()["status"] == "open"
    env.clock.to(at(FRI, 15, 57))
    assert LP.reconcile()["ok"] is True
    env.clock.to(at(MON, 11, 2))
    f.frozen_pos = {}                                               # one empty answer of the broker
    assert LP.reconcile()["ok"] is False
    s = env.s()
    assert s["diff_seen"] and "gone_seen" not in s and "unequal" not in s and s["agree_seen"], "one look is no proof"
    assert len(env.told) == 1 and not any(e["error"] for e in env.state()["events"])
    f.frozen_pos = None
    env.clock.to(at(MON, 11, 7))
    assert LP.reconcile() == {"ok": True, "diffs": [], "checked": 1}
    s = env.s()
    assert s["status"] == "open" and "gone_seen" not in s and "diff_seen" not in s and env.state()["trades"] == []
    assert "mismatch_day" not in s and len(env.told) == 1, "today's trade list was read: nothing was traded"
    assert settled_now(env)["gross"] == 1_153.75 and "unknown" not in env.state()["trades"][0]


def test_a_difference_seen_once_and_gone_by_the_next_day_leaves_the_result_unknown(env):
    """One look on Monday shows the positions short of a bought option, the next look comes on Tuesday and all is equal
    again. What happened on Monday - a wrong answer, or a sale and a purchase by hand - cannot be read any more."""
    f = env.fake
    assert env.entry()["status"] == "open"
    env.clock.to(at(FRI, 15, 57))
    assert LP.reconcile()["ok"] is True
    f.fail["trades"] = -1
    env.clock.to(at(MON, 15, 20))
    f.by_hand(WC, "SELL", 65, 3.0)
    env.clock.to(at(MON, 15, 22))
    assert LP.reconcile()["ok"] is False and env.s()["diff_seen"]
    f.by_hand(WC, "BUY", 65, 9.0)                                   # bought back 6 rupees dearer: a loss of Rs 390
    f.fail.clear()
    env.clock.to(at(EXP, 9, 17))
    assert LP.reconcile() == {"ok": True, "diffs": [], "checked": 1}
    s = env.s()
    assert s["mismatch_day"] == "2026-12-08" and "diff_seen" not in s and not s.get("outside")
    assert "equal the app's records again. Its real result stays unknown" in env.told[-1]
    row = settled_now(env)
    assert row["unknown"] is True and row["net"] == 0.0 and row["stop_as"] == -25_801.75
    assert "differed from the app's records on 2026-12-08" in row["note"]


def test_a_wrong_answer_of_the_broker_never_ends_a_healthy_structure_and_leaves_no_doubt_behind(env):
    """Two empty answers five minutes apart look like a position that is gone. Nothing was traded - the broker's own
    trade list says so - so the structure is not ended, nothing is sent, and when the positions are back the result is
    known again."""
    f = env.fake
    assert env.entry()["status"] == "open"
    env.clock.to(at(FRI, 15, 57))
    LP.reconcile()
    f.frozen_pos = {}
    for mm in (2, 7, 12):
        env.clock.to(at(MON, 11, mm))
        assert LP.reconcile()["ok"] is False and LP.tick() == {"worked": []}
    s = env.s()
    assert s["status"] == "open" and s["unequal"] == "2026-12-07T11:02:02+05:30" and "agree_seen" not in s
    assert "mismatch_day" not in s and "gone_seen" not in s and env.state()["trades"] == [] and len(f.places()) == 4
    assert len(env.told) == 2 and "differ from the app's records" in env.told[1]
    f.frozen_pos = None
    env.clock.to(at(MON, 11, 17))
    assert LP.reconcile() == {"ok": True, "diffs": [], "checked": 1}
    s = env.s()
    assert "unequal" not in s and s["agree_seen"] == "2026-12-07T11:17:00+05:30" and "mismatch_day" not in s
    assert len(env.told) == 3 and "equal the app's records again" in env.told[2]
    assert "holds no trade in its contracts that the app has not counted" in env.told[2]
    row = settled_now(env)
    assert row["gross"] == 1_153.75 and "unknown" not in row and row.get("note", "") == ""


def test_a_difference_that_trades_of_an_earlier_day_may_be_behind_stays_unknown_for_good(env):
    """The same wrong answers, but the app was not running in between: when the comparison last agreed, a session has
    ended since, and its trades can never be read again. Equal again is then no proof that nothing was traded."""
    f = env.fake
    assert env.entry()["status"] == "open"                         # last agreement: Friday 15:00
    f.frozen_pos = {}
    for mm in (2, 7):
        env.clock.to(at(MON, 11, mm))
        assert LP.reconcile()["ok"] is False
    assert env.s()["mismatch_day"] == "2026-12-07"
    f.frozen_pos = None
    env.clock.to(at(MON, 11, 12))
    assert LP.reconcile()["ok"] is True
    assert "Its real result stays unknown" in env.told[-1] and env.s()["agree_seen"]
    row = settled_now(env)
    assert row["unknown"] is True and row["stop_as"] == -25_801.75
    assert "differed from the app's records on 2026-12-07" in row["note"]


# ── afterwards: the expiry ────────────────────────────────────────────────────────────────────────────────────────────
def settled(env, S=None, closes=None, when=None):
    assert env.entry()["status"] == "open"
    if S is not None:
        env.paper.structures[GID].update(status="settled", settle_S=S)
    if closes is not None:
        env.closes[EXP] = closes
    env.clock.to(when or at(EXP, 15, 45))
    return LP.settle_due()


def settled_now(env, level=26_000.0):
    """Book the structure at its expiry and return the row."""
    env.closes[EXP] = [level] * 30
    env.clock.to(at(EXP, 15, 45))
    assert LP.settle_due() == [RID]
    return env.state()["trades"][0]


def test_a_condor_that_expires_between_its_sold_strikes_keeps_the_credit(env):
    assert settled(env, S=26_000.0) == [RID]
    row, s = env.state()["trades"][0], env.s()
    assert s["status"] == "settled" and s["result"] == row
    assert (row["kind"], row["gross"], row["S"], row["lots"], row["qty"], row["day"]) == \
        ("settled", 1_153.75, 26_000.0, 1, 65, "2026-12-08")
    buys, sells = (3.1 + 5.15) * 65, (12.0 + 14.0) * 65
    assert abs(row["cost"] - charges(buys, sells, 4)) < 0.03 and row["net"] == round(1_153.75 - row["cost"], 2)
    assert 1_050 < row["net"] < 1_060 and "note" not in row and "SETTLED at 26000.00" in env.told[-1]
    assert LP.settle_due() == [] and len(env.state()["trades"]) == 1, "booked once"
    assert LP.gate("opt_wcfri", at(date(2026, 12, 11), 15, 0, 5)) is None, "next Friday is free again"
    assert env.fake.places().__len__() == 4, "an expiry is never an order"


def test_beyond_a_bought_strike_the_loss_is_the_worst_case_plus_the_tax_on_the_exercise(env, monkeypatch):
    assert settled(env, S=27_000.0) == [RID]
    row = env.state()["trades"][0]
    assert row["gross"] == round(1_153.75 - 400 * 65, 2) == -24_846.25 == -env.s()["worst_real"]
    stt = costs.exercise_stt(200 * 65)
    assert stt == 19.5 and abs(row["cost"] - charges((3.1 + 5.15) * 65, 26.0 * 65, 4) - stt) < 0.03
    assert -24_970 < row["net"] < -24_960 and LP.status()["real_net_total"] == row["net"]
    assert LP.loss_room(env.state()) == round(50_000.0 + row["net"], 2), "what is left of the total loss limit"
    # the day's stop of Rs 25,000 is not reached by one lot's worst loss; a stop below that loss is
    assert LP.gate("opt_wcfri", at(EXP, 15, 0, 5)) is None and LP.gate("opt_wcfri", at(date(2026, 12, 11), 15, 0, 5)) is None
    monkeypatch.setattr(settings, "live_pilot_day_loss_stop", 24_960.0)
    assert LP.gate("opt_wcfri", at(EXP, 15, 0, 5)) == "day_loss_stop"
    assert LP.gate("opt_wcfri", at(date(2026, 12, 11), 15, 0, 5)) is None, "the day's stop is about that day"


def test_the_total_loss_limit_is_a_budget_that_no_entry_can_overdraw(env, monkeypatch):
    """The worst loss of any part of the made-up condor at its limit prices is Rs 25,801.75."""
    for trades, ok in (([{"day": "2026-11-27", "net": -24_198.25}], True),         # Rs 25,801.75 is left: it fits exactly
                       ([{"day": "2026-11-27", "net": -24_199.0}], False),
                       ([{"day": "2026-11-27", "net": 0.0, "unknown": True, "stop_as": -24_199.0}], False),
                       ([{"day": "2026-11-27", "net": -24_964.0}], False),         # one full loss of one lot
                       ([{"day": "2026-11-27", "net": -24_964.0}, {"day": "2026-11-20", "net": 800.0}], True)):
        env.fake = Fake(env.clock)
        monkeypatch.setattr(LP, "_broker", env.fake)
        put(env, trades=trades)
        assert LP.gate("opt_wcfri") is None, "the stop itself is not reached"
        out = env.entry()
        if ok:
            assert out["status"] == "open", (trades, out)
        else:
            assert out["status"] == "skipped" and out["reason"].startswith("loss_budget"), (trades, out)
            assert env.fake.places() == [] and env.state()["attempts"] == {} and env.state()["structures"] == {}
    # a structure of another strategy that has not ended counts with its worst loss
    env.fake = Fake(env.clock)
    monkeypatch.setattr(LP, "_broker", env.fake)
    other = dict(structure("open", agent="other"), worst_real=24_199.0)
    put(env, structures={"x": other})
    assert LP.loss_room(env.state()) == 25_801.0 and LP.status()["loss_room"] == 25_801.0
    out = env.entry()
    assert out["reason"].startswith("loss_budget") and "25,801 is left of the total loss limit Rs 50,000" in out["reason"]
    # one that has not ended and is not complete counts with the worst of any part of it
    put(env, structures={"x": dict(other, status="needs_attention", worst_partial=26_000.0, agent="opt_x")})
    assert LP.loss_room(env.state()) == 24_000.0
    put(env, structures={"x": dict(other, status="settled")}, trades=[{"day": "2026-11-27", "net": 1_000.0}])
    assert LP.loss_room(env.state()) == 51_000.0
    # a full loss of one lot ends the pilot under the default limit, whatever the per-trade limit says
    monkeypatch.setattr(settings, "live_pilot_max_loss", 1e9)
    put(env, trades=[{"day": "2026-11-27", "net": -24_964.0}])
    assert env.entry()["reason"].startswith("loss_budget") and env.fake.places() == []


def test_the_sales_are_decided_again_on_fresh_prices_after_the_purchases(env, monkeypatch):
    f = env.fake
    # the sold call fell while the cover was bought: the loss limit of this structure no longer holds -> out again
    monkeypatch.setattr(settings, "live_pilot_max_loss", 25_900.0)
    f.when["quotes"] = [None, lambda: f.book.update({SC: [9.0, 9.2]})]
    out = env.entry()
    assert out["status"] == "aborted" and "after the purchases" in out["reason"]
    assert "worst loss Rs 25,971 above the limit Rs 25,900" in out["reason"], out["reason"]
    assert [shape(p) for p in f.places()] == [("26800CE", "BUY", 65, 3.20), ("25200PE", "BUY", 65, 5.35),
                                              ("26800CE", "SELL", 65, 2.85), ("25200PE", "SELL", 65, 4.75)]
    assert f.held() == {} and f.violations == []


@pytest.mark.parametrize("change,why", [
    (lambda f: f.book.update({SC: [1.0, 1.1], SP: [1.0, 1.1]}), "no credit is left after the purchases"),
    (lambda f: f.book.update({SP: [0, 14.25]}), "quote_one_sided"),
    (lambda f: f.book.update({SC: [12.0, 13.0]}), "quote_wide_spread"),
    (lambda f: f.quote_patch.update({SC: {"ts": "2026-12-04 14:50:00"}}), "quote_stale"),
    (lambda f: f.fail.update(quotes=3), "no quotes for the options to sell"),
])
def test_a_book_that_went_bad_while_the_cover_was_bought_ends_the_entry(env, change, why):
    f = env.fake
    f.when["quotes"] = [None, lambda: change(f)]
    out = env.entry()
    assert out["status"] == "aborted" and why in out["reason"], out
    assert [p.side for p in f.places()] == ["BUY", "BUY", "SELL", "SELL"] and {p.symbol for p in f.places()} == {WC, WP}
    assert f.held() == {} and f.violations == [] and env.s()["status"] == "aborted"


def test_a_sold_option_that_moved_within_the_limits_is_sold_at_its_new_price(env):
    f = env.fake
    f.when["quotes"] = [None, lambda: f.book.update({SC: [11.0, 11.2]})]
    assert env.entry()["status"] == "open"
    assert shape(f.places()[2]) == ("26400CE", "SELL", 65, 10.65) and env.s()["fills"][0] == 11.0
    assert env.s()["credit_real"] == 16.75 and env.s()["worst_real"] == round((400 - 16.75) * 65, 2)


@pytest.mark.parametrize("S,gross", [(25_500.0, 1_153.75 - 100 * 65), (25_200.0, 1_153.75 - 400 * 65),
                                     (25_000.0, 1_153.75 - 400 * 65), (26_400.0, 1_153.75), (26_650.0, 1_153.75 - 250 * 65),
                                     (25_600.0, 1_153.75)])
def test_the_value_at_expiry_of_every_leg(env, S, gross):
    assert settled(env, S=S) == [RID] and env.state()["trades"][0]["gross"] == round(gross, 2)


def test_the_expiry_level_is_the_paper_books_or_the_last_half_hour(env):
    assert settled(env, closes=[26_000.0] * 29) == [], "on the expiry day only the full half hour counts"
    env.closes[EXP] = [25_990.0] * 15 + [26_010.0] * 15
    assert LP.settle_due() == [RID] and env.state()["trades"][0]["S"] == 26_000.0


def test_an_expiry_is_booked_after_1545_or_the_next_day_on_what_there_is(env):
    assert settled(env, closes=[26_000.0] * 30, when=at(EXP, 15, 44, 59)) == []
    assert settled.__name__ and env.s()["status"] == "open"
    env.closes[EXP] = []
    env.clock.to(at(EXP, 15, 50))
    assert LP.settle_due() == [], "no level, no booking"
    env.closes[EXP] = [26_100.0] * 12
    env.clock.to(at(WED, 9, 0, 30))
    assert LP.minute()["settled"] == [RID] and env.state()["trades"][0]["S"] == 26_100.0


def test_a_structure_that_was_never_finished_is_booked_at_its_expiry_from_the_apps_records(env):
    f = env.fake
    f.plan[(SP, "SELL")] = ["rest"]
    f.plan[(SC, "BUY")] = ["rest"] * 30
    assert env.entry()["status"] == "needs_attention"
    env.closes[EXP] = [26_700.0] * 30                              # the sold call 300 in the money, its cover not
    f.kill = "KILLED"
    for t in (at(MON, 10, 0), at(EXP, 10, 0), at(EXP, 15, 45)):
        env.clock.to(t)
        LP.tick(), LP.reconcile()
    assert LP.settle_due() == [RID]
    row, s = env.state()["trades"][0], env.s()
    assert s["status"] == "settled" and "attention" not in s and "retry_at" not in s
    assert row["gross"] == round((12.0 - 3.1 - 5.15 - 300) * 65, 2) and "was not a finished structure" in row["note"]
    assert any(e["error"] and "SETTLED" in e["msg"] for e in env.state()["events"])
    env.clock.to(at(WED, 9, 30))
    assert LP.tick() == {"worked": []} and len(f.places()) == 4 + 3, "four entry orders, three tries to buy back"


def stuck_on_the_expiry_day(env):
    """Made up for the booking tests: a structure whose entry day IS its expiry day (the pilot sends orders on the
    entry day only), with an order that stays open."""
    f = env.fake
    assert env.entry()["status"] == "open"
    edit(env, lambda st: st["structures"][RID].update(status="needs_attention", day=EXP.isoformat()))
    f.plan[(SC, "BUY")] = ["stuck"]                                # it stays open: no cancel goes through
    env.closes[EXP] = [26_000.0] * 30
    env.clock.to(at(EXP, 15, 20))
    LP.tick()
    assert LP._pending(env.s()) and env.s()["status"] == "needs_attention" and len(f.places()) == 5
    env.clock.to(at(EXP, 15, 29))
    assert LP.settle_due() == [] and LP.tick() == {"worked": []} and len(f.places()) == 5
    return f


def stuck_on_the_entry_day(env):
    """A real one: the entry is given up, the call sold must be bought back, and that order stays open (no cancel goes
    through) until the exchange cancels it at the close."""
    f = env.fake
    f.plan[(SP, "SELL")] = ["rest"]
    f.plan[(SC, "BUY")] = ["stuck"]
    assert env.entry()["status"] == "needs_attention" and f.held() == {SC: -65, WC: 65, WP: 65}
    assert LP._pending(env.s()) and LP._in_flight(env.s()) and len(f.open_orders()) == 1
    return f


def test_the_days_last_word_on_an_order_is_read_after_the_close(env):
    f = stuck_on_the_expiry_day(env)
    env.clock.to(at(EXP, 15, 46, 30))                              # the exchange has cancelled what was open
    out = LP.minute()
    assert out["tick"] == {"worked": []} and out["settled"] == [RID]
    s, row = env.s(), env.state()["trades"][0]
    assert s["legs"][0]["orders"][-1]["status"] == "CANCELLED" and "unseen" not in s and s["status"] == "settled"
    assert row["gross"] == 1_153.75 and "unknown" not in row and "was not a finished structure" in row["note"]
    assert f.held() == {WC: 65, WP: 65, SC: -65, SP: -65} and f.violations == []


def test_an_order_still_open_at_1529_is_read_after_the_close_and_the_structure_handed_over(env):
    f = stuck_on_the_entry_day(env)
    n = len(f.places())
    for mm in range(1, 30):
        env.clock.to(at(FRI, 15, mm, 30))
        out = LP.minute()
        assert "reconcile" not in out or out["reconcile"]["checked"] == 0, "not compared while its order is open"
    assert len(f.places()) == n and "hands_off" not in env.s(), "nothing is sent while an order's fate is open"
    env.clock.to(at(FRI, 15, 30, 30))
    LP.minute()
    s = env.s()
    assert [o["status"] for leg in s["legs"] for o in leg["orders"]][-1:] and not LP._pending(s)
    assert s["hands_off"] is True and "unseen" not in s and "its entry day is over" in s["attention"]
    assert "NEEDS YOU" in env.told[-1] and s["agree_seen"], "and the comparison of the same minute found them equal"
    row = settled_now(env)
    assert row["gross"] == round((12.0 - 3.1 - 5.15) * 65, 2) and "unknown" not in row
    assert "was not a finished structure at its expiry" in row["note"] and len(f.places()) == n and f.violations == []


def test_an_order_whose_end_the_app_never_saw_makes_the_result_unknown(env):
    f = stuck_on_the_expiry_day(env)
    env.clock.to(at(WED, 9, 0, 30))                                # the app was down from 15:29 to the next morning
    out = LP.minute()
    assert out["settled"] == [RID] and env.s()["legs"][0]["orders"][-1]["status"] == "LAPSED"
    s, row = env.s(), env.state()["trades"][0]
    assert s["hands_off"] is True and s["status"] == "settled" and "attention" not in s
    assert (row["unknown"], row["net"], row["stop_as"], row["S"]) == (True, 0.0, -25_801.75, 26_000.0)
    assert "the real result is unknown" in env.told[-1] and "never saw how one of its orders ended" in row["note"]
    assert LP.loss_room(env.state()) == 24_198.25 and len(f.places()) == 5


@pytest.mark.parametrize("back", ["monday", "after the expiry"])
def test_an_order_the_app_never_saw_end_on_the_entry_day(env, back):
    """The app is down from 15:10 on the entry day with an order still open. Back on Monday the comparison finds the
    account equal to the records, so the result is known; back only after the expiry, nothing was ever compared."""
    f = stuck_on_the_entry_day(env)
    n = len(f.places())
    if back == "monday":
        for mm in (0, 15, 16):
            env.clock.to(at(MON, 9, mm, 30))
            LP.minute()
        s = env.s()
        assert s["hands_off"] is True and s["unseen"] == [f"BUY 65 {SC} of 2026-12-04"] and s["agree_seen"]
        assert "never saw how" in env.told[-1] and "NEEDS YOU" in env.told[-1]
        row = settled_now(env)
        assert "unknown" not in row and row["gross"] == round((12.0 - 3.1 - 5.15) * 65, 2)
    else:
        env.closes[EXP] = [26_000.0] * 30
        env.clock.to(at(WED, 9, 0, 30))
        assert LP.minute()["settled"] == [RID]
        row = env.state()["trades"][0]
        assert row["unknown"] is True and row["stop_as"] == -25_801.75
        assert "never saw how one of its orders ended" in row["note"]
    assert len(f.places()) == n and f.violations == []


def test_nothing_held_and_nothing_at_the_broker_ends_a_structure_the_pilot_took_its_hands_off(env):
    f = env.fake
    f.plan[(WC, "BUY")] = ["lost:ReadTimeout"]                     # the very first order: no answer, and it never existed
    assert env.entry()["status"] == "needs_attention" and len(f.places()) == 1
    env.clock.to(at(MON, 9, 15))
    LP.tick()
    assert env.s()["hands_off"] is True and LP.reconcile() == {"ok": True, "diffs": [], "checked": 1}
    assert env.s()["status"] == "needs_attention", "one look is not enough"
    env.clock.to(at(MON, 9, 20))
    LP.reconcile()
    s = env.s()
    assert s["status"] == "aborted" and "attention" not in s and env.state()["trades"] == [] and "has ended" in env.told[-1]
    assert len(f.places()) == 1 and LP.gate("opt_wcfri", at(date(2026, 12, 11), 15, 0, 5)) is None
    assert LP.loss_room(env.state()) == 50_000.0


def test_an_unseen_purchase_is_reported_and_booked_as_unknown(env):
    f = env.fake
    f.hide_s = 10 ** 9
    f.plan[(WC, "BUY")] = ["ghost:ReadTimeout"]                    # no answer, never in the order list - but it traded
    assert env.entry()["status"] == "needs_attention" and f.held() == {WC: 65}
    env.closes[EXP] = [26_000.0] * 30
    for t in (at(MON, 9, 15), at(MON, 9, 17), at(MON, 9, 22), at(EXP, 9, 17), at(EXP, 15, 27)):
        env.clock.to(t)
        LP.tick(), LP.reconcile()
    s = env.s()
    assert s["hands_off"] is True and s["status"] == "needs_attention" and len(f.places()) == 1
    assert env.state()["last_reconcile"]["diffs"] == [{"symbol": WC, "app": 0, "broker": 65}]
    assert len([e for e in env.state()["events"] if e["error"] and "differ" in e["msg"]]) == 2
    env.clock.to(at(EXP, 15, 45))
    assert LP.settle_due() == [RID]
    row = env.state()["trades"][0]
    assert row["unknown"] is True and row["net"] == 0.0 and row["stop_as"] == -25_801.75 and f.violations == []


# ── the pieces ────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_limit_prices_sit_on_the_tick_a_little_past_the_best_price():
    q = {"bid": 12.0, "ask": 12.2, "ltp": 12.1}
    assert LP.limit_price("BUY", q, 0.03) == 12.6 and LP.limit_price("SELL", q, 0.03) == 11.6
    assert LP.limit_price("BUY", {"bid": 1.0, "ask": 1.05}, 0.03) == 1.15, "at least two ticks"
    assert LP.limit_price("SELL", {"bid": 1.0, "ask": 1.05}, 0.03) == 0.9
    assert LP.limit_price("SELL", {"bid": 0.1, "ask": 0.15}, 0.30) == 0.05, "never under one tick"
    assert LP.limit_price("SELL", {"bid": 0.05, "ask": 0.1}, 0.05) == 0.05
    assert LP.limit_price("BUY", {"bid": 5.0, "ask": 0, "ltp": 5.1}, 0.05) == 5.4, "the last price for a missing side"
    assert LP.limit_price("SELL", {"bid": 0, "ask": 5.2, "ltp": 5.1}, 0.05) == 4.8
    assert LP.limit_price("BUY", {}, 0.05) is None and LP.limit_price("SELL", None, 0.05) is None
    assert LP.limit_price("BUY", {"bid": 0, "ask": 0, "ltp": 0}, 0.05) is None
    for bad in (float("nan"), float("inf"), -1.0):                      # no number is no price
        assert LP.limit_price("BUY", {"ask": bad}, 0.05) is None and LP.limit_price("SELL", {"bid": bad}, 0.05) is None
    rnd = random.Random(1)
    for _ in range(3_000):
        bid = round(rnd.uniform(0.05, 900), 2)
        q, band = {"bid": bid, "ask": round(bid + rnd.uniform(0, 3), 2)}, rnd.choice([0.005, 0.03, 0.05, 0.15, 0.30])
        b, s = LP.limit_price("BUY", q, band), LP.limit_price("SELL", q, band)
        for px in (b, s):
            assert abs(px / 0.05 - round(px / 0.05)) < 1e-6 and px >= 0.05, px
        assert b >= q["ask"] + 0.1 - 1e-9 and (s <= q["bid"] - 0.1 + 1e-9 or s == 0.05)
        assert b <= q["ask"] * (1 + band) + 0.1 + 0.05 and s >= min(q["bid"] * (1 - band), q["bid"] - 0.1) - 0.05


def test_what_counts_as_a_normal_book():
    now = at(FRI, 15, 0, 5)
    ok = {"bid": 12.0, "ask": 12.2, "ts": "2026-12-04 15:00:03"}
    assert LP.quote_ok(ok, now) is None
    # a spread of up to Rs 0.50, or 5 % of the price when that is more (the live recorder measured one to two ticks)
    assert (LP.MAX_SPREAD_ABS, LP.MAX_SPREAD_PCT) == (0.5, 0.05)
    assert LP.quote_ok({**ok, "ask": 12.6}, now) is None and LP.quote_ok({**ok, "ask": 12.65}, now) == "wide_spread"
    assert LP.quote_ok({"bid": 3.0, "ask": 3.5, "ts": ok["ts"]}, now) is None
    assert LP.quote_ok({"bid": 3.0, "ask": 3.55, "ts": ok["ts"]}, now) == "wide_spread"
    assert LP.quote_ok({"bid": 100.0, "ask": 105.0, "ts": ok["ts"]}, now) is None
    assert LP.quote_ok({"bid": 100.0, "ask": 105.5, "ts": ok["ts"]}, now) == "wide_spread"
    assert LP.quote_ok({**ok, "ts": "2026-12-04 14:58:05"}, now) is None
    assert LP.quote_ok({**ok, "ts": "2026-12-04 14:58:04"}, now) == "stale"
    assert LP.quote_ok({**ok, "ts": "2026-12-04 15:02:06"}, now) == "stale", "a time from the future is no time"
    assert LP.quote_ok({**ok, "ts": "2026-12-04T15:00:03+05:30"}, now) is None
    assert LP.quote_ok(None, now) == "one_sided" and LP.quote_ok({}, now) == "one_sided"
    for bad in (float("nan"), float("inf"), -1.0, 0.0):
        assert LP.quote_ok({**ok, "bid": bad}, now) == "one_sided" and LP.quote_ok({**ok, "ask": bad}, now) == "one_sided"
    assert LP.quote_ok({**ok, "bid": 12.2}, now) is None and LP.quote_ok({**ok, "bid": 12.25}, now) == "crossed"


def test_the_worst_loss_is_the_real_one(env):
    from agents.validated_strangle import max_structure_loss
    legs = LP.paper_legs("opt_wcfri", GID, FRI)[0]
    assert LP.worst_loss(legs, [12.0, 14.0, 3.1, 5.15], 65) == 24_846.25
    assert LP.worst_loss(legs, [12.0, 14.0, 3.1, 5.15], 65) == max_structure_loss(
        [("CE", 26_400, -1, 12.0), ("PE", 25_600, -1, 14.0), ("CE", 26_800, 1, 3.1), ("PE", 25_200, 1, 5.15)], 65)
    rnd, agree = random.Random(7), 0
    for _ in range(500):
        kc, kp = rnd.randrange(26_000, 27_000, 50), rnd.randrange(25_000, 26_000, 50)
        wc, wp = kc + rnd.randrange(50, 800, 50), kp - rnd.randrange(50, 800, 50)
        px = [round(rnd.uniform(0.05, 80), 2) for _ in range(4)]
        mine = [dict(leg, strike=float(k)) for leg, k in zip(legs, (kc, kp, wc, wp))]
        theirs = max_structure_loss([("CE", kc, -1, px[0]), ("PE", kp, -1, px[1]), ("CE", wc, 1, px[2]), ("PE", wp, 1, px[3])], 65)
        if px[0] + px[1] - px[2] - px[3] > 0:       # the paper function is made for a credit; the pilot opens nothing else
            assert abs(LP.worst_loss(mine, px, 65) - theirs) < 0.02
            agree += 1
        # and by brute force: every level from 20,000 to 32,000
        pay = lambda S: sum((1 if leg["side"] == "BUY" else -1) * (                    # noqa: E731
            (max(0.0, S - leg["strike"]) if leg["opt"] == "CE" else max(0.0, leg["strike"] - S)) - p)
            for leg, p in zip(mine, px))
        assert abs(LP.worst_loss(mine, px, 65) - max(0.0, -min(pay(S) for S in range(20_000, 32_001, 25))) * 65) < 0.02
    assert agree > 150
    bare = [dict(legs[0]), dict(legs[1])]
    assert LP.worst_loss(bare, [12.0, 14.0], 65) == float("inf"), "a bare sold call has no limit"
    assert LP.worst_loss([dict(legs[1])], [14.0], 65) == round((25_600 - 14.0) * 65, 2), "a bare sold put: down to zero"
    assert LP.worst_loss([dict(legs[2])], [3.1], 65) == 201.5


def test_the_worst_loss_of_any_part_the_pilot_can_be_left_with(env):
    legs = LP.paper_legs("opt_wcfri", GID, FRI)[0]
    px = [11.6, 13.55, 3.2, 5.35]                                  # the entry's limit prices
    assert LP.worst_loss(legs, px, 65) == 24_921.0 and LP.worst_partial(legs, px, 65) == 25_801.75
    assert LP.worst_partial(legs[2:], px[2:], 65) == round((3.2 + 5.35) * 65, 2), "the cover alone: what it cost"
    assert LP.worst_partial(legs[:2], px[:2], 65) == 0.0, "sold options alone are never held: no such part"
    rnd = random.Random(11)
    for _ in range(300):
        kc, kp = rnd.randrange(26_000, 27_000, 50), rnd.randrange(25_000, 26_000, 50)
        mine = [dict(leg, strike=float(k)) for leg, k in zip(legs, (kc, kp, kc + rnd.randrange(50, 800, 50),
                                                                    kp - rnd.randrange(50, 800, 50)))]
        px = [round(rnd.uniform(0.05, 80), 2) for _ in range(4)]
        part = LP.worst_partial(mine, px, 65)
        assert part >= LP.worst_loss(mine, px, 65)
        # any quantities the pilot can hold: each option sold no larger than its bought one
        for _ in range(40):
            wc, wp = rnd.randint(0, 65), rnd.randint(0, 65)
            q = [rnd.randint(0, wc), rnd.randint(0, wp), wc, wp]
            pay = lambda S: sum(n * (1 if leg["side"] == "BUY" else -1) * (                    # noqa: E731
                (max(0.0, S - leg["strike"]) if leg["opt"] == "CE" else max(0.0, leg["strike"] - S)) - p)
                for leg, p, n in zip(mine, px, q))
            loss = max(0.0, -min(pay(S) for S in [0.0, 1e7] + [leg["strike"] for leg in mine]))
            assert loss <= part + 0.01, (q, loss, part)


def test_an_answer_without_a_row_teaches_nothing_and_a_filled_quantity_never_shrinks(env):
    f = env.fake
    o = {"tag": "RPE0aaaaaaaaaaaa", "oid": "X1", "side": "BUY", "qty": 65, "limit": 3.2, "purpose": "entry",
         "status": "OPEN", "filled": 20, "avg": 3.1, "msg": ""}
    f.order = lambda oid: {"status": "", "filled": 0, "avg": 0.0, "msg": ""}           # the broker has no row for it
    LP._read(o)
    assert (o["status"], o["filled"], o["avg"]) == ("OPEN", 20, 3.1)
    f.order = lambda oid: {"status": "OPEN", "filled": 0, "avg": 0.0, "msg": ""}       # an older answer, come late
    LP._read(o)
    assert (o["status"], o["filled"], o["avg"]) == ("OPEN", 20, 3.1)
    f.order = lambda oid: {"status": "CANCELLED", "filled": 40, "avg": 3.15, "msg": "cancelled by the user"}
    LP._read(o)
    assert (o["status"], o["filled"], o["avg"], o["msg"]) == ("CANCELLED", 40, 3.15, "cancelled by the user")
    f.order = lambda oid: 1 / 0                                                          # an ended order is not asked for
    LP._read(o)
    assert (o["status"], o["filled"]) == ("CANCELLED", 40)


def test_the_estimated_charges_are_the_cost_models():
    rnd = random.Random(3)
    for _ in range(300):
        b, s = round(rnd.uniform(50, 5_000), 2), round(rnd.uniform(50, 5_000), 2)
        assert abs(LP.order_cost("BUY", b) + LP.order_cost("SELL", s) - costs.round_trip_cost(b, s, "option")) < 0.03
        assert abs(LP.order_cost("BUY", b) + LP.order_cost("SELL", s) - charges(b, s, 2)) < 0.03
    assert LP.order_cost("BUY", 0) == 0.0 and LP.order_cost("SELL", -5) == 0.0 and 23.6 < LP.order_cost("BUY", 201.5) < 23.8


def test_tags_are_short_plain_and_never_the_same():
    tags = {LP._tag(p, i) for p in ("entry", "unwind", "test") for i in range(10) for _ in range(200)}
    assert len(tags) == 6_000 and all(re.fullmatch(r"RP[EUT]\d[0-9a-f]{12}", t) for t in tags)


def test_which_failures_mean_that_no_order_exists():
    import requests
    from kiteconnect import exceptions as KX
    yes = [KX.InputException("x"), KX.TokenException("x"), KX.PermissionException("x"),
           requests.exceptions.ConnectTimeout("x"), LP.NotSent("x")]
    no = [KX.OrderException("x"), KX.NetworkException("x"), KX.GeneralException("x"), KX.DataException("x"),
          requests.exceptions.ReadTimeout("x"), requests.exceptions.ConnectionError("x"),
          requests.exceptions.ProxyError("x"), requests.exceptions.SSLError("x"), TimeoutError("x"), OSError("x"),
          ValueError("x"), KeyError("x"), RuntimeError("x")]
    assert all(LP._definite(e) for e in yes) and not any(LP._definite(e) for e in no)


def test_the_paper_legs_as_the_real_agent_keeps_them(env):
    legs, lot, expiry = LP.paper_legs("opt_wcfri", GID, FRI)
    assert (lot, expiry) == (65, "2026-12-08")
    assert [(x["i"], x["symbol"], x["side"], x["opt"], x["strike"], x["exchange"], x["product"]) for x in legs] == [
        (0, SC, "SELL", "CE", 26_400.0, "NFO", "NRML"), (1, SP, "SELL", "PE", 25_600.0, "NFO", "NRML"),
        (2, WC, "BUY", "CE", 26_800.0, "NFO", "NRML"), (3, WP, "BUY", "PE", 25_200.0, "NFO", "NRML")]
    env.paper.legs.reverse()                                        # whatever order the agent lists them in
    assert [x["symbol"] for x in LP.paper_legs("opt_wcfri", GID, FRI)[0]] == [SC, SP, WC, WP]
    with pytest.raises(LP.PilotError, match="expires_today"):
        LP.paper_legs("opt_wcfri", GID, EXP)


# ── nothing of the relay or the fixed address in any message ──────────────────────────────────────────────────────────
def test_the_relays_password_and_address_never_reach_a_log_the_state_or_the_status(env, monkeypatch):
    secret, host = "S3cretPw99", "13.200.10.20"
    monkeypatch.setattr(settings, "live_pilot_proxy", f"http://relay:{secret}@{host}:8888")
    f = env.fake
    f.fail_text = f"Cannot connect to proxy http://relay:{secret}@{host}:8888 ({host})"
    f.plan[(WP, "BUY")] = ["lost:ProxyError"]
    out = env.entry()
    assert out["status"] == "needs_attention"
    f.fail["cancel"] = f.fail["order"] = f.fail["positions"] = f.fail["quotes"] = 3
    for t in (at(FRI, 15, 5), at(MON, 9, 15), at(MON, 9, 40)):
        env.clock.to(t)
        LP.minute()
    f.fail["trades"] = -1
    everything = json.dumps([out, LP.status(), env.told, env.logs, env.file.read_text(), LP.minute()])
    assert secret not in everything and host not in everything and "***" in everything
    st = LP.status()
    assert st["orders_leave"] == "through the relay" and st["fixed_address_set"] is True
    assert LP._scrub(f"x {host} y") == "x *** y" and LP._clean({"a": [f"{secret}"], "b": 3}) == {"a": ["***"], "b": 3}
    monkeypatch.setattr(settings, "live_pilot_proxy", "")
    monkeypatch.setattr(settings, "kite_static_ip", "")
    assert LP._scrub("nothing to hide") == "nothing to hide"


# ── the connection test with one share ────────────────────────────────────────────────────────────────────────────────
@pytest.fixture
def thursday(env, monkeypatch):
    monkeypatch.setattr(settings, "live_pilot_strategies", "")
    monkeypatch.setattr(settings, "live_pilot_test", "2026-12-03:cancel, 2026-12-03:fill")
    env.clock.t = at(THU, 9, 40, 30)
    env.fake.today = THU
    return env


def test_the_cancel_test_places_one_order_that_cannot_fill_and_cancels_it(thursday):
    env, f = thursday, thursday.fake
    assert LP.test_due() == "2026-12-03:cancel"
    out = LP.minute()["test"]
    assert out["ran"] and out["ok"] and out["kind"] == "cancel" and out["symbol"] == "ITC"
    assert out["steps"] == {"margin figures read": True, "order placed and cancelled": True,
                            "order found again by its tag": True}
    p = f.places()
    assert [(x.symbol, x.side, x.qty, x.price, x.product, x.exchange) for x in p] == [("ITC", "BUY", 1, 408.5, "CNC", "NSE")]
    assert re.fullmatch(r"RPT0[0-9a-f]{12}", p[0].tag) and f.names().count("cancel") == 1 and f.held() == {}
    assert f.names()[:5] == ["quotes", "positions", "basket_margin", "available", "place"]
    assert "PASSED" in env.told[-1] and "CANCELLED" in env.told[-1]
    st = env.state()
    assert st["tests"]["2026-12-03:cancel"]["ok"] is True and st["orders_by_day"] == {"2026-12-03": 1}
    assert st["structures"] == {} and st["trades"] == []


def test_the_fill_test_buys_one_share_sees_it_at_the_broker_and_sells_it_again(thursday):
    env, f = thursday, thursday.fake
    assert LP.minute()["test"]["ok"]
    env.clock.to(at(THU, 9, 41, 30))
    assert LP.test_due() == "2026-12-03:fill"
    out = LP.minute()["test"]
    assert out["ok"] and out["steps"] == {
        "share bought": True, "order found again by its tag": True, "the broker's positions show the share": True,
        "share sold again": True, "the broker's positions show nothing again": True}
    assert [(x.symbol, x.side, x.qty, x.price, x.product) for x in f.places()][1:] == [
        ("ITC", "BUY", 1, 432.25, "MIS"), ("ITC", "SELL", 1, 427.85, "MIS")]
    assert out["result_rs"] == -0.05 and out["positions_after_s"] == 0.0 and f.held() == {}
    assert "bought at 430.05, sold at 430.00" in env.told[-1] and "PASSED" in env.told[-1]
    env.clock.to(at(THU, 9, 43, 30))
    assert LP.test_due() is None and LP.minute() == {"tick": {"worked": []}, "watch": {"said": []}, "settled": []}
    assert len(f.places()) == 3, "each test runs once"


@pytest.mark.parametrize("how,word", [("refuse:PermissionException", "REJECTED"), ("lost:OrderException", "UNKNOWN"),
                                      ("reject", "REJECTED"), ("fill", "CANCELLED")])
def test_a_cancel_test_that_fails_says_why_and_stops_the_next_test(thursday, how, word):
    env, f = thursday, thursday.fake
    f.plan[("ITC", "BUY")] = [how]
    if how == "fill":
        f.fail["basket_margin"] = 1                                 # the order part works, the margin figure does not
    out = LP.minute()["test"]
    assert out["ran"] and not out["ok"] and word in out["summary"] and "FAILED" in env.told[-1]
    assert any(e["error"] and "FAILED" in e["msg"] for e in env.state()["events"])
    if how == "refuse:PermissionException":
        assert "PermissionException" in out["summary"] and out["steps"]["order placed and cancelled"] is False
    if how == "fill":
        assert out["steps"] == {"margin figures read": False, "order placed and cancelled": True,
                                "order found again by its tag": True}
    for t in (at(THU, 9, 41, 30), at(THU, 14, 0)):
        env.clock.to(t)
        assert LP.test_due() is None and "test" not in LP.minute()
    assert len(f.places()) == 1 and f.held() == {}


def test_a_test_order_that_fills_against_all_odds_is_sold_again(thursday):
    env, f = thursday, thursday.fake
    f.plan[("ITC", "BUY")] = ["late"]
    out = LP.minute()["test"]
    assert not out["ok"] and [(x.side, x.product) for x in f.places()] == [("BUY", "CNC"), ("SELL", "CNC")]
    assert f.held() == {}


def test_a_share_bought_in_the_fill_test_that_cannot_be_sold_is_said(thursday, monkeypatch):
    env, f = thursday, thursday.fake
    monkeypatch.setattr(settings, "live_pilot_test", "2026-12-03:fill")
    f.plan[("ITC", "SELL")] = ["rest", "rest", "rest"]
    out = LP.minute()["test"]
    assert not out["ok"] and out["steps"]["share sold again"] is False and f.held() == {"ITC": 1}
    assert "look at it in the broker's own app" in out["summary"] and len(f.places()) == 4
    assert [x.price for x in f.places()][1:] == [427.85, 421.4, 408.5], "three tries, each limit further out"


def test_the_test_share_is_the_first_with_a_normal_book_under_a_thousand_rupees(thursday, monkeypatch):
    env, f = thursday, thursday.fake
    monkeypatch.setattr(settings, "live_pilot_test", "2026-12-03:fill")
    f.book["ITC"] = [1_200.0, 1_200.5]
    f.quote_patch["NTPC"] = {"bid": 0}
    f.pos[("NSE", "POWERGRID", "MIS")] = 10                        # the owner trades this one today
    f.seen.append((float("-inf"), dict(f.pos)))
    out = LP.minute()["test"]
    assert out["ok"] and out["symbol"] == "SBIN" and f.held() == {"POWERGRID": 10}
    f2 = Fake(env.clock)
    f2.book = {}
    monkeypatch.setattr(LP, "_broker", f2)
    monkeypatch.setattr(settings, "live_pilot_test", "2026-12-03:cancel")
    out = LP.connection_test()
    assert not out["ok"] and "no test share with a normal book" in out["summary"] and f2.places() == []


def test_when_a_connection_test_may_run(thursday, monkeypatch):
    env = thursday
    due = lambda: LP.test_due()                                                    # noqa: E731
    assert due() == "2026-12-03:cancel"
    for k, v in (("live_pilot_enabled", False), ("trading_mode", "LIVE"), ("kite_static_ip", ""),
                 ("live_pilot_test", ""), ("live_pilot_test", "2026-12-04:cancel"), ("live_pilot_test", "2026-12-03:sell"),
                 ("live_pilot_test", "2026-12-03"), ("live_pilot_test", "tomorrow:cancel")):
        with monkeypatch.context() as m:
            m.setattr(settings, k, v)
            assert due() is None, (k, v)
            assert LP.connection_test() == {"ran": False}
    for t, ok in ((at(THU, 9, 39, 59), False), (at(THU, 9, 40), True), (at(THU, 14, 59, 59), True), (at(THU, 15, 0), False)):
        assert (LP.test_due(t) is not None) is ok
    assert LP.test_due(at(SAT, 10, 0)) is None
    for state in ("PAUSED", "KILLED", ""):
        env.fake.kill = state
        assert due() is None
    env.fake.kill = "ACTIVE"
    env.file.write_text("{")
    assert due() is None and env.fake.log == []
    with monkeypatch.context() as m:
        m.setattr(settings, "live_pilot_test", "2026-12-03:fill,2026-12-03:cancel,2026-12-03:fill, 2026-12-10:cancel")
        assert LP._tests_asked() == ["2026-12-03:fill", "2026-12-03:cancel", "2026-12-10:cancel"]


def test_a_test_is_on_file_before_its_order_so_it_never_runs_twice(thursday):
    env, f = thursday, thursday.fake
    f.plan[("ITC", "BUY")] = ["crash"]
    with pytest.raises(Crash):
        LP.connection_test()
    assert env.state()["tests"]["2026-12-03:cancel"]["ok"] is False
    env.clock.to(at(THU, 9, 41, 30))
    assert LP.test_due() is None and LP.connection_test() == {"ran": False} and len(f.places()) == 1


# ── the broker wrapper ────────────────────────────────────────────────────────────────────────────────────────────────
class Kite:
    def __init__(self, name="direct", **kw):
        self.name, self.kw, self.calls, self.access_token = name, kw, [], "tok-1"

    def set_access_token(self, tok):
        self.access_token = tok

    def __getattr__(self, method):
        def call(*a, **k):
            self.calls.append((method, a, k))
            return {"place_order": "9001", "order_history": [{"status": "open", "filled_quantity": 0},
                                                              {"status": "Complete", "filled_quantity": 65,
                                                               "average_price": 3.1, "status_message": None}],
                    "orders": [{"order_id": 9001, "tag": "RPE0aa"}, {"order_id": 9002, "tag": None}],
                    "positions": {"net": [{"exchange": "NFO", "tradingsymbol": "X", "product": "NRML", "quantity": -65},
                                          {"exchange": "BFO", "tradingsymbol": "X", "product": "NRML", "quantity": 20}],
                                  "day": []},
                    "margins": {"net": 123_456.7, "available": {}},
                    "basket_order_margins": {"initial": {"total": 9.0}, "final": {"total": 54_321.0}},
                    "trades": [{"order_id": 77, "trade_id": 5001, "exchange": "NFO", "tradingsymbol": "X", "product": "NRML",
                                "transaction_type": "buy", "quantity": 65, "average_price": 2.5}],
                    "quote": {"NFO:X": {"last_price": 3.0, "timestamp": datetime(2026, 12, 4, 15, 0, 3),
                                        "depth": {"buy": [{"price": 2.95}], "sell": [{"price": 3.05}]}}},
                    }.get(method)
        return call


def test_orders_leave_through_the_relay_and_everything_else_is_read_direct(monkeypatch):
    import kiteconnect
    import kite_client as KC
    direct, made = Kite(), []

    def relay(**kw):
        made.append(Kite("relay", **kw))
        return made[-1]
    monkeypatch.setattr(kiteconnect, "KiteConnect", relay)
    monkeypatch.setattr(KC.kite_client, "ensure_session", lambda: direct)
    monkeypatch.setattr(settings, "live_pilot_proxy", "")
    b = LP.Broker()
    assert b.place("X", "NFO", "BUY", 65, "NRML", 3.2, "RPE0aa") == "9001" and made == []
    order = dict(variety="regular", exchange="NFO", tradingsymbol="X", transaction_type="BUY", quantity=65, product="NRML",
                 order_type="LIMIT", price=3.2, validity="DAY", tag="RPE0aa")
    assert direct.calls == [("place_order", (), order)], "a LIMIT day order, never a market order"
    monkeypatch.setattr(settings, "live_pilot_proxy", "http://u:pw@13.200.10.20:8888")
    direct.calls.clear()
    assert b.place("X", "NFO", "BUY", 65, "NRML", 3.2, "RPE0aa") == "9001"
    b.cancel("9001")
    assert len(made) == 1 and made[0].kw == {"api_key": settings.kite_api_key, "timeout": 15, "proxies": {
        "http": "http://u:pw@13.200.10.20:8888", "https": "http://u:pw@13.200.10.20:8888"}}
    assert made[0].access_token == "tok-1"
    assert made[0].calls == [("place_order", (), order), ("cancel_order", ("regular", "9001"), {})] and direct.calls == []
    assert b.order("9001") == {"status": "COMPLETE", "filled": 65, "avg": 3.1, "msg": ""}
    assert b.orders() == [{"oid": "9001", "tag": "RPE0aa"}, {"oid": "9002", "tag": ""}]
    assert b.positions() == {("NFO", "X", "NRML"): -65, ("BFO", "X", "NRML"): 20}, "one row for each exchange"
    assert b.available() == 123_456.7 and b.basket_margin([{"a": 1}]) == 54_321.0
    assert b.trades() == [{"oid": "77", "tid": "5001", "exchange": "NFO", "symbol": "X", "product": "NRML", "side": "BUY",
                           "qty": 65, "price": 2.5}]
    q = b.quotes(["NFO:X"])["X"]
    assert (q["bid"], q["ask"], q["ltp"], q["ts"]) == (2.95, 3.05, 3.0, "2026-12-04 15:00:03")
    assert LP.quote_ok(q, at(FRI, 15, 0, 5)) is None
    assert [c[0] for c in direct.calls] == ["order_history", "orders", "positions", "margins", "basket_order_margins",
                                            "trades", "quote"] and len(made[0].calls) == 2
    assert direct.calls[4][1:] == (([{"a": 1}],), {"consider_positions": True, "mode": "compact"})
    b.place("X", "NFO", "SELL", 65, "NRML", 3.0, "RPE1bb")
    assert len(made) == 1, "one relay client for a session"
    direct.access_token = "tok-2"                                   # the next day's login
    b.place("X", "NFO", "SELL", 65, "NRML", 3.0, "RPE1cc")
    assert len(made) == 2 and made[1].access_token == "tok-2"


def test_without_a_session_nothing_leaves_and_that_is_certain(monkeypatch):
    import kite_client as KC

    def none():
        raise RuntimeError("No Kite session - connect Kite or set KITE_ACCESS_TOKEN")
    monkeypatch.setattr(KC.kite_client, "ensure_session", none)
    b = LP.Broker()
    for call in (lambda: b.place("X", "NFO", "BUY", 65, "NRML", 3.2, "t"), lambda: b.cancel("1")):
        with pytest.raises(LP.NotSent) as err:
            call()
        assert LP._definite(err.value)
    monkeypatch.setattr(KC.kite_client, "ensure_session", lambda: SimpleNamespace(access_token=""))
    monkeypatch.setattr(settings, "live_pilot_proxy", "http://u:pw@13.200.10.20:8888")
    with pytest.raises(LP.NotSent):
        b.place("X", "NFO", "BUY", 65, "NRML", 3.2, "t")


# ── the scheduler, the status page, the rest of the app ───────────────────────────────────────────────────────────────
def test_the_scheduler_has_the_minute_job_and_hands_the_paper_entry_on(env, monkeypatch):
    import platform_scheduler as P

    async def ids():
        s = P.PlatformScheduler()
        s.start()
        try:
            return {j.id: j for j in s._sched.get_jobs()}
        finally:
            await s.stop()
    jobs = asyncio.run(ids())
    f = {x.name: str(x) for x in jobs["live_pilot_minute"].trigger.fields}
    assert (f["hour"], f["minute"], f["second"]) == ("9-15", "*", "30")
    f = {x.name: str(x) for x in jobs["validated_vrp_wcfri_entry"].trigger.fields}
    assert (f["hour"], f["minute"], f["second"]) == ("15", "0", "0")
    seen = []
    monkeypatch.setattr(LP, "mirror_entry", lambda name, gid: seen.append((name, gid)) or {"status": "open"})
    s = P.PlatformScheduler()
    for out in ({"day": "2026-12-04", "opened": [], "reason": "not_cycle_day"}, None, {}, "x", {"gid": "", "opened": []},
                {"gid": GID, "opened": []}, {"opened": ["a"]}, {"day": "2026-12-04", "opened": [], "reason": "position_open"}):
        asyncio.run(s._live_pilot_entry("opt_wcfri", out))
    asyncio.run(s._live_pilot_entry("vrp_winged", {"gid": GID, "opened": ["a"]}))
    assert seen == [] and env.fake.log == []
    assert len(env.told) == 1 and "no real entry today - the paper strategy opened nothing" in env.told[0], env.told
    asyncio.run(s._live_pilot_entry("opt_wcfri", {"gid": GID, "opened": [SC, SP, WC, WP]}))
    assert seen == [("opt_wcfri", GID)]
    with monkeypatch.context() as m:
        m.setattr(settings, "live_pilot_enabled", False)
        asyncio.run(s._live_pilot_entry("opt_wcfri", {"gid": GID, "opened": ["a"]}))
    assert len(seen) == 1
    monkeypatch.setattr(LP, "mirror_entry", lambda name, gid: 1 / 0)
    asyncio.run(s._live_pilot_entry("opt_wcfri", {"gid": GID, "opened": ["a"]}))       # logged, never raised

    async def paper(name, method, *a):
        return {"gid": GID, "opened": [SC]} if (name, method) == ("opt_wcfri", "decide_and_enter") else None
    monkeypatch.setattr(LP, "mirror_entry", lambda name, gid: seen.append((name, gid)) or {"status": "open"})
    monkeypatch.setattr(s, "_validated_call", paper)
    monkeypatch.setattr(P, "_trading_today", lambda: True)
    asyncio.run(s._validated_wcfri_entry())
    assert seen[-1] == ("opt_wcfri", GID) and len(seen) == 2
    ticks = []
    monkeypatch.setattr(LP, "minute", lambda: ticks.append(1))
    asyncio.run(s._live_pilot_minute())
    monkeypatch.setattr(P, "_trading_today", lambda: False)
    asyncio.run(s._live_pilot_minute())
    asyncio.run(s._validated_wcfri_entry())
    assert ticks == [1] and len(seen) == 2


@contextmanager
def the_real_paper_agent(clock, spot=26_000.0, vix=13.0, lots=27):
    """The app's own Friday condor agent on a made-up market: its paper entry runs for real."""
    import bot_state
    import options_resolver as ORS
    import paper_book as PB
    import performance as PM
    from agents import validated_strangle as VS
    from agents.strategy_agents import ALL_AGENTS
    from ist_clock import is_trading_day
    from sebi_compliance import sebi_compliance
    from test_rebuild import isolated_book
    plan, why = VS.plan_strangle(datetime.combine(FRI, dtime(15, 0)), spot, vix, is_trading_day, lots,
                                 spec=VS.FridayCondorAgent.SPEC)
    assert plan is not None, why
    name = lambda opt, k: f"NIFTY{plan.expiry:%y%m%d}{int(k)}{opt}"                    # noqa: E731
    master = [{"name": "NIFTY", "instrument_type": opt, "segment": "NFO-OPT", "expiry": plan.expiry, "strike": float(k),
               "tradingsymbol": name(opt, k), "lot_size": 65} for k in range(23_000, 29_050, 50) for opt in ("CE", "PE")]
    model = {name(opt, k): m for opt, k, _, m in plan.legs}

    def quotes(instruments):
        out = {}
        for ins in instruments:
            s = ins.split(":", 1)[1]
            if s == "NIFTY 50":
                out[s] = {"ltp": spot, "open": spot, "prev_close": spot, "bid": 0, "ask": 0, "volume": 0}
            elif s == "INDIA VIX":
                out[s] = {"ltp": vix + 0.4, "open": vix, "prev_close": vix, "bid": 0, "ask": 0, "volume": 0}
            elif s in model:
                bid = max(0.05, round(round((model[s] - 0.1) / 0.05) * 0.05, 2))
                out[s] = {"ltp": round(model[s], 2), "bid": bid, "ask": round(bid + 0.2, 2), "open": 0, "prev_close": 0,
                          "volume": 1000}
        return out

    async def sleep(s):
        clock.sleep(s)
    keep = {k: getattr(settings, k) for k in ("paper_data_source", "validated_only", "validated_wcfri_enabled",
                                             "validated_wcfri_lots")}
    was, on = ALL_AGENTS.get("opt_wcfri"), bot_state.is_agent_enabled("opt_wcfri")
    a = VS.FridayCondorAgent()
    a.state.running = True
    with isolated_book():
        ALL_AGENTS["opt_wcfri"] = a
        settings.paper_data_source, settings.validated_only = "KITE", True
        settings.validated_wcfri_enabled, settings.validated_wcfri_lots = True, lots
        bot_state._agent_enabled["opt_wcfri"] = True
        try:
            with mock.patch.object(VS, "now_ist", clock.now), mock.patch.object(PM, "now_ist", clock.now), \
                    mock.patch.object(PB, "now_ist", clock.now), mock.patch.object(VS.VD, "quotes", side_effect=quotes), \
                    mock.patch.object(ORS, "_instruments", side_effect=lambda *x, **k: master), \
                    mock.patch.object(VS, "vix_prev_close_hist", return_value=None), \
                    mock.patch.object(VS.asyncio, "sleep", sleep), \
                    mock.patch.object(sebi_compliance, "pre_order_check", return_value=(True, "ALGO-TEST", "ok")):
                yield a, plan, {s: [q["bid"], q["ask"]] for s, q in quotes([f"NFO:{s}" for s in model]).items()}
        finally:
            ALL_AGENTS["opt_wcfri"] = was
            bot_state._agent_enabled["opt_wcfri"] = on
            for k, v in keep.items():
                setattr(settings, k, v)


def test_the_friday_job_opens_the_paper_condor_and_then_the_real_one_with_its_own_size(env, monkeypatch):
    import platform_scheduler as P
    env.clock.t = at(FRI, 15, 0, 0)
    monkeypatch.setattr(LP, "_agent", REAL_AGENT)
    monkeypatch.setattr(P, "_now_ist", env.clock.now)
    with the_real_paper_agent(env.clock) as (agent, plan, book):
        env.fake.book = dict(book)
        asyncio.run(P.PlatformScheduler()._validated_wcfri_entry())
        gid = f"WCF-{FRI:%Y%m%d}"
        paper = sorted(agent._legs_of(gid), key=lambda p: p.meta["leg"])
        assert agent.structures[gid]["status"] == "open" and len(paper) == 4 and {p.qty for p in paper} == {27 * 65}
        s = env.s()
        assert s["status"] == "open" and s["paper_gid"] == gid and s["qty"] == 65 and s["lots"] == 1
        assert s["expiry"] == plan.expiry.isoformat() == "2026-12-08"
        assert [(leg["symbol"], leg["side"], leg["opt"], leg["strike"]) for leg in s["legs"]] == \
            [(p.symbol, p.side, p.meta["opt"], float(p.meta["strike"])) for p in paper]
        assert [p.side for p in env.fake.places()] == ["BUY", "BUY", "SELL", "SELL"] and {p.qty for p in env.fake.places()} == {65}
        assert env.fake.held() == {p.symbol: (65 if p.side == "BUY" else -65) for p in paper}
        assert env.fake.violations == [] and s["worst_real"] <= 30_000.0
        # the paper side is untouched by the real one: its own orders, sizes and ledger
        from kite_client import kite_client
        assert len([o for o in kite_client._paper_orders if str(o.get("tag", "")).startswith("VAL-WCF")]) == 4
        assert agent.live_readiness()["ready"] is False if hasattr(agent, "live_readiness") else True
        assert settings.trading_mode == "PAPER"


def test_the_status_page_needs_the_key_and_only_reads(env, monkeypatch):
    import main
    from fastapi.testclient import TestClient
    assert env.entry()["status"] == "open"
    monkeypatch.setattr(settings, "api_key", "k-full")
    monkeypatch.setattr(settings, "view_key", "k-view")
    monkeypatch.setattr(settings, "jwt_secret_key", "j" * 40)
    main._rate_store.clear()
    c = TestClient(main.app)
    n, before = len(env.fake.log), env.file.read_text()
    for path in ("/v2/live-pilot", "/api/v2/live-pilot"):
        assert c.get(path).status_code == 401 and c.get(path, headers={"X-API-Key": "nope"}).status_code == 401
        for verb in ("post", "put", "delete", "patch"):
            assert getattr(c, verb)(path, headers={"X-API-Key": "k-full"}).status_code in (401, 404, 405)
        body = c.get(path, headers={"X-API-Key": "k-view"}).json()
        assert body["enabled"] is True and body["listed"] == ["opt_wcfri"] and body["lots"] == 1
        assert body["structures"][0]["status"] == "open" and body["structures"][0]["rid"] == RID
        assert [(x["symbol"], x["side"], x["net"], x["entry"], x["orders"]) for x in body["structures"][0]["legs"]] == [
            (SC, "SELL", -65, 12.0, 1), (SP, "SELL", -65, 14.0, 1), (WC, "BUY", 65, 3.1, 1), (WP, "BUY", 65, 5.15, 1)]
        assert body["orders_today"] == 4 and body["real_net_total"] == 0.0 and body["kill_switch"] == "ACTIVE"
        assert body["limits"] == {"max_loss": 30_000.0, "day_loss_stop": 25_000.0, "total_loss_stop": 50_000.0,
                                  "max_orders_day": 20}
        assert [x["check"] for x in body["checks"]["opt_wcfri"] if not x["ok"]] == ["first_try_today", "no_structure_open"]
        assert "13.200.10.20" not in json.dumps(body) and body["fixed_address_set"] is True
    assert len(env.fake.log) == n and env.file.read_text() == before, "reading the page asks the broker nothing"
    main._rate_store.clear()


def test_no_agent_and_no_other_module_reaches_the_pilot():
    here = Path(__file__).resolve().parent
    users = sorted(str(p.relative_to(here)) for p in here.rglob("*.py")
                   if not p.name.startswith("test_") and p.name != "live_pilot.py"
                   and re.search(r"^\s*(import|from)\s+live_pilot\b", p.read_text(errors="ignore"), re.M))
    assert users == ["api_v2.py", "platform_scheduler.py"], users
    src = (here / "live_pilot.py").read_text()
    assert "place_order(" in src and src.count("place_order(") == 1 and "order_type=\"LIMIT\"" in src
    assert "MARKET\"" not in src.replace("MARKET_", "") and "variety=\"regular\"" in src and "validity=\"DAY\"" in src
    assert not re.search(r"trading_mode\s*=[^=]", src), "the pilot never changes the app's mode"
    for name in ("kite_client.py", "agents/validated_base.py"):
        assert "live_pilot" not in (here / name).read_text()


def test_the_paper_guards_are_where_they_were(env, monkeypatch):
    from agents.strategy_agents import ALL_AGENTS
    from agents.validated_base import paper_marketable
    from kite_client import kite_client
    monkeypatch.setattr(settings, "trading_mode", "LIVE")
    with pytest.raises(RuntimeError, match="PAPER only"):
        paper_marketable("NHPC", "NSE", "BUY", 1, "CNC", {"bid": 80.0, "ask": 80.1, "ltp": 80.0}, "VAL-TEST")
    with pytest.raises(RuntimeError, match="refused in LIVE"):
        kite_client.paper_fill_at("NHPC", "NSE", "BUY", 1, "CNC", 80.0, "VAL-TEST", "AUCTION")
    assert all(a.entry_block_reason_readonly() == "live_mode_refused" for a in ALL_AGENTS.values())
    assert LP.gate("opt_wcfri") == "app_in_paper_mode" and env.entry()["reason"] == "app_in_paper_mode"
    assert env.fake.log == []


# ══ after the independent review (30 Dec 2026): one test for every fix ═══════════════════════════════════════════════
def test_the_numbers_the_safety_of_an_entry_rests_on():
    assert (LP.TRACK_S, LP.POLL_S, LP.CANCEL_WAIT_S, LP.AGREE_TRIES, LP.GONE_S) == (20.0, 1.0, 10.0, 5, 300.0)
    assert (LP.ENTRY_BAND, LP.UNWIND_BANDS, LP.TICK) == (0.03, (0.05, 0.15, 0.30), 0.05)
    assert (LP.MAX_SPREAD_ABS, LP.MAX_SPREAD_PCT, LP.QUOTE_MAX_AGE_S) == (0.5, 0.05, 120)
    assert (LP.QUOTE_TRIES, LP.QUOTE_GAP_S, LP.MARGIN_SHARE, LP.EXPIRY_MARGIN_PCT) == (3, 1.1, 0.90, 0.02)
    assert (LP.ENTRY_ROOM, LP.ENTRY_LATE_S, LP.RECONCILE_EVERY_MIN, LP.WATCH_AGAIN_MIN) == (16, 150, 5, 30)
    assert (LP.MARKET_OPEN, LP.MARKET_CLOSE, LP.SETTLE_T, LP.WATCH_T) == (dtime(9, 15), dtime(15, 29, 30), dtime(15, 45),
                                                                         dtime(9, 20))
    assert LP.TRACK_S + LP.CANCEL_WAIT_S <= 30, "an order sent just before 15:29:30 is cancelled before 15:30:00"
    assert LP.FINAL == ("COMPLETE", "CANCELLED", "REJECTED", "LAPSED") and LP.DONE == ("aborted", "settled", "closed_outside", "stopped")
    assert LP.UNSAFE == ("opening", "unwinding", "needs_attention") and LP.TEST_KINDS == ("cancel", "fill")
    assert LP.TEST_SYMBOLS == ("ITC", "NTPC", "POWERGRID", "SBIN", "TATASTEEL") and LP.TEST_MAX_PRICE == 1_000.0


# ── the margin the exchange asks more on the expiry day ───────────────────────────────────────────────────────────────
def test_what_the_exchange_asks_more_on_the_expiry_day():
    assert LP.expiry_margin([]) == 0.0
    assert LP.expiry_margin([(26_400.0, 65), (25_600.0, 65)]) == 68_640.0, "2 % of 26,400 x 130"
    assert LP.expiry_margin([(25_600, 65)]) == 33_280.0 and LP.expiry_margin([(26_400, 130), (25_600, 130)]) == 137_280.0


def test_the_owner_is_told_the_session_before_the_expiry_when_the_balance_does_not_cover_it(env):
    f = env.fake
    assert env.entry()["status"] == "open"
    env.told.clear()
    n, looks = len(f.places()), f.names().count("available")
    env.clock.to(at(FRI, 15, 7))
    assert LP.watch() == {"said": []} and f.names().count("available") == looks, "Friday is not the session before"
    f.free = 60_000.0
    env.clock.to(at(MON, 9, 19, 59))
    assert LP.watch() == {"said": []} and f.names().count("available") == looks, "not before 09:20"
    env.clock.to(at(MON, 9, 20))
    out = LP.watch()
    assert len(out["said"]) == 1 and env.told == out["said"]
    assert "its expiry day is 2026-12-08" in env.told[0] and "asks about Rs 68,640 more margin" in env.told[0]
    assert "the account has Rs 60,000 free. Add money" in env.told[0]
    s = env.s()
    assert s["watched"] == "2026-12-07" and s["margin_looked"] == "2026-12-07 for 2026-12-08"
    assert any(e["error"] and "68,640" in e["msg"] for e in env.state()["events"])
    for t in (at(MON, 9, 21), at(MON, 12, 0), at(MON, 15, 29)):
        env.clock.to(t)
        assert LP.watch() == {"said": []}
    assert f.names().count("available") == looks + 1 and len(env.told) == 1, "once a day"
    # the expiry morning: the exchange has taken the extra margin; what counts now is whether the account is short
    f.free = -12_000.0
    env.clock.to(at(EXP, 9, 20))
    out = LP.watch()
    assert len(out["said"]) == 1 and "today is its expiry day" in out["said"][0]
    assert "the account is Rs 12,000 short. Add money" in out["said"][0] and len(env.told) == 2
    env.clock.to(at(WED, 9, 20))
    assert LP.watch() == {"said": []} and f.names().count("available") == looks + 2, "nothing after the expiry"
    assert len(f.places()) == n and f.violations == [], "it only reads and tells"


def test_a_balance_that_covers_the_expiry_day_is_only_noted(env):
    f = env.fake
    assert env.entry()["status"] == "open"
    env.told.clear()
    for day in (MON, EXP):
        env.clock.to(at(day, 9, 20))
        assert LP.watch() == {"said": []}
    notes = [e for e in env.state()["events"] if "free balance Rs 500,000" in e["msg"]]
    assert len(notes) == 2 and not any(e["error"] for e in notes) and "asks about Rs 68,640 more" in notes[0]["msg"]
    assert env.told == []
    f.free = 0.0                                                    # nothing free on the expiry morning, but not short
    edit(env, lambda st: st["structures"][RID].pop("watched"))
    edit(env, lambda st: st["structures"][RID].pop("margin_looked"))
    env.clock.to(at(EXP, 9, 25))
    assert LP.watch() == {"said": []}


def test_a_look_the_broker_does_not_answer_is_repeated_further_and_further_apart(env):
    f = env.fake
    assert env.entry()["status"] == "open"
    n = len(f.places())
    f.fail["available"] = -1
    seen, t = [], at(MON, 9, 20)
    while t <= at(MON, 11, 30):
        env.clock.to(t)
        k = f.names().count("available")
        assert LP.watch() == {"said": []}
        if f.names().count("available") > k:
            seen.append(t.strftime("%H:%M"))
        t += timedelta(minutes=1)
    assert seen == ["09:20", "09:21", "09:23", "09:27", "09:35", "09:51", "10:21", "10:51", "11:21"]
    assert env.s().get("watched") != "2026-12-07" and len(env.told) == 1 and len(f.places()) == n
    f.fail["available"] = 0
    env.clock.to(at(MON, 11, 51))
    assert LP.watch() == {"said": []}
    s = env.s()
    assert s["watched"] == "2026-12-07" and "watch_at" not in s and "watch_tries" not in s


def test_only_structures_with_an_option_sold_need_the_extra_margin(env):
    f = env.fake
    f.plan[(SC, "SELL")] = ["lost:ReadTimeout"]                    # the bought options are held, nothing is sold
    assert env.entry()["status"] == "needs_attention" and f.held() == {WC: 65, WP: 65}
    looks = f.names().count("available")
    f.free = 10.0
    env.clock.to(at(MON, 9, 0, 30))
    LP.tick()
    env.clock.to(at(MON, 9, 20))
    assert LP.watch() == {"said": []} and f.names().count("available") == looks


# ── the pilot's own quote requests ────────────────────────────────────────────────────────────────────────────────────
def test_the_pilots_quote_requests_are_a_good_second_apart_and_one_that_fails_is_tried_again(env):
    f, c, ask = env.fake, env.clock, [f"NFO:{SC}"]
    t0 = c.m
    LP._quotes(ask)
    assert c.m == t0, "the first one does not wait"
    LP._quotes(ask)
    assert round(c.m - t0, 6) == LP.QUOTE_GAP_S
    c.sleep(0.4)
    LP._quotes(ask)
    assert round(c.m - t0, 6) == 2 * LP.QUOTE_GAP_S, "0.7 s more: the rest of the gap"
    c.sleep(5)
    m = c.m
    LP._quotes(ask)
    assert c.m == m, "after a longer pause none is needed"
    f.fail["quotes"] = 2
    assert SC in LP._quotes(ask) and round(c.m - m, 6) == round(3 * LP.QUOTE_GAP_S, 6), "three requests, each after a gap"
    f.fail["quotes"] = 3
    n = f.names().count("quotes")
    with pytest.raises(NetworkException):
        LP._quotes(ask)
    assert f.names().count("quotes") == n + LP.QUOTE_TRIES == n + 3
    assert sum("a quote request failed" in x for x in env.logs) == 5


# ── a connection test says what it may have left behind ───────────────────────────────────────────────────────────────
def test_a_share_that_could_not_be_sold_for_want_of_a_quote_is_said(thursday, monkeypatch):
    env, f = thursday, thursday.fake
    monkeypatch.setattr(settings, "live_pilot_test", "2026-12-03:fill")
    f.when["quotes"] = [None, lambda: f.fail.__setitem__("quotes", -1)]     # no quote any more once the share is bought
    out = LP.minute()["test"]
    assert not out["ok"] and out["steps"]["share bought"] is True and out["steps"]["share sold again"] is False
    assert out["steps"]["nothing left behind"] is False and f.held() == {"ITC": 1} and len(f.places()) == 1
    assert "1 share(s) of ITC still held by the app's records (MIS)" in out["summary"]
    assert "look at it in the broker's own app today (the broker closes an intraday position itself" in out["summary"]
    assert out["summary"].count("selling it again: NetworkException") == 3, "every one of the three tries was made"
    assert f.names().count("quotes") == 1 + 3 * LP.QUOTE_TRIES
    assert "FAILED" in env.told[-1] and "still held" in env.told[-1]
    assert env.state()["tests"]["2026-12-03:fill"]["steps"]["nothing left behind"] is False


def test_a_share_that_may_not_be_sold_any_more_is_said(thursday, monkeypatch):
    env, f = thursday, thursday.fake
    monkeypatch.setattr(settings, "live_pilot_test", "2026-12-03:fill")
    f.when["orders"] = [lambda: setattr(f, "kill", "KILLED")]       # the kill switch is set right after the purchase
    out = LP.minute()["test"]
    assert not out["ok"] and out["steps"]["nothing left behind"] is False and f.held() == {"ITC": 1}
    assert out["summary"].count("the kill switch is set: no real order is sent") == 3 and len(f.places()) == 1
    assert "1 share(s) of ITC still held" in out["summary"]


def test_a_cancel_test_whose_order_stays_open_says_so(thursday):
    env, f = thursday, thursday.fake
    f.plan[("ITC", "BUY")] = ["stuck"]
    out = LP.minute()["test"]
    assert not out["ok"] and out["steps"]["order placed and cancelled"] is False
    assert out["steps"]["nothing left behind"] is False and len(f.open_orders()) == 1 and f.held() == {}
    assert "an order may still be open: look at it in the broker's own app today (a share bought this way stays" \
        in out["summary"] and "still held" not in out["summary"]


def test_the_fill_test_fails_when_the_brokers_positions_do_not_show_the_share(thursday, monkeypatch):
    env, f = thursday, thursday.fake
    monkeypatch.setattr(settings, "live_pilot_test", "2026-12-03:fill")
    f.frozen_pos = {}
    out = LP.minute()["test"]
    assert not out["ok"] and out["steps"]["share bought"] is True and out["steps"]["share sold again"] is True
    assert out["steps"]["the broker's positions show the share"] is False and out["positions_after_s"] == 9.0
    assert f.held() == {} and "nothing left behind" not in out["steps"]


# ── which failures of the real libraries mean "no order exists" (this machine only: 127.0.0.1, a name that never
#    resolves, a made-up login) ──────────────────────────────────────────────────────────────────────────────────────
@contextmanager
def local_server(handler):
    import socket
    import threading
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(5)
    srv.settimeout(0.2)
    stop = threading.Event()

    def run():
        while not stop.is_set():
            try:
                c, _ = srv.accept()
            except OSError:
                continue
            try:
                c.settimeout(3)
                handler(c)
            except OSError:
                pass
            finally:
                c.close()

    th = threading.Thread(target=run, daemon=True)
    th.start()
    try:
        yield srv.getsockname()[1]
    finally:
        stop.set()
        th.join(3)
        srv.close()


def real_order_error(root, relay=None, timeout=2.0):
    """What the real broker library raises for an order request to `root`: a local or a dead address, never the broker."""
    from kiteconnect import KiteConnect
    assert root.startswith(("https://127.0.0.1:", "http://127.0.0.1:")) or root == "https://orders.invalid"
    k = KiteConnect(api_key="made-up", access_token="made-up", root=root, timeout=timeout,
                    proxies={"http": relay, "https": relay} if relay is not None else None)
    with pytest.raises(Exception) as err:
        k.place_order(variety="regular", exchange="NFO", tradingsymbol="X", transaction_type="BUY", quantity=1,
                      product="NRML", order_type="LIMIT", price=1.0, validity="DAY", tag="t")
    return err.value


def test_the_real_libraries_errors_for_an_order_that_never_left(monkeypatch):
    import socket
    import time as real_time
    from kiteconnect import exceptions as KX
    for k in ("HTTPS_PROXY", "HTTP_PROXY", "https_proxy", "http_proxy", "ALL_PROXY", "all_proxy"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    dead = s.getsockname()[1]
    s.close()                                                       # nothing listens here any more

    def refuse(c):
        c.recv(4096)
        c.sendall(b"HTTP/1.1 407 Proxy Authentication Required\r\nContent-Length: 0\r\n\r\n")

    def opens(c):
        c.recv(4096)
        c.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
        c.recv(4096)                                                # ... and hangs up on the first bytes of the request

    def silent(c):
        c.recv(4096)
        real_time.sleep(0.9)

    never = {"nothing listens, direct": real_order_error(f"https://127.0.0.1:{dead}"),
             "nothing listens at the relay": real_order_error("https://orders.invalid", f"http://u:p@127.0.0.1:{dead}")}
    with local_server(refuse) as port:
        never["the relay refuses to pass it on"] = real_order_error("https://orders.invalid", f"http://u:p@127.0.0.1:{port}")
    for bad in ("# set on the server only", "http://:8888", "13.200.10.20:8888:9", "http://u:p@127.0.0.1:port"):
        never[f"a relay value that is no address: {bad}"] = real_order_error("https://orders.invalid", bad)
    assert all(LP._definite(e) for e in never.values()), {k: repr(e)[:90] for k, e in never.items() if not LP._definite(e)}
    assert "Tunnel connection failed: 407" in str(never["the relay refuses to pass it on"])
    maybe = {}
    with local_server(opens) as port:
        maybe["the way was opened, then it broke"] = real_order_error("https://orders.invalid", f"http://u:p@127.0.0.1:{port}")
    with local_server(silent) as port:
        maybe["connected, no answer"] = real_order_error(f"http://127.0.0.1:{port}", timeout=0.3)
    with local_server(silent) as port:
        maybe["the relay never answers"] = real_order_error("https://orders.invalid", f"http://u:p@127.0.0.1:{port}",
                                                           timeout=0.3)
    maybe["too many requests"] = KX.NetworkException("Too many requests", code=429)
    maybe["the broker's gateway timed out"] = KX.GeneralException("Gateway timeout", code=504)
    maybe["an order error"] = KX.OrderException("Order placement failed", code=400)
    assert not any(LP._definite(e) for e in maybe.values()), {k: repr(e)[:90] for k, e in maybe.items() if LP._definite(e)}
    assert [type(e).__name__ for e in list(maybe.values())[:3]] == ["SSLError", "ReadTimeout", "ReadTimeout"]


# ── the same name on another exchange, the same contract held another way ─────────────────────────────────────────────
def test_a_position_under_the_same_name_on_another_exchange_or_product_is_not_the_pilots(env):
    f = env.fake
    f.pos[("BFO", SC, "NRML")] = 40                                # the same name on another exchange
    f.pos[("NFO", WP, "MIS")] = 130                                # the same contract held another way: its own row
    f.seen.append((float("-inf"), dict(f.pos)))
    assert env.entry()["status"] == "open", "neither is one of the four rows the pilot trades"
    assert f.pos[("NFO", SC, "NRML")] == -65 and f.pos[("BFO", SC, "NRML")] == 40 and f.pos[("NFO", WP, "NRML")] == 65
    env.clock.to(at(FRI, 15, 7))
    assert LP.reconcile() == {"ok": True, "diffs": [], "checked": 1} and LP._agrees(env.s()) is True
    # the owner closes the four rows by hand: the trades that count are those of the structure's own rows
    env.clock.to(at(MON, 11, 0))
    for name in (SC, SP):
        f.by_hand(name, "BUY", 65, f.book[name][1])
    for name in (WC, WP):
        f.by_hand(name, "SELL", 65, f.book[name][0])
    other = {"oid": "H900", "tid": "T900", "symbol": SC, "product": "NRML", "side": "BUY", "qty": 20, "price": 5.0,
             "day": f.today}
    f.trades_.append(dict(other, exchange="BFO"))                  # a trade on another exchange
    f.trades_.append(dict(other, oid="H901", tid="T901", exchange="NFO", product="MIS"))    # ... in another product
    env.clock.to(at(MON, 11, 2))
    assert LP.reconcile()["ok"] is True
    assert sorted(t["oid"] for t in env.s()["outside"]) == ["H5", "H6", "H7", "H8"], "neither is the structure's"
    env.clock.to(at(MON, 11, 8))
    LP.reconcile()
    row = env.state()["trades"][0]
    assert env.s()["status"] == "closed_outside" and "unknown" not in row and row["gross"] == round(-0.70 * 65, 2)
    assert row["outside_trades"] == 4
    assert f.pos[("BFO", SC, "NRML")] == 40 and f.pos[("NFO", WP, "MIS")] == 130 and len(f.places()) == 4


def test_a_hand_close_on_the_entry_day_is_told_apart_from_the_pilots_own_trades(env):
    f = env.fake
    assert env.entry()["status"] == "open"
    env.clock.to(at(FRI, 15, 5))
    f.close_by_hand()
    env.clock.to(at(FRI, 15, 7))
    LP.reconcile()
    assert env.s()["status"] == "open" and len(env.s()["outside"]) == 4, "the app's own four trades are not among them"
    env.clock.to(at(FRI, 15, 13))
    LP.reconcile()
    row = env.state()["trades"][0]
    assert env.s()["status"] == "closed_outside" and "unknown" not in row and row["outside_trades"] == 4
    assert row["gross"] == round((17.75 - 12.2 - 14.25 + 3.0 + 5.0) * 65, 2) == -45.5
    assert (row["cost"], row["net"]) == (194.06, -239.56) and len(f.places()) == 4


# ── exactly one program ───────────────────────────────────────────────────────────────────────────────────────────────
@contextmanager
def another_program(env):
    """A second copy of the app holds the pilot's lock file."""
    import fcntl
    fd = os.open(env.file.with_suffix(".lock"), os.O_RDWR | os.O_CREAT, 0o600)
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    try:
        yield
    finally:
        os.close(fd)


def test_a_second_copy_of_the_app_sends_and_reads_nothing(env, monkeypatch):
    f = env.fake
    env.clock.t = at(FRI, 10, 0)
    put(env, structures={"REAL-x": structure("unwinding", day="2026-12-03", expiry="2026-12-08")})
    before = env.file.read_text()
    with another_program(env):
        assert LP.gate("opt_wcfri", at(FRI, 15, 0, 5)) == "only_program"
        assert LP.mirror_entry("opt_wcfri", GID, at(FRI, 15, 0, 5))["reason"] == "only_program"
        with monkeypatch.context() as m:
            m.setattr(settings, "live_pilot_test", "2026-12-04:cancel")
            assert LP.test_due() is None and LP.connection_test() == {"ran": False}
        assert LP.tick() == {"worked": []} and LP.reconcile() == {"ok": True, "diffs": [], "checked": 0}
        assert LP.settle_due() == [] and LP.watch() == {"said": []}
        assert LP.minute() == {"error": "another program holds the pilot's lock: this one does nothing"}
        said = LP.no_paper_entry("opt_wcfri", {"reason": "no_data:spot"})
        assert said == "opt_wcfri: no real entry today - the paper strategy opened nothing (no_data:spot)"
        assert f.log == [] and env.file.read_text() == before, "the broker is asked nothing, the records are not touched"
        others = [t for t in env.told if "another copy of the app is running the pilot" in t]
        assert len(others) == 1 and "sends nothing" in others[0] and len(env.told) == 2
        assert any("another program holds the pilot's lock file" in x for x in env.logs)
    # the other copy has ended: this one looks after the records again
    assert LP.gate("opt_wcfri", at(FRI, 15, 0, 5)) == "no_structure_open", "the lock is this copy's; the old structure is not ended"
    assert LP.tick() == {"worked": []} and f.log == [], "an unfinished structure of an earlier day is handed over, not traded"
    s = env.state()["structures"]["REAL-x"]
    assert s["hands_off"] is True and s["status"] == "needs_attention" and "NEEDS YOU" in env.told[-1]
    assert LP.reconcile() == {"ok": True, "diffs": [], "checked": 1}
    env.clock.to(at(FRI, 10, 6))
    assert LP.reconcile() == {"ok": True, "diffs": [], "checked": 1}
    assert env.state()["structures"]["REAL-x"]["status"] == "aborted" and "it has ended" in env.told[-1]
    assert env.state()["trades"] == [] and "place" not in f.names()
    assert LP.gate("opt_wcfri", at(FRI, 15, 0, 5)) is None
    assert env.file.with_suffix(".lock").exists()


def test_the_lock_is_kept_for_the_life_of_the_process_and_follows_the_records(env, tmp_path, monkeypatch):
    import fcntl
    assert LP._only_program() and LP._only_program(), "asking again does not take it twice"
    lock = env.file.with_suffix(".lock")
    assert lock.name == "live_pilot.lock" and LP._PROGRAM["path"] == str(lock)
    fd = os.open(lock, os.O_RDWR)
    with pytest.raises(OSError):
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)             # a second program cannot have it
    monkeypatch.setenv("LIVE_PILOT_FILE", str(tmp_path / "elsewhere" / "live_pilot.json"))
    assert LP._only_program() and LP._PROGRAM["path"] == str(tmp_path / "elsewhere" / "live_pilot.lock")
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)                  # the records moved: the old lock was let go
    os.close(fd)


@pytest.mark.parametrize("name", ["mirror_entry", "tick", "reconcile", "settle_due", "watch", "connection_test"])
def test_one_part_of_the_pilot_works_at_a_time(env, monkeypatch, name):
    import threading
    monkeypatch.setattr(settings, "live_pilot_test", "2026-12-04:cancel")
    env.clock.t = at(FRI, 14, 0) if name == "connection_test" else env.clock.t
    put(env, structures={"REAL-x": structure("unwinding", day="2026-12-03", expiry="2026-12-08")})
    args = ("opt_wcfri", GID) if name == "mirror_entry" else ()
    done = []
    th = threading.Thread(target=lambda: done.append(getattr(LP, name)(*args)), daemon=True)
    with LP._LOCK:                                                  # another part of the pilot is at work
        th.start()
        th.join(0.3)
        assert th.is_alive() and done == [] and env.fake.log == [], f"{name} waits"
    th.join(10)
    assert not th.is_alive() and len(done) == 1


# ── the owner is told ─────────────────────────────────────────────────────────────────────────────────────────────────
def test_records_that_cannot_be_read_are_said_once_a_day_and_nothing_is_sent(env):
    f = env.fake
    assert env.entry()["status"] == "open"
    env.told.clear()
    env.file.write_text("{ not json")
    n = len(f.log)
    for t in (at(MON, 9, 16), at(MON, 9, 17), at(MON, 12, 0)):
        env.clock.to(t)
        assert LP.tick() == {"worked": []}
    assert len(env.told) == 1 and "cannot read its records" in env.told[0] and "sends nothing" in env.told[0]
    out = LP.minute()
    assert "state file unreadable" in out["error"] and len(env.told) == 2 and "minute job failed" in env.told[1]
    assert "are not looked after until this is put right" in env.told[1]
    LP.minute()
    assert len(env.told) == 2 and len(f.log) == n, "said once a day; the broker is asked nothing"
    assert LP.gate("opt_wcfri", at(date(2026, 12, 11), 15, 0, 5)) == "state_readable"
    assert LP.no_paper_entry("opt_wcfri", {"reason": "no_data:vix"}) is not None and len(env.told) == 3
    env.clock.to(at(EXP, 9, 16))
    LP.minute()
    assert len(env.told) == 5, "and again the next day"


def test_a_hand_trade_is_said_once_and_an_option_left_without_its_cover_once_a_day(env):
    f = env.fake
    assert env.entry()["status"] == "open"
    f.by_hand(WC, "SELL", 65, 3.0)                                 # the owner sells one bought option

    def said(what):
        return [t for t in env.told if what in t]
    for t in (at(FRI, 15, 12), at(FRI, 15, 17), at(FRI, 15, 22)):
        env.clock.to(t)
        assert LP.reconcile()["ok"] is True, "the trade is on file: the records and the broker agree"
    assert len(said("not among the orders the app knows")) == 1 and WC in said("not among the orders")[0]
    assert len(said("WITHOUT ITS BOUGHT ONE (CE)")) == 1 and len(f.places()) == 4
    env.clock.to(at(MON, 9, 17))
    LP.reconcile()
    assert len(said("not among the orders the app knows")) == 1 and len(said("WITHOUT ITS BOUGHT ONE (CE)")) == 2
    assert env.s()["status"] == "open" and not said("differ from the app's records") and len(f.places()) == 4


def test_a_difference_with_the_broker_is_said_to_the_owner_once_a_day(env):
    f = env.fake
    assert env.entry()["status"] == "open"
    env.clock.to(at(FRI, 15, 57))
    LP.reconcile()
    f.fail["trades"] = -1                                           # the broker's trade list cannot be read
    env.clock.to(at(MON, 9, 16))
    f.by_hand(WC, "SELL", 65, 3.0)

    def said():
        return [t for t in env.told if "differ from the app's records" in t]
    for t in (at(MON, 9, 17), at(MON, 9, 22), at(MON, 9, 27)):
        env.clock.to(t)
        assert LP.reconcile()["ok"] is False
    assert len(said()) == 1 and WC in said()[0] and "sends nothing for this structure while they differ" in said()[0]
    for t in (at(EXP, 9, 17), at(EXP, 9, 22)):
        env.clock.to(t)
        assert LP.reconcile()["ok"] is False
    assert len(said()) == 2 and env.s()["status"] == "open" and len(f.places()) == 4
    assert env.s()["mismatch_day"] == "2026-12-08" and "agree_seen" not in env.s()


def test_the_owner_hears_each_kind_of_trouble_once_a_day(env):
    f = env.fake
    f.plan[(SP, "SELL")] = ["rest"]
    f.plan[(SC, "BUY")] = ["rest"] * 9
    assert env.entry()["status"] == "needs_attention" and len(env.told) == 1
    for _ in range(2):                                              # tried again twice: the same trouble, nothing new
        env.clock.sleep(200)
        assert LP.tick() == {"worked": [(RID, "needs_attention")]}
    assert len(env.told) == 1 and env.s()["tries"] == 3 and len(f.places()) == 4 + 9
    f.kill = "KILLED"                                               # another kind of trouble is said
    env.clock.sleep(200)
    LP.tick()
    assert len(env.told) == 2 and "the kill switch is set" in env.told[1]
    env.clock.sleep(400)
    LP.tick()
    assert len(env.told) == 2 and env.s()["tries"] == 5
    env.clock.to(at(MON, 9, 15))                                    # the next day it is the owner's, said once
    assert LP.tick() == {"worked": []}
    assert len(env.told) == 3 and "NEEDS YOU: its entry day is over and it is not finished" in env.told[2]
    env.clock.to(at(MON, 9, 20))
    assert LP.tick() == {"worked": []} and len(env.told) == 3
    assert f.violations == [] and f.held() == {SC: -65, WC: 65, WP: 65} and len(f.places()) == 13
    assert len([e for e in env.state()["events"] if "NEEDS ATTENTION" in e["msg"]]) == 5, "every try is on file"


def test_a_way_out_that_stops_on_something_unforeseen_is_reported_and_tried_again(env, monkeypatch):
    f = env.fake
    assert env.entry()["status"] == "open"
    edit(env, lambda st: st["structures"][RID].update(status="needs_attention"))
    real = LP._agrees
    monkeypatch.setattr(LP, "_agrees", lambda *a, **k: 1 / 0)
    env.clock.sleep(60)
    assert LP.tick() == {"worked": [(RID, "needs_attention")]}, "the tick itself goes on"
    assert "ZeroDivisionError" in env.s()["attention"] and "NEEDS ATTENTION: ZeroDivisionError" in env.told[-1]
    assert any("Traceback" in x and "the way out failed" in x for x in env.logs) and len(f.places()) == 4
    monkeypatch.setattr(LP, "_agrees", real)
    env.clock.sleep(61)
    assert LP.tick() == {"worked": [(RID, "aborted")]} and f.held() == {} and f.violations == []


def test_a_paper_entry_that_opened_nothing_is_said_once_on_a_day_an_entry_was_due(env, monkeypatch):
    for quiet in ("not_cycle_day", "not_trading_day", "weekend"):
        assert LP.no_paper_entry("opt_wcfri", {"day": "2026-12-04", "opened": [], "reason": quiet}) is None
    assert env.told == [] and not env.file.exists()
    text = LP.no_paper_entry("opt_wcfri", {"day": "2026-12-04", "opened": [], "reason": "no_data:vix"})
    assert text == "opt_wcfri: no real entry today - the paper strategy opened nothing (no_data:vix)" and env.told == [text]
    assert not env.file.exists() and not env.file.with_suffix(".lock").exists(), "no records are started for it"
    assert LP.no_paper_entry("opt_wcfri", {"reason": "kill_switch"}).endswith("(kill_switch)") and len(env.told) == 1
    assert LP.no_paper_entry("opt_wcfri", None).endswith("(the paper entry failed, see the log)")
    assert LP.no_paper_entry("opt_wcfri", {}).endswith("(no reason given)") and len(env.told) == 1, "once a day"
    assert LP.no_paper_entry("vrp_winged", {"reason": "no_data:vix"}) is None, "not a strategy the pilot repeats"
    with monkeypatch.context() as m:
        m.setattr(settings, "live_pilot_enabled", False)
        assert LP.no_paper_entry("opt_wcfri", {"reason": "no_data:vix"}) is None
    put(env)                                                        # with records it is put on file too
    assert LP.no_paper_entry("opt_wcfri", {"reason": "position_open"}) is not None
    assert env.state()["events"][-1]["msg"].endswith("the paper strategy opened nothing (position_open)")
    env.clock.to(at(date(2026, 12, 11), 15, 0, 1))
    assert LP.no_paper_entry("opt_wcfri", {"reason": "no_data:spot"}) is not None and len(env.told) == 2, "a new day"
    assert env.fake.log == []


# ── the clock is read when the answer is there ────────────────────────────────────────────────────────────────────────
def test_a_look_is_as_old_as_the_brokers_answer(env):
    f = env.fake
    assert env.entry()["status"] == "open"
    env.clock.to(at(FRI, 15, 7))
    f.when["positions"] = [lambda: env.clock.sleep(40)]            # the broker takes 40 seconds to answer
    assert LP.reconcile()["ok"] is True
    assert env.state()["last_reconcile"]["t"] == "2026-12-04T15:07:40+05:30"
    assert env.s()["agree_last"] == "2026-12-04T15:07:40+05:30"
    assert env.s()["agree_seen"] == "2026-12-04T15:00:06+05:30", "since when: the entry's own last look"
    assert LP.reconcile(at(FRI, 15, 12))["ok"] is True, "a time the caller gives is kept"
    assert env.state()["last_reconcile"]["t"] == "2026-12-04T15:12:00+05:30"


def test_the_minute_job_reads_the_clock_again_after_a_way_out(env):
    f = env.fake
    f.plan[(WP, "BUY")] = ["crash"]
    with pytest.raises(Crash):
        env.entry()
    f.plan[(WC, "SELL")] = ["rest"]                                # the way out takes more than 20 seconds
    env.clock.to(at(FRI, 15, 1, 50))
    out = LP.minute()
    assert out["tick"] == {"worked": [[RID, "aborted"]]} and env.clock.t > at(FRI, 15, 2) and f.held() == {}
    assert out["reconcile"] == {"ok": True, "diffs": [], "checked": 0}, "15:02 by the clock once the way out is done"


# ── the same review, second part: what a fault-planting run found untested ────────────────────────────────────────────
REAL_SEBI_STATE, REAL_TELL = LP._sebi_state, LP._tell             # the env fixture replaces both
SECRET, RELAY_HOST, FIXED = "S3cretPw99", "13.200.10.21", "13.200.10.20"
RELAY = f"http://relay:{SECRET}@{RELAY_HOST}:8888"


def litter(env):
    return [p.name for p in env.file.parent.iterdir() if p.name.startswith(".live_pilot.")]


def stuck_with_a_sold_call(env, tries=3):
    """An entry that ends with the call sold, both bought options held and nothing that buys the call back."""
    f = env.fake
    f.plan[(SP, "SELL")] = ["rest"]
    f.plan[(SC, "BUY")] = ["rest"] * tries
    assert env.entry()["status"] == "needs_attention" and f.held() == {SC: -65, WC: 65, WP: 65}
    assert len(f.places()) == 7
    return f


# ── nothing of the relay or the fixed address, by any door ────────────────────────────────────────────────────────────
def test_what_is_hidden_the_fixed_address_the_relays_host_its_password_and_its_whole_address(monkeypatch):
    monkeypatch.setattr(settings, "kite_static_ip", FIXED)
    monkeypatch.setattr(settings, "live_pilot_proxy", "")
    assert LP._scrub(f"from {FIXED} to {RELAY_HOST}") == f"from *** to {RELAY_HOST}", "the fixed address alone"
    monkeypatch.setattr(settings, "kite_static_ip", "")
    monkeypatch.setattr(settings, "live_pilot_proxy", RELAY)
    assert LP._scrub(f"cannot connect to {RELAY_HOST}") == "cannot connect to ***", "the relay's host alone"
    assert LP._scrub(f"wrong password {SECRET}!") == "wrong password ***!"
    assert LP._scrub(f"proxy {RELAY} is down") == "proxy *** is down", "the whole address: its user name and port too"
    assert LP._scrub(f"from {FIXED}") == f"from {FIXED}", "no fixed address is set now"
    monkeypatch.setattr(settings, "kite_static_ip", FIXED)
    assert LP._scrub(f"{FIXED} {RELAY_HOST} {SECRET} {RELAY}") == "*** *** *** ***"
    assert LP._clean({"a": [RELAY, {"b": (FIXED, 3)}], "c": None}) == {"a": ["***", {"b": ["***", 3]}], "c": None}
    monkeypatch.setattr(settings, "live_pilot_proxy", "http://u:abc@h:1")     # parts under four characters are left alone
    assert LP._scrub("abc u h") == "abc u h" and LP._scrub("see http://u:abc@h:1") == "see ***"


@pytest.mark.parametrize("n", [120, 160, 200, 240, 300])
def test_a_text_is_hidden_first_and_cut_afterwards(monkeypatch, n):
    monkeypatch.setattr(settings, "kite_static_ip", FIXED)
    monkeypatch.setattr(settings, "live_pilot_proxy", RELAY)
    for secret in (SECRET, RELAY_HOST, FIXED, RELAY):
        for cut in range(1, len(secret)):                           # where a cut made first would split the secret
            text = "a" * (n - cut) + secret + "b" * 40
            for out in (LP._short(text, n), LP._err(RuntimeError(text), n)[len("RuntimeError: "):]):
                assert len(out) <= n and set(out) <= set("a*b"), (secret, cut, out[-20:])


def test_a_password_that_a_cut_would_split_never_reaches_the_records(env, monkeypatch):
    monkeypatch.setattr(settings, "live_pilot_proxy", RELAY)
    f = env.fake
    f.fail_text = "x" * 115 + (SECRET + "x" * 30) * 4              # it sits across characters 120, 160, 200 and 240
    assert all(f.fail_text[n - 5:n + 5] == SECRET for n in (120, 160, 200, 240))
    f.plan[(WP, "BUY")] = ["lost:ProxyError"]
    out = env.entry()
    assert out["status"] == "needs_attention"
    f.fail["cancel"] = f.fail["order"] = f.fail["positions"] = f.fail["quotes"] = 3
    for t in (at(FRI, 15, 5), at(MON, 9, 15), at(MON, 9, 40)):
        env.clock.to(t)
        LP.minute()
    f.fail["trades"] = f.fail["available"] = f.fail["listed"] = -1
    everything = json.dumps([out, LP.status(), env.told, env.logs, env.file.read_text(), LP.minute()])
    assert "S3cr" not in everything and "***" in everything


def test_every_door_a_text_leaves_by_hides_the_secrets(env, monkeypatch):
    import alerts
    monkeypatch.setattr(settings, "live_pilot_proxy", RELAY)
    st = LP._empty()                                                # an event: the state file and the log
    LP._event(st, f"relay {RELAY} refused")
    assert st["events"][-1]["msg"] == "relay *** refused" and SECRET not in "".join(env.logs)
    sent = []                                                       # a message to the owner
    monkeypatch.setattr(alerts, "send_now", lambda text: sent.append(text))
    REAL_TELL(f"password {SECRET} at {RELAY_HOST}")
    assert sent == ["REAL MONEY: password *** at ***"]
    monkeypatch.setattr(alerts, "send_now", lambda text: 1 / 0)
    REAL_TELL("a message that cannot be sent stops nothing")
    try:                                                            # a traceback
        raise RuntimeError(f"cannot connect to proxy {RELAY}")
    except RuntimeError:
        LP._trace(f"made up: {FIXED}")
    assert "Traceback" in env.logs[-1] and "made up: ***" in env.logs[-1] and "proxy ***" in env.logs[-1]
    assert SECRET not in env.logs[-1] and FIXED not in env.logs[-1]
    o = {"status": "SENT", "oid": "1", "tag": "t", "filled": 0}     # the broker's own words about an order
    words = {"status": "REJECTED", "filled": 0, "avg": 0.0, "msg": f"refused for {FIXED} " + "x" * 400}
    monkeypatch.setattr(LP, "_broker", SimpleNamespace(order=lambda oid: words))
    LP._read(o)
    assert o["status"] == "REJECTED" and o["msg"].startswith("refused for *** xxx") and len(o["msg"]) == 300
    monkeypatch.setattr(LP, "_broker", env.fake)
    # what the entry hands back, and the status page, whatever is on file
    assert LP.mirror_entry("opt_wcfri", f"gid-{SECRET}")["paper_gid"] == "gid-***"
    put(env, events=[{"t": "2026-12-04T15:00:00+05:30", "msg": f"written before the relay was set: {RELAY_HOST}",
                      "error": False}], tests={"2026-12-03:cancel": {"ok": False, "summary": f"proxy {RELAY}"}})
    page = json.dumps(LP.status())
    assert SECRET not in page and RELAY_HOST not in page and FIXED not in page and page.count("***") >= 2


# ── the app's own kill switch and its own request limiter ─────────────────────────────────────────────────────────────
def test_the_kill_switch_is_the_apps_own_and_one_that_cannot_be_read_counts_as_set(env, monkeypatch):
    import sebi_compliance as sebi
    monkeypatch.setattr(LP, "_sebi_state", REAL_SEBI_STATE)
    assert LP._sebi_state() == sebi.sebi_compliance.status()["state"]
    box = {}

    def status():
        if isinstance(box["answer"], Exception):
            raise box["answer"]
        return box["answer"]
    monkeypatch.setattr(sebi.sebi_compliance, "status", status)
    box["answer"] = {"state": "ACTIVE"}
    assert LP._sebi_state() == "ACTIVE" and LP.gate("opt_wcfri") is None
    for answer in ({"state": "KILLED"}, {"state": "PAUSED"}, {}, {"State": "ACTIVE"}, {"state": None}, RuntimeError("x")):
        box["answer"] = answer
        assert LP._sebi_state() != "ACTIVE" and LP.gate("opt_wcfri") == "kill_switch_clear", answer
    box["answer"] = {"state": "KILLED"}
    leg = {"i": 0, "symbol": WC, "exchange": "NFO", "product": "NRML", "orders": []}
    with pytest.raises(LP.PilotError, match="the kill switch is set: no real order is sent"):
        LP._send(LP._empty(), leg, "BUY", 65, 3.2, "entry")
    assert env.fake.log == [] and leg["orders"] == []


def test_every_request_to_the_broker_takes_its_turn_at_the_apps_own_limiter(monkeypatch):
    import kite_client as KC
    turns, direct = [], Kite()
    monkeypatch.setattr(KC, "_rest_bucket", SimpleNamespace(acquire=lambda: turns.append(1)))
    monkeypatch.setattr(KC.kite_client, "ensure_session", lambda: direct)
    monkeypatch.setattr(settings, "live_pilot_proxy", "")
    b = LP.Broker()
    calls = [lambda: b.quotes(["NFO:X"]), lambda: b.place("X", "NFO", "BUY", 65, "NRML", 3.2, "t"), lambda: b.cancel("9001"),
             lambda: b.order("9001"), b.orders, b.positions, b.trades, b.available, lambda: b.basket_margin([{"a": 1}])]
    for i, call in enumerate(calls, 1):
        call()
        assert len(turns) == i, "one turn for each request"
    assert [c[0] for c in direct.calls] == ["quote", "place_order", "cancel_order", "order_history", "orders", "positions",
                                            "trades", "margins", "basket_order_margins"]


# ── the records on the disk ───────────────────────────────────────────────────────────────────────────────────────────
def test_the_records_are_written_whole_or_not_at_all(env, monkeypatch):
    put(env, trades=[{"day": "2026-11-27", "net": -1.0}])
    st, seen = LP._load(), []
    real_fsync, real_replace = os.fsync, os.replace
    monkeypatch.setattr(os, "fsync", lambda fd: (seen.append("fsync"), real_fsync(fd))[1])
    monkeypatch.setattr(os, "replace", lambda a, b: (seen.append("replace"), real_replace(a, b))[1])
    st["events"].append({"t": "x", "msg": "one more", "error": False})
    LP._save(st)
    assert seen == ["fsync", "replace", "fsync"], "on the disk before it takes the old file's place; then the name"
    assert env.state()["events"][-1]["msg"] == "one more" and litter(env) == []
    good = env.file.read_text()                                     # a write that fails half-way: the old file, no litter
    st["bad"] = object()                                            # cannot be written as JSON
    with pytest.raises(TypeError):
        LP._save(st)
    del st["bad"]

    def full(a, b):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(os, "replace", full)
    with pytest.raises(OSError):
        LP._save(st)
    assert env.file.read_text() == good and json.loads(good)["trades"] == [{"day": "2026-11-27", "net": -1.0}]
    assert litter(env) == []


def disk_full(monkeypatch, fails):
    """LP._save raises "no space left" at the calls for which fails(n) is true (n = 1 for the first)."""
    real, n = LP._save, [0]

    def save(st):
        n[0] += 1
        if fails(n[0]):
            raise OSError(28, "No space left on device")
        real(st)
    monkeypatch.setattr(LP, "_save", save)
    return n


def test_an_order_that_cannot_be_put_on_file_is_not_sent(env, monkeypatch):
    f = env.fake
    disk_full(monkeypatch, lambda n: n == 2)                        # the write right before the first order
    out = env.entry()
    assert out["status"] == "aborted" and "place" not in f.names(), out
    assert "the state file cannot be written" in out["reason"] and "no real order is sent" in out["reason"]
    assert all(leg["orders"] == [] for leg in env.s()["legs"]) and env.state()["orders_by_day"] == {"2026-12-04": 0}
    assert "No real position is left" in env.told[-1] and LP.gate("opt_wcfri") == "first_try_today"


def test_a_disk_that_fills_after_an_order_left_does_not_stop_the_order_from_being_followed(env, monkeypatch):
    f = env.fake
    f.plan[(WC, "BUY")] = ["rest"]
    with monkeypatch.context() as m:
        disk_full(m, lambda n: n >= 3)                              # from the write after the first order on
        out = env.entry()
    assert out["status"] == "error" and "OSError" in out["reason"], out
    assert f.names().count("cancel") == 1 and f.open_orders() == [] and f.held() == {}, "followed and cancelled all the same"
    assert any("the order in flight is still followed" in x for x in env.logs)
    assert "the real entry stopped on an error (OSError" in env.told[-1]
    assert env.s()["legs"][2]["orders"][0]["status"] == "SENDING", "the last thing that could be written"
    env.clock.sleep(60)                                             # there is room again: the next minute puts it right
    assert LP.tick() == {"worked": [(RID, "aborted")]} and len(f.places()) == 1
    o = env.s()["legs"][2]["orders"][0]
    assert o["status"] == "CANCELLED" and o["oid"] == "260000001" and env.s()["status"] == "aborted"


def test_no_real_entry_starts_when_nothing_can_be_written_beside_the_records(env, monkeypatch):
    assert LP._writable() is True and litter(env) == [], "the try leaves nothing behind"

    def full(*a, **k):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(tempfile, "mkstemp", full)
    assert LP._writable() is False and LP.gate("opt_wcfri") == "state_writable"
    out = env.entry()
    assert out["reason"] == "state_writable" and env.fake.log == [] and not env.file.exists()
    assert env.told == ["opt_wcfri: no real entry today (state_writable)"]


def test_the_brokers_answer_to_an_order_is_on_file_before_the_order_is_followed(env):
    f, before, after = env.fake, [], []
    f.when["place"] = [lambda: before.append(env.s()["legs"][2]["orders"])]     # the file when the first order leaves ...
    f.when["order"] = [lambda: after.append(env.s()["legs"][2]["orders"])]      # ... and at the first look at it
    assert env.entry()["status"] == "open"
    assert [(o["status"], o["oid"]) for o in before[0]] == [("SENDING", "")] and before[0][0]["tag"].startswith("RPE2")
    assert [(o["status"], o["oid"], o["filled"]) for o in after[0]] == [("SENT", "260000001", 0)]


# ── limits and settings that cannot be read ───────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("name,why", [("live_pilot_max_loss", "max_loss"), ("live_pilot_day_loss_stop", "day_loss_stop"),
                                      ("live_pilot_total_loss_stop", "total_loss_stop")])
@pytest.mark.parametrize("value", ["abc", None, "", float("nan"), 0, -5_000.0])
def test_a_limit_that_cannot_be_read_allows_nothing(env, monkeypatch, name, why, value):
    monkeypatch.setattr(settings, name, value)
    assert not LP._limit(name) > 0
    out = env.entry()
    assert out["status"] == "skipped" and out["reason"].startswith(why), out
    assert env.fake.places() == []


@pytest.mark.parametrize("value,ok", [
    ("", True), ("   ", True), ("http://u:pw@13.200.10.21:8888", True), ("https://u:pw@relay.example:443", True),
    ("http://13.200.10.21:8888", True), ("http://u:pw@13.200.10.21:8888/", True),
    ("# set on the server only", False), ("13.200.10.21:8888", False), ("http://host", False),
    ("http://host:8888/path", False), ("http://ho st:1", False), ("socks5://h:1", False), ("http://h:1?x=1", False),
    ("http://h:1#x", False), ("http://:8888", False), ("http://h:port", False), ("http://h:99999", False)])
def test_the_relays_address_is_empty_or_a_whole_address(env, monkeypatch, value, ok):
    monkeypatch.setattr(settings, "live_pilot_proxy", value)
    assert LP._relay_ok() is ok and LP.status()["relay_address_ok"] is ok
    assert LP.gate("opt_wcfri") == (None if ok else "relay_address")
    monkeypatch.setattr(settings, "live_pilot_test", "2026-12-04:cancel")
    env.clock.t = at(FRI, 10, 0)
    assert (LP.test_due() is not None) is ok, "no connection test through an address that is none"


def test_the_example_settings_file_leaves_the_pilot_off_and_reads_no_comment_as_a_value():
    from dotenv import dotenv_values
    example = Path(LP.__file__).with_name(".env.example")
    values = dotenv_values(example)
    assert [k for k, v in values.items() if v and v.lstrip().startswith("#")] == [], \
        "a comment behind an empty value is read as the value: it stands on its own line"
    s = Settings(_env_file=example)
    assert s.live_pilot_enabled is False and s.trading_mode == "PAPER"
    assert [s.live_pilot_strategies, s.live_pilot_until, s.live_pilot_proxy, s.live_pilot_test, s.kite_static_ip] == [""] * 5
    assert (s.live_pilot_lots, s.live_pilot_max_loss, s.live_pilot_day_loss_stop, s.live_pilot_total_loss_stop) \
        == (1, 30_000.0, 25_000.0, 50_000.0)
    assert {k for k in values if k.startswith("LIVE_PILOT_")} == {
        k.upper() for k in Settings.model_fields if k.startswith("live_pilot_")}, "every setting of the pilot is listed"


# ── orders ────────────────────────────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("qty,limit", [(0, 3.2), (-65, 3.2), (65, 0.0), (65, -1.0), (65, float("nan"))])
def test_an_order_for_nothing_or_at_no_price_is_never_sent(env, qty, limit):
    st = LP._empty()
    leg = {"i": 0, "symbol": WC, "exchange": "NFO", "product": "NRML", "orders": []}
    with pytest.raises(LP.PilotError, match="no order for"):
        LP._send(st, leg, "BUY", qty, limit, "entry")
    assert env.fake.log == [] and leg["orders"] == [] and st["orders_by_day"] == {} and not env.file.exists()


def test_a_cancel_the_exchange_confirms_a_few_seconds_later_is_waited_for(env):
    f = env.fake
    f.plan[(WC, "BUY")] = ["slow"]                                  # it rests; its cancel takes four seconds
    out = env.entry()
    assert out["status"] == "aborted" and "CANCELLED, 0 of 65" in out["reason"], out
    assert env.s()["legs"][2]["orders"][0]["status"] == "CANCELLED" and f.names().count("cancel") == 1
    assert f.open_orders() == [] and f.held() == {} and len(f.places()) == 1
    assert "No real position is left" in env.told[-1] and "NEEDS ATTENTION" not in "".join(env.told)


def test_an_order_left_open_by_a_dead_process_is_cancelled_before_anything_else(env):
    f = env.fake
    f.plan[(WC, "BUY")] = ["rest"]

    def die():
        raise Crash()
    f.when["order"] = [die]                                         # the process dies while the order rests
    with pytest.raises(Crash):
        env.entry()
    assert len(f.open_orders()) == 1 and env.s()["status"] == "opening"
    assert env.s()["legs"][2]["orders"][0]["status"] == "SENT"
    env.clock.sleep(60)
    assert LP.tick() == {"worked": [(RID, "aborted")]}
    assert f.open_orders() == [] and f.held() == {} and len(f.places()) == 1 and f.names().count("cancel") == 1
    assert env.s()["legs"][2]["orders"][0]["status"] == "CANCELLED" and "was undone" in env.told[-1]


# ── the way out ───────────────────────────────────────────────────────────────────────────────────────────────────────
def test_a_structure_is_called_flat_only_when_the_broker_shows_nothing_either(env):
    f = env.fake
    f.plan[(WC, "BUY")] = ["refuse:InputException"]                # the first order is refused: the app never held a thing
    f.when["positions"] = [None, None, lambda: f.by_hand(WC, "BUY", 65, 3.1)]   # ... but then the account shows the contract
    out = env.entry()
    assert out["status"] == "needs_attention" and len(f.places()) == 1, out
    s = env.s()
    assert "differ from the app's records" in s["attention"]
    assert s["broker_diff"] == [{"symbol": WC, "app": 0, "broker": 65}]
    assert f.held() == {WC: 65}, "the pilot trades nothing it has no record of"


def test_the_way_out_itself_refuses_a_structure_the_pilot_took_its_hands_off(env):
    f = env.fake
    f.hide_s = 10 ** 9
    f.plan[(SC, "SELL")] = ["ghost:ReadTimeout"]                   # sold, and the app never learned it
    env.entry()
    env.clock.to(at(MON, 9, 15))
    LP.tick()
    st = LP._load()
    s = st["structures"][RID]
    assert s["hands_off"] is True
    n, before = len(f.log), env.file.read_text()
    assert LP._flatten(st, s) is False and len(f.log) == n and env.file.read_text() == before
    assert s["status"] == "needs_attention"


def test_a_way_out_that_runs_into_1529_stops_there(env):
    f = stuck_with_a_sold_call(env, tries=9)
    env.clock.to(at(FRI, 15, 28, 45))                               # fifteen seconds before the pilot's last order time
    assert LP.tick() == {"worked": [(RID, "needs_attention")]}
    assert len(f.places()) == 8, "one more try; the next would start after 15:29"
    assert "it is 15:29 or later: no further order is sent today" in env.s()["attention"]
    assert f.open_orders() == [] and f.held() == {SC: -65, WC: 65, WP: 65} and f.violations == []
    env.clock.to(at(FRI, 15, 29, 10))
    assert LP.tick() == {"worked": []} and env.s()["hands_off"] is True and len(f.places()) == 8
    assert "NEEDS YOU" in env.told[-1] and "no order of the pilot's can cross yours" in env.told[-1]


@pytest.mark.parametrize("when", [(FRI, 15, 29, 0), (FRI, 15, 45), (MON, 9, 15), (MON, 12, 0), (EXP, 15, 0)])
def test_from_1529_on_the_entry_day_the_pilot_never_sends_an_order_for_the_structure_again(env, when):
    f = stuck_with_a_sold_call(env, tries=9)
    env.clock.to(at(*when))
    for _ in range(3):
        LP.minute()
        env.clock.sleep(60)
    assert len(f.places()) == 7 and env.s()["hands_off"] is True and f.held() == {SC: -65, WC: 65, WP: 65}
    assert sum("NEEDS YOU" in t for t in env.told) == 1


def test_a_way_out_without_quotes_sends_nothing_and_is_tried_again(env):
    f = stuck_with_a_sold_call(env)
    f.fail["quotes"] = -1
    env.clock.sleep(61)
    assert LP.tick() == {"worked": [(RID, "needs_attention")]}
    s = env.s()
    assert "no quotes for the way out (made up: quotes failed): nothing is sent" in s["attention"] and s["tries"] == 2
    assert len(f.places()) == 7 and not any("Traceback" in x for x in env.logs)
    f.fail["quotes"] = 0
    env.clock.sleep(121)
    assert LP.tick() == {"worked": [(RID, "aborted")]} and f.held() == {} and f.violations == []


def test_after_its_expiry_a_way_out_is_never_tried(env):
    f = stuck_with_a_sold_call(env)
    n = len(f.log)
    env.clock.to(at(WED, 9, 30))                                    # the day after the expiry; no level to book it at yet
    assert LP.tick() == {"worked": []} and len(f.log) == n, "the contracts are gone: nothing is asked or sent"
    assert env.s()["status"] == "needs_attention"


def test_an_old_order_record_does_not_reopen_a_structure_that_has_ended(env):
    order = {"tag": "RPE0aaaaaaaaaaaa", "oid": "", "side": "SELL", "qty": 65, "limit": 11.6, "purpose": "entry",
             "status": "UNKNOWN", "filled": 0, "avg": 0.0, "msg": "", "t": "2026-11-27T15:00:07+05:30"}
    leg = {"i": 0, "symbol": SC, "exchange": "NFO", "product": "NRML", "side": "SELL", "opt": "CE", "strike": 26_400.0,
           "expiry": "2026-12-01", "orders": [order]}
    put(env, structures={"old": dict(structure("settled"), legs=[leg])})
    assert LP.tick() == {"worked": []}
    s = env.state()["structures"]["old"]
    assert s["status"] == "settled" and "hands_off" not in s and env.told == []
    assert s["legs"][0]["orders"][0]["status"] == "LAPSED", "the record itself is closed"


# ── the comparison with the broker ────────────────────────────────────────────────────────────────────────────────────
def test_a_structure_whose_order_is_still_open_is_not_compared_with_the_broker(env):
    stuck_on_the_entry_day(env)                                     # an order the app can follow has not ended
    env.clock.to(at(FRI, 15, 7))
    assert LP.reconcile() == {"ok": True, "diffs": [], "checked": 0}
    assert "agree_seen" not in env.s() and "gone_seen" not in env.s() and "diff_seen" not in env.s()


@pytest.mark.parametrize("how", ["lost", "ghost"])
def test_an_order_without_a_number_is_looked_for_in_the_positions_and_the_days_trades(env, how):
    """The answer to an order never came, so the app has no number to follow it by. What it traded can only be found in
    the broker's positions and trade list: such a structure IS compared."""
    f = env.fake
    f.hide_s = 10 ** 9                                              # ... and it never shows up under its tag either
    f.plan[(WC, "BUY")] = [f"{how}:ReadTimeout"]
    assert env.entry()["status"] == "needs_attention"
    assert LP._pending(env.s()) and not LP._in_flight(env.s()) and len(f.places()) == 1
    env.clock.to(at(FRI, 15, 7))
    assert LP.reconcile() == {"ok": True, "diffs": [], "checked": 1}
    s = env.s()
    if how == "lost":                                               # it never reached the exchange
        assert not s.get("outside") and f.held() == {} and len(env.told) == 1
    else:                                                           # it was filled: found, with its price
        assert [(t["side"], t["qty"], t["symbol"], t["price"]) for t in s["outside"]] == [("BUY", 65, WC, 3.1)]
        assert "not among the orders the app knows: BUY 65 " + WC + " at 3.10" in env.told[-1] and f.held() == {WC: 65}
    assert s["agree_seen"] and len(f.places()) == 1
    for mm in range(8, 31):                                         # nothing more is sent, today or later
        env.clock.to(at(FRI, 15, mm, 30))
        LP.minute()
    env.clock.to(at(MON, 9, 15, 30))
    LP.minute()
    s = env.s()
    assert s["hands_off"] is True and s["unseen"] == [f"BUY 65 {WC} of 2026-12-04"] and len(f.places()) == 1
    for mm in (17, 22, 27):
        env.clock.to(at(MON, 9, mm, 30))
        LP.minute()
    if how == "lost":
        s = env.s()
        assert s["status"] == "aborted" and env.state()["trades"] == [] and "it has ended" in env.told[-1]
    else:
        row = settled_now(env)
        assert "unknown" not in row and row["gross"] == round(-3.1 * 65, 2) and row["outside_trades"] == 1


def test_a_hand_sale_and_its_buy_back_are_both_counted_and_leave_no_doubt(env):
    f = env.fake
    assert env.entry()["status"] == "open"
    for mm in (7, 12):
        env.clock.to(at(FRI, 15, mm))
        LP.reconcile()
        assert env.s()["agree_seen"] == "2026-12-04T15:00:06+05:30", "since when"
    f.by_hand(WC, "SELL", 65, 3.0)
    env.clock.to(at(FRI, 15, 17))
    assert LP.reconcile()["ok"] is True and len(env.s()["outside"]) == 1
    assert "it is yours now" in env.told[-2] and "WITHOUT ITS BOUGHT ONE (CE)" in env.told[-1]
    f.by_hand(WC, "BUY", 65, 3.1)                                   # the owner buys it back
    env.clock.to(at(FRI, 15, 22))
    assert LP.reconcile()["ok"] is True and len(env.s()["outside"]) == 2
    s = env.s()
    assert s["agree_seen"] == "2026-12-04T15:00:06+05:30" and "mismatch_day" not in s and "unequal" not in s
    assert f"BUY 65 {WC} at 3.10. The app counts them in its result." in env.told[-1]
    row = settled_now(env)
    assert "unknown" not in row and row["gross"] == round(1_153.75 - 0.1 * 65, 2) == 1_147.25
    assert row["outside_trades"] == 2 and row["note"] == "trades made outside the app are counted in it: check the contract note"
    assert abs(row["cost"] - charges((3.1 + 5.15 + 3.1) * 65, (12.0 + 14.0 + 3.0) * 65, 6)) < 0.06
    assert len(f.places()) == 4, "and the pilot never traded the structure again"


def test_a_sale_and_its_buy_back_between_two_looks_are_found_in_the_days_trades(env):
    """The positions look the same before and after; only the broker's trade list shows what happened."""
    f = env.fake
    assert env.entry()["status"] == "open"
    env.clock.to(at(MON, 10, 0))
    f.by_hand(SP, "BUY", 65, 20.0)                                  # the sold put bought back ...
    f.by_hand(SP, "SELL", 65, 16.0)                                 # ... and sold again 4 rupees lower
    env.clock.to(at(MON, 10, 2))
    assert LP.reconcile() == {"ok": True, "diffs": [], "checked": 1}
    assert len(env.s()["outside"]) == 2 and "not among the orders the app knows" in env.told[-1]
    assert not any("WITHOUT ITS BOUGHT ONE" in t for t in env.told)
    row = settled_now(env)
    assert "unknown" not in row and row["gross"] == round(1_153.75 - 4.0 * 65, 2) and row["outside_trades"] == 2


def test_after_its_expiry_a_structure_is_not_compared_and_never_called_closed_by_hand(env):
    f = env.fake
    assert env.entry()["status"] == "open"
    f.frozen_pos = {}                                               # expired contracts are no longer among the positions
    n = f.names().count("positions")
    for t in (at(WED, 9, 17), at(WED, 9, 22), at(WED, 9, 27)):     # the day after; no level to book it at yet
        env.clock.to(t)
        assert LP.reconcile() == {"ok": True, "diffs": [], "checked": 0}
    assert env.s()["status"] == "open" and "gone_seen" not in env.s() and env.state()["trades"] == []
    assert f.names().count("positions") == n


# ── the booking at the expiry ─────────────────────────────────────────────────────────────────────────────────────────
def test_an_expiry_is_not_booked_while_an_order_of_the_structure_has_not_ended_in_the_records(env):
    f = stuck_on_the_expiry_day(env)
    f.fail["order"] = -1                                            # the day's last word on the order cannot be read
    env.clock.to(at(EXP, 15, 46, 30))
    assert LP.settle_due() == [] and LP.minute()["settled"] == [] and env.s()["status"] == "needs_attention"
    f.fail["order"] = 0
    env.clock.to(at(EXP, 15, 47, 30))
    assert LP.minute()["settled"] == [RID] and "unknown" not in env.state()["trades"][0]


@pytest.mark.parametrize("looks", ["one on monday", "every minute"])
def test_a_difference_seen_after_the_hands_were_taken_off_makes_the_result_unknown_even_if_it_went_away(env, looks):
    f = env.fake
    f.hide_s = 10 ** 9
    f.plan[(SC, "SELL")] = ["ghost:ReadTimeout"]                   # sold, and the app never learned it
    assert env.entry()["status"] == "needs_attention" and f.held() == {SC: -65, WC: 65, WP: 65}
    env.clock.to(at(MON, 9, 15))
    LP.tick()
    assert env.s()["hands_off"] is True and env.s()["unseen"] == [f"SELL 65 {SC} of 2026-12-04"]
    if looks == "one on monday":
        env.clock.to(at(MON, 9, 17))
        assert LP.reconcile()["ok"] is False
    else:
        for mm in range(16, 20):
            env.clock.to(at(MON, 9, mm, 30))
            LP.minute()
        assert env.s()["mismatch_day"] == "2026-12-07" and "differ from the app's records" in env.told[-1]
    env.clock.to(at(MON, 15, 50))
    f.by_hand(SC, "BUY", 65, 12.2)                                  # the owner buys the call back in the broker's app
    env.clock.to(at(EXP, 9, 17))
    assert LP.reconcile()["ok"] is True
    s = env.s()
    assert s["hands_off"] is True and s["agree_seen"]
    assert s["mismatch_day"] == ("2026-12-08" if looks == "one on monday" else "2026-12-07")
    assert "Its real result stays unknown" in env.told[-1]
    row = settled_now(env)
    assert row["unknown"] is True and row["net"] == 0.0 and row["stop_as"] == -25_801.75, "a sale and a purchase it never saw"
    assert len(f.places()) == 3


def test_an_agreement_seen_before_an_order_of_unknown_fate_says_nothing_about_afterwards(env):
    f = stuck_with_a_sold_call(env)
    env.clock.to(at(FRI, 15, 7))
    assert LP.reconcile()["ok"] is True and env.s()["agree_seen"]
    f.hide_s = 10 ** 9
    f.plan[(SC, "BUY")] = ["ghost:ReadTimeout"]                    # the next try: the answer is lost, yet it traded
    env.clock.to(at(FRI, 15, 10))
    assert LP.tick() == {"worked": [(RID, "needs_attention")]} and f.held() == {WC: 65, WP: 65}
    env.clock.to(at(MON, 9, 15))
    LP.tick()                                                       # the day ended: the pilot's hands are off
    s = env.s()
    assert s["hands_off"] is True and "agree_seen" not in s
    f.fail["positions"] = -1                                        # and the broker's positions cannot be read any more
    env.closes[EXP] = [26_000.0] * 30
    for t in (at(MON, 9, 17), at(EXP, 9, 17), at(EXP, 15, 45)):
        env.clock.to(t)
        LP.reconcile()
    assert LP.settle_due() == [RID] and env.state()["trades"][0]["unknown"] is True and f.violations == []


def test_an_unfinished_structure_is_valued_leg_by_leg_at_what_each_leg_really_holds(env):
    stuck_with_a_sold_call(env)
    env.clock.to(at(FRI, 15, 29, 30))
    LP.minute()                                                    # handed over, and the broker shows what the records say
    assert env.s()["hands_off"] is True and env.s()["agree_seen"] == "2026-12-04T15:29:30+05:30"
    env.closes[EXP] = [25_300.0] * 30                              # the put that was never sold would be 300 in the money
    env.clock.to(at(EXP, 15, 45))
    assert LP.settle_due() == [RID]
    row = env.state()["trades"][0]
    assert row["S"] == 25_300.0 and row["gross"] == round((12.0 - 3.1 - 5.15) * 65, 2) == 243.75 and "unknown" not in row


def test_an_unfinished_structure_that_was_never_compared_with_the_broker_is_booked_as_unknown(env):
    stuck_with_a_sold_call(env)
    env.closes[EXP] = [25_300.0] * 30
    env.clock.to(at(WED, 9, 15))                                    # the app was down from the entry to after the expiry
    assert LP.settle_due() == [RID]
    row = env.state()["trades"][0]
    assert (row["unknown"], row["net"], row["stop_as"]) == (True, 0.0, -25_801.75)
    assert "the result is unknown (see the broker's contract notes)" in row["note"]


def test_after_the_purchases_the_total_loss_budget_is_checked_again_too(env):
    f = env.fake
    put(env, trades=[{"day": "2026-11-27", "net": -24_150.0}])     # Rs 25,850 is left of the total limit
    f.when["quotes"] = [None, lambda: f.book.update({SC: [9.0, 9.2]})]
    out = env.entry()
    assert out["status"] == "aborted", out
    assert "worst loss Rs 25,971 above the limit Rs 25,850 after the purchases" in out["reason"], out["reason"]
    assert f.held() == {} and f.violations == [] and [p.side for p in f.places()] == ["BUY", "BUY", "SELL", "SELL"]


# ── an expiry the exchange moved, contracts that left the list, an expiry day without a session ───────────────────────
def test_an_expiry_day_without_a_session_is_the_last_session_before_it():
    assert LP._expiry_day(structure(expiry="2026-12-08")) == EXP
    assert LP._expiry_day(structure(expiry="2026-12-05")) == FRI and LP._expiry_day(structure(expiry="2026-12-06")) == FRI
    assert LP._expiry_day(structure(expiry="2026-12-25")) == date(2026, 12, 24), "Christmas"


def test_an_expiry_the_exchange_moved_is_taken_from_the_brokers_contract_list(env):
    f = env.fake
    assert env.entry()["status"] == "open"
    env.told.clear()
    f.listing = {s: MON.isoformat() for s in (SC, SP, WC, WP)}     # Tuesday became a holiday: the contracts end on Monday
    env.clock.to(at(FRI, 15, 7))
    out = LP.watch()
    assert len(out["said"]) == 1 and env.told == out["said"]
    assert "gives 2026-12-07 as the expiry of its contracts; on file was 2026-12-08" in out["said"][0]
    s = env.s()
    assert (s["expiry"], s["expiry_was"], s["watched"]) == ("2026-12-07", "2026-12-08", "2026-12-04")
    assert s["margin_looked"] == "2026-12-04 for 2026-12-07", "Friday is now the session before the expiry"
    assert LP._expiry_day(s) == MON
    env.closes[MON] = [26_000.0] * 30
    env.clock.to(at(MON, 15, 44))
    assert LP.settle_due() == []
    env.clock.to(at(MON, 15, 45))
    assert LP.settle_due() == [RID] and env.state()["trades"][0]["S"] == 26_000.0 and env.s()["status"] == "settled"
    assert len(f.places()) == 4


def test_contracts_that_left_the_brokers_list_are_said_and_never_taken_for_a_hand_close(env):
    f = env.fake
    assert env.entry()["status"] == "open"
    env.told.clear()
    f.listing = {s: EXP.isoformat() for s in (SC, SP, WC)}        # one of the four is no longer listed under its name
    env.clock.to(at(MON, 9, 20))
    out = LP.watch()
    assert len(out["said"]) == 1
    assert f"1 of its contracts are no longer in the broker's contract list under their names ({WP})" in out["said"][0]
    assert env.s()["unlisted"] == "2026-12-07" and env.s()["expiry"] == "2026-12-08"
    env.clock.to(at(MON, 9, 21))
    assert LP.watch() == {"said": []}, "said once"
    f.frozen_pos = {}                                               # the broker shows nothing under the old names
    for t in (at(MON, 9, 22), at(MON, 9, 27), at(MON, 9, 32)):
        env.clock.to(t)
        assert LP.reconcile()["ok"] is False
    s = env.s()
    assert s["status"] == "open" and "gone_seen" not in s and env.state()["trades"] == [], "not 'closed by the owner'"
    assert sum("differ from the app's records" in t for t in env.told) == 1
    env.clock.to(at(EXP, 9, 20))                                    # still not listed the next day: not said again
    assert LP.watch() == {"said": []} and env.s()["unlisted"] == "2026-12-07"
    env.closes[EXP] = [26_000.0] * 30
    env.clock.to(at(EXP, 15, 45))
    assert LP.settle_due() == [RID]
    row = env.state()["trades"][0]
    assert row["gross"] == 1_153.75 and "unknown" not in row and len(f.places()) == 4
    assert row["note"] == "the broker's positions differed from the app's records: check the contract note"


def test_a_contract_list_that_is_not_there_teaches_nothing_and_is_asked_for_again(env):
    f = env.fake
    assert env.entry()["status"] == "open"
    env.told.clear()
    f.listing = {}                                                  # the broker's list is empty today
    env.clock.to(at(FRI, 15, 7))
    assert LP.watch() == {"said": []}
    s = env.s()
    assert "watched" not in s and "unlisted" not in s and s["expiry"] == "2026-12-08" and s["watch_tries"] == 1
    assert s["watch_at"] == "2026-12-04T15:08:00+05:30"
    f.listing = None
    f.fail["listed"] = 1                                            # ... and the next request for it fails
    env.clock.to(at(FRI, 15, 8))
    assert LP.watch() == {"said": []} and env.s()["watch_at"] == "2026-12-04T15:10:00+05:30"
    env.clock.to(at(FRI, 15, 9))
    n = len(f.log)
    assert LP.watch() == {"said": []} and len(f.log) == n, "not before it is due"
    env.clock.to(at(FRI, 15, 10))
    assert LP.watch() == {"said": []} and env.s()["watched"] == "2026-12-04" and env.told == []


def test_an_expiry_day_that_had_no_session_is_settled_at_the_last_session_before_it(env):
    assert env.entry()["status"] == "open"
    env.told.clear()
    env.closes[MON] = [26_000.0] * 30                               # Tuesday had no session; the app's calendar did not know
    env.clock.to(at(EXP, 15, 45))
    assert LP.settle_due() == [] and env.told == []
    env.clock.to(at(WED, 9, 19, 59))
    assert LP.settle_due() == [] and env.told == [], "nothing is said before 09:20"
    env.clock.to(at(WED, 9, 20))
    assert LP.settle_due() == [] and len(env.told) == 1
    assert "its expiry (2026-12-08) has passed and the app has no settlement level yet" in env.told[0]
    env.clock.to(at(WED, 15, 44, 59))
    assert LP.settle_due() == [] and len(env.told) == 1, "said once a day"
    env.clock.to(at(WED, 15, 45))
    assert LP.settle_due() == [], "no later session has prices either: the price service may be out of reach"
    env.closes[WED] = [26_100.0] * 30
    assert LP.settle_due() == [RID]
    row, s = env.state()["trades"][0], env.s()
    assert row["S"] == 26_000.0 and s["level_day"] == "2026-12-07" and row["gross"] == 1_153.75
    assert row["note"] == "the expiry day had no session: settled at the level of 2026-12-07, the last session before it"
    assert "SETTLED at 26000.00" in env.told[-1] and "the expiry day had no session" in env.told[-1]


# ── the owner trades the pilot's contracts by hand (second review, 30 Dec 2026) ──────────────────────────────────────
def cash(f):
    """Rs received minus paid over every trade the made-up broker really made, the owner's included; no charges."""
    return round(sum((1 if t["side"] == "SELL" else -1) * t["qty"] * t["price"] for t in f.trades_), 2)


def run_minutes(env, start, end, hand=None):
    """The scheduler's job: `live_pilot.minute` at second 30 of every minute; `hand(t)` is the owner, before each run."""
    t = start
    while t <= end:
        if hand:
            hand(t)
        if t > env.clock.t:
            env.clock.to(t)
        LP.minute(env.clock.t)
        t += timedelta(minutes=1)


def to_expiry(env, hand=None, level=26_000.0):
    """Every minute job from the entry to the end of the expiry day."""
    run_minutes(env, at(FRI, 15, 1, 30), at(FRI, 15, 59, 30), hand)
    run_minutes(env, at(MON, 9, 0, 30), at(MON, 15, 59, 30), hand)
    env.closes[EXP] = [level] * 30
    run_minutes(env, at(EXP, 9, 0, 30), at(EXP, 15, 59, 30), hand)


def once_after(env, when, what):
    """A hand for `run_minutes`: `what()` once, at `when`, before the first minute job after it."""
    done = []

    def hand(t):
        if not done and t > when:
            done.append(1)
            env.clock.to(when)
            what()
    return hand


def bought_options_only(env, wc_rests=3, wp_rests=3):
    """An entry that stops after the two purchases, and whose first way out cannot sell them."""
    f = env.fake
    f.plan[(SC, "SELL")] = ["reject"]
    f.plan[(WC, "SELL")] = ["rest"] * wc_rests
    f.plan[(WP, "SELL")] = ["rest"] * wp_rests
    assert env.entry()["status"] == "needs_attention" and f.held() == {WC: 65, WP: 65} and f.violations == []
    env.clock.sleep(61)
    return f


def orders_since(f, n):
    return [(c[1], c[2]) for c in f.log[n:] if c[0] == "place"]


@pytest.mark.parametrize("when", ["while the pilot's first order is on its way", "while its first order rests"])
def test_a_hand_sale_between_two_orders_of_a_way_out_is_seen_before_the_second(env, when):
    """The pilot wants to sell both bought options. The owner sells the put by hand after the pilot's look at the
    broker and before its second order: that order would sell a put the account no longer holds."""
    f = bought_options_only(env, wc_rests=3 if "way" in when else 4)
    n = len(f.log)
    sale = lambda: f.by_hand(WP, "SELL", 65, f.book[WP][0])          # noqa: E731
    if "way" in when:
        f.when["place"] = [sale]
    else:
        f.when["order"] = [None] * 12 + [sale]                      # twelve seconds into the 20 the order rests
    assert LP.tick() == {"worked": [(RID, "needs_attention")]}
    assert orders_since(f, n) == [(WC, "SELL")], "one look for each order: the second is never sent"
    assert f.violations == [] and f.held().get(WP, 0) == 0
    assert "the broker's positions differ from the app's records" in env.s()["attention"] and WP in env.s()["attention"]
    assert "nothing is sent" in env.s()["attention"]


def test_the_cover_sold_by_hand_during_an_entry_stops_it_before_the_sale_it_covers(env):
    f = env.fake
    f.when["place"] = [None, None, lambda: f.by_hand(WP, "SELL", 65, f.book[WP][0])]    # while the call is being sold
    out = env.entry()
    assert out["status"] == "needs_attention" and "before a sale the broker's positions differed" in out["reason"]
    assert orders_since(f, 0) == [(WC, "BUY"), (WP, "BUY"), (SC, "SELL")], "the put is never sold"
    assert f.violations == [] and f.held() == {WC: 65, SC: -65}
    to_expiry(env)
    row = env.state()["trades"][0]
    assert env.s()["hands_off"] is True and len(f.places()) == 3, "handed over at 15:29, never traded again"
    assert "unknown" not in row and row["outside_trades"] == 1 and row["gross"] == cash(f) == 568.75


def test_an_option_the_owner_bought_back_is_not_bought_back_again(env):
    f = env.fake
    f.plan[(SP, "SELL")] = ["part:20"]
    f.plan[(SC, "BUY")] = ["rest"] * 3
    f.plan[(SP, "BUY")] = ["rest"] * 3
    assert env.entry()["status"] == "needs_attention" and f.held() == {WC: 65, WP: 65, SC: -65, SP: -20}
    env.clock.sleep(61)
    n = len(f.log)
    f.when["place"] = [lambda: f.by_hand(SP, "BUY", 20, f.book[SP][1])]    # while the pilot buys the call back
    LP.tick()
    assert orders_since(f, n) == [(SC, "BUY")] and f.held().get(SP, 0) == 0, "no bought option nobody asked for"
    assert SP in env.s()["attention"] and f.violations == []


@pytest.mark.parametrize("ends", ["rest", "late"])
def test_an_order_already_at_the_exchange_cannot_be_taken_back(env, ends):
    """THE LIMIT of every look: the pilot's sale of a bought option rests at the exchange and the owner sells the same
    option by hand. If the pilot's order still fills ("late": the cancel came too late) the account is short an option
    nobody covers. No look can prevent that - hence the owner's rule for the entry day (15:00 to the pilot's last
    message: hands off these four contracts) - but it is said at once and the pilot sends nothing more."""
    f = bought_options_only(env)
    f.plan[(WC, "SELL")] = [ends]
    n = len(f.log)
    f.when["order"] = [None] * 5 + [lambda: f.by_hand(WC, "SELL", 65, f.book[WC][0])]
    LP.tick()
    assert orders_since(f, n) == [(WC, "SELL")] and "the broker's positions differ" in env.s()["attention"]
    if ends == "rest":
        assert f.violations == [] and f.held() == {WP: 65}
    else:
        assert f.held() == {WC: -65, WP: 65} and any("a bare sold CE" in v for v in f.violations)
        assert "AN OPTION SOLD IS WITHOUT ITS BOUGHT ONE (CE)" in env.told[-1] and "NOW" in env.told[-1]
        for _ in range(3):
            env.clock.sleep(300)
            LP.tick()
        assert orders_since(f, n) == [(WC, "SELL")], "it does not try to repair what it cannot see whole"


def test_a_sold_option_the_owner_buys_back_dearly_is_in_the_booked_result(env):
    """Before the second review this was booked as a profit of about Rs 1,050 while the account had lost Rs 8,600, and
    the loss stops counted the profit."""
    f = env.fake
    assert env.entry()["status"] == "open"

    def dear():
        f.book[SC] = [149.0, 150.0]
        f.by_hand(SC, "BUY", 65, 150.0)
    to_expiry(env, once_after(env, at(MON, 11, 0), dear))
    st = env.state()
    row = st["trades"][0]
    assert row["kind"] == "settled" and "unknown" not in row and row["outside_trades"] == 1
    assert row["gross"] == cash(f) == round(1_153.75 - 150 * 65, 2) == -8_596.25 and row["net"] == -8_722.13
    assert row["note"] == "trades made outside the app are counted in it: check the contract note"
    assert LP.loss_room(st) == round(50_000 + row["net"], 2), "and the loss stops count the loss"
    assert len(f.places()) == 4


def test_an_unfinished_structure_the_owner_finished_by_hand_is_booked_with_the_hand_trade(env):
    f = stuck_with_a_sold_call(env)
    f.book[SC] = [59.0, 60.0]
    f.by_hand(SC, "BUY", 65, 60.0)
    n = len(f.places())
    to_expiry(env)
    row = env.state()["trades"][0]
    assert "unknown" not in row and row["outside_trades"] == 1 and row["gross"] == cash(f) == -3_656.25
    assert "was not a finished structure at its expiry" in row["note"] and len(f.places()) == n and f.violations == []


def test_a_purchase_the_app_never_saw_and_its_sale_by_hand_are_booked_when_nothing_is_left(env):
    f = env.fake
    f.hide_s = 10 ** 9
    f.plan[(WC, "BUY")] = ["ghost:ReadTimeout"]                    # no answer, never under its tag - but it traded
    assert env.entry()["status"] == "needs_attention" and f.held() == {WC: 65}
    run_minutes(env, at(FRI, 15, 1, 30), at(FRI, 15, 59, 30))
    run_minutes(env, at(MON, 9, 0, 30), at(MON, 9, 17, 30))
    assert env.s()["hands_off"] is True and env.state()["trades"] == []
    f.book[WC] = [0.5, 0.6]
    f.by_hand(WC, "SELL", 65, 0.5)                                  # the owner sells it for less than it cost
    run_minutes(env, at(MON, 9, 18, 30), at(MON, 9, 40, 30))
    st = env.state()
    row = st["trades"][0]
    assert env.s()["status"] == "aborted" and row["kind"] == "aborted" and "unknown" not in row
    assert row["outside_trades"] == 2 and row["gross"] == cash(f) == round((0.5 - 3.1) * 65, 2) == -169.0
    assert LP.loss_room(st) == round(50_000 + row["net"], 2) and len(f.places()) == 1


@pytest.mark.parametrize("day,hms", [(FRI, (15, 20)), (FRI, (15, 23)), (MON, (11, 0)), (MON, (15, 17, 45)),
                                     (MON, (15, 22, 15)), (MON, (15, 22, 45)), (MON, (15, 25)), (MON, (15, 29)),
                                     (MON, (15, 52)), (EXP, (15, 20)), (EXP, (15, 22, 15)), (EXP, (15, 22, 45)),
                                     (EXP, (15, 24)), (EXP, (15, 29, 50))])
def test_whenever_the_owner_closes_the_condor_the_booked_result_is_the_accounts(env, day, hms):
    """Before the second review a hand close after 15:22 was booked as unknown (Friday, Monday) or as if the condor had
    been held to the end (expiry day: a known profit of about Rs 1,050 for a loss)."""
    f = env.fake
    assert env.entry()["status"] == "open"
    to_expiry(env, once_after(env, at(day, *hms), f.close_by_hand))
    rows = env.state()["trades"]
    assert env.s()["status"] == "closed_outside" and len(rows) == 1 and "unknown" not in rows[0]
    assert rows[0]["outside_trades"] == 4 and rows[0]["gross"] == cash(f) == -45.5 and len(f.places()) == 4


def test_a_hand_close_minutes_before_the_expiry_at_a_loss_is_booked_as_that_loss(env):
    f = env.fake
    assert env.entry()["status"] == "open"

    def close():
        f.book[SC] = [39.0, 40.0]
        f.book[SP], f.book[WC], f.book[WP] = [0.05, 0.1], [0.05, 0.1], [0.05, 0.1]
        f.close_by_hand()
    to_expiry(env, once_after(env, at(EXP, 15, 24), close), level=26_380.0)
    row = env.state()["trades"][0]
    assert row["kind"] == "closed_outside" and "unknown" not in row and row["gross"] == cash(f) == -1_446.25


def test_a_sold_option_is_not_bought_back_for_more_than_it_can_lose_behind_its_cover(env):
    f = stuck_with_a_sold_call(env)
    s = env.s()
    call = next(leg for leg in s["legs"] if leg["symbol"] == SC)
    assert LP._buy_back_cap(s, call) == 400.0, "26400 sold, 26800 bought: held to the expiry the pair loses 400 at most"
    assert LP._buy_back_cap(s, next(leg for leg in s["legs"] if leg["symbol"] == WC)) == 0.0, "not an option sold"
    f.book[SC] = [450.0, 455.0]                                     # a fast market
    env.clock.sleep(61)
    n = len(f.log)
    assert LP.tick() == {"worked": [(RID, "needs_attention")]}
    assert orders_since(f, n) == [] and f.held() == {SC: -65, WC: 65, WP: 65} and f.violations == []
    assert "costs Rs 455.00 a unit to buy back; held to its expiry it can lose no more than Rs 400.00" in env.s()["attention"]
    assert "the bought options stay as its cover" in env.s()["attention"]
    f.book[SC] = [398.0, 399.0]
    env.clock.sleep(200)
    n = len(f.log)
    assert LP.tick() == {"worked": [(RID, "aborted")]} and f.held() == {}
    bought = [c for c in f.log[n:] if c[0] == "place" and c[1] == SC]
    assert len(bought) == 1 and bought[0][4] <= 400.0, "and never at a limit above it"


def test_trades_without_a_trade_number_are_counted_once_however_often_they_are_read(env):
    f = env.fake
    f.tids = False                                                  # the broker's rows carry no trade number
    assert env.entry()["status"] == "open"
    f.by_hand(WC, "SELL", 65, 3.0)
    for mm in (7, 12):
        env.clock.to(at(FRI, 15, mm))
        assert LP.reconcile()["ok"] is True and len(env.s()["outside"]) == 1
    for side, px in (("BUY", 3.1), ("SELL", 3.0), ("BUY", 3.1)):   # the same two trades once more: other orders
        f.by_hand(WC, side, 65, px)
    for mm in (17, 22):
        env.clock.to(at(FRI, 15, mm))
        assert LP.reconcile()["ok"] is True and len(env.s()["outside"]) == 4
    assert all("tid" not in t for t in env.s()["outside"])
    row = settled_now(env)
    assert "unknown" not in row and row["outside_trades"] == 4 and row["gross"] == round(1_153.75 - 2 * 0.1 * 65, 2)


@pytest.mark.parametrize("seed", range(0, 400, 7))
def test_in_the_made_up_stories_the_pilot_looks_at_the_broker_before_every_order(env, seed):
    play(env, seed)
    f, last = env.fake, 0
    for i, c in enumerate(f.log):
        if c[0] == "place":
            assert "positions" in [x[0] for x in f.log[last + 1:i]], (seed, [x[0] for x in f.log[max(0, i - 10):i + 1]])
            last = i


def test_a_session_whose_end_the_app_did_not_watch_is_named_in_the_booked_result(env):
    """The app was down from Friday 15:07 to Monday. A sale and its buy-back by hand on Friday afternoon left the
    positions as they were and Friday's trade list is gone: the app cannot count them, and says which stretch."""
    f = env.fake
    assert env.entry()["status"] == "open"
    env.clock.to(at(FRI, 15, 7))
    assert LP.reconcile()["ok"] is True and "unwatched" not in env.s()
    f.by_hand(SP, "BUY", 65, 20.0)
    f.by_hand(SP, "SELL", 65, 16.0)                                # a loss of Rs 260 the app never sees
    for mm in (17, 22):
        env.clock.to(at(MON, 9, mm))
        assert LP.reconcile() == {"ok": True, "diffs": [], "checked": 1}
    s = env.s()
    assert s["unwatched"] == ["2026-12-04 15:07"] and not s.get("outside") and "mismatch_day" not in s
    assert any("not compared with the broker from 2026-12-04 15:07" in e["msg"] for e in env.state()["events"])
    row = settled_now(env)
    assert row["unwatched"] == ["2026-12-04 15:07", "2026-12-07 09:22"], "Monday's close was not watched either"
    assert "unknown" not in row and row["gross"] == 1_153.75
    assert cash(f) == round(1_153.75 - 260, 2), "the known limit: the contract note is the truth"


def test_a_structure_watched_to_the_end_of_every_session_has_no_unwatched_stretch(env):
    assert env.entry()["status"] == "open"
    to_expiry(env)
    row = env.state()["trades"][0]
    assert "unwatched" not in env.s() and "unwatched" not in row and row["gross"] == 1_153.75


# ── the third review (30 Dec 2026): what a booked result may rest on ─────────────────────────────────────────────────
def dear_call(f):
    f.book[SC] = [149.0, 150.0]
    f.by_hand(SC, "BUY", 65, 150.0)


@pytest.mark.parametrize("how", ["app down until 15:50", "positions unreadable from 15:10", "app down all day"])
def test_a_hand_trade_on_the_expiry_day_that_no_comparison_saw_is_never_booked_as_a_known_profit(env, how):
    f = env.fake
    assert env.entry()["status"] == "open"
    run_minutes(env, at(FRI, 15, 1, 30), at(FRI, 15, 59, 30))
    run_minutes(env, at(MON, 9, 0, 30), at(MON, 15, 59, 30))
    env.closes[EXP] = [26_000.0] * 30
    if how == "app down until 15:50":
        env.clock.to(at(EXP, 11, 0))
        dear_call(f)
        run_minutes(env, at(EXP, 15, 50, 30), at(EXP, 15, 59, 30))
    elif how == "positions unreadable from 15:10":
        def hand(t):
            if t > at(EXP, 15, 10) and not f.fail.get("positions"):
                dear_call(f)
                f.fail["positions"] = -1
        run_minutes(env, at(EXP, 9, 0, 30), at(EXP, 15, 59, 30), hand)
        f.fail.clear()
        run_minutes(env, at(WED, 9, 0, 30), at(WED, 9, 20, 30))
    else:
        env.clock.to(at(EXP, 11, 0))
        dear_call(f)
        run_minutes(env, at(WED, 9, 0, 30), at(WED, 9, 20, 30))
    st = env.state()
    row = st["trades"][0]
    assert cash(f) == -8_596.25
    if how == "app down until 15:50":                              # the look before the booking finds the trade
        assert "unknown" not in row and row["gross"] == cash(f) and row["outside_trades"] == 1
    else:                                                           # nobody looked after the close: not known
        assert row["unknown"] is True and row["net"] == 0.0 and row["stop_as"] <= -25_801.75
        assert "after the close of its last session" in row["note"]
        assert LP.loss_room(st) <= 50_000 - 25_801.75


def test_a_look_that_could_not_read_the_trades_does_not_count_as_watching(env):
    f = env.fake
    assert env.entry()["status"] == "open"

    def hand(t):
        if t > at(FRI, 15, 10) and not f.fail.get("trades"):
            f.fail["trades"] = -1                                   # the trade list stops answering, positions go on
            f.by_hand(SP, "BUY", 65, 20.0)
            f.by_hand(SP, "SELL", 65, 16.0)
    run_minutes(env, at(FRI, 15, 1, 30), at(FRI, 15, 59, 30), hand)
    f.fail.clear()
    run_minutes(env, at(MON, 9, 0, 30), at(MON, 15, 59, 30))
    env.closes[EXP] = [26_000.0] * 30
    run_minutes(env, at(EXP, 9, 0, 30), at(EXP, 15, 59, 30))
    row = env.state()["trades"][0]
    assert row["unwatched"] == ["2026-12-04 15:07"], "from the last look that read the trades to that day's end"


def test_positions_that_lag_after_the_last_fill_leave_no_doubt_about_an_earlier_day(env):
    f = env.fake
    f.when["place"] = [None, None, None, lambda: setattr(f, "pos_lag", 100)]    # the last fill shows 100 s late
    assert env.entry()["status"] == "open" and "agree_seen" not in env.s()
    to_expiry(env)
    row = env.state()["trades"][0]
    assert "mismatch_day" not in env.s() and "unknown" not in row and row["gross"] == 1_153.75


def test_a_trade_of_the_same_day_made_before_the_entry_is_not_the_structures(env):
    f = env.fake
    f.by_hand(WP, "BUY", 65, 5.0)                                   # the owner's own round trip in the morning
    f.by_hand(WP, "SELL", 65, 6.0)
    assert env.entry()["status"] == "open" and len(env.s()["trades_before"]) == 2
    to_expiry(env)
    row = env.state()["trades"][0]
    assert not env.s().get("outside") and "outside_trades" not in row and "unknown" not in row
    assert row["gross"] == 1_153.75 and not any("not among the orders" in t for t in env.told)


def test_without_the_brokers_trade_list_no_entry_starts(env):
    f = env.fake
    f.fail["trades"] = -1
    out = env.entry()
    assert out["status"] == "skipped" and out["reason"].startswith("trades_unknown") and f.places() == []


def test_a_way_out_that_ends_after_a_hand_round_trip_books_it(env):
    f = bought_options_only(env, wc_rests=3, wp_rests=3)
    f.by_hand(WC, "SELL", 65, 3.0)
    f.by_hand(WC, "BUY", 65, 9.0)                                   # a loss of Rs 390 by hand, positions as before
    assert LP.tick() == {"worked": [(RID, "aborted")]} and f.held() == {}
    row = env.state()["trades"][0]
    assert row["kind"] == "aborted" and row["outside_trades"] == 2 and row["gross"] == cash(f)


def test_the_pilot_repeats_no_paper_rule_with_a_loss_limit(env, monkeypatch):
    """The pilot holds to expiry and has no loss limit: while the paper condor's limit is on, it opens nothing."""
    from config import settings as S
    assert LP.gate("opt_wcfri", at(FRI, 15, 0, 5)) is None
    monkeypatch.setattr(LP, "_agent", REAL_AGENT)                       # the app's own agent reads the setting
    assert LP.gate("opt_wcfri", at(FRI, 15, 0, 5)) is None
    prev = S.validated_wcfri_stop_credit
    S.validated_wcfri_stop_credit = 3.0
    try:
        assert LP.gate("opt_wcfri", at(FRI, 15, 0, 5)) == "loss_limit"
        monkeypatch.setattr(S, "live_pilot_stop", True)                 # the owner's switch: the stop is repeated too
        assert LP.gate("opt_wcfri", at(FRI, 15, 0, 5)) is None
        monkeypatch.setattr(S, "live_pilot_stop", False)
    finally:
        S.validated_wcfri_stop_credit = prev
    assert LP.gate("opt_wcfri", at(FRI, 15, 0, 5)) is None


# ── the loss limit (LIVE_PILOT_STOP, off by default) ──────────────────────────────────────────────────────────────────
def with_limit(env, monkeypatch, x=3.0):
    """The paper condor was opened with a loss limit, the owner's switch is on, and the real one is open."""
    monkeypatch.setattr(settings, "live_pilot_stop", True)
    env.paper.structures[GID]["stop_x"] = x
    assert env.entry()["status"] == "open" and env.s()["stop_x"] == x
    return env.fake


def paper_stops(env):
    env.paper.structures[GID].update(status="stopped", stopped_at="2026-12-07T11:02:45")


def test_the_loss_limit_is_off_by_default_and_a_limited_paper_condor_is_then_not_repeated(env):
    assert Settings().live_pilot_stop is False and LP.status()["stop"] is False
    env.paper.structures[GID]["stop_x"] = 3.0
    out = env.entry()
    assert out["status"] == "skipped" and out["reason"] == "loss_limit" and env.fake.places() == []


def test_a_real_condor_is_closed_the_minute_its_paper_condor_is_stopped(env, monkeypatch):
    f = with_limit(env, monkeypatch)
    run_minutes(env, at(FRI, 15, 1, 30), at(FRI, 15, 59, 30))
    run_minutes(env, at(MON, 9, 0, 30), at(MON, 11, 2, 30))
    assert len(f.places()) == 4 and env.s()["status"] == "open", "nothing is sent while the paper structure is open"
    f.book.update({SC: [150.0, 152.0], WC: [40.0, 41.0], SP: [0.5, 0.6], WP: [0.1, 0.2]})    # the market ran up
    paper_stops(env)
    n, told = len(f.log), len(env.told)
    env.clock.to(at(MON, 11, 3, 30))
    assert LP.minute()["tick"] == {"worked": [[RID, "stopped"]]}
    assert [(a[-7:], b) for a, b in orders_since(f, n)] == [
        ("25600PE", "BUY"), ("26400CE", "BUY"), ("26800CE", "SELL"), ("25200PE", "SELL")], "sold first, the cheap one"
    assert f.held() == {} and f.violations == []
    s, row = env.s(), env.state()["trades"][0]
    assert s["status"] == "stopped" and s["stop"]["day"] == "2026-12-07" and s["stop"]["x"] == 3.0
    assert row["kind"] == "stopped" and "unknown" not in row and row["gross"] == cash(f) < 0
    assert "LOSS LIMIT REACHED" in env.told[told] and "Do NOT trade these contracts yourself" in env.told[told]
    assert "STOPPED" in env.told[-1] and "No real position is left" in env.told[-1] and "Estimated real result" in env.told[-1]
    env.closes[EXP] = [26_000.0] * 30
    run_minutes(env, at(MON, 11, 4, 30), at(MON, 15, 59, 30))
    run_minutes(env, at(EXP, 9, 0, 30), at(EXP, 15, 59, 30))
    assert len(f.places()) == 8 and len(env.state()["trades"]) == 1, "nothing more is sent or booked"
    assert LP.gate("opt_wcfri", at(date(2026, 12, 11), 15, 0, 5)) is None, "the next Friday can open again"


def test_a_real_condor_opened_without_a_limit_is_never_closed_by_the_pilot(env, monkeypatch):
    f = env.fake
    assert env.entry()["status"] == "open" and "stop_x" not in env.s()
    monkeypatch.setattr(settings, "live_pilot_stop", True)
    env.paper.structures[GID]["stop_x"] = 3.0                       # whatever is switched on later
    paper_stops(env)
    env.clock.to(at(MON, 11, 3, 30))
    assert LP.tick() == {"worked": []} and len(f.places()) == 4 and env.s()["status"] == "open"


def test_a_stop_never_loses_more_than_the_worst_loss_on_file(env, monkeypatch):
    """The market ran up, the cheap option sold cannot be bought back, and then the market falls through the other side.
    Buying the dear one back first would have lost its price AND the whole put pair."""
    f = with_limit(env, monkeypatch)
    worst = env.s()["worst_partial"]
    f.book.update({SC: [150.0, 152.0], WC: [40.0, 41.0], SP: [0.5, 0.6], WP: [0.1, 0.2]})
    paper_stops(env)
    f.plan[(SP, "BUY")] = ["rest"] * 99
    env.clock.to(at(MON, 11, 3, 30))
    assert LP.tick() == {"worked": [(RID, "needs_attention")]}
    assert f.held() == {SC: -65, SP: -65, WC: 65, WP: 65} and f.violations == [], "the condor stays whole"
    assert "while the other option sold is still held" in env.s()["attention"]
    assert "today it never trades this" in env.told[-1] and "entry given up" not in env.told[-1]
    env.clock.to(at(MON, 12, 0, 30))
    assert env.s().get("hands_off") is None, "it is still the day of the stop: the pilot keeps trying"
    run_minutes(env, at(MON, 12, 0, 30), at(MON, 15, 59, 30))
    s = env.s()
    assert s["hands_off"] is True and "the day its loss limit was reached is over" in s["attention"]
    assert "NEEDS YOU" in env.told[-1] and f.held() == {SC: -65, SP: -65, WC: 65, WP: 65}
    assert not any(p.symbol == SC for p in f.places()[4:]), "the dear one was never bought back first"
    n = len(f.places())
    env.closes[EXP] = [25_000.0] * 30
    run_minutes(env, at(EXP, 9, 0, 30), at(EXP, 15, 59, 30))
    row = env.state()["trades"][0]
    assert len(f.places()) == n and row["kind"] == "settled" and -row["net"] <= worst


def test_the_most_paid_for_an_option_sold_while_the_other_is_still_held(env, monkeypatch):
    with_limit(env, monkeypatch)
    s = env.s()
    call, put = (next(leg for leg in s["legs"] if leg["symbol"] == k) for k in (SC, SP))
    low = round((s["worst_partial"] + 1_153.75 - 400 * 65) / 65 - 0.025, 1)     # what the rest can still lose is kept back
    assert LP._buy_back_cap(s, call) == LP._buy_back_cap(s, put) == low < 20
    put["orders"].append({"side": "BUY", "qty": 65, "filled": 65, "avg": 0.6, "status": "COMPLETE", "purpose": "unwind"})
    assert LP._buy_back_cap(s, call) == 400.0, "no other option sold: the distance between its own two strikes"
    assert LP._settle_low([("CE", 26_400.0, -65), ("CE", 26_800.0, 65), ("PE", 25_200.0, 65)]) == -26_000.0
    assert LP._settle_low([("CE", 26_400.0, -65)]) == -math.inf and LP._settle_low([("PE", 25_200.0, 65)]) == 0.0


def test_a_stop_starts_only_while_the_pilot_and_its_loss_limit_are_switched_on(env, monkeypatch):
    f = with_limit(env, monkeypatch)
    paper_stops(env)
    told = len(env.told)
    for k in ("live_pilot_enabled", "live_pilot_stop"):
        monkeypatch.setattr(settings, k, False)
        for m in (3, 4):
            env.clock.to(at(MON, 11, m, 30) if k.endswith("enabled") else at(MON, 11, m + 2, 30))
            assert LP.tick() == {"worked": []} and len(f.places()) == 4 and env.s()["status"] == "open"
        monkeypatch.setattr(settings, k, True)
    assert len(env.told) == told + 1 and "NOT closed" in env.told[-1], "said once a day"
    env.clock.to(at(MON, 11, 8, 30))
    assert LP.tick() == {"worked": [(RID, "stopped")]} and f.held() == {}


def test_a_stop_goes_on_after_the_process_died_right_after_it_began(env, monkeypatch):
    f = with_limit(env, monkeypatch)
    paper_stops(env)

    def tell(text):
        env.told.append(text)
        if "LOSS LIMIT REACHED" in text:
            raise Crash()
    monkeypatch.setattr(LP, "_tell", tell)
    env.clock.to(at(MON, 11, 3, 30))
    with pytest.raises(Crash):
        LP.tick()
    assert env.s()["status"] == "unwinding" and len(f.places()) == 4
    monkeypatch.setattr(LP, "_tell", lambda text: env.told.append(text))
    env.clock.to(at(MON, 11, 4, 30))
    assert LP.tick() == {"worked": [(RID, "stopped")]} and f.held() == {} and f.violations == []
    assert "STOPPED" in env.told[-1]


def test_a_stop_sends_nothing_under_the_kill_switch_or_after_a_hand_trade(env, monkeypatch):
    f = with_limit(env, monkeypatch)
    paper_stops(env)
    f.kill = "KILLED"
    env.clock.to(at(MON, 11, 3, 30))
    assert LP.tick() == {"worked": [(RID, "needs_attention")]} and len(f.places()) == 4
    assert "kill switch" in env.s()["attention"] and f.held() == {WC: 65, WP: 65, SC: -65, SP: -65}


def test_a_condor_the_owner_changed_by_hand_is_not_stopped_by_the_pilot(env, monkeypatch):
    f = with_limit(env, monkeypatch)
    run_minutes(env, at(FRI, 15, 1, 30), at(FRI, 15, 59, 30))
    env.clock.to(at(MON, 10, 0))
    f.by_hand(SC, "BUY", 65, 20.0)                                   # the owner closes one sold option
    run_minutes(env, at(MON, 10, 0, 30), at(MON, 10, 20, 30))
    paper_stops(env)
    run_minutes(env, at(MON, 10, 21, 30), at(MON, 10, 40, 30))
    assert len(f.places()) == 4 and f.violations == [] and "stop" not in env.s()


def test_a_paper_structure_that_cannot_be_read_stops_nothing_and_is_said_once(env, monkeypatch):
    f = with_limit(env, monkeypatch)
    env.paper.structures.clear()
    told = len(env.told)
    monkeypatch.setattr(LP, "_PAPER_MISS", {})
    for m in range(3, 7):
        env.clock.to(at(MON, 11, m, 30))
        assert LP.tick() == {"worked": []} and len(env.told) == told, "a restart: the paper book may not be back yet"
    for m in range(7, 12):
        env.clock.to(at(MON, 11, m, 30))
        assert LP.tick() == {"worked": []}
    assert len(f.places()) == 4 and len(env.told) == told + 1 and "cannot be read" in env.told[-1]
