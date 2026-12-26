#!/bin/sh
# HoverAim installer for Linux: installs, updates, adds the hoveraim tool and uninstalls. Run it again any time.
#   curl -fsSL https://github.com/zNyash/hoveraim/releases/latest/download/install.sh | sh
#   ... | sh -s -- --tool            options go after "sh -s --" (see --help)
# The same script is the manual zip's installer (it installs the files next to it, offline) and the copy kept in
# HoverAim's data folder as hoveraim-setup.sh (it asks GitHub for the newest release; offline it can only uninstall).
# Questions are read from the terminal (/dev/tty), never from stdin, which is the script itself under curl | sh.
# With no terminal nothing is asked: the plugin is installed or updated, an installed tool is kept and updated, and
# nothing is ever removed.
# Everything sits in functions and hoveraim_main is called on the last line, so a download cut off part-way runs
# nothing. Keep it POSIX sh.

usage() {
  cat <<'USAGE'
Usage: sh hoveraim-setup.sh [options]     (one-line installer: curl ... | sh -s -- [options])
  --tool                 install the hoveraim tool too, without asking
  --no-tool              don't install the hoveraim tool, without asking
  --update               update what is installed, without asking
  --uninstall WHAT       remove without asking: tool, plugin or all (your data is kept)
  --delete-data          with --uninstall: also delete your logs, tunes and settings
  --plugins PATH         portable OpenTabletDriver: its Plugins folder (remembered for later runs)
  --version X.Y.Z        install that release instead of the newest
  --yes                  accept the default answer of every question
Run with no options in a terminal to see what is installed and choose what to do.
USAGE
}

say() { printf '%s\n' "$*"; }
err() { printf '%s\n' "$*" >&2; }

# ---------------------------------------------------------------------------------------------------- answers

# fd 3 is the terminal (or the file in HOVERAIM_TTY, for tests). tty=0: nobody to ask.
open_tty() {
  tty=0
  tty_echo=0
  if [ -n "${HOVERAIM_TTY:-}" ]; then
    if [ -r "$HOVERAIM_TTY" ]; then
      exec 3<"$HOVERAIM_TTY"
      tty=1
      tty_echo=1
    fi
  elif (exec 3</dev/tty) 2>/dev/null; then
    exec 3</dev/tty
    tty=1
  fi
}

# Sets $answer, trimmed and lower-cased. False at the end of input.
read_answer() {
  answer=""
  if ! IFS= read -r answer <&3; then
    [ -n "$answer" ] || { say; return 1; }
  fi
  [ "$tty_echo" = 0 ] || say "$answer"
  answer=$(printf '%s' "$answer" | tr -d '\r' | tr '[:upper:]' '[:lower:]' | sed 's/^[[:space:]]*//; s/[[:space:]]*$//')
  return 0
}

# ask QUESTION y|n: true for yes. Takes the default when nobody can answer, with --yes, or on any other answer.
ask() {
  if [ "$tty" = 1 ] && [ "$yes" = 0 ]; then
    printf '%s ' "$1"
    if read_answer; then
      case $answer in
        y|yes) return 0 ;;
        n|no) return 1 ;;
      esac
    fi
  fi
  [ "$2" = y ]
}

# choose "1 3 q": sets $choice. A choice that isn't offered is asked once more; then (or at the end of input) false.
choose() {
  tries=0
  while [ "$tries" -lt 2 ]; do
    printf 'Choose: '
    read_answer || return 1
    case " $1 " in
      *" $answer "*) [ -n "$answer" ] && { choice=$answer; return 0; } ;;
    esac
    say "\"$answer\" is not one of the choices."
    tries=$((tries + 1))
  done
  return 1
}

# ---------------------------------------------------------------------------------------------------- versions

# true when version $1 is older than version $2 (numbers compared as numbers)
ver_lt() {
  awk -v a="$1" -v b="$2" 'BEGIN {
    na = split(a, x, /[.-]/); nb = split(b, y, /[.-]/); n = (na > nb) ? na : nb
    for (i = 1; i <= n; i++) {
      p = (i <= na) ? x[i] : "0"; q = (i <= nb) ? y[i] : "0"
      if (p ~ /^[0-9]+$/ && q ~ /^[0-9]+$/) { if (p + 0 < q + 0) exit 0; if (p + 0 > q + 0) exit 1 }
      else { if (p < q) exit 0; if (p > q) exit 1 }
    }
    exit 1 }'
}

