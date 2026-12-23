using HoverAim.Core.Log;
using OpenTabletDriver.Plugin.Tablet;

namespace HoverAim.Plugin;

public static class ReportConvert
{
    public static LogRecord ToRecord(IDeviceReport r, long utcTicks, RecordFlags extra = RecordFlags.None)
    {
        float x = 0, y = 0;
        ushort pressure = 0;
        var flags = extra;
        byte hover = LogRecord.UnknownHover;

        if (r is IAbsolutePositionReport abs)
        {
            x = abs.Position.X;
            y = abs.Position.Y;
        }
        if (r is ITabletReport tab)
        {
            pressure = (ushort)Math.Min(tab.Pressure, ushort.MaxValue);
            if (tab.Pressure > 0) flags |= RecordFlags.Tip;
            var buttons = tab.PenButtons;
            if (buttons is { Length: > 0 } && buttons[0]) flags |= RecordFlags.Button1;
            if (buttons is { Length: > 1 } && buttons[1]) flags |= RecordFlags.Button2;
        }
        if (r is IProximityReport prox)
        {
            if (prox.NearProximity) flags |= RecordFlags.NearProximity;
            hover = (byte)Math.Min(prox.HoverDistance, 254u);
        }
        return new LogRecord(utcTicks, x, y, pressure, flags, hover);
    }
}
