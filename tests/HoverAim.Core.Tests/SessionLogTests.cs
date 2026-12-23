using System.Diagnostics;
using HoverAim.Core.Log;

namespace HoverAim.Core.Tests;

public class SessionLogTests
{
    private static readonly long T0 = new DateTime(2026, 12, 23, 12, 0, 0, DateTimeKind.Utc).Ticks;

    private static LogHeader Header() =>
        new(1, "Wacom CTL-472", 152f, 95f, 15200f, 9500f, 0, "");

    private static LogRecord Rec(double seconds) =>
        new(T0 + (long)(seconds * TimeSpan.TicksPerSecond), 1f, 2f, 0, RecordFlags.NearProximity, 255);

    private sealed class Files
    {
        public readonly Dictionary<string, MemoryStream> Streams = new();
        public Stream Open(string path)
        {
            var ms = new MemoryStream();
            lock (Streams) Streams[path] = ms;
            return ms;
        }
        public IReadOnlyList<LogRecord> RecordsOf(string path) =>
            LogReader.Read(new MemoryStream(Streams[path].ToArray())).Records;
    }

    [Fact]
    public void FirstAppendOpensFileNamedByUtc()
    {
        var files = new Files();
        using (var log = new SessionLog("/logs", Header, files.Open))
        {
            log.Append(Rec(0));
        }
        var path = Assert.Single(files.Streams.Keys);
        Assert.EndsWith("2026-12-23_120000.haim", path);
        Assert.StartsWith("/logs", path);
    }

    [Fact]
    public void SessionGapUnder5sStaysSameFile()
    {
        var files = new Files();
        using (var log = new SessionLog("/logs", Header, files.Open))
        {
            log.Append(Rec(0));
            log.Append(Rec(4.9));
        }
        var path = Assert.Single(files.Streams.Keys);
        Assert.Equal(2, files.RecordsOf(path).Count);
    }

    [Fact]
    public void GapOf5sStartsNewFile()
    {
        var files = new Files();
        using (var log = new SessionLog("/logs", Header, files.Open))
        {
            log.Append(Rec(0));
            log.Append(Rec(5.0));
        }
        Assert.Equal(2, files.Streams.Count);
    }

    [Fact]
    public void HeaderStartTicksIsFirstRecordTime()
    {
        var files = new Files();
        using (var log = new SessionLog("/logs", Header, files.Open))
        {
            log.Append(Rec(1.5));
        }
        var (h, _) = LogReader.Read(new MemoryStream(files.Streams.Values.Single().ToArray()));
        Assert.Equal(Rec(1.5).UtcTicks, h.StartUtcTicks);
    }

    private sealed class ThrowingStream : MemoryStream
    {
        public override void Write(byte[] buffer, int offset, int count) => throw new IOException("disk full");
        public override void Write(ReadOnlySpan<byte> buffer) => throw new IOException("disk full");
        public override void WriteByte(byte value) => throw new IOException("disk full");
    }

    [Fact]
    public void WriteFailureDisablesLoggingWithoutThrowing()
    {
        var log = new SessionLog("/logs", Header, _ => new ThrowingStream());
        for (var i = 0; i < 1000; i++) log.Append(Rec(i * 0.0075));
        log.Dispose();
        Assert.False(log.Enabled);
        log.Append(Rec(100)); // still must not throw after being disabled
    }

    [Fact]
    public void AppendDoesNotBlockWhenQueueFull()
    {
        using var gate = new ManualResetEventSlim(false);
        var log = new SessionLog("/logs", Header, _ => { gate.Wait(); return new MemoryStream(); }, capacity: 4);
        var sw = Stopwatch.StartNew();
        for (var i = 0; i < 100; i++) log.Append(Rec(i * 0.0075));
        sw.Stop();
        Assert.True(sw.Elapsed < TimeSpan.FromMilliseconds(50), $"Append took {sw.Elapsed.TotalMilliseconds} ms");
        Assert.True(log.DroppedCount > 0);
        gate.Set();
        log.Dispose();
    }
}
