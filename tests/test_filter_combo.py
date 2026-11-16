#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Unit tests for HarmonicFitProcessor, zero-phase FilterProcessor, and ComboFilterProcessor.
"""

import numpy as np
import pytest
from core.data_processor import FileDataProcessor, HarmonicFitProcessor, FilterProcessor, ComboFilterProcessor

def test_harmonic_fit_processor():
    fs = 50000.0  # 50 kHz
    duration = 2.0  # 2 seconds
    t = np.arange(int(fs * duration)) / fs
    
    # 60 Hz hum + 2nd, 3rd, 5th harmonics
    hum = (0.5 * np.sin(2 * np.pi * 60 * t + 0.2) +
           0.2 * np.cos(2 * np.pi * 120 * t - 0.1) +
           0.1 * np.sin(2 * np.pi * 180 * t) +
           0.05 * np.cos(2 * np.pi * 300 * t))
    
    # Step pulse (simulate patch clamp / nanopore event)
    signal = np.zeros_like(t)
    signal[10000:10200] = -3.0
    
    # Random white noise
    noise = np.random.normal(0, 0.05, size=len(t))
    raw = signal + hum + noise
    
    processor = HarmonicFitProcessor()
    cleaned = processor.remove_harmonics_1d(raw, fs, base_freq=60.0, num_harmonics=10, segment_duration=1.0)
    
    # Check that hum is largely removed: standard deviation outside pulse
    bg_raw = raw[:9000]
    bg_clean = cleaned[:9000]
    
    assert np.std(bg_clean) < np.std(bg_raw) * 0.25, "Harmonic fit should reduce background std significantly"
    
    # Check that pulse amplitude is preserved within 5%
    pulse_peak_clean = np.min(cleaned[10000:10200])
    assert abs(pulse_peak_clean - (-3.0)) < 0.2, f"Pulse peak should be ~ -3.0, got {pulse_peak_clean}"

def test_zero_phase_lowpass():
    fs = 100000.0  # 100 kHz
    t = np.arange(int(fs * 1.0)) / fs
    # White noise
    noise = np.random.normal(0, 1.0, size=len(t))
    
    proc = FilterProcessor()
    proc.sampling_rate = fs
    
    params = {"cutoff_hz": 10000.0, "order": 4, "use_sos": True}
    filtered = proc.process_lowpass(noise, params)
    
    # std ratio for 10 kHz cutoff on 50 kHz Nyquist white noise is roughly sqrt(10000/50000) ~ 0.447 (reduction factor ~ 2.24x)
    std_orig = np.std(noise)
    std_filt = np.std(filtered)
    assert std_filt < std_orig * 0.6, "10 kHz lowpass should reduce white noise std"

def test_file_data_processor_combo_integration():
    fdp = FileDataProcessor()
    fs = 50000.0
    fdp.sampling_rate = fs
    t = np.arange(int(fs * 2.0)) / fs
    
    hum = 0.5 * np.sin(2 * np.pi * 60 * t)
    noise = np.random.normal(0, 0.1, size=len(t))
    data_dict = {
        "Time": t,
        "Current": hum + noise,
        "Voltage": np.ones_like(t) * 0.2
    }
    fdp.current_data = data_dict
    
    params = {
        "power_frequency": 60,
        "harmonics_count": 10,
        "segment_duration": 1.0,
        "cutoff_hz": 10000.0,
        "filter_order": 4,
        "apply_hum_removal": True,
        "apply_lowpass": True,
        "channel": "Current"
    }
    
    success, processed, msg = fdp.process_data("Combo_Filter", params)
    assert success is True, f"Processing failed: {msg}"
    assert "Current" in processed
    assert "Time" in processed
    # Voltage wasn't processed since channel='Current'
    np.testing.assert_array_equal(processed["Voltage"], data_dict["Voltage"])
    # Current noise std should drop substantially
    assert np.std(processed["Current"]) < np.std(data_dict["Current"]) * 0.2

if __name__ == "__main__":
    test_harmonic_fit_processor()
    test_zero_phase_lowpass()
    test_file_data_processor_combo_integration()
    print("All backend tests passed successfully!")
