#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
End-to-end integration test for GUI tabs, Combo Filter, and FilterComparisonDialog.
"""

import os
os.environ["QT_QPA_PLATFORM"] = "offscreen"

import numpy as np
from PyQt6.QtWidgets import QApplication
from gui.main_window import FileExplorerApp
from gui.components.filter_comparison_dialog import FilterComparisonDialog

def test_gui_combo_filter_flow(isolated_user_data):
    app = QApplication.instance() or QApplication([])
    
    window = FileExplorerApp()
    assert window.config_manager.config_dir == str(isolated_user_data.config_dir)
    assert window.notes_manager.notes_dir == str(isolated_user_data.notes_dir)
    
    # 1. Synthesize electrophysiology recording data
    fs = 50000.0
    t = np.arange(int(fs * 1.5)) / fs
    hum = 0.6 * np.sin(2 * np.pi * 60 * t + 0.4) + 0.2 * np.sin(2 * np.pi * 120 * t)
    pulse = np.zeros_like(t)
    pulse[5000:5100] = -2.5
    noise = np.random.normal(0, 0.08, size=len(t))
    current = pulse + hum + noise
    voltage = np.ones_like(t) * 0.1
    
    mock_data = {
        "Time": t,
        "Current": current,
        "Voltage": voltage
    }
    
    window.current_file_path = "/fake/path/test_recording.abf"
    window.data_processor.current_data = mock_data
    window.visualizer.data = mock_data
    window.visualizer.original_data = mock_data
    window.viz_controls_tab.sampling_rate_input.setValue(fs)
    
    # 2. Select Combo Filter operation in UI
    combo = window.processing_tab.operation_combo
    idx = combo.findText("Combo Filter (60Hz + 10kHz)")
    assert idx >= 0, "Combo Filter option must be in operation_combo"
    combo.setCurrentIndex(idx)
    
    # 3. Check parameters
    params = window.processing_tab.get_parameters()
    assert params is not None
    assert params.get("apply_hum_removal") is True
    assert params.get("power_frequency") == 60
    assert params.get("harmonics_count") == 10
    assert params.get("segment_duration") == 1.0
    assert params.get("apply_lowpass") is True
    assert params.get("cutoff_hz") == 10000.0
    assert params.get("filter_order") == 4
    
    # 4. Compute filter
    params["sampling_rate"] = fs
    success, processed_data, msg = window.data_processor.process_data("Combo_Filter", params)
    assert success is True
    assert "Current" in processed_data
    
    # Check noise reduction on Current channel
    std_before = np.std(mock_data["Current"][:4000])
    std_after = np.std(processed_data["Current"][:4000])
    assert std_after < std_before * 0.3, f"Noise should be reduced, before={std_before}, after={std_after}"
    
    # 5. Test FilterComparisonDialog
    dialog = FilterComparisonDialog(
        original_data=mock_data,
        filtered_data=processed_data,
        sampling_rate=fs,
        time_axis=t,
        parent=window
    )
    assert len(dialog.available_channels) >= 2
    # Verify metrics updated
    orig_sigma_txt = dialog.card_orig_sigma.findChild(dialog.card_orig_sigma.__class__, "value_label").text()
    assert orig_sigma_txt != "-"
    
    # Switch domain to PSD and test plotting
    dialog.psd_domain_btn.setChecked(True)
    dialog._plot()
    
    # Switch view mode to Original Only and Filtered Only
    dialog.time_domain_btn.setChecked(True)
    dialog.orig_only_radio.setChecked(True)
    dialog._plot()
    dialog.filt_only_radio.setChecked(True)
    dialog._plot()
    dialog.overlay_radio.setChecked(True)
    dialog._plot()
    
    # 6. Test Applying result to window
    window._apply_processed_result("Combo_Filter", processed_data, msg, show_info_dialog=False)
    assert window.processed_data is processed_data
    assert window.data_processor.current_data is processed_data
    
    print("Full GUI and Combo Filter integration test passed successfully!")
