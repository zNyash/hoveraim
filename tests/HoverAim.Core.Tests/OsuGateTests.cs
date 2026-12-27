using HoverAim.Core.Log;

namespace HoverAim.Core.Tests;

public class OsuGateTests
{
    private static readonly DateTime T0 = new(2026, 12, 24, 12, 0, 0, DateTimeKind.Utc);

    private sealed class FakeOsu : IOsuProcess
    {
        public bool Running;
        public int Calls;
        public bool IsRunning() { Calls++; return Running; }
    }

    private static OsuGate Gate(FakeOsu osu) => new(osu, TimeSpan.FromSeconds(2), TimeSpan.FromSeconds(10));

    [Fact]
    public void ClosedBeforeOsuStarts()
    {
        var osu = new FakeOsu();
        var g = Gate(osu);
        Assert.False(g.ShouldLog(T0));
        Assert.False(g.ShouldLog(T0.AddSeconds(5)));
    }

    [Fact]
    public void OpensWhenOsuStartsWithinOnePoll()
    {
        var osu = new FakeOsu();
        var g = Gate(osu);
        Assert.False(g.ShouldLog(T0));
        osu.Running = true;
        Assert.True(g.ShouldLog(T0.AddSeconds(2)));
    }

    [Fact]
    public void PollsAtMostEveryInterval()
    {
        var osu = new FakeOsu { Running = true };
        var g = Gate(osu);
        for (var ms = 0; ms < 1990; ms += 1) g.ShouldLog(T0.AddMilliseconds(ms));
        Assert.Equal(1, osu.Calls);
        g.ShouldLog(T0.AddSeconds(2));
        Assert.Equal(2, osu.Calls);
    }

    [Fact]
    public void ClosesTenSecondsAfterOsuIsGone()
    {
        var osu = new FakeOsu { Running = true };
        var g = Gate(osu);
        Assert.True(g.ShouldLog(T0));
        osu.Running = false;
        Assert.True(g.ShouldLog(T0.AddSeconds(9.9)));
        Assert.False(g.ShouldLog(T0.AddSeconds(10)));
        Assert.False(g.ShouldLog(T0.AddSeconds(60)));
    }

    [Fact]
    public void GapUnderTenSecondsStaysOpen()
    {
        var osu = new FakeOsu { Running = true };
        var g = Gate(osu);
        Assert.True(g.ShouldLog(T0));
        osu.Running = false;
        for (var s = 0.5; s < 8; s += 0.5) Assert.True(g.ShouldLog(T0.AddSeconds(s)));
        osu.Running = true; // osu! restarted after 8 s
        for (var s = 8.0; s < 30; s += 0.5) Assert.True(g.ShouldLog(T0.AddSeconds(s)));
    }

    [Fact]
    public void ProcessCheckThatThrowsCountsAsNotRunning()
    {
        var g = new OsuGate(new ThrowingOsu(), TimeSpan.FromSeconds(2), TimeSpan.FromSeconds(10));
        Assert.False(g.ShouldLog(T0));
    }

    private sealed class ThrowingOsu : IOsuProcess
    {
        public bool IsRunning() => throw new UnauthorizedAccessException();
    }

    [Theory]
    [InlineData("osu!.exe", true)]
    [InlineData("osu!", true)]
    [InlineData("osu!.exe\n", true)]
    [InlineData(" osu!.exe\n", true)]
    [InlineData("\tosu!\r\n", true)]
    [InlineData("\vosu!\f", true)]
    [InlineData("osu-winello", false)]
    [InlineData("tosu", false)]
    [InlineData("osu", false)]
    [InlineData("", false)]
    public void LinuxNameMatcher(string comm, bool expected) => Assert.Equal(expected, OsuProcess.IsOsuComm(System.Text.Encoding.ASCII.GetBytes(comm)));

