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
import lzma
import math
import struct
import sys
import shutil
import tempfile
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
ANALYSIS = HERE.parent
sys.path.insert(0, str(ANALYSIS))
sys.path.insert(0, str(ANALYSIS / "tests"))

import hoveraim  # noqa: E402
import hoveraim.beatmap  # noqa: E402
import hoveraim.history  # noqa: E402
import hoveraim.logclean  # noqa: E402
import hoveraim.osudb  # noqa: E402
import hoveraim.paths  # noqa: E402
import hoveraim.recorder  # noqa: E402
import hoveraim.sim  # noqa: E402
import synth  # noqa: E402,F401
from conftest import _str, frames_text, to_ticks, write_haim, write_osr, write_osudb  # noqa: E402,F401

FIXTURES = ANALYSIS.parent / "tool" / "fixtures"

# module name -> writes that module's inputs and cases into FIXTURES/<module>/
GENERATORS: dict[str, Callable[[Path], None]] = {"haim": lambda directory: gen_haim(directory),
                                                 "osr": lambda directory: gen_osr(directory),
                                                 "osudb": lambda directory: gen_osudb(directory),
                                                 "beatmap": lambda directory: gen_beatmap(directory),
                                                 "play_rows": lambda directory: gen_play_rows(directory),
                                                 "tool_settings": lambda directory: gen_tool_settings(directory),
                                                 "install_state": lambda directory: gen_install_state(directory),
                                                 "history": lambda directory: gen_history(directory),
                                                 "paths": lambda directory: gen_paths(directory),
                                                 "sim_run": lambda directory: gen_sim_run(directory)}
# reader name -> JSON-able result for an input and the case's args; may raise
READERS: dict[str, Callable[[Path, dict], object]] = {"haim": lambda p, a: read_haim_case(p, a),
                                                    "haim_join": lambda p, a: join_haim_case(p, a),
                                                    "osr": lambda p, a: read_osr_case(p, a),
                                                    "osr_filetime": lambda p, a: osr_filetime_case(p, a),
                                                    "osudb": lambda p, a: read_osudb_case(p, a),
                                                    "beatmap": lambda p, a: read_beatmap_case(p, a),
                                                    "play_rows_written": lambda p, a: play_rows_written_case(p, a),
                                                    "play_rows_read": lambda p, a: play_rows_read_case(p, a),
                                                    "play_rows_line": lambda p, a: play_rows_line_case(p, a),
                                                    "tool_settings": lambda p, a: tool_settings_case(p, a),
                                                    "tool_settings_update": lambda p, a: tool_settings_update_case(p, a),
                                                    "history_load": lambda p, a: history_load_case(p, a),
                                                    "history_save": lambda p, a: history_save_case(p, a),
                                                    "paths": lambda p, a: paths_case(p, a),
                                                    "sim_run": lambda p, a: sim_run_case(p, a),
                                                    "literal": lambda p, a: a["value"]}
# exception type, or a message fragment (for the ValueErrors the readers raise), -> the error kind the Rust side
# names in "expected_error". The first matching entry wins, so fragments must not overlap.
ERROR_KINDS: dict[type[BaseException] | str, str] = {
    "not a HoverAim log": "not_a_log", "truncated header": "truncated_header",
    "unsupported log version": "unsupported_version", "bad line": "bad_line",
    struct.error: "truncated"}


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


def read_osr_case(path: Path, args: dict) -> dict:
    replay = hoveraim.osr.read_osr(path)
    return {"mode": replay.mode, "version": replay.version, "beatmap_md5": replay.beatmap_md5,
            "player": replay.player, "mods": replay.mods, "end_utc": replay.end_utc.isoformat(),
            "end_unix": replay.end_utc.timestamp(), "frames": replay.frames.tolist(), "counts": replay.counts,
            "max_combo": replay.max_combo, "accuracy": replay.accuracy, "song_length_ms": replay.song_length_ms}


