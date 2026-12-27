using HoverAim.Core.Filter;

namespace HoverAim.Core.Tests;

public class ActiveParamsTests
{
    private const string Settings = """
        {"Profiles": [{"Tablet": "Wacom CTL-472", "Filters": [
          {"Path": "HoverAim.Plugin.HoverAimFilter", "Enable": true, "Settings": [
            {"Property": "ShakeSmoothingHz", "Value": 4.0}, {"Property": "SpeedRelease", "Value": 0.55}]}]}]}
        """;

    private const string Tablet = "Wacom CTL-472";
    private static readonly long Now = TimeSpan.TicksPerSecond * 1000;
    private static FilterParams Live => FilterParams.FromSliders(9.5, 0.7, 1.5, 0.6, true, 3);
    private static FilterParams Other => FilterParams.FromSliders(5, 0.2, 0, 0, false, 0);

    private static ActiveFilterParams.Slot Running(ActiveFilterParams a, string tablet, FilterParams p, long beat)
    {
        var s = a.Register(p, Now);
        s.Beat(tablet, beat);
        return s;
    }

    private static double Shake(string? json) => FilterParams.FromJson(json!).ShakeSmoothingHz;

    [Fact]
    public void HeaderUsesTheLiveSettingsWhenTheFilterIsSendingReports()
    {
        var a = new ActiveFilterParams();
        Running(a, Tablet, Live, Now);
        Assert.Equal(Live, FilterParams.FromJson(a.HeaderJson(Settings, Tablet, Now)!));
    }

    [Fact]
    public void LiveSettingsWinOverStaleSettingsFile()
    {
        var a = new ActiveFilterParams();
        Running(a, Tablet, Live, Now);
        Assert.Equal(9.5, Shake(a.HeaderJson(Settings, Tablet, Now)));
    }

    [Fact]
    public void HeaderFallsBackToTheSettingsFileWhenNoFilterIsRunning()
    {
        var json = new ActiveFilterParams().HeaderJson(Settings, Tablet, Now);
        Assert.Equal(4.0, Shake(json));
        Assert.Equal(0.55, FilterParams.FromJson(json!).SpeedRelease);
    }

    [Fact]
    public void NothingWhenNeitherKnowsTheFilter()
    {
        Assert.Null(new ActiveFilterParams().HeaderJson("", Tablet, Now));
    }

    [Fact]
    public void ReleasedWhenTheFilterIsDisposed()
    {
        var a = new ActiveFilterParams();
        var s = Running(a, Tablet, Live, Now);
        a.Release(s);
        Assert.Equal(4.0, Shake(a.HeaderJson(Settings, Tablet, Now)));
    }

    [Fact]
    public void SettingsOfAFilterThatStoppedSendingReportsAreNotTrusted()
    {
        // OTD turned the filter off without disposing it: no more beats
        var a = new ActiveFilterParams();
        Running(a, Tablet, Live, Now);
        var justInside = Now + ActiveFilterParams.Window;
        var justOutside = justInside + 1;
        Assert.Equal(9.5, Shake(a.HeaderJson(Settings, Tablet, justInside)));
        Assert.Equal(4.0, Shake(a.HeaderJson(Settings, Tablet, justOutside)));
        Assert.Null(a.HeaderJson("", Tablet, justOutside));
    }

    [Fact]
    public void ABeatJustAfterTheClockReadStillCounts()
    {
        // the header read the clock, then the filter beat before the slot was read
        var a = new ActiveFilterParams();
        Running(a, Tablet, Live, Now + 10);
        Assert.Equal(9.5, Shake(a.HeaderJson(Settings, Tablet, Now)));
    }

    [Fact]
    public void ABeatFarInTheFutureDoesNotCount()
    {
        var a = new ActiveFilterParams();
        Running(a, Tablet, Live, Now + ActiveFilterParams.FutureSkew + 1);
        Assert.Equal(4.0, Shake(a.HeaderJson(Settings, Tablet, Now)));
    }

    // What OTD stores in settings.json is the decimal the user typed; the filter's float properties widen it.
    public static TheoryData<double> Typed() => new() { 0.2, 0.35, 1.1, 0.7, 6.3, 0.15, 2.45 };

    [Theory]
    [MemberData(nameof(Typed))]
    public void LiveHeaderMatchesTheSettingsFileForValuesNotExactInFloat(double typed)
    {
        var f = (float)typed;
        var live = FilterParams.FromSliders(f, f, f, Math.Min(f, 1f), true, Math.Min(f, 10f));
        Assert.NotEqual(typed, live.SpeedRelease); // the float really did widen
        var a = new ActiveFilterParams();
        Running(a, Tablet, live, Now);

        var t = typed.ToString(System.Globalization.CultureInfo.InvariantCulture);
        var c = Math.Min(typed, 1).ToString(System.Globalization.CultureInfo.InvariantCulture);
        var settings = $$"""
            {"Profiles": [{"Tablet": "Wacom CTL-472", "Filters": [
              {"Path": "HoverAim.Plugin.HoverAimFilter", "Enable": true, "Settings": [
                {"Property": "ShakeSmoothingHz", "Value": {{t}}}, {"Property": "SpeedRelease", "Value": {{t}}},
                {"Property": "BrakingWeight", "Value": {{t}}}, {"Property": "StreamSteadiness", "Value": {{c}}},
                {"Property": "PredictionEnabled", "Value": true}, {"Property": "PredictionMs", "Value": {{t}}}]}]}]}
            """;
        var fromFile = FilterParams.FromOtdSettings(settings, Tablet)!;
        Assert.Equal(typed, fromFile.SpeedRelease);
        Assert.Equal(fromFile.ToJson(), a.HeaderJson("", Tablet, Now));
        Assert.Equal(fromFile.ToJson(), FilterParams.FromJson(a.HeaderJson("", Tablet, Now)!).ToJson());
    }