valid_version() {
  case $1 in
    ''|*[!0-9A-Za-z.-]*|[!0-9]*) return 1 ;;
  esac
  return 0
}

# Sets $latest from the releases/latest redirect, or leaves it empty (offline).
lookup_latest() {
  latest=""
  command -v curl >/dev/null 2>&1 || return 0
  url=${HOVERAIM_LATEST_URL:-https://github.com/zNyash/hoveraim/releases/latest}
  loc=$(curl -sS --max-time 20 -o /dev/null -w '%{redirect_url}' "$url" 2>/dev/null) || loc=""
  loc=${loc%/}
  tag=${loc##*/}
  tag=${tag#v}
  if valid_version "$tag"; then latest=$tag; fi
  return 0
}

# ---------------------------------------------------------------------------------------------------- state

json_str() { printf '%s' "$1" | sed 's/\\/\\\\/g; s/"/\\"/g'; }

read_state() {
  st_plugins=""
  st_version=""
  st="$data/install.json"
  [ -f "$st" ] || return 0
  st_plugins=$(sed -n 's/^  "plugins": "\(.*\)",$/\1/p' "$st" | sed 's/\\\(.\)/\1/g')
  st_version=$(sed -n 's/^  "version": "\(.*\)"$/\1/p' "$st")
  return 0
}

write_state() {  # write_state VERSION
  mkdir -p -- "$data"
  if [ "$tool_on" = 1 ]; then t=true; else t=false; fi
  {
    say '{'
    say "  \"plugins\": \"$(json_str "$plugins")\","
    say "  \"tool\": $t,"
    say "  \"version\": \"$(json_str "$1")\""
    say '}'
  } > "$data/install.json.new"
  mv -f -- "$data/install.json.new" "$data/install.json"
}

# ---------------------------------------------------------------------------------------------------- detection

detect() {
  plugin_on=0
  plugin_ver=""
  old_layout=0
  if [ -f "$plugin_dir/HoverAim.Plugin.dll" ] || [ -f "$plugin_dir/HoverAim.Core.dll" ]; then
    plugin_on=1
    old_layout=1
  fi
  if [ -f "$plugin_dir/HoverAim.dll" ]; then
    plugin_on=1
    if [ "$old_layout" = 0 ] && [ -f "$plugin_dir/hoveraim-version.txt" ]; then
      plugin_ver=$(head -n 1 "$plugin_dir/hoveraim-version.txt" | tr -d '[:space:]')
      valid_version "$plugin_ver" || plugin_ver=""
    fi
  fi

  strays=""
  for d in "$plugins"/*/; do
    d=${d%/}
    [ -d "$d" ] || continue
    [ "$d" != "$plugin_dir" ] || continue
    if [ -f "$d/HoverAim.dll" ] || [ -f "$d/HoverAim.Plugin.dll" ]; then
      strays="$strays$d
"
    fi
  done

  tool_on=0
  tool_ver=""
  if [ -e "$tool_path" ]; then
    tool_on=1
    # </dev/null: an old build that reads stdin must not eat the rest of a piped script
    tool_ver=$("$tool_path" --version </dev/null 2>/dev/null | awk 'NF { w = $NF } END { print w }') || tool_ver=""
    valid_version "$tool_ver" || tool_ver=""
  fi
}

plugin_desc() {
  if [ -n "$plugin_ver" ]; then printf 'plugin %s' "$plugin_ver"; else printf 'plugin (an older version)'; fi
}

tool_desc() {
  if [ -n "$tool_ver" ]; then printf 'hoveraim tool %s' "$tool_ver"; else printf 'hoveraim tool (version unknown)'; fi
}

show_status() {
  if [ "$plugin_on" = 1 ] && [ "$tool_on" = 1 ]; then
    say "Installed: $(plugin_desc), $(tool_desc)"
  elif [ "$plugin_on" = 1 ]; then
    say "Installed: $(plugin_desc) (hoveraim tool not installed)"
  else
    say "Installed: $(tool_desc) (plugin not installed)"
  fi
  [ "$plugins" = "$default_plugins" ] || say "  Plugins folder: $plugins"
  show_strays
}

show_strays() {
  [ -n "$strays" ] || return 0
  printf '%s' "$strays" | while IFS= read -r d; do
    say "Another HoverAim copy is in $d: OTD would load the filter twice, so it is removed when the plugin is installed."
  done
}

# true when an installed part is older than $latest (or its version is unknown)
update_available() {
  [ -n "$latest" ] || return 1
  if [ "$plugin_on" = 1 ]; then
    [ -n "$plugin_ver" ] || return 0
    ! ver_lt "$plugin_ver" "$latest" || return 0
  fi
  if [ "$tool_on" = 1 ]; then
    [ -n "$tool_ver" ] || return 0
    ! ver_lt "$tool_ver" "$latest" || return 0
  fi
  return 1
}

# ---------------------------------------------------------------------------------------------------- files

need_curl() {
  if ! command -v curl >/dev/null 2>&1; then
    err "curl is needed to download HoverAim. Install curl, then run this again. Nothing was changed."
    exit 1
  fi
}

fetch() {  # fetch NAME: $tmp/NAME from the release, checked against SHA256SUMS.txt
  if ! curl -fsSL -o "$tmp/$1" "$base/v$latest/$1"; then
    err "Could not download $1 of HoverAim $latest from $base/v$latest/. Check the version and your connection."
    err "Nothing was changed."
    exit 1
  fi
  line=$(awk -v f="$1" '$2 == f || $2 == "*" f' "$tmp/SHA256SUMS.txt")
  if [ -z "$line" ]; then
    err "SHA256SUMS.txt has no line for $1, so the download can't be checked. Nothing was changed."
    exit 1
  fi
  if ! (cd "$tmp" && printf '%s\n' "$line" | sha256sum -c --status -); then
    err "$1 does not match its published checksum. Nothing was changed."
    exit 1
  fi
}

# prepare PLUGIN TOOL: gets every file the change needs (downloaded and checked, or from the unzipped folder) before
# anything on the machine changes. Sets src_dll, src_tool and src_setup.
prepare() {
  src_dll=""
  src_tool=""
  src_setup=""
  if [ "$mode" = local ]; then
    src_dll="$here/HoverAim.dll"
    src_tool="$here/hoveraim"
    [ -f "$src_tool" ] || src_tool="$here/hoveraim-linux-x64"
    src_setup="$here/hoveraim-setup.sh"
    for f in "$src_dll" "$src_setup"; do
      if [ ! -f "$f" ]; then
        err "$(basename -- "$f") is missing next to hoveraim-setup.sh. Unzip the whole HoverAim zip, then run it again."
        exit 1
      fi
    done
    if [ "$2" = 1 ] && [ ! -f "$src_tool" ]; then
      err "hoveraim is missing next to hoveraim-setup.sh. Unzip the whole HoverAim zip, then run it again."
      exit 1
    fi
    return 0
  fi
  need_curl
  say "Downloading HoverAim $latest ..."
  if ! curl -fsSL -o "$tmp/SHA256SUMS.txt" "$base/v$latest/SHA256SUMS.txt"; then
    err "Could not download HoverAim $latest from $base/v$latest/. Check the version and your connection."
    err "Nothing was changed."
    exit 1
  fi
  fetch install.sh
  src_setup="$tmp/install.sh"
  if [ "$1" = 1 ]; then
    fetch HoverAim.zip
    mkdir "$tmp/zip"
    if command -v unzip >/dev/null 2>&1; then
      unzip -q "$tmp/HoverAim.zip" -d "$tmp/zip"
    elif command -v python3 >/dev/null 2>&1; then
      python3 -m zipfile -e "$tmp/HoverAim.zip" "$tmp/zip"
    else
      err "Install unzip (or python3) to unpack HoverAim, then run this again. Nothing was changed."
      exit 1
    fi
    src_dll="$tmp/zip/HoverAim.dll"
    if [ ! -f "$src_dll" ]; then
      err "HoverAim.zip has no HoverAim.dll. Nothing was changed."
      exit 1
    fi
  fi
  if [ "$2" = 1 ]; then
    fetch hoveraim-linux-x64
    src_tool="$tmp/hoveraim-linux-x64"
  fi
}

remove_strays() {
  [ -n "$strays" ] || return 0
  printf '%s' "$strays" | while IFS= read -r d; do
    for f in HoverAim.dll HoverAim.pdb HoverAim.deps.json HoverAim.Plugin.dll HoverAim.Plugin.pdb \
             HoverAim.Plugin.deps.json HoverAim.Core.dll HoverAim.Core.pdb hoveraim-version.txt INSTALL.txt \
             metadata.json; do
      rm -f -- "$d/$f"
    done
    if rmdir -- "$d" 2>/dev/null; then
      say "Removed another HoverAim copy (OTD would load the filter twice): $d"
    else
      say "Removed another HoverAim copy (OTD would load the filter twice) from $d; its other files are left."
    fi
  done
  strays=""
}

install_plugin() {
  mkdir -p -- "$plugin_dir"
  # copy next to it, then rename: OTD never sees a half-written DLL
  cp -f -- "$src_dll" "$plugin_dir/.HoverAim.dll.new"
  rm -f -- "$plugin_dir/HoverAim.Plugin.dll" "$plugin_dir/HoverAim.Core.dll"   # 0.1.9 and older: two files
  mv -f -- "$plugin_dir/.HoverAim.dll.new" "$plugin_dir/HoverAim.dll"
  say "$latest" > "$plugin_dir/hoveraim-version.txt"
  # what OTD's Plugin Manager shows (owner, version, links); older releases have none
  meta="$(dirname -- "$src_dll")/metadata.json"
  if [ -f "$meta" ]; then cp -f -- "$meta" "$plugin_dir/metadata.json"; fi
  remove_strays
}

remove_plugin() {
  if [ -d "$plugin_dir" ]; then rm -rf -- "$plugin_dir"; fi
  remove_strays
}

completion() {  # completion SHELL FILE
  mkdir -p -- "$(dirname -- "$2")" 2>/dev/null || true
  if "$tool_path" completion "$1" > "$2.new" 2>/dev/null && [ -s "$2.new" ]; then
    mv -f -- "$2.new" "$2"
    say "  Tab completion:  $2"
  else
    rm -f -- "$2.new"
    say "  Note: couldn't set up $1 tab completion (run: hoveraim completion $1)."
  fi
}

install_tool() {
  bin=$(dirname -- "$tool_path")
  mkdir -p -- "$bin"
  # copy next to it, then rename: replacing a hoveraim that is running would fail with "Text file busy"
  cp -f -- "$src_tool" "$bin/.hoveraim.new"
  chmod 755 "$bin/.hoveraim.new"
  mv -f -- "$bin/.hoveraim.new" "$tool_path"
}

tool_extras() {
  completion fish "$fish_completion"
  completion bash "$bash_completion"
  # shellcheck disable=SC2016  # printed for the user to copy, not expanded here
  say '  For zsh, add to ~/.zshrc:  eval "$(hoveraim completion zsh)"'
  case ":${PATH:-}:" in
    *":$bin:"*|*":$bin/:"*) ;;
    *)
      say "  Note: $bin is not on your PATH, so typing hoveraim won't find it yet."
      say "    Add this line to ~/.profile (or your shell's config), then log out and back in:"
      say "      export PATH=\"\$HOME/.local/bin:\$PATH\""
      say "    Until then, run it as: $tool_path"
      ;;
  esac
}

remove_tool() {
  rm -f -- "$tool_path"
  rm -f -- "$fish_completion" "$bash_completion"
}

keep_copy() {
  mkdir -p -- "$data"
  if [ "$src_setup" != "$data/hoveraim-setup.sh" ]; then
    cp -f -- "$src_setup" "$data/.hoveraim-setup.sh.new"
    chmod 644 "$data/.hoveraim-setup.sh.new"
    # a rename: when this is the kept copy itself, the running shell keeps reading the old file
    mv -f -- "$data/.hoveraim-setup.sh.new" "$data/hoveraim-setup.sh"
  fi
  rm -f -- "$data/uninstall.sh"   # 0.1.9 and older kept this instead
}

# true when the data folder holds anything besides the installer's own files
has_data() {
  [ -d "$data" ] || return 1
  for f in "$data"/* "$data"/.[!.]* "$data"/..?*; do
    [ -e "$f" ] || [ -L "$f" ] || continue
    case ${f##*/} in
      hoveraim-setup.sh|install.json|uninstall.sh|install.json.new|.hoveraim-setup.sh.new) ;;
      *) return 0 ;;
    esac
  done
  return 1
}

