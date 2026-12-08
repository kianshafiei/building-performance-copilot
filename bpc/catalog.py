"""Static knowledge about the building, rooms and metrics.

Everything here comes from the ROBOD publication tables (room descriptions,
sensor descriptions) or was verified against the CSVs (see docs/data_notes.md).
"""
from enum import Enum

DATASET = "ROBOD v1 (ideas-lab-nus/robod), SDE4, National University of Singapore, 7 Sep - 23 Dec 2021, 5-min interval, UTC+08:00"
INTERVAL_MIN = 5

ROOMS = {
    1: dict(name="Lecture Room 1", function="Lecture room", occupants="Students", level=4, area_m2=118.6, height_m=4.1, volume_m3=486.2, capacity=40, cooling="Fan coil unit (FCU) + ceiling fans"),
    2: dict(name="Lecture Room 2", function="Lecture room", occupants="Students", level=4, area_m2=53.7, height_m=4.1, volume_m3=220.2, capacity=40, cooling="Fan coil unit (FCU) + ceiling fans"),
    3: dict(name="Admin Office", function="Office space", occupants="Administrative staff", level=5, area_m2=98.4, height_m=4.2, volume_m3=413.2, capacity=15, cooling="Air handling unit (AHU) with VAV + ceiling fans"),
    4: dict(name="Research Office", function="Office space", occupants="Researchers", level=3, area_m2=141.9, height_m=4.1, volume_m3=581.7, capacity=25, cooling="AHU shared with Room 5, VAV + ceiling fans"),
    5: dict(name="Library", function="Library space", occupants="Students", level=2, area_m2=182.8, height_m=7.5, volume_m3=1363.3, capacity=36, cooling="AHU shared with Room 4, VAV + ceiling fans"),
}


class Kind(str, Enum):
    energy = "energy"          # interval kWh per 5-min sample -> SUM
    state = "state"            # instantaneous reading -> AVG/percentiles
    count = "count"            # people/devices -> AVG/MAX, occupant-hours


# metric -> (unit, kind, scope, description)
# scope: "room" = attributable to the room; "system" = plant/AHU level, may be shared
METRICS = {
    "air_temperature": ("degC", Kind.state, "room", "Indoor air temperature"),
    "indoor_relative_humidity": ("%RH", Kind.state, "room", "Indoor relative humidity"),
    "indoor_co2": ("ppm", Kind.state, "room", "Indoor CO2 concentration"),
    "voc": ("ppb", Kind.state, "room", "Volatile organic compounds"),
    "pm2.5": ("ug/m3", Kind.state, "room", "Fine particulate matter PM2.5"),
    "illuminance": ("lux", Kind.state, "room", "Illuminance"),
    "sound_pressure_level": ("dB(A)", Kind.state, "room", "Sound pressure level"),
    "wifi_connected_devices": ("devices", Kind.count, "room", "Wi-Fi connected devices"),
    "occupant_count": ("people", Kind.count, "room", "Ground-truth occupant count (camera)"),
    "occupant_presence": ("0/1", Kind.state, "room", "Ground-truth occupant presence"),
    "lighting_energy": ("kWh", Kind.energy, "room", "Lighting electricity"),
    "plug_load_energy": ("kWh", Kind.energy, "room", "Plug load electricity"),
    "ceiling_fan_energy": ("kWh", Kind.energy, "room", "Ceiling fan electricity"),
    "fcu_fan_energy": ("kWh", Kind.energy, "room", "Fan coil unit fan electricity (Rooms 1-2 only)"),
    "ahu_fan_energy": ("kWh", Kind.energy, "system", "AHU fan electricity (Rooms 3-5; Rooms 4 and 5 share one AHU)"),
    "chilled_water_energy": ("kWh", Kind.energy, "system", "Chilled water (cooling) energy from BTU meter; system-level"),
    "temp_setpoint": ("degC", Kind.state, "room", "Cooling temperature setpoint"),
    "supply_air_flow": ("m3/h", Kind.state, "room", "VAV supply airflow (Rooms 3-5 only)"),
    "damper_position": ("%", Kind.state, "room", "VAV damper position (Rooms 3-5 only)"),
    "supply_air_temperature": ("degC", Kind.state, "system", "Supply air temperature"),
    "ahu_fan_speed": ("Hz", Kind.state, "system", "AHU fan speed (Rooms 3-5)"),
    "dry_bulb_temp": ("degC", Kind.state, "outdoor", "Outdoor dry bulb temperature"),
    "outdoor_relative_humidity": ("%RH", Kind.state, "outdoor", "Outdoor relative humidity"),
    "global_horizontal_solar_radiation": ("W/m2", Kind.state, "outdoor", "Global horizontal solar radiation"),
    "outdoor_co2": ("ppm", Kind.state, "outdoor", "Outdoor CO2"),
    "wind_speed": ("m/s", Kind.state, "outdoor", "Wind speed"),
}

# Electrical end uses that can be fairly attributed to a single room
ROOM_ELECTRICAL = ["lighting_energy", "plug_load_energy", "ceiling_fan_energy", "fcu_fan_energy"]

Metric = Enum("Metric", {k.replace(".", "_"): k for k in METRICS}, type=str)


def unit(metric: str) -> str:
    return METRICS[metric][0]


def kind(metric: str) -> Kind:
    return METRICS[metric][1]
