using System.Numerics;
using HoverAim.Core.Filter;
using HoverAim.Core.Log;
using OpenTabletDriver.Plugin.Attributes;
using OpenTabletDriver.Plugin.Output;
using OpenTabletDriver.Plugin.Tablet;

namespace HoverAim.Plugin;

/// <summary>
/// Speed-adaptive smoothing tuned from your own logs. Input: only the pen's reports.
/// It never reads the game, maps or replays, and never moves the cursor toward anything.
/// </summary>
[PluginName("HoverAim Filter")]
public sealed class HoverAimFilter : AsyncPositionedPipelineElement<IDeviceReport>
{
    private static readonly FilterParams D = new();
    private AimFilter? _filter;
    private FilterParams? _params;
    private long _lastLogTicks;

    public override PipelinePosition Position => PipelinePosition.PreTransform;

    [TabletReference]
    public TabletReference? TabletReference { get; set; }

    [Property("Shake smoothing"), Unit("Hz"), DefaultPropertyValue(4.0f),
     ToolTip("How heavy the aim is when barely moving. Lower = heavier.")]
    public float ShakeSmoothingHz { get; set; }

    [Property("Speed release"), Unit("Hz per mm/s"), DefaultPropertyValue(0.55f),
     ToolTip("How fast smoothing gets out of the way as you speed up. Higher = freer fast movement.")]
    public float SpeedRelease { get; set; }

    [Property("Braking weight"), DefaultPropertyValue(1.5f),
     ToolTip("Extra heaviness while you slow down, so stopping on a circle is easier. 0 = off.")]
    public float BrakingWeight { get; set; }

    [Property("Stream steadiness"), DefaultPropertyValue(0.8f),
     ToolTip("0..1. Extra sideways stability during streams and spaced streams. Positions along the stream are kept.")]
    public float StreamSteadiness { get; set; }

    [Property("Habit correction"), DefaultPropertyValue(0f),
     ToolTip("0..1. Shapes braking with the curve fitted from your data (needs a params file). 0 = off.")]
    public float HabitStrength { get; set; }

    [BooleanProperty("Prediction", ""), DefaultPropertyValue(false),
     ToolTip("Hide the remaining smoothing delay by predicting a few ms ahead from your own pen motion.")]
    public bool PredictionEnabled { get; set; }

    [Property("Prediction (ms)"), Unit("ms"), DefaultPropertyValue(0f), ToolTip("0..10 ms. Used only when Prediction is on.")]
    public float PredictionMs { get; set; }

    [BooleanProperty("Log filtered output", ""), DefaultPropertyValue(true),
     ToolTip("Adds the filter's output to the HoverAim Logger session file (for tuning).")]
    public bool LogFilteredOutput { get; set; }

    [Property("Params file"), DefaultPropertyValue(""),
     ToolTip("Optional path to params.json from 'hoveraim fit'. When set, its fitted values replace the smoothing, speed, braking and stream sliders. Prediction and Habit correction always come from here.")]
    public string ParamsFile { get; set; } = "";

    private FilterParams Params()
    {
        if (_params != null) return _params;
        FilterParams p = new()
        {
            ShakeSmoothingHz = ShakeSmoothingHz,
            SpeedRelease = SpeedRelease,
            BrakingWeight = BrakingWeight,
            StreamSteadiness = Math.Clamp(StreamSteadiness, 0, 1),
            HabitStrength = Math.Clamp(HabitStrength, 0, 1),
            PredictionEnabled = PredictionEnabled,
            PredictionMs = Math.Clamp(PredictionMs, 0, 10),
        };
        var path = ParamsFile?.Trim();
        if (!string.IsNullOrEmpty(path))
        {
            path = path.StartsWith("~/")
                ? Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), path[2..])
                : path;
            try
            {
                if (File.Exists(path)) p = p.WithFitted(FilterParams.FromJson(File.ReadAllText(path)));
            }
            catch
            {
                // bad file: keep the sliders
            }
        }
        return _params = p;
    }

    private (float X, float Y) UnitsPerMm()
    {
        var d = TabletReference!.Properties.Specifications.Digitizer;
        return (d.MaxX / d.Width, d.MaxY / d.Height);
    }

    private static readonly long StartTicks = PluginShared.Clock.UtcNowTicks;

    // seconds since plugin load: keeps double precision at the microsecond level
    private static double Now() => (PluginShared.Clock.UtcNowTicks - StartTicks) / (double)TimeSpan.TicksPerSecond;

    protected override void ConsumeState()
    {
        if (State is not IAbsolutePositionReport report || TabletReference == null)
        {
            OnEmit();
            return;
        }
        _filter ??= new AimFilter(Params());
        var (ux, uy) = UnitsPerMm();
        _filter.Push(Now(), new Vector2(report.Position.X / ux, report.Position.Y / uy));
    }

    protected override void UpdateState()
    {
        if (_filter == null || State is not IAbsolutePositionReport report || TabletReference == null || !PenIsInRange())
            return;
        var (ux, uy) = UnitsPerMm();
        var mm = _filter.Sample(Now());
        report.Position = new Vector2(mm.X * ux, mm.Y * uy);
        State = report;
        OnEmit();

        if (LogFilteredOutput) LogOutput(report);
    }

    private void LogOutput(IDeviceReport report)
    {
        try
        {
            var ticks = PluginShared.Clock.UtcNowTicks;
            if (ticks - _lastLogTicks < TimeSpan.TicksPerSecond / 250) return; // 250 Hz is plenty for analysis
            _lastLogTicks = ticks;
            SessionLog.Shared?.Append(ReportConvert.ToRecord(report, ticks, RecordFlags.FilteredOutput));
        }
        catch
        {
            // never affect the pen
        }
    }
}