remove_data() {
  for f in "$data"/* "$data"/.[!.]* "$data"/..?*; do
    [ -e "$f" ] || [ -L "$f" ] || continue
    case ${f##*/} in
      hoveraim-setup.sh|install.json) ;;
      *) rm -rf -- "$f" ;;
    esac
  done
  say "Deleted your logs, tunes and settings in $data"
}

restart_otd() {
  if command -v systemctl >/dev/null 2>&1 && systemctl --user is-active --quiet opentabletdriver.service 2>/dev/null; then
    if systemctl --user restart opentabletdriver.service; then
      say "Restarted OpenTabletDriver (systemd user service) so it loads the change."
    else
      say "Restart OpenTabletDriver to load the change (restarting its service failed)."
    fi
  else
    say "Restart OpenTabletDriver to load the change."
  fi
}

again_line() {
  if [ "$data" = "$HOME/.local/share/hoveraim" ]; then k="sh ~/.local/share/hoveraim/hoveraim-setup.sh"
  else k="sh \"$data/hoveraim-setup.sh\""
  fi
  say "Update, add the tool or uninstall later: run the same line again (or, offline: $k)."
}

# ---------------------------------------------------------------------------------------------------- actions

verb() {  # verb INSTALLED_VERSION WAS_INSTALLED
  if [ "$2" = 0 ]; then printf 'installed'
  elif [ "$1" = "$latest" ]; then printf 'reinstalled'
  elif [ -n "$1" ]; then printf 'updated from %s' "$1"
  else printf 'updated'
  fi
}

