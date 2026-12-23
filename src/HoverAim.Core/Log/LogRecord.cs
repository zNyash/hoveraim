namespace HoverAim.Core.Log;

[Flags]
public enum RecordFlags : byte
{
    None = 0,
    NearProximity = 1,
    Tip = 2,
    Button1 = 4,
    Button2 = 8,
    FilteredOutput = 128,
}

/// <summary>One pen sample. X/Y are tablet units. HoverDistance 255 = unknown.</summary>
public readonly record struct LogRecord(
    long UtcTicks, float X, float Y, ushort Pressure, RecordFlags Flags, byte HoverDistance)
{
    public const int Size = 20;
    public const byte UnknownHover = 255;
}
