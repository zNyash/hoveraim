using System.Globalization;
using HoverAim.Core.Filter;
using HoverAim.Core.Sim;
using HoverAim.Core.Log;

namespace HoverAim.Core.Tests;

/// <summary>The fixed log and requests behind the simulator's golden .bin files (Golden/*.bin were made by the
/// simulator as it was before the pen-track rewrite).</summary>
internal static class SimGoldenData
{
    private static readonly LogHeader H = new(1, "Wacom CTL-472", 152f, 95f, 15200f, 9500f, 0, "");
    private static readonly long T0 = new DateTime(2026, 12, 23, 12, 0, 0, DateTimeKind.Utc).Ticks;
    public static readonly double StartUnix = Simulator.UnixSeconds(T0);

    /// <summary>~2.4 s of pen at ~133 Hz with jittered timing, a 150 ms hold-out (pen out of range), a duplicate
    /// timestamp, and 250 Hz filtered-output records mixed in (the simulator ignores those).</summary>
    public static (LogHeader Header, List<LogRecord> Records) Log()
    {
        var rng = new Random(2024);
        var recs = new List<LogRecord>();
        double t = 0;
        while (t < 2.4)
        {
            t += 1 / 133.0 * (1 + (rng.NextDouble() - 0.5) * 0.3);
            if (t is > 1.0 and < 1.15) continue;
            var x = 7600 + 5000 * Math.Sin(6 * t) + 800 * Math.Sin(41 * t);
            var y = 4700 + 3000 * Math.Cos(8 * t) + 500 * Math.Cos(37 * t);
            var ticks = T0 + (long)(t * TimeSpan.TicksPerSecond);
            recs.Add(new LogRecord(ticks, (float)x, (float)y, 0, RecordFlags.NearProximity, 255));
            if (recs.Count % 7 == 0)
                recs.Add(new LogRecord(ticks + 100, 1f, 2f, 0, RecordFlags.FilteredOutput | RecordFlags.NearProximity, 255));
            if (recs.Count == 100) recs.Add(recs[^1]); // the same timestamp twice
        }
        return (H, recs);
    }

    public static void WriteLog(string path)
    {
        var (h, recs) = Log();
        using var w = new LogWriter(File.Create(path), h);
        foreach (var r in recs) w.Write(r);
    }

    /// <summary>name, params JSON, from (UTC unix s or null), to, hz.</summary>
    public static IEnumerable<(string Name, string ParamsJson, double? From, double? To, double? Hz)> Cases()
    {
        yield return ("defaults", "{}", null, null, null);
        yield return ("streamy", """{"ShakeSmoothingHz": 4, "SpeedRelease": 0.5, "BrakingWeight": 1.5, "StreamSteadiness": 0.8, "PredictionEnabled": true, "PredictionMs": 4, "GapResetMs": 40}""", null, null, 500);
        yield return ("window", """{"StreamSteadiness": 0.5}""", StartUnix + 0.4, StartUnix + 1.9, 1000);
    }

    /// <summary>The one-line --serve request for a case: numbers in "from" as numbers, "to" as a string.</summary>
    public static string ServeLine(string name, string logPath, string outPath)
    {
        var c = Cases().Single(x => x.Name == name);
        string J(string s) => System.Text.Json.JsonSerializer.Serialize(s);
        return $"{{\"log\": {J(logPath)}, \"params\": {c.ParamsJson}, \"out\": {J(outPath)}"
               + (c.From is { } f ? $", \"from\": {f.ToString("R", CultureInfo.InvariantCulture)}" : "")
               + (c.To is { } t ? $", \"to\": \"{t.ToString("R", CultureInfo.InvariantCulture)}\"" : "") // numbers may arrive as strings
               + (c.Hz is { } h ? $", \"hz\": {h.ToString(CultureInfo.InvariantCulture)}" : "") + "}";
    }
}
