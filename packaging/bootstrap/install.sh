#!/bin/sh
# HoverAim one-line installer for Linux. Installs or upgrades HoverAim:
#   curl -fsSL https://github.com/zNyash/hoveraim/releases/latest/download/install.sh | sh
#   ... | sh -s -- --version 0.1.7          a given release instead of this script's own
#   ... | sh -s -- --plugins "/path/to/Plugins"   portable OpenTabletDriver: its Plugins folder
# Downloads the release's Linux zip, checks it against the release's SHA256SUMS.txt, unzips it to a temp folder and
# runs the zip's own install.sh. Everything sits in hoveraim_main, called on the last line, so a download cut off
# part-way runs nothing.

hoveraim_main() {
  set -eu

  version='@VERSION@'
  plugins=""
  while [ "$#" -gt 0 ]; do
    case $1 in
      --version)
        [ "$#" -ge 2 ] || { echo "--version needs a version, e.g. --version 0.1.7" >&2; exit 2; }
        version=${2#v}; shift 2 ;;
      --version=*) version=${1#--version=}; version=${version#v}; shift ;;
      --plugins)
        [ "$#" -ge 2 ] || { echo "--plugins needs a folder" >&2; exit 2; }
        plugins=$2; shift 2 ;;
      --plugins=*) plugins=${1#--plugins=}; shift ;;
      -h|--help)
        echo "Usage: sh install.sh [--version X.Y.Z] [--plugins PATH]"; exit 0 ;;
      *) echo "Unknown option: $1 (use --version X.Y.Z or --plugins PATH)" >&2; exit 2 ;;
    esac
  done
  case $version in
    ''|*[!0-9A-Za-z.-]*)
      echo "No usable version ($version). Run it with --version X.Y.Z." >&2; exit 2 ;;
  esac

  os=$(uname -s 2>/dev/null || echo unknown)
  arch=$(uname -m 2>/dev/null || echo unknown)
  if [ "$os" != Linux ] || [ "$arch" != x86_64 ]; then
    echo "HoverAim's installer supports Linux on x86_64 only (this is $os $arch). Nothing was changed." >&2
    exit 1
  fi
  if ! command -v curl >/dev/null 2>&1; then
    echo "curl is needed to download HoverAim. Install curl, then run this again." >&2
    exit 1
  fi

  base=${HOVERAIM_BASE_URL:-https://github.com/zNyash/hoveraim/releases/download}
  base=${base%/}
  zip="HoverAim-$version-linux.zip"

  tmp=$(mktemp -d "${TMPDIR:-/tmp}/hoveraim-install.XXXXXX")
  trap 'rm -rf -- "$tmp"' EXIT
  trap 'exit 130' INT
  trap 'exit 143' TERM

  echo "Downloading HoverAim $version ..."
  if ! curl -fsSL -o "$tmp/$zip" "$base/v$version/$zip" || ! curl -fsSL -o "$tmp/SHA256SUMS.txt" "$base/v$version/SHA256SUMS.txt"; then
    echo "Could not download HoverAim $version from $base/v$version/. Check the version and your connection." >&2
    exit 1
  fi

  line=$(awk -v f="$zip" '$2 == f || $2 == "*" f' "$tmp/SHA256SUMS.txt")
  if [ -z "$line" ]; then
    echo "SHA256SUMS.txt has no line for $zip, so the download can't be checked. Nothing was installed." >&2
    exit 1
  fi
  if ! (cd "$tmp" && printf '%s\n' "$line" | sha256sum -c --status -); then
    echo "$zip does not match its published checksum. Nothing was installed." >&2
    exit 1
  fi

  mkdir "$tmp/zip"
  if command -v unzip >/dev/null 2>&1; then
    unzip -q "$tmp/$zip" -d "$tmp/zip"
  elif command -v python3 >/dev/null 2>&1; then
    python3 -m zipfile -e "$tmp/$zip" "$tmp/zip"
  else
    echo "Install unzip (or python3) to unpack HoverAim, then run this again. Nothing was installed." >&2
    exit 1
  fi

  # the version installed now, if any; an old build or a broken one just counts as "none"
  old=""
  prog=""
  if [ -x "$HOME/.local/bin/hoveraim" ]; then prog="$HOME/.local/bin/hoveraim"
  elif command -v hoveraim >/dev/null 2>&1; then prog=$(command -v hoveraim)
  fi
  if [ -n "$prog" ]; then
    old=$("$prog" --version </dev/null 2>/dev/null | awk 'NF { w = $NF } END { print w }') || old=""
    case $old in
      [0-9]*.[0-9]*) ;;
      *) old="" ;;
    esac
  fi

  echo
  if [ -n "$plugins" ]; then
    sh "$tmp/zip/install.sh" "$plugins" </dev/null
  else
    sh "$tmp/zip/install.sh" </dev/null
  fi

  echo
  if [ -z "$old" ]; then
    echo "HoverAim $version installed."
  elif [ "$old" = "$version" ]; then
    echo "HoverAim $version reinstalled."
  else
    echo "HoverAim $old → $version"
  fi

  data=${XDG_DATA_HOME:-}
  case $data in
    /*) ;;
    *) data="$HOME/.local/share" ;;
  esac
  if [ "$data" = "$HOME/.local/share" ]; then un="sh ~/.local/share/hoveraim/uninstall.sh"
  else un="sh \"$data/hoveraim/uninstall.sh\""
  fi
  [ -z "$plugins" ] || un="$un \"$plugins\""
  echo "Update later: run the same line again."
  echo "Uninstall:    $un"
}

hoveraim_main "$@"