def osr_filetime_case(path: Path, args: dict) -> dict:
    out = {}
    for name in args["names"]:
        try:
            out[name] = hoveraim.osr.filetime_from_name(name).isoformat()
        except (IndexError, ValueError):  # no "-", or the part after it is not a number
            out[name] = "bad_file_name"
    return out


def osr_bytes(frames: str, *, md5: str | None = "a" * 32, player: str = "NYASH", counts: tuple[int, int, int, int] = (100, 0, 0, 0),
              max_combo: int = 100, mods: int = 0, end_utc: datetime, data: bytes | None = None) -> bytes:
    """conftest.write_osr's layout, but with the player and the compressed data under the caller's control."""
    if data is None:
        data = lzma.compress(frames.encode(), format=lzma.FORMAT_ALONE)
    c300, c100, c50, miss = counts
    b = bytearray(struct.pack("<Bi", 0, 20261118))
    b += _str(md5) + _str(player) + _str("r" * 32)
    b += struct.pack("<6H", c300, c100, c50, 0, 0, miss)
    b += struct.pack("<iHBi", 1000, max_combo, 0, mods)
    b += _str("") + struct.pack("<q", to_ticks(end_utc))
    b += struct.pack("<i", len(data)) + data + struct.pack("<q", 0)
    return bytes(b)


def gen_osr(directory: Path) -> None:
    play = synth.make_play(length_ms=3000)[1]
    text = frames_text([tuple(row) for row in play.frames.tolist()])
    base = {"frames": text, "end_utc": datetime(2026, 11, 18, 12, 30, 15, 250000, tzinfo=timezone.utc)}
    synth_bytes = osr_bytes(**base, counts=(95, 3, 1, 1), max_combo=80, mods=24)
    files = {
        "synth": synth_bytes,
        "no_hits": osr_bytes(**base, counts=(0, 0, 0, 0)),
        "empty_data": osr_bytes(**base, data=b""),
        "non_ascii_player": osr_bytes(**base, player="Jöhn Smïth"),
        "long_player": osr_bytes(**base, player="p" * 200),  # a 2-byte ULEB128 length
        "absent_md5": osr_bytes(**base, md5=None),  # string flag 0x00
        "truncated": synth_bytes[:1 + 4 + 34 + 4],  # inside the player string
    }
    for name, data in files.items():
        (directory / f"{name}.osr").write_bytes(data)
        write_case("osr", name, reader="osr", input=f"{name}.osr", args={}, oracle="analysis/hoveraim/osr.py:101")
    names = ["a" * 32 + "-133000000000000000.osr", "b" * 32 + "-116444736000000000.osr",
             "c" * 32 + "-132123456789012345.osr", "nodash.osr"]
    write_case("osr", "filetimes", reader="osr_filetime", input=None, args={"names": names},
               oracle="analysis/hoveraim/osr.py:121")


def read_osudb_case(path: Path, args: dict) -> dict[str, list[str]]:
    """md5 -> the .osu path as parts below the db's folder (a Path would carry the machine's separator)."""
    return {md5: list(osu.relative_to(path.parent).parts) for md5, osu in hoveraim.osudb.load_osudb(path).items()}


OSUDB_MAPS = [("a" * 32, "Folder A", "a.osu"), ("", "Empty", "x.osu"), ("b" * 32, "Jöhn's maps", "b [Hard].osu"),
              ("a" * 32, "Folder A2", "a2.osu")]


