"""
stratlab/regular_batch22.py - regular batch 22 (27 Dec 2026): regular_batch16's small-company gap rules with the price floor
they were registered with. Research only: nothing here trades.

WHY     regular_batch16 registered "price >= Rs 50" for its section A. Its main() meant to take the unadjusted opening prices
        for that floor from regular_momrot_pit.panel with BAND = 1e9. That value does not switch the split adjustment off, it
        switches it on for EVERY overnight gap (g > 1 / (1 - 1e9) holds for every price), so the number compared with Rs 50 was
        the company's first opening price in the data times its cumulative open-to-close return: by 2026 a median 0.4 % of
        the real price. Found on 27 Dec 2026 by the parity test of the paper agent that was being built from SG_3_8 (the agent
        used the real price, the study had not). Counted before this file was committed, WITHOUT any trade result: of 18,618
        gaps of 3-8 % on the list, the registered floor keeps 14,346 and the floor as run kept 4,210. REGULAR_BATCH16.md's three
        SG rows therefore describe another rule than the one written down; nothing was known about the registered one.
DATA    as regular_batch16: NSE's official equity files 2012-01 .. 2026-12-14 through regular_momrot_pit (vanished companies
        included, renames followed, splits removed), monthly lists from data known then.
PRE-REGISTERED (fixed in this file and committed before any result of these rules was computed; do not tune to results).
        regular_batch16's section A word for word, computed by regular_batch16.run itself with RAWPX = the opening prices as the
        exchange printed them (`raw_opens`, checked at run time against regular_momrot_pit.panel with the adjustment really off):
     SG_3_8      ranks 201-400 by six months' traded value, opening price >= Rs 50: fade a gap of 3-8 % (open / previous close
                 - 1), open -> close, MIS, Rs 1 lakh, 0.15 % slippage a side, at most 10 a day, largest gap first
     SG_3_8_DN   only gap-downs (long)
     SG_8_15_DN  gap-downs of 8-15 %
   => N_STUDY = 3: each is a rule that was never computed before.
JUDGE   as batch 16: raw net; regular_options.judge: DISCOVERY = first 70 %, both halves > 0, PF >= 1.15, >= 150 trades; one FINAL
        look. DSR at N = 351,013 + 3.
ADD     as batch 16: screen; FINAL net > 0, PF >= 1.10; half the years positive; FINAL > 0 with doubled slippage and without its
        3 best trades; daily-net correlation < 0.70 with regular_gap_pit's MID_3_8.
KNOWN LIMITS  as batch 16: circuits are not modelled, an order at the 09:15 auction print is assumed, there are no 1-minute bars
        of these names. The FINAL part of this data was looked at once for the rule batch 16 actually ran: this is the first look
        for the registered rules, but not a look at untouched data.

    cd algotrader_v4
    python -m stratlab.regular_batch22 <dir of bhavcopy zips> <regular_gap_pit report.json> [--out report.json]
"""
from __future__ import annotations

import json
import os
import sys

import numpy as np

from . import regular_batch2 as B2
from . import regular_batch8 as B8
from . import regular_batch14 as B14
from . import regular_batch16 as B16
from . import regular_momrot_pit as P
from . import regular_options as RO

N_LAB = 351013
VARIANTS = ("SG_3_8", "SG_3_8_DN", "SG_8_15_DN")
N_STUDY = len(VARIANTS)
FLOOR = 50.0                                   # regular_batch16.run's own number, for the counts below


def raw_opens(days, rows_of):
    """Opening prices as the exchange printed them, in regular_momrot_pit.panel's company order (its keying: the symbol,
    else the ISIN)."""
    sym, isn, n, cells = {}, {}, 0, []
    for j, d in enumerate(days):
        for s, i, o, c, _pc, _v in rows_of(d):
            if o <= 0 or c <= 0:
                continue
            k = sym.get(s, isn.get(i))
            if k is None:
                k, n = n, n + 1
            sym[s] = isn[i] = k
            cells.append((k, j, o))
    R = np.full((n, len(days)), np.nan)
    for k, j, o in cells:
        R[k, j] = o
    return R


