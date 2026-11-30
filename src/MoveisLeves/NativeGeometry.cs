using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using Autodesk.Revit.DB;

namespace MoveisLeves
{
    /// <summary>
    /// Turns the simplified OBJ into native Revit solids (FreeFormElement) inside a family,
    /// so the family gets a real "Material" parameter. Parts that cannot become a closed
    /// solid are imported as before (ImportInstance), so nothing goes missing.
    /// </summary>
    public static class NativeGeometry
    {
        public const string MaterialParamName = "Material";
        const double MetersToFeet = 1.0 / 0.3048;

        public class Result
        {
            public int Solids;
            public int FallbackParts;
            public int Dropped;
            public int SolidFaces;
            public int FailedFaces;
        }

        class Mesh
        {
            public List<XYZ> Verts;
            public Dictionary<string, List<int[]>> ByElem = new Dictionary<string, List<int[]>>();
            public List<string> Order = new List<string>();
        }

        static Mesh LoadMesh(string path)
        {
            ReadObj(path, out List<XYZ> verts, out List<int[]> faces, out List<string> faceElem);
            var m = new Mesh { Verts = verts };
            for (int i = 0; i < faces.Count; i++)
            {
                if (!m.ByElem.TryGetValue(faceElem[i], out var list))
                {
                    m.ByElem[faceElem[i]] = list = new List<int[]>();
                    m.Order.Add(faceElem[i]);
                }
                list.Add(faces[i]);
            }
            return m;
        }

        /// <summary>One try at turning an element's faces into solids (nothing is created yet).</summary>
        class Attempt
        {
            public List<Solid> Solids = new List<Solid>();
            public List<(List<XYZ> verts, List<int[]> part)> Failed = new List<(List<XYZ>, List<int[]>)>();
            public int SolidFaces, FailedFaces, Dropped;
        }

        static Attempt TryElement(Mesh m, string key, double minEdge)
        {
            var a = new Attempt();
            if (!m.ByElem.TryGetValue(key, out var faces)) { a.FailedFaces = int.MaxValue; return a; }
            foreach (List<int[]> part in SplitConnected(m.Verts.Count, faces))
            {
                Solid solid = TryMakeSolid(m.Verts, part, minEdge);
                if (solid != null) { a.Solids.Add(solid); a.SolidFaces += part.Count; }
                // tiny leftover bits (a few faces) are invisible: drop them instead of
                // bringing them in as material-less imported geometry
                else if (part.Count < 20) a.Dropped++;
                else { a.Failed.Add((m.Verts, part)); a.FailedFaces += part.Count; }
            }
            return a;
        }

