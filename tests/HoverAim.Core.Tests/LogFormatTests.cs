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
        OtdSettingsJson: "{\"Revision\":\"0.6.8\"}");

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
    public void RoundTripsHeaderAndRecords()
    {
        var ms = WriteSample(out _);
        var (header, records) = LogReader.Read(ms);
        Assert.Equal(Header(), header);
        Assert.Equal(Records, records);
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
}
