"""Write the Rust tool's test fixtures from today's Python readers.

Python is the oracle: each generator writes synthetic inputs and one JSON case per input into
``tool/fixtures/<module>/``; the Rust tests read both and compare. Nothing here touches a real
data or config folder: every path written is under FIXTURES.

    uv run python oracle/make_fixtures.py [--only haim,osr] [--check]

Case file: {"oracle": "analysis/hoveraim/x.py:44", "python_version": "0.2.5", "reader": "haim",
"input": "basic.haim", "args": {}, "expected": ...} or "expected_error": "truncated_header".
"""
from __future__ import annotations

import argparse
import json
import math
import struct
import sys
import tempfile  # noqa: F401  (generators build inputs in a TemporaryDirectory when Python needs a folder)
from collections.abc import Callable
from pathlib import Path

HERE = Path(__file__).resolve().parent
ANALYSIS = HERE.parent
sys.path.insert(0, str(ANALYSIS))
sys.path.insert(0, str(ANALYSIS / "tests"))

import hoveraim  # noqa: E402
import synth  # noqa: E402,F401
from conftest import _str, frames_text, to_ticks, write_haim, write_osr, write_osudb  # noqa: E402,F401

FIXTURES = ANALYSIS.parent / "tool" / "fixtures"

# module name -> writes that module's inputs and cases into FIXTURES/<module>/
GENERATORS: dict[str, Callable[[Path], None]] = {"haim": lambda directory: gen_haim(directory)}
# reader name -> JSON-able result for an input and the case's args; may raise
READERS: dict[str, Callable[[Path, dict], object]] = {"haim": lambda p, a: read_haim_case(p, a),
                                                    "haim_join": lambda p, a: join_haim_case(p, a)}
# exception type, or a message fragment (for the ValueErrors the readers raise), -> the error kind the Rust side
# names in "expected_error"
ERROR_KINDS: dict[type[BaseException] | str, str] = {
    "not a HoverAim log": "not_a_log", "truncated header": "truncated_header",
    "unsupported log version": "unsupported_version"}


def columns(records) -> dict[str, list]:
    return {name: records[name].tolist() for name in records.dtype.names}


def read_haim_case(path: Path, args: dict) -> dict:
    log = hoveraim.haimlog.read_haim(path)
    return {"header": log.header, "raw": columns(log.raw), "filtered": columns(log.filtered)}


def join_haim_case(directory: Path, args: dict) -> list[dict]:
    logs = [hoveraim.haimlog.read_haim(p) for p in sorted(directory.glob("*.haim"))]
    return [{"paths": [p.name for p in track.paths], "raw_len": len(track.raw), "filtered_len": len(track.filtered),
             "span": track.span} for track in hoveraim.haimlog.join_tracks(logs)]


def haim_records(raw, shift_s: float = 0.0) -> list[tuple[int, float, float, int, int, int]]:
    """Raw records from a synth play, with a filtered one (flags 129) after every 7th."""
    out = []
    for i, (t, x, y) in enumerate(zip(raw["t"], raw["x"], raw["y"]), start=1):
        ticks = round((float(t) + shift_s) * 1e7) + hoveraim.haimlog.UNIX_EPOCH_TICKS
        out.append((ticks, float(x), float(y), 0, 1, 255))
        if i % 7 == 0:
            out.append((ticks, 1.0, 2.0, 0, 129, 255))
    return out


HAIM_HEADER = {**synth.HEADER, "FilterParamsJson": '{"ShakeSmoothingHz": 4.0}'}


