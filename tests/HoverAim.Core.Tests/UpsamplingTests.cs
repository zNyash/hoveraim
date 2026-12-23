using System.Numerics;
using HoverAim.Core.Filter;

namespace HoverAim.Core.Tests;

/// <summary>The plugin samples the filter at 1 kHz between 133 Hz reports; test it the same way.</summary>
public class UpsamplingTests
{
    private const double Dt = 1.0 / 133.0;

    private static List<(double T, Vector2 Out)> RunAt1kHz(AimFilter f, Func<double, Vector2> raw, double seconds)
    {
        var outp = new List<(double, Vector2)>();
        var next = 0.0;
        for (var k = 0; k < seconds * 1000; k++)
        {
            var T = k / 1000.0;
            while (next <= T) { f.Push(next, raw(next)); next += Dt; }
            outp.Add((T, f.Sample(T)));
        }
        return outp;
    }

    // 0 -> 600 -> 0 mm/s, stopping cleanly at x = 60 mm at t = 0.2 s
    private static double StopX(double t) =>
        t < 0.1 ? 3000 * t * t : t < 0.2 ? 30 + 600 * (t - 0.1) - 3000 * (t - 0.1) * (t - 0.1) : 60;

    [Fact]
    public void NoOvershootPastTheStopAt1kHz()
    {
        var o = RunAt1kHz(new AimFilter(new FilterParams()), t => new Vector2((float)StopX(t), 0), 0.5);
        var maxX = o.Max(s => s.Out.X);
        Assert.True(maxX <= 60.0 + 0.02, $"overshoot {maxX - 60:F3} mm");
    }

    [Fact]
    public void NoBackwardStepWhileBraking()
    {
        var o = RunAt1kHz(new AimFilter(new FilterParams()), t => new Vector2((float)StopX(t), 0), 0.5);
        var worst = o.Zip(o.Skip(1)).Select(p => p.First.Out.X - p.Second.Out.X).Max();
        Assert.True(worst <= 0.05, $"backward step {worst:F3} mm");
    }

    [Fact]
    public void StillPenSteadiedAt1kHz()
    {
        var rng = new Random(1);
        double N() => Math.Sqrt(-2 * Math.Log(1 - rng.NextDouble())) * Math.Cos(2 * Math.PI * rng.NextDouble());
        var c = new Vector2(50, 40);
        var noise = new Dictionary<double, Vector2>();
        Vector2 Raw(double t)
        {
            if (!noise.TryGetValue(t, out var n)) noise[t] = n = new Vector2((float)(0.05 * N()), (float)(0.05 * N()));
            return c + n;
        }
        var o = RunAt1kHz(new AimFilter(new FilterParams()), Raw, 5);
        var outRms = Math.Sqrt(o.Where(s => s.T > 0.5).Select(s => (double)(s.Out - c).LengthSquared()).Average());
        var rawRms = Math.Sqrt(noise.Values.Select(v => (double)v.LengthSquared()).Average());
        Assert.True(outRms <= 0.4 * rawRms, $"out {outRms:F4} vs raw {rawRms:F4}");
    }

    // Real CTL-472 report spacing seen in the logs: mostly 8 ms, sometimes 6 ms.
    private static List<(double T, Vector2 Out)> RunAt1kHzIrregular(AimFilter f, Func<double, Vector2> raw, double seconds)
    {
        var gaps = new[] { 0.008, 0.008, 0.008, 0.006 };
        var outp = new List<(double, Vector2)>();
        var next = 0.0;
        var g = 0;
        for (var k = 0; k < seconds * 1000; k++)
        {
            var T = k / 1000.0;
            while (next <= T) { f.Push(next, raw(next)); next += gaps[g++ % gaps.Length]; }
            outp.Add((T, f.Sample(T)));
        }
        return outp;
    }

    [Fact]
    public void NoDeadStopsDuringSteadyFastMotion()
    {
        // 300 mm/s straight line: every 1 kHz frame must move on (no catch-up-then-wait bursts)
        var o = RunAt1kHzIrregular(new AimFilter(new FilterParams()), t => new Vector2((float)(300 * t), 0), 0.5);
        var steps = o.Skip(150).Zip(o.Skip(151), (a, b) => b.Out.X - a.Out.X).ToList();
        Assert.True(steps.Min() >= 0.25 * 0.3, $"slowest 1 ms step {steps.Min():F3} mm (expected ~0.3)");
        Assert.True(steps.Max() <= 2.0 * 0.3, $"biggest 1 ms step {steps.Max():F3} mm (expected ~0.3)");
    }

    [Fact]
    public void GlideCostsAboutHalfAReportGap()
    {
        // vs jumping to each new filtered point as it arrives: averaged over 1 kHz frames the glide adds
        // ~0.5-0.6 of a report gap (~4 ms at 133 Hz), never a whole one
        const double v = 800;
        var f = new AimFilter(new FilterParams());
        var behind = new List<double>();
        var next = 0.0;
        for (var k = 0; k < 400; k++)
        {
            var T = k / 1000.0;
            while (next <= T) { f.Push(next, new Vector2((float)(v * next), 0)); next += Dt; }
            if (T > 0.1) behind.Add((f.FilteredPosition.X - f.Sample(T).X) / v * 1000);
        }
        var ms = behind.Average();
        Assert.True(ms is > 2.5 and < 5.5, $"glide adds {ms:F2} ms on average");
    }
}
