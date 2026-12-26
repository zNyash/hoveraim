# HoverAim

An OpenTabletDriver smoothing filter for osu! stable, tuned from your own play.

The plugin has two parts: **HoverAim Filter**, which smooths your pen, and **HoverAim Logger**, which records your
pen while osu! runs. The optional `hoveraim` tool lines those recordings up with your replays, tests the filter on
your own movement, and suggests three presets: responsive, balanced and stable. As you keep playing, it tunes them
again and shows how your aim changes.

## What it is not

It's not an aim assist. The filter only smooths your own pen movement. It never reads the game, doesn't know where
circles are, and never moves the cursor toward anything. All the analysis happens after you play, from the raw
tablet input the Logger recorded.

## Install

You need osu! stable (not lazer) on Windows or Linux x64. Update
[OpenTabletDriver](https://github.com/OpenTabletDriver/OpenTabletDriver/releases) to the latest 0.6.x first,
and let it install .NET if it asks. Then paste one line in a terminal.

Linux:

```sh
curl -fsSL https://github.com/zNyash/hoveraim/releases/latest/download/install.sh | sh
```

Windows (in PowerShell):

```powershell
irm https://github.com/zNyash/hoveraim/releases/latest/download/install.ps1 | iex
```

This installs the plugin and the `hoveraim` tool. Run the same line again to update. Manual install, portable OTD,
a given version and uninstalling are in [docs/install.md](docs/install.md).

## First setup

1. **Install**, then turn on the Logger: in OTD's Filters tab, add **HoverAim Logger**, enable it, then Save and
   Apply. Run `hoveraim doctor` to check everything, and keep `hoveraim record` running while you play so failed
   plays count too.
2. **Play** as you normally would. More plays give better presets.
3. **Tune and apply.** Add **HoverAim Filter** in OTD, enable it and Save. Then run `hoveraim tune`, and
   `hoveraim apply balanced` to put that preset into OTD (after a backup; `hoveraim apply --undo` steps back). Keep
   the Logger on, so later tunes learn from your new plays.

On Windows you can also open **HoverAim** from the Start menu for a numbered menu with the same commands.

## Docs

- [Installing](docs/install.md): one-line and manual install, portable OTD, versions, updating, uninstalling,
  [tab completion](docs/install.md#tab-completion)
- [The hoveraim tool](docs/tool.md): every command, the everyday flow, and what the Logger records
- [What each field does](docs/fields.md): the filter's settings in OTD
- [FAQ](docs/faq.md): problems, where files go, whether it's allowed
- [Building from source](docs/building.md) and the [log format](docs/log-format.md)

## License

MIT, see `LICENSE`.
