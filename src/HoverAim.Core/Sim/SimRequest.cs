using HoverAim.Core.Filter;
using System.Globalization;
using System.Runtime.InteropServices;
using System.Text.Json;
using HoverAim.Core.Log;

namespace HoverAim.Core.Sim;

/// <summary>One simulator job: run Params over Log between From and To (UTC unix s) at Hz, write the samples to Out.</summary>
public sealed record SimRequest(string Log, FilterParams Params, double From, double To, double Hz, string Out)
{
    /// <summary>A serve-mode request: {"log": F, "params": {...}, "from": S, "to": S, "out": O[, "hz": H]}.</summary>
    public static SimRequest FromJsonLine(string line)
    {
        using var doc = JsonDocument.Parse(line);
        var r = doc.RootElement;
        var p = r.TryGetProperty("params", out var pe) ? FilterParams.FromJson(pe.GetRawText()) : new FilterParams();
        var from = r.TryGetProperty("from", out var fe) ? Num(fe) : double.NegativeInfinity;
        var to = r.TryGetProperty("to", out var te) ? Num(te) : double.PositiveInfinity;
        var hz = r.TryGetProperty("hz", out var he) ? Num(he) : p.OutputHz;
        return new SimRequest(r.GetProperty("log").GetString()!, p, from, to, CheckRate(hz), r.GetProperty("out").GetString()!);
    }

    /// <summary>A one-shot request from the command line options (--log, --out, and optionally --params FILE, --from, --to, --hz).</summary>
    public static SimRequest FromArgs(IReadOnlyDictionary<string, string> opts)
    {
        var p = opts.TryGetValue("params", out var pp) ? FilterParams.FromJson(File.ReadAllText(pp)) : new FilterParams();
        var from = opts.TryGetValue("from", out var f) ? double.Parse(f, CultureInfo.InvariantCulture) : double.NegativeInfinity;
        var to = opts.TryGetValue("to", out var t) ? double.Parse(t, CultureInfo.InvariantCulture) : double.PositiveInfinity;
        var hz = opts.TryGetValue("hz", out var h) ? double.Parse(h, CultureInfo.InvariantCulture) : p.OutputHz;
        return new SimRequest(opts["log"], p, from, to, CheckRate(hz), opts["out"]);
    }

    private static double CheckRate(double hz) =>
        double.IsFinite(hz) && hz > 0 ? hz : throw new ArgumentException($"hz must be a positive number, got {hz.ToString(CultureInfo.InvariantCulture)}");

    private static double Num(JsonElement e) =>
        e.ValueKind == JsonValueKind.String ? double.Parse(e.GetString()!, CultureInfo.InvariantCulture) : e.GetDouble();
}

/// <summary>The pen track of each log read so far. A log is read again only if the file changed (the Logger may still be writing it).</summary>
public sealed class TrackCache
{
    private readonly Dictionary<string, (long Length, DateTime Written, PenTrack Track)> _tracks = new();

    public PenTrack Get(string path)
    {
        var info = new FileInfo(path);
        if (_tracks.TryGetValue(path, out var e) && info.Exists && e.Length == info.Length && e.Written == info.LastWriteTimeUtc)
            return e.Track;
        var (header, records) = LogReader.ReadFile(path);
        var track = PenTrack.FromLog(header, records);
        // the stat was taken before reading: a write that lands in between makes the next request read again, never serve stale data
        _tracks[path] = (info.Exists ? info.Length : 0, info.Exists ? info.LastWriteTimeUtc : default, track);
        return track;
    }
}

public static class SimHandler
{
    /// <summary>Runs the request and writes its samples in one go; returns how many.</summary>
    public static int Handle(SimRequest req, TrackCache cache)
    {
        var track = cache.Get(req.Log);
        var output = Simulator.Run(track, req.Params, req.From, req.To, req.Hz);
        using var fs = new FileStream(req.Out, FileMode.Create, FileAccess.Write, FileShare.None, 1);
        fs.Write(MemoryMarshal.AsBytes(output.Span));
        return output.Count;
    }
}
