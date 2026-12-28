# FAQ

### Something doesn't work

Run `hoveraim doctor` first. It checks everything, and every ✗ line tells you what to do about it. More in
[hoveraim doctor](tool.md#doctor).

### Does the Logger read osu!'s memory?

No. Every 2 seconds it just checks if a program called `osu!` is running, by its name, the same way Task Manager
lists it. It never opens osu! or reads its memory. tosu, the thing `hoveraim record` uses, is a separate program you
choose to run. More in [the Logger](tool.md#the-logger).

### Is it allowed?

Well, it only smooths your own input, like any other OTD smoothing filter. It doesn't read anything from the game,
and it never moves the cursor toward any circles or sliders or whatever the case. With that said, you're going to
need to check for yourself, because I haven't asked osu! support yet. But I'm pretty sure it's okay to use, because
it's just filtering like any other OTD smoothing filter, as I said before. Once I check with support, I'll update
this.

### Is it vibecoded?

Yeah. I designed it and I know how it works, but Claude wrote the code, and I didn't read it line by line. The
README, this FAQ and How it works are mostly mine, the other docs Claude wrote from how I explained things. I test it on my own tablet and plays, and the tests have to pass before a release. More
in the README's [Made with AI](../README.md#made-with-ai) part.

### Does it work with osu!lazer?

Not yet, only osu! stable for now. Lazer support is coming.

### It says "No synced plays yet"

hoveraim lists what it found and tells you the most likely reason on the `Why:` line. Usually it's one of these:

- **No pen logs:** turn on HoverAim Logger in OTD, Save and Apply, and keep OTD running while you play.
- **None of your plays happened while a log was being written:** OTD or the Logger was off, or your PC clock is
  wrong.
- **The cursor paths didn't line up:** hoveraim reads osu!'s resolution from `osu!.<your name>.cfg` in your osu!
  folder (`hoveraim doctor` shows it). Make sure that's the resolution you actually played at, and that you didn't
  change your tablet area in OTD between playing and running hoveraim.
- **tosu's start time looks more than 0.4 s off:** this one is for plays `hoveraim record` saved. Without a replay,
  hoveraim lines your pen up with the circles by looking up to 0.4 s around the start tosu gave. If the best spot is
  right at the edge, the real one is probably further out, so it skips the play instead of using a wrong timing.
  Nothing to fix on your side: a few of these are normal. If most of your plays say it, tell me.

### It can't find osu!

Run `hoveraim set-osu` and pick the folder with `osu!.db` in it. Or give it for one run with `--osu "<folder>"`.
hoveraim looks on its own in `%LOCALAPPDATA%\osu!` and the registry on Windows, and in the usual Wine, Lutris and
Bottles folders on Linux.

### Can I record without a terminal open? (Linux)

Yeah, you can just run `hoveraim record` as a systemd user service. Save this as
`~/.config/systemd/user/hoveraim-record.service`:

```
[Service]
ExecStart=%h/.local/bin/hoveraim record
Restart=on-failure

[Install]
WantedBy=default.target
```

Then run `systemctl --user enable --now hoveraim-record` and it'll keep running in the background.

You can do this without any fear, because it only saves something while you're playing osu!. When osu! is closed it
just waits there, so you don't need to worry about it.

### Where does it look for tosu?

In this order: `--tosu PATH`, then the `HOVERAIM_TOSU` variable, then `tosu` on your PATH, then `/opt/tosu/tosu`
(Linux) or `%LOCALAPPDATA%\tosu\tosu.exe` (Windows). If tosu is already running, like osu-winello's, that works too.
And `--no-tosu` just records and never starts tosu.

### I use portable OTD

Give the installer your Plugins folder: see [portable OpenTabletDriver](install.md#portable-opentabletdriver). It
remembers it, so next time you just run the same line.

### How do I uninstall?

Just run the install line again (or `sh ~/.local/share/hoveraim/hoveraim-setup.sh` on Linux,
`& "$env:LOCALAPPDATA\HoverAim\hoveraim-setup.bat"` in PowerShell on Windows) and pick `3  Uninstall…`. Then you
choose: just the hoveraim tool, just the plugin, or both. It asks before deleting your logs, tunes and settings, so
nothing goes away by accident. More on that in [uninstalling](install.md#uninstalling).

### How do I turn off update checks?

Put `"auto_update": false` in `settings.json` in your HoverAim folder (`%LOCALAPPDATA%\HoverAim` on Windows,
`~/.local/share/hoveraim` on Linux), or set `HOVERAIM_NO_UPDATE_CHECK=1`. The tool won't ask about new versions
anymore, and you can just run the install line again whenever you want to update. More in
[updates](tool.md#updates).

### Windows says "Windows protected your PC"

That's SmartScreen, because the program isn't signed. Click "More info", then "Run anyway".

### Tuning slows my PC down

Well, that's because `tune`, `report` and `progress` use a few worker processes, so they use some of your CPU threads
at a low priority. By default it's half of them (`--threads half`). If you play while it runs, use `--threads quarter`
instead, to leave more room so you can actually play decently without it getting in the way of your game. `full` is
the fastest, and you can also give an exact number.

But yeah, that's why it can lag your PC. So it's better to run it when you finish your session, and just leave it
running in the background.

### Will the logs fill up my disk?

Nope. The Logger keeps 100 logs at most, around 300 MB, and deletes the oldest ones on its own. Logs with no play in
them get deleted too. If you want more or less, change `max_logs` in HoverAim's `settings.json`.

### I applied a preset and want my old settings back

Run `hoveraim apply --undo`. It puts back OTD's settings from before the last apply, and you can run it again to go
back further. The backups are in OTD's folder, named `settings.hoveraim-backup-<date>_<time>.json`. More in
[hoveraim apply](tool.md#apply).

### Where do the files go?

|                                       | Windows                            | Linux                                                     |
| ------------------------------------- | ---------------------------------- | --------------------------------------------------------- |
| Logs, tunes, reports, `settings.json` | `%LOCALAPPDATA%\HoverAim\`         | `~/.local/share/hoveraim/` (or `$XDG_DATA_HOME/hoveraim`) |
| OTD settings, plugins and backups     | `%LOCALAPPDATA%\OpenTabletDriver\` | `~/.config/OpenTabletDriver/`                             |

### The filters don't show up in OTD

First, check that `HoverAim.dll` is in OTD's `Plugins/HoverAim` folder. Then fully restart OTD. If it still doesn't
show up, check that you have the .NET 8 runtime installed. That's why I told you before to update OpenTabletDriver,
so it actually asks you to install .NET along with it. If it still doesn't show up after that, run the install line
again.

### The tool says "HoverAim needs the .NET 8 runtime"

That's because the tool runs the actual filter code to test settings on your plays, and that code needs .NET 8, same
as OpenTabletDriver. So update OpenTabletDriver first, it asks you to install .NET along with it. If the message is
still there after that, install the .NET 8 runtime from Microsoft.
