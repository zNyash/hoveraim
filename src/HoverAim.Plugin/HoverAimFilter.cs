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
public sealed class HoverAimFilter : AsyncPositionedPipelineElement<IDeviceReport>, IDisposable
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
    public float ShakeSmoothingHz { get => _shakeSmoothingHz; set { _shakeSmoothingHz = value; SettingsChanged(); } }
    private float _shakeSmoothingHz;

    [Property("Speed release"), Unit("Hz per mm/s"), DefaultPropertyValue(0.2f),
     ToolTip("How fast smoothing gets out of the way as you speed up. Higher = freer fast movement; lower = heavier fast movement. Cutoff = Shake smoothing + this x pen speed (mm/s).")]
    public float SpeedRelease { get => _speedRelease; set { _speedRelease = value; SettingsChanged(); } }
    private float _speedRelease;

    [Property("Braking weight"), DefaultPropertyValue(0f),
     ToolTip("Extra weight while you slow down at the end of a jump, so the cursor slides past the circle less. Costs a little lag at the end of jumps. 0 = off.")]
    public float BrakingWeight { get => _brakingWeight; set { _brakingWeight = value; SettingsChanged(); } }
    private float _brakingWeight;

    [Property("Stream steadiness"), DefaultPropertyValue(0f),
     ToolTip("0..1. Extra sideways stability when your pen moves in a stream-like way (quick back-and-forth, or steady even-speed motion). Judged only from your own pen movement; it never reads the game. Positions along your movement are kept, so rhythm and spacing don't change. 0 = off.")]
    public float StreamSteadiness { get => _streamSteadiness; set { _streamSteadiness = value; SettingsChanged(); } }
    private float _streamSteadiness;

    [BooleanProperty("Prediction", ""), DefaultPropertyValue(false),
     ToolTip("Looks a few ms ahead along your own movement, to hide the lag smoothing adds. Too much makes the cursor run past where you stop.")]
    public bool PredictionEnabled { get => _predictionEnabled; set { _predictionEnabled = value; SettingsChanged(); } }
    private bool _predictionEnabled;

    [Property("Prediction (ms)"), Unit("ms"), DefaultPropertyValue(0f), ToolTip("How far ahead Prediction looks, 0..10 ms. Used only when Prediction is on.")]
    public float PredictionMs { get => _predictionMs; set { _predictionMs = value; SettingsChanged(); } }
    private float _predictionMs;

    [BooleanProperty("Log filtered output", ""), DefaultPropertyValue(true),
     ToolTip("Also writes what the filter sent to the cursor into the HoverAim log, so hoveraim can compare it with your raw pen. Only works while HoverAim Logger is enabled; does nothing otherwise. Leave it on.")]
    public bool LogFilteredOutput { get; set; }

    // OTD sets the properties when it loads the profile, before any report: publish them so the Logger's header
    // records what this filter really runs with. Once the filter has started its settings no longer change.
    private void SettingsChanged()
    {
        if (_filter != null || _disposed) return;
        _params = null;
        if (_slot == null) _slot = PluginShared.ActiveParams.Register(Params());
        else _slot.Update(Params());
    }

    private ActiveFilterParams.Slot? _slot;
    private bool _disposed;

    public new void Dispose() // the base's isn't virtual: re-implementing IDisposable makes OTD's Dispose() call land here
    {
        _disposed = true;
        if (_slot != null) PluginShared.ActiveParams.Release(_slot);
        _slot = null;
        base.Dispose();
    }

    private FilterParams Params()
    {
        if (_params != null) return _params;
        return _params = FilterParams.FromSliders(ShakeSmoothingHz, SpeedRelease, BrakingWeight, StreamSteadiness,
            PredictionEnabled, PredictionMs);
    }

    // One geometry per tablet reference: rebuilt only when OTD hands this filter a different reference.
    private TabletReference? _geometryFor;
    private TabletGeometry _geometry;

    private TabletGeometry Geometry()
    {
        var tablet = TabletReference!;
        if (!ReferenceEquals(tablet, _geometryFor))
        {
            _geometry = PluginShared.GeometryOf(tablet);
            _geometryFor = tablet;
        }
        return _geometry;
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
        if (!_disposed)
        {
            _slot ??= PluginShared.ActiveParams.Register(Params());
            _slot.Beat(TabletReference.Properties.Name ?? "", PluginShared.Clock.UtcNowTicks); // the Logger's header trusts live settings only while this beats
        }
        _filter ??= new AimFilter(Params());
        _filter.Push(Now(), Geometry().ToMm(report.Position));
    }

    protected override void UpdateState()
    {
        if (_filter == null || State is not IAbsolutePositionReport report || TabletReference == null || !PenIsInRange())
            return;
        report.Position = Geometry().ToUnits(_filter.Sample(Now()));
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
            if (!PluginShared.LoggerHeartbeat.IsAlive(ticks)) return; // HoverAim Logger is off: log nothing
            if (ticks - _lastLogTicks < TimeSpan.TicksPerSecond / 250) return; // 250 Hz is plenty for analysis
            _lastLogTicks = ticks;
            PluginShared.Session.Current?.Append(ReportConvert.ToRecord(report, ticks, RecordFlags.FilteredOutput));
        }
        catch
        {
            // never affect the pen
        }
    }
}
