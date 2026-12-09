"""Typed, read-only analysis tools.

Design rules (the model plans, Python calculates):
* every argument is validated (rooms, metrics, operators are closed sets);
* SQL is built from validated arguments with bound parameters, never written by the model;
* energy columns are interval kWh and are SUMMED; state columns are AVERAGED; the
  wrong aggregation for a metric's kind is rejected;
* missing readings stay missing (NULL), they are never treated as zero;
* system-level energy (AHU fan, chilled water) is never attributed to a single room.
"""
from __future__ import annotations

import itertools
from datetime import date
from typing import Literal, Optional

from pydantic import BaseModel, Field

from .catalog import DATASET, INTERVAL_MIN, METRICS, ROOMS, ROOM_ELECTRICAL, Kind, kind, unit
from .data import connect

RoomId = Literal[1, 2, 3, 4, 5]
Occ = Literal["any", "occupied", "empty"]
Status = Literal["ANSWERED", "PARTIAL", "INSUFFICIENT_DATA", "UNSUPPORTED"]
_ids = itertools.count(1)


class Scope(BaseModel):
    rooms: list[RoomId] = Field(default_factory=lambda: [1, 2, 3, 4, 5], description="Room ids 1-5")
    start: Optional[date] = Field(None, description="First day (inclusive), local time")
    end: Optional[date] = Field(None, description="Last day (inclusive), local time")
    occupancy: Occ = Field("any", description="Filter by ground-truth occupancy")
    hour_from: Optional[int] = Field(None, ge=0, le=23, description="Keep samples with hour >= hour_from")
    hour_to: Optional[int] = Field(None, ge=0, le=23, description="Keep samples with hour <= hour_to")
    weekdays_only: bool = False

    def where(self) -> tuple[str, list]:
        w, p = [f"room IN ({','.join('?' * len(self.rooms))})"], list(self.rooms)
        if self.start:
            w.append("ts >= ?")
            p.append(str(self.start))
        if self.end:
            w.append("ts < CAST(? AS DATE) + INTERVAL 1 DAY")
            p.append(str(self.end))
        if self.occupancy == "occupied":
            w.append("occupant_count > 0")
        elif self.occupancy == "empty":
            w.append("occupant_count = 0")
        if self.hour_from is not None and self.hour_to is not None and self.hour_from > self.hour_to:
            w.append("(hour(ts) >= ? OR hour(ts) <= ?)")
            p += [self.hour_from, self.hour_to]
        else:
            if self.hour_from is not None:
                w.append("hour(ts) >= ?")
                p.append(self.hour_from)
            if self.hour_to is not None:
                w.append("hour(ts) <= ?")
                p.append(self.hour_to)
        if self.weekdays_only:
            w.append("isodow(ts) <= 5")
        return " AND ".join(w), p


class Result(BaseModel):
    result_id: str
    tool: str
    status: Status
    args: dict
    rows: list[dict] = []
    units: dict = {}
    valid_samples: int = 0
    coverage_pct: Optional[float] = None
    sql: str = ""
    assumptions: list[str] = []
    warnings: list[str] = []
    message: str = ""
    dataset: str = DATASET


def _res(tool, args, status="ANSWERED", **kw) -> Result:
    return Result(result_id=f"R{next(_ids)}", tool=tool, status=status, args=args, **kw)


def _round(rows):
    return [{k: (round(v, 3) if isinstance(v, float) else v) for k, v in r.items()} for r in rows]


def _metric_check(metric: str, rooms: list[int]):
    if metric not in METRICS:
        return f"Unknown metric '{metric}'. Known metrics: {', '.join(METRICS)}"
    con = connect()
    missing = [r for r in rooms if con.execute(f'SELECT count("{metric}") FROM readings WHERE room=?', [r]).fetchone()[0] == 0]
    return missing


# ------------------------------------------------------------------ tools
class ListRoomsArgs(BaseModel):
    pass


def list_rooms(a: ListRoomsArgs) -> Result:
    con = connect()
    rows = []
    for r, m in ROOMS.items():
        d, n = con.execute("SELECT count(DISTINCT CAST(ts AS DATE)), count(*) FROM readings WHERE room=?", [r]).fetchone()
        mn, mx = con.execute("SELECT min(ts), max(ts) FROM readings WHERE room=?", [r]).fetchone()
        absent = [k for k in METRICS if con.execute(f'SELECT count("{k}") FROM readings WHERE room=?', [r]).fetchone()[0] == 0]
        rows.append({"room": r, **m, "days_recorded": d, "samples": n, "first": str(mn), "last": str(mx), "metrics_not_available": absent})
    return _res("list_rooms", {}, rows=rows, sql="SELECT room, count(DISTINCT CAST(ts AS DATE)), min(ts), max(ts) FROM readings GROUP BY room",
                assumptions=["Recorded days differ by room (29 vs 47); compare rooms per day or per m2, not by totals."])


