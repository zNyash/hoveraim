# HoverAim

An OpenTabletDriver smoothing filter for osu! stable, tuned for your own play.

## What's inside

HoverAim has two parts:

- **HoverAim Filter** smooths your pen. It's what you use to smooth your input.
- **HoverAim Logger** records your pen input while osu! is running.

There's also an optional tool, **hoveraim**, a command-line program. It checks that everything is set up fine, and
it helps you make filter settings custom for your needs: it grabs the Logger's recordings, syncs them up with your
replays, and simulates different filter settings until it finds the ones that fit your plays best. Then it suggests
3 presets: responsive, balanced and stable, and you pick whichever you want. As you keep playing, you can run the
tuning again and again until it's perfect for you.

## What it's not

It's not an aim assist. The filter only smooths your own pen movement. It doesn't read the game, it doesn't know
where the circles are, and it never moves the cursor toward anything, like some other plugins did (that's literally
a cheat). This isn't that.

All the analysis happens after you finish playing and run the tool, which is when the tuning actually happens. It
all comes from the raw tablet input the Logger recorded.

## Install

You'll need osu! stable, on Windows or Linux (64-bit). Update
[OpenTabletDriver](https://github.com/OpenTabletDriver/OpenTabletDriver/releases) to the latest version first, and
let it install .NET if it asks. Then paste this one line in a terminal:

Linux:

```sh
curl -fsSL https://github.com/zNyash/hoveraim/releases/latest/download/install.sh | sh
```

Windows (PowerShell):

```powershell
irm https://github.com/zNyash/hoveraim/releases/latest/download/install.ps1 | iex
```

The installer asks if you want the hoveraim tool too. Run the same line again to update, add the tool, or
uninstall.

## First setup

### Just the filter

Turn on **HoverAim Filter** in OTD's Filters tab, then Save and Apply. That's it. Check
[what each field does](docs/fields.md) if you want to tweak it.

### With the hoveraim tool

1. **Turn on the Logger.** Only the Logger for now: enable **HoverAim Logger** in OTD, then Save and Apply. Run
   `hoveraim doctor` to check everything is working. Keep `hoveraim record` running in the background while you
   play, so failed plays count too. This one's really important, so leave it running.
2. **Play.** However you want, as much as you want. About 5 plays is enough for a first impression, but the more you
   play, the better the presets get.
3. **Tune and apply.** Enable **HoverAim Filter** in OTD and Save. Then run `hoveraim tune`, and
   `hoveraim apply balanced` to put the balanced preset into OTD. Want another one? `hoveraim apply responsive` or
   `hoveraim apply stable`. Don't like it? `hoveraim apply --undo` steps back.

Keep the Logger on, so later tunes learn from your new plays.

On Windows, open a new terminal after installing so `hoveraim` works. And if you don't want to type commands, just run
`hoveraim` with nothing after it (or open **HoverAim** from the Start menu on Windows) for a menu with the same
commands.

## Docs

- [Installing](docs/install.md): the installer, portable OTD, manual install, uninstalling, tab completion
- [The hoveraim tool](docs/tool.md): every command, and what the Logger records
- [What each field does](docs/fields.md)
- [How it works](docs/how-it-works.md): the filter step by step, Prediction, the Logger and how to read a log yourself
- [FAQ](docs/faq.md)
- [Building from source](docs/building.md)

## Made with AI

Basically, this is vibecoded. I came up with the idea, decided how it should work and feel, and I know how it works,
but Claude wrote the code and the tests, and I didn't read the code line by line. The docs are a mix: this README,
the FAQ and How it works are mostly mine, the rest Claude wrote from how I explained things. What I do is test it on my own tablet and plays, and every change has to pass the tests before a release. So
it works for me, but if something looks off, open an issue and tell me.

## License

MIT, see `LICENSE`.
