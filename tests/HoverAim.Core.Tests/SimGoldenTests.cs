using System.Globalization;
using HoverAim.Core.Filter;
using HoverAim.Core.Sim;

namespace HoverAim.Core.Tests;

public class SimGoldenTests : IDisposable
{
    private readonly string _dir = Directory.CreateTempSubdirectory("simgolden").FullName;

    public void Dispose() => Directory.Delete(_dir, true);

    private static byte[] Golden(string name) => File.ReadAllBytes(Path.Combine(AppContext.BaseDirectory, "Golden", name + ".bin"));

    public static TheoryData<string> Names() => new(SimGoldenData.Cases().Select(c => c.Name));

    private string Log()
    {
        var log = Path.Combine(_dir, "log.haim");
        if (!File.Exists(log)) SimGoldenData.WriteLog(log);
        return log;
    }

    [Theory]
    [MemberData(nameof(Names))]
    public void OutputBytesUnchanged(string name)
    {
        var c = SimGoldenData.Cases().Single(x => x.Name == name);
        var p = FilterParams.FromJson(c.ParamsJson);
        var outPath = Path.Combine(_dir, name + ".bin");
        var req = new SimRequest(Log(), p, c.From ?? double.NegativeInfinity, c.To ?? double.PositiveInfinity,
            c.Hz ?? p.OutputHz, outPath);

        var n = SimHandler.Handle(req, new TrackCache());

        var bytes = File.ReadAllBytes(outPath);
        Assert.Equal(bytes.Length, n * 16);
        Assert.Equal(Golden(name), bytes);
    }

    [Theory]
    [MemberData(nameof(Names))]
    public void ServeLineGivesTheSameBytes(string name)
    {
        var c = SimGoldenData.Cases().Single(x => x.Name == name);
        var outPath = Path.Combine(_dir, name + "-serve.bin");
        string J(string s) => System.Text.Json.JsonSerializer.Serialize(s);
        var line = $"{{\"log\": {J(Log())}, \"params\": {c.ParamsJson}, \"out\": {J(outPath)}"
                   + (c.From is { } f ? $", \"from\": {f.ToString("R", CultureInfo.InvariantCulture)}" : "")
                   + (c.To is { } t ? $", \"to\": \"{t.ToString("R", CultureInfo.InvariantCulture)}\"" : "") // numbers may arrive as strings
                   + (c.Hz is { } h ? $", \"hz\": {h.ToString(CultureInfo.InvariantCulture)}" : "") + "}";

        SimHandler.Handle(SimRequest.FromJsonLine(line), new TrackCache());

        Assert.Equal(Golden(name), File.ReadAllBytes(outPath));
    }

    [Fact]
    public void CliArgsGiveTheSameRequestAsAServeLine()
    {
        var pf = Path.Combine(_dir, "p.json");
        File.WriteAllText(pf, """{"StreamSteadiness": 0.5}""");
        var fromArgs = SimRequest.FromArgs(new Dictionary<string, string>
        {
            ["log"] = "a.haim", ["out"] = "o.bin", ["params"] = pf, ["from"] = "10.5", ["to"] = "20", ["hz"] = "500",
        });
        var fromLine = SimRequest.FromJsonLine("""{"log": "a.haim", "out": "o.bin", "params": {"StreamSteadiness": 0.5}, "from": 10.5, "to": 20, "hz": 500}""");
        Assert.Equal(fromLine, fromArgs);
    }

    [Fact]
    public void SameLogIsReadOnceAndChangedFileIsReadAgain()
    {
        var cache = new TrackCache();
        var log = Log();
        var first = cache.Get(log);
        Assert.Same(first, cache.Get(log));

        using (var fs = new FileStream(log, FileMode.Append)) fs.Write(new byte[LogRecordSize()]); // the Logger is still writing: file grew
        Assert.NotSame(first, cache.Get(log));
    }

    private static int LogRecordSize() => HoverAim.Core.Log.LogRecord.Size;

    [Fact]
    public void WindowOnUnsortedLogMatchesFilteringEveryRecord()
    {
        var (h, recs) = SimGoldenData.Log();
        var shuffled = recs.ToList();
        (shuffled[200], shuffled[201]) = (shuffled[201], shuffled[200]); // a clock step backwards
        var track = PenTrack.FromLog(h, shuffled);
        var from = SimGoldenData.StartUnix + 0.5;
        var to = SimGoldenData.StartUnix + 1.5;
        var expected = shuffled.Where(r => (r.Flags & HoverAim.Core.Log.RecordFlags.FilteredOutput) == 0)
            .Count(r => { var s = Simulator.UnixSeconds(r.UtcTicks); return s >= from && s <= to; });
        Assert.Equal(expected, track.Window(from, to).Count);
    }

    [Theory]
    [InlineData("0")]
    [InlineData("-5")]
    [InlineData("NaN")]
    [InlineData("\"Infinity\"")]
    public void BadRateIsRejectedWithAClearMessage(string hz)
    {
        var line = $$"""{"log": "a.haim", "out": "o.bin", "hz": {{hz}}}""";
        var e = Assert.ThrowsAny<Exception>(() => SimRequest.FromJsonLine(line.Replace("NaN", "\"NaN\"")));
        Assert.Contains("hz", e.Message);
        Assert.Contains("positive", e.Message);
        var cli = Assert.Throws<ArgumentException>(() => SimRequest.FromArgs(new Dictionary<string, string>
            { ["log"] = "a.haim", ["out"] = "o.bin", ["hz"] = hz.Trim('"') }));
        Assert.Contains("positive", cli.Message);
    }
}
