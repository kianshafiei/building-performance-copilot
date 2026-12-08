"""Independent ground truth computed with pandas straight from the CSVs.

Deliberately shares no code with bpc/tools.py (which uses DuckDB SQL), so a
bug in one is caught by the other.
"""
from functools import lru_cache
from pathlib import Path

import pandas as pd

DATA = Path(__file__).resolve().parent.parent / "data"
ELEC = ["lighting_energy", "plug_load_energy", "ceiling_fan_energy", "fcu_fan_energy"]


@lru_cache(maxsize=1)
def df() -> pd.DataFrame:
    out = []
    for r in range(1, 6):
        d = pd.read_csv(DATA / f"combined_Room{r}.csv")
        d["room"] = r
        d["ts"] = pd.to_datetime(d["timestamp"].str.slice(0, 16))
        out.append(d)
    return pd.concat(out, ignore_index=True)


def _room(r):
    d = df()
    return d[d.room == r]


def mean_occupied(r, col):
    d = _room(r)
    return d.loc[d.occupant_count > 0, col].mean()


def occupant_hours(r):
    return _room(r).occupant_count.sum() * 5 / 60


def p95_occupied(r, col):
    d = _room(r)
    return d.loc[d.occupant_count > 0, col].quantile(0.95)


def energy_split(r, col):
    d = _room(r)
    return d.loc[d.occupant_count == 0, col].sum(), d.loc[d.occupant_count > 0, col].sum()


def pct_elec_empty(r):
    d = _room(r)
    cols = [c for c in ELEC if c in d and d[c].notna().any()]
    d = d[d[cols].notna().any(axis=1) & d.occupant_count.notna()]
    e = d[cols].fillna(0).sum(axis=1)
    return 100 * e[d.occupant_count == 0].sum() / e.sum()


def pearson(r, x, y):
    d = _room(r)[[x, y]].dropna()
    return d[x].corr(d[y])


def hours_above(r, col, thr, occupied=True):
    d = _room(r)
    m = d[col] > thr
    if occupied:
        m &= d.occupant_count > 0
    return m.sum() * 5 / 60


def days(r):
    return _room(r).ts.dt.date.nunique()


def total_sum(r, col, hour_from=None, hour_to=None):
    d = _room(r)
    if hour_from is not None:
        h = d.ts.dt.hour
        d = d[(h >= hour_from) | (h <= hour_to)] if hour_from > hour_to else d[(h >= hour_from) & (h <= hour_to)]
    return d[col].sum()
