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
        Span<byte> buf = stackalloc byte[LogRecord.Size];
        r.Encode(buf);
        _w.Write(buf);
    }

    public void Flush() => _w.Flush();

    public void Dispose() => _w.Dispose();
}
