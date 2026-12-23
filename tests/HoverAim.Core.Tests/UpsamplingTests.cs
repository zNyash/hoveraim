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
}
