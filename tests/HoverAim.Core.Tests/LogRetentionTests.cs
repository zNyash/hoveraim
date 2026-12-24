using HoverAim.Core.Log;

namespace HoverAim.Core.Tests;

public sealed class LogRetentionTests : IDisposable
{
    private readonly string _dir = Directory.CreateTempSubdirectory("hoveraim-logs").FullName;

    public void Dispose() => Directory.Delete(_dir, true);

    private string Log(int day)
    {
        var p = Path.Combine(_dir, $"2026-12-{day:00}_120000.haim");
        File.WriteAllText(p, "x");
        return p;
    }

    private string[] Left() => Directory.GetFiles(_dir, "*.haim").Select(Path.GetFileName).Order().ToArray()!;
    private string Unused => Path.Combine(_dir, LogRetention.UnusedFile);

    [Fact]
    public void DeletesUnusedThenTrimsOldest()
    {
        for (var d = 1; d <= 6; d++) Log(d);
        File.WriteAllLines(Unused, ["2026-12-05_120000.haim"]);
        var deleted = LogRetention.Run(_dir, null, 3);
        Assert.Equal(["2026-12-05_120000.haim", "2026-12-01_120000.haim", "2026-12-02_120000.haim"], deleted);
        Assert.Equal(["2026-12-03_120000.haim", "2026-12-04_120000.haim", "2026-12-06_120000.haim"], Left());
    }

    [Fact]
    public void KeepsTheActiveFileEvenWhenListedOrOldest()
    {
        var active = Log(1);
        Log(2); Log(3);
        File.WriteAllLines(Unused, ["2026-12-01_120000.haim"]);
        LogRetention.Run(_dir, active, 1);
        Assert.Equal(["2026-12-01_120000.haim"], Left());
    }

    [Fact]
    public void ActiveFileDoesNotCountAgainstTrimTarget()
    {
        var active = Log(1);
        Log(2); Log(3); Log(4);
        LogRetention.Run(_dir, active, 2);
        // the active file can't go, so the limit is met by deleting the oldest others
        Assert.Equal(["2026-12-01_120000.haim", "2026-12-04_120000.haim"], Left());
    }

    [Fact]
    public void MissingOrGarbledUnusedFileAndGoneNamesDoNotThrow()
    {
        Log(1);
        Assert.Empty(LogRetention.Run(_dir, null, 100));
        File.WriteAllBytes(Unused, [0xff, 0x00, 0xfe, 0x0a, 0x2f]);
        Assert.Empty(LogRetention.Run(_dir, null, 100));
        File.WriteAllLines(Unused, ["gone.haim", "../../etc/passwd", "/abs.haim", "notalog.txt", ""]);
        Assert.Empty(LogRetention.Run(_dir, null, 100));
        Assert.Single(Left());
        Assert.Empty(LogRetention.Run(Path.Combine(_dir, "nope"), null, 100));
    }

    [Fact]
    public void NeverDeletesOutsideTheLogsFolder()
    {
        var outside = Path.Combine(Path.GetDirectoryName(_dir)!, Path.GetFileName(_dir) + "-x.haim");
        File.WriteAllText(outside, "x");
        try
        {
            File.WriteAllLines(Unused, ["../" + Path.GetFileName(outside)]);
            LogRetention.Run(_dir, null, 100);
            Assert.True(File.Exists(outside));
        }
        finally { File.Delete(outside); }
    }

    [Fact]
    public void RewritesUnusedWithoutDeletedOrGoneNames()
    {
        var active = Log(1);
        Log(2);
        File.WriteAllLines(Unused, ["2026-12-01_120000.haim", "2026-12-02_120000.haim", "gone.haim"]);
        LogRetention.Run(_dir, active, 100);
        Assert.Equal(["2026-12-01_120000.haim"], File.ReadAllLines(Unused));
    }

    [Fact]
    public void LogsInOldFolderAreNotTouched()
    {
        Directory.CreateDirectory(Path.Combine(_dir, "old"));
        File.WriteAllText(Path.Combine(_dir, "old", "2026-01-01_120000.haim"), "x");
        Log(1); Log(2);
        LogRetention.Run(_dir, null, 1);
        Assert.True(File.Exists(Path.Combine(_dir, "old", "2026-01-01_120000.haim")));
    }

    [Theory]
    [InlineData(null, 100)]
    [InlineData("", 100)]
    [InlineData("not json", 100)]
    [InlineData("{}", 100)]
    [InlineData("{\"max_logs\": 40}", 40)]
    [InlineData("{\"max_logs\": \"40\"}", 100)]
    [InlineData("{\"max_logs\": 0}", 100)]
    [InlineData("{\"max_logs\": -5}", 100)]
    [InlineData("{\"max_logs\": 2.5}", 100)]
    [InlineData("[1,2]", 100)]
    [InlineData("{\"osu_dir\": \"C:\\\\osu!\", \"max_logs\": 250}", 250)]
    public void MaxLogsFromSettings(string? json, int expected) => Assert.Equal(expected, LogRetention.MaxLogsFrom(json));

    [Fact]
    public void SessionLogRunsHousekeepingAtStartAndOnEachNewFile()
    {
        var calls = new List<string?>();
        var t0 = new DateTime(2026, 12, 23, 12, 0, 0, DateTimeKind.Utc).Ticks;
        LogRecord Rec(double s) => new(t0 + (long)(s * TimeSpan.TicksPerSecond), 1f, 2f, 0, RecordFlags.None, 255);
        using (var log = new SessionLog("/logs", () => new LogHeader(1, "t", 1, 1, 1, 1, 0, ""),
                   _ => new MemoryStream(), housekeeping: p => { lock (calls) calls.Add(p); }))
        {
            log.Append(Rec(0));
            log.Append(Rec(10));
        }
        Assert.Equal(3, calls.Count);
        Assert.Null(calls[0]);
        Assert.EndsWith("120000.haim", calls[1]);
        Assert.EndsWith("120010.haim", calls[2]);
    }
}
