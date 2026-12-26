# Building from source

You need the .NET 8 SDK and [uv](https://docs.astral.sh/uv/).

```sh
dotnet build -c Release                                # plugin, simulator, tests
dotnet test tests/HoverAim.Core.Tests                  # plugin and filter tests
cd analysis && uv run pytest -q                        # tool tests
uv run hoveraim doctor                                 # run the tool from source
uv run python ../packaging/build.py                    # dist/hoveraim-<os>-x64
uv run python ../packaging/plugin_zip.py               # dist/HoverAim.zip (HoverAim.dll + INSTALL.txt)
uv run python ../packaging/release_zip.py --os linux   # dist/HoverAim-<version>-linux.zip (or --os windows)
```

From source, any command runs as `uv run hoveraim <command>` inside `analysis/`.

## Layout

- `src/HoverAim.Core`: the log format and the filter maths.
- `src/HoverAim.Plugin`: the two OTD plugins, HoverAim Filter and HoverAim Logger.
- `src/HoverAim.Sim`: the simulator, which runs the filter over a log.
- `analysis/`: the Python tool, `hoveraim`.
- `packaging/`: builds, zips and install scripts.
- `tests/HoverAim.Core.Tests`: tests for the C# side.

The log format is described in [log-format.md](log-format.md).

## The simulator

`hoveraim tune` doesn't guess how a setting would feel: it runs your logged pen movement through the real filter
code with each setting it tries. That's the simulator, `HoverAim.Sim`. The released `hoveraim` program carries it
inside; `packaging/build.py` publishes it and bundles it in.

From source, `hoveraim` uses the one `dotnet build -c Release` puts in the repo, and the `HOVERAIM_SIM` variable
when there is none. `hoveraim tune --sim FILE` uses another one for that run. `hoveraim doctor` checks that it
starts.

You can also run it by hand:

```sh
HoverAim.Sim --defaults                     # print the filter's default settings as JSON
HoverAim.Sim --log <file.haim> --params <p.json> --out <file.bin> [--from <utcSec>] [--to <utcSec>] [--hz 1000]
HoverAim.Sim --serve                        # one JSON request per line on stdin (what tune uses)
```

The output is little-endian records of float64 time (UTC unix seconds) and float32 x and y (tablet units).
