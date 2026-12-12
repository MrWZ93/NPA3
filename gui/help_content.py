"""English navigation guide, with shortcuts taken from the installed actions."""
from html import escape

from PyQt6.QtGui import QKeySequence
from PyQt6.QtWidgets import QDialog, QVBoxLayout, QTextBrowser, QPushButton


def show_navigation_help(window):
    shortcuts = []
    for top in window.menuBar().actions():
        menu = top.menu()
        if menu is None:
            continue
        for action in menu.actions():
            if not action.shortcut().isEmpty():
                key = action.shortcut().toString(QKeySequence.SequenceFormat.NativeText)
                shortcuts.append(f'<tr><td>{escape(key)}</td><td>{escape(top.text())} → '
                                 f'{escape(action.text())}</td></tr>')
    dialog = QDialog(window)
    dialog.setWindowTitle('NPA Help')
    dialog.resize(1000, 760)
    layout = QVBoxLayout(dialog)
    browser = QTextBrowser(dialog)
    browser.setHtml('''
    <h2>NPA Help</h2>
    <h3>Getting started</h3>
    <p>Use File → Open Folder, then click a file in the left file list (or press
    Enter on the selected file). You can also drop a file or folder into the main
    window. The right Processed Files list opens saved results.</p>
    <p>In Process, choose an operation and use Apply to add a step. Preview compares
    the current result with the proposed change. Remove a step with ×, undo the last step,
    or use Clear All to restore the source. Opening a file starts a new chain.
    Save as Preset stores the steps. Click a preset to replace the chain, or right-click
    a file and choose Apply Preset. Save Results writes the current result to HDF5.
    Undo leaves saved files unchanged. The View tab controls channels
    and display settings; Info shows metadata; Notes stores file notes.</p>
    <h3>Mouse gestures</h3>
    <p>These rules apply when Matplotlib toolbar Pan/Zoom is off. Wheel up zooms
    in; wheel down zooms out, anchored at the pointer. Wheel zooms X;
    Shift+wheel zooms Y. Log axes navigate in log space.</p>
    <table border="1" cellspacing="0" cellpadding="5">
    <tr><th>Canvas</th><th>Left drag</th><th>Right drag / click</th>
    <th>Left double-click</th><th>Shift+left drag</th></tr>
    <tr><td>Main window</td><td>Pan; X only with Auto Y</td><td>Box zoom / Undo view</td>
    <td>Full View</td><td>Pan</td></tr>
    <tr><td>Histogram · Full Data</td><td>Pan; X only with Auto Y</td>
    <td>Box zoom / Undo view</td><td>Full data</td>
    <td>Select time range; select baseline window in Window baseline mode</td></tr>
    <tr><td>Histogram · Highlighted Region</td><td>Drag cursor near a line; otherwise pan</td>
    <td>Box zoom / Undo view (no cursor dragging)</td><td>Current highlighted range</td>
    <td>Reselect time range, even near a cursor</td></tr>
    <tr><td>PSD · Time trace</td><td>Pan</td><td>Box zoom / Undo view</td>
    <td>Full trace</td><td>Select analysis time range</td></tr>
    <tr><td>PSD · Spectrum</td><td>Pan</td><td>Box zoom / Undo view</td>
    <td>Full spectrum</td><td>Select statistics frequency band</td></tr>
    <tr><td>Curve Fit · Original V/I</td><td>Pan</td><td>Box zoom / Undo view</td>
    <td>Full range</td><td>Select fitting samples</td></tr>
    <tr><td>Curve Fit · I-V</td><td>Pan</td><td>Box zoom / Undo view</td>
    <td>Full plot</td><td>Pan; no analysis selection</td></tr>
    </table>
    <p>Histogram's separate fitting page uses Shift+left drag for a free rectangular
    fit selection. The distribution plot on the right of Histogram Main View
    retains right-click to add a cursor. Main-window subplot separators can be
    dragged to resize plots. Spikes windows use their own Help and gestures.</p>
    <h3>Keyboard shortcuts</h3>
    <table border="1" cellspacing="0" cellpadding="5"><tr><th>Shortcut</th><th>Action</th></tr>
    ''' + ''.join(shortcuts) + '''
    <tr><td>Enter</td><td>Open selected file / folder in the file lists</td></tr>
    <tr><td>Escape</td><td>Close the active analysis dialog</td></tr></table>
    <h3>Analysis tools and entry points</h3>
    <ul>
    <li><b>PSD Analyzer</b> — estimate power spectral density and band RMS noise;
    Tools → PSD Analyzer or the toolbar.</li>
    <li><b>Curve Fit</b> — fit I-V relationships using voltage and current channels;
    Tools → Curve Fit or the toolbar.</li>
    <li><b>Histogram</b> — inspect distributions, select time ranges, and fit peaks;
    Tools → Histogram or the toolbar.</li>
    <li><b>State Label</b> — label current states in a selected trace;
    Histogram → State Label View.</li>
    <li><b>Spikes Workbench</b> — review LDA TDMS traces and analysis layers;
    the Tools menu and toolbar Spikes entry show this name for LDA TDMS.</li>
    <li><b>Spikes Detector (Legacy)</b> — detect events in the current in-memory data;
    the same Spikes entry shows this name for other files. The Workbench also
    offers Classic Spikes Detector.</li>
    </ul>
    <p>LDA TDMS opens Spikes Workbench; other files open the legacy detector.
    With no file, the entry reads Spikes Detector and asks you to load data first.</p>
    <p>PSD and Curve Fit are independent, nonmodal snapshot windows: you can work
    beside the main window. Reopening an existing tool brings it to the front.
    The title names its source file. After main-window data is replaced, the title
    says “Data changed - reopen to refresh”; close and reopen to use the current
    data. No automatic refresh occurs. You can also load a file inside either tool.
    Main-window sampling-rate changes are not yet reported to these snapshots.</p>
    <p>View → Copy Figure copies the current view. View → Figure Style configures
    publication figures and exports PNG/SVG/PDF. Copy Figure also has a toolbar button.</p>
    <h3>Supported files</h3>
    <p>Time series: TDMS, H5/HDF5, ABF, CSV. Images: TIF/TIFF, PNG, JPG/JPEG, BMP.
    Time-series analysis tools are unavailable in image view.</p>
    ''')
    layout.addWidget(browser)
    close = QPushButton('Close', dialog)
    close.clicked.connect(dialog.accept)
    layout.addWidget(close)
    dialog.exec()
    dialog.deleteLater()
