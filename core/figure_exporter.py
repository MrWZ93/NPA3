#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
出版/PPT 级当前视图离屏切片、单位规范化与图形渲染核心。
"""

from dataclasses import dataclass, field
from io import BytesIO
import logging
import math
import os
import re

import matplotlib
import matplotlib.style
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
from matplotlib.ticker import (
    AutoMinorLocator,
    FixedLocator,
    FuncFormatter,
    LogFormatterSciNotation,
    LogLocator,
    MaxNLocator,
    NullFormatter,
)
from matplotlib.transforms import ScaledTranslation
import numpy as np
from contextlib import contextmanager
from typing import Any, Iterator, TypedDict

from core.data_context import unit_from_channel_name
from core.units import QUANTITY_SPECS, UNIT_SCALES, normalize_unit, unit_quantity
from core.plot_decimation import MinMaxDecimator
from gui.styles import MAIN_PLOT_COLOR, CURRENT_COLOR, VOLTAGE_COLOR, COMPARE_PALETTE

class PresetSpec(TypedDict):
    label: str
    width_in: float
    single_height_in: float
    per_channel_height_in: float
    max_height_in: float
    font_pt: float
    trace_lw: float
    default_dpi: int


PRESET_SPECS: dict[str, PresetSpec] = {
    "ppt": {
        "label": "PPT Widescreen",
        "width_in": 6.5,
        "single_height_in": 3.6,
        "per_channel_height_in": 2.2,
        "max_height_in": 6.8,
        "font_pt": 11.0,
        "trace_lw": 0.9,
        "default_dpi": 300,
    },
    "paper_single": {
        "label": "Paper Single Column (88 mm)",
        "width_in": 88.0 / 25.4,
        "single_height_in": 2.3,
        "per_channel_height_in": 1.55,
        "max_height_in": 5.5,
        "font_pt": 7.2,
        "trace_lw": 0.55,
        "default_dpi": 600,
    },
    "paper_double": {
        "label": "Paper Double Column (180 mm)",
        "width_in": 180.0 / 25.4,
        "single_height_in": 3.2,
        "per_channel_height_in": 1.9,
        "max_height_in": 6.8,
        "font_pt": 7.2,
        "trace_lw": 0.55,
        "default_dpi": 600,
    },
}


# Figure 4 (plot_figure4.py) 统一色板
FIG4_TRACE = "#2E3440"     # Polar Charcoal: 电流/电导主轨迹
FIG4_VOLT = "#4C566A"      # Soft Slate: 电压轨迹
FIG4_NEG_BG = "#ECEFF4"    # -V 区间背景
FIG4_INK = "#1f2933"
FIG4_BASE_DASH = "#90A4AE"  # 基线参考虚线
FIG4_ACCENTS = ["#2E3440", "#3F72AF", "#D6604D", "#2A9D8F", "#D98C2B", "#93638F"]

COLOR_SCHEMES = {
    "figure4": "Charcoal (I/G charcoal, V slate)",
    "figure4_accent": "Accent (cobalt / coral / teal …)",
    "npa_blue": "NPA (I blue, V orange)",
    "black": "Ink Black (#111827)",
    "palette": "NPA Multi-color (I blue, V orange, others)",
}


@dataclass(frozen=True)
class ChannelViewSlice:
    """主界面某个可见通道在当前缩放窗内的数据切片。"""

    raw_name: str
    x: np.ndarray
    y: np.ndarray
    xlim: tuple[float, float]
    ylim: tuple[float, float]
    height_ratio: float = 1.0
    # 可见窗口内的原始采样（均匀抽取，未做 min-max），用于全点直方图；None 时退回 y
    raw_y: np.ndarray | None = None
    raw_stride: int = 1
    points_only: bool = False
    data_unit: str | None = None
    display_name: str = ""


# ------------------------------------------------------------------------------
# 物理量与单位体系 (数据单位 → 显示单位自动换算)
# ------------------------------------------------------------------------------
def unit_conversion_factor(quantity: str, data_unit: str, display_unit: str) -> float:
    """数据单位 → 显示单位的乘数；单位未知或不同族时返回 1。"""
    units = UNIT_SCALES.get(quantity, {})
    du, pu = normalize_unit(data_unit), normalize_unit(display_unit)
    if du in units and pu in units:
        return float(units[du] / units[pu])
    return 1.0


def guess_channel_quantity(raw_name: str, data_unit: str | None = None) -> tuple[str, str]:
    """根据通道名猜测 (物理量, 数据单位)。无法判断时返回 ("other", 已标注单位或空)。"""
    name = clean_channel_label(raw_name)
    if data_unit is not None:
        unit = normalize_unit(data_unit)
        return unit_quantity(unit) or "other", unit
    unit = normalize_unit(unit_from_channel_name(name))
    q_from_unit = unit_quantity(unit)
    if q_from_unit:
        return q_from_unit, unit
    lower = name.lower()
    if "current" in lower or re.fullmatch(r"i(\s*\(.*\))?", lower):
        return "current", QUANTITY_SPECS["current"]["default_unit"]
    if "volt" in lower or re.fullmatch(r"v(\s*\(.*\))?", lower):
        return "voltage", QUANTITY_SPECS["voltage"]["default_unit"]
    if "conduct" in lower or re.fullmatch(r"g(\s*\(.*\))?", lower):
        return "conductance", QUANTITY_SPECS["conductance"]["default_unit"]
    if "resist" in lower:
        return "resistance", QUANTITY_SPECS["resistance"]["default_unit"]
    return "other", unit


def compose_axis_label(symbol: str, unit: str) -> str:
    """生成 Figure 4 风格轴标签: 'I (pA)'，无单位时仅返回符号。"""
    sym = str(symbol or "").strip()
    u = str(unit or "").strip()
    if sym and u:
        return f"{sym} ({u})"
    return sym or (f"({u})" if u else "")


_legacy_scale_warned = False


@dataclass
class ChannelOverride:
    """单个通道在导出时的显示覆盖配置。

    - quantity / data_unit / display_unit: 物理量与单位换算（数据单位 → 显示单位）
    - symbol: 轴符号 (I / V / G …)；label: 完整自定义轴标签（非空时直接使用）
    - height_ratio: 导出图中该通道的相对高度，0 表示沿用主界面
    """

    visible: bool = True
    label: str = ""
    quantity: str = ""
    symbol: str = ""
    data_unit: str = ""
    display_unit: str = ""
    height_ratio: float = 0.0
    # Only a live edit may override resolved input units. Saved styles are reused across files.
    override_input_units: bool = False

    def to_dict(self) -> dict:
        return {
            "visible": bool(self.visible),
            "label": str(self.label),
            "quantity": str(self.quantity),
            "symbol": str(self.symbol),
            "data_unit": str(self.data_unit),
            "display_unit": str(self.display_unit),
            "height_ratio": float(self.height_ratio),
        }

    @classmethod
    def from_dict(cls, data: dict | None) -> "ChannelOverride":
        if not isinstance(data, dict):
            return cls()
        try:
            scale = float(data.get("scale_factor", 1.0))
        except (TypeError, ValueError, OverflowError):
            scale = None
        global _legacy_scale_warned
        if scale != 1 and not _legacy_scale_warned:
            _legacy_scale_warned = True
            logging.getLogger(__name__).warning(
                "Ignoring legacy Copy Figure scale_factor. Use Channel Calibration instead.")
        try:
            hr = float(data.get("height_ratio", 0.0))
        except (TypeError, ValueError):
            hr = 0.0
        if not np.isfinite(hr) or hr < 0:
            hr = 0.0
        quantity = str(data.get("quantity", ""))
        if quantity and quantity not in QUANTITY_SPECS:
            quantity = ""
        return cls(
            visible=bool(data.get("visible", True)),
            label=str(data.get("label", "")),
            quantity=quantity,
            symbol=str(data.get("symbol", "")),
            data_unit=normalize_unit(str(data.get("data_unit", ""))),
            display_unit=normalize_unit(str(data.get("display_unit", ""))),
            height_ratio=hr,
        )


@dataclass(frozen=True)
class ResolvedChannel:
    """通道最终导出参数：物理量、单位、总倍数与轴标签。"""

    quantity: str
    symbol: str
    data_unit: str
    display_unit: str
    factor: float
    label: str


def resolve_channel(raw_name: str, ov: "ChannelOverride | None", data_unit: str | None = None,
                    display_name: str = "") -> ResolvedChannel:
    """合并通道名推断与用户覆盖，得到导出所需的单位、倍数与标签。"""
    guess_q, guess_unit = guess_channel_quantity(raw_name, data_unit)
    if ov is None:
        ov = ChannelOverride()
    # A saved style may describe a different file with the same raw name.
    resolved = data_unit is not None and not ov.override_input_units
    quantity = guess_q if resolved else ov.quantity or guess_q
    same_quantity = not ov.quantity or ov.quantity == quantity
    spec = QUANTITY_SPECS.get(quantity, QUANTITY_SPECS["other"])

    data_unit = guess_unit if resolved else normalize_unit(ov.data_unit)
    if not resolved and not data_unit:
        data_unit = guess_unit if (guess_q == quantity and guess_unit) else spec["default_unit"]
    display_unit = normalize_unit(ov.display_unit) or data_unit
    if resolved and (not data_unit or unit_quantity(display_unit) != quantity):
        display_unit = data_unit
    custom_symbol = ov.symbol.strip() if same_quantity else ""

    if display_name:
        symbol = custom_symbol or display_name
    elif quantity == "other":
        symbol = custom_symbol or re.sub(r"\s*[\(\[][^\)\]]*[\)\]]\s*$", "", clean_channel_label(raw_name))
    else:
        symbol = custom_symbol or spec["symbol"]

    factor = unit_conversion_factor(quantity, data_unit, display_unit)
    label = (ov.label.strip() if same_quantity else "") or compose_axis_label(symbol, display_unit)
    return ResolvedChannel(quantity, symbol, data_unit, display_unit, factor, label)


CONFIG_STYLE_VERSION = 2


@dataclass
class FigureExportConfig:
    """出版/PPT 级视图导出参数（支持序列化至 ConfigManager）。

    linewidth / font_pt 为 0 时按版式预设自动取值（Figure 4 规范）。
    """

    style: str = "axes"
    preset: str = "ppt"
    dpi: int = 300
    zero_time: bool = True
    time_unit: str = "auto"
    time_symbol: str = "t"
    linewidth: float = 0.0
    font_pt: float = 0.0
    color_scheme: str = "figure4"
    show_grid: bool = False
    show_title: bool = False
    custom_title: str = ""
    panel_letters: bool = False
    shade_negative_voltage: bool = False
    width_mm: float = 0.0
    height_mm: float = 0.0
    offset_axes: bool = False
    hide_upper_xaxis: bool = False
    zero_line: bool = False
    histogram: bool = False
    hist_bins: int = 200
    hist_scale: str = "linear"
    channel_overrides: dict[str, ChannelOverride] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "style": self.style,
            "preset": self.preset,
            "dpi": int(self.dpi),
            "zero_time": bool(self.zero_time),
            "time_unit": self.time_unit,
            "time_symbol": str(self.time_symbol),
            "linewidth": float(self.linewidth),
            "font_pt": float(self.font_pt),
            "color_scheme": self.color_scheme,
            "show_grid": bool(self.show_grid),
            "show_title": bool(self.show_title),
            "custom_title": str(self.custom_title),
            "panel_letters": bool(self.panel_letters),
            "shade_negative_voltage": bool(self.shade_negative_voltage),
            "width_mm": float(self.width_mm),
            "height_mm": float(self.height_mm),
            "offset_axes": bool(self.offset_axes),
            "hide_upper_xaxis": bool(self.hide_upper_xaxis),
            "zero_line": bool(self.zero_line),
            "histogram": bool(self.histogram),
            "hist_bins": int(self.hist_bins),
            "hist_scale": self.hist_scale,
            "style_version": CONFIG_STYLE_VERSION,
            "channel_overrides": {
                k: v.to_dict() for k, v in self.channel_overrides.items()
            },
        }

    @classmethod
    def from_dict(cls, data: dict | None) -> "FigureExportConfig":
        if not isinstance(data, dict):
            return cls()
        style = data.get("style", "axes")
        if style not in ("axes", "scalebar"):
            style = "axes"
        preset = data.get("preset", "ppt")
        if preset not in PRESET_SPECS:
            preset = "ppt"
        try:
            dpi = int(data.get("dpi", PRESET_SPECS[preset]["default_dpi"]))
        except (TypeError, ValueError):
            dpi = 300
        dpi = max(150, min(1200, dpi))
        time_unit = data.get("time_unit", "auto")
        if time_unit not in ("auto", "us", "ms", "s"):
            time_unit = "auto"
        try:
            lw = float(data.get("linewidth", 0.0))
        except (TypeError, ValueError):
            lw = 0.0
        lw = 0.0 if lw <= 0 else max(0.2, min(4.0, lw))
        try:
            font_pt = float(data.get("font_pt", 0.0))
        except (TypeError, ValueError):
            font_pt = 0.0
        font_pt = 0.0 if font_pt <= 0 else max(5.0, min(24.0, font_pt))
        def _mm(key: str) -> float:
            try:
                val = float(data.get(key, 0.0))
            except (TypeError, ValueError):
                return 0.0
            return 0.0 if (not np.isfinite(val) or val <= 0) else max(20.0, min(500.0, val))

        try:
            hist_bins = int(data.get("hist_bins", 200))
        except (TypeError, ValueError):
            hist_bins = 200
        hist_bins = max(10, min(2000, hist_bins))
        hist_scale = data.get("hist_scale", "linear")
        if hist_scale not in ("linear", "log"):
            hist_scale = "linear"
        # 旧版 (style_version < 2) 保存的“坐标轴外移/仅底部时间轴”是旧默认值，迁移到新默认（关闭）
        legacy_layout = int(data.get("style_version", 1) or 1) < 2

        color_scheme = data.get("color_scheme", "figure4")
        if color_scheme not in COLOR_SCHEMES:
            color_scheme = "figure4"

        raw_overrides = data.get("channel_overrides", {})
        overrides: dict[str, ChannelOverride] = {}
        if isinstance(raw_overrides, dict):
            for k, v in raw_overrides.items():
                overrides[str(k)] = ChannelOverride.from_dict(v)

        return cls(
            style=style,
            preset=preset,
            dpi=dpi,
            zero_time=bool(data.get("zero_time", True)),
            time_unit=time_unit,
            time_symbol=str(data.get("time_symbol", "t")),
            linewidth=lw,
            font_pt=font_pt,
            color_scheme=color_scheme,
            show_grid=bool(data.get("show_grid", False)),
            show_title=bool(data.get("show_title", False)),
            custom_title=str(data.get("custom_title", "")),
            panel_letters=bool(data.get("panel_letters", False)),
            shade_negative_voltage=bool(data.get("shade_negative_voltage", False)),
            width_mm=_mm("width_mm"),
            height_mm=_mm("height_mm"),
            offset_axes=False if legacy_layout else bool(data.get("offset_axes", False)),
            hide_upper_xaxis=False if legacy_layout else bool(data.get("hide_upper_xaxis", False)),
            zero_line=bool(data.get("zero_line", False)),
            histogram=bool(data.get("histogram", False)),
            hist_bins=hist_bins,
            hist_scale=hist_scale,
            channel_overrides=overrides,
        )


def clean_channel_label(raw_name: str) -> str:
    """去掉设备分组与常见无意义前缀，保留规范通道名及单位。"""
    text = str(raw_name).strip()
    if "/" in text:
        text = text.rsplit("/", 1)[-1].strip()

    lower = text.lower()
    if lower == "untitled":
        return "Channel 1"
    m = re.fullmatch(r"untitled\s+(\d+)", lower)
    if m:
        return f"Channel {int(m.group(1)) + 1}"
    return text or "Signal"


def scale_time_axis(
    x: np.ndarray,
    xlim: tuple[float, float],
    zero_time: bool = True,
    unit: str = "auto",
    symbol: str = "Time",
) -> tuple[np.ndarray, tuple[float, float], str]:
    """根据显示需要归零时间起点，并缩放为 µs / ms / s。"""
    x0, x1 = (float(xlim[0]), float(xlim[1]))
    if x0 > x1:
        x0, x1 = x1, x0

    arr = np.asarray(x, dtype=np.float64)
    if zero_time:
        arr = arr - x0
        lim_out = (0.0, x1 - x0)
    else:
        lim_out = (x0, x1)

    span = abs(lim_out[1] - lim_out[0])
    chosen = unit
    if chosen == "auto":
        if span < 1e-3:
            chosen = "us"
        elif span < 1.0:
            chosen = "ms"
        else:
            chosen = "s"

    scale_map = {"us": (1e6, "µs"), "ms": (1e3, "ms"), "s": (1.0, "s")}
    factor, unit_str = scale_map.get(chosen, (1.0, "s"))
    label = compose_axis_label(symbol or "Time", unit_str)
    return arr * factor, (lim_out[0] * factor, lim_out[1] * factor), label


def _slice_channel(
    y: np.ndarray,
    time_data: np.ndarray | None,
    sampling_rate: float,
    x0: float,
    x1: float,
    target_width_px: int,
) -> tuple[np.ndarray, np.ndarray]:
    if x0 > x1:
        x0, x1 = x1, x0
    n = len(y)
    if n == 0:
        return np.empty(0, dtype=np.float64), np.empty(0, dtype=np.float64)

    if time_data is not None:
        m = min(n, len(time_data))
        y = y[:m]
        t = time_data[:m]
        monotonic = m <= 1 or bool(np.all(t[1:] >= t[:-1]))
        if monotonic:
            dec = MinMaxDecimator(y, x=t, sampling_rate=sampling_rate)
            return dec.select_visible(x0, x1, target_width_px)
        mask = (t >= x0) & (t <= x1)
        return np.asarray(t[mask], dtype=np.float64), np.asarray(y[mask], dtype=np.float64)

    dec = MinMaxDecimator(y, x=None, sampling_rate=sampling_rate)
    return dec.select_visible(x0, x1, target_width_px)


def _raw_window(
    y: np.ndarray,
    time_data: np.ndarray | None,
    sampling_rate: float,
    x0: float,
    x1: float,
    max_points: int = 2_000_000,
) -> tuple[np.ndarray, int]:
    """返回可见窗口内的原始采样值（超出 max_points 时均匀抽取），供直方图统计。"""
    if x0 > x1:
        x0, x1 = x1, x0
    n = len(y)
    if n == 0:
        return np.empty(0, dtype=np.float64), 1
    if time_data is not None:
        m = min(n, len(time_data))
        t = time_data[:m]
        if m > 1 and bool(np.all(t[1:] >= t[:-1])):
            a = int(np.searchsorted(t, x0, side="left"))
            b = int(np.searchsorted(t, x1, side="right"))
        else:
            idx = np.where((t >= x0) & (t <= x1))[0]
            seg = np.asarray(y[:m][idx], dtype=np.float64)
            step = max(1, len(seg) // max_points)
            return seg[::step], step
    else:
        fs = float(sampling_rate or 1.0)
        a = max(0, int(math.floor(x0 * fs)))
        b = min(n, int(math.ceil(x1 * fs)) + 1)
    if b <= a:
        return np.empty(0, dtype=np.float64), 1
    step = max(1, (b - a) // max_points)
    return np.asarray(y[a:b:step], dtype=np.float64), step


def extract_visible_slices(
    visualizer, target_width_px: int = 2400
) -> list[ChannelViewSlice]:
    """从 DataVisualizer 提取当前可见通道与缩放窗口内的真实数据切片。"""
    data = getattr(visualizer, "visible_data", getattr(visualizer, "data", None))
    axes = getattr(visualizer, "axes", None) or []
    if data is None or not axes:
        return []

    fs = float(getattr(visualizer, "sampling_rate", 1.0) or 1.0)
    heights = getattr(visualizer, "subplot_heights", {}) or {}
    time_fallback = getattr(visualizer, "current_time_axis", None)

    def display_name(name):
        info = getattr(visualizer, "channel_infos", {}).get(name)
        return info.display_name if info else ""

    def resolved_unit(name):
        info = getattr(visualizer, "channel_infos", {}).get(name)
        return info.unit if info and (info.unit or info.conflict) else None

    slices: list[ChannelViewSlice] = []
    if isinstance(data, dict):
        time_data = None
        plot_channels = []
        for ch in data.keys():
            if str(ch).lower() == "time":
                time_data = np.asarray(data[ch], dtype=np.float64)
            else:
                plot_channels.append(ch)
        if not plot_channels and "Time" in data:
            plot_channels = ["Time"]
            time_data = None
        if time_data is None and time_fallback is not None:
            # 仅在长度匹配首通道时复用（比如 Trim 后未存 Time 字典键的情况）
            first_vals = data.get(plot_channels[0]) if plot_channels else None
            if isinstance(first_vals, np.ndarray) and len(time_fallback) == len(first_vals):
                time_data = np.asarray(time_fallback, dtype=np.float64)

        original = getattr(visualizer, "original_data", None)
        positions = getattr(original, "positions", {})
        for ax, ch in zip(axes, plot_channels):
            vals = data.get(ch)
            if not isinstance(vals, np.ndarray) or len(vals) == 0:
                continue
            x0, x1 = ax.get_xlim()
            y0, y1 = ax.get_ylim()
            if ch in positions:
                rows = (original.elapsed >= min(x0, x1)) & (original.elapsed <= max(x0, x1))
                xs, ys = original.elapsed[rows], vals[rows]
                raw_vals, raw_step = ys, 1
            else:
                xs, ys = _slice_channel(vals, time_data, fs, x0, x1, target_width_px)
                raw_vals, raw_step = _raw_window(vals, time_data, fs, x0, x1)
            slices.append(
                ChannelViewSlice(
                    raw_name=str(ch),
                    display_name=display_name(ch),
                    data_unit=resolved_unit(ch),
                    x=xs,
                    y=ys,
                    xlim=(float(min(x0, x1)), float(max(x0, x1))),
                    ylim=(float(min(y0, y1)), float(max(y0, y1))),
                    height_ratio=float(heights.get(ch, 1.0)),
                    raw_y=raw_vals,
                    raw_stride=raw_step,
                    points_only=ch in positions,
                )
            )
        return slices

    if isinstance(data, np.ndarray):
        if data.ndim == 1 and len(data) > 0:
            ax = axes[0]
            x0, x1 = ax.get_xlim()
            y0, y1 = ax.get_ylim()
            t = time_fallback if (time_fallback is not None and len(time_fallback) == len(data)) else None
            xs, ys = _slice_channel(data, t, fs, x0, x1, target_width_px)
            raw_vals, raw_step = _raw_window(data, t, fs, x0, x1)
            return [
                ChannelViewSlice(
                    raw_name="Data",
                    display_name=display_name("Channel 1"),
                    data_unit=resolved_unit("Channel 1"),
                    x=xs,
                    y=ys,
                    xlim=(float(min(x0, x1)), float(max(x0, x1))),
                    ylim=(float(min(y0, y1)), float(max(y0, y1))),
                    height_ratio=1.0,
                    raw_y=raw_vals,
                    raw_stride=raw_step,
                )
            ]
        if data.ndim == 2 and data.shape[1] > 0:
            vis_names = getattr(visualizer, "visible_channels", None) or [
                f"Channel {i + 1}" for i in range(data.shape[1])
            ]
            t = time_fallback if (time_fallback is not None and len(time_fallback) == data.shape[0]) else None
            for i, ax in enumerate(axes):
                if i >= data.shape[1]:
                    break
                name = vis_names[i] if i < len(vis_names) else f"Channel {i + 1}"
                x0, x1 = ax.get_xlim()
                y0, y1 = ax.get_ylim()
                xs, ys = _slice_channel(data[:, i], t, fs, x0, x1, target_width_px)
                raw_vals, raw_step = _raw_window(data[:, i], t, fs, x0, x1)
                slices.append(
                    ChannelViewSlice(
                        raw_name=str(name),
                        display_name=display_name(name),
                        data_unit=resolved_unit(name),
                        x=xs,
                        y=ys,
                        xlim=(float(min(x0, x1)), float(max(x0, x1))),
                        ylim=(float(min(y0, y1)), float(max(y0, y1))),
                        height_ratio=float(heights.get(name, 1.0)),
                        raw_y=raw_vals,
                        raw_stride=raw_step,
                    )
                )
    return slices


_EXPORT_RC: dict[Any, Any] = {
    "font.family": "sans-serif",
    "font.sans-serif": ["Arial", "Helvetica", "Helvetica Neue", "Liberation Sans", "Arimo", "DejaVu Sans"],
    "mathtext.fontset": "stixsans",
    "mathtext.default": "regular",
    "axes.edgecolor": FIG4_INK,
    "axes.labelcolor": FIG4_INK,
    "xtick.color": FIG4_INK,
    "ytick.color": FIG4_INK,
    "text.color": FIG4_INK,
    "xtick.direction": "out",
    "ytick.direction": "out",
    "axes.spines.top": False,
    "axes.spines.right": False,
    "axes.unicode_minus": True,
    "axes.grid": False,
    "axes.facecolor": "white",
    "figure.facecolor": "white",
    "pdf.fonttype": 42,
    "ps.fonttype": 42,
    "svg.fonttype": "none",
}


@contextmanager
def _isolated_style(rc: dict[Any, Any]) -> Iterator[None]:
    """先回到 matplotlib 默认样式再叠加导出样式，避免主界面的全局 rcParams（网格、深色主题等）泄漏进导出图。"""
    with matplotlib.style.context("default"), matplotlib.rc_context(rc):
        yield


def _figure4_rc(font_pt: float) -> dict[Any, Any]:
    """按 plot_figure4.py 的 7.2 pt 基准比例缩放字号、线宽与刻度。"""
    k = font_pt / 7.2
    rc: dict[Any, Any] = dict(_EXPORT_RC)
    rc.update({
        "font.size": font_pt,
        "axes.labelsize": font_pt * 7.6 / 7.2,
        "axes.titlesize": font_pt * 8.0 / 7.2,
        "xtick.labelsize": font_pt * 6.6 / 7.2,
        "ytick.labelsize": font_pt * 6.6 / 7.2,
        "legend.fontsize": font_pt * 6.4 / 7.2,
        "axes.linewidth": 0.55 * k,
        "xtick.major.width": 0.55 * k,
        "ytick.major.width": 0.55 * k,
        "xtick.minor.width": 0.4 * k,
        "ytick.minor.width": 0.4 * k,
        "xtick.major.size": 2.5 * k,
        "ytick.major.size": 2.5 * k,
        "xtick.minor.size": 1.5 * k,
        "ytick.minor.size": 1.5 * k,
        "xtick.major.pad": 1.8 * k,
        "ytick.major.pad": 2.0 * k,
        "axes.labelpad": 2.0 * k,
    })
    return rc


def _extract_unit_from_label(label: str) -> str:
    m = re.search(r"[\(\[]\s*([^\)\]]+?)\s*[\)\]]\s*$", str(label).strip())
    return m.group(1) if m else ""


def _nice_scale_length(span: float, target_frac: float = 0.22) -> float:
    if not np.isfinite(span) or span <= 0:
        return 1.0
    raw = span * target_frac
    exp = math.floor(math.log10(raw))
    base = 10.0 ** exp
    candidates = [m * base for m in (1.0, 2.0, 5.0, 10.0)]
    valid = [c for c in candidates if c <= span * 0.45]
    pool = valid if valid else candidates
    return float(min(pool, key=lambda c: abs(c - raw)))


def _format_scale_num(val: float) -> str:
    if abs(val) >= 1e-3 and abs(val) < 1e4:
        return f"{val:.6f}".rstrip("0").rstrip(".")
    return f"{val:g}"


def _pick_line_color(scheme: str, idx: int, quantity: str = "") -> str:
    if scheme == "figure4":
        return FIG4_VOLT if quantity == "voltage" else FIG4_TRACE
    if scheme == "figure4_accent":
        return FIG4_ACCENTS[idx % len(FIG4_ACCENTS)]
    if scheme == "black":
        return "#111827"
    # NPA 配色与主界面一致：电流蓝、电压橙（配置键名 npa_blue 保持不变，旧配置可直接读取）
    if quantity == "voltage":
        return VOLTAGE_COLOR
    if quantity == "current":
        return CURRENT_COLOR
    if scheme == "palette":
        return COMPARE_PALETTE[idx % len(COMPARE_PALETTE)]
    return MAIN_PLOT_COLOR


def _round_2sig(val: float) -> float:
    if val == 0:
        return 0.0
    mag = 10 ** (math.floor(math.log10(abs(val))) - 1)
    return round(val / mag) * mag


def _discrete_levels(ys: np.ndarray, max_levels: int = 3) -> list[float]:
    """若电压轨迹为少数离散电平（如 ±150 mV 或恒定 +130 mV，含噪声），返回这些电平。"""
    v = np.asarray(ys, dtype=np.float64)
    v = v[np.isfinite(v)]
    if v.size < 4:
        return []
    amp = float(np.max(np.abs(v)))
    if amp <= 0:
        return []
    # 以 10% 峰值为量化步长，相邻非空格子合并为一个电平簇（容忍噪声）
    q = amp * 0.10
    keys, counts = np.unique(np.round(v / q).astype(np.int64), return_counts=True)
    clusters: list[list[int]] = []
    for kk, cc in zip(keys.tolist(), counts.tolist()):
        if clusters and kk - clusters[-1][-1] <= 1 and cc > 0:
            clusters[-1].append(kk)
        else:
            clusters.append([kk])
    sizes = [int(counts[np.isin(keys, c)].sum()) for c in clusters]
    major = [c for c, n in zip(clusters, sizes) if n >= 0.05 * v.size]
    if not major or len(major) > max_levels or sum(n for n in sizes if n >= 0.05 * v.size) < 0.9 * v.size:
        return []
    keyed = np.round(v / q).astype(np.int64)
    levels = [float(np.median(v[np.isin(keyed, c)])) for c in major]
    return sorted({_round_2sig(lv) for lv in levels})


def _negative_intervals(xs: np.ndarray, ys: np.ndarray) -> list[tuple[float, float]]:
    """返回电压为负（低于 -20% 峰值）的连续区间 (显示时间单位)。"""
    x = np.asarray(xs, dtype=np.float64)
    v = np.asarray(ys, dtype=np.float64)
    if x.size < 2 or v.size != x.size:
        return []
    amp = float(np.nanmax(np.abs(v))) if np.any(np.isfinite(v)) else 0.0
    if amp <= 0:
        return []
    neg = np.nan_to_num(v, nan=0.0) < -0.2 * amp
    if not neg.any():
        return []
    d = np.diff(np.concatenate(([0], neg.astype(np.int8), [0])))
    st = np.where(d == 1)[0]
    en = np.where(d == -1)[0] - 1
    return [(float(x[a]), float(x[b])) for a, b in zip(st, en) if b > a]


def _draw_scale_bars(
    fig: Figure,
    ax,
    xlim: tuple[float, float],
    ylim: tuple[float, float],
    amp_unit: str,
    time_unit_str: str,
    draw_time_bar: bool,
    font_pt: float,
    bar_lw: float,
) -> None:
    tx0, tx1 = xlim
    vy0, vy1 = ylim
    tw = max(tx1 - tx0, 1e-12)
    vh = max(vy1 - vy0, 1e-12)
    bar_x = _nice_scale_length(tw)
    bar_y = _nice_scale_length(vh)
    txt_pt = font_pt * 6.6 / 7.2

    corner_trans = ax.transData + ScaledTranslation(6.0 / 72.0, -6.0 / 72.0, fig.dpi_scale_trans)
    bar_kw = dict(color=FIG4_INK, linewidth=bar_lw, solid_capstyle="butt", clip_on=False, transform=corner_trans)

    ax.plot([tx1, tx1], [vy0, vy0 + bar_y], **bar_kw)
    amp_text = f"{_format_scale_num(bar_y)} {amp_unit}".strip()
    amp_trans = corner_trans + ScaledTranslation(3.0 / 72.0, 0.0, fig.dpi_scale_trans)
    ax.text(tx1, vy0 + 0.5 * bar_y, amp_text, transform=amp_trans, ha="left", va="center",
            fontsize=txt_pt, color=FIG4_INK, clip_on=False)

    if draw_time_bar:
        ax.plot([tx1 - bar_x, tx1], [vy0, vy0], **bar_kw)
        time_text = f"{_format_scale_num(bar_x)} {time_unit_str}".strip()
        time_trans = corner_trans + ScaledTranslation(0.0, -3.0 / 72.0, fig.dpi_scale_trans)
        ax.text(tx1 - 0.5 * bar_x, vy0, time_text, transform=time_trans, ha="center", va="top",
                fontsize=txt_pt, color=FIG4_INK, clip_on=False)


def _smooth_counts(counts: np.ndarray, sigma: float = 2.0) -> np.ndarray:
    """高斯平滑直方图计数（与 plot_figure4.smooth_hist 一致）。"""
    try:
        from scipy import ndimage
        return np.asarray(ndimage.gaussian_filter1d(counts.astype(float), sigma=sigma), dtype=float)
    except Exception:  # scipy 不可用时退回滑动平均
        w = np.ones(5) / 5.0
        return np.convolve(counts.astype(float), w, mode="same")


def _tint(hex_color: str, amount: float) -> str:
    """把颜色向白色混合 amount (0..1)，用于直方图填充等浅色块。"""
    import matplotlib.colors as mcolors
    r, g, b = mcolors.to_rgb(hex_color)
    a = float(amount)
    return mcolors.to_hex((r + (1.0 - r) * a, g + (1.0 - g) * a, b + (1.0 - b) * a))


def _trim_spine(ax, axis: str) -> None:
    """把坐标轴脊线裁剪到首末主刻度之间（出版级 'trimmed axes' 风格）。"""
    if axis == "y":
        lo, hi = sorted(ax.get_ylim())
        ticks = [t for t in ax.get_yticks() if lo - 1e-9 * abs(hi - lo) <= t <= hi + 1e-9 * abs(hi - lo)]
        spine = ax.spines["left"]
    else:
        lo, hi = sorted(ax.get_xlim())
        ticks = [t for t in ax.get_xticks() if lo - 1e-9 * abs(hi - lo) <= t <= hi + 1e-9 * abs(hi - lo)]
        spine = ax.spines["bottom"]
    if len(ticks) >= 2:
        lo_b, hi_b = min(ticks), max(ticks)
        spine.set_bounds(lo_b, hi_b)
        # 次刻度也限制在裁剪后的脊线范围内，避免脊线外出现孤立短横
        axis_obj = ax.yaxis if axis == "y" else ax.xaxis
        minor = [m for m in axis_obj.get_minorticklocs() if lo_b <= m <= hi_b]
        axis_obj.set_minor_locator(FixedLocator(minor))


def render_publication_figure(
    slices: list[ChannelViewSlice],
    config: FigureExportConfig,
    target_size_in: tuple[float, float] | None = None,
) -> Figure:
    """将提取好的数据切片渲染为 Figure 4 风格的独立出版/PPT 级离屏 Figure。"""
    active = []
    for s in slices:
        ov = config.channel_overrides.get(s.raw_name)
        if ov is None or ov.visible:
            active.append((s, ov, resolve_channel(s.raw_name, ov, s.data_unit, s.display_name)))
    if not active:
        raise ValueError("No visible channels selected for export")

    spec = PRESET_SPECS.get(config.preset, PRESET_SPECS["ppt"])
    n = len(active)
    ratios = []
    for s, ov, res in active:
        if ov is not None and ov.height_ratio > 0:
            r = ov.height_ratio
        elif res.quantity == "voltage" and len(active) > 1:
            r = 0.3  # 电压条带默认矮条（Figure 4e 约 0.28）
        else:
            r = s.height_ratio
        ratios.append(max(float(r), 0.15))
    if target_size_in is not None:
        width_in, height_in = target_size_in
    else:
        width_in = spec["width_in"]
        if n == 1:
            height_in = spec["single_height_in"]
        else:
            per = spec["per_channel_height_in"]
            height_in = min(spec["max_height_in"], per * sum(ratios) / max(ratios))
            height_in = max(height_in, spec["single_height_in"] * 0.8)
        if config.width_mm > 0:
            width_in = config.width_mm / 25.4
        if config.height_mm > 0:
            height_in = config.height_mm / 25.4
    font_pt = float(config.font_pt) if config.font_pt > 0 else float(spec["font_pt"])
    k = font_pt / 7.2
    trace_lw = float(config.linewidth) if config.linewidth > 0 else float(spec["trace_lw"])
    has_title = bool(config.show_title and config.custom_title.strip())
    is_axes_style = config.style == "axes"
    use_hist = bool(config.histogram) and is_axes_style
    offset_pt = 3.0 * k

    with _isolated_style(_figure4_rc(font_pt)):
        fig = Figure(figsize=(width_in, height_in), dpi=config.dpi, facecolor="white")
        FigureCanvasAgg(fig)
        if is_axes_style:
            fig.set_layout_engine("constrained", h_pad=2.0 / 72.0, w_pad=2.0 / 72.0, hspace=0.035, wspace=0.012)
        if use_hist:
            gs = fig.add_gridspec(n, 2, height_ratios=ratios, width_ratios=[5.2, 1.0])
        else:
            gs = fig.add_gridspec(n, 1, height_ratios=ratios)

        # 预先计算每个通道的显示数据
        prepared = []
        time_label = "t (s)"
        for sl, ov, res in active:
            xs, x_lim, time_label = scale_time_axis(
                sl.x, sl.xlim, config.zero_time, config.time_unit, config.time_symbol or "t"
            )
            f = res.factor
            ys = np.asarray(sl.y, dtype=np.float64) * f
            raw = np.asarray(sl.raw_y if sl.raw_y is not None else sl.y, dtype=np.float64) * f
            y_lim = (min(sl.ylim[0] * f, sl.ylim[1] * f), max(sl.ylim[0] * f, sl.ylim[1] * f))
            if y_lim[1] <= y_lim[0]:
                y_lim = (y_lim[0] - 0.5, y_lim[1] + 0.5)
            levels: list[float] = []
            if res.quantity == "voltage" and is_axes_style:
                levels = _discrete_levels(ys)
                if levels:
                    # 电压指令电平：纵轴包含 0 并按电平留白（同 Figure 4e 的 ±0.22 V），噪声不再撑满面板
                    top = max(max(levels), 0.0)
                    bot = min(min(levels), 0.0)
                    span = max(max(abs(lv) for lv in levels), 1e-12)
                    y_lim = (bot - 0.45 * span if bot < 0 else -0.25 * span,
                             top + 0.45 * span if top > 0 else 0.25 * span)
            prepared.append((sl, res, xs, x_lim, ys, raw, y_lim, levels))

        neg_spans: list[tuple[float, float]] = []
        if config.shade_negative_voltage:
            for _, res, xs, _, ys, _, _, _ in prepared:
                if res.quantity == "voltage":
                    neg_spans = _negative_intervals(xs, ys)
                    break

        axes = []
        hist_label_pair = []
        prev_ax = None
        for i, (sl, res, xs, x_lim, ys, raw, y_lim, levels) in enumerate(prepared):
            cell = gs[i, 0]
            ax = fig.add_subplot(cell, sharex=prev_ax) if prev_ax is not None else fig.add_subplot(cell)
            ax.set_facecolor("white")
            prev_ax = ax
            axes.append(ax)
            is_bottom = (i == n - 1)

            for a0, a1 in neg_spans:
                ax.axvspan(a0, a1, facecolor=FIG4_NEG_BG, edgecolor="none", lw=0, zorder=0)

            color = _pick_line_color(config.color_scheme, i, res.quantity)
            (line,) = ax.plot(
                xs, ys, linewidth=trace_lw, color=color, alpha=0.95, antialiased=True,
                linestyle="none" if sl.points_only else "-", marker="." if sl.points_only else "",
                markersize=3 * k,
                solid_joinstyle="round", zorder=2,
            )
            if len(xs) > 4000:
                line.set_rasterized(True)  # 矢量导出时轨迹栅格化，文字/坐标轴保持矢量
            ax.set_xlim(x_lim)
            ax.set_ylim(y_lim)

            if config.zero_line and res.quantity != "voltage" and y_lim[0] < 0.0 < y_lim[1]:
                ax.axhline(0.0, color=FIG4_BASE_DASH, lw=0.45 * k, linestyle=(0, (3, 2)), zorder=1)

            if not is_axes_style:
                for side in ("top", "right", "left", "bottom"):
                    ax.spines[side].set_visible(False)
                ax.set_xticks([])
                ax.set_yticks([])
                ax.grid(False)
                ax.set_ylabel(res.label, labelpad=6.0 * k)
                _draw_scale_bars(
                    fig, ax, x_lim, y_lim, res.display_unit,
                    _extract_unit_from_label(time_label), is_bottom, font_pt, bar_lw=1.0 * k,
                )
            else:
                ax.spines["top"].set_visible(False)
                ax.spines["right"].set_visible(False)
                if levels:
                    ax.set_yticks(levels)
                    ax.yaxis.set_major_formatter(
                        FuncFormatter(lambda v, _p: _format_scale_num(v).replace("-", "\u2212"))
                    )
                else:
                    ax.yaxis.set_major_locator(MaxNLocator(nbins=4, steps=[1, 2, 2.5, 5, 10]))
                ax.xaxis.set_major_locator(MaxNLocator(nbins=6, steps=[1, 2, 2.5, 5, 10]))
                ax.xaxis.set_minor_locator(AutoMinorLocator())
                try:
                    ax.ticklabel_format(useOffset=False, style="plain", axis="both")
                except AttributeError:
                    pass
                if config.show_grid:
                    ax.grid(True, axis="y", linestyle="-", linewidth=0.35 * k, color="#E5E7EB")
                    ax.set_axisbelow(True)
                else:
                    ax.grid(False)
                ax.set_ylabel(res.label)
                # 电压条带的标题保持竖排，与电流轴对齐。
                label_pt = font_pt * 7.6 / 7.2
                axes_h_pt = height_in * 72.0 * 0.78 * ratios[i] / sum(ratios)
                if res.quantity != "voltage" and 0.55 * label_pt * len(res.label) > axes_h_pt:
                    ax.set_ylabel(res.label, rotation=0, ha="right", va="center")

                # 电压条带（非最底栏）始终去掉时间轴，同 Figure 4e
                hide_x = (not is_bottom) and (config.hide_upper_xaxis or res.quantity == "voltage")
                if hide_x:
                    ax.spines["bottom"].set_visible(False)
                    ax.tick_params(axis="x", which="both", bottom=False, labelbottom=False)
                elif is_bottom:
                    ax.set_xlabel(time_label, labelpad=1.0 * k)
                else:
                    ax.tick_params(labelbottom=False)

                if config.offset_axes:
                    ax.spines["left"].set_position(("outward", offset_pt))
                    ax.spines["bottom"].set_position(("outward", offset_pt))
                    _trim_spine(ax, "y")
                    _trim_spine(ax, "x")

                if use_hist and res.quantity != "voltage":
                    # 旋转全点直方图，样式同 plot_figure4.add_detail_with_hist_row
                    ax_h = fig.add_subplot(gs[i, 1], sharey=ax)
                    vals = raw[np.isfinite(raw)]
                    counts, edges = np.histogram(vals, bins=int(config.hist_bins), range=y_lim)
                    counts = counts * max(int(sl.raw_stride), 1)
                    centers = 0.5 * (edges[:-1] + edges[1:])
                    sm = _smooth_counts(counts, sigma=2.0 * int(config.hist_bins) / 200.0)
                    fill_c = _tint(color, 0.55)
                    ax_h.grid(False)
                    if config.hist_scale == "log":
                        # 对数计数轴：计数下限钳到 1，峰之间的空档贴在 10^0 处
                        sm_log = np.maximum(sm, 1.0)
                        ax_h.set_xscale("log")
                        ax_h.plot(sm_log, centers, color=color, lw=1.0 * k)
                        ax_h.fill_betweenx(centers, 1.0, sm_log, color=fill_c, alpha=0.38, edgecolor="none", lw=0)
                        peak = max(float(sm_log.max()), 10.0)
                        ax_h.set_xlim(1.0, peak * 1.6)
                        n_dec = max(1, int(math.floor(math.log10(peak))))
                        step = max(1, int(math.ceil(n_dec / 2)))
                        majors = [10.0 ** e for e in range(step, n_dec + 1, step)]
                        ax_h.xaxis.set_major_locator(FixedLocator(majors))
                        ax_h.xaxis.set_minor_locator(LogLocator(base=10.0, subs=[m / 10.0 for m in range(2, 10)], numticks=12))
                        ax_h.xaxis.set_minor_formatter(NullFormatter())
                        ax_h.xaxis.set_major_formatter(LogFormatterSciNotation(base=10.0))
                    else:
                        ax_h.plot(sm, centers, color=color, lw=1.0 * k)
                        ax_h.fill_betweenx(centers, 0, sm, color=fill_c, alpha=0.38, edgecolor="none", lw=0)
                        ax_h.set_xlim(left=0)
                        ax_h.xaxis.set_major_locator(MaxNLocator(nbins=2, prune="lower"))
                        ax_h.xaxis.set_major_formatter(FuncFormatter(lambda v, _p: f"{v:.0f}"))
                    ax_h.tick_params(labelleft=False)
                    if config.offset_axes:
                        ax_h.spines["left"].set_position(("outward", offset_pt))
                        ax_h.spines["bottom"].set_position(("outward", offset_pt))
                    if hide_x:
                        ax_h.spines["bottom"].set_visible(False)
                        ax_h.tick_params(axis="x", which="both", bottom=False, labelbottom=False)
                    elif is_bottom:
                        ax_h.set_xlabel("Count", labelpad=1.0 * k)
                        hist_label_pair = [ax, ax_h]

            if config.panel_letters:
                ax.annotate(
                    chr(ord("a") + i), xy=(0.0, 1.0), xycoords="axes fraction",
                    xytext=(-font_pt * 4.6, font_pt * 0.25), textcoords="offset points",
                    fontsize=font_pt * 9.0 / 7.2, fontweight="bold", ha="left", va="bottom",
                    annotation_clip=False,
                )

        if len(axes) > 1:
            fig.align_ylabels(axes)
        if hist_label_pair:
            fig.align_xlabels(hist_label_pair)

        if has_title:
            fig.suptitle(config.custom_title.strip(), fontsize=font_pt * 8.0 / 7.2, fontweight="bold")

        if not is_axes_style:
            fig.subplots_adjust(left=0.14, right=0.84, bottom=0.16,
                                top=0.90 if has_title else 0.96, hspace=0.22)

    return fig


def render_figure_to_png_bytes(fig: Figure, dpi: int) -> bytes:
    """将离屏 Figure 导出为高 DPI PNG 字节流。"""
    buf = BytesIO()
    with _isolated_style(_EXPORT_RC):
        fig.savefig(
            buf,
            format="png",
            dpi=int(dpi),
            bbox_inches="tight",
            pad_inches=0.06,
            facecolor="white",
            edgecolor="none",
        )
    return buf.getvalue()


def save_figure_to_file(fig: Figure, path: str, dpi: int) -> None:
    """将离屏 Figure 导出为 .png / .svg / .pdf 文件。"""
    ext = os.path.splitext(path)[1].lower().lstrip(".")
    fmt = ext if ext in ("png", "svg", "pdf") else "png"
    with _isolated_style(_EXPORT_RC):
        fig.savefig(
            path,
            format=fmt,
            dpi=int(dpi),
            bbox_inches="tight",
            pad_inches=0.06,
            facecolor="white",
            edgecolor="none",
        )