def osudb_entry(md5: str | None, folder: str | None, osu: str, version: int) -> bytes:
    """One beatmap entry, field by field as osudb.py reads it (the sizes of the numbers depend on the version)."""
    b = b"".join(_str(s) for s in ["a", "a", "t", "t", "c", "d", "audio.mp3"])  # artist, artist U, title, title U, creator, difficulty, audio
    b += _str(md5) + _str(osu)
    b += struct.pack("<B3Hq", 4, 1, 1, 0, 0)  # ranked status, circles, sliders, spinners, last modified
    b += struct.pack("<4B", 9, 4, 5, 8) if version < 20140609 else struct.pack("<4f", 9, 4, 5, 8)  # AR CS HP OD
    b += struct.pack("<d", 1.4)  # slider velocity
    if version >= 20140609:
        stars = struct.pack("<f", 5.0) if version >= 20250107 else struct.pack("<d", 5.0)
        stars_marker = b"\x0c" if version >= 20250107 else b"\x0d"
        for _mode in range(4):  # star ratings per mode: count, then (0x08, mods, 0x0c/0x0d, rating)
            b += struct.pack("<i", 1) + b"\x08" + struct.pack("<i", 0) + stars_marker + stars
    b += struct.pack("<3i", 1000, 1000, 0)  # drain, total, preview
    b += struct.pack("<i", 1) + struct.pack("<dd?", 300.0, 0.0, True)  # timing points: count, 17 bytes each
    b += struct.pack("<3i4BHfB", 1, 1, 0, 9, 9, 9, 9, 0, 0.7, 0)  # beatmap id, set id, thread id, grades, local offset, stack leniency, mode
    b += _str("") + _str("") + struct.pack("<H", 0) + _str("")  # source, tags, online offset, title font
    b += struct.pack("<?q?", False, 0, False) + _str(folder) + struct.pack("<q", 0)  # unplayed, last played, osz2, folder, last checked
    b += struct.pack("<5?", False, False, False, False, False)  # ignore sound/skin, disable storyboard/video, visual override
    if version < 20140609:
        b += struct.pack("<H", 0)
    return b + struct.pack("<iB", 0, 0)  # last modification time, mania scroll speed


def osudb_bytes(maps: list[tuple[str | None, str | None, str]], version: int) -> bytes:
    """A minimal osu!.db of the given version: header, entries, trailing account flags."""
    b = struct.pack("<ii?q", version, 1, True, 0) + _str("NYASH") + struct.pack("<i", len(maps))
    for md5, folder, osu in maps:
        entry = osudb_entry(md5, folder, osu, version)
        b += (struct.pack("<i", len(entry)) if version < 20191106 else b"") + entry  # older files lead each entry with its size
    return b + struct.pack("<i", 0)


def gen_osudb(directory: Path) -> None:
    files = {f"v{version}": osudb_bytes(OSUDB_MAPS, version)
             for version in (20140608, 20191105, 20191106, 20250106, 20250107, 20261118)}
    # a 2-byte ULEB128 length (200-byte folder), then an absent folder (flag 0x00) and an absent md5
    files["long_and_absent"] = osudb_bytes([("c" * 32, "f" * 200, "c.osu"), ("d" * 32, None, "d.osu"),
                                            (None, "G", "g.osu")], 20261118)
    files["truncated"] = files["v20261118"][:-8]  # inside the last entry's flags
    for name, data in files.items():
        (directory / f"{name}.db").write_bytes(data)
        write_case("osudb", name, reader="osudb", input=f"{name}.db", args={}, oracle="analysis/hoveraim/osudb.py:38")


def beatmap_json(bm) -> dict:
    return {"objects": [{"time_ms": o.time_ms, "x": o.x, "y": o.y, "kind": o.kind} for o in bm.objects],
            "cs": bm.cs, "od": bm.od}


def read_beatmap_case(path: Path, args: dict) -> dict:
    try:
        bm = hoveraim.beatmap.parse_osu(path)
    except ValueError as exc:  # float()/int() on a bad number; the message names the number, not a kind
        raise ValueError(f"{path}: bad line ({exc})") from exc
    out = {**beatmap_json(bm), "title": bm.title, "version": bm.version, "radius_osupx": bm.radius_osupx,
           "mods": {str(mods): beatmap_json(hoveraim.beatmap.apply_mods(bm, mods)) for mods in (0, 2, 16, 18)}}
    if "speed_of" in args:
        out["speed_of"] = [hoveraim.beatmap.speed_of(mods) for mods in args["speed_of"]]
    return out


