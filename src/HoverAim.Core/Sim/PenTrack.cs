using HoverAim.Core.Filter;
using System.Numerics;
using HoverAim.Core.Log;

namespace HoverAim.Core.Sim;

/// <summary>
/// A log's raw pen reports, ready to simulate: UTC unix seconds and tablet-mm positions in two arrays, built once
/// per log. Filtered-output records are left out. Windowing a track is a binary search, not a pass over the log.
/// </summary>
public sealed class PenTrack
{
    public double[] T { get; }
    public Vector2[] Mm { get; }
    public int Start { get; }
    public int Count { get; }
    /// <summary>The digitizer the positions were converted with; the simulator's output is scaled back by it.</summary>
    public TabletGeometry Geometry { get; }
    private readonly bool _sorted;

    private PenTrack(double[] t, Vector2[] mm, int start, int count, TabletGeometry geometry, bool sorted)
    {
        T = t; Mm = mm; Start = start; Count = count; Geometry = geometry; _sorted = sorted;
    }

    public static PenTrack FromLog(LogHeader h, IReadOnlyList<LogRecord> records)
    {
        var geometry = TabletGeometry.FromHeader(h);
        var n = 0;
        foreach (var r in records)
            if ((r.Flags & RecordFlags.FilteredOutput) == 0) n++;
        var t = new double[n];
        var mm = new Vector2[n];
        var i = 0;
        var sorted = true;
        foreach (var r in records)
        {
            if ((r.Flags & RecordFlags.FilteredOutput) != 0) continue;
            t[i] = Simulator.UnixSeconds(r.UtcTicks);
            mm[i] = geometry.ToMm(new Vector2(r.X, r.Y));
            if (i > 0 && t[i] < t[i - 1]) sorted = false;
            i++;
        }
        return new PenTrack(t, mm, 0, n, geometry, sorted);
    }

    /// <summary>The reports with from &lt;= time &lt;= to, in log order. A view of the same arrays when the log's
    /// times never go backwards (always, bar a clock step); otherwise a filtered copy, as a plain scan would give.</summary>
    public PenTrack Window(double from, double to)
    {
        if (!_sorted)
        {
            var keep = new List<int>();
            for (var i = Start; i < Start + Count; i++)
                if (T[i] >= from && T[i] <= to) keep.Add(i);
            return new PenTrack(keep.Select(i => T[i]).ToArray(), keep.Select(i => Mm[i]).ToArray(),
                0, keep.Count, Geometry, false);
        }
        var lo = Start;
        var hi = Start + Count;
        var a = lo;
        for (var b = hi; a < b;) { var m = a + (b - a) / 2; if (T[m] >= from) b = m; else a = m + 1; } // first >= from
        var end = a;
        for (var b = hi; end < b;) { var m = end + (b - end) / 2; if (T[m] > to) b = m; else end = m + 1; } // first > to
        return new PenTrack(T, Mm, a, Math.Max(0, end - a), Geometry, true);
    }
}
