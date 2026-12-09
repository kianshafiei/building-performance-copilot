// Building Performance Copilot: Revit bridge.
// Reads the Copilot's per-room results (room_results.json), finds the measured rooms in the open
// SDE4 model by level and floor area, writes the figures into each room's Comments, adds the rooms
// as solid volumes coloured by the share of electricity used while empty, builds a 3D view that
// ghosts the rest of the building, and (optionally) exports the view as images for the film.
// Everything that changes the model happens in one undoable transaction group.
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Text;
using System.Text.Json;
using Autodesk.Revit.Attributes;
using Autodesk.Revit.DB;
using Autodesk.Revit.DB.Architecture;
using Autodesk.Revit.UI;

namespace BpcRevit
{
    public sealed class App : IExternalApplication
    {
        public Result OnStartup(UIControlledApplication app)
        {
            var panel = app.CreateRibbonPanel("Building Copilot");
            var path = Assembly.GetExecutingAssembly().Location;
            panel.AddItem(new PushButtonData("BpcShow", "Show results\nin model", path, typeof(ShowResultsCommand).FullName)
            { ToolTip = "Colour the measured rooms by the share of electricity they used while empty, and write the figures into each room." });
            panel.AddItem(new PushButtonData("BpcExport", "Export\nfilm frames", path, typeof(ExportFramesCommand).FullName)
            { ToolTip = "Export the results view from several angles as PNG images." });
            app.Idling += OnIdling;   // lets a script drive the add-in by dropping a request file into bpc_revit
            return Result.Succeeded;
        }
        public Result OnShutdown(UIControlledApplication app) => Result.Succeeded;

        // Request files: show.req, export.req, select.req (contents: ROBOD room name), saveas.req (contents: path).
        // The result or error is written to the same name with .done.
        static void OnIdling(object? sender, Autodesk.Revit.UI.Events.IdlingEventArgs e)
        {
            if (sender is not UIApplication uiapp || uiapp.ActiveUIDocument == null || !Directory.Exists(Bpc.Dir)) return;
            foreach (var req in Directory.GetFiles(Bpc.Dir, "*.req"))
            {
                var name = Path.GetFileNameWithoutExtension(req);
                var arg = File.ReadAllText(req).Trim();
                File.Delete(req);
                string outText;
                try
                {
                    var uidoc = uiapp.ActiveUIDocument;
                    outText = name switch
                    {
                        "show" => ShowResultsCommand.Run(uidoc, false),
                        "export" => ExportFramesCommand.Run(uidoc.Document),
                        "select" => Select(uidoc, arg),
                        "saveas" => SaveAs(uidoc.Document, arg),
                        "activate" => Activate(uidoc),
                        "geometry" => GeometryExport.Run(uidoc.Document, Path.Combine(Bpc.Dir, "geometry")),
                        _ => "unknown request " + name
                    };
                }
                catch (Exception ex) { outText = "ERROR " + ex; }
                File.WriteAllText(Path.Combine(Bpc.Dir, name + ".done"), outText);
            }
        }

        static string Select(UIDocument uidoc, string roomName)
        {
            var ids = new FilteredElementCollector(uidoc.Document).OfClass(typeof(DirectShape)).Cast<DirectShape>()
                .Where(d => d.Name == "BPC " + roomName).Select(d => d.Id).ToList();
            uidoc.Selection.SetElementIds(ids);
            return $"selected {ids.Count}";
        }

        static string Activate(UIDocument uidoc)
        {
            var v = Bpc.FindView(uidoc.Document);
            if (v == null) return "no view";
            uidoc.RequestViewChange(v);
            return "requested " + v.Name;
        }

        static string SaveAs(Document doc, string path)
        {
            doc.SaveAs(path, new SaveAsOptions { OverwriteExistingFile = true });
            return "saved " + path;
        }
    }