        public static Result Build(Document fam, string objPath, Func<string, ElementId> importObj)
        {
            LogPath = Path.Combine(Path.GetDirectoryName(objPath), "..", "revit_solidos_log.txt");
            Log("OBJ: " + Path.GetFileName(objPath));
            Mesh main = LoadMesh(objPath);
            Dictionary<string, string> labels = ReadLabels(objPath + ".elements.json");
            double minEdge = fam.Application.ShortCurveTolerance * 1.05;
            // spare triangulations of every element, written by simplificar_modelo.py
            string[] altFiles = Directory.GetFiles(Path.GetDirectoryName(objPath),
                Path.GetFileNameWithoutExtension(objPath) + "_alt*.obj").OrderBy(x => x).ToArray();
            var altMeshes = new Dictionary<string, Mesh>();
            bool single = main.Order.Count == 1;

            var res = new Result();
            var failed = new List<(List<XYZ> verts, List<int[]> part)>();
            FamilyManager fm = fam.FamilyManager;
            foreach (string key in main.Order)
            {
                labels.TryGetValue(key, out string label);
                Log("element " + key + " " + label);
                Attempt best = TryElement(main, key, minEdge);
                foreach (string alt in altFiles)
                {
                    if (best.FailedFaces == 0) break;
                    Log("  Revit rejected part of " + key + ": trying " + Path.GetFileName(alt));
                    if (!altMeshes.TryGetValue(alt, out Mesh am)) altMeshes[alt] = am = LoadMesh(alt);
                    Attempt a = TryElement(am, key, minEdge);
                    if (a.FailedFaces < best.FailedFaces) best = a;
                }

                res.Dropped += best.Dropped;
                res.SolidFaces += best.SolidFaces;
                res.FailedFaces += best.FailedFaces;
                failed.AddRange(best.Failed);
                var created = best.Solids.Select(s => FreeFormElement.Create(fam, s)).ToList();
                res.Solids += created.Count;
                if (created.Count == 0) continue;

                // type parameter (like Blocks families): Edit Type -> Materials and Finishes
                if (fm.CurrentType == null) fm.NewType("Padrão");
                string pname = single || string.IsNullOrEmpty(label)
                    ? MaterialParamName
                    : SafeParamName(MaterialParamName + " " + key.TrimStart('E') + " - " + label);
                FamilyParameter mat = fm.get_Parameter(pname)
                    ?? fm.AddParameter(pname, GroupTypeId.Materials, SpecTypeId.Reference.Material, false);
                foreach (FreeFormElement ffe in created)
                {
                    Parameter p = ffe.get_Parameter(BuiltInParameter.MATERIAL_ID_PARAM);
                    if (p != null) fm.AssociateElementParameterToFamilyParameter(p, mat);
                }
            }

            if (failed.Count > 0)
            {
                string rest = Path.Combine(Path.GetDirectoryName(objPath),
                    Path.GetFileNameWithoutExtension(objPath) + "_partes_nao_solidas.obj");
                WriteObj(rest, failed);
                importObj(rest);
                res.FallbackParts = failed.Count;
            }
            return res;
        }

        static Dictionary<string, string> ReadLabels(string path)
        {
            var d = new Dictionary<string, string>();
            try
            {
                if (!File.Exists(path)) return d;
                using var j = System.Text.Json.JsonDocument.Parse(File.ReadAllText(path));
                foreach (var p in j.RootElement.EnumerateObject()) d[p.Name] = p.Value.GetString();
            }
            catch (Exception ex) { Log("labels: " + ex.Message); }
            return d;
        }

        static string SafeParamName(string s)
        {
            foreach (char c in "\\:{}[]|;<>?`~") s = s.Replace(c, ' ');
            return s.Trim();
        }

        static Solid TryMakeSolid(List<XYZ> verts, List<int[]> faces, double minEdge)
        {
            var b = new TessellatedShapeBuilder
            {
                Target = TessellatedShapeBuilderTarget.Solid,
                // Abort: with Mesh, Revit 2026 threw InternalException even on small valid parts
                Fallback = TessellatedShapeBuilderFallback.Abort,
                GraphicsStyleId = ElementId.InvalidElementId,
            };
            b.OpenConnectedFaceSet(true);
            int added = 0;
            foreach (int[] f in faces)
            {
                var pts = f.Select(i => verts[i]).ToList();
                if (Degenerate(pts, minEdge)) continue;
                b.AddFace(new TessellatedFace(pts, ElementId.InvalidElementId));
                added++;
            }
            b.CloseConnectedFaceSet();
            if (added < 4) return null;
            try
            {
                b.Build();
                TessellatedShapeBuilderResult r = b.GetBuildResult();
                if (r.Outcome != TessellatedShapeBuilderOutcome.Solid)
                {
                    var issues = new List<string>();
                    for (int i = 0; i < r.GetNumberOfFaceSets(); i++)
                        foreach (var issue in r.GetIssuesForFaceSet(i))
                            issues.Add(issue.GetIssueDescription() + " (x" + issue.NumberEncountered + ")");
                    Log($"part with {added} faces: outcome={r.Outcome}, invalidData={r.HasInvalidData}, " +
                        $"issues={issues.Count}: {string.Join(" | ", issues.Take(10))}");
                    return null;
                }
                Solid s = r.GetGeometricalObjects().OfType<Solid>().FirstOrDefault(x => x.Volume > 1e-9);
                Log($"part with {added} faces: solid OK (volume {s?.Volume:F3} ft3)");
                return s;
            }
            catch (Exception ex)
            {
                Log($"part with {added} faces: exception {ex.GetType().Name}: {ex.Message}");
                return null;
            }
        }

