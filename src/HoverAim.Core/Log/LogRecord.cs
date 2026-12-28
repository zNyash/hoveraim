using System.Buffers.Binary;

namespace HoverAim.Core.Log;

[Flags]
public enum RecordFlags : byte
{
    None = 0,
    NearProximity = 1,
    Tip = 2,
    Button1 = 4,
    Button2 = 8,
    /// <summary>Raw pen as the HoverAim filter received it. Raw pen without this flag was written by the Logger.</summary>
    FilterInput = 16,
    FilteredOutput = 128,
}

/// <summary>One pen sample. X/Y are tablet units. HoverDistance 255 = unknown.</summary>
public readonly record struct LogRecord(
    long UtcTicks, float X, float Y, ushort Pressure, RecordFlags Flags, byte HoverDistance)
{
    public const int Size = 20;
    public const byte UnknownHover = 255;

    /// <summary>The one record layout, little-endian: i64 ticks, f32 x, f32 y, u16 pressure, u8 flags, u8 hover.</summary>
    public void Encode(Span<byte> dest)
    {
        BinaryPrimitives.WriteInt64LittleEndian(dest, UtcTicks);
        BinaryPrimitives.WriteSingleLittleEndian(dest[8..], X);
        BinaryPrimitives.WriteSingleLittleEndian(dest[12..], Y);
        BinaryPrimitives.WriteUInt16LittleEndian(dest[16..], Pressure);
        dest[18] = (byte)Flags;
        dest[19] = HoverDistance;
    }

    public static LogRecord Decode(ReadOnlySpan<byte> src) => new(
        BinaryPrimitives.ReadInt64LittleEndian(src),
        BinaryPrimitives.ReadSingleLittleEndian(src[8..]),
        BinaryPrimitives.ReadSingleLittleEndian(src[12..]),
        BinaryPrimitives.ReadUInt16LittleEndian(src[16..]),
        (RecordFlags)src[18],
        src[19]);
}
