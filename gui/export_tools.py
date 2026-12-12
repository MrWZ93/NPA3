"""Shared export I/O and clipboard transport; callers own analysis and formatting."""
import csv
import os
from io import BytesIO

import numpy as np
from PIL import Image
from PyQt6.QtCore import QByteArray, QMimeData
from PyQt6.QtGui import QImage
from PyQt6.QtWidgets import QApplication, QFileDialog

from utils.config_manager import ConfigManager


def export_directory(fallback=None):
    """Last chosen export directory, shared across windows and application sessions."""
    config = ConfigManager().config
    saved = config.get('export_last_directory')
    if not saved:
        saved = (config.get('histogram_export') or {}).get('last_export_directory')
    for directory in (saved, fallback, os.path.expanduser('~')):
        if directory and os.path.isdir(directory):
            return directory
    return os.path.expanduser('~')


def remember_export_directory(directory):
    if directory:
        ConfigManager().update_config('export_last_directory', os.path.abspath(directory))


def choose_export_file(parent, caption, default_path='', file_filter=''):
    directory = export_directory(os.path.dirname(default_path))
    path, selected = QFileDialog.getSaveFileName(
        parent, caption, os.path.join(directory, os.path.basename(default_path)), file_filter)
    if path:
        remember_export_directory(os.path.dirname(path))
    return path, selected


def choose_export_directory(parent, caption, fallback=None):
    directory = QFileDialog.getExistingDirectory(parent, caption, export_directory(fallback))
    if directory:
        remember_export_directory(directory)
    return directory


def open_csv(path, *, encoding='utf-8'):
    """Keep legacy csv.writer newline/BOM choices explicit at the call site."""
    return open(path, 'w', newline='', encoding=encoding)


def csv_writer(stream):
    return csv.writer(stream)


def export_dataframe_csv(path, frame, **options):
    return frame.to_csv(path, **options)


def export_array_csv(path, array, *, header):
    np.savetxt(path, array, delimiter=',', header=header, comments='')


def copy_text_to_clipboard(text):
    QApplication.clipboard().setText(text)


def copy_pixmap_to_clipboard(pixmap):
    QApplication.clipboard().setPixmap(pixmap)


def copy_mime_to_clipboard(mime):
    clipboard = QApplication.clipboard()
    if clipboard is None:
        raise RuntimeError('System clipboard is not available')
    clipboard.setMimeData(mime)


def copy_png_bytes_to_clipboard(png_bytes: bytes) -> tuple[int, int]:
    """Preserve PNG bytes and the decoded bitmap, including publication metadata."""
    qimg = QImage.fromData(png_bytes)
    if qimg.isNull():
        raise ValueError('Failed to decode rendered PNG bytes into QImage')
    mime = QMimeData()
    mime.setData('image/png', QByteArray(png_bytes))
    mime.setImageData(qimg)
    copy_mime_to_clipboard(mime)
    return qimg.width(), qimg.height()


def copy_array_to_clipboard(arr_u8: np.ndarray) -> tuple[int, int]:
    buf = BytesIO()
    Image.fromarray(np.ascontiguousarray(arr_u8, dtype=np.uint8)).save(buf, format='PNG')
    return copy_png_bytes_to_clipboard(buf.getvalue())
