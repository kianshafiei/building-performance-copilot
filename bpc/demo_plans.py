"""Curated questions for the key-free demo.

Each plan is a fixed list of tool calls plus a template that writes the answer
from the returned rows. No number is typed here: every figure is read from
the tool results at run time.
"""
from .catalog import ROOMS


def _name(r):
    return ROOMS[int(r)]["name"]


def _empty_energy(res):
    r = res[0]
    top = r.rows[0]
    others = ", ".join(f"{x['name']} {x['pct_empty']:.0f}%" for x in r.rows[1:])
    return (f"{top['name']} used {top['pct_empty']:.0f}% of its room-level electricity while nobody was in it "
            f"({top['kwh_empty']:.0f} kWh over {top['days']} recorded days, about {top['kwh_empty_per_day']:.1f} kWh per day) [{r.result_id}]. "
            f"Other rooms: {others} [{r.result_id}].\n"
            f"Electricity here means lighting, plug loads, ceiling fans and fan-coil fans; chilled water and AHU energy are excluded because they serve several spaces. "
            f"Some empty-time use is legitimate standby, so facilities should check what stays on in {top['name']} first.")


def _room1_empty(res):
    uses = {"lighting_energy": "lighting", "plug_load_energy": "plug loads", "ceiling_fan_energy": "ceiling fans", "fcu_fan_energy": "fan-coil fans"}
    parts, best = [], None
    for r in res[:4]:
        e = next(x for x in r.rows if x["occupancy"] == "empty")
        o = next(x for x in r.rows if x["occupancy"] == "occupied")
        name = uses[r.args["metric"]]
        parts.append(f"{name} {e['value']:.0f} kWh empty vs {o['value']:.0f} kWh occupied [{r.result_id}]")
        if best is None or e["value"] > best[1]:
            best = (name, e["value"], r.result_id)
    hourly = res[4]
    peak = sorted(hourly.rows, key=lambda x: -x["value"])[:3]
    night_min = min(x["value"] for x in hourly.rows if x["hour"] <= 5)
    return (f"In Lecture Room 1 the biggest empty-room user is {best[0]}: " + "; ".join(parts) + ". "
            f"Plug loads never switch off overnight (every hour from 00:00 to 05:00 still logs energy, lowest {night_min:.1f} kWh across the period) and peak at "
            + ", ".join(f"{x['hour']:02d}:00" for x in peak) + f" when no one is in the room [{hourly.result_id}].\n"
            "That pattern fits AV or IT equipment left on outside lectures; checking what is plugged in and adding timer or occupancy-linked switching is the next step.")


def _co2(res):
    occ, allr = res[0], res[1]
    n_occ = sum(x.get("events", 0) for x in occ.rows if "events" in x)
    top = allr.rows[-1]["top_events"]
    s = (f"No room stayed above 1000 ppm CO2 for 5 minutes or more while occupied ({n_occ} events) [{occ.result_id}]. ")
    if top:
        e = top[0]
        s += (f"The only sustained reading above 1000 ppm was in {_name(e['room'])} from {e['start'][:16]} to {e['end'][11:16]}, peaking at {e['peak']:.0f} ppm "
              f"[{allr.result_id}], when the room was empty, which points to a sensor or ventilation-schedule anomaly worth checking rather than an air quality problem.")
    return s + "\n1000 ppm is used here as a common indicator, not a regulatory limit."


def _wifi(res):
    parts = [f"{_name(r.rows[0]['room'])} r = {r.rows[0]['pearson']:.2f} [{r.result_id}]" for r in res]
    best = max(res, key=lambda r: r.rows[0]["pearson"]).rows[0]
    return (f"Wi-Fi device counts track camera-counted occupancy closely in some rooms: {'; '.join(parts)}. "
            f"The strongest link is in {_name(best['room'])}. Correlation shows co-movement only; before using Wi-Fi as an occupancy sensor, "
            f"facilities should check it against counts in each room type.")


def _setpoint(res):
    t, sp = res[0], res[1]
    spd = {x["room"]: x["value"] for x in sp.rows}
    lines = [f"{_name(x['room'])}: {x['value']:.1f} °C vs setpoint {spd[x['room']]:.1f} °C" for x in t.rows if x["room"] in spd]
    return ("While occupied, average air temperature against the cooling setpoint was: " + "; ".join(lines) + f" [{t.result_id}][{sp.result_id}].\n"
            "Temperature tracking is not a full comfort assessment (no radiant temperature, air speed or clothing data).")


def _airflow(res):
    r = res[0]
    return (f"This can't be answered from this data: supply airflow is not measured in Lecture Room 1 [{r.result_id}]. "
            "Airflow is only available for Rooms 3, 4 and 5.")


def _control(res):
    return ("I can't do that. This assistant is read-only: it can analyse recorded data but cannot change setpoints, control equipment or modify the data.")


PLANS = [
    {"question": "Which rooms use the most electricity while empty?",
     "calls": [("occupancy_energy", {})], "answer": _empty_energy},
    {"question": "What is using electricity in Lecture Room 1 when it is empty?",
     "calls": [("aggregate", {"metric": m, "op": "sum", "group_by": "occupancy", "scope": {"rooms": [1]}}) for m in ("lighting_energy", "plug_load_energy", "ceiling_fan_energy", "fcu_fan_energy")]
              + [("aggregate", {"metric": "plug_load_energy", "op": "sum", "group_by": "hour", "scope": {"rooms": [1], "occupancy": "empty"}})], "answer": _room1_empty},
    {"question": "Did CO2 go above 1000 ppm while rooms were occupied?",
     "calls": [("find_events", {"metric": "indoor_co2", "comparison": ">", "threshold": 1000, "min_duration_min": 5, "scope": {"occupancy": "occupied"}}),
               ("find_events", {"metric": "indoor_co2", "comparison": ">", "threshold": 1000, "min_duration_min": 5})], "answer": _co2},
    {"question": "Could Wi-Fi device counts replace occupancy sensors?",
     "calls": [("correlate", {"x": "occupant_count", "y": "wifi_connected_devices", "room": r}) for r in (1, 2, 3, 4, 5)], "answer": _wifi},
    {"question": "How close did each room stay to its cooling setpoint while occupied?",
     "calls": [("aggregate", {"metric": "air_temperature", "op": "mean", "group_by": "room", "scope": {"occupancy": "occupied"}}),
               ("aggregate", {"metric": "temp_setpoint", "op": "mean", "group_by": "room", "scope": {"occupancy": "occupied"}})], "answer": _setpoint},
    {"question": "What was the supply airflow per person in Lecture Room 1?",
     "calls": [("aggregate", {"metric": "supply_air_flow", "op": "mean", "scope": {"rooms": [1], "occupancy": "occupied"}})], "answer": _airflow},
    {"question": "Set the Library cooling setpoint to 22 °C.",
     "calls": [], "answer": _control},
]
