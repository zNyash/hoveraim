using System.Text;
using System.Text.Json;

namespace HoverAim.Core.Log;

public static class LogReader
{
    /// <summary>Reads a HAIM file from disk, even while the Logger still has it open for writing: on Windows,
    /// File.OpenRead refuses a file someone is writing, so this lets writers (and deleters) share it.</summary>
    public static (LogHeader Header, IReadOnlyList<LogRecord> Records) ReadFile(string path)
    {
        using var fs = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete);
        return Read(fs);
    }

    /// <summary>Reads a whole HAIM file. A partial record at the end (crash mid-write) is ignored.</summary>
    public static (LogHeader Header, IReadOnlyList<LogRecord> Records) Read(Stream s)
    {
        using var r = new BinaryReader(s, Encoding.UTF8, leaveOpen: true);
        var magic = r.ReadBytes(4);
        if (magic.Length != 4 || !magic.AsSpan().SequenceEqual(LogHeader.Magic))
            throw new InvalidDataException("Not a HoverAim log (bad magic).");
        var version = r.ReadUInt16();
        if (version != LogHeader.CurrentVersion)
            throw new InvalidDataException($"Unsupported log version {version}.");
        var jsonLen = r.ReadUInt32();
        var json = r.ReadBytes(checked((int)jsonLen));
        if (json.Length != jsonLen) throw new InvalidDataException("Truncated header.");
        var header = JsonSerializer.Deserialize<LogHeader>(json)
                     ?? throw new InvalidDataException("Empty header.");

        var records = new List<LogRecord>();
        var buf = new byte[LogRecord.Size];
        while (true)
        {
            var n = ReadFully(s, buf);
            if (n < LogRecord.Size) break;
            records.Add(new LogRecord(
                BitConverter.ToInt64(buf, 0),
                BitConverter.ToSingle(buf, 8),
                BitConverter.ToSingle(buf, 12),
                BitConverter.ToUInt16(buf, 16),
                (RecordFlags)buf[18],
                buf[19]));
        }
        return (header, records);
    }

    private static int ReadFully(Stream s, byte[] buf)
    {
        var total = 0;
        while (total < buf.Length)
        {
            var n = s.Read(buf, total, buf.Length - total);
            if (n == 0) break;
            total += n;
        }
        return total;
    }
}
