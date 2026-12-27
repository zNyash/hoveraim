namespace HoverAim.Core.Log;

/// <summary>
/// Non-blocking session logger. Append() only enqueues; one dedicated background thread writes.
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
    // A fixed ring under a lock held for a few instructions. (BlockingCollection allocates a linked token source on
    // every blocking wait, and ConcurrentQueue grows its segments without bound.)
    private readonly LogRecord[] _ring;
    private readonly object _qLock = new();
    private int _qHead, _qCount;
    private bool _qCompleted;
    private readonly Thread _writerThread;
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
        _ring = new LogRecord[Math.Max(1, capacity)]; // when full, Append drops and counts instead of waiting
        _writerThread = new Thread(WriteLoop) { IsBackground = true, Name = "HoverAim log writer" };
        _writerThread.Start();
    }

    public bool Enabled => _enabled;
    public long DroppedCount => Interlocked.Read(ref _dropped);
    public string? CurrentPath { get; private set; }

    public void Append(LogRecord r)
    {
        if (!_enabled) return;
        try
        {
            if (!Enqueue(r)) Interlocked.Increment(ref _dropped);
        }
        catch
        {
            // never throw into the tablet pipeline
        }
    }

    private bool Enqueue(in LogRecord r)
    {
        lock (_qLock)
        {
            if (_qCompleted || _qCount == _ring.Length) return false;
            _ring[(_qHead + _qCount) % _ring.Length] = r;
            if (_qCount++ == 0) Monitor.Pulse(_qLock); // the writer may be asleep on an empty queue
            return true;
        }
    }

    /// <summary>Next record, waiting up to the timeout when there is none. completed: disposed and drained.</summary>
    private bool Dequeue(int waitMs, out LogRecord r, out bool completed)
    {
        lock (_qLock)
        {
            if (_qCount == 0 && !_qCompleted) Monitor.Wait(_qLock, waitMs);
            if (_qCount > 0)
            {
                r = _ring[_qHead];
                _qHead = (_qHead + 1) % _ring.Length;
                _qCount--;
                completed = false;
                return true;
            }
            r = default;
            completed = _qCompleted;
            return false;
        }
    }

    private void WriteLoop()
    {
        Housekeep(null);
        try
        {
            var wait = (int)FlushInterval.TotalMilliseconds;
            while (true)
            {
                var got = Dequeue(wait, out var r, out var completed);
                if (got)
                {
                    if (_enabled) WriteOne(r);
                }
                else if (completed)
                {
                    break;
                }
                // Idle for a whole interval, or a record just made one pass: flush once a second, close when the gate shuts.
                var now = DateTime.UtcNow;
                if (_writer != null && now - _lastFlush >= FlushInterval)
                {
                    FlushNow();
                    if (_writer != null && !GateOpen(now)) CloseWriter();
                }
                else if (!got && _writer != null && !GateOpen(now))
                {
                    CloseWriter();
                }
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
        lock (_qLock)
        {
            _qCompleted = true;
            Monitor.PulseAll(_qLock);
        }
        _writerThread.Join(TimeSpan.FromSeconds(5));
    }

    // ---- shared instance (logger + filter write to the same session) ----

    private static readonly object SharedLock = new();
    private static SessionLog? _shared;

    public static SessionLog? Shared => Volatile.Read(ref _shared);

    /// <summary>Test seam: stops and forgets the shared log, so a test's instance does not outlive it.</summary>
    internal static void ResetSharedForTests()
    {
        SessionLog? old;
        lock (SharedLock)
        {
            old = _shared;
            _shared = null;
        }
        old?.Dispose();
    }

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
