using HoverAim.Core.Filter;

namespace HoverAim.Core.Tests;

public class ActiveParamsTests
{
    private const string Settings = """
        {"Profiles": [{"Tablet": "Wacom CTL-472", "Filters": [
          {"Path": "HoverAim.Plugin.HoverAimFilter", "Enable": true, "Settings": [
            {"Property": "ShakeSmoothingHz", "Value": 4.0}, {"Property": "SpeedRelease", "Value": 0.55}]}]}]}
        """;

    private static FilterParams Live => FilterParams.FromSliders(9.5, 0.7, 1.5, 0.6, true, 3);

    [Fact]
    public void HeaderUsesTheLiveSettingsWhenTheFilterIsOn()
    {
        var active = new ActiveFilterParams();
        active.Publish(new object(), Live);
        var json = active.HeaderJson(Settings, "Wacom CTL-472");
        Assert.Equal(Live, FilterParams.FromJson(json!));
    }

    [Fact]
    public void LiveSettingsWinOverStaleSettingsFile()
    {
        var active = new ActiveFilterParams();
        active.Publish(new object(), Live);
        var fromFile = FilterParams.FromOtdSettings(Settings, "Wacom CTL-472")!;
        Assert.NotEqual(fromFile, active.Current);
        Assert.Equal(Live.ShakeSmoothingHz, FilterParams.FromJson(active.HeaderJson(Settings, "Wacom CTL-472")!).ShakeSmoothingHz);
    }

    [Fact]
    public void HeaderFallsBackToTheSettingsFileWhenNoFilterIsRunning()
    {
        var active = new ActiveFilterParams();
        var json = active.HeaderJson(Settings, "Wacom CTL-472");
        Assert.Equal(4.0, FilterParams.FromJson(json!).ShakeSmoothingHz);
        Assert.Equal(0.55, FilterParams.FromJson(json!).SpeedRelease);
    }

    [Fact]
    public void NothingWhenNeitherKnowsTheFilter()
    {
        Assert.Null(new ActiveFilterParams().HeaderJson("", "Wacom CTL-472"));
    }

    [Fact]
    public void ClearedWhenTheFilterIsDisposed()
    {
        var active = new ActiveFilterParams();
        var filter = new object();
        active.Publish(filter, Live);
        active.Clear(filter);
        Assert.Null(active.Current);
        Assert.Equal(4.0, FilterParams.FromJson(active.HeaderJson(Settings, "Wacom CTL-472")!).ShakeSmoothingHz);
    }

    [Fact]
    public void OldFilterDisposedAfterTheNewOneStartedKeepsTheNewSettings()
    {
        var active = new ActiveFilterParams();
        var oldFilter = new object();
        var newFilter = new object();
        active.Publish(oldFilter, FilterParams.FromSliders(5, 0.2, 0, 0, false, 0));
        active.Publish(newFilter, Live); // OTD reloaded the profile: the new filter starts first
        active.Clear(oldFilter);         // then the old one is disposed
        Assert.Equal(Live, active.Current);
    }
}
