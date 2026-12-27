using System.Diagnostics;
using System.Numerics;
using HoverAim.Core.Filter;

namespace HoverAim.Core.Tests;

public class StreamDetectorGoldenTests
{
    private readonly record struct Rep(double T, Vector2 Mm);

    /// <summary>Seeded pen track: straight moves, zigzags, circles and rests, with jittered timing, dt of 0 or less,
    /// and now and then a one second gap.</summary>
    private static List<Rep> Track(int seed, double hz, int count)
    {
        var rng = new Random(seed);
        var list = new List<Rep>(count);
        double t = 100, phase = 0;
        Vector2 pos = new(50, 40);
        var mode = 0;
        var untilT = t;
        Vector2 dir = Vector2.UnitX;
        double speed = 100, amp = 3, freq = 8, radius = 10;
        Vector2 centre = pos;
        var baseDt = 1.0 / hz;
        while (list.Count < count)
        {
            if (t >= untilT)
            {
                mode = rng.Next(4);
                untilT = t + 0.2 + rng.NextDouble() * 2;
                var a = rng.NextDouble() * 2 * Math.PI;
                dir = new Vector2((float)Math.Cos(a), (float)Math.Sin(a));
                speed = 10 + rng.NextDouble() * 300;
                amp = 1 + rng.NextDouble() * 9;
                freq = 3 + rng.NextDouble() * 12;
                radius = 5 + rng.NextDouble() * 25;
                centre = pos;
                phase = 0;
            }
            var step = baseDt * (1 + (rng.NextDouble() - 0.5) * 0.6);
            var roll = rng.NextDouble();
            if (roll < 0.002) step = 1.0;              // pen out of range for a second
            else if (roll < 0.004) step = 0;           // duplicate timestamp
            else if (roll < 0.005) step = -0.0005;     // out of order
            t += step;
            phase += Math.Max(step, 0);
            switch (mode)
            {
                case 0: pos += dir * (float)(speed * Math.Max(step, 0)); break;
                case 1: pos = centre + dir * (float)(amp * Math.Sin(2 * Math.PI * freq * phase)); break;
                case 2: pos = centre + new Vector2((float)(radius * Math.Cos(speed / radius * phase)),
                                                   (float)(radius * Math.Sin(speed / radius * phase))); break;
                default: break;
            }
            var noise = new Vector2((float)(rng.NextDouble() - 0.5) * 0.04f, (float)(rng.NextDouble() - 0.5) * 0.04f);
            list.Add(new Rep(t, pos + noise));
        }
        return list;
    }

    private static long Bits(double d) => BitConverter.DoubleToInt64Bits(d);

    public static TheoryData<double, int> Cases()
    {
        var d = new TheoryData<double, int>();
        foreach (var hz in new[] { 133.0, 266, 500, 1000, 2000 })
            foreach (var set in new[] { 0, 1 })
                d.Add(hz, set);
        return d;
    }

    private static FilterParams ParamSet(int set) => set == 0
        ? new FilterParams { StreamSteadiness = 0.5 }
        : new FilterParams { StreamSteadiness = 0.8, BrakingWeight = 1.5, GapResetMs = 2000,
                             PredictionEnabled = true, PredictionMs = 4, ShakeSmoothingHz = 4 };

    [Theory]
    [MemberData(nameof(Cases))]
    public void MatchesReferenceExactly(double hz, int set)
    {
        const int Reports = 110_000; // 10 rates x param sets x 110k = 1.1 M reports
        var p = ParamSet(set);
        var reference = new ReferenceAimFilter(p);
        var filter = new AimFilter(p);
        var track = Track(1000 + (int)hz + set, hz, Reports);
        var i = 0;
        int partial = 0, full = 0;
        foreach (var r in track)
        {
            i++;
            reference.Push(r.T, r.Mm);
            filter.Push(r.T, r.Mm);
            Assert.True(Bits(reference.LastStreamLikeness) == Bits(filter.LastStreamLikeness), $"likeness at report {i}");
            Assert.True(Bits(reference.LastCutoffHz) == Bits(filter.LastCutoffHz), $"cutoff at report {i}");
            Assert.True(Bits(reference.LastSpeedMmS) == Bits(filter.LastSpeedMmS), $"speed at report {i}");
            Assert.True(reference.Sample(r.T) == filter.Sample(r.T), $"sample at report {i}");
            var mid = r.T + 0.5 / hz;
            Assert.True(reference.Sample(mid) == filter.Sample(mid), $"mid sample at report {i}");
            Assert.True(reference.FilteredPosition == filter.FilteredPosition, $"position at report {i}");
            if (filter.LastStreamLikeness >= 1) full++;
            else if (filter.LastStreamLikeness > 0) partial++;
        }
        // the track must really exercise the detector, not just agree on zeros
        Assert.True(partial > 500 && full > 100, $"partial {partial}, full {full}");
    }

    [Fact]
    public void WindowGrowsPastTheInitialRing()
    {
        // 2000 Hz at constant speed: ~600 entries in the 0.3 s window, well past any small starting size.
        var p = new FilterParams { StreamSteadiness = 1, GapResetMs = 2000 };
        var reference = new ReferenceAimFilter(p);
        var filter = new AimFilter(p);
        for (var i = 0; i < 20_000; i++)
        {
            var t = 10 + i / 2000.0;
            var mm = new Vector2((float)(100 * (t - 10)) % 140f, 30 + (float)Math.Sin(i * 0.01));
            reference.Push(t, mm);
            filter.Push(t, mm);
            Assert.True(Bits(reference.LastStreamLikeness) == Bits(filter.LastStreamLikeness), $"likeness at {i}");
            Assert.True(reference.Sample(t) == filter.Sample(t));
        }
    }

    [Fact]
    public void NoAllocationsPerReport()
    {
        var p = new FilterParams { StreamSteadiness = 0.8, GapResetMs = 2000 };
        var f = new AimFilter(p);
        var track = Track(7, 1000, 60_000);
        for (var i = 0; i < 30_000; i++) { f.Push(track[i].T, track[i].Mm); f.Sample(track[i].T); }
        var before = GC.GetAllocatedBytesForCurrentThread();
        for (var i = 30_000; i < 40_000; i++) { f.Push(track[i].T, track[i].Mm); f.Sample(track[i].T); }
        var grown = GC.GetAllocatedBytesForCurrentThread() - before;
        Assert.Equal(0, grown);
    }

}
