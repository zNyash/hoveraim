using HoverAim.Core.Log;

namespace HoverAim.Core.Tests;

public class LoggerHeartbeatTests
{
    private const long T0 = 638_000_000_000_000_000;

    [Fact]
    public void NeverBeatenIsNotAlive()
    {
        Assert.False(new LoggerHeartbeat().IsAlive(T0));
    }

    [Fact]
    public void AliveWithinOneSecondOfABeat()
    {
        var h = new LoggerHeartbeat();
        h.Beat(T0);
        Assert.True(h.IsAlive(T0));
        Assert.True(h.IsAlive(T0 + TimeSpan.TicksPerSecond));
    }

    [Fact]
    public void DeadMoreThanOneSecondAfterTheLastBeat()
    {
        var h = new LoggerHeartbeat();
        h.Beat(T0);
        Assert.False(h.IsAlive(T0 + TimeSpan.TicksPerSecond + 1));
    }

    [Fact]
    public void ABeatInTheFutureDoesNotCount()
    {
        var h = new LoggerHeartbeat();
        h.Beat(T0);
        Assert.False(h.IsAlive(T0 - 1));
    }

    [Fact]
    public void ANewerBeatRevivesIt()
    {
        var h = new LoggerHeartbeat();
        h.Beat(T0);
        var later = T0 + 5 * TimeSpan.TicksPerSecond;
        Assert.False(h.IsAlive(later));
        h.Beat(later);
        Assert.True(h.IsAlive(later + TimeSpan.TicksPerSecond / 2));
    }
}