BEATMAP_BASIC = """osu file format v14

// a comment before any section
[General]
AudioFilename: a.mp3

[Metadata]
Title:Jöhn's Song
  Version: Hard 
   
[Difficulty]
HPDrainRate:5
CircleSize: 4.2
OverallDifficulty:8

[Events]
//Background and Video events
0,0,"bg.jpg",0,0

[HitObjects]
256,192,3000,5,0
64,96,1000,1,0
10,20,1000,1,0
  100.5,-8.5e1,1500,2,0,B|200:200|300:100,1,150
// a comment between objects

256,192,2000,12,0,4000
1,2,3
300,50,2500,128,0,2800:0:0:0:0:
70,80,3500,6,0
5,6,4000,1
"""


def gen_beatmap(directory: Path) -> None:
    basic = BEATMAP_BASIC.encode()
    bom = b"\xef\xbb\xbf"  # Python keeps the BOM, so a first line "[Metadata]" is no section header
    files = {
        "basic": basic,
        "crlf": basic.replace(b"\n", b"\r\n"),
        "bom": bom + b"[Metadata]\nTitle:Lost\n[Difficulty]\nCircleSize:3\n[HitObjects]\n1,2,3,1\n",
        "invalid_utf8": b"[Metadata]\nTitle:T\xff\xfeX\n[HitObjects]\n1,2,3,1\n",
        "defaults": b"[HitObjects]\n10,20,30,1\n",
        "empty": b"",
        "bad_number": b"[Difficulty]\nCircleSize:abc\n",
        "bad_type": b"[HitObjects]\n1,2,3,1.5\n",
    }
    for name, data in files.items():
        (directory / f"{name}.osu").write_bytes(data)
        args = {"speed_of": [0, 64, 256, 320, 512]} if name == "basic" else {}
        write_case("beatmap", name, reader="beatmap", input=f"{name}.osu", args=args,
                   oracle="analysis/hoveraim/beatmap.py:38")


def tosu_message(state: int, live: float = 0.0, *, mods: int = 0, rate: float = 1.0, failed: bool = False,
                 paused: bool = False, results: bool = False) -> dict:
    """A tosu v2 websocket message with the fields recorder.reduce_message reads."""
    msg = {"state": {"number": state}, "beatmap": {"checksum": "a" * 32, "time": {"live": live}},
           "play": {"mods": {"number": mods, "rate": rate}, "failed": failed, "mode": {"number": 0},
                    "playerName": "Jöhn Smïth"},
           "game": {"paused": paused}}
    if results:
        msg["play"].update({"hits": {"300": 95, "100": 3, "50": 1, "0": 1}, "accuracy": 97.5,
                            "unstableRate": 1e-05 + 88.25, "combo": {"max": 80}})
    return msg


def tosu_rows() -> list[dict]:
    """reduce_message rows of two plays; the second straddles 2026-12-24 00:00 UTC."""
    def at(*stamp: int) -> float:
        return datetime(*stamp, tzinfo=timezone.utc).timestamp()

    rows = []

    def play(start: float, states: list[tuple[int, int]], **mods) -> None:
        t = start
        for state, count in states:
            for i in range(count):
                msg = tosu_message(state, live=1000 + 100.0 * i if state == 2 else 0.0, results=state == 7,
                                   failed=state == 2 and i > 30 and "failed" in mods,
                                   paused=state == 2 and i == 5, mods=mods.get("mods", 0), rate=mods.get("rate", 1.0))
                rows.append(hoveraim.recorder.reduce_message(msg, t))
                t += 0.1

    play(at(2026, 12, 23, 12), [(0, 3), (2, 40), (7, 5), (0, 1)])
    play(at(2026, 12, 23, 23, 59, 58), [(0, 1), (2, 40), (7, 2), (0, 1)], mods=64, rate=1.5, failed=True)
    return rows


