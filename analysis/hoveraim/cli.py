"""hoveraim command line."""
from __future__ import annotations

import argparse
from pathlib import Path

from .analyze import AnalysisResult, analyze  # noqa: F401  (re-exported)

HOME = Path.home()
DEFAULT_OSU = HOME / "Games" / "osu!"
DEFAULT_LOGS = HOME / ".local" / "share" / "hoveraim" / "logs"
DEFAULT_REPORT = HOME / ".local" / "share" / "hoveraim" / "report.html"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="hoveraim")
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("analyze", help="sync logs to replays and write the HTML report")
    a.add_argument("--osu", type=Path, default=DEFAULT_OSU)
    a.add_argument("--logs", type=Path, default=DEFAULT_LOGS)
    a.add_argument("--out", type=Path, default=DEFAULT_REPORT)
    args = ap.parse_args(argv)

    if args.cmd == "analyze":
        from .report import write_report
        res = analyze(args.osu, args.logs)
        out = write_report(res, args.out)
        print(f"{len(res.good_plays)} plays used, {len(res.plays) - len(res.good_plays)} flagged, "
              f"{len(res.skipped)} skipped. Report: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
