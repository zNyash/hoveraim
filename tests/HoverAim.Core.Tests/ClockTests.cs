namespace HoverAim.Core.Tests;

public class ClockTests
{
    private sealed class Fake
    {
        public long Wall = new DateTime(2026, 12, 23, 12, 0, 0, DateTimeKind.Utc).Ticks;
        public long Mono;
    }

    private static SystemClock Make(Fake f) => new(() => f.Wall, () => f.Mono);

    [Fact]
    public void ReanchorsAfterSuspend()
    {
        var f = new Fake();
        var c = Make(f);
        _ = c.UtcNowTicks;
        f.Wall += TimeSpan.FromHours(8).Ticks; // suspended: wall moved, monotonic did not
        f.Mono += TimeSpan.FromMilliseconds(1).Ticks;
        Assert.Equal(f.Wall, c.UtcNowTicks);
    }

    [Fact]
    public void StaysMonotonicWithinAStreamOfReports()
    {
        var f = new Fake();
        var c = Make(f);
        var start = c.UtcNowTicks;
        // wall clock gets stepped back by NTP while reports keep arriving every 7.5 ms
        f.Wall -= TimeSpan.FromMilliseconds(300).Ticks;
        var prev = start;
        for (var i = 1; i <= 100; i++)
        {
            f.Mono += TimeSpan.FromMilliseconds(7.5).Ticks;
            f.Wall += TimeSpan.FromMilliseconds(7.5).Ticks;
            var now = c.UtcNowTicks;
            Assert.True(now > prev);
            prev = now;
        }
    }

    [Fact]
    public void ReanchorsAfterIdleWhenWallDiffers()
    {
        var f = new Fake();
        var c = Make(f);
        _ = c.UtcNowTicks;
        f.Wall -= TimeSpan.FromMilliseconds(300).Ticks; // NTP step
        f.Mono += TimeSpan.FromSeconds(2).Ticks;        // pen away for 2 s
        f.Wall += TimeSpan.FromSeconds(2).Ticks;
        Assert.Equal(f.Wall, c.UtcNowTicks);
    }
}
