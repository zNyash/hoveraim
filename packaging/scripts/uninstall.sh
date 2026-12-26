#!/bin/sh
# HoverAim uninstaller for Linux.
#   sh uninstall.sh                     remove from OpenTabletDriver's usual Plugins folder
#   sh uninstall.sh "/path/to/Plugins"  portable OTD: give its Plugins folder
# Removes the plugin and ~/.local/bin/hoveraim, then asks before deleting your logs and data.
set -eu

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

if [ -d "$dest" ]; then
  rm -rf -- "$dest"
  echo "Plugin removed:  $dest"
else
  echo "No plugin at $dest"
fi

if [ -e "$HOME/.local/bin/hoveraim" ]; then
  rm -f -- "$HOME/.local/bin/hoveraim"
  echo "Program removed: $HOME/.local/bin/hoveraim"
fi

data=${XDG_DATA_HOME:-}
case $data in
  /*) ;;
  *) data="$HOME/.local/share" ;;
esac
for f in "$cfg/fish/completions/hoveraim.fish" "$data/bash-completion/completions/hoveraim"; do
  if [ -e "$f" ]; then
    rm -f -- "$f"
    echo "Tab completion removed: $f"
  fi
done
data="$data/hoveraim"

if [ -d "$data" ]; then
  size=$(du -sh -- "$data" 2>/dev/null | cut -f1) || size=""
  echo
  echo "Your HoverAim logs and data are in $data${size:+ ($size)}."
  printf 'Delete your HoverAim logs and data too? [y/N] '
  answer=""
  read -r answer || answer=""
  case $answer in
    y|Y|yes|YES|Yes)
      rm -rf -- "$data"
      echo "Deleted $data"
      ;;
    *)
      echo "Kept $data"
      ;;
  esac
fi

echo
if command -v systemctl >/dev/null 2>&1 && systemctl --user is-active --quiet opentabletdriver.service 2>/dev/null; then
  systemctl --user restart opentabletdriver.service && echo "Restarted OpenTabletDriver (systemd user service)." \
    || echo "Restart OpenTabletDriver to finish."
else
  echo "Restart OpenTabletDriver to finish."
fi
