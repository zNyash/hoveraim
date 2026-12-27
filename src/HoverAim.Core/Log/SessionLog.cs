using System.Threading.Channels;

namespace HoverAim.Core.Log;

/// <summary>
/// Non-blocking session logger. Append() only enqueues; one background task writes.
/// A new file starts at the first record and whenever two consecutive records are >= 5 s apart.
/// Any I/O failure disables logging for good; nothing is ever thrown to the caller.
/// With a gate (osu! running), records arriving while it is shut are dropped, and the open file is closed as soon
/// as it shuts, even when no records come in. The gate is asked on the writer thread, never in Append().
/// </summary>
public sealed class SessionLog : IDisposable
{
    public static readonly TimeSpan SessionGap = TimeSpan.FromSeconds(5);
    private static readonly TimeSpan FlushInterval = TimeSpan.FromSeconds(1);

    private readonly string _directory;
    private readonly Func<LogHeader> _headerFactory;
    private readonly Func<string, Stream> _openFile;
    private readonly Channel<LogRecord> _channel;
    private readonly Task _writerTask;
    private readonly Func<DateTime, bool>? _gate;
    private readonly Action<string?>? _housekeeping;
    private volatile bool _enabled = true;
    private long _dropped;

    private LogWriter? _writer;
    private long _lastTicks;
    private DateTime _lastFlush = DateTime.UtcNow;

    public SessionLog(string directory, Func<LogHeader> headerFactory,
        Func<string, Stream>? openFile = null, int capacity = 65536, Func<DateTime, bool>? gate = null,
        Action<string?>? housekeeping = null)
    {
        _directory = directory;
        _gate = gate;
        _housekeeping = housekeeping;
        _headerFactory = headerFactory;
        _openFile = openFile ?? OpenRealFile;
        _channel = Channel.CreateBounded<LogRecord>(new BoundedChannelOptions(capacity)
        {
            FullMode = BoundedChannelFullMode.Wait, // TryWrite then returns false when full (never blocks), so drops are counted
            SingleReader = true,
        });
        _writerTask = Task.Run(WriteLoop);
    }

    public bool Enabled => _enabled;
    public long DroppedCount => Interlocked.Read(ref _dropped);
    public string? CurrentPath { get; private set; }

    public void Append(LogRecord r)
    {
        if (!_enabled) return;
        try
        {
            if (!_channel.Writer.TryWrite(r)) Interlocked.Increment(ref _dropped);
        }
        catch
        {
            // never throw into the tablet pipeline
        }
    }

    private async Task WriteLoop()
    {
        var reader = _channel.Reader;
        Housekeep(null);
        try
        {
            while (true)
            {
                while (reader.TryRead(out var r))
                {
                    if (_enabled) WriteOne(r);
                }
                if (_writer != null && DateTime.UtcNow - _lastFlush >= FlushInterval) FlushNow();
                if (_writer != null && !GateOpen(DateTime.UtcNow)) CloseWriter();

                var wait = reader.WaitToReadAsync().AsTask();
                var done = await Task.WhenAny(wait, Task.Delay(FlushInterval)).ConfigureAwait(false);
                if (done == wait && !await wait.ConfigureAwait(false)) break; // channel completed
            }
        }
        catch
        {
            _enabled = false;
        }
        finally
        {
            CloseWriter();
        }
    }

    private void WriteOne(in LogRecord r)
    {
        try
        {
            if (!GateOpen(new DateTime(r.UtcTicks, DateTimeKind.Utc)))
            {
                CloseWriter();
                return;
            }
            if (_writer == null || r.UtcTicks - _lastTicks >= SessionGap.Ticks)
                StartSession(r.UtcTicks);
            _writer!.Write(r);
            _lastTicks = r.UtcTicks;
        }
        catch
        {
            _enabled = false;
            CloseWriter();
        }
    }

    private bool GateOpen(DateTime nowUtc)
    {
        if (_gate == null) return true;
        try { return _gate(nowUtc); }
        catch { return true; } // a broken gate must not stop logging
    }

    private void StartSession(long firstTicks)
    {
        CloseWriter();
        var name = new DateTime(firstTicks, DateTimeKind.Utc).ToString("yyyy-MM-dd_HHmmss") + ".haim";
        var path = Path.Combine(_directory, name);
        var header = _headerFactory() with { StartUtcTicks = firstTicks };
        var stream = _openFile(path);
        _writer = new LogWriter(stream, header);
        CurrentPath = (stream as FileStream)?.Name ?? path; // the real name: "-1" is added when the name is taken
        Housekeep(CurrentPath);
    }

    /// <summary>Log cleanup, on the writer thread: at start (no active file) and after each new file opens.</summary>
    private void Housekeep(string? activePath)
    {
        try { _housekeeping?.Invoke(activePath); }
        catch { /* cleanup must never stop logging */ }
    }

    private void FlushNow()
    {
        try
        {
            _writer?.Flush();
            _lastFlush = DateTime.UtcNow;
        }
        catch
        {
            _enabled = false;
            CloseWriter();
        }
    }

    private void CloseWriter()
    {
        var w = _writer;
        _writer = null;
        if (w == null) return;
        try { w.Dispose(); }
        catch { _enabled = false; }
    }

    private static Stream OpenRealFile(string path)
    {
        Directory.CreateDirectory(Path.GetDirectoryName(path)!);
        var candidate = path;
        for (var i = 1; File.Exists(candidate); i++)
            candidate = Path.Combine(Path.GetDirectoryName(path)!,
                Path.GetFileNameWithoutExtension(path) + $"-{i}.haim");
        return new FileStream(candidate, FileMode.CreateNew, FileAccess.Write, FileShare.Read, 1 << 16);
    }

    public void Dispose()
    {
        _channel.Writer.TryComplete();
        _writerTask.Wait(TimeSpan.FromSeconds(5));
    }

    // ---- shared instance (logger + filter write to the same session) ----

    private static readonly object SharedLock = new();
    private static SessionLog? _shared;

    public static SessionLog? Shared => Volatile.Read(ref _shared);

    public static string DefaultDirectory => Path.Combine(HoverAimPaths.DataDirectory, "logs");

    /// <summary>
    /// Creates the shared log on first call; later calls return the same instance without allocating.
    /// directory/housekeeping are for tests; by default the logs folder and the normal retention run.
    /// </summary>
    public static SessionLog ConfigureShared(Func<LogHeader> headerFactory, Func<DateTime, bool>? gate = null,
        Action<string>? warn = null, string? directory = null, Action<string?>? housekeeping = null)
    {
        var existing = Volatile.Read(ref _shared);
        if (existing != null) return existing; // every pen report after the first lands here
        return Create(headerFactory, gate, warn, directory, housekeeping);
    }

    // Separate method: the closure below is allocated on entry to the method that holds it.
    private static SessionLog Create(Func<LogHeader> headerFactory, Func<DateTime, bool>? gate,
        Action<string>? warn, string? directory, Action<string?>? housekeeping)
    {
        lock (SharedLock)
        {
            var dir = directory ?? DefaultDirectory;
            var settings = Path.Combine(HoverAimPaths.DataDirectory, "settings.json");
            return _shared ??= new SessionLog(dir, headerFactory, gate: gate, housekeeping: housekeeping ?? (active =>
                LogRetention.Run(dir, active, LogRetention.MaxLogsFromSettingsFile(settings), warn)));
        }
    }
}