# act_install PLUGIN TOOL: installs or updates the parts asked for, at $latest
act_install() {
  prepare "$1" "$2"
  was_plugin=$plugin_on
  was_tool=$tool_on
  say
  if [ "$1" = 1 ]; then
    install_plugin
    plugin_on=1
    say "Plugin $latest $(verb "$plugin_ver" "$was_plugin"): $plugin_dir"
    plugin_ver=$latest
  fi
  if [ "$2" = 1 ]; then
    install_tool
    tool_on=1
    say "hoveraim tool $latest $(verb "$tool_ver" "$was_tool"): $tool_path"
    tool_ver=$latest
    tool_extras
  fi
  keep_copy
  write_state "$latest"
  say
  [ "$1" = 0 ] || restart_otd
  say
  if [ "$tool_on" = 1 ]; then
    if [ "$was_plugin" = 0 ] || [ "$was_tool" = 0 ]; then
      say "Next:"
      say "  1. In OpenTabletDriver, Filters: add HoverAim Logger, enable it, then Save and Apply."
      say "     (HoverAim Filter can stay off until your first tune.)"
      say "  2. Run:  hoveraim doctor"
      say "  3. After some plays:  hoveraim tune   then put a preset into OTD with:  hoveraim apply balanced"
    fi
  elif [ "$was_plugin" = 0 ]; then
    say "Next: in OpenTabletDriver, Filters: add HoverAim Filter, enable it, then Save and Apply."
    say "Want presets tuned to your own plays? Run this again and add the hoveraim tool."
  fi
  again_line
}

