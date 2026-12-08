"""Calculation layer vs independent pandas truth, plus guardrail behaviour."""
import math
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bpc import tools as T  # noqa: E402
from bpc.guard import unsupported_numbers  # noqa: E402
from eval import truth as G  # noqa: E402


def val(res, **match):
    for r in res.rows:
        if all(r.get(k) == v for k, v in match.items()):
            return r
    raise AssertionError(f"no row {match} in {res.rows}")


@pytest.mark.parametrize("room", [1, 2, 3, 4, 5])
def test_mean_temperature_occupied(room):
    r = T.run("aggregate", {"metric": "air_temperature", "op": "mean", "scope": {"rooms": [room], "occupancy": "occupied"}})
    assert math.isclose(val(r, room=room)["value"], G.mean_occupied(room, "air_temperature"), abs_tol=1e-3)


@pytest.mark.parametrize("room", [1, 2, 3, 4, 5])
def test_occupant_hours(room):
    r = T.run("aggregate", {"metric": "occupant_count", "op": "occupant_hours", "scope": {"rooms": [room]}})
    assert math.isclose(val(r, room=room)["value"], G.occupant_hours(room), rel_tol=1e-6)


@pytest.mark.parametrize("room", [1, 2, 3, 4, 5])
def test_p95_co2(room):
    r = T.run("aggregate", {"metric": "indoor_co2", "op": "p95", "scope": {"rooms": [room], "occupancy": "occupied"}})
    assert math.isclose(val(r, room=room)["value"], G.p95_occupied(room, "indoor_co2"), rel_tol=1e-4)


@pytest.mark.parametrize("room", [1, 2, 3, 4, 5])
def test_pct_electricity_empty(room):
    r = T.run("occupancy_energy", {})
    assert math.isclose(val(r, room=room)["pct_empty"], G.pct_elec_empty(room), abs_tol=0.01)


@pytest.mark.parametrize("room", [1, 3, 5])
def test_correlation(room):
    r = T.run("correlate", {"x": "occupant_count", "y": "wifi_connected_devices", "room": room})
    assert math.isclose(r.rows[0]["pearson"], G.pearson(room, "occupant_count", "wifi_connected_devices"), abs_tol=1e-3)


def test_lighting_split():
    r = T.run("aggregate", {"metric": "lighting_energy", "op": "sum", "group_by": "occupancy", "scope": {"rooms": [1]}})
    e, o = G.energy_split(1, "lighting_energy")
    assert math.isclose(val(r, occupancy="empty")["value"], e, abs_tol=1e-2)
    assert math.isclose(val(r, occupancy="occupied")["value"], o, abs_tol=1e-2)


def test_overnight_hour_wrap():
    r = T.run("aggregate", {"metric": "plug_load_energy", "op": "sum", "group_by": "none", "scope": {"rooms": [1], "hour_from": 22, "hour_to": 5}})
    assert math.isclose(r.rows[0]["value"], G.total_sum(1, "plug_load_energy", 22, 5), abs_tol=1e-2)


def test_co2_hours_above():
    r = T.run("find_events", {"metric": "indoor_co2", "comparison": ">", "threshold": 1000, "min_duration_min": 5, "scope": {"rooms": [2]}})
    assert math.isclose(val(r, room=2)["total_hours"], G.hours_above(2, "indoor_co2", 1000, occupied=False), abs_tol=0.01)


# ---- guardrails
def test_rejects_summing_temperature():
    assert T.run("aggregate", {"metric": "air_temperature", "op": "sum"}).status == "UNSUPPORTED"


def test_rejects_averaging_energy():
    assert T.run("aggregate", {"metric": "lighting_energy", "op": "mean"}).status == "UNSUPPORTED"


def test_missing_metric_is_not_zero():
    r = T.run("aggregate", {"metric": "supply_air_flow", "op": "mean", "scope": {"rooms": [1]}})
    assert r.status == "INSUFFICIENT_DATA" and not r.rows


def test_shared_ahu_not_attributed():
    assert T.run("occupancy_energy", {"end_uses": ["chilled_water_energy"]}).status == "UNSUPPORTED"
    r = T.run("aggregate", {"metric": "ahu_fan_energy", "op": "sum", "scope": {"rooms": [4, 5]}})
    assert r.status == "PARTIAL" and any("system-level" in w for w in r.warnings)


def test_unknown_metric_and_room():
    assert T.run("aggregate", {"metric": "solar_panel_output", "op": "sum"}).status == "UNSUPPORTED"
    assert T.run("aggregate", {"metric": "air_temperature", "scope": {"rooms": [9]}}).status == "UNSUPPORTED"


def test_no_sql_injection_surface():
    r = T.run("aggregate", {"metric": "air_temperature; DROP TABLE readings", "op": "mean"})
    assert r.status == "UNSUPPORTED"
    assert T.run("list_rooms", {}).rows  # table still there


def test_guard_flags_invented_numbers():
    res = [{"rows": [{"pct_empty": 54.78, "kwh_empty": 703.989}], "args": {}}]
    assert unsupported_numbers("Room 1 used 55% (about 700 kWh) while empty [R1].", res) == []
    assert unsupported_numbers("Fixing it would save 30% or 1,250 kWh.", res) == ["30", "1,250"]
