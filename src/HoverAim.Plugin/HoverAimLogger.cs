using OpenTabletDriver.Plugin.Attributes;
using OpenTabletDriver.Plugin.Output;
using OpenTabletDriver.Plugin.Tablet;

namespace HoverAim.Plugin;

/// <summary>Pass-through: while osu! is running, records every raw report to the HoverAim logs folder (~/.local/share/hoveraim/logs on Linux, %LOCALAPPDATA%\HoverAim\logs on Windows) and emits it unchanged.</summary>
[PluginName("HoverAim Logger")]
public sealed class HoverAimLogger : IPositionedPipelineElement<IDeviceReport>
{
    public PipelinePosition Position => PipelinePosition.Raw;

    public event Action<IDeviceReport>? Emit;

    [TabletReference]
    public TabletReference? TabletReference { get; set; }

    public void Consume(IDeviceReport value)
    {
        try
        {
            var tablet = TabletReference;
            if (tablet != null && value is IAbsolutePositionReport)
            {
                var ticks = PluginShared.Clock.UtcNowTicks;
                PluginShared.LoggerHeartbeat.Beat(ticks);
                PluginShared.SessionFor(tablet).Append(ReportConvert.ToRecord(value, ticks));
            }
        }
        catch
        {
            // logging must never affect the pen
        }
        Emit?.Invoke(value);
    }
}
