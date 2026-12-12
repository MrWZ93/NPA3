"""Import boundaries for the headless algorithms and temporary GUI aliases."""
from pathlib import Path
import subprocess
import sys


def test_hmm_and_psd_work_without_gui():
    code = """
import sys
sys.modules['PyQt6'] = None
sys.modules['gui'] = None
from core.analysis.hmm import HMMStateAnalyzer
from core.analysis.psd import compute_psd

samples = [0.] * 8 + [1.] * 8
params = HMMStateAnalyzer.auto_guess_parameters(samples)
assert HMMStateAnalyzer.decode_states(samples, params)['total_points'] == 16
assert compute_psd(samples, 1000, 8)[2] == 3
"""
    subprocess.run([sys.executable, "-c", code], cwd=Path(__file__).resolve().parents[1], check=True)


def test_legacy_analysis_exports_are_core_objects():
    from core.analysis import hmm, psd
    from gui.components.histogram.state_label import hmm_engine
    from gui.components.psd_analyzer import psd_core
    from gui.styles import STATE_LABEL_PALETTE

    assert hmm_engine.HMMStateAnalyzer is hmm.HMMStateAnalyzer
    assert hmm.HMMStateAnalyzer.COLOR_PALETTE is STATE_LABEL_PALETTE
    for name in ("BLOCK_SAMPLES", "WINDOWS", "PSDCancelled", "segment_count",
                 "default_nperseg", "compute_psd", "band_rms", "unit_from_channel_name"):
        assert getattr(psd_core, name) is getattr(psd, name)
