using HoverAim.Core;
using HoverAim.Core.Filter;
using HoverAim.Core.Log;
using OpenTabletDriver.Plugin.Tablet;

namespace HoverAim.Plugin;

/// <summary>State shared by the logger and the filter inside the daemon.</summary>
internal static class PluginShared
{
    public static readonly IClock Clock = new SystemClock();

    // The logger beats on every report; the filter logs its output only while the logger is alive.
    public static readonly LoggerHeartbeat LoggerHeartbeat = new();

    // Logs only while osu! runs: process names are checked every 2 s, osu!'s memory is never read.
    private static readonly OsuGate Gate = new(OsuProcess.ForThisOs());

    public static SessionLog SessionFor(TabletReference tablet) =>
        SessionLog.ConfigureShared(() => HeaderFor(tablet), Gate.ShouldLog,
            msg => OpenTabletDriver.Plugin.Log.Write("HoverAim", msg, OpenTabletDriver.Plugin.LogLevel.Warning));

    private static LogHeader HeaderFor(TabletReference tablet)
    {
        var d = tablet.Properties.Specifications.Digitizer;
        string settings;
        try { settings = File.ReadAllText(HoverAimPaths.OtdSettingsFile); }
        catch { settings = ""; }
        var name = tablet.Properties.Name ?? "";
        var filter = FilterParams.FromOtdSettings(settings, name);
        return new LogHeader(LogHeader.CurrentVersion, name,
            d.Width, d.Height, d.MaxX, d.MaxY, 0, settings, filter?.ToJson());
    }
}
