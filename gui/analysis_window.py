"""Source titles and opt-in refresh for nonmodal snapshot tools."""
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton

from gui.styles import CHANGE_BANNER_STYLE


class AnalysisSourceTitle:
    analysis_title = 'Analysis'
    stale = False

    def describe_channels(self, *combos):
        for combo in combos:
            for i in range(combo.count()):
                name = combo.itemText(i)
                info = self.context.channels[name]
                combo.setItemData(i, name)
                if info.display_name:
                    combo.setItemText(i, info.display_name)
                hint = "Visible in View" if info.visible else "Hidden in View"
                if info.display_name:
                    hint += f" · Original: {name}"
                if info.unit_hint:
                    hint += f" · {info.unit_hint}"
                combo.setItemData(i, hint, Qt.ItemDataRole.ToolTipRole)
        count = sum(info.visible for info in self.context.channels.values())
        self.channel_hint.setText(f"Defaults from View · {count} of {len(self.context.channels)} visible")

    def install_change_banner(self, refresh):
        self.change_banner = QFrame(self)
        self.change_banner.setObjectName("dataChangeBanner")
        self.change_banner.setStyleSheet(CHANGE_BANNER_STYLE)
        row = QHBoxLayout(self.change_banner)
        row.setContentsMargins(10, 3, 6, 3)
        row.addWidget(QLabel("Data changed in main window —"))
        self.refresh_button = QPushButton("Refresh")
        self.dismiss_button = QPushButton("Dismiss")
        for button in (self.refresh_button, self.dismiss_button):
            button.setAutoDefault(False)
            row.addWidget(button)
        row.addStretch()
        self.refresh_button.clicked.connect(refresh)
        self.dismiss_button.clicked.connect(self.change_banner.hide)
        self.layout().insertWidget(0, self.change_banner)
        self.change_banner.hide()

    def set_source_name(self, name):
        self._source_title = f'{self.analysis_title} - {name}'
        self.clear_stale()

    def clear_stale(self):
        self.stale = False
        self.setWindowTitle(self._source_title)
        if hasattr(self, "change_banner"):
            self.change_banner.hide()

    def mark_data_stale(self, can_refresh=True):
        self.stale = True
        self.setWindowTitle(f'{self._source_title} [Data changed - reopen to refresh]')
        self.refresh_button.setEnabled(can_refresh)
        self.refresh_button.setToolTip("" if can_refresh else "Load a time series to refresh")
        self.change_banner.show()
