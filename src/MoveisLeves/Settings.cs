using System;
using System.IO;
using System.Linq;
using System.Text.Json;

namespace MoveisLeves
{
    /// <summary>Remembered choices, stored in %AppData%\MoveisLeves\config.json.</summary>
    public class Settings
    {
        public string BlenderPath { get; set; } = "";
        public string FamilyFolder { get; set; } = "";
        public int Faces { get; set; } = 3000;
        public string LastInputFolder { get; set; } = "";

        static string FilePath => Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData), "MoveisLeves", "config.json");

        public static Settings Load()
        {
            Settings s = null;
            try
            {
                if (File.Exists(FilePath))
                    s = JsonSerializer.Deserialize<Settings>(File.ReadAllText(FilePath));
            }
            catch { }
            s ??= new Settings();
            if (string.IsNullOrEmpty(s.FamilyFolder))
                s.FamilyFolder = Path.Combine(
                    Environment.GetFolderPath(Environment.SpecialFolder.MyDocuments), "Moveis Leves");
            if (string.IsNullOrEmpty(s.BlenderPath) || !File.Exists(s.BlenderPath))
                s.BlenderPath = FindBlender() ?? "";
            return s;
        }

        public void Save()
        {
            try
            {
                Directory.CreateDirectory(Path.GetDirectoryName(FilePath));
                File.WriteAllText(FilePath, JsonSerializer.Serialize(this, new JsonSerializerOptions { WriteIndented = true }));
            }
            catch { }
        }

        /// <summary>Newest blender.exe under Program Files\Blender Foundation (or Steam / WindowsApps-free installs).</summary>
        public static string FindBlender()
        {
            var roots = new[]
            {
                Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles), "Blender Foundation"),
                Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Programs", "Blender Foundation"),
            };
            foreach (var root in roots)
            {
                if (!Directory.Exists(root)) continue;
                var exe = Directory.GetDirectories(root)
                    .OrderByDescending(d => d, StringComparer.OrdinalIgnoreCase)
                    .Select(d => Path.Combine(d, "blender.exe"))
                    .FirstOrDefault(File.Exists);
                if (exe != null) return exe;
            }
            return null;
        }
    }
}
