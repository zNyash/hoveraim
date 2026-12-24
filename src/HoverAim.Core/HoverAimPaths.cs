namespace HoverAim.Core;

/// <summary>
/// Where HoverAim keeps its files (logs and the habit curve `hoveraim fit` saves) and where OTD keeps its
/// settings. The same rules as the tool's hoveraim/paths.py, so plugin and tool agree:
/// Linux: $XDG_DATA_HOME/hoveraim (default ~/.local/share/hoveraim) and $XDG_CONFIG_HOME/OpenTabletDriver
/// (default ~/.config/OpenTabletDriver). Windows: %LOCALAPPDATA%\HoverAim and %LOCALAPPDATA%\OpenTabletDriver.
/// </summary>
public static class HoverAimPaths
{
    private static string Home => Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);

    public static string DataDirectory =>
        DataDirectoryFor(Environment.GetEnvironmentVariable, OperatingSystem.IsWindows(), Home);

    public static string OtdSettingsFile =>
        OtdSettingsFileFor(Environment.GetEnvironmentVariable, OperatingSystem.IsWindows(), Home);

    public static string HabitFile => Path.Combine(DataDirectory, "params.json");

    /// <summary>The data folder for the given environment and OS (tests pass their own).</summary>
    public static string DataDirectoryFor(Func<string, string?> env, bool windows, string home) =>
        windows
            ? Join(true, LocalAppData(env, home), "HoverAim")
            : Join(false, XdgBase(env, "XDG_DATA_HOME", home, ".local", "share"), "hoveraim");

    /// <summary>OTD's settings.json for the given environment and OS (tests pass their own).</summary>
    public static string OtdSettingsFileFor(Func<string, string?> env, bool windows, string home) =>
        windows
            ? Join(true, LocalAppData(env, home), "OpenTabletDriver", "settings.json")
            : Join(false, XdgBase(env, "XDG_CONFIG_HOME", home, ".config"), "OpenTabletDriver", "settings.json");

    private static string LocalAppData(Func<string, string?> env, string home)
    {
        var v = env("LOCALAPPDATA");
        return string.IsNullOrEmpty(v) ? Join(true, home, "AppData", "Local") : v;
    }

    /// <summary>The XDG variable when it holds an absolute path (the spec says to ignore others), else home/default.</summary>
    private static string XdgBase(Func<string, string?> env, string name, string home, params string[] fallback)
    {
        var v = env(name);
        return !string.IsNullOrEmpty(v) && v.StartsWith('/') ? v : Join(false, [home, .. fallback]);
    }

    /// <summary>Joins with the separator of the OS asked for, not the one running (so tests run anywhere).</summary>
    private static string Join(bool windows, params string[] parts)
    {
        var sep = windows ? '\\' : '/';
        var trim = windows ? new[] { '\\', '/' } : new[] { '/' };
        var s = parts[0].Length > 1 ? parts[0].TrimEnd(trim) : parts[0];
        for (var i = 1; i < parts.Length; i++)
            s = s.EndsWith(sep) ? s + parts[i] : s + sep + parts[i];
        return s;
    }

    /// <summary>The habit file's text, or null when it is missing or can't be read.</summary>
    public static string? ReadHabitFile()
    {
        try
        {
            return File.Exists(HabitFile) ? File.ReadAllText(HabitFile) : null;
        }
        catch
        {
            return null;
        }
    }
}
