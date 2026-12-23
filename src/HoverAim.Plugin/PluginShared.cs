using HoverAim.Core;
using HoverAim.Core.Filter;
using HoverAim.Core.Log;
using OpenTabletDriver.Plugin.Tablet;

namespace HoverAim.Plugin;

/// <summary>State shared by the logger and the filter inside the daemon.</summary>
internal static class PluginShared
{
    public static readonly IClock Clock = new SystemClock();

    private static string SettingsPath
    {
        get
        {
            var xdg = Environment.GetEnvironmentVariable("XDG_CONFIG_HOME");
            var config = string.IsNullOrEmpty(xdg)
                ? Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), ".config")
                : xdg;
            return Path.Combine(config, "OpenTabletDriver", "settings.json");
        }
    }

    public static SessionLog SessionFor(TabletReference tablet) =>
        SessionLog.ConfigureShared(() => HeaderFor(tablet));

    private static LogHeader HeaderFor(TabletReference tablet)
    {
        var d = tablet.Properties.Specifications.Digitizer;
        string settings;
        try { settings = File.ReadAllText(SettingsPath); }
        catch { settings = ""; }
        var name = tablet.Properties.Name ?? "";
        var filter = FilterParams.FromOtdSettings(settings, name, path => File.Exists(path) ? File.ReadAllText(path) : null);
        return new LogHeader(LogHeader.CurrentVersion, name,
            d.Width, d.Height, d.MaxX, d.MaxY, 0, settings, filter?.ToJson());
    }
}
