"""Export per-room Copilot results for the Revit bridge.

    python -m bpc.export revit/room_results.json

Every value comes from the same typed tools the agent uses.
"""
import json
import sys
from pathlib import Path

from . import tools as T
from .catalog import DATASET, ROOMS


def build() -> dict:
    oe = {r["room"]: r for r in T.run("occupancy_energy", {}).rows}
    temp = {r["room"]: r["value"] for r in T.run("aggregate", {"metric": "air_temperature", "op": "mean", "scope": {"occupancy": "occupied"}}).rows}
    co2 = {r["room"]: r["value"] for r in T.run("aggregate", {"metric": "indoor_co2", "op": "p95", "scope": {"occupancy": "occupied"}}).rows}
    occh = {r["room"]: r["value"] for r in T.run("aggregate", {"metric": "occupant_count", "op": "occupant_hours"}).rows}
    rooms = []
    for rid, m in ROOMS.items():
        e = oe[rid]
        rooms.append({
            "robod_room": rid, "name": m["name"], "level": m["level"], "area_m2": m["area_m2"], "height_m": m["height_m"],
            "pct_electricity_empty": round(e["pct_empty"], 1), "kwh_empty": round(e["kwh_empty"], 1), "kwh_total": round(e["kwh_total"], 1),
            "days_recorded": e["days"], "occupied_mean_temp_c": round(temp[rid], 1), "occupied_p95_co2_ppm": round(co2[rid]),
            "occupant_hours": round(occh[rid]),
        })
    return {"dataset": DATASET, "metric": "pct_electricity_empty", "rooms": rooms}


if __name__ == "__main__":
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "revit/room_results.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(build(), indent=2))
    print("wrote", out)
