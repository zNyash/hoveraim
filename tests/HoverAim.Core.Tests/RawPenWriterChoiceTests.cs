using HoverAim.Core.Log;

namespace HoverAim.Core.Tests;

/// <summary>
/// Who writes the raw pen: the plugin classes need OTD's runtime, so this drives the rules they ask, in the order
/// the two elements run for either order of OTD's filter list.
/// </summary>
public class RawPenWriterChoiceTests
{
    private const long T0 = 638_000_000_000_000_000;
    private const long Ms = TimeSpan.TicksPerMillisecond;
    private const string Tablet = "Wacom CTL-472";

    private sealed class Daemon
    {
        private readonly LoggerHeartbeat _heartbeat = new();
        private readonly RateCap _outputCap = new(250);
        public RawPenWriterChoice Choice { get; }
        public List<LogRecord> Written { get; } = new();

        public Daemon() => Choice = new RawPenWriterChoice(_heartbeat);

        public void LoggerReceives(long ticks, string tablet = Tablet)
        {
            if (Choice.OnLoggerReport(tablet, ticks)) Write(ticks, RecordFlags.None);
        }

        public void FilterReceives(long ticks)
        {
            if (Choice.OnFilterReport(Tablet, ticks)) Write(ticks, RecordFlags.FilterInput);
        }

        // mirrors the filter's UpdateState and LogOutput
        public void FilterEmits(long ticks)
        {
            Choice.MarkFilterRunning(Tablet, ticks);
            if (Choice.IsLoggerAlive(ticks) && _outputCap.Allows(ticks)) Write(ticks, RecordFlags.FilteredOutput);
        }

        private void Write(long ticks, RecordFlags flags) =>
            Written.Add(new LogRecord(ticks, 1, 2, 0, flags, LogRecord.UnknownHover));

        public int Count(RecordFlags flags) => Written.Count(r => r.Flags == flags);
    }

    // One second of a 125 Hz tablet through a 1000 Hz filter, with OTD running the filter first: the Logger only
    // ever sees what the filter emits.
    private static Daemon FilterListedFirst()
    {
        var d = new Daemon();
        for (var ms = 0; ms < 1000; ms++)
        {
            var now = T0 + ms * Ms;
            if (ms % 8 == 0) d.FilterReceives(now);
            d.FilterEmits(now);
            d.LoggerReceives(now);
        }
        return d;
    }

    private static Daemon LoggerListedFirst()
    {
        var d = new Daemon();
        for (var ms = 0; ms < 1000; ms++)
        {
            var now = T0 + ms * Ms;
            if (ms % 8 == 0)
            {
                d.LoggerReceives(now);
                d.FilterReceives(now);
            }
            d.FilterEmits(now);
        }
        return d;
    }

    [Fact]
    public void FilterListedFirstLogsItsInputAtTheReportRateAndTheLoggerAddsNothing()
    {
        var d = FilterListedFirst();
        // the very first report arrives before the Logger has seen anything
        Assert.Equal(124, d.Count(RecordFlags.FilterInput));
        Assert.Equal(0, d.Count(RecordFlags.None));
        Assert.InRange(d.Count(RecordFlags.FilteredOutput), 200, 250);
    }

    [Fact]
    public void LoggerListedFirstAddsAtMostTheReportThatStartsTheFilter()
    {
        var d = LoggerListedFirst();
        Assert.Equal(125, d.Count(RecordFlags.FilterInput));
        Assert.Equal(1, d.Count(RecordFlags.None));
        Assert.InRange(d.Count(RecordFlags.FilteredOutput), 200, 250);
    }

    [Fact]
    public void WithNoFilterTheLoggerWritesEveryReport()
    {
        var d = new Daemon();
        for (var i = 0; i < 125; i++) d.LoggerReceives(T0 + i * 8 * Ms);
        Assert.Equal(125, d.Count(RecordFlags.None));
    }

    [Fact]
    public void WithNoLoggerTheFilterWritesNothing()
    {
        var d = new Daemon();
        for (var i = 0; i < 125; i++) d.FilterReceives(T0 + i * 8 * Ms);
        Assert.Empty(d.Written);
    }

    [Fact]
    public void ADisposedFilterHandsTheRawPenBackAtOnce()
    {
        var d = new Daemon();
        d.FilterReceives(T0);
        d.Choice.FilterStopped(Tablet);
        d.LoggerReceives(T0 + 8 * Ms);
        Assert.Equal(1, d.Count(RecordFlags.None));
    }

    [Fact]
    public void AFilterThatGoesQuietHandsTheRawPenBackWithinASecond()
    {
        var d = new Daemon();
        d.FilterReceives(T0);
        d.LoggerReceives(T0 + 1000 * Ms);
        Assert.Equal(0, d.Count(RecordFlags.None));
        d.LoggerReceives(T0 + 1001 * Ms);
        Assert.Equal(1, d.Count(RecordFlags.None));
    }

    [Fact]
    public void AFilterOnAnotherTabletDoesNotSilenceTheLogger()
    {
        var d = new Daemon();
        d.FilterReceives(T0);
        d.LoggerReceives(T0 + 8 * Ms, tablet: "Another tablet");
        Assert.Equal(1, d.Count(RecordFlags.None));
    }

    // The two elements run on different threads, so a beat can be a moment newer than the other side's clock read.
    [Fact]
    public void ABeatAMomentNewerThanTheClockReadStillCounts()
    {
        var d = new Daemon();
        d.LoggerReceives(T0 + Ms);
        d.Written.Clear();
        d.FilterReceives(T0);
        Assert.Equal(1, d.Count(RecordFlags.FilterInput));
        d.LoggerReceives(T0 - Ms);
        Assert.Equal(0, d.Count(RecordFlags.None));
    }

    [Fact]
    public void FilterInputFlagIsBit16()
    {
        Assert.Equal(16, (byte)RecordFlags.FilterInput);
    }
}
