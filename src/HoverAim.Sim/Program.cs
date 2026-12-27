// hoveraim-sim --log <file.haim> --params <p.json> [--from <utcSec>] [--to <utcSec>] --out <file.bin> [--hz 1000]
// hoveraim-sim --serve
//   Reads one JSON request per line on stdin: {"log": F, "params": {...}, "from": S, "to": S, "out": O[, "hz": H]}
//   and answers each with a line "ok <samples>" or "error <message>". Logs are read once and kept, so a fit
//   can run hundreds of parameter sets without starting a process or reading a log each time. Ends on EOF.
// Output: little-endian records of float64 t (UTC unix s), float32 x, float32 y (tablet units).
using HoverAim.Core.Filter;
using HoverAim.Core.Sim;
using HoverAim.Core.Log;

if (args is ["--defaults"])
{
    Console.WriteLine(new FilterParams().ToJson());
    return 0;
}

var cache = new TrackCache();

if (args is ["--serve"])
{
    string? line;
    while ((line = Console.In.ReadLine()) != null)
    {
        if (line.Trim().Length == 0) continue;
        try
        {
            Console.Out.WriteLine($"ok {SimHandler.Handle(SimRequest.FromJsonLine(line), cache)}");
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

SimHandler.Handle(SimRequest.FromArgs(opts), cache);
return 0;
