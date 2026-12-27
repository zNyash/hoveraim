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

[Collection("serial allocation measurements")]
public class SessionLogWriterTests
{
    private static readonly long T0 = new DateTime(2026, 12, 23, 12, 0, 0, DateTimeKind.Utc).Ticks;
    private static LogHeader Header() => new(1, "Wacom CTL-472", 152f, 95f, 15200f, 9500f, 0, "");
    private static LogRecord Rec(double s) =>
        new(T0 + (long)(s * TimeSpan.TicksPerSecond), 1f, 2f, 0, RecordFlags.NearProximity, 255);

    /// <summary>Notes the process's allocation counter at the first write and at close. (The writer may run on any
    /// thread, so the per-thread counter would say nothing; the collection below keeps other tests from adding noise.)</summary>
    private sealed class MeasuringStream : Stream
    {
        private readonly MemoryStream _inner = new();
        public bool Keep = true; // false: count only, so the test stream's own growth isn't measured
        public long AtFirstWrite = -1, AtClose = -1;
        public bool Closed;
        public byte[] Bytes() => _inner.ToArray();
        private void Note() { if (AtFirstWrite < 0) AtFirstWrite = GC.GetTotalAllocatedBytes(false); }
        public override void Write(ReadOnlySpan<byte> buffer) { Note(); if (Keep) _inner.Write(buffer); }
        public override void Write(byte[] buffer, int offset, int count) { Note(); if (Keep) _inner.Write(buffer, offset, count); }
        public override void WriteByte(byte value) { Note(); if (Keep) _inner.WriteByte(value); }
        protected override void Dispose(bool disposing)
        {
            if (!Closed) { Closed = true; AtClose = GC.GetTotalAllocatedBytes(false); }
            base.Dispose(disposing);
        }
        public override bool CanRead => false;
        public override bool CanSeek => false;
        public override bool CanWrite => true;
        public override long Length => _inner.Length;
        public override long Position { get => _inner.Position; set => throw new NotSupportedException(); }
        public override void Flush() { }
        public override int Read(byte[] buffer, int offset, int count) => throw new NotSupportedException();
        public override long Seek(long offset, SeekOrigin origin) => throw new NotSupportedException();
        public override void SetLength(long value) => throw new NotSupportedException();
    }

    [Fact]
    public void ClosesWithinFiveSecondsOnDispose()
    {
        var stream = new MeasuringStream();
        var log = new SessionLog("/logs", Header, _ => stream);
        for (var i = 0; i < 200; i++) log.Append(Rec(i * 0.0075));
        var sw = Stopwatch.StartNew();
        log.Dispose();
        sw.Stop();
        Assert.True(sw.Elapsed < TimeSpan.FromSeconds(5), $"Dispose took {sw.Elapsed.TotalSeconds:F1} s");
        Assert.True(stream.Closed);
        Assert.Equal(200, LogReader.Read(new MemoryStream(stream.Bytes())).Records.Count);
    }

    [Fact]
    public void WriterAllocatesLittlePerRecord()
    {
        const int N = 10_000;
        var stream = new MeasuringStream { Keep = false };
        var log = new SessionLog("/logs", Header, _ => stream);
        var sw = Stopwatch.StartNew();
        for (var i = 0; i < N; i++)
        {
            log.Append(Rec(i * 0.001));
            while (sw.Elapsed.TotalMilliseconds < i + 1) Thread.Sleep(0); // a 1 kHz feed, like a fast tablet
        }
        log.Dispose();
        Assert.True(stream.Closed);
        var perRecord = (stream.AtClose - stream.AtFirstWrite) / (double)N;
        Assert.True(perRecord < 64, $"the writer allocated {perRecord:F0} bytes per record");
    }
}

public class SharedSessionTests : IDisposable
{
    private static readonly long T0 = new DateTime(2026, 12, 23, 12, 0, 0, DateTimeKind.Utc).Ticks;
    private readonly string _dir = Directory.CreateTempSubdirectory("shared").FullName;

    public void Dispose() => Directory.Delete(_dir, true);

    private static LogRecord Rec(double s) =>
        new(T0 + (long)(s * TimeSpan.TicksPerSecond), 1f, 2f, 0, RecordFlags.NearProximity, 255);

    private SharedSession Make(Func<LogHeader> header) =>
        new(header, directory: _dir, housekeeping: _ => { });

    [Fact]
    public void SharedSessionIsBuiltOnce()
    {
        var headerCalls = 0;
        using var session = Make(() =>
        {
            Interlocked.Increment(ref headerCalls);
            return new LogHeader(1, "Wacom CTL-472", 152f, 95f, 15200f, 9500f, 0, "");
        });
        Assert.Null(session.Current);
        var first = session.Get();

        var before = GC.GetAllocatedBytesForCurrentThread();
        for (var i = 0; i < 999; i++)
            if (!ReferenceEquals(first, session.Get())) throw new Exception("new instance");
        var grown = GC.GetAllocatedBytesForCurrentThread() - before;

        Assert.Same(first, session.Current);
        Assert.Equal(0, headerCalls); // built lazily, when the first file opens
        Assert.True(grown < 1024, $"allocated {grown} bytes over 999 calls");
    }

