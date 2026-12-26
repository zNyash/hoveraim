#!/bin/sh
# HoverAim installer for Linux.
#   sh install.sh                     install into OpenTabletDriver's usual Plugins folder
#   sh install.sh "/path/to/Plugins"  portable OTD: give its Plugins folder
# Puts the plugin in <Plugins>/HoverAim and the hoveraim program in ~/.local/bin, and keeps a copy of uninstall.sh in
# ~/.local/share/hoveraim. Safe to run again (upgrades).
set -eu

here=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)

cfg=${XDG_CONFIG_HOME:-}
case $cfg in
  /*) ;;
  *) cfg="$HOME/.config" ;;
esac
plugins="$cfg/OpenTabletDriver/Plugins"
if [ "$#" -ge 1 ] && [ -n "$1" ]; then plugins=$1; fi
case $(basename -- "$plugins") in
  HoverAim) dest=$plugins ;;
  *) dest="$plugins/HoverAim" ;;
esac

prog="$here/hoveraim"
[ -f "$prog" ] || prog="$here/hoveraim-linux-x64"
for f in "$here/HoverAim.Plugin.dll" "$here/HoverAim.Core.dll" "$prog"; do
  if [ ! -f "$f" ]; then
    echo "$(basename -- "$f") is missing next to install.sh. Unzip the whole HoverAim zip, then run install.sh again." >&2
    exit 1
  fi
done

mkdir -p -- "$dest"
cp -f -- "$here/HoverAim.Plugin.dll" "$here/HoverAim.Core.dll" "$dest/"
echo "Plugin installed:  $dest"

bin="$HOME/.local/bin"
mkdir -p -- "$bin"
# copy next to it, then rename: replacing a hoveraim that is running would fail with "Text file busy"
cp -f -- "$prog" "$bin/.hoveraim.new"
chmod 755 "$bin/.hoveraim.new"
mv -f -- "$bin/.hoveraim.new" "$bin/hoveraim"
echo "Program installed: $bin/hoveraim"

# keep the uninstall script, so HoverAim can be removed without the unzipped folder
data=${XDG_DATA_HOME:-}
case $data in
  /*) ;;
  *) data="$HOME/.local/share" ;;
esac
data="$data/hoveraim"
if [ -f "$here/uninstall.sh" ]; then
  mkdir -p -- "$data"
  cp -f -- "$here/uninstall.sh" "$data/uninstall.sh"
  chmod 644 "$data/uninstall.sh"
fi

# tab completion: fish and bash load these on their own; zsh gets a line to add
completion() {  # completion SHELL FILE
  mkdir -p -- "$(dirname -- "$2")" 2>/dev/null || true
  if "$bin/hoveraim" completion "$1" > "$2.new" 2>/dev/null && [ -s "$2.new" ]; then
    mv -f -- "$2.new" "$2"
    echo "Tab completion:    $2"
  else
    rm -f -- "$2.new"
    echo "Note: couldn't set up $1 tab completion (run: hoveraim completion $1)."
  fi
}
completion fish "$cfg/fish/completions/hoveraim.fish"
completion bash "${data%/hoveraim}/bash-completion/completions/hoveraim"
echo 'For zsh, add to ~/.zshrc:  eval "$(hoveraim completion zsh)"'

case ":${PATH:-}:" in
  *":$bin:"*|*":$bin/:"*) ;;
  *)
    echo
    echo "Note: $bin is not on your PATH, so typing hoveraim won't find it yet."
    echo "  Add this line to ~/.profile (or your shell's config), then log out and back in:"
    echo "    export PATH=\"\$HOME/.local/bin:\$PATH\""
    echo "  Until then, run it as: $bin/hoveraim"
    ;;
esac

echo
if command -v systemctl >/dev/null 2>&1 && systemctl --user is-active --quiet opentabletdriver.service 2>/dev/null; then
  if systemctl --user restart opentabletdriver.service; then
    echo "Restarted OpenTabletDriver (systemd user service) so it loads the plugin."
  else
    echo "Restart OpenTabletDriver so it loads the plugin (restarting its service failed)."
  fi
else
  echo "Restart OpenTabletDriver so it loads the plugin."
fi

cat <<'NEXT'

Next:
  1. In OpenTabletDriver, Filters: add HoverAim Logger, enable it, then Save and Apply.
     (HoverAim Filter can stay off until your first tune.)
  2. Run:  hoveraim doctor
  3. After some plays:  hoveraim tune   then put a preset into OTD with:  hoveraim apply balanced
NEXT
