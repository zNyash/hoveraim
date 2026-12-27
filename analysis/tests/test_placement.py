import subprocess
import sys

import pytest

NAMES = """MIN_SPOT_JUMPS MIN_MOVE_MM NOISE_SE MAX_MOVE_MM SAME_AREA_MM MIN_PLACEMENT_PLAYS _same_area area_label
_playfield_in_area spot_errors _side _side_difference FINE MAPS_NOTE _r1 _turn _halves keep_on_tablet _step placement
placement_check""".split()


@pytest.mark.parametrize("name", NAMES)
def test_placement_lives_in_its_module(name):
    from hoveraim import placement, report_data
    assert getattr(report_data, name) is getattr(placement, name)
    if callable(getattr(placement, name)):
        assert getattr(placement, name).__module__ == "hoveraim.placement"


def test_placement_imports_nothing_from_report_data():
    code = "import sys, hoveraim.placement\nprint('LOADED:' + str('hoveraim.report_data' in sys.modules))\n"
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True).stdout
    assert out.strip().splitlines()[-1] == "LOADED:False"
