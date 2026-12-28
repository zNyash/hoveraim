<div align="center">

# HoverAim

**An OpenTabletDriver smoothing filter for osu! stable, tuned on your own plays.**

[![Latest release](https://img.shields.io/github/v/release/zNyash/hoveraim?style=flat-square&color=e8a0bf&label=release)](https://github.com/zNyash/hoveraim/releases/latest)
[![Downloads](https://img.shields.io/github/downloads/zNyash/hoveraim/total?style=flat-square&color=e8a0bf)](https://github.com/zNyash/hoveraim/releases)
[![Windows | Linux](https://img.shields.io/badge/platform-Windows%20%7C%20Linux-e8a0bf?style=flat-square)](#install)
[![OpenTabletDriver 0.6](https://img.shields.io/badge/OpenTabletDriver-0.6-e8a0bf?style=flat-square)](https://github.com/OpenTabletDriver/OpenTabletDriver)
[![License: MIT](https://img.shields.io/github/license/zNyash/hoveraim?style=flat-square&color=e8a0bf)](LICENSE)

[![Download for Windows](https://img.shields.io/badge/Download_for-Windows-2b2b2b?style=for-the-badge)](#windows)
[![Download for Linux](https://img.shields.io/badge/Download_for-Linux-2b2b2b?style=for-the-badge)](#linux)

<img src="docs/img/report/summary.png" alt="The HoverAim report: your plays, your typical miss, your hand shake, and three presets tuned on them" width="860">

</div>

## What is it?

Basically, it's two OTD plugins and a tool:

- **HoverAim Filter** smooths your pen. That's the part you play with.
- **HoverAim Logger** records your raw pen while osu! is running. You can keep playing on your own filters while it
  records, no problem.
- **hoveraim** (optional) is a command-line tool. It grabs what the Logger recorded, syncs it with your plays,
  simulates a bunch of filter settings and gives you 3 presets: responsive, balanced and stable. Pick whichever you
  want, and run it again as you play more, so it keeps learning from you.

## The reports

Every tune also writes a report, so you can see how you actually aim. Like, do you overshoot jumps or fall short? Where
in the circle do you hit? Where does your hand go on the tablet? Is your area in a good spot?

<table>
  <tr>
    <td width="50%"><img src="docs/img/report/aim.png" alt="Overshoot or fall short: each dot is one jump, the line is your typical miss"></td>
    <td width="50%"><img src="docs/img/report/circle.png" alt="Where in the circle you hit, along your jump and on screen"></td>
  </tr>
  <tr>
    <td align="center"><sub>Do you overshoot or fall short, by jump length</sub></td>
    <td align="center"><sub>Where in the circle you hit</sub></td>
  </tr>
  <tr>
    <td colspan="2"><img src="docs/img/report/tablet.png" alt="Where your hand goes on the tablet, next to where your cursor went on the playfield"></td>
  </tr>
  <tr>
    <td colspan="2" align="center"><sub>Where your hand goes on the tablet, and a suggested area</sub></td>
  </tr>
</table>

There's more in there too: streams, pen height and the details of every play. `hoveraim report` opens it anytime.

## What it's not

It's not an aim assist. The filter only smooths your own pen movement. It doesn't read the game, it doesn't know
where the circles are, and it never moves the cursor toward anything, like some other plugins did (that's literally a
cheat). This isn't that.

All the analysis happens after you play, when you run the tool, and it all comes from the raw pen the Logger recorded.

## Install

You'll need osu! stable on Windows or Linux (64-bit). Update
[OpenTabletDriver](https://github.com/OpenTabletDriver/OpenTabletDriver/releases) to the latest version first, and let
it install .NET if it asks. Then paste one line in a terminal:

#### Windows

```powershell
irm https://github.com/zNyash/hoveraim/releases/latest/download/install.ps1 | iex
```

#### Linux

```sh
curl -fsSL https://github.com/zNyash/hoveraim/releases/latest/download/install.sh | sh
```

The installer asks if you want the hoveraim tool too. Run the same line again to update, add the tool, or uninstall.
Rather do it by hand? The zips are on the [releases page](https://github.com/zNyash/hoveraim/releases/latest), and
[Installing](docs/install.md) says where they go.

## First setup

**Just the filter:** turn on **HoverAim Filter** in OTD's Filters tab, then Save and Apply. That's it. Check
[what each field does](docs/fields.md) if you want to tweak it.

**With the tool:**

1. **Turn on the Logger.** Enable **HoverAim Logger** in OTD, Save and Apply, and run `hoveraim doctor` to check
   everything works. Keep `hoveraim record` running while you play, so failed plays count too. This one's really
   important, so leave it running.
2. **Play.** However you want. About 5 plays is enough for a first impression, but the more you play, the better the
   presets get.
3. **Tune and apply.** Enable **HoverAim Filter** in OTD and Save. Then run `hoveraim tune`, and
   `hoveraim apply balanced`. Want another one? `hoveraim apply responsive` or `hoveraim apply stable`. Don't like it?
   `hoveraim apply --undo` steps back.

Keep the Logger on, so later tunes learn from your new plays. Don't want to type commands? Just run `hoveraim` with
nothing after it (or open **HoverAim** from the Start menu on Windows) for a menu. On Windows, open a new terminal
after installing so `hoveraim` works.

## Docs

- [Installing](docs/install.md): the installer, portable OTD, manual install, uninstalling, tab completion
- [The hoveraim tool](docs/tool.md): every command, and what the Logger records
- [What each field does](docs/fields.md)
- [How it works](docs/how-it-works.md): the filter step by step, Prediction, the Logger and how to read a log yourself
- [FAQ](docs/faq.md)
- [Building from source](docs/building.md)

## About me

Yo, what's up? I'm Nyash. I play osu! on a Wacom CTL-472, on Linux.

I made this because I was tired of filters that were close to what I wanted, but not quite. Radial Follow Smoothing
has that zone, and when I speed up it makes my cursor feel way too heavy. Yeah, I know you can turn it off, but it
still doesn't feel right. Slimy Scylla's Position Smoothing (Exponential Moving Average) was the closest one, but
still not there. So I thought, okay, why not make my own?

I also had this idea: record my raw pen and use all that data to tune the filter for me. Kind of like the
[legal cheats calculator](https://www.geogebra.org/calculator/q6fqamcc), which works out filter values from your area,
but this one builds them from your actual plays, so it's way more tuned to you.

I just like making cool stuff like this. I usually make it for myself, but if it helps you too, cool.

Basically, this is vibecoded. I came up with the idea, decided how it should work and feel, and I know how it works,
but Claude wrote the code and the tests, and I didn't read the code line by line. The docs are a mix: this README, the
FAQ and How it works are mostly mine, the rest Claude wrote from how I explained things. What I do is test it on my own
tablet and plays, and every change has to pass the tests before a release. So it works for me, but if something looks
off, [open an issue](https://github.com/zNyash/hoveraim/issues) and tell me.

## License

MIT, see [LICENSE](LICENSE).
