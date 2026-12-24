using System.Numerics;
using HoverAim.Core.Filter;

namespace HoverAim.Core.Tests;

public class AimFilterTests
{
    private const double Dt = 1.0 / 133.0;

    private static (double T, Vector2 Raw, Vector2 Out)[] Run(AimFilter f, Func<double, Vector2> path, double seconds,
        Func<double, Vector2>? noise = null, double t0 = 0)
    {
        var res = new List<(double, Vector2, Vector2)>();
        for (var t = t0; t < t0 + seconds; t += Dt)
        {
            var raw = path(t) + (noise?.Invoke(t) ?? Vector2.Zero);
            f.Push(t, raw);
            res.Add((t, path(t), f.FilteredPosition));  // the smoothing itself; the glide between reports is tested in UpsamplingTests
        }
        return res.ToArray();
    }

    private static Func<double, Vector2> Gaussian(double sigma, int seed, bool xOnly = false, bool yOnly = false)
    {
        var rng = new Random(seed);
        double N() => Math.Sqrt(-2 * Math.Log(1 - rng.NextDouble())) * Math.Cos(2 * Math.PI * rng.NextDouble());
        return _ => new Vector2(yOnly ? 0 : (float)(sigma * N()), xOnly ? 0 : (float)(sigma * N()));
    }

    private static double Rms(IEnumerable<double> v)
    {
        var a = v.ToArray();
        return Math.Sqrt(a.Select(x => x * x).Average());
    }

    private static double LagMs((double T, Vector2 Raw, Vector2 Out)[] r, double speed, double settle)
    {
        var dir = Vector2.UnitX;
        return r.Where(s => s.T > settle).Select(s => Vector2.Dot(s.Raw - s.Out, dir) / speed * 1000).Average();
    }

    // The pre-2026-12-24 defaults: every mechanism switched on, so braking, stream and lag tests keep
    // exercising them now that the shipped defaults turn braking and stream steadiness off.
    private static readonly FilterParams Mechanisms = new()
    {
        ShakeSmoothingHz = 4.0, SpeedRelease = 0.55, BrakingWeight = 1.5, StreamSteadiness = 0.8,
    };

    [Fact]
    public void StillPenWithNoiseIsSteadied()
    {
        var f = new AimFilter(new FilterParams());
        var noise = Gaussian(0.05, 1);
        var rawErr = new List<double>();
        var outErr = new List<double>();
        var c = new Vector2(50, 40);
        for (var t = 0.0; t < 5; t += Dt)
        {
            var raw = c + noise(t);
            f.Push(t, raw);
            if (t < 0.5) continue;
            rawErr.Add((raw - c).Length());
            outErr.Add((f.Sample(t) - c).Length());
        }
        Assert.True(Rms(outErr) <= 0.4 * Rms(rawErr), $"out {Rms(outErr):F4} vs raw {Rms(rawErr):F4}");
    }

    [Fact]
    public void FastMovementLagUnder2ms()
    {
        var r = Run(new AimFilter(new FilterParams()), t => new Vector2((float)(800 * t), 30), 0.3);
        var lag = LagMs(r, 800, 0.05);
        Assert.True(lag <= 2.0, $"lag {lag:F2} ms");
    }

    [Fact]
    public void SlowMovementLagUnder8ms()
    {
        var r = Run(new AimFilter(Mechanisms), t => new Vector2((float)(30 * t), 30), 1.5);
        var lag = LagMs(r, 30, 0.5);
        Assert.True(lag <= 8.0, $"lag {lag:F2} ms");
    }

