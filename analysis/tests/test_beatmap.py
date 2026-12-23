import pytest

from hoveraim.beatmap import MOD_DT, MOD_HR, MOD_HT, MOD_NC, apply_mods, parse_osu, speed_of

OSU = """osu file format v14

[General]
Mode: 0

[Difficulty]
HPDrainRate:5
CircleSize:4
OverallDifficulty:8
ApproachRate:9

[HitObjects]
256,100,1000,1,0,0:0:0:0:
100,200,1500,2,0,B|200:200,1,100
256,192,3000,12,0,4000,0:0:0:0:
"""


@pytest.fixture
def osu_file(tmp_path):
    p = tmp_path / "map.osu"
    p.write_text(OSU)
    return p


def test_parse_osu_objects_and_cs(osu_file):
    bm = parse_osu(osu_file)
    assert [o.kind for o in bm.objects] == ["circle", "slider"]
    assert (bm.objects[0].x, bm.objects[0].y, bm.objects[0].time_ms) == (256, 100, 1000)
    assert bm.cs == 4
    assert bm.radius_osupx == pytest.approx(36.48)


def test_apply_mods_hr_flips_y(osu_file):
    bm = apply_mods(parse_osu(osu_file), MOD_HR)
    assert bm.objects[0].y == 284
    assert bm.cs == pytest.approx(5.2)


def test_speed_of():
    assert speed_of(MOD_DT) == 1.5
    assert speed_of(MOD_DT | MOD_NC) == 1.5
    assert speed_of(MOD_HT) == 0.75
    assert speed_of(0) == 1.0