def play_rows_written_case(directory: Path, args: dict) -> dict[str, list[dict]]:
    """Feed the rows to a real PlayWriter in a temp folder; file name -> its rows, parsed."""
    with tempfile.TemporaryDirectory() as folder:
        write_play_rows(args["rows_in"], Path(folder))
        return {path.name: [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
                for path in sorted(Path(folder).glob("tosu-*.jsonl"))}


def play_rows_line_case(directory: Path, args: dict) -> str:
    """The exact text PlayWriter writes for one row."""
    with tempfile.TemporaryDirectory() as folder:
        write_play_rows([args["row"]], Path(folder))
        return next(Path(folder).glob("tosu-*.jsonl")).read_text(encoding="utf-8")


def write_play_rows(rows: list[dict], directory: Path) -> None:
    writer = hoveraim.recorder.PlayWriter(directory)
    for row in rows:
        writer.write(row)
    writer.close()


def play_rows_read_case(path: Path, args: dict) -> list[dict]:
    """The loop of tosu.read_tosu_plays that turns lines into rows."""
    rows = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            rows.append(json.loads(line))
        except ValueError:
            continue
    return rows


def gen_play_rows(directory: Path) -> None:
    rows = tosu_rows()
    written = directory / "written"
    shutil.rmtree(written, ignore_errors=True)  # a leftover day file from an older run would go unchecked
    write_play_rows(rows, written)
    write_case("play_rows", "written", reader="play_rows_written", input=None, args={"rows_in": rows},
               oracle="analysis/hoveraim/recorder.py:71")
    odd = hoveraim.recorder.reduce_message(tosu_message(2, 1500.0), 1798027200.5)
    odd["player"] = "a\u2028\u0085é😀\"\\\n\u007f\u0001"  # separators Python's splitlines() cuts at, a BMP and a non-BMP letter, escapes, DEL and a control character
    write_case("play_rows", "ascii_line", reader="play_rows_line", input=None, args={"row": odd},
               oracle="analysis/hoveraim/recorder.py:85")
    lines = (sorted(written.glob("tosu-*.jsonl"))[0]).read_text(encoding="utf-8").splitlines(keepends=True)
    junk = "".join(lines[:5]) + "not json\n" + "".join(lines[5:]) + lines[-1][:30]  # ends in a cut-off row
    (directory / "junk.jsonl").write_text(junk, encoding="utf-8")
    write_case("play_rows", "junk", reader="play_rows_read", input="junk.jsonl", args={},
               oracle="analysis/hoveraim/tosu.py:109")


def settings_env(folder: str, source: Path) -> dict[str, str]:
    """An environment whose data folder holds a copy of `source` as settings.json (a linux one: the layout is the same)."""
    settings = Path(folder) / "hoveraim" / "settings.json"
    settings.parent.mkdir(parents=True)
    shutil.copyfile(source, settings)
    return {"XDG_DATA_HOME": folder}


def tool_settings_case(path: Path, args: dict) -> dict:
    """What the readers of settings.json make of a file: the dict and the three values read from it."""
    with tempfile.TemporaryDirectory() as folder:
        env = settings_env(folder, path)
        s = hoveraim.paths.load_settings(env, "linux")
        return {"settings": s, "max_logs": hoveraim.logclean.max_logs(s),
                "osu_dir": hoveraim.paths.remembered_osu_value(env, "linux"),
                "auto_update_off": s.get("auto_update") is False}


def tool_settings_update_case(path: Path, args: dict) -> str:
    """The text update_settings writes over a copy of the file."""
    with tempfile.TemporaryDirectory() as folder:
        env = settings_env(folder, path)
        written = hoveraim.paths.update_settings(env, "linux", **args["values"])
        return written.read_text(encoding="utf-8")


def gen_tool_settings(directory: Path) -> None:
    good = {"osu_dir": "/games/Jöhn Smïth/osu!", "max_logs": 5, "auto_update": False,
            "last_apply": {"preset": "balanced", "when": "2026-12-27T09:00:00", "fit": "fits/fit-1.json"},
            "other": [1, {"x": "Jöhn", "tab": "a\tb\u007f\u0001"}], "empty": {}, "none": []}
    text = json.dumps(good, indent=2, ensure_ascii=False)
    files = {"good": text, "bom": "\ufeff" + text, "list": "[1]", "broken": "{not json",
             "float_max": json.dumps({"max_logs": 5.0}), "bool_max": json.dumps({"max_logs": True}),
             "blank_osu": json.dumps({"osu_dir": "  "})}
    for name, content in files.items():
        (directory / f"{name}.in").write_text(content, encoding="utf-8")
        write_case("tool_settings", name, reader="tool_settings", input=f"{name}.in", args={},
                   oracle="analysis/hoveraim/paths.py:203")
    write_case("tool_settings", "update", reader="tool_settings_update", input="good.in",
               args={"values": {"last_apply": None, "osu_dir": "/games/osu!"}}, oracle="analysis/hoveraim/paths.py:224")


def paths_case(path: Path, args: dict) -> list[dict]:
    """Every folder rule of paths.py for each case's explicit env and platform (never the real environment)."""
    out = []
    for case in args["cases"]:
        env, platform = case["env"], case["platform"]
        out.append({**case,
                    "data_dir": str(hoveraim.paths.data_dir(env, platform)),
                    "otd_config_dir": str(hoveraim.paths.otd_config_dir(env, platform)),
                    "otd_settings": str(hoveraim.paths.otd_settings(env, platform)),
                    "otd_plugin_dir": str(hoveraim.paths.otd_plugin_dir(env, platform)),
                    "settings_path": str(hoveraim.paths.settings_path(env, platform))})
    return out


def gen_paths(directory: Path) -> None:
    user_linux, user_win = "/home/Jöhn Smïth", "C:\\Users\\Jöhn Smïth"
    cases = [
        {"name": "linux_no_xdg", "platform": "linux", "env": {"HOME": user_linux}},
        {"name": "linux_absolute_xdg", "platform": "linux",
         "env": {"HOME": user_linux, "XDG_DATA_HOME": "/srv/Jöhn data", "XDG_CONFIG_HOME": "/srv/Jöhn config"}},
        {"name": "linux_relative_xdg", "platform": "linux",
         "env": {"HOME": user_linux, "XDG_DATA_HOME": "data", "XDG_CONFIG_HOME": "config"}},
        {"name": "linux_empty_xdg", "platform": "linux",
         "env": {"HOME": user_linux, "XDG_DATA_HOME": "", "XDG_CONFIG_HOME": ""}},
        {"name": "win32_localappdata", "platform": "win32",
         "env": {"LOCALAPPDATA": user_win + "\\AppData\\Local"}},
        {"name": "win32_userprofile_only", "platform": "win32", "env": {"USERPROFILE": user_win}},
    ]
    write_case("paths", "cases", reader="paths", input=None, args={"cases": cases},
               oracle="analysis/hoveraim/paths.py:43")


def gen_install_state(directory: Path) -> None:
    state = {"plugins": "/home/Jöhn Smïth/.config/OpenTabletDriver/Plugins", "tool": True, "version": "0.2.5"}
    sh = ('{\n  "plugins": "/home/Jöhn Smïth/.config/OpenTabletDriver/Plugins",\n  "tool": true,\n'
          '  "version": "0.2.5"\n}\n')
    ps = ('{\n    "plugins":  "C:\\\\Users\\\\Jöhn Smïth\\\\AppData\\\\Roaming\\\\OpenTabletDriver\\\\Plugins",\n'
          '    "tool":  true,\n    "version":  "0.2.5"\n}\n')
    for name, text, plugins, oracle in (
            ("sh", sh, state["plugins"], "packaging/setup/hoveraim-setup.sh:137"),
            ("ps", ps, "C:\\Users\\Jöhn Smïth\\AppData\\Roaming\\OpenTabletDriver\\Plugins",
             "packaging/setup/hoveraim-setup.ps1:144")):
        (directory / f"{name}.in").write_text(text, encoding="utf-8", newline="")
        write_case("install_state", name, reader="literal", input=f"{name}.in",
                   args={"value": {**state, "plugins": plugins}}, oracle=oracle)


def fit_summary(fit: dict) -> dict:
    """One loaded fit as the Rust side holds it: plays, presets and notes normalised by history.py's own helpers."""
    notes = hoveraim.history.preset_notes(fit)
    presets = {name: None if params is None else {"params": params, "metrics": metrics, "notes": notes[name]}
               for name, (params, metrics) in hoveraim.history.as_presets(fit).items()}
    return {"file": Path(fit["path"]).name, "when": datetime.fromisoformat(fit["when"]).isoformat(),
            "version": fit.get("version"), "plays": hoveraim.history.play_entries(fit), "presets": presets,
            "input_key": fit.get("input_key"), "timings": fit.get("timings")}


def history_load_case(directory: Path, args: dict) -> dict:
    fits = hoveraim.history.load_fits(directory)
    latest = hoveraim.history.latest_presets(fits)
    return {"fits": [fit_summary(fit) for fit in fits],
            "latest": {name: Path(fit["path"]).name for name, (_, _, _, fit) in latest.items()},
            "labels": [hoveraim.history.when_label(fit) for fit in fits]}


def save_fit_from(folder: Path, args: dict, report: Path | None) -> Path:
    """history.save_fit on a case's args (a null metric goes in as NaN, as tune passes it), with a fixed version."""
    presets, notes = {}, {}
    for name, preset in args["presets"].items():
        if preset is None:
            presets[name] = (None, {})
        else:
            metrics = {k: math.nan if v is None else v for k, v in preset["metrics"].items()}
            presets[name], notes[name] = (preset["params"], metrics), preset["notes"]
    with mock.patch.object(hoveraim.history, "fit_version", lambda: "0.2.5"):
        return hoveraim.history.save_fit(folder, presets, args["plays"], report, datetime.fromisoformat(args["when"]),
                                         args.get("timings"), notes, args.get("input_key"))


def history_save_case(report: Path, args: dict) -> dict:
    """The file save_fit writes (name, parsed, exact text) and the copy of the report next to it."""
    with tempfile.TemporaryDirectory() as folder:
        path = save_fit_from(Path(folder), args, report)
        text = path.read_bytes().decode("utf-8")
        return {"file_name": path.name, "doc": json.loads(text), "text": text,
                "html": path.with_suffix(".html").read_text(encoding="utf-8")}


HISTORY_FULL = {
    "when": "2026-12-24T09:00:00", "plays": [{"key": "a.osr", "logs": ["1.haim", "2.haim"]},
                                            {"key": "tosu:Jöhn Smïth@1", "logs": []}],
    "presets": {
        "responsive": {"params": {"ShakeSmoothingHz": 4.5, "SpeedRelease": 1e-05, "BrakingWeight": 0.0001,
                                  "StreamSteadiness": 123456789012345680.0, "PredictionMs": 1e+21, "Offset": -0.0,
                                  "Tiny": 5e-324, "Edge": 1e+16, "Below": 9999999999999998.0, "Count": 3,
                                  "Big": 12345678901234567890, "Name": "Jöhn \"S\"\u007f\t"},
                       "metrics": {"lag_fast_ms": 1.25, "stop_error_osupx": None, "plays": 2.0},
                       "notes": ["braking is off: too few stops", "Jöhn's note"]},
        "balanced": {"params": {"ShakeSmoothingHz": 7.0, "Empty": {}, "List": [], "Nested": [1, [2.5], {"a": None}]},
                     "metrics": {}, "notes": []},
        "stable": {"params": {"ShakeSmoothingHz": 10.0}, "metrics": {"lag_fast_ms": 3.0}, "notes": []}},
    "input_key": "key-1", "timings": [{"phase": "fit", "seconds": 1.5, "passes": 40}, {"phase": "plays", "seconds": 0.25}]}
HISTORY_PARTIAL = {
    "when": "2026-12-25T10:30:00", "plays": [{"key": "tosu:x@1", "logs": []}],
    "presets": {"responsive": None, "balanced": {"params": {"ShakeSmoothingHz": 8.5}, "metrics": {"lag_fast_ms": 2.0},
                                                 "notes": []}}}
HISTORY_OLD = {"when": "2026-12-20T08:15:30", "version": "0.1.0", "plays": ["old.osr", "tosu:y@2"],
               "presets": {"balanced": {"params": {"ShakeSmoothingHz": 6.0}, "metrics": {"lag_fast_ms": 12}}},
               "habit_curve": [1, 2, 3]}


def gen_history(directory: Path) -> None:
    """Real save_fit runs make the fits; the old, broken and odd ones are written by hand."""
    fits = directory / "fits"
    shutil.rmtree(fits, ignore_errors=True)  # a leftover fit from an older run would go unchecked
    report = directory / "report.html"
    report.write_text("<html><body>Jöhn Smïth's report</body></html>\n", encoding="utf-8")
    save_fit_from(fits, HISTORY_FULL, report)
    save_fit_from(fits, {**HISTORY_FULL, "input_key": None, "timings": None}, None)  # the same second: "-2"
    save_fit_from(fits, HISTORY_PARTIAL, None)
    (fits / "old.json").write_text(json.dumps(HISTORY_OLD, indent=2), encoding="utf-8")
    (fits / "broken.json").write_text("{not json", encoding="utf-8")
    (fits / "no_when.json").write_text('{"presets": {}}', encoding="utf-8")
    (fits / "presets_list.json").write_text('{"when": "2026-12-26T00:00:00", "presets": []}', encoding="utf-8")
    write_case("history", "load", reader="history_load", input="fits", args={}, oracle="analysis/hoveraim/history.py:158")
    write_case("history", "save", reader="history_save", input="report.html", args=HISTORY_FULL,
               oracle="analysis/hoveraim/history.py:126")


def sim_run_case(path: Path, args: dict) -> dict:
    """What Python's SimServer returns for the log with these params and window, as t/x/y columns."""
    sim = hoveraim.sim.find_sim()
    if sim is None:
        raise RuntimeError("no simulator built: dotnet build src/HoverAim.Sim -c Release")
    with tempfile.TemporaryDirectory() as out_dir:
        server = hoveraim.sim.SimServer(sim, Path(out_dir))
        try:
            t, xy = server.run(path, args["params"], args["from"], args["to"])
        finally:
            server.close()
    return {"t": t, "x": xy[:, 0], "y": xy[:, 1]}


# case name -> (params, window start and end in seconds after the first sample)
SIM_RUN_CASES = {
    "defaults_window": ({}, 0.5, 1.5),
    "streamy_window": ({"ShakeSmoothingHz": 4, "SpeedRelease": 0.5, "BrakingWeight": 1.5, "StreamSteadiness": 0.8,
                        "PredictionEnabled": True, "PredictionMs": 4, "GapResetMs": 40}, 0.2, 0.7),
}


def gen_sim_run(directory: Path) -> None:
    raw = synth.make_play(length_ms=1000)[0].raw
    records = haim_records(raw)
    write_haim(directory / "play.haim", records, {**HAIM_HEADER, "StartUtcTicks": records[0][0]})
    first = float(raw["t"][0])
    for name, (params, start, end) in SIM_RUN_CASES.items():
        write_case("sim_run", name, reader="sim_run", input="play.haim",
                   args={"params": params, "from": first + start, "to": first + end},
                   oracle="analysis/hoveraim/sim.py:143")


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
            # the readers prefix their messages with "{path}: "; match the rest so a path cannot hit a fragment
            if key in str(exc).split(": ", 1)[-1]:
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
        if case["reader"] == "sim_run" and hoveraim.sim.find_sim() is None:
            print(f"{label}: no simulator built, skipped", file=sys.stderr)
            continue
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
