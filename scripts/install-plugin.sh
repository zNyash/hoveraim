#!/usr/bin/env bash
# Build the HoverAim OTD plugin (HoverAim.dll) and install it for the current user, then restart the daemon.
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
dest="$HOME/.config/OpenTabletDriver/Plugins/HoverAim"
out="$(mktemp -d)"
trap 'rm -rf "$out"' EXIT

dotnet publish "$root/src/HoverAim.Plugin" -c Release -o "$out" --nologo -v quiet
mkdir -p "$dest"
rm -f "$dest/HoverAim.Plugin.dll" "$dest/HoverAim.Core.dll"  # 0.1.9 and older: two files
cp "$out/HoverAim.dll" "$dest/"
echo "Installed to $dest"
systemctl --user restart opentabletdriver.service
echo "OpenTabletDriver daemon restarted. Add 'HoverAim Logger' as the first filter in OTD."
