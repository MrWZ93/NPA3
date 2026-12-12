"""Exercise the Bash launcher from outside a temporary repository."""
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest


@pytest.mark.skipif(not shutil.which("bash"), reason="requires Bash")
@pytest.mark.parametrize("flags", [[], ["--synthetic"]], ids=["default", "synthetic"])
def test_multiple_paths_and_pytest_options(tmp_path, flags):
    root = tmp_path / "sample repo"
    tests = root / "tests"
    tests.mkdir(parents=True)
    script = root / "scripts" / "run_tests.sh"
    script.parent.mkdir()
    shutil.copyfile(Path(__file__).resolve().parents[1] / "scripts" / script.name, script)
    (tests / "test_a.py").write_text("def test_keep_a(): pass\ndef test_drop(): assert False\n")
    (tests / "test_b.py").write_text("def test_keep_b(): pass\ndef test_keep_other(): assert False\n")
    third = tests / "test_c.py"
    third.write_text("def test_keep_c(): pass\n")

    result = subprocess.run(
        ["bash", str(script), *flags, "tests/test_a.py", "tests/test_b.py::test_keep_b",
         str(third), "-k", "keep", "-q"],
        cwd=tmp_path, env={**os.environ, "PYTHON": sys.executable},
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=30,
    )
    assert result.returncode == 0, result.stdout
    assert "3 passed, 1 deselected" in result.stdout
