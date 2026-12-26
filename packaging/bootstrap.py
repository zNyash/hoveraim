"""Builds a release's one-line installers with their release's version built in: install.sh and install.ps1
(packaging/setup/hoveraim-setup.sh and .ps1), then SHA256SUMS.txt over every file in the output folder (the
zips and the tool included).

Usage:  python packaging/bootstrap.py --version X.Y.Z --out DIR
The release workflow runs it after the zips are in DIR, so the sums file covers them too.
"""
from __future__ import annotations

import argparse
import hashlib
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# release asset name -> source file
SOURCES = {
    "install.sh": ROOT / "packaging" / "setup" / "hoveraim-setup.sh",
    "install.ps1": ROOT / "packaging" / "setup" / "hoveraim-setup.ps1",
}
PLACEHOLDER = "@VERSION@"
SUMS = "SHA256SUMS.txt"
VERSION_RE = re.compile(r"^[0-9][0-9A-Za-z.-]*$")


def render(version: str, out: Path) -> list[Path]:
    """Writes out/install.sh and out/install.ps1 with the version in place of @VERSION@."""
    version = version.removeprefix("v")
    if not VERSION_RE.match(version):
        raise ValueError(f"not a version: {version!r}")
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    written = []
    for name, src in SOURCES.items():
        text = src.read_bytes().decode("utf-8")
        if PLACEHOLDER not in text:
            raise ValueError(f"{name} has no {PLACEHOLDER}")
        dest = out / name
        dest.write_bytes(text.replace(PLACEHOLDER, version).encode("utf-8"))
        written.append(dest)
    return written


def write_sums(out: Path) -> Path:
    """Writes out/SHA256SUMS.txt: '<sha256>  <name>' for every file in out, sorted by name (itself left out)."""
    out = Path(out)
    lines = []
    for p in sorted((p for p in out.iterdir() if p.is_file() and p.name != SUMS), key=lambda p: p.name):
        lines.append(f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.name}\n")
    sums = out / SUMS
    sums.write_bytes("".join(lines).encode("ascii"))
    return sums


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--version", required=True)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args(argv)
    try:
        files = render(args.version, args.out)
    except ValueError as e:
        raise SystemExit(str(e))
    for p in [*files, write_sums(args.out)]:
        print(p)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