# act_uninstall tool|plugin|all ASK: ASK=1 asks about the data, ASK=0 deletes it only with --delete-data
act_uninstall() {
  rm_tool=0
  rm_plugin=0
  case $1 in
    tool) rm_tool=1 ;;
    plugin) rm_plugin=1 ;;
    all) rm_tool=1; rm_plugin=1 ;;
  esac
  say
  changed=0
  if [ "$rm_plugin" = 1 ]; then
    if [ "$plugin_on" = 1 ] || [ -n "$strays" ]; then
      remove_plugin
      [ "$plugin_on" = 0 ] || say "Plugin removed: $plugin_dir"
      plugin_on=0
      changed=1
      plugin_changed=1
    else
      say "The plugin is not installed (looked in $plugin_dir)."
    fi
  fi
  if [ "$rm_tool" = 1 ]; then
    if [ "$tool_on" = 1 ]; then
      remove_tool
      tool_on=0
      changed=1
      say "hoveraim tool removed: $tool_path"
    else
      say "The hoveraim tool is not installed."
    fi
  fi

  # the data question: when the tool goes (it reads the data), and when the last part goes
  data_q=0
  if [ "$rm_tool" = 1 ] || { [ "$plugin_on" = 0 ] && [ "$tool_on" = 0 ]; }; then data_q=1; fi
  if [ "$changed" = 1 ] && [ "$data_q" = 1 ] && has_data; then
    size=$(du -sh -- "$data" 2>/dev/null | cut -f1) || size=""
    if [ "$2" = 1 ]; then
      if ask "Also delete your logs, tunes and settings in $data${size:+ ($size)}? [y/N]" n; then
        remove_data
      else
        say "Kept $data"
      fi
    elif [ "$delete_data" = 1 ]; then
      remove_data
    else
      say "Kept your logs, tunes and settings in $data"
    fi
  elif [ "$delete_data" = 1 ] && has_data; then
    say "Kept your logs, tunes and settings in $data: the hoveraim tool still uses them."
  fi

  if [ "$plugin_on" = 0 ] && [ "$tool_on" = 0 ]; then
    rm -f -- "$data/hoveraim-setup.sh" "$data/install.json" "$data/uninstall.sh"
    rmdir -- "$data" 2>/dev/null || true
    [ "$changed" = 0 ] || say "HoverAim is uninstalled."
  elif [ "$changed" = 1 ]; then
    write_state "${st_version:-${plugin_ver:-$tool_ver}}"
  fi
  if [ "${plugin_changed:-0}" = 1 ]; then
    say
    restart_otd
  fi
  if [ "$changed" = 1 ] && { [ "$plugin_on" = 1 ] || [ "$tool_on" = 1 ]; }; then
    again_line
  fi
}

