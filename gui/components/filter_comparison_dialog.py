#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Filter Comparison & Preview Dialog
Allows users to visually inspect and compare raw and filtered signals
in both time domain (overlay and residual difference) and frequency domain (Welch PSD),
displaying real-time noise reduction metrics (sigma drop, dB reduction).
"""

import numpy as np
import scipy.signal as signal
from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QComboBox,
    QPushButton, QGroupBox, QRadioButton, QButtonGroup,
    QCheckBox, QFrame, QSizePolicy, QWidget
)
from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QFont, QIcon

from matplotlib.figure import Figure
from matplotlib.backends.backend_qtagg import (
    FigureCanvasQTAgg as FigureCanvas,
    NavigationToolbar2QT as NavigationToolbar
)

from gui.styles import COLORS, PLOT_STYLE, StyleHelper


class FilterComparisonDialog(QDialog):
    """Interactive dialog to compare signal before and after filtering."""
    
    # Emitted when user clicks Apply
    apply_requested = pyqtSignal()
    
    def __init__(self, original_data, filtered_data, sampling_rate=1000.0, time_axis=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Filter Comparison & Preview - NPA3")
        self.resize(1100, 780)
        self.setMinimumSize(850, 600)
        
        self.original_data = original_data
        self.filtered_data = filtered_data
        self.sampling_rate = float(sampling_rate) if sampling_rate and sampling_rate > 0 else 1000.0
        self.time_axis = time_axis
        
        # Parse available channels
        self.available_channels = []
        if isinstance(original_data, dict):
            for k in original_data.keys():
                if k.lower() != "time" and isinstance(original_data[k], np.ndarray):
                    self.available_channels.append(k)
            if not self.available_channels and original_data:
                self.available_channels = list(original_data.keys())
        elif isinstance(original_data, np.ndarray):
            if original_data.ndim == 1:
                self.available_channels = ["Signal"]
            else:
                self.available_channels = [f"Channel {i+1}" for i in range(original_data.shape[1])]
        
        self.current_channel = self.available_channels[0] if self.available_channels else None
        
        self._init_ui()
        self._update_metrics()
        self._plot()
        
    def _init_ui(self):
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(16, 16, 16, 16)
        main_layout.setSpacing(12)
        
        # 1. Header & Quick Info Bar
        header_card = StyleHelper.card_widget()
        header_layout = QVBoxLayout(header_card)
        header_layout.setContentsMargins(14, 12, 14, 12)
        header_layout.setSpacing(8)
        
        top_row = QHBoxLayout()
        title_label = QLabel("Filter Comparison & Preview")
        title_font = QFont()
        title_font.setPointSize(14)
        title_font.setBold(True)
        title_label.setFont(title_font)
        title_label.setStyleSheet(f"color: {COLORS['primary']};")
        top_row.addWidget(title_label)
        top_row.addStretch()
        
        # Channel selector
        channel_label = QLabel("Channel:")
        channel_label.setStyleSheet(f"color: {COLORS['text']}; font-weight: bold;")
        self.channel_combo = QComboBox()
        self.channel_combo.addItems(self.available_channels)
        self.channel_combo.setMinimumWidth(160)
        self.channel_combo.currentIndexChanged.connect(self._on_channel_changed)
        top_row.addWidget(channel_label)
        top_row.addWidget(self.channel_combo)
        
        header_layout.addLayout(top_row)
        
        # Metrics summary row
        metrics_row = QHBoxLayout()
        metrics_row.setSpacing(12)
        
        self.card_orig_sigma = self._create_metric_card("Original Noise (\u03c3)", "-")
        self.card_filt_sigma = self._create_metric_card("Filtered Noise (\u03c3)", "-")
        self.card_reduction = self._create_metric_card("Noise Reduction", "-")
        self.card_baseline = self._create_metric_card("Baseline Shift (\u0394\u03bc)", "-")
        
        metrics_row.addWidget(self.card_orig_sigma)
        metrics_row.addWidget(self.card_filt_sigma)
        metrics_row.addWidget(self.card_reduction)
        metrics_row.addWidget(self.card_baseline)
        header_layout.addLayout(metrics_row)
        
        main_layout.addWidget(header_card)
        
        # 2. Controls Toolbar (View modes)
        controls_bar = QHBoxLayout()
        controls_bar.setSpacing(16)
        
        # Domain toggle
        domain_label = QLabel("Domain:")
        domain_label.setStyleSheet("font-weight: bold;")
        controls_bar.addWidget(domain_label)
        
        self.time_domain_btn = QRadioButton("Time Domain")
        self.time_domain_btn.setChecked(True)
        self.psd_domain_btn = QRadioButton("Power Spectral Density (PSD)")
        self.domain_group = QButtonGroup(self)
        self.domain_group.addButton(self.time_domain_btn)
        self.domain_group.addButton(self.psd_domain_btn)
        self.domain_group.buttonToggled.connect(self._on_domain_changed)
        controls_bar.addWidget(self.time_domain_btn)
        controls_bar.addWidget(self.psd_domain_btn)
        
        # Separator line
        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.VLine)
        sep.setFrameShadow(QFrame.Shadow.Sunken)
        controls_bar.addWidget(sep)
        
        # Time Domain sub-controls
        self.time_controls_widget = QWidget()
        time_controls_layout = QHBoxLayout(self.time_controls_widget)
        time_controls_layout.setContentsMargins(0, 0, 0, 0)
        time_controls_layout.setSpacing(10)
        
        mode_label = QLabel("View Mode:")
        mode_label.setStyleSheet("font-weight: bold;")
        time_controls_layout.addWidget(mode_label)
        
        self.overlay_radio = QRadioButton("Overlay (Original + Filtered)")
        self.overlay_radio.setChecked(True)
        self.orig_only_radio = QRadioButton("Original Only")
        self.filt_only_radio = QRadioButton("Filtered Only")
        self.mode_group = QButtonGroup(self)
        self.mode_group.addButton(self.overlay_radio)
        self.mode_group.addButton(self.orig_only_radio)
        self.mode_group.addButton(self.filt_only_radio)
        self.mode_group.buttonToggled.connect(self._on_view_mode_changed)
        
        time_controls_layout.addWidget(self.overlay_radio)
        time_controls_layout.addWidget(self.orig_only_radio)
        time_controls_layout.addWidget(self.filt_only_radio)
        
        self.diff_check = QCheckBox("Show Difference Residual (Original - Filtered)")
        self.diff_check.setChecked(True)
        self.diff_check.toggled.connect(self._plot)
        time_controls_layout.addWidget(self.diff_check)
        
        controls_bar.addWidget(self.time_controls_widget)
        controls_bar.addStretch()
        
        main_layout.addLayout(controls_bar)
        
        # 3. Matplotlib Canvas & Toolbar
        self.fig = Figure(figsize=(10, 6), dpi=100)
        for k, v in PLOT_STYLE.items():
            self.fig.set_facecolor(COLORS["card"])
            
        self.canvas = FigureCanvas(self.fig)
        self.canvas.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.toolbar = NavigationToolbar(self.canvas, self)
        
        main_layout.addWidget(self.toolbar)
        main_layout.addWidget(self.canvas)
        
        # 4. Bottom Action Bar
        bottom_bar = QHBoxLayout()
        hint_label = QLabel("Hint: Use the toolbar above to zoom and pan. Both subplots are synchronized.")
        hint_label.setStyleSheet("color: #7f8c8d; font-size: 10pt; font-style: italic;")
        bottom_bar.addWidget(hint_label)
        bottom_bar.addStretch()
        
        self.cancel_button = QPushButton("Close")
        self.cancel_button.setStyleSheet("""
            QPushButton {
                background-color: #95a5a6;
                color: white;
                border-radius: 4px;
                padding: 8px 18px;
                font-weight: bold;
            }
            QPushButton:hover { background-color: #7f8c8d; }
        """)
        self.cancel_button.clicked.connect(self.reject)
        bottom_bar.addWidget(self.cancel_button)
        
        self.apply_button = QPushButton("Apply to Data")
        self.apply_button.setStyleSheet(f"""
            QPushButton {{
                background-color: {COLORS['success']};
                color: white;
                border-radius: 4px;
                padding: 8px 24px;
                font-size: 11pt;
                font-weight: bold;
            }}
            QPushButton:hover {{ background-color: #27ae60; }}
        """)
        self.apply_button.clicked.connect(self._on_apply_clicked)
        bottom_bar.addWidget(self.apply_button)
        
        main_layout.addLayout(bottom_bar)
        
    def _create_metric_card(self, title, init_value):
        frame = QFrame()
        frame.setStyleSheet(f"""
            QFrame {{
                background-color: {COLORS['background']};
                border: 1px solid {COLORS['border']};
                border-radius: 6px;
                padding: 4px 8px;
            }}
        """)
        vbox = QVBoxLayout(frame)
        vbox.setContentsMargins(4, 4, 4, 4)
        vbox.setSpacing(2)
        
        t_label = QLabel(title)
        t_label.setStyleSheet("color: #555555; font-size: 9pt;")
        v_label = QLabel(init_value)
        v_label.setObjectName("value_label")
        v_label.setStyleSheet(f"color: {COLORS['primary']}; font-size: 11pt; font-weight: bold;")
        
        vbox.addWidget(t_label)
        vbox.addWidget(v_label)
        return frame
        
    def _set_card_value(self, card_frame, text, highlight=False):
        v_label = card_frame.findChild(QLabel, "value_label")
        if v_label:
            v_label.setText(text)
            if highlight:
                v_label.setStyleSheet(f"color: {COLORS['success']}; font-size: 11pt; font-weight: bold;")
            else:
                v_label.setStyleSheet(f"color: {COLORS['primary']}; font-size: 11pt; font-weight: bold;")

    def _get_channel_series(self, data):
        """Extract 1D numpy array for the currently selected channel."""
        if data is None:
            return None
        if isinstance(data, dict):
            if self.current_channel in data:
                val = data[self.current_channel]
                return val if isinstance(val, np.ndarray) else None
            for k, val in data.items():
                if k.lower() != "time" and isinstance(val, np.ndarray):
                    return val
        elif isinstance(data, np.ndarray):
            if data.ndim == 1:
                return data
            elif data.ndim == 2:
                try:
                    idx = self.available_channels.index(self.current_channel)
                    return data[:, idx]
                except Exception:
                    return data[:, 0]
        return None

    def _get_time_vector(self, length):
        """Get or generate time array."""
        if self.time_axis is not None and len(self.time_axis) == length:
            return self.time_axis
        if isinstance(self.original_data, dict) and "Time" in self.original_data:
            t = self.original_data["Time"]
            if isinstance(t, np.ndarray) and len(t) == length:
                return t
        return np.arange(length) / self.sampling_rate

    def _on_channel_changed(self, idx):
        self.current_channel = self.channel_combo.currentText()
        self._update_metrics()
        self._plot()

    def _on_domain_changed(self, btn, checked):
        if not checked:
            return
        is_time = self.time_domain_btn.isChecked()
        self.time_controls_widget.setVisible(is_time)
        self._plot()

    def _on_view_mode_changed(self, btn, checked):
        if checked:
            self._plot()

    def _update_metrics(self):
        y_orig = self._get_channel_series(self.original_data)
        y_filt = self._get_channel_series(self.filtered_data)
        
        if y_orig is None or y_filt is None or len(y_orig) == 0:
            return
            
        std_orig = float(np.std(y_orig))
        std_filt = float(np.std(y_filt))
        
        ratio = std_orig / (std_filt + 1e-12)
        db = 20.0 * np.log10(ratio) if ratio > 0 else 0.0
        
        mean_orig = float(np.mean(y_orig))
        mean_filt = float(np.mean(y_filt))
        delta_mean = mean_filt - mean_orig
        
        self._set_card_value(self.card_orig_sigma, f"{std_orig:.5f}")
        self._set_card_value(self.card_filt_sigma, f"{std_filt:.5f}")
        self._set_card_value(self.card_reduction, f"{ratio:.2f}\u00d7  ({db:+.1f} dB)", highlight=(ratio > 1.2))
        self._set_card_value(self.card_baseline, f"{delta_mean:+.4e}")

    def _plot(self):
        self.fig.clear()
        
        y_orig = self._get_channel_series(self.original_data)
        y_filt = self._get_channel_series(self.filtered_data)
        
        if y_orig is None or y_filt is None:
            ax = self.fig.add_subplot(111)
            ax.text(0.5, 0.5, "No data available to compare", ha="center", va="center")
            self.canvas.draw()
            return

        if self.time_domain_btn.isChecked():
            self._plot_time_domain(y_orig, y_filt)
        else:
            self._plot_psd_domain(y_orig, y_filt)
            
        self.canvas.draw()

    def _plot_time_domain(self, y_orig, y_filt):
        min_len = min(len(y_orig), len(y_filt))
        y_orig = y_orig[:min_len]
        y_filt = y_filt[:min_len]
        t = self._get_time_vector(min_len)
        
        show_diff = self.diff_check.isChecked()
        
        if show_diff:
            gs = self.fig.add_gridspec(2, 1, height_ratios=[2.2, 1.0], hspace=0.15)
            ax_main = self.fig.add_subplot(gs[0, 0])
            ax_diff = self.fig.add_subplot(gs[1, 0], sharex=ax_main)
        else:
            ax_main = self.fig.add_subplot(111)
            ax_diff = None
            
        # Style main axis
        ax_main.set_facecolor(COLORS["card"])
        ax_main.grid(True, linestyle="--", alpha=0.6)
        
        if self.overlay_radio.isChecked():
            ax_main.plot(t, y_orig, color="#7f8c8d", alpha=0.6, linewidth=1.0, label="Original")
            ax_main.plot(t, y_filt, color="#2980b9", linewidth=1.2, label="Filtered")
            ax_main.legend(loc="upper right", framealpha=0.85)
        elif self.orig_only_radio.isChecked():
            ax_main.plot(t, y_orig, color="#7f8c8d", linewidth=1.1, label="Original")
            ax_main.legend(loc="upper right", framealpha=0.85)
        elif self.filt_only_radio.isChecked():
            ax_main.plot(t, y_filt, color="#2980b9", linewidth=1.2, label="Filtered")
            ax_main.legend(loc="upper right", framealpha=0.85)
            
        channel_name = self.current_channel or "Signal"
        ax_main.set_ylabel(f"{channel_name}", fontweight="bold", fontsize=10)
        ax_main.set_title(f"Time Domain Comparison: {channel_name}", fontweight="bold", fontsize=11, color=COLORS["primary"])
        
        if ax_diff is not None:
            # Difference: Original - Filtered
            diff = y_orig - y_filt
            ax_diff.set_facecolor(COLORS["card"])
            ax_diff.grid(True, linestyle="--", alpha=0.6)
            ax_diff.plot(t, diff, color="#8e44ad", linewidth=0.9, label="Difference (Residual: Noise Removed)")
            ax_diff.legend(loc="upper right", framealpha=0.85)
            ax_diff.set_ylabel("Residual", fontweight="bold", fontsize=10)
            ax_diff.set_xlabel("Time (s)", fontweight="bold", fontsize=10)
            ax_main.tick_params(labelbottom=False)
        else:
            ax_main.set_xlabel("Time (s)", fontweight="bold", fontsize=10)
            
        try:
            self.fig.subplots_adjust(top=0.93, bottom=0.09, left=0.08, right=0.98, hspace=0.15)
        except Exception:
            pass

    def _plot_psd_domain(self, y_orig, y_filt):
        min_len = min(len(y_orig), len(y_filt))
        y_orig = y_orig[:min_len]
        y_filt = y_filt[:min_len]
        
        # Calculate PSD with Welch's method
        nperseg = min(min_len, 4096)
        if nperseg < 64:
            nperseg = min_len
            
        f_orig, psd_orig = signal.welch(y_orig, fs=self.sampling_rate, nperseg=nperseg)
        f_filt, psd_filt = signal.welch(y_filt, fs=self.sampling_rate, nperseg=nperseg)
        
        ax = self.fig.add_subplot(111)
        ax.set_facecolor(COLORS["card"])
        ax.grid(True, which="both", linestyle="--", alpha=0.6)
        
        ax.semilogy(f_orig, psd_orig, color="#7f8c8d", alpha=0.7, linewidth=1.1, label="Original PSD")
        ax.semilogy(f_filt, psd_filt, color="#e74c3c", linewidth=1.3, label="Filtered PSD")
        
        # Mark 60 Hz harmonics up to Nyquist
        nyquist = self.sampling_rate / 2.0
        for k in range(1, 11):
            harm_f = 60.0 * k
            if harm_f < nyquist:
                ax.axvline(harm_f, color="#9b59b6", linestyle=":", alpha=0.45)
                
        # Mark 10 kHz cutoff if within range
        if 10000.0 < nyquist:
            ax.axvline(10000.0, color="#27ae60", linestyle="--", alpha=0.7, label="10 kHz Cutoff")
            
        channel_name = self.current_channel or "Signal"
        ax.set_title(f"Power Spectral Density (PSD) Comparison: {channel_name}", fontweight="bold", fontsize=11, color=COLORS["primary"])
        ax.set_xlabel("Frequency (Hz)", fontweight="bold", fontsize=10)
        ax.set_ylabel("Power Density (V\u00b2/Hz or A\u00b2/Hz)", fontweight="bold", fontsize=10)
        ax.set_xlim(left=0, right=min(nyquist, max(25000.0, nyquist)))
        ax.legend(loc="upper right", framealpha=0.9)
        
        try:
            self.fig.subplots_adjust(top=0.93, bottom=0.09, left=0.08, right=0.98)
        except Exception:
            pass

    def _on_apply_clicked(self):
        self.apply_requested.emit()
        self.accept()
