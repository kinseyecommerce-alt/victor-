"""
stratlab/nifty_open.py - NIFTY's opening and closing level from the exchange's daily files, for studies.

The printed OPENING price of the NIFTY 50 fund (NIFTYBEES) is often no price at all: one early order far from the market (29 Nov 2016: 670 on a
day it traded near 832). It is more than 1 % wrong on 10 to 27 days a year in most years, on 106 / 172 / 119 days in 2020 / 2021 / 2022. Found on
1 Jan 2027 in regular batch 53. Its closing price is fine. So:
    opening level = the fund's previous close x (1 + the median opening gap of the day's 50 most traded company shares)
Use `levels` instead of regular_batch36.fund_opens. `python -m stratlab.nifty_open <zips> <b25.json> <b31.json> <b32.json> <b34.json>` judges batch
36 again with it (a check of an old result, no new trial).
"""
from __future__ import annotations

import csv
import io
import os
import statistics
import sys
import zipfile
from concurrent.futures import ProcessPoolExecutor

FUND, TOP, BAND = "NIFTYBEES", 50, (0.8, 1.25)


def row(path):
    """(the fund's previous close, close, the median opening gap of the 50 most traded shares) of one day's file, or None."""
    z, gaps, fund = zipfile.ZipFile(path), [], None
    for r in csv.DictReader(io.TextIOWrapper(z.open(z.namelist()[0]), "utf-8", errors="replace")):
        old = "SYMBOL" in r
        if (r["SERIES"] if old else r["SctySrs"] or "").strip() != "EQ":
            continue
        o, c, p, v = (float(r[k] or 0) for k in (("OPEN", "CLOSE", "PREVCLOSE", "TOTTRDVAL") if old else
                                                 ("OpnPric", "ClsPric", "PrvsClsgPric", "TtlTrfVal")))
        if (r["SYMBOL"] if old else r["TckrSymb"]).strip() == FUND:
            fund = p, c
        elif (r["ISIN"] or "").startswith("INE") and o > 0 and p > 0:
            gaps.append((v, o / p - 1))
    return (*fund, statistics.median(g for _v, g in sorted(gaps, reverse=True)[:TOP])) if fund and min(fund) > 0 and gaps else None


def chain(days, rows):
    """{day: (opening level, close)} in the units of the first day; a split shows as a previous close that is not yesterday's close."""
    out, k, last = {}, 1.0, None
    for d in days:
        if rows.get(d):
            p, c, g = rows[d]
            if last and not BAND[0] < p / last < BAND[1]:                       # the printed previous close is already in the new units
                k *= last / p
            elif last and not BAND[0] < c / last < BAND[1]:                     # it is not: the close shows the split
                k *= last * (1 + g) / c
                p = c / (1 + g)
            out[d], last = (k * p * (1 + g), k * c), c
    return out


def levels(days, folder, workers=3):
    with ProcessPoolExecutor(workers) as ex:
        return chain(days, dict(zip(days, ex.map(row, [os.path.join(folder, d + ".zip") for d in days], chunksize=40))))


def main(argv) -> int:
    from . import regular_batch36 as B36
    folder = argv[0]
    days = sorted(f[:-4] for f in os.listdir(folder) if f.endswith(".zip"))
    opens = {d: x[0] for d, x in levels(days, folder).items()}
    B36.fund_opens = lambda _days, _row_of: opens
    return B36.main(argv)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
