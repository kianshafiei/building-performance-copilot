"""Load ROBOD CSVs into DuckDB.

Table `readings`: one row per room per 5-minute interval.
Timestamps are kept in local Singapore time (UTC+08:00) as naive TIMESTAMP,
because operational questions ("after 22:00") are asked in local time.
Columns a room does not have (e.g. supply_air_flow in Rooms 1-2) are NULL,
never zero.
"""
from functools import lru_cache
from pathlib import Path

import duckdb

from .catalog import METRICS, ROOMS

DATA_DIR = Path(__file__).resolve().parent.parent / "data"


@lru_cache(maxsize=1)
def connect(data_dir: str | None = None) -> duckdb.DuckDBPyConnection:
    d = Path(data_dir) if data_dir else DATA_DIR
    con = duckdb.connect(":memory:")
    cols = [c for c in METRICS]
    selects = []
    for rid in ROOMS:
        f = d / f"combined_Room{rid}.csv"
        have = set(con.execute(f"SELECT * FROM read_csv_auto('{f}', header=true) LIMIT 0").df().columns)
        parts = [f"{rid} AS room", "CAST(substr(timestamp,1,16) AS TIMESTAMP) AS ts"]
        for c in cols:
            parts.append(f'CAST("{c}" AS DOUBLE) AS "{c}"' if c in have else f'CAST(NULL AS DOUBLE) AS "{c}"')
        selects.append(f"SELECT {', '.join(parts)} FROM read_csv_auto('{f}', header=true, all_varchar=true)")
    con.execute("CREATE TABLE readings AS " + " UNION ALL ".join(selects))
    con.execute("CREATE TABLE rooms AS SELECT * FROM (VALUES " + ",".join(
        f"({r},'{m['name']}','{m['function']}',{m['level']},{m['area_m2']},{m['volume_m3']},{m['capacity']})" for r, m in ROOMS.items()
    ) + ") t(room,name,function,level,area_m2,volume_m3,capacity)")
    return con


def available(con, room: int, metric: str) -> tuple[int, int]:
    """(non-null samples, total samples) for a metric in a room."""
    n, t = con.execute(f'SELECT count("{metric}"), count(*) FROM readings WHERE room=?', [room]).fetchone()
    return int(n), int(t)
