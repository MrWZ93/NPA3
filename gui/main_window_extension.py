"""Main window menus; actions reuse the existing toolbar callbacks."""
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QAction, QKeySequence


def setup_menu_bar(self):
    if hasattr(self, 'spikes_action'):
        return self.menuBar()

    def action(menu, label, callback, shortcut=None, role=QAction.MenuRole.NoRole):
        item = QAction(label, self)
        item.setMenuRole(role)
        if shortcut is not None:
            item.setShortcut(QKeySequence(shortcut))
            item.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
        item.triggered.connect(callback)
        menu.addAction(item)
        return item

    bar = self.menuBar()
    file_menu = bar.addMenu('File')
    action(file_menu, 'Open Folder…', self.browse_folder, QKeySequence.StandardKey.Open)
    self.recent_folders_menu = file_menu.addMenu('Recent Folders')
    self._refresh_recent_folders()
    file_menu.addSeparator()
    self.save_processed_action = action(file_menu, 'Save Results', self.save_processed_data,
                                        QKeySequence.StandardKey.Save)
    self.undo_processing_action = action(file_menu, 'Undo Processing Step', self.undo_processing_step,
                                         QKeySequence.StandardKey.Undo)
    undo_key = self.undo_processing_action.shortcut().toString(QKeySequence.SequenceFormat.NativeText)
    self.processing_tab.undo_button.setText(f'Undo  {undo_key}')
    action(file_menu, 'Set Default Path', self.set_default_path)
    action(file_menu, 'Records Sync Folder…', self.choose_records_folder)
    action(file_menu, 'Clear Records Sync Folder', lambda: self.set_records_folder(""))
    file_menu.addSeparator()
    action(file_menu, 'Quit', self.close, QKeySequence.StandardKey.Quit, QAction.MenuRole.QuitRole)

    tools = bar.addMenu('Tools')
    psd = action(tools, 'PSD Analyzer', self.open_psd_analyzer)
    fit = action(tools, 'Curve Fit', self.open_curve_fitter)
    self.spikes_action = action(tools, 'Spikes Detector', self.open_spikes_detector)
    histogram = action(tools, 'Histogram', self.open_histogram)
    self._timeseries_menu_actions = [psd, fit, self.spikes_action, histogram]

    view = bar.addMenu('View')
    self.units_action = action(view, 'Channel Calibration…', self.edit_channel_units)
    self.copy_figure_action = action(view, 'Copy Figure', self.copy_current_view, 'Ctrl+Shift+C')
    shortcut = self.copy_figure_action.shortcut().toString(QKeySequence.SequenceFormat.NativeText)
    self.copy_figure_btn.setToolTip(f'Copy current view as a publication figure ({shortcut})')
    self.figure_style_action = action(view, 'Figure Style', self.open_copy_figure_dialog)
    self._timeseries_menu_actions.append(self.figure_style_action)
    view.addSeparator()
    action(view, 'Toggle Left Sidebar', self.toggle_left_sidebar)
    action(view, 'Toggle Right Sidebar', self.toggle_right_sidebar)

    help_menu = bar.addMenu('Help')
    action(help_menu, 'Help', self.show_help, QKeySequence.StandardKey.HelpContents)
    action(help_menu, 'About', self.show_about, role=QAction.MenuRole.AboutRole)
    return bar


def show_about(self):
    from PyQt6.QtWidgets import QMessageBox
    from gui import APP_NAME, APP_STAGE
    info = self.version_info
    ref = f'v{info.release}' if info.is_release else info.commit or 'unverified'
    QMessageBox.about(self, f'About {APP_NAME}',
                     f'<h2>{APP_NAME}</h2><p>Version {info.display} · {ref} · {APP_STAGE}</p>'
                     '<p>Scientific data visualization and analysis for TDMS, HDF5, '
                     'ABF, CSV, and microscopy images.</p>')
