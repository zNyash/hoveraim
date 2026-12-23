using HoverAim.Core.Filter;

namespace HoverAim.Core.Tests;

public class FilterParamsTests
{
    [Fact]
    public void FittedFileKeepsUiPredictionAndHabitStrength()
    {
        var ui = new FilterParams { PredictionEnabled = true, PredictionMs = 4, HabitStrength = 0.5, ShakeSmoothingHz = 4 };
        var file = new FilterParams
        {
            ShakeSmoothingHz = 2.5, SpeedRelease = 0.3, BrakingWeight = 2.2, BrakingRefAccel = 15000,
            StreamSteadiness = 0.6, HabitCurve = new[] { new HabitPoint(10, 1.2) },
            PredictionEnabled = false, PredictionMs = 0, HabitStrength = 0,
        };
        var m = ui.WithFitted(file);
        Assert.True(m.PredictionEnabled);
        Assert.Equal(4, m.PredictionMs);
        Assert.Equal(0.5, m.HabitStrength);
        Assert.Equal(2.5, m.ShakeSmoothingHz);
        Assert.Equal(0.3, m.SpeedRelease);
        Assert.Equal(2.2, m.BrakingWeight);
        Assert.Equal(15000, m.BrakingRefAccel);
        Assert.Equal(0.6, m.StreamSteadiness);
        Assert.Equal(file.HabitCurve, m.HabitCurve);
    }

    private const string Fitted = "{\"ShakeSmoothingHz\": 8, \"SpeedRelease\": 1, \"BrakingWeight\": 0, \"StreamSteadiness\": 0}";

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
    public void FromOtdSettingsAppliesTheParamsFileOnTopOfTheSliders()
    {
        var p = FilterParams.FromOtdSettings(Settings(true, "/p.json"), "Wacom CTL-472",
            path => path == "/p.json" ? Fitted : null);
        Assert.NotNull(p);
        Assert.Equal(8, p!.ShakeSmoothingHz);
        Assert.Equal(1, p.SpeedRelease);
        Assert.Equal(0, p.BrakingWeight);
        Assert.Equal(0, p.StreamSteadiness);
        Assert.Equal(0.25, p.HabitStrength);
        Assert.True(p.PredictionEnabled);
        Assert.Equal(3, p.PredictionMs);
    }

    [Fact]
    public void FromOtdSettingsUsesSlidersWhenThereIsNoParamsFile()
    {
        var p = FilterParams.FromOtdSettings(Settings(true, ""), "Wacom CTL-472", _ => Fitted);
        Assert.Equal(4, p!.ShakeSmoothingHz);
        Assert.Equal(1.5, p.BrakingWeight);
    }

    [Fact]
    public void FromOtdSettingsKeepsSlidersWhenTheParamsFileIsBroken()
    {
        var p = FilterParams.FromOtdSettings(Settings(true, "/p.json"), "Wacom CTL-472", _ => "{not json");
        Assert.Equal(4, p!.ShakeSmoothingHz);
    }

    [Fact]
    public void FromOtdSettingsIsNullWhenTheFilterIsOff()
    {
        Assert.Null(FilterParams.FromOtdSettings(Settings(false, ""), "Wacom CTL-472", _ => null));
        Assert.Null(FilterParams.FromOtdSettings("", "Wacom CTL-472", _ => null));
    }
}
