using HoverAim.Core;
using HoverAim.Core.Filter;
using HoverAim.Core.Log;
using OpenTabletDriver.Plugin.Tablet;

namespace HoverAim.Plugin;

/// <summary>State shared by the logger and the filter inside the daemon.</summary>
internal static class PluginShared
{
    public static readonly IClock Clock = new SystemClock();

    // The logger beats on every report; the filter logs only while the logger is alive.
    public static readonly LoggerHeartbeat LoggerHeartbeat = new();

    public static readonly RawPenWriterChoice RawPenWriter = new(LoggerHeartbeat);

    // Logs only while osu! runs: process names are checked every 2 s, osu!'s memory is never read.
    private static readonly OsuGate Gate = new(OsuProcess.ForThisOs());

    /// <summary>What the running filter was set up with (null while it is off); the log header records this.</summary>
    public static readonly ActiveFilterParams ActiveParams = new();

    private static readonly Func<DateTime, bool> GateFn = Gate.ShouldLog;
    private static readonly Action<string> Warn =
        msg => OpenTabletDriver.Plugin.Log.Write("HoverAim", msg, OpenTabletDriver.Plugin.LogLevel.Warning);

    /// <summary>The tablet whose Logger reported last. A log file starting now names this one.</summary>
    private static volatile TabletReference? _reporting;

    /// <summary>The one session for this daemon, composed here.</summary>
    public static readonly SharedSession Session = new(HeaderForReporting, GateFn, Warn);

    /// <summary>Notes which tablet is reporting, then returns the session. After the first call it is a field read.</summary>
    public static SessionLog SessionFor(TabletReference tablet)
    {
        _reporting = tablet;
        return Session.Get();
    }

    private static LogHeader HeaderForReporting() => HeaderFor(_reporting!);

    public static TabletGeometry GeometryOf(TabletReference tablet)
    {
        var d = tablet.Properties.Specifications.Digitizer;
        return new TabletGeometry(d.Width, d.Height, d.MaxX, d.MaxY);
    }

    private static LogHeader HeaderFor(TabletReference tablet)
    {
        var g = GeometryOf(tablet);
        string settings;
        try { settings = File.ReadAllText(HoverAimPaths.OtdSettingsFile); }
        catch { settings = ""; }
        var name = tablet.Properties.Name ?? "";
        return new LogHeader(LogHeader.CurrentVersion, name,
            g.WidthMm, g.HeightMm, g.MaxX, g.MaxY, 0, settings, ActiveParams.HeaderJson(settings, name, Clock.UtcNowTicks));
    }
}
