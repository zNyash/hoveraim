import json
import re
from pathlib import Path

import numpy as np

import hoveraim
from hoveraim.analyze import AnalysisResult, Play
from hoveraim.metrics import Movement
from hoveraim.report import presets_section, report_html, write_report

EVIL = "</script><img src=x onerror=alert(1)>"


def _blob(html: str) -> dict:
    m = re.search(r'<script type="application/json" id="hoveraim-data">(.*?)</script>', html, re.S)
    assert m, "no data blob"
    return json.loads(m.group(1))


def _play(name):
    from test_report_data import _synced_play
    return _synced_play(name)


def test_report_escapes_map_names(tmp_path):
    res = AnalysisResult()
    p = _play(EVIL)
    res.plays = [p]
    bad = _play(EVIL)
    bad.sync.ok = False
    res.plays.append(bad)
    res.skip("sync", f"{EVIL}: sync failed")
    res.movements = [Movement(1, "jump", 200.0, 20.0, 0.0, 300.0, 3.0, 1.0, 0.0, 0.0, play=0)]
    html = write_report(res, tmp_path / "r.html").read_text()
    assert "<img src=x" not in html and "</script><img" not in html
    assert _blob(html)["maps"] == [EVIL]
    assert "&lt;img src=x" in html  # the Details list shows it as text


def test_report_has_all_sections_and_the_data():
    html = report_html(AnalysisResult())
    for sid in ("aim", "circle", "sideways", "pen", "hand", "details"):
        assert f'id="{sid}"' in html
    assert 'id="presets"' not in html
    assert "No jumps measured yet." in html
    assert _blob(html)["answers"]["aim"] == "No jumps measured yet."


def test_nav_starts_with_summary_back_to_the_top():
    from test_cli import _presets
    for html in (report_html(AnalysisResult()), report_html(AnalysisResult(), presets_section({}, _presets()))):
        nav = re.search(r'<nav class="sections"[^>]*>(.*?)</nav>', html, re.S).group(1)
        hrefs = re.findall(r'href="#([^"]+)"', nav)
        assert hrefs[0] == "top" and ">Summary</a>" in nav.split("</a>")[0] + "</a>"
        assert 'id="top"' in html


def test_report_with_presets_has_the_presets_section():
    from test_cli import _presets
    html = report_html(AnalysisResult(), presets_section({}, _presets()))
    assert 'id="presets"' in html and 'href="#presets"' in html
    assert "type these into OTD" in html and "More numbers" in html


def test_report_is_offline():
    html = report_html(AnalysisResult())
    for bad in ('src="http', "src='http", 'href="http', "@import", "url(http", "<link"):
        assert bad not in html
    assert "@font-face" in html and "data:font/woff2;base64," in html


def test_report_size_budget():
    rng = np.random.default_rng(0)
    res = AnalysisResult()
    kinds = ["jump", "stream", "spaced_stream", "other", "slider"]
    for i in range(60_000):
        a, c = rng.normal(0, 8, 2)
        res.movements.append(Movement(1, kinds[i % 5], float(rng.uniform(30, 500)), 1.0, 1.0,
                                      float(rng.uniform(80, 400)), float(a), float(c), 0.0, 0.0,
                                      hover=float(rng.integers(20, 32)), err_osu_x=float(a), err_osu_y=float(c),
                                      radius_osupx=30.0, play=0))
    html = report_html(res)
    assert len(html.encode()) < 2_000_000
    assert html == report_html(res)


def test_assets_ship_with_package():
    from importlib.resources import files
    for n in ("report.css", "report.js", "figtree-latin-wght-normal.woff2", "OFL.txt"):
        assert files("hoveraim").joinpath("report_assets", n).is_file()


def test_pyinstaller_spec_lists_report_assets():
    repo = Path(hoveraim.__file__).resolve().parents[2]
    assert "report_assets" in (repo / "packaging" / "hoveraim.spec").read_text()


def test_progress_still_has_its_css_and_png():
    from hoveraim.progress import CSS, _png  # noqa: F401
    assert "body" in CSS


def test_preset_cards_show_their_notes():
    from test_cli import _presets
    notes = {"balanced": ["Braking off: it improved landing by only 0.1% (needs 2%)."], "stable": ["<b>x</b>"]}
    html = presets_section({}, _presets(), notes=notes)
    assert "Braking off: it improved landing by only 0.1% (needs 2%)." in html
    assert "<b>x</b>" not in html and "&lt;b&gt;x&lt;/b&gt;" in html


def test_page_carries_spots_placement_and_the_tablet_views(tmp_path):
    from test_report_data import PLAYS, _rows, _synced_play
    res = AnalysisResult()
    res.plays = [_synced_play("a")] * PLAYS
    res.movements = _rows(-1.0, -0.2, 0.0)
    html = write_report(res, tmp_path / "r.html").read_text()
    t = _blob(html)["tablet"][0]
    assert len(t["spots"]) == 3 and t["placement"]["words"].startswith("Move your area")
    assert t["suggested"]["x"] == t["placement"]["x"]
    for label in ("Where your hand goes", "Aim by spot", "Suggested area"):
        assert label in html
