"""Minimal .osu parser: title, difficulty name, circle size, OD and hit object positions/times."""
from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path

MOD_EZ = 2
MOD_HR = 16
MOD_DT = 64
MOD_HT = 256
MOD_NC = 512


@dataclass(frozen=True)
class HitObject:
    time_ms: float
    x: float
    y: float
    kind: str  # "circle" | "slider"


@dataclass(frozen=True)
class Beatmap:
    objects: list[HitObject]
    cs: float
    title: str = ""
    version: str = ""
    od: float = 5.0

    @property
    def radius_osupx(self) -> float:
        return 54.4 - 4.48 * self.cs


def parse_osu(path: Path | str) -> Beatmap:
    section = ""
    cs = 5.0
    od = 5.0
    title = version = ""
    objects: list[HitObject] = []
    for line in Path(path).read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line or line.startswith("//"):
            continue
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1]
            continue
        if section == "Difficulty" and line.startswith("CircleSize"):
            cs = float(line.split(":", 1)[1])
        elif section == "Difficulty" and line.startswith("OverallDifficulty"):
            od = float(line.split(":", 1)[1])
        elif section == "Metadata" and line.startswith("Title:"):
            title = line.split(":", 1)[1].strip()
        elif section == "Metadata" and line.startswith("Version:"):
            version = line.split(":", 1)[1].strip()
        elif section == "HitObjects":
            parts = line.split(",")
            if len(parts) < 4:
                continue
            x, y, t, typ = float(parts[0]), float(parts[1]), float(parts[2]), int(parts[3])
            if typ & 1:
                objects.append(HitObject(t, x, y, "circle"))
            elif typ & 2:
                objects.append(HitObject(t, x, y, "slider"))
            # spinners (8) and mania holds are dropped
    objects.sort(key=lambda o: o.time_ms)
    return Beatmap(objects, cs, title, version, od)


def apply_mods(bm: Beatmap, mods: int) -> Beatmap:
    cs, od = bm.cs, bm.od
    objs = bm.objects
    if mods & MOD_HR:
        cs = min(cs * 1.3, 10.0)
        od = min(od * 1.4, 10.0)
        objs = [replace(o, y=384 - o.y) for o in objs]
    if mods & MOD_EZ:
        cs = cs * 0.5
        od = od * 0.5
    return replace(bm, objects=objs, cs=cs, od=od)


def speed_of(mods: int) -> float:
    if mods & (MOD_DT | MOD_NC):
        return 1.5
    if mods & MOD_HT:
        return 0.75
    return 1.0
