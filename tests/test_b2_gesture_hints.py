"""Persistent analysis gesture hints share styling and describe their selection."""
import pytest
from PyQt6.QtWidgets import QApplication, QLabel


@pytest.fixture(scope='module')
def app():
    return QApplication.instance() or QApplication([])


@pytest.mark.parametrize('kind, names', [
    ('histogram', ['full_data_gesture_hint', 'highlighted_gesture_hint']),
    ('psd', ['trace_gesture_hint', 'psd_gesture_hint']),
    ('fitter', ['raw_data_gesture_hint']),
])
def test_analysis_gesture_hints(app, kind, names):
    if kind == 'histogram':
        from gui.components.histogram.histogram_dialog import HistogramDialog
        dialog = HistogramDialog()
    elif kind == 'psd':
        from gui.components.psd_analyzer.psd_analyzer_dialog import PSDAnalyzerDialog
        dialog = PSDAnalyzerDialog()
    else:
        from gui.components.fitter_dialog.simple_fitter import SimpleFitterDialog
        dialog = SimpleFitterDialog()
    try:
        for name in names:
            hint = dialog.findChild(QLabel, name)
            assert hint is not None, name
            assert 'Shift+drag:' in hint.text()
            assert 'Right-drag: zoom' in hint.text()
            assert 'Double-click: reset' in hint.text()
            assert hint.text().isascii()
            assert not hint.isHidden()
            from gui.styles import GESTURE_HINT_STYLE
            assert hint.styleSheet() == GESTURE_HINT_STYLE
        if kind == 'histogram':
            assert 'Drag line: move cursor' in dialog.findChild(QLabel, names[1]).text()
    finally:
        dialog.close()