    static class Bpc
    {
        public const string ViewName = "BPC - Electricity used while empty";
        public const double SqftToM2 = 0.09290304;
        public static string Dir => Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), "Downloads", "fp_work", "bpc_revit");

        public static Color Ramp(double pct)
        {
            double u = Math.Max(0, Math.Min(1, (pct - 20) / 40.0));
            (int r, int g, int b) a = (0xEF, 0xE7, 0xD6), m = (0xC9, 0xA8, 0x6A), z = (0xC2, 0x41, 0x0C);
            (int r, int g, int b) p = u < .5 ? Mix(a, m, u * 2) : Mix(m, z, (u - .5) * 2);
            return new Color((byte)p.r, (byte)p.g, (byte)p.b);
        }
        static (int, int, int) Mix((int r, int g, int b) x, (int r, int g, int b) y, double u) =>
            ((int)(x.r + (y.r - x.r) * u), (int)(x.g + (y.g - x.g) * u), (int)(x.b + (y.b - x.b) * u));

        public static int? LevelNumber(string name)
        {
            var digits = new string((name ?? "").Where(char.IsDigit).ToArray());
            return int.TryParse(digits, out var n) ? n : null;
        }

        public static ElementId SolidFill(Document doc) =>
            new FilteredElementCollector(doc).OfClass(typeof(FillPatternElement)).Cast<FillPatternElement>()
                .First(f => f.GetFillPattern().IsSolidFill).Id;

        public static View3D? FindView(Document doc) =>
            new FilteredElementCollector(doc).OfClass(typeof(View3D)).Cast<View3D>().FirstOrDefault(v => !v.IsTemplate && v.Name == ViewName);
    }

    public sealed class Target
    {
        public int Id; public string Name = ""; public int Level; public double AreaM2, Pct, KwhEmpty, KwhTotal; public int Days;
    }

    [Transaction(TransactionMode.Manual)]
    public sealed class ShowResultsCommand : IExternalCommand
    {
        public Result Execute(ExternalCommandData data, ref string message, ElementSet elements)
        {
            var uidoc = data.Application.ActiveUIDocument;
            if (uidoc == null) { message = "Open the SDE4 model first."; return Result.Failed; }
            var r = Run(uidoc, true);
            if (r.StartsWith("FAILED")) { message = r; return Result.Failed; }
            return Result.Succeeded;
        }

        public static string Run(UIDocument uidoc, bool interactive)
        {
            var doc = uidoc.Document;
            var json = Path.Combine(Bpc.Dir, "room_results.json");
            if (!File.Exists(json)) return "FAILED not found: " + json;

            var targets = new List<Target>();
            using (var j = JsonDocument.Parse(File.ReadAllText(json)))
                foreach (var r in j.RootElement.GetProperty("rooms").EnumerateArray())
                    targets.Add(new Target
                    {
                        Id = r.GetProperty("robod_room").GetInt32(), Name = r.GetProperty("name").GetString() ?? "",
                        Level = r.GetProperty("level").GetInt32(), AreaM2 = r.GetProperty("area_m2").GetDouble(),
                        Pct = r.GetProperty("pct_electricity_empty").GetDouble(), KwhEmpty = r.GetProperty("kwh_empty").GetDouble(),
                        KwhTotal = r.GetProperty("kwh_total").GetDouble(), Days = r.GetProperty("days_recorded").GetInt32()
                    });

            var rooms = new FilteredElementCollector(doc).OfCategory(BuiltInCategory.OST_Rooms).WhereElementIsNotElementType()
                .Cast<Room>().Where(r => r.Area > 0).ToList();
            var report = new StringBuilder();
            report.AppendLine($"Rooms placed in the model: {rooms.Count}");
            foreach (var r in rooms.OrderBy(r => r.Level?.Name).ThenBy(r => r.Number))
                report.AppendLine($"  {r.Id.Value,8}  {r.Level?.Name,-14} {r.Number,-24} {r.Name,-40} {r.Area * Bpc.SqftToM2,8:F1} m2");

            // optional manual overrides: room_map.txt with lines like "1=123456" (ROBOD room = Revit element id)
            var manual = new Dictionary<int, long>();
            var mapFile = Path.Combine(Bpc.Dir, "room_map.txt");
            if (File.Exists(mapFile))
                foreach (var line in File.ReadAllLines(mapFile))
                {
                    var p = line.Split('=');
                    if (p.Length == 2 && int.TryParse(p[0].Trim(), out var k) && long.TryParse(p[1].Trim(), out var v)) manual[k] = v;
                }

            var matches = new List<(Target t, Room r, string how)>();
            var used = new HashSet<long>();
            foreach (var t in targets)
            {
                Room? best = null; double bestErr = double.MaxValue; string how = "";
                if (manual.TryGetValue(t.Id, out var mid)) { best = rooms.FirstOrDefault(r => r.Id.Value == mid); how = "manual"; bestErr = 0; }
                else
                    foreach (var r in rooms)
                    {
                        if (used.Contains(r.Id.Value)) continue;
                        double a = r.Area * Bpc.SqftToM2, err = Math.Abs(a - t.AreaM2) / t.AreaM2;
                        var lv = Bpc.LevelNumber(r.Level?.Name ?? "");
                        if (lv != null && lv != t.Level) err += 0.5;
                        if (err < bestErr) { bestErr = err; best = r; how = $"area {a:F1} m2, error {err * 100:F1}%"; }
                    }
                if (best != null && bestErr < 0.05) { matches.Add((t, best, how)); used.Add(best.Id.Value); }
                report.AppendLine(best != null && bestErr < 0.05
                    ? $"MATCH  {t.Name} ({t.AreaM2} m2, level {t.Level}) -> {best.Id.Value} {best.Level?.Name} {best.Number} {best.Name} [{how}]"
                    : $"NO MATCH  {t.Name} ({t.AreaM2} m2, level {t.Level}); closest {best?.Id.Value} {best?.Number} {best?.Name} [{how}]");
            }
            Directory.CreateDirectory(Bpc.Dir);
            File.WriteAllText(Path.Combine(Bpc.Dir, "report.txt"), report.ToString());
            if (matches.Count == 0) return "FAILED no measured rooms matched. See " + Path.Combine(Bpc.Dir, "report.txt");

            View3D? view;
            using (var tg = new TransactionGroup(doc, "Building Copilot: show results"))
            {
                tg.Start();
                using (var tx = new Transaction(doc, "Building Copilot: rooms"))
                {
                    tx.Start();
                    var old = Bpc.FindView(doc);
                    if (old != null) doc.Delete(old.Id);
                    var oldShapes = new FilteredElementCollector(doc).OfClass(typeof(DirectShape)).Cast<DirectShape>()
                        .Where(d => (d.Name ?? "").StartsWith("BPC ")).Select(d => d.Id).ToList();
                    if (oldShapes.Count > 0) doc.Delete(oldShapes);

                    var vft = new FilteredElementCollector(doc).OfClass(typeof(ViewFamilyType)).Cast<ViewFamilyType>()
                        .First(v => v.ViewFamily == ViewFamily.ThreeDimensional);
                    view = View3D.CreateIsometric(doc, vft.Id);
                    view.Name = Bpc.ViewName;
                    view.DetailLevel = ViewDetailLevel.Fine;
                    view.DisplayStyle = DisplayStyle.ShadingWithEdges;

                    // Keep only the building's structure (slabs, roof, columns) as a pale ghost; hide everything else.
                    var fill0 = Bpc.SolidFill(doc);
                    var keep = new HashSet<long> { (long)BuiltInCategory.OST_Floors, (long)BuiltInCategory.OST_Roofs,
                        (long)BuiltInCategory.OST_StructuralColumns, (long)BuiltInCategory.OST_Columns, (long)BuiltInCategory.OST_GenericModel };
                    var ghost = new OverrideGraphicSettings().SetSurfaceForegroundPatternId(fill0)
                        .SetSurfaceForegroundPatternColor(new Color(0xEC, 0xE7, 0xDC)).SetSurfaceTransparency(55)
                        .SetProjectionLineColor(new Color(0xB9, 0xB1, 0xA1));
                    foreach (Category c in doc.Settings.Categories)
                    {
                        try
                        {
                            if (c.CategoryType == CategoryType.Model && keep.Contains(c.Id.Value))
                            { if (c.Id.Value != (long)BuiltInCategory.OST_GenericModel) view.SetCategoryOverrides(c.Id, ghost); }
                            else if (view.CanCategoryBeHidden(c.Id)) view.SetCategoryHidden(c.Id, true);
                        }
                        catch { }
                    }
                    try { view.AreAnnotationCategoriesHidden = true; } catch { }
                    try { view.AreImportCategoriesHidden = true; } catch { }
                    try { view.AreAnalyticalModelCategoriesHidden = true; } catch { }
                    var fill = Bpc.SolidFill(doc);
                    var calc = new SpatialElementGeometryCalculator(doc);
                    foreach (var (t, r, _) in matches)
                    {
                        var text = $"BPC: {t.Pct:F0}% of room electricity used while empty ({t.KwhEmpty:N0} of {t.KwhTotal:N0} kWh, {t.Days} days; ROBOD, Sep-Dec 2021)";
                        r.get_Parameter(BuiltInParameter.ALL_MODEL_INSTANCE_COMMENTS)?.Set(text);
                        Solid? solid = null;
                        try { solid = calc.CalculateSpatialElementGeometry(r).GetGeometry(); } catch { }
                        if (solid == null || solid.Volume <= 0)
                            solid = r.ClosedShell?.OfType<Solid>().FirstOrDefault(s => s.Volume > 0);
                        if (solid == null) continue;
                        var ds = DirectShape.CreateElement(doc, new ElementId(BuiltInCategory.OST_GenericModel));
                        ds.SetShape(new List<GeometryObject> { solid });
                        ds.Name = $"BPC {t.Name}";
                        ds.get_Parameter(BuiltInParameter.ALL_MODEL_INSTANCE_COMMENTS)?.Set(text);
                        var col = Bpc.Ramp(t.Pct);
                        view.SetElementOverrides(ds.Id, new OverrideGraphicSettings()
                            .SetSurfaceForegroundPatternId(fill).SetSurfaceForegroundPatternColor(col)
                            .SetSurfaceTransparency(0).SetProjectionLineColor(new Color(26, 29, 35)));
                    }
                    tx.Commit();
                }
                tg.Assimilate();
            }
            if (interactive) uidoc.ActiveView = view; else uidoc.RequestViewChange(view);
            if (interactive) uidoc.ShowElements(new FilteredElementCollector(doc).OfClass(typeof(DirectShape)).Cast<DirectShape>()
                .Where(d => (d.Name ?? "").StartsWith("BPC ")).Select(d => d.Id).ToList());
            var summary = string.Join("\n", matches.OrderByDescending(m => m.t.Pct).Select(m => $"{m.t.Name}: {m.t.Pct:F0}% used while empty"));
            if (interactive)
                TaskDialog.Show("Building Performance Copilot",
                    $"{matches.Count} of {targets.Count} measured rooms found in the model and coloured.\n\n{summary}\n\nFigures are in each room's Comments. Ctrl+Z undoes everything.");
            return report.ToString();
        }
    }

    [Transaction(TransactionMode.Manual)]
    public sealed class ExportFramesCommand : IExternalCommand
    {
        public Result Execute(ExternalCommandData data, ref string message, ElementSet elements)
        {
            var doc = data.Application.ActiveUIDocument?.Document;
            if (doc == null) { message = "Open the SDE4 model first."; return Result.Failed; }
            var r = Run(doc);
            if (r.StartsWith("FAILED")) { message = r; return Result.Failed; }
            TaskDialog.Show("Building Performance Copilot", r);
            return Result.Succeeded;
        }

        public static string Run(Document doc)
        {
            var view = Bpc.FindView(doc);
            if (view == null) return "FAILED run 'Show results in model' first.";
            var shapes = new FilteredElementCollector(doc, view.Id).OfClass(typeof(DirectShape)).Cast<DirectShape>()
                .Where(d => (d.Name ?? "").StartsWith("BPC ")).ToList();
            BoundingBoxXYZ? bb = null;
            foreach (var s in shapes)
            {
                var b = s.get_BoundingBox(null); if (b == null) continue;
                if (bb == null) bb = new BoundingBoxXYZ { Min = b.Min, Max = b.Max };
                else
                {
                    bb.Min = new XYZ(Math.Min(bb.Min.X, b.Min.X), Math.Min(bb.Min.Y, b.Min.Y), Math.Min(bb.Min.Z, b.Min.Z));
                    bb.Max = new XYZ(Math.Max(bb.Max.X, b.Max.X), Math.Max(bb.Max.Y, b.Max.Y), Math.Max(bb.Max.Z, b.Max.Z));
                }
            }
            var center = bb == null ? XYZ.Zero : (bb.Min + bb.Max) / 2;
            var floors = new FilteredElementCollector(doc, view.Id).OfCategory(BuiltInCategory.OST_Floors).WhereElementIsNotElementType().ToElements();
            BoundingBoxXYZ? fb = null;
            foreach (var f in floors)
            {
                var b = f.get_BoundingBox(null); if (b == null) continue;
                fb = fb == null ? new BoundingBoxXYZ { Min = b.Min, Max = b.Max } : new BoundingBoxXYZ
                {
                    Min = new XYZ(Math.Min(fb.Min.X, b.Min.X), Math.Min(fb.Min.Y, b.Min.Y), Math.Min(fb.Min.Z, b.Min.Z)),
                    Max = new XYZ(Math.Max(fb.Max.X, b.Max.X), Math.Max(fb.Max.Y, b.Max.Y), Math.Max(fb.Max.Z, b.Max.Z))
                };
            }
            if (fb != null) center = (fb.Min + fb.Max) / 2;
            var outDir = Path.Combine(Bpc.Dir, "frames");
            Directory.CreateDirectory(outDir);
            foreach (var f in Directory.GetFiles(outDir)) File.Delete(f);

            // angles: azimuth sweep at a fixed elevation; settings file can override "az0 az1 n elev"
            double az0 = -60, az1 = -20, elev = 32, cropW = 110, shiftY = 0; int n = 41;
            var cfg = Path.Combine(Bpc.Dir, "frames.txt");
            if (File.Exists(cfg))
            {
                var p = File.ReadAllText(cfg).Split(new[] { ' ', '\n', '\r', '\t' }, StringSplitOptions.RemoveEmptyEntries);
                if (p.Length >= 4) { az0 = double.Parse(p[0]); az1 = double.Parse(p[1]); n = int.Parse(p[2]); elev = double.Parse(p[3]); }
                if (p.Length >= 5) cropW = double.Parse(p[4]);
                if (p.Length >= 6) shiftY = double.Parse(p[5]) / 0.3048;
            }
            var log = new StringBuilder();
            using (var tg = new TransactionGroup(doc, "Building Copilot: export frames"))
            {
                tg.Start();
                for (int i = 0; i < n; i++)
                {
                    double az = (az0 + (az1 - az0) * i / Math.Max(1, n - 1)) * Math.PI / 180, el = elev * Math.PI / 180;
                    var dir = new XYZ(Math.Cos(el) * Math.Cos(az), Math.Cos(el) * Math.Sin(az), Math.Sin(el));
                    var eye = center + dir * 500;
                    var forward = (center - eye).Normalize();
                    var up = (XYZ.BasisZ - forward * XYZ.BasisZ.DotProduct(forward)).Normalize();
                    using (var tx = new Transaction(doc, "orient"))
                    {
                        tx.Start();
                        view.SetOrientation(new ViewOrientation3D(eye, up, forward));
                        // fixed-size crop centred on the rooms, so the scale does not jump between frames
                        var cb = view.CropBox;
                        var p = cb.Transform.Inverse.OfPoint(center);
                        double w = cropW / 0.3048, h = w * 9 / 16;
                        view.CropBox = new BoundingBoxXYZ { Transform = cb.Transform, Min = new XYZ(p.X - w / 2, p.Y - h / 2 + shiftY, cb.Min.Z), Max = new XYZ(p.X + w / 2, p.Y + h / 2 + shiftY, cb.Max.Z) };
                        view.CropBoxActive = true;
                        view.CropBoxVisible = false;
                        tx.Commit();
                    }
                    var opts = new ImageExportOptions
                    {
                        ExportRange = ExportRange.SetOfViews, FilePath = Path.Combine(outDir, $"f{i:D3}"),
                        ZoomType = ZoomFitType.FitToPage, PixelSize = 2400, FitDirection = FitDirectionType.Horizontal,
                        ImageResolution = ImageResolution.DPI_150, HLRandWFViewsFileType = ImageFileType.PNG, ShadowViewsFileType = ImageFileType.PNG
                    };
                    opts.SetViewsAndSheets(new List<ElementId> { view.Id });
                    doc.ExportImage(opts);
                    log.AppendLine($"{i} az={az * 180 / Math.PI:F1}");
                }
                tg.RollBack();   // leave the view orientation as it was
            }
            File.WriteAllText(Path.Combine(outDir, "log.txt"), log.ToString());
            return $"Exported {n} frames to {outDir}";
        }
    }
}
