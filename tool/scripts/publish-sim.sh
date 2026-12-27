#!/bin/sh
# Publishes the simulator with .NET Native AOT into build/sim-aot/<rid>/ (the Rust tool embeds it).
# Linux needs clang and zlib dev headers.
set -eu

root=$(cd "$(dirname "$0")/../.." && pwd)
case "$(uname -s)" in
  Linux) rid=linux-x64; exe=HoverAim.Sim ;;
  MINGW* | MSYS* | CYGWIN*) rid=win-x64; exe=HoverAim.Sim.exe ;;
  *) echo "unsupported OS" >&2; exit 1 ;;
esac

out="$root/build/sim-aot/$rid"
rm -rf "$out"
dotnet publish "$root/src/HoverAim.Sim" -c Release -r "$rid" -p:PublishAot=true -o "$out" --nologo
echo "$out/$exe  $(wc -c < "$out/$exe") bytes"