def gen_haim(directory: Path) -> None:
    raw = synth.make_play(length_ms=3000)[0].raw
    records = haim_records(raw)
    header = {**HAIM_HEADER, "StartUtcTicks": records[0][0]}
    oracle = "analysis/hoveraim/haimlog.py:44"

    def case(name: str, data: bytes | None = None) -> None:
        if data is not None:
            (directory / f"{name}.haim").write_bytes(data)
        write_case("haim", name, reader="haim", input=f"{name}.haim", args={}, oracle=oracle)

    basic = write_haim(directory / "basic.haim", records, header)
    case("basic")
    case("truncated_tail", basic.read_bytes() + b"\x01" * 7)
    case("header_only", write_haim(directory / "header_only.haim", [], header).read_bytes())
    case("bad_magic", b"HAIX" + basic.read_bytes()[4:])
    case("short_file", b"HAIM\x01\x00")
    case("header_too_long", b"HAIM" + struct.pack("<HI", 1, 1000) + b"x" * 20)
    case("version_2", basic.read_bytes()[:4] + struct.pack("<H", 2) + basic.read_bytes()[6:])

    tracks = directory / "tracks"
    tracks.mkdir(exist_ok=True)
    start, end = float(raw["t"][0]), float(raw["t"][-1])
    length = end - start
    b_start = end + 100.0
    c_start = b_start + length + 700.0
    for name, at, extra in (("a", start, {}), ("b", b_start, {}), ("c", c_start, {}),
                            ("d", c_start, {"TabletName": "Other"})):
        recs = haim_records(raw, at - start)
        write_haim(tracks / f"{name}.haim", recs, {**HAIM_HEADER, **extra, "StartUtcTicks": recs[0][0]})
    write_haim(tracks / "e.haim", [], HAIM_HEADER)
    write_case("haim", "tracks", reader="haim_join", input="tracks", args={},
               oracle="analysis/hoveraim/haimlog.py:68")


def json_safe(x):
    """Make a reader result JSON-able: NaN/inf become null, tuples lists, numpy values plain."""
    if isinstance(x, dict):
        return {str(k): json_safe(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [json_safe(v) for v in x]
    if hasattr(x, "tolist"):
        return json_safe(x.tolist())
    if isinstance(x, float):
        return x if math.isfinite(x) else None
    if isinstance(x, Path):
        return str(x)
    return x


def dumps(x) -> str:
    return json.dumps(json_safe(x), allow_nan=False, separators=(",", ":"), ensure_ascii=False) + "\n"


def error_kind(exc: BaseException) -> str:
    for key, kind in ERROR_KINDS.items():
        if isinstance(key, str):
            if key in str(exc):
                return kind
        elif isinstance(exc, key):
            return kind
    raise exc


def run_reader(directory: Path, reader: str, input: str | None, args: dict) -> dict:
    """Run a reader and return the case's result key: {"expected": ...} or {"expected_error": kind}."""
    try:
        result = READERS[reader](directory / input if input else directory, args)
    except Exception as exc:  # noqa: BLE001 - mapped through ERROR_KINDS, anything unmapped re-raises
        return {"expected_error": error_kind(exc)}
    return {"expected": json_safe(result)}


def write_case(module: str, name: str, *, reader: str, input: str | None, args: dict, oracle: str) -> None:
    """Run the reader on FIXTURES/<module>/<input> and write FIXTURES/<module>/<name>.json."""
    directory = FIXTURES / module
    directory.mkdir(parents=True, exist_ok=True)
    case = {"oracle": oracle, "python_version": hoveraim.__version__, "reader": reader, "input": input, "args": args}
    case.update(run_reader(directory, reader, input, args))
    (directory / f"{name}.json").write_text(dumps(case), encoding="utf-8")


def check(fixtures: Path = FIXTURES) -> list[str]:
    """Re-run the readers on the committed inputs; one line per case that no longer matches."""
    problems = []
    for path in sorted(fixtures.glob("*/*.json")):
        label = f"{path.parent.name}/{path.stem}"
        case = json.loads(path.read_text(encoding="utf-8"))
        try:
            fresh = run_reader(path.parent, case["reader"], case["input"], case["args"])
        except Exception as exc:  # noqa: BLE001 - a reader that now fails unexpectedly is a mismatch
            problems.append(f"{label}: reader {case['reader']!r} raised {exc!r}")
            continue
        for key in ("expected", "expected_error"):
            if json.loads(dumps(fresh.get(key))) != case.get(key):
                problems.append(f"{label}: {key} differs from today's Python")
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--only", help="comma-separated module names")
    parser.add_argument("--check", action="store_true", help="compare committed fixtures instead of writing")
    opts = parser.parse_args(argv)
    if opts.check:
        problems = check()
        print("\n".join(problems) if problems else "fixtures match")
        return 1 if problems else 0
    names = opts.only.split(",") if opts.only else list(GENERATORS)
    unknown = [n for n in names if n not in GENERATORS]
    if unknown:
        parser.error(f"unknown module(s): {', '.join(unknown)}")
    for name in names:
        (FIXTURES / name).mkdir(parents=True, exist_ok=True)
        GENERATORS[name](FIXTURES / name)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
