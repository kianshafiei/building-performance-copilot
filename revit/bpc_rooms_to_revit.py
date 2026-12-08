# Building Performance Copilot -> Revit bridge (Dynamo Python Script node, CPython3)
#
# Inputs
#   IN[0]  path to room_results.json   (python -m bpc.export revit/room_results.json)
#   IN[1]  optional manual mapping, e.g. "1=SDE4-04-123;5=SDE4-02-010" (ROBOD room -> Revit room Number)
#   IN[2]  True to run (set to False to only preview matches)
#
# What it does (one undoable transaction):
#   1. Finds the five ROBOD rooms in the open SDE4 model by level + floor area
#      (or by the manual mapping), and lists the matches so they can be checked.
#   2. Writes the Copilot's results into each room's Comments parameter.
#   3. Extrudes each room's own 3D shell as a DirectShape volume ("BPC - <room>").
#   4. Creates a 3D view "BPC - Electricity used while empty" where those volumes
#      are coloured from gold (lowest) to terracotta (highest) and the rest of the
#      building is ghosted, so the result reads like a heat map on the model.
# Nothing is deleted or changed except new elements, Comments and the new view.

import clr
import json

clr.AddReference("RevitAPI")
clr.AddReference("RevitServices")
from Autodesk.Revit.DB import (BuiltInCategory, BuiltInParameter, Category, Color, DirectShape, ElementId,
                               FillPatternElement, FilteredElementCollector, GeometryInstance, Options,
                               OverrideGraphicSettings, Solid, View3D, ViewDetailLevel, ViewFamily,
                               ViewFamilyType, DisplayStyle)
from RevitServices.Persistence import DocumentManager
from RevitServices.Transactions import TransactionManager
from System.Collections.Generic import List
from Autodesk.Revit.DB import GeometryObject

doc = DocumentManager.Instance.CurrentDBDocument
path = IN[0]
manual = IN[1] if len(IN) > 1 and IN[1] else ""
run = bool(IN[2]) if len(IN) > 2 else True

with open(path, "r", encoding="utf-8") as f:
    data = json.load(f)

SQFT_TO_M2 = 0.09290304
report = []


def level_number(name):
    digits = "".join(ch if ch.isdigit() else " " for ch in (name or "")).split()
    return int(digits[0]) if digits else None


rooms = [r for r in FilteredElementCollector(doc).OfCategory(BuiltInCategory.OST_Rooms).WhereElementIsNotElementType() if r.Area > 0]
by_number = {r.Number: r for r in rooms}
pairs = dict(p.split("=") for p in manual.split(";") if "=" in p)

matches = {}
for target in data["rooms"]:
    rid = str(target["robod_room"])
    if rid in pairs and pairs[rid] in by_number:
        matches[rid] = (by_number[pairs[rid]], "manual")
        continue
    best, best_err = None, 1e9
    for r in rooms:
        a = r.Area * SQFT_TO_M2
        err = abs(a - target["area_m2"]) / target["area_m2"]
        lvl = level_number(r.Level.Name if r.Level else "")
        if lvl is not None and lvl != target["level"]:
            err += 0.5          # strongly prefer the right level
        if err < best_err:
            best, best_err = r, err
    if best is not None and best_err < 0.05:
        matches[rid] = (best, "area {:.1f} m2".format(best.Area * SQFT_TO_M2))
    else:
        report.append("NO MATCH for {} ({} m2, level {}); add it to IN[1]".format(target["name"], target["area_m2"], target["level"]))

for target in data["rooms"]:
    rid = str(target["robod_room"])
    if rid in matches:
        r, how = matches[rid]
        report.append("{} -> Revit room {} '{}' on {} ({})".format(target["name"], r.Number, r.get_Parameter(BuiltInParameter.ROOM_NAME).AsString(), r.Level.Name if r.Level else "?", how))

if not run:
    OUT = report