class AggregateArgs(BaseModel):
    metric: str = Field(..., description="Metric column name, e.g. air_temperature, indoor_co2, lighting_energy")
    op: Literal["mean", "min", "max", "median", "p95", "sum", "occupant_hours"] = "mean"
    group_by: Literal["none", "room", "hour", "date", "weekday", "occupancy"] = "room"
    scope: Scope = Field(default_factory=Scope)


def aggregate(a: AggregateArgs) -> Result:
    args = a.model_dump(mode="json")
    chk = _metric_check(a.metric, a.scope.rooms)
    if isinstance(chk, str):
        return _res("aggregate", args, "UNSUPPORTED", message=chk)
    k = kind(a.metric)
    if a.op == "sum" and k != Kind.energy:
        return _res("aggregate", args, "UNSUPPORTED", message=f"'{a.metric}' is a {k.value} reading; summing it is not meaningful. Use mean/median/p95/max.")
    if a.op in ("mean", "median", "p95", "min", "max") and k == Kind.energy and a.op != "max":
        return _res("aggregate", args, "UNSUPPORTED", message=f"'{a.metric}' is interval energy (kWh per 5 min); use op='sum' for consumption.")
    if a.op == "occupant_hours" and a.metric != "occupant_count":
        return _res("aggregate", args, "UNSUPPORTED", message="occupant_hours only applies to occupant_count.")
    warnings = []
    if chk:
        warnings.append(f"'{a.metric}' is not measured in room(s) {chk}; those rooms are excluded.")
    rooms = [r for r in a.scope.rooms if r not in chk]
    if not rooms:
        return _res("aggregate", args, "INSUFFICIENT_DATA", message=f"'{a.metric}' is not measured in room(s) {chk}.", warnings=warnings)
    if METRICS[a.metric][2] == "system" and a.op == "sum":
        warnings.append(f"'{a.metric}' is system-level (AHU/chilled water) and may serve several spaces; do not read it as one room's consumption. Rooms 4 and 5 report identical AHU values.")
    sc = a.scope.model_copy(update={"rooms": rooms})
    where, p = sc.where()
    col = f'"{a.metric}"'
    expr = {
        "mean": f"avg({col})", "min": f"min({col})", "max": f"max({col})", "median": f"median({col})",
        "p95": f"quantile_cont({col}, 0.95)", "sum": f"sum({col})",
        "occupant_hours": f"sum({col}) * {INTERVAL_MIN} / 60.0",
    }[a.op]
    grp = {"none": None, "room": "room", "hour": "hour(ts)", "date": "CAST(ts AS DATE)", "weekday": "dayname(ts)",
           "occupancy": "CASE WHEN occupant_count > 0 THEN 'occupied' ELSE 'empty' END"}[a.group_by]
    sel = f"{grp} AS {a.group_by}, " if grp else ""
    sql = f"SELECT {sel}{expr} AS value, count({col}) AS valid_samples, count(*) AS samples FROM readings WHERE {where}"
    if grp:
        sql += f" GROUP BY {grp} ORDER BY {grp}"
    df = connect().execute(sql, p).df()
    df = df.astype(object).where(df.notna(), None)
    rows = df.to_dict("records")
    for r in rows:
        for kk, vv in list(r.items()):
            if hasattr(vv, "isoformat"):
                r[kk] = vv.isoformat()
    vs, n = int(sum(r["valid_samples"] for r in rows)), int(sum(r["samples"] for r in rows))
    if vs == 0:
        return _res("aggregate", args, "INSUFFICIENT_DATA", sql=sql, message="No valid samples match this scope.", warnings=warnings)
    u = "occupant-hours" if a.op == "occupant_hours" else unit(a.metric)
    assumptions = ["Occupancy from camera ground truth (occupant_count > 0)."] if a.scope.occupancy != "any" or a.group_by == "occupancy" else []
    return _res("aggregate", args, "PARTIAL" if warnings else "ANSWERED", rows=_round(rows), units={"value": u},
                valid_samples=vs, coverage_pct=round(100 * vs / n, 1) if n else None, sql=sql, assumptions=assumptions, warnings=warnings)


class OccupancyEnergyArgs(BaseModel):
    end_uses: list[str] = Field(default_factory=lambda: ["lighting_energy", "plug_load_energy", "ceiling_fan_energy", "fcu_fan_energy"],
                                description="Room-level electrical end uses only")
    scope: Scope = Field(default_factory=Scope)


