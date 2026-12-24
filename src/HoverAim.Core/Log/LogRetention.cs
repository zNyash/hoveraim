using System.Text.Json;

namespace HoverAim.Core.Log;

/// <summary>
/// Keeps the logs folder small: deletes the logs `hoveraim` listed in unused.txt (checked, no play in them), then the
/// oldest until at most max_logs are left. Only *.haim files directly in the logs folder are touched (not old/), and
/// never the file being written. Never throws: a failure goes to the warn callback.
/// </summary>
public static class LogRetention
{
    public const string UnusedFile = "unused.txt";
    public const int DefaultMaxLogs = 100;

    /// <summary>Returns the names deleted, in the order they were deleted.</summary>
    public static IReadOnlyList<string> Run(string logsDir, string? activeFile, int maxLogs, Action<string>? warn = null)
    {
        var deleted = new List<string>();
        try
        {
            if (!Directory.Exists(logsDir)) return deleted;
            if (maxLogs < 1) maxLogs = DefaultMaxLogs;
            var active = activeFile == null ? null : Path.GetFileName(activeFile);
            var present = Directory.EnumerateFiles(logsDir, "*.haim").Select(Path.GetFileName).OfType<string>()
                .ToHashSet(StringComparer.Ordinal);

            var listed = ReadUnused(logsDir, warn);
            var keepListed = new List<string>();
            foreach (var name in listed)
            {
                if (!present.Contains(name)) continue; // already gone (or never a log here)
                if (name == active) { keepListed.Add(name); continue; }
                if (TryDelete(logsDir, name, warn)) { deleted.Add(name); present.Remove(name); }
                else keepListed.Add(name);
            }

            var others = present.Where(n => n != active).Order(StringComparer.Ordinal).ToList(); // names are UTC times
            var room = maxLogs - (active != null && present.Contains(active) ? 1 : 0);
            foreach (var name in others.Take(Math.Max(0, others.Count - Math.Max(0, room))))
            {
                if (TryDelete(logsDir, name, warn)) { deleted.Add(name); keepListed.Remove(name); }
            }

            if (listed.Count > 0 || File.Exists(Path.Combine(logsDir, UnusedFile)))
                WriteUnused(logsDir, keepListed.Distinct().ToList(), warn);
        }
        catch (Exception e)
        {
            warn?.Invoke($"HoverAim log cleanup failed: {e.Message}");
        }
        return deleted;
    }

    /// <summary>max_logs from HoverAim's settings.json text; 100 when missing or not a whole number above 0.</summary>
    public static int MaxLogsFrom(string? settingsJson)
    {
        if (string.IsNullOrWhiteSpace(settingsJson)) return DefaultMaxLogs;
        try
        {
            using var doc = JsonDocument.Parse(settingsJson);
            if (doc.RootElement.ValueKind == JsonValueKind.Object &&
                doc.RootElement.TryGetProperty("max_logs", out var v) &&
                v.ValueKind == JsonValueKind.Number && v.TryGetInt32(out var n) && n >= 1)
                return n;
        }
        catch (JsonException) { }
        return DefaultMaxLogs;
    }

    /// <summary>max_logs from the settings.json in HoverAim's data folder.</summary>
    public static int MaxLogsFromSettingsFile(string path)
    {
        try { return MaxLogsFrom(File.Exists(path) ? File.ReadAllText(path) : null); }
        catch { return DefaultMaxLogs; }
    }

    /// <summary>A plain log file name: no folders, ends in .haim.</summary>
    private static bool IsLogName(string name) =>
        name.EndsWith(".haim", StringComparison.Ordinal) && name.IndexOfAny(['/', '\\', ':', '\0']) < 0 &&
        name != ".haim" && !name.StartsWith("..", StringComparison.Ordinal);

    private static List<string> ReadUnused(string logsDir, Action<string>? warn)
    {
        var path = Path.Combine(logsDir, UnusedFile);
        try
        {
            if (!File.Exists(path)) return [];
            return File.ReadAllLines(path).Select(l => l.Trim()).Where(IsLogName).Distinct().ToList();
        }
        catch (Exception e)
        {
            warn?.Invoke($"HoverAim could not read {path}: {e.Message}");
            return [];
        }
    }

    private static void WriteUnused(string logsDir, List<string> names, Action<string>? warn)
    {
        var path = Path.Combine(logsDir, UnusedFile);
        try
        {
            var tmp = path + ".tmp";
            File.WriteAllLines(tmp, names);
            File.Move(tmp, path, overwrite: true);
        }
        catch (Exception e)
        {
            warn?.Invoke($"HoverAim could not update {path}: {e.Message}");
        }
    }

    private static bool TryDelete(string logsDir, string name, Action<string>? warn)
    {
        try
        {
            File.Delete(Path.Combine(logsDir, name));
            return true;
        }
        catch (Exception e)
        {
            warn?.Invoke($"HoverAim could not delete old log {name}: {e.Message}");
            return false;
        }
    }
}
