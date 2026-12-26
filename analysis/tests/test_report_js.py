import shutil
import subprocess
from pathlib import Path

import pytest

import hoveraim

node = shutil.which("node")


@pytest.mark.skipif(node is None, reason="node not installed")
def test_report_js_checks_and_unit_tests_pass():
    js = Path(hoveraim.__file__).parent / "report_assets" / "report.js"
    subprocess.run([node, "--check", str(js)], check=True)
    subprocess.run([node, "--test", str(Path(__file__).parent / "js" / "report.test.mjs")], check=True)
