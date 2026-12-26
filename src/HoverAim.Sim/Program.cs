// hoveraim-sim --log <file.haim> --params <p.json> [--from <utcSec>] [--to <utcSec>] --out <file.bin> [--hz 1000]
// hoveraim-sim --serve
//   Reads one JSON request per line on stdin: {"log": F, "params": {...}, "from": S, "to": S, "out": O[, "hz": H]}
//   and answers each with a line "ok <samples>" or "error <message>". Logs are read once and kept, so a fit
//   can run hundreds of parameter sets without starting a process or reading a log each time. Ends on EOF.
// Output: little-endian records of float64 t (UTC unix s), float32 x, float32 y (tablet units).
using System.Globalization;
using System.Text.Json;
using HoverAim.Core.Filter;
using HoverAim.Core.Log;

if (args is ["--defaults"])
{
    Console.WriteLine(new FilterParams().ToJson());
    return 0;
}

var cache = new Dictionary<(string, double, double), (LogHeader, List<LogRecord>)>();

if (args is ["--serve"])
{
    string? line;
    while ((line = Console.In.ReadLine()) != null)
    {
        if (line.Trim().Length == 0) continue;
        try
        {
            using var doc = JsonDocument.Parse(line);
            var r = doc.RootElement;
            var p = r.TryGetProperty("params", out var pe) ? FilterParams.FromJson(pe.GetRawText()) : new FilterParams();
            var from = r.TryGetProperty("from", out var fe) ? Num(fe) : double.NegativeInfinity;
            var to = r.TryGetProperty("to", out var te) ? Num(te) : double.PositiveInfinity;
            var hz = r.TryGetProperty("hz", out var he) ? Num(he) : p.OutputHz;
            var n = Simulate(r.GetProperty("log").GetString()!, p, from, to, hz, r.GetProperty("out").GetString()!);
            Console.Out.WriteLine($"ok {n}");
        }
        catch (Exception e)
        {
            Console.Out.WriteLine("error " + e.Message.ReplaceLineEndings(" "));
        }
        Console.Out.Flush();
    }
    return 0;
}

var opts = new Dictionary<string, string>();
for (var i = 0; i + 1 < args.Length; i += 2) opts[args[i].TrimStart('-')] = args[i + 1];
if (!opts.ContainsKey("log") || !opts.ContainsKey("out"))
{
    Console.Error.WriteLine("usage: hoveraim-sim --log F.haim [--params P.json] [--from S] [--to S] [--hz 1000] --out O.bin\n" +
                            "       hoveraim-sim --serve   (JSON requests on stdin, see Program.cs)");
    return 2;
}

var fp = opts.TryGetValue("params", out var pp) ? FilterParams.FromJson(File.ReadAllText(pp)) : new FilterParams();
var f0 = opts.TryGetValue("from", out var f) ? double.Parse(f, CultureInfo.InvariantCulture) : double.NegativeInfinity;
var t1 = opts.TryGetValue("to", out var t) ? double.Parse(t, CultureInfo.InvariantCulture) : double.PositiveInfinity;
var ohz = opts.TryGetValue("hz", out var h) ? double.Parse(h, CultureInfo.InvariantCulture) : fp.OutputHz;
Simulate(opts["log"], fp, f0, t1, ohz, opts["out"]);
return 0;

static double Num(JsonElement e) =>
    e.ValueKind == JsonValueKind.String ? double.Parse(e.GetString()!, CultureInfo.InvariantCulture) : e.GetDouble();

int Simulate(string log, FilterParams p, double from, double to, double hz, string outPath)
{
    if (!cache.TryGetValue((log, from, to), out var entry))
    {
        LogHeader header;
        IReadOnlyList<LogRecord> records;
        (header, records) = LogReader.ReadFile(log);   // the Logger may still be writing it
        var window = records.Where(r => { var s = Simulator.UnixSeconds(r.UtcTicks); return s >= from && s <= to; }).ToList();
        cache[(log, from, to)] = entry = (header, window);
    }
    var (h, recs) = entry;
    var outp = Simulator.Run(recs, h, p, hz);
    var upmmX = h.DigitizerMaxX / h.DigitizerWidthMm;
    var upmmY = h.DigitizerMaxY / h.DigitizerHeightMm;
    using (var w = new BinaryWriter(new BufferedStream(File.Create(outPath), 1 << 16)))
    {
        foreach (var (T, mm) in outp)
        {
            w.Write(T);
            w.Write(mm.X * upmmX);
            w.Write(mm.Y * upmmY);
        }
    }
    return outp.Count;
}
