"""Golden outputs captured before B2; metadata time is fixed for byte comparisons."""
import json
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace as NS

import numpy as np
import pytest
from PyQt6.QtWidgets import QApplication

GOLDEN = Path(__file__).parent / 'fixtures' / 'b2_outputs.json'


class FixedDate(datetime):
    @classmethod
    def now(cls):
        return cls(2026, 12, 11, 12, 0, 0)


def outputs(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    from gui.components.histogram import export_tools as hist
    from gui.components.psd_analyzer import psd_worker as psd
    from gui.components.histogram.state_label.exporter import StateLabelExporter
    from gui.styles import StyleSheets
    monkeypatch.setattr(hist, 'datetime', FixedDate)
    monkeypatch.setattr(psd, 'datetime', FixedDate)
    values = np.array([0.2, -0.1, 0.4, 1.7])
    dm = NS(file_path='source,测试.csv', selected_channel='Current', sampling_rate=100,
            get_channels=lambda: ['Current', 'Other'],
            get_channel_data=lambda ch: values if ch == 'Current' else values[:2])
    fit = dict(fit_index=1, amp=2., mu=.2, sigma=.1, fwhm=.235,
               x_range=(-.1, .4), delta=.1, delta_std=.2, is_baseline=False)
    dialog = NS(data_manager=dm, tab_widget=NS(currentIndex=lambda: 0),
                plot_canvas=NS(data=values, highlight_min=0, highlight_max=4, invert_data=True),
                histogram_control=NS(get_bins=lambda: 2),
                fit_info_panel=NS(fit_list=NS(count=lambda: 1, item=lambda i: NS(data=lambda role: fit))))
    exporter = hist.IntegratedDataExporter(dialog)
    result = {}
    for name in ['histogram_stats', 'fit_data', 'raw_data']:
        path = tmp_path / (name + '.csv')
        assert getattr(exporter, '_export_' + name)(str(path))
        result[name] = path.read_bytes().hex()
    for db in [False, True]:
        for normalized in [False, True]:
            path = tmp_path / 'psd.csv'
            psd.export_psd_to_csv(str(path), np.arange(3.), np.array([.1, 1., 2.]),
                                  db, normalized, dict(unit='pA', window_type='hann', nperseg=4,
                                                      sampling_rate=100, overlap=.5, channel='a,b'))
            result[f'psd_{db}_{normalized}'] = path.read_bytes().hex()
    stats = [dict(id=0, name='low,态', mean=.1, std=.02), dict(id=1, name='high', mean=1., std=.2)]
    hmm = dict(path=np.array([0, 0, 1, 1]), fitted_trace=np.array([.1, .1, 1., 1.]), stats=stats,
               transition_counts=np.array([[1, 2], [3, 4]]),
               transition_rates_per_s=np.array([[.123456, 2.], [3., 4.]]))
    exported = StateLabelExporter.export_all(str(tmp_path / 'state'), np.arange(4.) / 100, values, hmm, [], None)
    assert exported['success']
    for path in (tmp_path / 'state').glob('*.csv'):
        result[path.name] = path.read_bytes().hex()
    for kind in ['normal', 'primary', 'danger']:
        result['button_' + kind] = StyleSheets.get_button_style(kind)
    for kind in ['groupbox', 'tabwidget', 'toolbar']:
        result[kind] = getattr(StyleSheets, 'get_' + kind + '_style')()
    return result


def test_export_and_style_golden(tmp_path, monkeypatch):
    assert outputs(tmp_path, monkeypatch) == json.loads(GOLDEN.read_text())


def test_state_label_visual_values():
    app = QApplication.instance() or QApplication([])
    from gui.components.histogram.state_label.state_label_dialog import StateLabelDialog
    from gui.components.histogram.state_label.hmm_engine import HMMStateAnalyzer
    dialog = StateLabelDialog()
    assert dialog.param_source_label.styleSheet() == 'color: #7f8c8d; font-size: 8.5pt; font-style: italic;'
    assert HMMStateAnalyzer.COLOR_PALETTE == [
        '#e74c3c', '#2ecc71', '#3498db', '#f39c12', '#9b59b6',
        '#1abc9c', '#d35400', '#34495e', '#e67e22', '#7f8c8d']
    dialog.close()


def test_state_label_css_and_colors_golden():
    from gui.styles import STATE_LABEL_CSS, STATE_LABEL_COLORS, STATE_LABEL_PALETTE
    expected = json.loads((GOLDEN.parent / 'b2_state_styles.json').read_text())
    assert dict(css=STATE_LABEL_CSS, palette=STATE_LABEL_PALETTE, colors=STATE_LABEL_COLORS) == expected


def test_clipboard_transport_preserves_text_png_and_pixmap():
    from io import BytesIO
    from PIL import Image
    from PyQt6.QtGui import QPixmap
    from gui.export_tools import (copy_text_to_clipboard, copy_png_bytes_to_clipboard,
                                  copy_array_to_clipboard, copy_pixmap_to_clipboard)
    app = QApplication.instance() or QApplication([])
    clipboard = app.clipboard()
    text = 'mu\tsigma\n测试\t0.125\n'
    copy_text_to_clipboard(text)
    assert clipboard.text() == text
    pixels = np.array([[[255, 0, 0, 255], [0, 255, 0, 128]]], dtype=np.uint8)
    stream = BytesIO()
    Image.fromarray(pixels).save(stream, format='PNG', dpi=(300, 300))
    png = stream.getvalue()
    assert copy_png_bytes_to_clipboard(png) == (2, 1)
    assert bytes(clipboard.mimeData().data('image/png')) == png
    assert clipboard.image().width() == 2
    assert copy_array_to_clipboard(pixels) == (2, 1)
    encoded = bytes(clipboard.mimeData().data('image/png'))
    assert np.array_equal(np.asarray(Image.open(BytesIO(encoded))), pixels)
    pixmap = QPixmap.fromImage(clipboard.image())
    copy_pixmap_to_clipboard(pixmap)
    assert clipboard.pixmap().toImage() == pixmap.toImage()


def test_directory_shared_with_state_label_and_folder_dialog(tmp_path, monkeypatch):
    from gui import export_tools
    from gui.components.histogram.state_label.state_label_dialog import StateLabelExportDialog
    app = QApplication.instance() or QApplication([])
    directory = tmp_path / 'exported'
    directory.mkdir()
    monkeypatch.setattr(export_tools.QFileDialog, 'getExistingDirectory', lambda *a: str(directory))
    assert export_tools.choose_export_directory(None, 'Export') == str(directory)
    dialog = StateLabelExportDialog(default_dir=str(tmp_path))
    assert dialog.dir_line.text() == str(directory)
    dialog.dir_line.setText(str(tmp_path))
    dialog.accept()
    dialog.get_export_path()
    assert export_tools.export_directory() == str(tmp_path)
    dialog.close()


def test_file_and_path_clipboard_keep_existing_url_mime(tmp_path):
    from PyQt6.QtCore import QUrl, QMimeData
    from utils.file_utils import copy_file_to_clipboard, copy_path_to_clipboard
    app = QApplication.instance() or QApplication([])
    path = tmp_path / '测试 file.csv'
    path.write_text('test')
    expected = QMimeData()
    expected.setUrls([QUrl.fromLocalFile(str(path))])
    assert copy_file_to_clipboard(str(path))
    actual = app.clipboard().mimeData()
    assert actual.formats() == expected.formats()
    assert bytes(actual.data('text/uri-list')) == bytes(expected.data('text/uri-list'))
    assert copy_path_to_clipboard(str(path))
    assert app.clipboard().text() == str(path)
    assert not copy_file_to_clipboard(str(tmp_path / 'missing.csv'))
    assert app.clipboard().text() == str(path)


def test_export_directory_persists_and_cancel_does_not_change_it(tmp_path, monkeypatch):
    from gui import export_tools
    from utils.config_manager import ConfigManager
    directory = tmp_path / 'exports'
    directory.mkdir()
    monkeypatch.setattr(export_tools.QFileDialog, 'getSaveFileName', lambda *a, **k: (str(directory / 'a.csv'), 'CSV'))
    assert export_tools.choose_export_file(None, 'Export', 'a.csv', 'CSV')[0].endswith('a.csv')
    assert ConfigManager().config['export_last_directory'] == str(directory)
    assert export_tools.export_directory() == str(directory)
    monkeypatch.setattr(export_tools.QFileDialog, 'getSaveFileName', lambda *a, **k: ('', ''))
    export_tools.choose_export_file(None, 'Export', 'b.csv', 'CSV')
    assert ConfigManager().config['export_last_directory'] == str(directory)


def test_csv_numpy_and_dataframe_bytes(tmp_path):
    from gui.export_tools import export_array_csv, export_dataframe_csv
    import pandas as pd
    data = np.array([[.123456789, np.nan], [-2., np.inf]])
    before, after = tmp_path / 'before.csv', tmp_path / 'after.csv'
    np.savetxt(before, data, delimiter=',', header='Voltage (V),Current (nA)', comments='')
    export_array_csv(after, data, header='Voltage (V),Current (nA)')
    assert before.read_bytes() == after.read_bytes()
    frame = pd.DataFrame(data, columns=['a,b', '测试'])
    for options in [{}, dict(index=False, float_format='%.6f'), dict(float_format='%.4f')]:
        frame.to_csv(before, **options)
        export_dataframe_csv(after, frame, **options)
        assert before.read_bytes() == after.read_bytes()
