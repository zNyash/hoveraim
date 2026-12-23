// hoveraim-sim --log <file.haim> --params <p.json> [--from <utcSec>] [--to <utcSec>] --out <file.bin> [--hz 1000]
// Output: little-endian records of float64 t (UTC unix s), float32 x, float32 y (tablet units).
using HoverAim.Core.Filter;
using HoverAim.Core.Log;

if (args is ["--defaults"])
{
    Console.WriteLine(new FilterParams().ToJson());
    return 0;
}

var opts = new Dictionary<string, string>();
for (var i = 0; i + 1 < args.Length; i += 2) opts[args[i].TrimStart('-')] = args[i + 1];
if (!opts.ContainsKey("log") || !opts.ContainsKey("out"))
{
    Console.Error.WriteLine("usage: hoveraim-sim --log F.haim [--params P.json] [--from S] [--to S] [--hz 1000] --out O.bin");
    return 2;
}

LogHeader header;
IReadOnlyList<LogRecord> records;
using (var fs = File.OpenRead(opts["log"])) (header, records) = LogReader.Read(fs);
var p = opts.TryGetValue("params", out var pp) ? FilterParams.FromJson(File.ReadAllText(pp)) : new FilterParams();
var from = opts.TryGetValue("from", out var f) ? double.Parse(f, System.Globalization.CultureInfo.InvariantCulture) : double.NegativeInfinity;
var to = opts.TryGetValue("to", out var t) ? double.Parse(t, System.Globalization.CultureInfo.InvariantCulture) : double.PositiveInfinity;
var hz = opts.TryGetValue("hz", out var h) ? double.Parse(h, System.Globalization.CultureInfo.InvariantCulture) : p.OutputHz;

var window = records.Where(r => { var s = Simulator.UnixSeconds(r.UtcTicks); return s >= from && s <= to; }).ToList();
var outp = Simulator.Run(window, header, p, hz);
var upmmX = header.DigitizerMaxX / header.DigitizerWidthMm;
var upmmY = header.DigitizerMaxY / header.DigitizerHeightMm;
using (var w = new BinaryWriter(File.Create(opts["out"])))
{
    foreach (var (T, mm) in outp)
    {
        w.Write(T);
        w.Write(mm.X * upmmX);
        w.Write(mm.Y * upmmY);
    }
}
return 0;
