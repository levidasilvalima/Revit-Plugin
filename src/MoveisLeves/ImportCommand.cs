using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Reflection;
using System.Text;
using System.Text.Json;
using System.Windows.Forms;
using Autodesk.Revit.ApplicationServices;
using Autodesk.Revit.Attributes;
using Autodesk.Revit.DB;
using Autodesk.Revit.UI;
using View = Autodesk.Revit.DB.View;
using TaskDialog = Autodesk.Revit.UI.TaskDialog;
using Application = System.Windows.Forms.Application;

namespace MoveisLeves
{
    public class Piece
    {
        public int Index;
        public string Name;
        public int[] DimsCm;
        public int Faces;
        public string Obj;
        public string Preview;
    }

    [Transaction(TransactionMode.Manual)]
    public class ImportCommand : IExternalCommand
    {
        const string Title = "Móveis Leves";

        public Result Execute(ExternalCommandData data, ref string message, ElementSet elements)
        {
            UIApplication uiapp = data.Application;
            UIDocument uidoc = uiapp.ActiveUIDocument;
            if (uidoc == null)
            {
                TaskDialog.Show(Title, "Abra um projeto (ou uma família) antes de importar.");
                return Result.Cancelled;
            }
            Document doc = uidoc.Document;
            bool intoFamily = doc.IsFamilyDocument;

            if (!OptionalFunctionalityUtils.IsOBJImportLinkAvailable())
            {
                TaskDialog.Show(Title, "Esta instalação do Revit não tem a importação de OBJ disponível.");
                return Result.Failed;
            }

            Settings s = Settings.Load();
            string input;
            using (var f = new OptionsForm(s, intoFamily))
            {
                if (f.ShowDialog() != DialogResult.OK) return Result.Cancelled;
                input = f.InputFile;
            }
            s.Save();

            string work = Path.Combine(Path.GetTempPath(), "MoveisLeves", DateTime.Now.ToString("yyyyMMdd_HHmmss"));
            Directory.CreateDirectory(work);
            string baseName = SafeName(GuessName(input));

            // ---------- 1. prepare source file ----------
            string src;
            try
            {
                src = PrepareSource(input, work);
            }
            catch (Exception ex)
            {
                TaskDialog.Show(Title, ex.Message);
                return Result.Failed;
            }

            // ---------- 2. run Blender ----------
            string outDir = Path.Combine(work, "saida");
            string log = Path.Combine(work, "blender_log.txt");
            List<Piece> pieces;
            using (var progress = new ProgressForm())
            {
                progress.Show();
                progress.SetText("Simplificando \"" + baseName + "\" no Blender…\n" +
                                 "Modelos grandes podem levar 1 a 3 minutos. O Revit fica parado enquanto isso.");
                int code = RunBlender(s.BlenderPath, src, outDir, s.Faces, baseName, log, progress);
                progress.Close();
                string manifest = Path.Combine(outDir, "pecas.json");
                if (code != 0 || !File.Exists(manifest))
                {
                    TaskDialog.Show(Title, "O Blender não conseguiu processar o arquivo.\n\nDetalhes em:\n" + log);
                    return Result.Failed;
                }
                pieces = ReadManifest(manifest, s.Faces);
            }
            if (pieces.Count == 0)
            {
                TaskDialog.Show(Title, "Nenhuma peça 3D foi encontrada no arquivo.\n\nDetalhes em:\n" + log);
                return Result.Failed;
            }

            // ---------- 3. choose pieces ----------
            List<Piece> chosen = pieces;
            if (pieces.Count > 1)
            {
                using var picker = new PiecePickerForm(pieces);
                if (picker.ShowDialog() != DialogResult.OK) return Result.Cancelled;
                chosen = picker.Selected;
            }

            // ---------- 4. into Revit ----------
            LastSolids = LastFallback = LastSolidFaces = LastFailedFaces = 0;
            try
            {
                if (intoFamily)
                {
                    ImportIntoFamily(doc, uidoc.ActiveView, chosen);
                    TaskDialog.Show(Title, chosen.Count + " modelo(s) importado(s) nesta família.\n\n" + GeometryNote());
                    return Result.Succeeded;
                }

                string template = FindTemplate(uiapp.Application);
                if (template == null) return Result.Cancelled;
                Directory.CreateDirectory(s.FamilyFolder);

                var created = new List<(string name, FamilySymbol sym)>();
                foreach (Piece p in chosen)
                {
                    string famName = chosen.Count == 1 && pieces.Count == 1 ? baseName : SafeName(p.Name);
                    string rfa = UniquePath(Path.Combine(s.FamilyFolder, famName + ".rfa"));
                    FamilySymbol sym = CreateFamily(uiapp.Application, doc, template, p.Obj, rfa);
                    if (sym != null) created.Add((Path.GetFileNameWithoutExtension(rfa), sym));
                }

                if (created.Count == 0)
                {
                    TaskDialog.Show(Title, "Nenhuma família foi criada.");
                    return Result.Failed;
                }

                string msg = "Família(s) criada(s) e carregada(s) no projeto:\n\n" +
                             string.Join("\n", created.Select(c => "• " + c.name)) +
                             "\n\n" + GeometryNote() +
                             "\n\nArquivos salvos em:\n" + s.FamilyFolder +
                             "\n\nClique no projeto para posicionar" + (created.Count > 1 ? " a primeira (as outras estão no Navegador de projeto, em Famílias → Mobiliário)." : ".");
                TaskDialog.Show(Title, msg);
                try { uidoc.PromptForFamilyInstancePlacement(created[0].sym); }
                catch (Autodesk.Revit.Exceptions.OperationCanceledException) { }
                return Result.Succeeded;
            }
            catch (Exception ex)
            {
                message = ex.Message;
                TaskDialog.Show(Title, "Erro ao criar a família:\n" + ex.Message + "\n\nArquivos temporários em:\n" + work);
                return Result.Failed;
            }
        }

