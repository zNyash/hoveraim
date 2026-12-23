import pytest

from hoveraim.osudb import load_osudb


def test_osudb_finds_known_md5(osu_dir):
    db = osu_dir / "osu!.db"
    if not db.is_file():
        pytest.skip("no osu!.db on this machine")
    maps = load_osudb(db)
    assert len(maps) > 100
    p = maps["6a4c5d545354e4c3fecabec586a18711"]
    assert p.suffix == ".osu" and p.is_file()
