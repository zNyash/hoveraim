using System.Numerics;
using HoverAim.Core.Filter;
using HoverAim.Core.Sim;
using HoverAim.Core.Log;

namespace HoverAim.Core.Tests;

public class SimTests
{
    private static readonly LogHeader H = new(1, "Wacom CTL-472", 152f, 95f, 15200f, 9500f, 0, "");
    private static readonly long T0 = new DateTime(2026, 12, 23, 12, 0, 0, DateTimeKind.Utc).Ticks;
    private const double UnixEpochSeconds = 62135596800.0;

    private static List<LogRecord> Input(double seconds)
    {
        var recs = new List<LogRecord>();
        for (var i = 0; i < seconds * 133; i++)
        {
            var t = i / 133.0;
            recs.Add(new LogRecord(T0 + (long)(t * TimeSpan.TicksPerSecond),
                (float)(5000 + 3000 * Math.Sin(5 * t)), (float)(4000 + 2000 * Math.Cos(7 * t)), 0, RecordFlags.NearProximity, 255));
        }
        // a filtered-output record must be ignored by the simulator
        recs.Insert(10, recs[10] with { Flags = RecordFlags.FilteredOutput, X = 0, Y = 0 });
        return recs;
    }

    private static SimOutput Run(IReadOnlyList<LogRecord> recs, FilterParams p, double hz) =>
        Simulator.Run(PenTrack.FromLog(H, recs), p, double.NegativeInfinity, double.PositiveInfinity, hz);

    [Fact]
    public void SimulatorMatchesFilterDirectly()
    {
        var p = new FilterParams();
        var recs = Input(1);
        var sim = Run(recs, p, 1000);

        var f = new AimFilter(p);
        var raw = recs.Where(r => (r.Flags & RecordFlags.FilteredOutput) == 0).ToList();
        var expected = new List<(double, Vector2)>();
        var t0 = raw[0].UtcTicks / (double)TimeSpan.TicksPerSecond - UnixEpochSeconds;
        var j = 0;
        for (var k = 0; ; k++)
        {
            var T = t0 + k / 1000.0;
            if (T > raw[^1].UtcTicks / (double)TimeSpan.TicksPerSecond - UnixEpochSeconds) break;
            while (j < raw.Count && raw[j].UtcTicks / (double)TimeSpan.TicksPerSecond - UnixEpochSeconds <= T)
            {
                var r = raw[j++];
                f.Push(r.UtcTicks / (double)TimeSpan.TicksPerSecond - UnixEpochSeconds, new Vector2(r.X / 100f, r.Y / 100f));
            }
            expected.Add((T, f.Sample(T)));
        }
        Assert.Equal(expected.Count, sim.Count);
        for (var i = 0; i < sim.Count; i++)
        {
            Assert.Equal(expected[i].Item1, sim.Samples[i].T, 9);
            Assert.Equal(expected[i].Item2.X * 100f, sim.Samples[i].X); // 15200 units over 152 mm
            Assert.Equal(expected[i].Item2.Y * 100f, sim.Samples[i].Y);
        }
    }

    [Fact]
    public void SimulatorOutputRate()
    {
        var sim = Run(Input(1), new FilterParams(), 1000);
        Assert.InRange(sim.Count, 990, 1001);
    }

    [Fact]
    public void SimulatorSkipsOutputWhilePenIsOutOfRange()
    {
        var recs = Input(1);
        var gapped = recs.Where(r => Math.Abs(r.UtcTicks - (T0 + TimeSpan.TicksPerSecond / 2)) > TimeSpan.TicksPerSecond / 10).ToList();
        var sim = Run(gapped, new FilterParams(), 1000);
        Assert.InRange(sim.Count, 790, 830);
    }
}
