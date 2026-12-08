# Revit bridge

Puts the Copilot's results into the building's own Revit model: the five measured rooms become coloured 3D volumes, from gold to terracotta by the share of electricity used while empty, and each room's Comments holds the figures.

1. `python -m bpc.export revit/room_results.json`
2. Open `SDE4_Archi.rvt` from the ROBOD repository in Revit. It is a Revit 2018 file, so let Revit upgrade it and save a copy.
3. Open Dynamo (Manage → Dynamo) and set the player to Manual.
4. Add the nodes:
   * **File Path** pointing at `room_results.json` → **Python Script** input IN[0]
   * **String** (empty, or manual matches like `1=SDE4-04-123`) → IN[1]
   * **Boolean** → IN[2]
5. Double-click the Python Script node, choose **CPython3** and paste in `bpc_rooms_to_revit.py`.
6. Set IN[2] to **False** and run. The output lists which Revit room each measured room matched (by level and floor area). If any match is wrong, add it to IN[1].
7. Set IN[2] to **True** and run, then open the 3D view **BPC - Electricity used while empty**.

Everything happens in one transaction, so it can be undone with Ctrl+Z.
