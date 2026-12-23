using System.Diagnostics;

namespace HoverAim.Core;

public interface IClock
{
    long UtcNowTicks { get; }
}

/// <summary>Reads the wall clock once, then advances with a monotonic stopwatch so timestamps never jump.</summary>
public sealed class SystemClock : IClock
{
    private readonly long _startUtcTicks = DateTime.UtcNow.Ticks;
    private readonly Stopwatch _sw = Stopwatch.StartNew();

    public long UtcNowTicks => _startUtcTicks + _sw.Elapsed.Ticks;
}
