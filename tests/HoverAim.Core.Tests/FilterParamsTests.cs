using HoverAim.Core.Filter;

namespace HoverAim.Core.Tests;

public class FilterParamsTests
{
    [Fact]
    public void DefaultsAreTheMeasuredValues()
    {
        var d = new FilterParams();
        Assert.Equal(6.0, d.ShakeSmoothingHz);
        Assert.Equal(0.2, d.SpeedRelease);
        Assert.Equal(0.0, d.BrakingWeight);
        Assert.Equal(0.0, d.StreamSteadiness);
        Assert.False(d.PredictionEnabled);
    }

    private static string Settings(bool enabled, string paramsFile, string tablet = "Wacom CTL-472") => $$"""
        {"Profiles": [{"Tablet": "{{tablet}}", "Filters": [
          {"Path": "Other.Filter", "Enable": true, "Settings": [{"Property": "ShakeSmoothingHz", "Value": 99}]},
          {"Path": "HoverAim.Plugin.HoverAimFilter", "Enable": {{(enabled ? "true" : "false")}}, "Settings": [
            {"Property": "ShakeSmoothingHz", "Value": 4.0}, {"Property": "SpeedRelease", "Value": 0.55},
            {"Property": "BrakingWeight", "Value": 1.5}, {"Property": "StreamSteadiness", "Value": 0.8},
            {"Property": "HabitStrength", "Value": 0.25}, {"Property": "PredictionEnabled", "Value": true},
            {"Property": "PredictionMs", "Value": 3.0}, {"Property": "Frequency", "Value": 1000.0},
            {"Property": "ParamsFile", "Value": "{{paramsFile}}"}]}]}]}
        """;

    [Fact]
    public void FromOtdSettingsUsesSlidersAndIgnoresParamsFileEntry()
    {
        var p = FilterParams.FromOtdSettings(Settings(true, "/p.json"), "Wacom CTL-472");
        Assert.NotNull(p);
        Assert.Equal(4, p!.ShakeSmoothingHz);
        Assert.Equal(0.55, p.SpeedRelease);
        Assert.Equal(1.5, p.BrakingWeight);
        Assert.Equal(0.8, p.StreamSteadiness);
        Assert.True(p.PredictionEnabled);
        Assert.Equal(3, p.PredictionMs);
    }

    [Fact]
    public void FromOtdSettingsIgnoresALeftoverHabitEntry()
    {
        // Settings(...) still holds a HabitStrength entry, as an OTD profile saved before the removal does
        Assert.Contains("HabitStrength", Settings(true, ""));
        var p = FilterParams.FromOtdSettings(Settings(true, ""), "Wacom CTL-472");
        Assert.NotNull(p);
        Assert.Equal(1.5, p!.BrakingWeight);
        Assert.DoesNotContain("Habit", p.ToJson());
    }

    [Fact]
    public void FromJsonIgnoresOldHabitKeys()
    {
        var p = FilterParams.FromJson("""{"BrakingWeight": 1.5, "HabitStrength": 1, "HabitCurve": [{"TravelMm": 0, "Multiplier": 0}]}""");
        Assert.Equal(1.5, p.BrakingWeight);
        Assert.DoesNotContain("Habit", p.ToJson());
    }

    [Fact]
    public void FromOtdSettingsIsNullWhenTheFilterIsOff()
    {
        Assert.Null(FilterParams.FromOtdSettings(Settings(false, ""), "Wacom CTL-472"));
        Assert.Null(FilterParams.FromOtdSettings("", "Wacom CTL-472"));
    }
}