        // ---------------------------------------------------------------------

        static string GuessName(string input)
        {
            string n = Path.GetFileNameWithoutExtension(input);
            if (n.Equals("model", StringComparison.OrdinalIgnoreCase))
                n = new DirectoryInfo(Path.GetDirectoryName(input)).Name;
            return n;
        }

        static string SafeName(string n)
        {
            foreach (char c in Path.GetInvalidFileNameChars()) n = n.Replace(c, '_');
            n = n.Trim().TrimEnd('.');
            return n.Length == 0 ? "Movel" : n;
        }

        static string UniquePath(string path)
        {
            if (!File.Exists(path)) return path;
            string dir = Path.GetDirectoryName(path), name = Path.GetFileNameWithoutExtension(path);
            for (int i = 2; ; i++)
            {
                string p = Path.Combine(dir, $"{name} ({i}).rfa");
                if (!File.Exists(p)) return p;
            }
        }

        static byte[] Head(string path, int n)
        {
            using var fs = File.OpenRead(path);
            var b = new byte[n];
            int read = fs.Read(b, 0, n);
            return b.Take(read).ToArray();
        }

        static bool IsZip(string path)
        {
            byte[] b = Head(path, 4);
            return b.Length == 4 && b[0] == 'P' && b[1] == 'K' && b[2] == 3 && b[3] == 4;
        }

        static bool IsSketchUp(string path)
        {
            // .skp files start with 0xFF 0xFE 0xFF and the UTF-16 text "SketchUp Model"
            byte[] b = Head(path, 40);
            return b.Length > 3 && b[0] == 0xFF && b[1] == 0xFE && b[2] == 0xFF;
        }

        /// <summary>Returns a .dae or .obj path Blender can read. Zips are unpacked into the work folder.</summary>
        static string PrepareSource(string input, string work)
        {
            // Decide by content, not extension: a 3D Warehouse .zip renamed to .dae is still a zip.
            if (!IsZip(input))
            {
                if (IsSketchUp(input))
                    throw new InvalidOperationException("Este arquivo é do SketchUp (.skp), não Collada.\n" +
                                                        "No 3D Warehouse, baixe o modelo na opção \"Collada (.dae)\".");
                return input;
            }
            using ZipArchive zip = ZipFile.OpenRead(input);
            ZipArchiveEntry model = zip.Entries
                .Where(e => e.FullName.EndsWith(".dae", StringComparison.OrdinalIgnoreCase) ||
                            e.FullName.EndsWith(".obj", StringComparison.OrdinalIgnoreCase))
                .OrderByDescending(e => e.Length)
                .FirstOrDefault();
            if (model == null)
                throw new InvalidOperationException("O .zip não tem nenhum arquivo .dae ou .obj.\n" +
                                                    "No 3D Warehouse, baixe o modelo na opção \"Collada (.dae)\".");
            string dest = Path.Combine(work, "origem", Path.GetFileName(model.FullName));
            Directory.CreateDirectory(Path.GetDirectoryName(dest));
            model.ExtractToFile(dest, true);
            return dest;
        }