    [Fact]
    public void BrakingIsHeavierThanAccelerating()
    {
        var p = Mechanisms;
        var f = new AimFilter(p);
        // speed ramps 0 -> 600 mm/s in 100 ms, then back to 0 in 100 ms
        double X(double t) => t < 0.1 ? 3000 * t * t : 30 + 600 * (t - 0.1) - 3000 * (t - 0.1) * (t - 0.1);
        var acc = new List<double>();
        var dec = new List<double>();
        for (var t = 0.0; t < 0.2; t += Dt)
        {
            f.Push(t, new Vector2((float)X(t), 0));
            if (f.LastSpeedMmS is > 200 and < 400) (t < 0.1 ? acc : dec).Add(f.LastCutoffHz / (p.ShakeSmoothingHz + p.SpeedRelease * f.LastSpeedMmS));
        }
        Assert.NotEmpty(acc);
        Assert.NotEmpty(dec);
        Assert.True(dec.Average() < acc.Average() * 0.9, $"dec {dec.Average():F3} acc {acc.Average():F3}");
    }

    [Fact]
    public void StreamKeepsAlongPositionReducesSideways()
    {
        // zig-zag on x: 10 mm span, 8 reversals per second; sideways (y) noise
        static Vector2 Zig(double t)
        {
            var phase = t * 4 % 1.0; // 4 cycles/s = 8 reversals/s
            var x = phase < 0.5 ? phase * 2 * 10 : (1 - phase) * 2 * 10;
            return new Vector2((float)(20 + x), 30);
        }

        var noise = Gaussian(0.1, 2, yOnly: true);
        var streamOn = Run(new AimFilter(Mechanisms), Zig, 3, noise);
        var outY = Rms(streamOn.Where(s => s.T > 0.5).Select(s => (double)(s.Out.Y - 30)));
        Assert.True(outY <= 0.6 * 0.1, $"sideways out RMS {outY:F4} (input 0.1)");

        // along: compare against the same filter with stream steadiness off; streams must not add lag
        var off = Run(new AimFilter(Mechanisms with { StreamSteadiness = 0 }), Zig, 3, noise: null);
        var on = Run(new AimFilter(Mechanisms), Zig, 3, noise: null);
        var extra = on.Zip(off).Where(p => p.First.T > 0.5)
            .Select(p => Math.Abs(p.First.Out.X - p.Second.Out.X)).Max();
        Assert.True(extra <= 0.3, $"stream steadiness moved along-path position by {extra:F3} mm");
    }

    [Fact]
    public void GapResetsWithoutGlide()
    {
        var f = new AimFilter(new FilterParams());
        for (var t = 0.0; t < 0.2; t += Dt) f.Push(t, Vector2.Zero);
        var after = 0.2 + 0.040;
        f.Push(after, new Vector2(30, 0));
        Assert.True((f.Sample(after) - new Vector2(30, 0)).Length() < 0.01);
        Assert.True((f.Sample(after + 0.002) - new Vector2(30, 0)).Length() < 0.01);
    }

    [Fact]
    public void HabitZeroChangesNothing()
    {
        Vector2 Path(double t) => new((float)(100 * Math.Sin(6 * t)), (float)(40 * Math.Cos(9 * t)));
        var a = Run(new AimFilter(new FilterParams { HabitStrength = 0, HabitCurve = new[] { new HabitPoint(0, 1), new HabitPoint(200, 1) } }), Path, 1);
        var b = Run(new AimFilter(new FilterParams { HabitStrength = 0, HabitCurve = new[] { new HabitPoint(0, 3), new HabitPoint(200, 0.2) } }), Path, 1);
        Assert.Equal(a.Select(s => s.Out), b.Select(s => s.Out));
    }

    [Fact]
    public void NeverOffsetsWithoutMovement()
    {
        var f = new AimFilter(new FilterParams { PredictionEnabled = true, PredictionMs = 10 });
        var c = new Vector2(12.5f, 7.25f);
        for (var t = 0.0; t < 1; t += Dt)
        {
            f.Push(t, c);
            Assert.Equal(c, f.Sample(t));
            Assert.Equal(c, f.Sample(t + Dt / 2));
        }
    }

    [Fact]
    public void SampleNeverExtrapolatesPastOneInterval()
    {
        var f = new AimFilter(new FilterParams());
        var t = 0.0;
        for (; t < 0.3; t += Dt) f.Push(t, new Vector2((float)(200 * t), 0));
        var last = t - Dt;
        Assert.Equal(f.Sample(last + 1.5 * Dt), f.Sample(last + 0.1));
    }
}
