using System.Collections.Concurrent;

namespace HoverAim.Core.Log;

/// <summary>
/// Who writes the raw pen. A HoverAim filter logs its own input, because OTD runs the filter and the Logger in the
/// order of the filter list: listed after the filter, the Logger only sees the filter's output. So while a filter is
/// running for a tablet the Logger writes no raw records for it. Thread-safe: the elements run on different threads.
/// </summary>
public sealed class RawPenWriterChoice
{
    /// <summary>How long after its last report a filter still counts as running.</summary>
    private static readonly long FilterWindow = TimeSpan.TicksPerSecond;

    /// <summary>The other thread may have beaten after this one read the clock.</summary>
    private static readonly long ThreadSkew = TimeSpan.TicksPerMillisecond * 50;

    private readonly LoggerHeartbeat _logger;
    private readonly ConcurrentDictionary<string, long> _filterBeats = new();

    public RawPenWriterChoice(LoggerHeartbeat logger) => _logger = logger;

    /// <summary>Notes that the Logger got a report. True when the Logger should write it as raw pen.</summary>
    public bool OnLoggerReport(string tablet, long ticks)
    {
        _logger.Beat(ticks);
        return !IsFilterRunning(tablet, ticks);
    }

    /// <summary>Notes that the filter got a report from the tablet. True when the filter should write its input
    /// (the Logger is on).</summary>
    public bool OnFilterReport(string tablet, long ticks)
    {
        _filterBeats[tablet] = ticks;
        return IsLoggerAlive(ticks + ThreadSkew);
    }

    /// <summary>Whether the HoverAim Logger is on: the filter logs nothing without it.</summary>
    public bool IsLoggerAlive(long ticks) => _logger.IsAlive(ticks);

    /// <summary>The filter is about to emit: whatever receives it next must not take it for the raw pen.</summary>
    public void MarkFilterRunning(string tablet, long ticks) => _filterBeats[tablet] = ticks;

    /// <summary>The filter was disposed.</summary>
    public void FilterStopped(string tablet) => _filterBeats.TryRemove(tablet, out _);

    private bool IsFilterRunning(string tablet, long ticks) =>
        _filterBeats.TryGetValue(tablet, out var last) && ticks - last <= FilterWindow;
}