uninstall_menu() {
  say
  say "Uninstall…"
  c="q"
  if [ "$tool_on" = 1 ]; then say "  1  The hoveraim tool only"; c="$c 1"; fi
  if [ "$plugin_on" = 1 ]; then say "  2  The plugin only"; c="$c 2"; fi
  if [ "$plugin_on" = 1 ] && [ "$tool_on" = 1 ]; then say "  3  Both"; c="$c 3"; fi
  say "  q  Quit"
  if ! choose "$c"; then say "Nothing was changed."; return 0; fi
  case $choice in
    1) act_uninstall tool 1 ;;
    2) act_uninstall plugin 1 ;;
    3) act_uninstall all 1 ;;
    *) say "Nothing was changed." ;;
  esac
}

main_menu() {  # main_menu ONLINE
  c="3 q"
  if [ "$1" = 1 ]; then
    say "  1  Reinstall"
    c="$c 1"
    if [ "$tool_on" = 0 ]; then say "  2  Add the hoveraim tool"; c="$c 2"
    elif [ "$plugin_on" = 0 ]; then say "  2  Install the plugin"; c="$c 2"
    fi
  fi
  say "  3  Uninstall…"
  say "  q  Quit"
  if ! choose "$c"; then say "Nothing was changed."; return 0; fi
  case $choice in
    1) act_install "$plugin_on" "$tool_on" ;;
    2) if [ "$tool_on" = 0 ]; then act_install 0 1; else act_install 1 0; fi ;;
    3) uninstall_menu ;;
    *) say "Nothing was changed." ;;
  esac
}