    [Fact]
    public void ConcurrentFirstGetsBuildOne()
    {
        using var session = Make(() => new LogHeader(1, "t", 1f, 1f, 1f, 1f, 0, ""));
        var got = new SessionLog[16];
        using var start = new ManualResetEventSlim();
        var threads = Enumerable.Range(0, 16).Select(i => new Thread(() => { start.Wait(); got[i] = session.Get(); })).ToList();
        threads.ForEach(t => t.Start());
        start.Set();
        threads.ForEach(t => t.Join());
        Assert.All(got, g => Assert.Same(got[0], g));
    }

    [Fact]
    public void HeaderIsAskedPerFile()
    {
        var tablet = "Tablet A";
        var session = Make(() => new LogHeader(1, Volatile.Read(ref tablet), 1f, 1f, 1f, 1f, 0, ""));
        var log = session.Get();
        log.Append(Rec(0));
        SpinWait.SpinUntil(() => log.CurrentPath != null, 2000);
        Volatile.Write(ref tablet, "Tablet B");
        log.Append(Rec(10)); // 10 s later: a new file
        SpinWait.SpinUntil(() => Directory.GetFiles(_dir).Length == 2, 2000);
        session.Dispose();
        var names = Directory.GetFiles(_dir).OrderBy(f => f, StringComparer.Ordinal)
            .Select(f => LogReader.ReadFile(f).Header.TabletName).ToList();
        Assert.Equal(["Tablet A", "Tablet B"], names);
    }

    [Fact]
    public void DisposeStopsTheBuiltLog()
    {
        var session = Make(() => new LogHeader(1, "t", 1f, 1f, 1f, 1f, 0, ""));
        var log = session.Get();
        log.Append(Rec(0));
        session.Dispose();
        Assert.Single(Directory.GetFiles(_dir)); // written and closed
        log.Append(Rec(20));
        Assert.Single(Directory.GetFiles(_dir));
        Assert.Same(log, session.Get()); // the stopped log: late appends are dropped
        Assert.Throws<ObjectDisposedException>(() => { var fresh = Make(() => throw new Exception()); fresh.Dispose(); fresh.Get(); });
    }
}

public class SessionLogGateTests
{
    private static readonly long T0 = new DateTime(2026, 12, 23, 12, 0, 0, DateTimeKind.Utc).Ticks;
    private static LogHeader Header() => new(1, "Wacom CTL-472", 152f, 95f, 15200f, 9500f, 0, "");
    private static LogRecord Rec(double s) =>
        new(T0 + (long)(s * TimeSpan.TicksPerSecond), 1f, 2f, 0, RecordFlags.NearProximity, 255);

    private sealed class Files
    {
        public readonly Dictionary<string, MemoryStream> Streams = new();
        public Stream Open(string path)
        {
            var ms = new MemoryStream();
            lock (Streams) Streams[path] = ms;
            return ms;
        }
        public int Count { get { lock (Streams) return Streams.Count; } }
    }

    [Fact]
    public void ReportsWhileGateIsShutAreDropped()
    {
        var files = new Files();
        var open0 = new DateTime(T0, DateTimeKind.Utc).AddSeconds(10);
        var open1 = open0.AddSeconds(20);
        using (var log = new SessionLog("/logs", Header, files.Open, gate: t => t >= open0 && t < open1))
        {
            for (var s = 0; s < 40; s++) log.Append(Rec(s));
        }
        var (path, ms) = Assert.Single(files.Streams);
        Assert.EndsWith("2026-12-23_120010.haim", path);
        var recs = LogReader.Read(new MemoryStream(ms.ToArray())).Records;
        Assert.Equal(20, recs.Count);
    }

    [Fact]
    public void GateShuttingClosesTheFileEvenWithoutReports()
    {
        var files = new Files();
        var open = true;
        using var log = new SessionLog("/logs", Header, files.Open, gate: _ => Volatile.Read(ref open));
        log.Append(Rec(0));
        SpinWait.SpinUntil(() => files.Count == 1, 2000);
        Volatile.Write(ref open, false);
        Thread.Sleep(1600); // the writer checks the gate about once a second while idle
        Volatile.Write(ref open, true);
        log.Append(Rec(1)); // only 1 s later: without the gate it would join the first file
        SpinWait.SpinUntil(() => files.Count == 2, 2000);
        Assert.Equal(2, files.Count);
    }
}

[CollectionDefinition("serial allocation measurements", DisableParallelization = true)]
public class SerialAllocationMeasurements;