def _panel_open(days, rows_of, band):
    keep, P.BAND = P.BAND, band
    try:
        return P.panel(days, rows_of)[1]
    finally:
        P.BAND = keep


def panel_unadjusted(days, rows_of):
    """regular_momrot_pit.panel's opens with the adjustment really off: a band that no price can leave."""
    return _panel_open(days, rows_of, 1 - 1e-12)


def floor_as_run(days, rows_of):
    """What regular_batch16.main compared with Rs 50 (its own call): not a price."""
    return _panel_open(days, rows_of, 1e9)


def run(days, names, O, C, V, R):
    """{variant: trades}: regular_batch16.run's section A with the printed opening price R as the floor's price."""
    keep, B16.RAWPX = B16.RAWPX, R
    try:
        tr = B16.run(days, names, O, C, V, [], np.ones(len(days)))
    finally:
        B16.RAWPX = keep
    return {v: tr[v] for v in VARIANTS}


def signal_counts(days, O, C, V, R, A):
    """{year: [gaps of 3-8 % on the list, with the registered floor, with the floor as batch 16 ran it, with both]}."""
    out, month, small = {}, None, None
    with np.errstate(invalid="ignore", divide="ignore"):
        for j in range(P.WARM, len(days)):
            if days[j][:7] != month:
                month = days[j][:7]
                small = np.array(P.the_list(C, V, j, 200, 400), int)
            g = np.abs(O[small, j] / C[small, j - 1] - 1)
            sig = (g >= .03) & (g <= .08)
            a, b = R[small, j] >= FLOOR, A[small, j] >= FLOOR
            c = out.setdefault(days[j][:4], [0, 0, 0, 0])
            for k, m in enumerate((sig, sig & a, sig & b, sig & a & b)):
                c[k] += int(m.sum())
    return out


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    out = None
    if "--out" in argv:
        i = argv.index("--out")
        out = argv[i + 1]
        del argv[i:i + 2]
    days = sorted(f[:-4] for f in os.listdir(argv[0]) if f.endswith(".zip"))
    rows = {d: P.read(os.path.join(argv[0], d + ".zip")) for d in days}
    names, O, C, V = P.panel(days, rows.get)
    R = raw_opens(days, rows.get)
    if R.shape != O.shape or not np.array_equal(R, panel_unadjusted(days, rows.get), equal_nan=True):
        raise SystemExit("raw opens differ from regular_momrot_pit.panel with the adjustment off")
    if not np.array_equal(np.isfinite(R), np.isfinite(O)):
        raise SystemExit("raw opens and the adjusted panel do not cover the same cells")
    tr = run(days, names, O, C, V, R)
    sess = days[P.WARM:]
    RO.N_LAB, RO.N_STUDY = N_LAB, N_STUDY
    ref = B8.daily(json.load(open(argv[1]))["trades"]["MID_3_8"], sess)
    vs = B2._var_sr(tr, sess)
    res = [B14.assess({v: ts}, sess, vs, lambda t: {"MID_3_8": B8.corr(B8.daily(t, sess), ref)})[0] for v, ts in tr.items()]
    for r in res:
        r["screen"] = bool(r["screen"])
    cut = sess[int(len(sess) * RO.P.DISCOVERY_FRAC)]
    rep = {"n_trials": N_LAB + N_STUDY, "sessions": [sess[0], sess[-1], len(sess), cut], "results": res,
           "add": [r["id"] for r in res if r["passes"] and not r["same_bet"]],
           "signals": signal_counts(days, O, C, V, R, floor_as_run(days, rows.get))}
    print(json.dumps(rep, indent=1, default=str))
    if out:
        with open(out, "w") as f:
            json.dump({"report": rep, "trades": tr}, f, default=str)
    return 0


if __name__ == "__main__":
    sys.exit(main())
