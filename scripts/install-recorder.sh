#!/usr/bin/env bash
# Installs the HoverAim recorder as a systemd user service (starts now and at login).
# It never starts tosu: it idles (retrying every 5 s) until you run tosu, then records play state while you play.
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
(cd "$root/analysis" && uv sync -q)
mkdir -p "$HOME/.config/systemd/user"
cp "$root/scripts/hoveraim-recorder.service" "$HOME/.config/systemd/user/"
systemctl --user daemon-reload
systemctl --user enable --now hoveraim-recorder.service
echo "Recorder running. Check it with: journalctl --user -u hoveraim-recorder -f"