else:
    vals = [t["pct_electricity_empty"] for t in data["rooms"]]
    lo, hi = min(vals), max(vals)

    def ramp(v):
        u = 0 if hi == lo else (v - lo) / (hi - lo)
        a, b = (233, 217, 176), (194, 65, 12)      # gold -> terracotta
        return Color(*[int(a[i] + (b[i] - a[i]) * u) for i in range(3)])

    solid_fill = next(fp for fp in FilteredElementCollector(doc).OfClass(FillPatternElement) if fp.GetFillPattern().IsSolidFill)
    vft = next(v for v in FilteredElementCollector(doc).OfClass(ViewFamilyType) if v.ViewFamily == ViewFamily.ThreeDimensional)
    opt = Options()
    opt.ComputeReferences = False

    TransactionManager.Instance.EnsureInTransaction(doc)
    view = View3D.CreateIsometric(doc, vft.Id)
    try:
        view.Name = "BPC - Electricity used while empty"
    except Exception:
        pass
    view.DetailLevel = ViewDetailLevel.Fine
    view.DisplayStyle = DisplayStyle.ShadingWithEdges

    ghost = OverrideGraphicSettings()
    ghost.SetHalftone(True)
    ghost.SetSurfaceTransparency(85)
    for bic in (BuiltInCategory.OST_Walls, BuiltInCategory.OST_Floors, BuiltInCategory.OST_Roofs, BuiltInCategory.OST_Windows,
                BuiltInCategory.OST_Doors, BuiltInCategory.OST_CurtainWallPanels, BuiltInCategory.OST_CurtainWallMullions,
                BuiltInCategory.OST_Columns, BuiltInCategory.OST_StructuralColumns, BuiltInCategory.OST_StructuralFraming,
                BuiltInCategory.OST_Stairs, BuiltInCategory.OST_Railings, BuiltInCategory.OST_Ceilings, BuiltInCategory.OST_Furniture):
        cat = Category.GetCategory(doc, bic)
        if cat is not None:
            try:
                view.SetCategoryOverrides(cat.Id, ghost)
            except Exception:
                pass

    for target in data["rooms"]:
        rid = str(target["robod_room"])
        if rid not in matches:
            continue
        room = matches[rid][0]
        note = "BPC: {}% of room electricity used while empty ({} of {} kWh, {} days); occupied mean {} C; occupied P95 CO2 {} ppm".format(
            target["pct_electricity_empty"], target["kwh_empty"], target["kwh_total"], target["days_recorded"],
            target["occupied_mean_temp_c"], target["occupied_p95_co2_ppm"])
        room.get_Parameter(BuiltInParameter.ALL_MODEL_INSTANCE_COMMENTS).Set(note)

        shell = room.ClosedShell
        geo = List[GeometryObject]()
        for g in shell:
            if isinstance(g, Solid) and g.Volume > 0:
                geo.Add(g)
            elif isinstance(g, GeometryInstance):
                for s in g.GetInstanceGeometry():
                    if isinstance(s, Solid) and s.Volume > 0:
                        geo.Add(s)
        if geo.Count == 0:
            report.append("No 3D shell for {} (check room height/upper limit)".format(target["name"]))
            continue
        ds = DirectShape.CreateElement(doc, ElementId(BuiltInCategory.OST_GenericModel))
        ds.SetShape(geo)
        ds.Name = "BPC - " + target["name"]
        ds.get_Parameter(BuiltInParameter.ALL_MODEL_INSTANCE_COMMENTS).Set(note)

        ogs = OverrideGraphicSettings()
        c = ramp(target["pct_electricity_empty"])
        ogs.SetSurfaceForegroundPatternId(solid_fill.Id)
        ogs.SetSurfaceForegroundPatternColor(c)
        ogs.SetProjectionLineColor(c)
        ogs.SetSurfaceTransparency(10)
        view.SetElementOverrides(ds.Id, ogs)
        report.append("Coloured {}: {}% -> RGB({},{},{})".format(target["name"], target["pct_electricity_empty"], c.Red, c.Green, c.Blue))

    TransactionManager.Instance.TransactionTaskDone()
    report.append("Open the 3D view 'BPC - Electricity used while empty'.")
    OUT = report
