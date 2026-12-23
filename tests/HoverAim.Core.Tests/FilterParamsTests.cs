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
}