    [Fact]
    public void LinuxScanReadsOnlyCommNames()
    {
        var root = Directory.CreateTempSubdirectory("proc").FullName;
        try
        {
            void Proc(string pid, string comm)
            {
                Directory.CreateDirectory(Path.Combine(root, pid));
                File.WriteAllText(Path.Combine(root, pid, "comm"), comm + "\n");
            }
            Proc("12", "tosu");
            Proc("13", "osu-winello");
            Directory.CreateDirectory(Path.Combine(root, "self"));
            Assert.False(new LinuxOsuProcess(root).IsRunning());
            Proc("14", "osu!.exe");
            Assert.True(new LinuxOsuProcess(root).IsRunning());
        }
        finally { Directory.Delete(root, true); }
    }
}

public class LinuxOsuProcessTests : IDisposable
{
    private readonly string _root = Directory.CreateTempSubdirectory("proc").FullName;

    public void Dispose() => Directory.Delete(_root, true);

    private void Proc(string pid, string comm)
    {
        Directory.CreateDirectory(Path.Combine(_root, pid));
        File.WriteAllText(Path.Combine(_root, pid, "comm"), comm);
    }

    private void Gone(string pid) => Directory.Delete(Path.Combine(_root, pid), true);

    [Fact]
    public void FindsOsuByComm()
    {
        Proc("1", "systemd\n");
        Proc("4242", "osu!.exe\n");
        Assert.True(new LinuxOsuProcess(_root).IsRunning());
    }

    [Fact]
    public void FindsNativeOsuName()
    {
        Proc("77", "osu!\n");
        Assert.True(new LinuxOsuProcess(_root).IsRunning());
    }

    [Fact]
    public void CommWithNewlineMatches()
    {
        Proc("9", "osu!.exe\n");
        Assert.True(new LinuxOsuProcess(_root).IsRunning());
        Gone("9");
        Proc("10", "osu!.exe"); // no newline at all
        Assert.True(new LinuxOsuProcess(_root).IsRunning());
    }

    [Fact]
    public void CachedPidExitedFindsNewPid()
    {
        var check = new LinuxOsuProcess(_root);
        Proc("100", "osu!.exe\n");
        Assert.True(check.IsRunning());
        Assert.True(check.IsRunning()); // answered from the cached pid
        Gone("100");
        Assert.False(check.IsRunning());
        Proc("205", "osu!.exe\n"); // osu! restarted under a new pid
        Assert.True(check.IsRunning());
        Gone("205");
        Assert.False(check.IsRunning());
    }

    [Fact]
    public void CachedPidReusedByAnotherProgramIsNotOsu()
    {
        var check = new LinuxOsuProcess(_root);
        Proc("100", "osu!.exe\n");
        Assert.True(check.IsRunning());
        File.WriteAllText(Path.Combine(_root, "100", "comm"), "bash\n");
        Assert.False(check.IsRunning());
    }

    [Fact]
    public void NonDigitEntriesIgnored()
    {
        Proc("self", "osu!.exe\n");
        Proc("12a", "osu!.exe\n");
        Proc("-5", "osu!.exe\n");
        File.WriteAllText(Path.Combine(_root, "99"), "osu!.exe\n"); // a file, not a process folder
        Assert.False(new LinuxOsuProcess(_root).IsRunning());
    }

    [Fact]
    public void NotRunningReturnsFalse()
    {
        Proc("1", "systemd\n");
        Proc("2", "tosu\n");
        Proc("3", "osu-winello\n");
        Proc("4", "osu\n");
        Assert.False(new LinuxOsuProcess(_root).IsRunning());
        Assert.False(new LinuxOsuProcess(Path.Combine(_root, "missing")).IsRunning());
    }

    [Fact]
    public void ProcessWithoutCommIsSkipped()
    {
        Directory.CreateDirectory(Path.Combine(_root, "5"));
        Proc("6", "osu!.exe\n");
        Assert.True(new LinuxOsuProcess(_root).IsRunning());
    }
}
