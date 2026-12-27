using HoverAim.Core.Filter;
using System.Numerics;
using System.Runtime.InteropServices;

namespace HoverAim.Core.Sim;

/// <summary>One simulated output sample, laid out exactly as the Sim's .bin records: float64 t, float32 x, float32 y.</summary>
[StructLayout(LayoutKind.Sequential, Pack = 1)]
public readonly record struct SimSample(double T, float X, float Y);

/// <summary>The samples (the first Count of Samples; the array is sized up front) a run produced.</summary>
public readonly record struct SimOutput(SimSample[] Samples, int Count)
{
    public ReadOnlySpan<SimSample> Span => Samples.AsSpan(0, Count);
}

/// <summary>Runs the exact runtime filter over logged raw reports, sampling at outHz like the OTD plugin does.</summary>
public static class Simulator
{
    private const double UnixEpochSeconds = 62135596800.0;

    public static double UnixSeconds(long utcTicks) => utcTicks / (double)TimeSpan.TicksPerSecond - UnixEpochSeconds;

    /// <summary>Samples from the first report in [from, to] to the last, at outHz, in tablet units
    /// (UTC unix seconds, x, y). No samples while the pen is out of range.</summary>
    public static SimOutput Run(PenTrack track, FilterParams p, double from, double to, double outHz)
    {
        var w = track.Window(from, to);
        if (w.Count == 0) return new SimOutput([], 0);
        var f = new AimFilter(p);
        var times = w.T;
        var mm = w.Mm;
        var first = w.Start;
        var last = w.Start + w.Count;
        var t0 = times[first];
        var tEnd = times[last - 1];
        var gap = p.GapResetMs / 1000.0;
        var samples = new SimSample[(int)Math.Max(0, Math.Floor((tEnd - t0) * outHz)) + 2];
        var n = 0;
        var j = first;
        var lastPush = double.NegativeInfinity;
        for (var k = 0; ; k++)
        {
            var T = t0 + k / outHz;
            if (T > tEnd) break;
            while (j < last && times[j] <= T)
            {
                lastPush = times[j];
                f.Push(lastPush, mm[j]);
                j++;
            }
            if (T - lastPush > gap) continue; // pen out of range: nothing reaches the game
            var s = f.Sample(T);
            var u = w.Geometry.ToUnits(s);
            samples[n++] = new SimSample(T, u.X, u.Y);
        }
        return new SimOutput(samples, n);
    }
}
