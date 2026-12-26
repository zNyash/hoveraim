#!/bin/sh
# HoverAim installer, from the unzipped manual zip: runs hoveraim-setup.sh next to it, which installs the files in
# this folder (no download). Same options as hoveraim-setup.sh (sh install.sh --help).
here=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
exec sh "$here/hoveraim-setup.sh" "$@"
