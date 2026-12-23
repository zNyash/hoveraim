using System.Text;
using System.Text.Json;

namespace HoverAim.Core.Log;

/// <summary>Writes the HAIM format: magic, u16 version, u32 json length, json header, 20-byte records.</summary>
public sealed class LogWriter : IDisposable
{
    private readonly BinaryWriter _w;

    public LogWriter(Stream s, LogHeader h, bool leaveOpen = false)
    {
        _w = new BinaryWriter(s, Encoding.UTF8, leaveOpen);
        var json = JsonSerializer.SerializeToUtf8Bytes(h);
        _w.Write(LogHeader.Magic);
        _w.Write((ushort)LogHeader.CurrentVersion);
        _w.Write((uint)json.Length);
        _w.Write(json);
    }

    public void Write(in LogRecord r)
    {
        _w.Write(r.UtcTicks);
        _w.Write(r.X);
        _w.Write(r.Y);
        _w.Write(r.Pressure);
        _w.Write((byte)r.Flags);
        _w.Write(r.HoverDistance);
    }

    public void Flush() => _w.Flush();

    public void Dispose() => _w.Dispose();
}