        static int RunBlender(string blender, string src, string outDir, int faces, string name, string log, ProgressForm progress)
        {
            string scripts = Path.Combine(Path.GetDirectoryName(Assembly.GetExecutingAssembly().Location), "scripts");
            var psi = new ProcessStartInfo(blender)
            {
                UseShellExecute = false,
                CreateNoWindow = true,
                RedirectStandardOutput = true,
                RedirectStandardError = true,
            };
            foreach (string a in new[] { "-b", "--factory-startup", "--python", Path.Combine(scripts, "simplificar_modelo.py"),
                                         "--", src, outDir, faces.ToString() })
                psi.ArgumentList.Add(a);
            psi.Environment["MOVEIS_NOME"] = name;

            var sb = new StringBuilder();
            using var proc = new Process { StartInfo = psi };
            proc.OutputDataReceived += (o, e) => { if (e.Data != null) lock (sb) sb.AppendLine(e.Data); };
            proc.ErrorDataReceived += (o, e) => { if (e.Data != null) lock (sb) sb.AppendLine(e.Data); };
            proc.Start();
            proc.BeginOutputReadLine();
            proc.BeginErrorReadLine();
            var sw = Stopwatch.StartNew();
            while (!proc.WaitForExit(150))
            {
                Application.DoEvents();
                if (sw.Elapsed > TimeSpan.FromMinutes(20))
                {
                    try { proc.Kill(true); } catch { }
                    lock (sb) sb.AppendLine("TIMEOUT after 20 minutes");
                    break;
                }
            }
            proc.WaitForExit();
            lock (sb) File.WriteAllText(log, sb.ToString());
            return proc.HasExited ? proc.ExitCode : -1;
        }

        static List<Piece> ReadManifest(string path, int faces)
        {
            var list = new List<Piece>();
            using JsonDocument j = JsonDocument.Parse(File.ReadAllText(path));
            foreach (JsonElement p in j.RootElement.GetProperty("pieces").EnumerateArray())
            {
                JsonElement v = p.GetProperty("versions").EnumerateArray()
                    .OrderBy(x => Math.Abs(x.GetProperty("target").GetInt32() - faces)).First();
                list.Add(new Piece
                {
                    Index = p.GetProperty("index").GetInt32(),
                    Name = p.GetProperty("name").GetString(),
                    DimsCm = p.GetProperty("dims_cm").EnumerateArray().Select(x => x.GetInt32()).ToArray(),
                    Faces = v.GetProperty("faces").GetInt32(),
                    Obj = v.GetProperty("obj").GetString(),
                    Preview = v.GetProperty("preview").GetString(),
                });
            }
            return list;
        }

        static string FindTemplate(Autodesk.Revit.ApplicationServices.Application app)
        {
            string[] wanted = { "Mobiliário métrico.rft", "Metric Furniture.rft", "Mobiliário.rft", "Furniture.rft" };
            var roots = new List<string>();
            if (!string.IsNullOrEmpty(app.FamilyTemplatePath) && Directory.Exists(app.FamilyTemplatePath))
            {
                roots.Add(app.FamilyTemplatePath);
                string parent = Path.GetDirectoryName(app.FamilyTemplatePath.TrimEnd('\\'));
                if (parent != null) roots.Add(parent);
            }
            string pd = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.CommonApplicationData),
                                     "Autodesk", "RVT " + app.VersionNumber, "Family Templates");
            if (Directory.Exists(pd)) roots.Add(pd);

            foreach (string w in wanted)
                foreach (string r in roots)
                {
                    string hit = Directory.EnumerateFiles(r, w, SearchOption.AllDirectories).FirstOrDefault();
                    if (hit != null) return hit;
                }