# ---------------------------------------------------------------------------------------------------- main

hoveraim_main() {
  set -eu

  version='@VERSION@'
  want_tool=""
  do_update=0
  uninstall=""
  delete_data=0
  plugins_arg=""
  version_arg=""
  yes=0
  while [ "$#" -gt 0 ]; do
    case $1 in
      --tool) [ "$want_tool" != 0 ] || { err "--tool and --no-tool can't go together."; exit 2; }; want_tool=1; shift ;;
      --no-tool) [ "$want_tool" != 1 ] || { err "--tool and --no-tool can't go together."; exit 2; }; want_tool=0; shift ;;
      --update) do_update=1; shift ;;
      --uninstall)
        [ "$#" -ge 2 ] || { err "--uninstall needs what to remove: tool, plugin or all"; exit 2; }
        uninstall=$2; shift 2 ;;
      --uninstall=*) uninstall=${1#--uninstall=}; shift ;;
      --delete-data) delete_data=1; shift ;;
      --plugins)
        [ "$#" -ge 2 ] || { err "--plugins needs a folder"; exit 2; }
        plugins_arg=$2; shift 2 ;;
      --plugins=*) plugins_arg=${1#--plugins=}; shift ;;
      --version)
        [ "$#" -ge 2 ] || { err "--version needs a version, e.g. --version 0.2.0"; exit 2; }
        version_arg=${2#v}; shift 2 ;;
      --version=*) version_arg=${1#--version=}; version_arg=${version_arg#v}; shift ;;
      --yes|-y) yes=1; shift ;;
      -h|--help) usage; exit 0 ;;
      *) err "Unknown option: $1 (see --help)"; exit 2 ;;
    esac
  done
  case $uninstall in
    ''|tool|plugin|all) ;;
    *) err "--uninstall takes tool, plugin or all (not \"$uninstall\")"; exit 2 ;;
  esac
  if [ -n "$uninstall" ] && { [ -n "$want_tool" ] || [ "$do_update" = 1 ]; }; then
    err "--uninstall can't go with --tool, --no-tool or --update."
    exit 2
  fi
  if [ "$delete_data" = 1 ] && [ -z "$uninstall" ]; then
    err "--delete-data only goes with --uninstall."
    exit 2
  fi
  if [ -n "$version_arg" ] && ! valid_version "$version_arg"; then
    err "Not a version: $version_arg (use e.g. --version 0.2.0)"
    exit 2
  fi

  os=$(uname -s 2>/dev/null || echo unknown)
  arch=$(uname -m 2>/dev/null || echo unknown)
  if [ "$os" != Linux ] || [ "$arch" != x86_64 ]; then
    err "HoverAim's installer supports Linux on x86_64 only (this is $os $arch). Nothing was changed."
    exit 1
  fi

  cfg=${XDG_CONFIG_HOME:-}
  case $cfg in /*) ;; *) cfg="$HOME/.config" ;; esac
  share=${XDG_DATA_HOME:-}
  case $share in /*) ;; *) share="$HOME/.local/share" ;; esac
  data="$share/hoveraim"
  tool_path="$HOME/.local/bin/hoveraim"
  fish_completion="$cfg/fish/completions/hoveraim.fish"
  bash_completion="$share/bash-completion/completions/hoveraim"
  default_plugins="$cfg/OpenTabletDriver/Plugins"

  read_state
  plugins=$default_plugins
  [ -z "$st_plugins" ] || plugins=$st_plugins
  [ -z "$plugins_arg" ] || plugins=$plugins_arg
  # absolute, so install.json holds a folder that later runs from anywhere find again
  case $plugins in /*) ;; *) plugins="$(pwd)/$plugins" ;; esac
  plugins=${plugins%/}
  case ${plugins##*/} in
    HoverAim) plugin_dir=$plugins; plugins=${plugins%/*} ;;
    *) plugin_dir="$plugins/HoverAim" ;;
  esac

  # where this copy runs from: the release download (piped, nothing next to it), the unzipped manual zip (the
  # plugin next to it), or the copy kept in the data folder
  here=""
  case $0 in
    *.sh) [ ! -f "$0" ] || here=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd -P) ;;
  esac
  kept_dir=""
  [ ! -d "$data" ] || kept_dir=$(CDPATH='' cd -- "$data" && pwd -P)
  mode=download
  if [ -n "$here" ] && [ "$here" = "$kept_dir" ]; then mode=kept
  elif [ -n "$here" ] && [ -f "$here/HoverAim.dll" ]; then mode=local
  fi
  [ -z "$version_arg" ] || [ "$mode" != local ] || mode=download

  base=${HOVERAIM_BASE_URL:-https://github.com/zNyash/hoveraim/releases/download}
  base=${base%/}

  tmp=$(mktemp -d "${TMPDIR:-/tmp}/hoveraim-setup.XXXXXX")
  trap 'rm -rf -- "$tmp"' EXIT
  trap 'exit 130' INT
  trap 'exit 143' TERM

  open_tty
  detect

  if [ -n "$uninstall" ]; then
    latest=""
    act_uninstall "$uninstall" 0
    return 0
  fi

  # the release to install: --version, else this script's own, else (kept copy) the newest on GitHub
  latest=""
  if [ -n "$version_arg" ]; then latest=$version_arg
  elif [ "$mode" != kept ] && valid_version "$version"; then latest=$version
  else lookup_latest
  fi

  if [ "$plugin_on" = 0 ] && [ "$tool_on" = 0 ]; then
    if [ -z "$latest" ]; then
      say "HoverAim is not installed, and the newest release couldn't be found (offline?). Nothing was changed."
      [ "$do_update" = 0 ] && [ "$want_tool" != 1 ] || exit 1
      return 0
    fi
    say "HoverAim $latest"
    show_strays
    t=0
    if [ -n "$want_tool" ]; then t=$want_tool
    elif [ "$tty" = 1 ] && [ "$yes" = 0 ]; then
      say "Install the hoveraim tool too? It reads HoverAim's logs and tunes the filter to your own plays"
      if ask "(about 70 MB). You can add it later.  [y/N]" n; then t=1; fi
    elif [ "$tty" = 0 ]; then
      say "No terminal to ask: installing the plugin only (add the hoveraim tool later by running this again)."
    fi
    act_install 1 "$t"
    return 0
  fi

  show_status

  if [ -z "$latest" ]; then
    say "The newest release couldn't be found (offline?), so only uninstalling is possible now."
    if [ "$do_update" = 1 ] || [ "$want_tool" = 1 ]; then
      err "Can't update without reaching GitHub. Nothing was changed."
      exit 1
    fi
    if [ "$tty" = 1 ] && [ "$yes" = 0 ]; then main_menu 0; else say "Nothing was changed."; fi
    return 0
  fi

  # with nobody to ask (no terminal, or --yes) the plugin is installed or updated even when it is missing;
  # --update only updates what is there
  unattended=0
  if [ "$tty" = 0 ] || [ "$yes" = 1 ]; then unattended=1; fi
  p=$plugin_on
  if [ "$unattended" = 1 ] && [ "$do_update" = 0 ]; then p=1; fi
  t=$tool_on
  [ "$want_tool" != 1 ] || t=1

  if update_available; then
    if [ "$do_update" = 1 ] || [ "$unattended" = 1 ]; then
      say "Update available: $latest."
      act_install "$p" "$t"
      return 0
    fi
    if ask "Update available: $latest. Update now? [Y/n]" y; then
      act_install "$p" "$t"
      return 0
    fi
  fi

  if [ "$unattended" = 1 ] || [ "$do_update" = 1 ] || [ -n "$want_tool" ]; then
    if [ "$p" != "$plugin_on" ] || [ "$t" != "$tool_on" ]; then
      act_install "$((p - plugin_on))" "$((t - tool_on))"
    else
      say "HoverAim is up to date ($latest). Nothing was changed."
    fi
    return 0
  fi

  main_menu 1
}

hoveraim_main "$@"
