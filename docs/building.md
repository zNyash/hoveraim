# Building from source

You need the .NET 8 SDK and [uv](https://docs.astral.sh/uv/). That's it.

```sh
dotnet build -c Release                                # the plugin, the simulator and the tests
dotnet test tests/HoverAim.Core.Tests                  # plugin and filter tests
cd analysis && uv run pytest -q                        # tool tests
uv run hoveraim doctor                                 # run the tool straight from the source
uv run python ../packaging/build.py                    # dist/hoveraim-<os>-x64
uv run python ../packaging/plugin_zip.py               # dist/HoverAim.zip (the plugin alone)
uv run python ../packaging/release_zip.py --os linux   # dist/HoverAim-<version>-linux.zip (or --os windows)
```

From the source, every command runs as `uv run hoveraim <command>` inside `analysis/`.

`HoverAim.zip` has `HoverAim.dll`, an `INSTALL.txt`, a `hoveraim-version.txt` (so the installer knows the version,
OTD's Plugin Manager empties the folder when it installs a zip) and a `metadata.json`. That last one is what OTD's
Plugin Manager shows about the plugin: who made it, the version, the links, the license. You edit it in
`packaging/metadata.json`, and the version gets filled in by itself when it builds.

## What's where

- `src/HoverAim.Core`: the log format and the filter math.
- `src/HoverAim.Plugin`: the plugin, `HoverAim.dll`. It has both HoverAim Filter and HoverAim Logger, and the Core
  code gets built right into it, so it's just one file.
- `src/HoverAim.Sim`: the simulator, which runs the filter over a log.
- `analysis/`: the Python tool, `hoveraim`.
- `packaging/`: the builds, zips and installers.
- `tests/HoverAim.Core.Tests`: tests for the C# side.

If you want to know what's inside a log file, see [log-format.md](log-format.md).

## The simulator

`hoveraim tune` doesn't guess how a setting would feel. It runs your logged pen movement through the real filter
code, with every setting it tries. That's the simulator, `HoverAim.Sim`. The released `hoveraim` program has it
built in, `packaging/build.py` publishes it and packs it inside.

From the source, `hoveraim` uses the one `dotnet build -c Release` puts in the repo, or the `HOVERAIM_SIM` variable
if there isn't one. `hoveraim tune --sim FILE` uses another one for just that run. And `hoveraim doctor` checks that
it starts.

You can also run it by hand:

```sh
HoverAim.Sim --defaults                     # shows the filter's default settings as JSON
HoverAim.Sim --log <file.haim> --params <p.json> --out <file.bin> [--from <utcSec>] [--to <utcSec>] [--hz 1000]
HoverAim.Sim --serve                        # one JSON request per line on stdin (this is what tune uses)
```

What it writes out is just records one after another (little-endian): a float64 time (UTC unix seconds), then
float32 x and y (tablet units).