def occupancy_energy(a: OccupancyEnergyArgs) -> Result:
    """Electricity used while each room was occupied vs empty."""
    args = a.model_dump(mode="json")
    bad = [e for e in a.end_uses if e not in ROOM_ELECTRICAL]
    if bad:
        return _res("occupancy_energy", args, "UNSUPPORTED", message=f"{bad} cannot be attributed to a single room (system-level or not energy). Allowed: {ROOM_ELECTRICAL}.")
    if a.scope.occupancy != "any":
        return _res("occupancy_energy", args, "UNSUPPORTED", message="Leave scope.occupancy as 'any'; this tool splits occupied vs empty itself.")
    where, p = a.scope.where()
    terms = " + ".join(f'coalesce("{e}",0)' for e in a.end_uses)
    present = " OR ".join(f'"{e}" IS NOT NULL' for e in a.end_uses)
    sql = f"""SELECT room,
      sum(CASE WHEN occupant_count > 0 THEN {terms} END) AS kwh_occupied,
      sum(CASE WHEN occupant_count = 0 THEN {terms} END) AS kwh_empty,
      count(DISTINCT CAST(ts AS DATE)) AS days,
      sum(CASE WHEN occupant_count = 0 THEN 1 ELSE 0 END) * {INTERVAL_MIN} / 60.0 AS empty_hours,
      count(*) AS samples
    FROM readings WHERE {where} AND ({present}) AND occupant_count IS NOT NULL GROUP BY room ORDER BY room"""
    df = connect().execute(sql, p).df()
    rows = []
    for r in df.to_dict("records"):
        tot = (r["kwh_occupied"] or 0) + (r["kwh_empty"] or 0)
        area = ROOMS[int(r["room"])]["area_m2"]
        rows.append({"room": int(r["room"]), "name": ROOMS[int(r["room"])]["name"], "kwh_occupied": r["kwh_occupied"], "kwh_empty": r["kwh_empty"],
                     "kwh_total": tot, "pct_empty": 100 * (r["kwh_empty"] or 0) / tot if tot else None,
                     "kwh_empty_per_day": (r["kwh_empty"] or 0) / r["days"], "kwh_empty_per_m2": (r["kwh_empty"] or 0) / area,
                     "empty_hours": r["empty_hours"], "days": int(r["days"])})
    rows.sort(key=lambda r: -(r["pct_empty"] or 0))
    if not rows:
        return _res("occupancy_energy", args, "INSUFFICIENT_DATA", sql=sql, message="No data in scope.")
    return _res("occupancy_energy", args, rows=_round(rows), units={"kwh_*": "kWh", "pct_empty": "%", "empty_hours": "h"},
                valid_samples=int(df.samples.sum()), coverage_pct=100.0, sql=sql,
                assumptions=["Electricity = " + ", ".join(a.end_uses) + " (end uses not metered in a room count as 0 for that room).",
                             "'Empty' means camera occupant_count = 0 for that 5-min interval; some empty-time use is legitimate standby (e.g. network, fridges) and needs a site check.",
                             "Rooms were recorded for different numbers of days; compare pct_empty or per-day values, not totals."])


class FindEventsArgs(BaseModel):
    metric: str
    comparison: Literal[">", ">=", "<", "<="]
    threshold: float
    min_duration_min: int = Field(15, ge=5, le=1440, description="Only report runs at least this long")
    scope: Scope = Field(default_factory=Scope)


