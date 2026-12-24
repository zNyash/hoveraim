using HoverAim.Core;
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

    [Property("Shake smoothing"), Unit("Hz"), DefaultPropertyValue(6.0f),
     ToolTip("How heavy the cursor feels when you're barely moving. Lower is heavier and steadier but adds lag; higher is lighter and more raw. Hz is the cutoff for the smoothing: movement that wobbles faster than this many times per second gets smoothed out.")]
    public float ShakeSmoothingHz { get; set; }

    [Property("Speed release"), Unit("Hz per mm/s"), DefaultPropertyValue(0.2f),
     ToolTip("How fast smoothing gets out of the way as you speed up. Higher = freer fast movement; lower = heavier fast movement. Cutoff = Shake smoothing + this x pen speed (mm/s).")]
    public float SpeedRelease { get; set; }

    [Property("Braking weight"), DefaultPropertyValue(0f),
     ToolTip("Extra weight while you slow down at the end of a jump, so the cursor slides past the circle less. Costs a little lag at the end of jumps. 0 = off.")]
    public float BrakingWeight { get; set; }

    [Property("Stream steadiness"), DefaultPropertyValue(0f),
     ToolTip("0..1. Extra sideways stability when your pen moves in a stream-like way (quick back-and-forth, or steady even-speed motion). Judged only from your own pen movement; it never reads the game. Positions along your movement are kept, so rhythm and spacing don't change. 0 = off.")]
    public float StreamSteadiness { get; set; }

    [Property("Habit correction"), DefaultPropertyValue(0f),
     ToolTip("0..1, off (0) by default. Makes braking follow your own habits: hoveraim fit runs your jumps through the filter and saves, per jump length, a braking multiplier from 0 to 2 that lands them neither short nor long. This sets how much of that curve is used. It only changes how strongly braking smooths and does nothing unless Braking weight is above 0 too.")]
    public float HabitStrength { get; set; }

    [BooleanProperty("Prediction", ""), DefaultPropertyValue(false),
     ToolTip("Looks a few ms ahead along your own movement, to hide the lag smoothing adds. Too much makes the cursor run past where you stop.")]
    public bool PredictionEnabled { get; set; }

    [Property("Prediction (ms)"), Unit("ms"), DefaultPropertyValue(0f), ToolTip("How far ahead Prediction looks, 0..10 ms. Used only when Prediction is on.")]
    public float PredictionMs { get; set; }

    [BooleanProperty("Log filtered output", ""), DefaultPropertyValue(true),
     ToolTip("Also writes what the filter sent to the cursor into the HoverAim log, so hoveraim can compare it with your raw pen. Leave it on.")]
    public bool LogFilteredOutput { get; set; }

    private FilterParams Params()
    {
        if (_params != null) return _params;
        var p = FilterParams.FromSliders(ShakeSmoothingHz, SpeedRelease, BrakingWeight, StreamSteadiness,
                HabitStrength, PredictionEnabled, PredictionMs)
            .WithHabitCurveFrom(HoverAimPaths.ReadHabitFile());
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
        // Log before emitting: downstream OTD turns this same report into screen pixels in place.
        if (LogFilteredOutput) LogOutput(report);
        State = report;
        OnEmit();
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
