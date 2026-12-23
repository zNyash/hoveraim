using System.Diagnostics;

namespace HoverAim.Core;

public interface IClock
{
    long UtcNowTicks { get; }
}

/// <summary>
/// UTC ticks that never jump backwards while reports stream in, but follow the wall clock across
/// suspend and NTP steps: whenever the wall clock or the monotonic clock says ≥1 s passed since the
/// last read (pen away, or the PC slept) and wall time differs from ours by >50 ms, re-anchor to the wall clock.
/// </summary>
public sealed class SystemClock : IClock
{
    private static readonly long Idle = TimeSpan.FromSeconds(1).Ticks;
    private static readonly long Tolerance = TimeSpan.FromMilliseconds(50).Ticks;

    private readonly Func<long> _wall;
    private readonly Func<long> _mono;
    private readonly object _lock = new();
    private long _anchorWall;
    private long _anchorMono;
    private long _lastWall;
    private long _lastMono;

    public SystemClock() : this(() => DateTime.UtcNow.Ticks, MonoTicks) { }

    public SystemClock(Func<long> wallTicks, Func<long> monoTicks)
    {
        _wall = wallTicks;
        _mono = monoTicks;
        _anchorWall = _lastWall = _wall();
        _anchorMono = _lastMono = _mono();
    }

    private static readonly Stopwatch Sw = Stopwatch.StartNew();
    private static long MonoTicks() => Sw.Elapsed.Ticks;

    public long UtcNowTicks
    {
        get
        {
            lock (_lock)
            {
                var wall = _wall();
                var mono = _mono();
                var ours = _anchorWall + (mono - _anchorMono);
                var idle = mono - _lastMono >= Idle || Math.Abs(wall - _lastWall) >= Idle;
                if (idle && Math.Abs(wall - ours) > Tolerance)
                {
                    _anchorWall = wall;
                    _anchorMono = mono;
                    ours = wall;
                }
                _lastWall = wall;
                _lastMono = mono;
                return ours;
            }
        }
    }
}
