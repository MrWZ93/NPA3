#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""全应用统一曲线配色：电流蓝、电压橙。python -m pytest tests/test_trace_colors.py"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from gui.styles import (CURRENT_COLOR, VOLTAGE_COLOR, COMPARE_PALETTE, MAIN_PLOT_COLOR,
                        MAIN_TRACE_PALETTE, channel_kind, trace_color)


def test_channel_kind_and_trace_color():
    for name in ("Current (nA)", "current", "I (pA)", "Ch1 (µA)"):
        assert channel_kind(name) == "current"
        assert trace_color(name) == CURRENT_COLOR
    for name in ("Voltage (V)", "Voltage (mV)", "Vm (mV)"):
        assert channel_kind(name) == "voltage"
        assert trace_color(name) == VOLTAGE_COLOR
    assert channel_kind("Channel 1") is None
    assert trace_color("Channel 1") == CURRENT_COLOR
    assert trace_color(None) == CURRENT_COLOR


def test_palettes_consistent():
    assert MAIN_PLOT_COLOR == CURRENT_COLOR == MAIN_TRACE_PALETTE[0]
    assert VOLTAGE_COLOR == MAIN_TRACE_PALETTE[1]
    assert CURRENT_COLOR not in COMPARE_PALETTE and VOLTAGE_COLOR not in COMPARE_PALETTE


def test_dialog_color_constants():
    from gui.components.fitter_dialog import simple_fitter as sf
    assert sf.CURRENT_COLOR == CURRENT_COLOR and sf.VOLTAGE_COLOR == VOLTAGE_COLOR
    assert sf.FIT_COLOR not in (CURRENT_COLOR, VOLTAGE_COLOR)
    assert not {CURRENT_COLOR, VOLTAGE_COLOR} & set(sf.PINNED_COLORS)
    from gui.components.psd_analyzer import psd_analyzer_dialog as psd
    assert not {CURRENT_COLOR, VOLTAGE_COLOR} & set(psd.KEPT_COLORS)


def test_export_npa_schemes_follow_quantity():
    from core.figure_exporter import _pick_line_color
    for scheme in ("npa_blue", "palette"):
        assert _pick_line_color(scheme, 0, "current") == CURRENT_COLOR
        assert _pick_line_color(scheme, 1, "voltage") == VOLTAGE_COLOR
    assert _pick_line_color("palette", 0, "other") in COMPARE_PALETTE
