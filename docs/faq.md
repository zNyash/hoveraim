# FAQ

### Something doesn't work

Run `hoveraim doctor`. Each ✗ line says what to do. See [hoveraim doctor](tool.md#doctor).

### Does the Logger read osu!'s memory?

No. Every 2 seconds it checks whether a process named `osu!` is running, by name only, the way Task Manager lists
it. It never opens osu!'s process or reads its memory. tosu, which `hoveraim record` uses, is a separate program you
choose to run. More in [the Logger](tool.md#the-logger).

### Is it allowed?

It only smooths your own input, like other OTD smoothing filters, and reads nothing from the game. It never moves
the cursor toward circles. Check your own community's rules.

### Does it work with osu!lazer?

No, only osu! stable.

### "No synced plays yet"

hoveraim lists what it found and gives the most likely reason on the `Why:` line.

- _No pen logs:_ turn on HoverAim Logger in OTD, Save and Apply, and keep OTD running while you play.
- _None of the plays happened while a pen log was being written:_ OTD or the Logger was off, or the PC clock is
  wrong.
- _The cursor paths didn't line up:_ hoveraim reads osu!'s resolution from `osu!.<your name>.cfg` in your osu!
  folder (`hoveraim doctor` shows it). Check that it's the resolution you played at, and that you didn't change the
  tablet area in OTD between playing and running hoveraim.

### osu! not found

Run `hoveraim set-osu` and pick the folder with `osu!.db` in it, or pass it for one run with `--osu "<folder>"`.
hoveraim looks on its own in `%LOCALAPPDATA%\osu!` and the registry on Windows, and in common Wine, Lutris and
Bottles folders on Linux.

### Recording without a terminal open (Linux)

Run `hoveraim record` as a systemd user service. Save this as `~/.config/systemd/user/hoveraim-record.service`,
then run `systemctl --user enable --now hoveraim-record`:

```
[Service]
ExecStart=%h/.local/bin/hoveraim record
Restart=on-failure

[Install]
WantedBy=default.target
```

### Where is tosu looked for?

`--tosu PATH` first, then the `HOVERAIM_TOSU` variable, then `tosu` on PATH, then `/opt/tosu/tosu` (Linux) or
`%LOCALAPPDATA%\tosu\tosu.exe` (Windows). A tosu that's already running, such as osu-winello's, works too.
`--no-tosu` only records and never starts tosu.

### Portable OTD

Give the installer its Plugins folder once: see [portable OpenTabletDriver](install.md#portable-opentabletdriver).
With the zip, run `install.bat -Plugins "D:\OTD\userdata\Plugins"` or `sh install.sh --plugins "/path/to/Plugins"`.
Later runs, updates and uninstalling remember the folder.

### How do I uninstall?

Run the install line again (or `sh ~/.local/share/hoveraim/hoveraim-setup.sh` on Linux,
`& "$env:LOCALAPPDATA\HoverAim\hoveraim-setup.bat"` in PowerShell on Windows) and choose `3  Uninstall…`: the
hoveraim tool only, the plugin only, or both. It asks before deleting your logs, tunes and settings. See
[uninstalling](install.md#uninstalling).

### Windows says "Windows protected your PC"

That's SmartScreen, because the program isn't signed. Click "More info", then "Run anyway".

### Tuning slows my PC down

`tune`, `report` and `progress` use several worker processes at low priority. The default is `--threads half`.
`--threads quarter` leaves more room if you play while it runs, `full` is fastest, and a number picks an exact
count.

### I applied a preset and want my old settings back

`hoveraim apply --undo` puts back OTD's settings from before the last apply. Run it again to step back further. The
backups are in OTD's folder, named `settings.hoveraim-backup-<date>_<time>.json`. See
[hoveraim apply](tool.md#apply).

### Where do files go?

|                                       | Windows                            | Linux                                                     |
| ------------------------------------- | ---------------------------------- | --------------------------------------------------------- |
| Logs, tunes, reports, `settings.json` | `%LOCALAPPDATA%\HoverAim\`         | `~/.local/share/hoveraim/` (or `$XDG_DATA_HOME/hoveraim`) |
| OTD settings, plugins and backups     | `%LOCALAPPDATA%\OpenTabletDriver\` | `~/.config/OpenTabletDriver/`                             |

### The filters don't show up in OTD

Check that `HoverAim.dll` is in `Plugins/HoverAim`, then restart OTD completely. `hoveraim doctor` checks it too.
Files from an older version next to it, or a second HoverAim folder under `Plugins`, make OTD load the filter
twice: run the installer again, which cleans them up.

### "HoverAim needs the .NET 8 runtime"

Update OpenTabletDriver to the latest 0.6.x release first: its installer asks for the .NET runtime it needs, which
is the one HoverAim uses too. If the message stays, install the .NET 8 runtime from Microsoft.