def find_events(a: FindEventsArgs) -> Result:
    """Contiguous runs where a condition holds (e.g. CO2 > 1000 ppm while occupied)."""
    args = a.model_dump(mode="json")
    chk = _metric_check(a.metric, a.scope.rooms)
    if isinstance(chk, str):
        return _res("find_events", args, "UNSUPPORTED", message=chk)
    rooms = [r for r in a.scope.rooms if r not in chk]
    if not rooms:
        return _res("find_events", args, "INSUFFICIENT_DATA", message=f"'{a.metric}' is not measured in room(s) {chk}.")
    where, p = a.scope.model_copy(update={"rooms": rooms}).where()
    col = f'"{a.metric}"'
    sql = f"""WITH f AS (SELECT room, ts, {col} AS v FROM readings WHERE {where} AND {col} {a.comparison} ?),
    g AS (SELECT *, ts - (row_number() OVER (PARTITION BY room ORDER BY ts)) * INTERVAL {INTERVAL_MIN} MINUTE AS grp FROM f)
    SELECT room, min(ts) AS start, max(ts) + INTERVAL {INTERVAL_MIN} MINUTE AS "end", count(*) * {INTERVAL_MIN} AS minutes, max(v) AS peak, avg(v) AS mean
    FROM g GROUP BY room, grp HAVING count(*) * {INTERVAL_MIN} >= ? ORDER BY minutes DESC"""
    df = connect().execute(sql, p + [a.threshold, a.min_duration_min]).df()
    summary = []
    for r in rooms:
        s = df[df.room == r]
        summary.append({"room": r, "events": int(len(s)), "total_hours": float(s.minutes.sum()) / 60.0,
                        "longest_minutes": int(s.minutes.max()) if len(s) else 0, "peak": float(s.peak.max()) if len(s) else None})
    top = [{"room": int(x.room), "start": str(x.start), "end": str(x.end), "minutes": int(x.minutes), "peak": float(x.peak)} for x in df.head(10).itertuples()]
    warn = [f"'{a.metric}' not measured in room(s) {chk}."] if chk else []
    return _res("find_events", args, "PARTIAL" if warn else "ANSWERED", rows=_round(summary + [{"top_events": _round(top)}]),
                units={"peak": unit(a.metric), "total_hours": "h"}, valid_samples=int(df.minutes.sum() / INTERVAL_MIN) if len(df) else 0, sql=sql,
                assumptions=[f"Threshold {a.comparison} {a.threshold} {unit(a.metric)} is user/agent-chosen, not a regulatory limit unless stated.",
                             f"Runs shorter than {a.min_duration_min} min are ignored; a gap of one missing sample splits a run."], warnings=warn)


class CorrelateArgs(BaseModel):
    x: str
    y: str
    room: RoomId
    scope: Scope = Field(default_factory=Scope)


def correlate(a: CorrelateArgs) -> Result:
    args = a.model_dump(mode="json")
    for m in (a.x, a.y):
        chk = _metric_check(m, [a.room])
        if isinstance(chk, str):
            return _res("correlate", args, "UNSUPPORTED", message=chk)
        if chk:
            return _res("correlate", args, "INSUFFICIENT_DATA", message=f"'{m}' is not measured in room {a.room}.")
    where, p = a.scope.model_copy(update={"rooms": [a.room]}).where()
    sql = f'SELECT corr("{a.x}","{a.y}") AS pearson, count(*) FILTER (WHERE "{a.x}" IS NOT NULL AND "{a.y}" IS NOT NULL) AS n FROM readings WHERE {where}'
    r = connect().execute(sql, p).fetchone()
    q = f'SELECT "{a.x}" AS x, "{a.y}" AS y FROM readings WHERE {where} AND "{a.x}" IS NOT NULL AND "{a.y}" IS NOT NULL'
    d = connect().execute(q, p).df()
    spear = float(d.x.rank().corr(d.y.rank())) if len(d) > 2 else None
    if not r[1]:
        return _res("correlate", args, "INSUFFICIENT_DATA", sql=sql, message="No paired samples.")
    return _res("correlate", args, rows=_round([{"room": a.room, "pearson": r[0], "spearman": spear, "n": int(r[1])}]), sql=sql, valid_samples=int(r[1]),
                assumptions=["Correlation describes co-movement in this period only; it is not evidence of cause."])


TOOLS = {
    "list_rooms": (list_rooms, ListRoomsArgs, "List rooms with area, capacity, days recorded and which metrics are NOT available. Call first if unsure."),
    "aggregate": (aggregate, AggregateArgs, "Mean/median/p95/min/max of a state metric, or sum of an energy metric, or occupant_hours; optional grouping and filters (rooms, dates, hours, weekdays, occupied/empty)."),
    "occupancy_energy": (occupancy_energy, OccupancyEnergyArgs, "Room-level electricity used while occupied vs empty, ranked by % used while empty."),
    "find_events": (find_events, FindEventsArgs, "Find sustained periods where a metric crosses a threshold (e.g. CO2 > 1000 ppm while occupied for 15+ min)."),
    "correlate": (correlate, CorrelateArgs, "Pearson and Spearman correlation between two metrics in one room."),
}


def run(name: str, args: dict) -> Result:
    if name not in TOOLS:
        return _res(name, args, "UNSUPPORTED", message=f"Unknown tool '{name}'.")
    fn, model, _ = TOOLS[name]
    try:
        return fn(model.model_validate(args or {}))
    except Exception as e:  # validation errors go back to the model as data, not crashes
        return _res(name, args, "UNSUPPORTED", message=f"Invalid arguments: {e}".split("\n For further")[0][:600])
