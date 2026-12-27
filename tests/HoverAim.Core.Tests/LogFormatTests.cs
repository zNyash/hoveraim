using HoverAim.Core.Log;

namespace HoverAim.Core.Tests;

public class LogFormatTests
{
    private static LogHeader Header() => new(
        Version: 1,
        TabletName: "Wacom CTL-472",
        DigitizerWidthMm: 152f,
        DigitizerHeightMm: 95f,
        DigitizerMaxX: 15200f,
        DigitizerMaxY: 9500f,
        StartUtcTicks: 639331105314389727,
        OtdSettingsJson: "{\"Revision\":\"0.6.8\"}",
        FilterParamsJson: "{\"ShakeSmoothingHz\":8}");

    private static readonly LogRecord[] Records =
    {
        new(639331105314389727, 100.5f, 200.25f, 0, RecordFlags.NearProximity, 255),
        new(639331105314464727, 101f, 201f, 12, RecordFlags.NearProximity | RecordFlags.Tip, 3),
        new(639331105314539727, 5000f, 4000f, 0, RecordFlags.FilteredOutput, 255),
    };

    private static MemoryStream WriteSample(out long headerEnd)
    {
        var ms = new MemoryStream();
        using (var w = new LogWriter(ms, Header(), leaveOpen: true))
        {
            w.Flush();
            headerEnd = ms.Length;
            foreach (var r in Records) w.Write(r);
        }
        ms.Position = 0;
        return ms;
    }

    [Fact]
    public void ReadsALogTheLoggerStillHasOpen()
    {
        // The Logger keeps today's log open for writing (FileShare.Read, like SessionLog). On Windows a reader that
        // doesn't allow writers (File.OpenRead) can't open it at all: hoveraim tune crashed on the current log.
        var path = Path.Combine(Path.GetTempPath(), $"hoveraim-open-{Guid.NewGuid():N}.haim");
        try
        {
            using var writing = new FileStream(path, FileMode.CreateNew, FileAccess.Write, FileShare.Read);
            using (var w = new LogWriter(writing, Header(), leaveOpen: true))
                foreach (var r in Records) w.Write(r);
            writing.Flush();

            var (header, records) = LogReader.ReadFile(path);
            Assert.Equal(Header(), header);
            Assert.Equal(Records, records);
        }
        finally { File.Delete(path); }
    }

    [Fact]
    public void RoundTripsHeaderAndRecords()
    {
        var ms = WriteSample(out _);
        var (header, records) = LogReader.Read(ms);
        Assert.Equal(Header(), header);
        Assert.Equal(Records, records);
    }

    [Fact]
    public void ReadsHeadersWrittenBeforeFilterParamsWereLogged()
    {
        var json = System.Text.Encoding.UTF8.GetBytes(
            "{\"Version\":1,\"TabletName\":\"t\",\"DigitizerWidthMm\":1,\"DigitizerHeightMm\":1," +
            "\"DigitizerMaxX\":1,\"DigitizerMaxY\":1,\"StartUtcTicks\":0,\"OtdSettingsJson\":\"\"}");
        var ms = new MemoryStream();
        var w = new BinaryWriter(ms);
        w.Write(LogHeader.Magic);
        w.Write((ushort)1);
        w.Write((uint)json.Length);
        w.Write(json);
        ms.Position = 0;
        var (header, _) = LogReader.Read(ms);
        Assert.Null(header.FilterParamsJson);
    }

    [Fact]
    public void RecordIs20Bytes()
    {
        var ms = WriteSample(out var headerEnd);
        Assert.Equal(headerEnd + 3 * 20, ms.Length);
    }

    [Fact]
    public void ReaderIgnoresTruncatedTail()
    {
        var ms = WriteSample(out _);
        ms.Position = ms.Length;
        ms.Write(new byte[7]);
        ms.Position = 0;
        var (_, records) = LogReader.Read(ms);
        Assert.Equal(3, records.Count);
    }

    [Fact]
    public void RejectsBadMagic()
    {
        var ms = new MemoryStream("NOPE\x01\x00\x00\x00\x00\x00"u8.ToArray());
        Assert.Throws<InvalidDataException>(() => LogReader.Read(ms));
    }

    private static byte[] ReferenceBytes(in LogRecord r)
    {
        var ms = new MemoryStream();
        using (var w = new BinaryWriter(ms))
        {
            w.Write(r.UtcTicks);
            w.Write(r.X);
            w.Write(r.Y);
            w.Write(r.Pressure);
            w.Write((byte)r.Flags);
            w.Write(r.HoverDistance);
        }
        return ms.ToArray();
    }

    private static LogRecord[] RandomRecords()
    {
        var rng = new Random(1234);
        var specials = new[] { float.NaN, float.PositiveInfinity, float.NegativeInfinity, 0f, -0f };
        var list = new List<LogRecord>();
        for (var i = 0; i < 1000; i++)
        {
            float F() => i % 7 == 0 ? specials[rng.Next(specials.Length)] : (float)(rng.NextDouble() * 40000 - 20000);
            long ticks = i % 11 == 0 ? (i % 2 == 0 ? long.MaxValue : long.MinValue + i) : rng.NextInt64(long.MinValue, long.MaxValue);
            list.Add(new LogRecord(ticks, F(), F(), (ushort)rng.Next(65536), (RecordFlags)rng.Next(256),
                i % 5 == 0 ? (byte)255 : (byte)rng.Next(256)));
        }
        return list.ToArray();
    }

    [Fact]
    public void EncodeMatchesTheOldBinaryWriterLayout()
    {
        foreach (var r in RandomRecords())
        {
            var dest = new byte[LogRecord.Size];
            r.Encode(dest);
            Assert.Equal(ReferenceBytes(r), dest);
        }
    }

    [Fact]
    public void DecodeReadsWhatEncodeWrote()
    {
        foreach (var r in RandomRecords())
        {
            var dest = new byte[LogRecord.Size];
            r.Encode(dest);
            var d = LogRecord.Decode(dest);
            Assert.Equal(r.UtcTicks, d.UtcTicks);
            Assert.Equal(BitConverter.SingleToInt32Bits(r.X), BitConverter.SingleToInt32Bits(d.X));
            Assert.Equal(BitConverter.SingleToInt32Bits(r.Y), BitConverter.SingleToInt32Bits(d.Y));
            Assert.Equal(r.Pressure, d.Pressure);
            Assert.Equal(r.Flags, d.Flags);
            Assert.Equal(r.HoverDistance, d.HoverDistance);
        }
    }

    [Fact]
    public void LogWriterFileBytesUnchanged()
    {
        var ms = WriteSample(out var headerEnd);
        var bytes = ms.ToArray();
        var expected = new List<byte>(bytes.Take((int)headerEnd));
        foreach (var r in Records) expected.AddRange(ReferenceBytes(r));
        Assert.Equal(expected.ToArray(), bytes);
    }
}
