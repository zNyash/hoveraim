using System.Diagnostics;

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

/// <summary>Linux: reads the names in /proc/&lt;pid&gt;/comm (world-readable; nothing of osu! itself is opened).</summary>
public sealed class LinuxOsuProcess(string procRoot = "/proc") : IOsuProcess
{
    public bool IsRunning()
    {
        foreach (var dir in Directory.EnumerateDirectories(procRoot))
        {
            var pid = Path.GetFileName(dir);
            if (pid.Length == 0 || !pid.All(char.IsAsciiDigit)) continue;
            string comm;
            try { comm = File.ReadAllText(Path.Combine(dir, "comm")); }
            catch { continue; } // the process ended while we looked
            if (OsuProcess.IsOsuName(comm)) return true;
        }
        return false;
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
