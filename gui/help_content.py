"""English navigation guide, with shortcuts taken from the installed actions."""
from html import escape
from gui.styles import HELP_CSS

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
                shortcuts.append(f'<tr><td><code>{escape(key)}</code></td><td>{escape(top.text())} → '
                                 f'{escape(action.text())}</td></tr>')
    dialog = QDialog(window)
    dialog.setWindowTitle('NPA Help')
    dialog.resize(1000, 760)
    layout = QVBoxLayout(dialog)
    browser = QTextBrowser(dialog)
    browser.document().setDocumentMargin(20)
    browser.document().setDefaultStyleSheet(HELP_CSS)
    content = '''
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
    Undo leaves saved files unchanged. Info shows metadata. Notes stores file notes.</p>
    <p>By default, only the first two data channels load. To load all, clear
    <b>Load only first 2 data channels</b> in View. Overwriting the open H5 removes
    unloaded channels. The prompt lists their names or a preview and count.
    Save to a new file to keep the original. NPA writes and checks a temporary
    file before replacing the destination. A failed save leaves the original intact.</p>
    <p>Choose Calibration… on View or View → Channel Calibration… before processing.
    Physical value = raw value × gain. Ordinary CSV and TDMS signals use acquisition volts
    (V assumed when unknown). For 10 nA/V choose gain 10 and nA. For a 10× voltage
    output choose 0.1 V/V or 100 mV/V. Gain 1 labels unchanged values. Choose (none)
    to clear calibration. Use Process for baseline correction. Changes reapply the chain
    to the original samples. Refresh open analyses to use the new values.
    Gain must be between 1e-12 and 1e12, inclusive, and the result must be finite.
    LDA and NPA H5 physical values are locked. Third-party H5 units can be calibrated.
    Copy Figure converts display units and ignores legacy multipliers.
    Calibration is remembered by channel name.
    Generic names such as Group/ai0, CH1 and Unnamed: 1 use calibration for this file only.
    Custom labels such as (counts) skip the missing-unit prompt. You can still set a
    physical unit in the menu.
    Process → Conductance accepts µV, mV and V. A preset that divides a voltage channel
    or its mean by a legacy gain other than 1 is rejected in full. Constant voltage ignores the old gain.</p>
    <h3>Mouse gestures</h3>
    <p>These rules apply when Matplotlib toolbar Pan/Zoom is off. Wheel up zooms
    in; wheel down zooms out, anchored at the pointer. Wheel zooms X;
    Shift+wheel zooms Y. Log axes navigate in log space.</p>
    <table width="100%" border="0" cellspacing="0" cellpadding="7">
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
    <p>Shift+left drag vertically on the Main View histogram or draw a rectangle
    in Histogram Analysis to fit a Gaussian peak. Both views share the same results.
    Matching lines on both traces mark each fitted mean. Hide Labels hides the
    lines and peak labels. Main-window subplot separators can be
    dragged to resize plots. Spikes windows use their own Help and gestures.</p>
    <h3>More mouse actions</h3>
    <ul>
    <li>Double-click a processed file to rename it.</li>
    <li>Right-click the distribution in Histogram Main View to add a cursor.</li>
    <li>Use ⚙ to choose which fit columns to copy. Right-click a fit to edit it,
    delete it or set it as the baseline.</li>
    <li>Double-click an image to switch between fit to window and 100% size.</li>
    </ul>
    <h3>Keyboard shortcuts</h3>
    <table width="100%" border="0" cellspacing="0" cellpadding="7"><tr><th>Shortcut</th><th>Action</th></tr>
    ''' + ''.join(shortcuts) + '''
    <tr><td><code>Enter</code></td><td>Open selected file / folder in the file lists</td></tr>
    <tr><td><code>Escape</code></td><td>Close the active analysis dialog</td></tr></table>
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
    <p>Load a time series in the main window before opening PSD, Curve Fit or Histogram.
    Each tool takes a snapshot. Its selectors list all loaded signals and default to
    channels visible in View. Choose the State Label channel and region in Histogram.
    Opening it again brings the existing window to the front.
    When data changes, choose Refresh to replace the current analysis or Dismiss to
    keep working on the old snapshot. Kept spectra and pinned I-V curves survive
    Refresh and are cleared when you close the tool. Comparisons use the current
    axis units. For spectra with incompatible units, choose Normalize to peak
    to compare shapes. Exports keep the original units.
    Right-click a kept spectrum and choose Export kept spectrum… to save it.
    To correct the sampling rate, change it in View and refresh the tool.
    Analysis tools use the sampling rate from the main window snapshot.</p>
    <p>Histogram remembers bins, log scales and KDE. Log X (amplitude) and Log Y
    (count) apply only to Histogram Analysis. The Main View distribution stays linear.
    State Label remembers the HMM
    parameters and state count. Imported Gaussian fits determine the count when available.
    Custom exports share the last destination folder.</p>
    <p>View → Copy Figure copies the current view. View → Figure Style configures
    publication figures and exports PNG/SVG/PDF. Copy Figure also has a toolbar button.</p>
    <h3>Supported files</h3>
    <p>Time series: TDMS, H5/HDF5, ABF, CSV. Images: TIF/TIFF, PNG, JPG/JPEG, BMP.
    Time-series analysis tools are unavailable in image view.</p>
    '''
    # QTextDocument supports class selectors but not nth-child.
    rows = content.split('<tr>')
    browser.setHtml(rows[0] + ''.join(
        ('<tr class="alt">' if i % 2 else '<tr>') + row
        for i, row in enumerate(rows[1:])))
    layout.addWidget(browser)
    close = QPushButton('Close', dialog)
    close.clicked.connect(dialog.accept)
    layout.addWidget(close)
    dialog.exec()
    dialog.deleteLater()