            using var d = new OpenFileDialog
            {
                Title = "Não achei o template \"Mobiliário métrico\" — escolha um template de família (.rft)",
                Filter = "Template de família (*.rft)|*.rft",
            };
            return d.ShowDialog() == DialogResult.OK ? d.FileName : null;
        }

        static OBJImportOptions ObjOptions() => new OBJImportOptions
        {
            Unit = ImportUnit.Meter,
            Placement = ImportPlacement.Origin,
        };

        static View PlanView(Document d) =>
            new FilteredElementCollector(d).OfClass(typeof(ViewPlan)).Cast<View>().FirstOrDefault(v => !v.IsTemplate);

        static FamilySymbol CreateFamily(Autodesk.Revit.ApplicationServices.Application app, Document project,
                                         string template, string obj, string rfa)
        {
            Document fam = app.NewFamilyDocument(template);
            try
            {
                using (var t = new Transaction(fam, "Criar geometria do móvel"))
                {
                    t.Start();
                    View pv = PlanView(fam);
                    var r = NativeGeometry.Build(fam, obj, path => fam.Import(path, ObjOptions(), pv));
                    LastSolids += r.Solids;
                    LastFallback += r.FallbackParts; LastSolidFaces += r.SolidFaces; LastFailedFaces += r.FailedFaces; LastLog = NativeGeometry.LogPath;
                    t.Commit();
                }
                fam.SaveAs(rfa, new SaveAsOptions { OverwriteExistingFile = true });
                Family loaded = fam.LoadFamily(project, new OverwriteLoadOptions());
                if (loaded == null) return null;
                var sym = project.GetElement(loaded.GetFamilySymbolIds().First()) as FamilySymbol;
                if (sym != null && !sym.IsActive)
                {
                    using var t = new Transaction(project, "Ativar família");
                    t.Start();
                    sym.Activate();
                    t.Commit();
                }
                return sym;
            }
            finally
            {
                fam.Close(false);
            }
        }

        static void ImportIntoFamily(Document fam, View active, List<Piece> pieces)
        {
            View v = active is ViewPlan && !active.IsTemplate ? active : PlanView(fam);
            using var t = new Transaction(fam, "Criar geometria do móvel");
            t.Start();
            foreach (Piece p in pieces)
            {
                var r = NativeGeometry.Build(fam, p.Obj, path => fam.Import(path, ObjOptions(), v));
                LastSolids += r.Solids;
                LastFallback += r.FallbackParts; LastSolidFaces += r.SolidFaces; LastFailedFaces += r.FailedFaces; LastLog = NativeGeometry.LogPath;
            }
            t.Commit();
        }

        static int LastSolids, LastFallback, LastSolidFaces, LastFailedFaces;
        static string LastLog;

        static string GeometryNote()
        {
            int total = LastSolidFaces + LastFailedFaces;
            int pct = total == 0 ? 0 : (int)Math.Round(100.0 * LastSolidFaces / total);
            string where = "Editar tipo → Materiais e acabamentos → \"" + NativeGeometry.MaterialParamName + "\"";
            if (LastSolids > 0 && LastFallback == 0)
                return "Toda a geometria virou sólido do Revit: o material pode ser trocado em " + where + ".";
            if (LastSolids > 0)
                return "Só " + pct + "% da geometria virou sólido (material editável em " + where + "). " +
                       "O resto não fechou como sólido e entrou como importação, sem material editável. " +
                       "Tente outro nível de detalhe (6000 ou 12000 costumam funcionar melhor).\n\nDetalhes: " + LastLog;
            return "Não foi possível criar sólidos: o modelo entrou como importação, sem material editável. " +
                   "Tente outro nível de detalhe.\n\nDetalhes: " + LastLog;
        }
        class OverwriteLoadOptions : IFamilyLoadOptions
        {
            public bool OnFamilyFound(bool familyInUse, out bool overwriteParameterValues)
            {
                overwriteParameterValues = true;
                return true;
            }

            public bool OnSharedFamilyFound(Family sharedFamily, bool familyInUse, out FamilySource source,
                                            out bool overwriteParameterValues)
            {
                source = FamilySource.Family;
                overwriteParameterValues = true;
                return true;
            }
        }
    }
}
