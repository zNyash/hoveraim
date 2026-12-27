namespace HoverAim.Core.Log;

/// <summary>
/// The one session log a process shares (the Logger and the filter write to the same one), built on first use.
/// The owner holds it; there is no static. After the first Get it is one volatile read, no allocation.
/// The header factory is asked each time a file starts, so every file names what was true when it began.
/// </summary>
public sealed class SharedSession : IDisposable
{
    private readonly Func<LogHeader> _header;
    private readonly Func<DateTime, bool>? _gate;
    private readonly Action<string>? _warn;
    private readonly string _directory;
    private readonly Action<string?>? _housekeeping;
    private readonly object _lock = new();
    private SessionLog? _log;
    private bool _disposed;

    public static string DefaultDirectory => Path.Combine(HoverAimPaths.DataDirectory, "logs");

    /// <param name="directory">Where the files go; the logs folder by default (tests pass their own).</param>
    /// <param name="housekeeping">Log cleanup after each new file; by default the normal retention run.</param>
    public SharedSession(Func<LogHeader> header, Func<DateTime, bool>? gate = null, Action<string>? warn = null,
        string? directory = null, Action<string?>? housekeeping = null)
    {
        _header = header;
        _gate = gate;
        _warn = warn;
        _directory = directory ?? DefaultDirectory;
        _housekeeping = housekeeping;
    }

    /// <summary>The log if something has built it, otherwise null (never builds).</summary>
    public SessionLog? Current => Volatile.Read(ref _log);

    public SessionLog Get() => Volatile.Read(ref _log) ?? Build();

    // Separate method: the closure below is allocated on entry to the method that holds it.
    private SessionLog Build()
    {
        lock (_lock)
        {
            ObjectDisposedException.ThrowIf(_disposed, this);
            if (_log != null) return _log;
            var dir = _directory;
            var settings = Path.Combine(HoverAimPaths.DataDirectory, "settings.json");
            var log = new SessionLog(dir, _header, gate: _gate, housekeeping: _housekeeping ?? (active =>
                LogRetention.Run(dir, active, LogRetention.MaxLogsFromSettingsFile(settings), _warn)));
            Volatile.Write(ref _log, log);
            return log;
        }
    }

    public void Dispose()
    {
        SessionLog? log;
        lock (_lock)
        {
            _disposed = true;
            log = _log;
        }
        log?.Dispose();
    }
}
