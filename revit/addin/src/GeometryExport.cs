// Read-only export of the real SDE4 geometry for the web/film renderer.
// Writes geometry.bin (float32 xyz in metres, Revit Z-up, then uint32 triangle indices) and
// geometry.json (levels and, per element: category, level, name, Comments, and its slice of the arrays).
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text.Json.Nodes;
using Autodesk.Revit.DB;

namespace BpcRevit
{
    public static class GeometryExport
    {
        static readonly (BuiltInCategory cat, string name)[] Cats =
        {
            (BuiltInCategory.OST_Floors, "floor"), (BuiltInCategory.OST_Roofs, "roof"), (BuiltInCategory.OST_Walls, "wall"),
            (BuiltInCategory.OST_Columns, "column"), (BuiltInCategory.OST_StructuralColumns, "column"),
            (BuiltInCategory.OST_StructuralFraming, "beam"), (BuiltInCategory.OST_CurtainWallPanels, "panel"),
            (BuiltInCategory.OST_CurtainWallMullions, "mullion"), (BuiltInCategory.OST_Stairs, "stair"),
            (BuiltInCategory.OST_StairsRailing, "railing"), (BuiltInCategory.OST_Railings, "railing"),
            (BuiltInCategory.OST_Windows, "window"), (BuiltInCategory.OST_Doors, "door"),
            (BuiltInCategory.OST_GenericModel, "generic"), (BuiltInCategory.OST_Toposolid, "site"), (BuiltInCategory.OST_Topography, "site"),
        };
        const double Ft = 0.3048;

        public static string Run(Document doc, string dir)
        {
            var levels = new FilteredElementCollector(doc).OfClass(typeof(Level)).Cast<Level>().OrderBy(l => l.Elevation).ToList();
            var levelIndex = levels.Select((l, i) => (l.Id.Value, i)).ToDictionary(t => t.Value, t => t.i);
            var opts = new Options { DetailLevel = ViewDetailLevel.Coarse, ComputeReferences = false, IncludeNonVisibleObjects = false };
            var verts = new List<float>(); var idx = new List<uint>();
            var elems = new JsonArray();
            var seen = new HashSet<long>();
            foreach (var (cat, name) in Cats)
            {
                IEnumerable<Element> col;
                try { col = new FilteredElementCollector(doc).OfCategory(cat).WhereElementIsNotElementType().ToElements(); } catch { continue; }
                foreach (var e in col)
                {
                    if (!seen.Add(e.Id.Value)) continue;
                    int v0 = verts.Count / 3, i0 = idx.Count;
                    try { Collect(e.get_Geometry(opts), verts, idx); } catch { continue; }
                    if (idx.Count == i0) continue;
                    var bb = e.get_BoundingBox(null);
                    int lv = e.LevelId != null && levelIndex.TryGetValue(e.LevelId.Value, out var li) ? li : -1;
                    elems.Add(new JsonObject
                    {
                        ["id"] = e.Id.Value, ["c"] = name, ["lv"] = lv, ["n"] = e.Name ?? "",
                        ["cm"] = e.get_Parameter(BuiltInParameter.ALL_MODEL_INSTANCE_COMMENTS)?.AsString() ?? "",
                        ["z0"] = bb == null ? 0 : Math.Round(bb.Min.Z * Ft, 3), ["z1"] = bb == null ? 0 : Math.Round(bb.Max.Z * Ft, 3),
                        ["v"] = v0, ["vn"] = verts.Count / 3 - v0, ["i"] = i0, ["in"] = idx.Count - i0,
                    });
                }
            }
            Directory.CreateDirectory(dir);
            using (var fs = new FileStream(Path.Combine(dir, "geometry.bin"), FileMode.Create))
            using (var w = new BinaryWriter(fs))
            {
                foreach (var f in verts) w.Write(f);
                foreach (var i in idx) w.Write(i);
            }
            var json = new JsonObject
            {
                ["model"] = doc.Title, ["units"] = "metres, Z up (Revit internal origin)",
                ["vertexCount"] = verts.Count / 3, ["indexCount"] = idx.Count,
                ["levels"] = new JsonArray(levels.Select(l => (JsonNode)new JsonObject { ["name"] = l.Name, ["z"] = Math.Round(l.Elevation * Ft, 3) }).ToArray()),
                ["elements"] = elems,
            };
            File.WriteAllText(Path.Combine(dir, "geometry.json"), json.ToJsonString());
            return $"exported {elems.Count} elements, {idx.Count / 3} triangles, {verts.Count / 3} vertices";
        }

        static void Collect(GeometryElement? geo, List<float> v, List<uint> idx)
        {
            if (geo == null) return;
            foreach (var obj in geo)
            {
                if (obj is GeometryInstance gi) Collect(gi.GetInstanceGeometry(), v, idx);
                else if (obj is Solid s && s.Volume > 1e-9)
                    foreach (Face f in s.Faces) { try { Add(f.Triangulate(0.2), v, idx); } catch { } }
                else if (obj is Mesh m) Add(m, v, idx);
            }
        }

        static void Add(Mesh? m, List<float> v, List<uint> idx)
        {
            if (m == null || m.NumTriangles == 0) return;
            uint b = (uint)(v.Count / 3);
            foreach (var p in m.Vertices) { v.Add((float)(p.X * Ft)); v.Add((float)(p.Y * Ft)); v.Add((float)(p.Z * Ft)); }
            for (int t = 0; t < m.NumTriangles; t++)
            {
                var tri = m.get_Triangle(t);
                idx.Add(b + tri.get_Index(0)); idx.Add(b + tri.get_Index(1)); idx.Add(b + tri.get_Index(2));
            }
        }
    }
}