    [Fact]
    public void TheFilterItselfStillGetsTheWidenedValues()
    {
        var live = FilterParams.FromSliders(0.2f, 0.2f, 0.2f, 0.2f, false, 0);
        var a = new ActiveFilterParams();
        Running(a, Tablet, live, Now);
        Assert.Equal((double)0.2f, live.SpeedRelease); // untouched: the filter's output stays bit-identical
    }

    [Fact]
    public void FilterThatHasNotSeenAReportYetHasNoTablet()
    {
        var a = new ActiveFilterParams();
        a.Register(Live, Now); // settings applied, no report yet
        Assert.Equal(4.0, Shake(a.HeaderJson(Settings, Tablet, Now)));
    }

    [Fact]
    public void EachTabletGetsItsOwnFilterSettings()
    {
        var a = new ActiveFilterParams();
        Running(a, "Tablet A", Live, Now);
        Running(a, "Tablet B", Other, Now);
        Assert.Equal(9.5, Shake(a.HeaderJson("", "Tablet A", Now)));
        Assert.Equal(5.0, Shake(a.HeaderJson("", "Tablet B", Now)));
    }

    [Fact]
    public void TabletWithTheFilterOffDoesNotGetTheOtherTabletsSettings()
    {
        var a = new ActiveFilterParams();
        Running(a, "Tablet B", Other, Now);
        Assert.Null(a.HeaderJson("", Tablet, Now));
        Assert.Equal(4.0, Shake(a.HeaderJson(Settings, Tablet, Now)));
    }

    [Fact]
    public void OldFilterDisposedAfterTheNewOneStartedKeepsTheNewSettings()
    {
        var a = new ActiveFilterParams();
        var old = Running(a, Tablet, Other, Now);
        Running(a, Tablet, Live, Now + 1); // OTD reloaded the profile: the new filter starts first
        a.Release(old);
        Assert.Equal(9.5, Shake(a.HeaderJson(Settings, Tablet, Now + 1)));
    }

    [Fact]
    public void NewestBeatWinsWhenTwoFiltersClaimOneTablet()
    {
        var a = new ActiveFilterParams();
        Running(a, Tablet, Other, Now);
        Running(a, Tablet, Live, Now + 5);
        Assert.Equal(9.5, Shake(a.HeaderJson(Settings, Tablet, Now + 5)));
    }

    [Fact]
    public void ChangedSettingsBeforeTheFirstReportAreUsed()
    {
        var a = new ActiveFilterParams();
        var s = a.Register(Other, Now);
        s.Update(Live);
        s.Beat(Tablet, Now);
        Assert.Equal(9.5, Shake(a.HeaderJson(Settings, Tablet, Now)));
    }

    [Fact]
    public void ReleaseThenBeatRegistersNothing()
    {
        var a = new ActiveFilterParams();
        var p = a.NewPublisher();
        p.Set(Live, Now);
        p.Release();
        p.Beat(Tablet, Now, Live);
        p.Set(Live, Now);
        Assert.Equal(0, a.SlotCount);
        Assert.Equal(4.0, Shake(a.HeaderJson(Settings, Tablet, Now)));
    }

    [Fact]
    public void ReleaseRacingFirstBeatLeavesNoSlot()
    {
        for (var i = 0; i < 10_000; i++)
        {
            var a = new ActiveFilterParams();
            var p = a.NewPublisher();
            using var go = new ManualResetEventSlim();
            var beat = new Thread(() => { go.Wait(); p.Beat(Tablet, Now, Live); });
            var release = new Thread(() => { go.Wait(); p.Release(); });
            beat.Start(); release.Start();
            go.Set();
            beat.Join(); release.Join();
            Assert.Equal(0, a.SlotCount);
        }
    }

    [Fact]
    public void IdleSlotsArePrunedOnRegister()
    {
        var a = new ActiveFilterParams();
        for (var i = 0; i < 100; i++) a.NewPublisher().Set(Live, Now); // never beat
        Assert.Equal(100, a.SlotCount);
        a.NewPublisher().Set(Live, Now + ActiveFilterParams.Window + 1);
        Assert.Equal(1, a.SlotCount);
    }

    [Fact]
    public void BeatingSlotsAreNotPrunedWhileLive()
    {
        var a = new ActiveFilterParams();
        var p = a.NewPublisher();
        p.Set(Live, Now);
        p.Beat(Tablet, Now + ActiveFilterParams.Window, Live);
        a.NewPublisher().Set(Other, Now + ActiveFilterParams.Window + 1);
        Assert.Equal(2, a.SlotCount);
    }

    [Fact]
    public void PrunedFilterThatBeatsAgainIsLive()
    {
        var a = new ActiveFilterParams();
        var p = a.NewPublisher();
        p.Set(Live, Now);
        var later = Now + ActiveFilterParams.Window * 3;
        a.NewPublisher().Set(Other, later); // prunes p's idle slot
        Assert.Equal(1, a.SlotCount);
        p.Beat(Tablet, later + 1, Live);
        Assert.Equal(9.5, Shake(a.HeaderJson("", Tablet, later + 1)));
    }

    [Fact]
    public void PublisherBeatDoesNotAllocate()
    {
        var a = new ActiveFilterParams();
        var p = a.NewPublisher();
        var live = Live; // the property builds a new object each time
        p.Set(live, Now);
        p.Beat(Tablet, Now, live);
        var before = GC.GetAllocatedBytesForCurrentThread();
        for (var i = 0; i < 1000; i++) p.Beat(Tablet, Now + i, live);
        Assert.True(GC.GetAllocatedBytesForCurrentThread() - before < 256);
    }
}
