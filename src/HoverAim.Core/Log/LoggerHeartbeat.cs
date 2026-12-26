namespace HoverAim.Core.Log;

/// <summary>
/// Tells whether the HoverAim Logger is running: it beats on every report it handles, and counts as alive for one
/// second after its last beat. A beat later than "now" does not count. Thread-safe.
/// </summary>
public sealed class LoggerHeartbeat
{
    public static readonly long Window = TimeSpan.TicksPerSecond;

    private const long Never = long.MinValue;
    private long _lastBeat = Never;

    public void Beat(long ticks) => Interlocked.Exchange(ref _lastBeat, ticks);

    public bool IsAlive(long nowTicks)
    {
        var last = Volatile.Read(ref _lastBeat);
        if (last == Never || last > nowTicks) return false;
        return nowTicks - last <= Window;
    }
}