        public static string LogPath;
        static void Log(string line)
        {
            try { if (LogPath != null) File.AppendAllText(LogPath, DateTime.Now.ToString("HH:mm:ss ") + line + Environment.NewLine); }
            catch { }
        }

        // Only drop faces with no area. Faces with a few very short edges are kept: skipping
        // them would open a hole and the whole part would stop being a closed solid.
        static bool Degenerate(List<XYZ> p, double minEdge)
        {
            for (int i = 0; i < p.Count; i++)
                if (p[i].IsAlmostEqualTo(p[(i + 1) % p.Count], 1e-9)) return true;
            if (p.Count == 3)
            {
                double area = (p[1] - p[0]).CrossProduct(p[2] - p[0]).GetLength() / 2;
                if (area < 1e-8) return true;
            }
            return false;
        }

        static void ReadObj(string path, out List<XYZ> verts, out List<int[]> faces, out List<string> faceElem)
        {
            verts = new List<XYZ>();
            faces = new List<int[]>();
            faceElem = new List<string>();
            string cur = "E01";
            var ci = CultureInfo.InvariantCulture;
            foreach (string raw in File.ReadLines(path))
            {
                string line = raw.Trim();
                if (line.StartsWith("o ") || line.StartsWith("g "))
                {
                    string n = line.Substring(2).Trim();
                    var mk = System.Text.RegularExpressions.Regex.Match(n, @"^E\d+");
                    if (n.Length > 0) cur = mk.Success ? mk.Value : n;
                }
                else if (line.StartsWith("v "))
                {
                    string[] t = line.Split(' ', StringSplitOptions.RemoveEmptyEntries);
                    verts.Add(new XYZ(double.Parse(t[1], ci) * MetersToFeet,
                                      double.Parse(t[2], ci) * MetersToFeet,
                                      double.Parse(t[3], ci) * MetersToFeet));
                }
                else if (line.StartsWith("f "))
                {
                    string[] t = line.Split(' ', StringSplitOptions.RemoveEmptyEntries);
                    var idx = new List<int>();
                    for (int i = 1; i < t.Length; i++)
                    {
                        int v = int.Parse(t[i].Split('/')[0], ci);
                        idx.Add(v > 0 ? v - 1 : verts.Count + v);
                    }
                    for (int i = 1; i + 1 < idx.Count; i++)   // triangulate fans
                    {
                        faces.Add(new[] { idx[0], idx[i], idx[i + 1] });
                        faceElem.Add(cur);
                    }
                }
            }
        }

        static List<List<int[]>> SplitConnected(int nv, List<int[]> faces)
        {
            int[] parent = Enumerable.Range(0, nv).ToArray();
            int Find(int a) { while (parent[a] != a) { parent[a] = parent[parent[a]]; a = parent[a]; } return a; }
            foreach (int[] f in faces)
                for (int i = 1; i < f.Length; i++)
                {
                    int ra = Find(f[0]), rb = Find(f[i]);
                    if (ra != rb) parent[rb] = ra;
                }
            return faces.GroupBy(f => Find(f[0])).Select(g => g.ToList()).ToList();
        }

        static void WriteObj(string path, List<(List<XYZ> verts, List<int[]> part)> parts)
        {
            using var w = new StreamWriter(path);
            var ci = CultureInfo.InvariantCulture;
            int next = 1;
            foreach (var (verts, part) in parts)   // each part may come from a different mesh
            {
                var map = new Dictionary<int, int>();
                foreach (int[] f in part)
                    foreach (int i in f)
                        if (!map.ContainsKey(i))
                        {
                            map[i] = next++;
                            XYZ p = verts[i];
                            w.WriteLine(string.Format(ci, "v {0:F6} {1:F6} {2:F6}",
                                p.X / MetersToFeet, p.Y / MetersToFeet, p.Z / MetersToFeet));
                        }
                foreach (int[] f in part)
                    w.WriteLine("f " + string.Join(" ", f.Select(i => map[i])));
            }
        }
    }
}
