using System.Numerics;
using HoverAim.Core.Log;

namespace HoverAim.Core.Filter;

/// <summary>Runs the exact runtime filter over logged raw reports, sampling at outHz like the OTD plugin does.</summary>
public static class Simulator
{
    private const double UnixEpochSeconds = 62135596800.0;

    public static double UnixSeconds(long utcTicks) => utcTicks / (double)TimeSpan.TicksPerSecond - UnixEpochSeconds;

    /// <returns>(UTC unix seconds, position in tablet mm). No samples while the pen is out of range.</returns>
    public static IReadOnlyList<(double T, Vector2 Mm)> Run(IReadOnlyList<LogRecord> records, LogHeader h,
        FilterParams p, double outHz)
    {
        var raw = records.Where(r => (r.Flags & RecordFlags.FilteredOutput) == 0).ToList();
        var result = new List<(double, Vector2)>();
        if (raw.Count == 0) return result;
        var upmmX = h.DigitizerMaxX / h.DigitizerWidthMm;
        var upmmY = h.DigitizerMaxY / h.DigitizerHeightMm;
        var f = new AimFilter(p);
        var t0 = UnixSeconds(raw[0].UtcTicks);
        var tEnd = UnixSeconds(raw[^1].UtcTicks);
        var gap = p.GapResetMs / 1000.0;
        var j = 0;
        var lastPush = double.NegativeInfinity;
        for (var k = 0; ; k++)
        {
            var T = t0 + k / outHz;
            if (T > tEnd) break;
            while (j < raw.Count && UnixSeconds(raw[j].UtcTicks) <= T)
            {
                var r = raw[j++];
                lastPush = UnixSeconds(r.UtcTicks);
                f.Push(lastPush, new Vector2(r.X / upmmX, r.Y / upmmY));
            }
            if (T - lastPush > gap) continue; // pen out of range: nothing reaches the game
            result.Add((T, f.Sample(T)));
        }
        return result;
    }
}
