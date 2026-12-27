from hoveraim import cli, fit, menu, report, settings
from hoveraim.settings import LAG_KEYS, SLIDER_KEYS, SLIDER_LABELS, STEADY_KEYS

EXTRA_METRICS = ("jitter_stream_mm", "stream_shape_mm", "jump_overshoot_mm")


def test_slider_tables_follow_slider_keys():
    for table in (settings.PRESET_ROWS, settings.APPLY_ROWS, settings.REPORT_SLIDERS):
        assert tuple(row[0] for row in table) == SLIDER_KEYS
    assert tuple(settings.SEARCH) == SLIDER_KEYS
    assert tuple(SLIDER_LABELS) == SLIDER_KEYS


def test_metric_tables_name_known_metrics():
    known = set(LAG_KEYS + STEADY_KEYS + EXTRA_METRICS)
    assert {row[0] for row in settings.METRIC_ROWS} <= known
    assert {row[0] for row in settings.REPORT_METRICS} <= known
    assert {row[0] for row in settings.REPORT_LAG_LABELS} == set(LAG_KEYS)


def test_preset_order_is_the_presets():
    assert sorted(settings.PRESET_ORDER) == sorted(settings.PRESETS)
    assert set(settings.PRESET_NOTE) == set(settings.PRESETS)


def test_old_names_are_the_settings_objects():
    for name in ("BASE_DEFAULTS", "SEARCH", "PASSTHROUGH", "LAG_KEYS", "STEADY_KEYS"):
        assert getattr(fit, name) is getattr(settings, name)
    for name in ("PRESET_ROWS", "METRIC_ROWS", "APPLY_ROWS"):
        assert getattr(cli, name) is getattr(settings, name)
    assert report.SLIDERS is settings.REPORT_SLIDERS
    assert report.METRICS is settings.REPORT_METRICS
    assert report.PRESET_NOTE is settings.PRESET_NOTE
    assert report.LAG_KEYS is settings.REPORT_LAG_LABELS
    assert menu.PRESET_ORDER is settings.PRESET_ORDER
