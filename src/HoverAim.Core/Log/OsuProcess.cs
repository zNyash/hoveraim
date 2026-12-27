using System.Diagnostics;
using System.IO.Enumeration;

namespace HoverAim.Core.Log;

/// <summary>Whether osu! is running. Looks at process names only: it never opens osu!'s process or reads its memory.</summary>
public interface IOsuProcess
{
    bool IsRunning();
}

public static class OsuProcess
{
    /// <summary>The check for the OS this runs on.</summary>
    public static IOsuProcess ForThisOs() =>
        OperatingSystem.IsWindows() ? new WindowsOsuProcess() : new LinuxOsuProcess();

    /// <summary>A process name that is osu! stable: "osu!.exe" (under Wine) or "osu!". Not tosu, not osu-winello.</summary>
    public static bool IsOsuName(string name) => name.Trim() is "osu!.exe" or "osu!";

    /// <summary>The same check on the raw bytes of a comm file (ASCII), without making a string.</summary>
    public static bool IsOsuComm(ReadOnlySpan<byte> comm)
    {
        var s = comm;
        while (s.Length > 0 && IsSpace(s[0])) s = s[1..];
        while (s.Length > 0 && IsSpace(s[^1])) s = s[..^1];
        return s.SequenceEqual("osu!.exe"u8) || s.SequenceEqual("osu!"u8);
    }

    private static bool IsSpace(byte b) => b is (byte)' ' or (byte)'\n' or (byte)'\r' or (byte)'\t';
}

/// <summary>Windows: asks for processes named "osu!" (names only; no handle to osu! is opened).</summary>
public sealed class WindowsOsuProcess : IOsuProcess
{
    public bool IsRunning()
    {
        var found = Process.GetProcessesByName("osu!");
        foreach (var p in found) p.Dispose();
        return found.Length > 0;
    }
}

/// <summary>
/// Linux: reads the names in /proc/&lt;pid&gt;/comm (world-readable; nothing of osu! itself is opened).
/// Looks at the pid that was osu! last time first, so the usual check is one tiny read; only when that pid is gone
/// does it scan the numbered folders again.
/// </summary>
public sealed class LinuxOsuProcess(string procRoot = "/proc") : IOsuProcess
{
    private static readonly EnumerationOptions Options = new()
    {
        RecurseSubdirectories = false,
        IgnoreInaccessible = true,
        AttributesToSkip = 0,
    };

    private int _lastPid; // 0 = none yet

    public bool IsRunning()
    {
        var last = _lastPid;
        if (last != 0 && CommIsOsu(last)) return true;
        _lastPid = 0;

        try
        {
            var pids = new FileSystemEnumerable<int>(procRoot, static (ref FileSystemEntry e) => ParsePid(e.FileName), Options)
            {
                ShouldIncludePredicate = static (ref FileSystemEntry e) => e.IsDirectory && ParsePid(e.FileName) > 0,
            };
            foreach (var pid in pids)
            {
                if (pid == last || !CommIsOsu(pid)) continue;
                _lastPid = pid;
                return true;
            }
        }
        catch (DirectoryNotFoundException) { }
        return false;
    }

    /// <summary>The pid for a folder named only with digits, else 0.</summary>
    private static int ParsePid(ReadOnlySpan<char> name)
    {
        if (name.Length == 0 || name.Length > 9) return 0;
        var n = 0;
        foreach (var c in name)
        {
            if (!char.IsAsciiDigit(c)) return 0;
            n = n * 10 + (c - '0');
        }
        return n;
    }

    private bool CommIsOsu(int pid)
    {
        try
        {
            using var h = File.OpenHandle($"{procRoot}/{pid}/comm");
            Span<byte> buf = stackalloc byte[32]; // comm holds at most 15 characters and a newline
            var n = RandomAccess.Read(h, buf, 0);
            return OsuProcess.IsOsuComm(buf[..n]);
        }
        catch { return false; } // the process ended while we looked
    }
}

/// <summary>
/// Opens while osu! runs: checks at most once per poll interval, and stays open for the grace time after osu! was
/// last seen, so osu! closing and reopening within it stays one session.
/// </summary>
public sealed class OsuGate(IOsuProcess osu, TimeSpan poll, TimeSpan grace)
{
    public static readonly TimeSpan DefaultPoll = TimeSpan.FromSeconds(2);
    public static readonly TimeSpan DefaultGrace = TimeSpan.FromSeconds(10);

    private readonly object _lock = new();
    private DateTime? _lastPoll;
    private DateTime? _lastSeen;

    public OsuGate(IOsuProcess osu) : this(osu, DefaultPoll, DefaultGrace) { }

    public bool ShouldLog(DateTime nowUtc)
    {
        lock (_lock)
        {
            if (_lastPoll is not { } lp || nowUtc - lp >= poll || nowUtc < lp)
            {
                _lastPoll = nowUtc;
                bool running;
                try { running = osu.IsRunning(); }
                catch { running = false; }
                if (running) _lastSeen = nowUtc;
            }
            return _lastSeen is { } seen && (nowUtc - seen < grace);
        }
    }
}
