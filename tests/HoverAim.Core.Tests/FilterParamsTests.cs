using HoverAim.Core.Filter;

namespace HoverAim.Core.Tests;

public class FilterParamsTests
{
    private static readonly HabitPoint[] Flat = new FilterParams().HabitCurve;
    private const string OldFile =
        "{\"ShakeSmoothingHz\": 8, \"SpeedRelease\": 1, \"HabitCurve\": [{\"TravelMm\": 10, \"Multiplier\": 0.5}]}";

    [Fact]
    public void DefaultsAreTheMeasuredValues()
    {
        var d = new FilterParams();
        Assert.Equal(6.0, d.ShakeSmoothingHz);
        Assert.Equal(0.2, d.SpeedRelease);
        Assert.Equal(0.0, d.BrakingWeight);
        Assert.Equal(0.0, d.StreamSteadiness);
        Assert.Equal(0.0, d.HabitStrength);
        Assert.False(d.PredictionEnabled);
    }

    [Fact]
    public void HabitFileGivesOnlyTheCurve()
    {
        var p = new FilterParams { ShakeSmoothingHz = 3 }.WithHabitCurveFrom(OldFile);
        Assert.Equal(3, p.ShakeSmoothingHz);
        Assert.Equal(new FilterParams().SpeedRelease, p.SpeedRelease);
        Assert.Equal(new[] { new HabitPoint(10, 0.5) }, p.HabitCurve);
    }

    [Theory]
    [InlineData(null)]
    [InlineData("")]
    [InlineData("{not json")]
    [InlineData("{}")]
    [InlineData("{\"HabitCurve\": []}")]
    public void HabitFileMissingOrBrokenGivesFlatCurve(string? json)
    {
        var p = new FilterParams { HabitCurve = new[] { new HabitPoint(5, 2) } }.WithHabitCurveFrom(json);
        Assert.Equal(Flat, p.HabitCurve);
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
        var p = FilterParams.FromOtdSettings(Settings(true, "/p.json"), "Wacom CTL-472", OldFile);
        Assert.NotNull(p);
        Assert.Equal(4, p!.ShakeSmoothingHz);
        Assert.Equal(0.55, p.SpeedRelease);
        Assert.Equal(1.5, p.BrakingWeight);
        Assert.Equal(0.8, p.StreamSteadiness);
        Assert.Equal(0.25, p.HabitStrength);
        Assert.True(p.PredictionEnabled);
        Assert.Equal(3, p.PredictionMs);
        Assert.Equal(new[] { new HabitPoint(10, 0.5) }, p.HabitCurve);
    }

    [Fact]
    public void FromOtdSettingsIsNullWhenTheFilterIsOff()
    {
        Assert.Null(FilterParams.FromOtdSettings(Settings(false, ""), "Wacom CTL-472", null));
        Assert.Null(FilterParams.FromOtdSettings("", "Wacom CTL-472", null));
    }
}
