namespace HoverAim.Core.Log;

/// <summary>Lets through at most so many per second. One per writer; not thread-safe.</summary>
public sealed class RateCap
{
    private readonly long _spacing;
    private long _last;

    public RateCap(int perSecond) => _spacing = TimeSpan.TicksPerSecond / perSecond;

    public bool Allows(long ticks)
    {
        if (ticks - _last < _spacing) return false;
        _last = ticks;
        return true;
    }
}
