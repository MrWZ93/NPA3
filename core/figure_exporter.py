#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
出版/PPT 级当前视图离屏切片、单位规范化与图形渲染核心。
"""

from dataclasses import dataclass, field
from io import BytesIO
import math
import os
import re

import matplotlib
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
from matplotlib.ticker import MaxNLocator
from matplotlib.transforms import ScaledTranslation
import numpy as np

from core.plot_decimation import MinMaxDecimator
from gui.styles import MAIN_PLOT_COLOR, MAIN_PLOT_PALETTE

PRESET_SPECS = {
    "ppt": {
        "label": "PPT Widescreen",
        "width_in": 6.5,
        "single_height_in": 3.6,
        "per_channel_height_in": 2.2,
        "max_height_in": 6.8,
        "font_pt": 11.0,
        "default_dpi": 300,
    },
    "paper_single": {
        "label": "Paper Single Column (88 mm)",
        "width_in": 88.0 / 25.4,
        "single_height_in": 2.3,
        "per_channel_height_in": 1.55,
        "max_height_in": 5.5,
        "font_pt": 7.5,
        "default_dpi": 600,
    },
    "paper_double": {
        "label": "Paper Double Column (180 mm)",
        "width_in": 180.0 / 25.4,
        "single_height_in": 3.2,
        "per_channel_height_in": 1.9,
        "max_height_in": 6.8,
        "font_pt": 8.0,
        "default_dpi": 600,
    },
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


@dataclass
class ChannelOverride:
    """单个通道在导出时的可选显示覆盖配置。"""

    visible: bool = True
    label: str = ""
    scale_factor: float = 1.0

    def to_dict(self) -> dict:
        return {
            "visible": bool(self.visible),
            "label": str(self.label),
            "scale_factor": float(self.scale_factor),
        }

    @classmethod
    def from_dict(cls, data: dict | None) -> "ChannelOverride":
        if not isinstance(data, dict):
            return cls()
        try:
            scale = float(data.get("scale_factor", 1.0))
        except (TypeError, ValueError):
            scale = 1.0
        if not np.isfinite(scale) or scale == 0.0:
            scale = 1.0
        return cls(
            visible=bool(data.get("visible", True)),
            label=str(data.get("label", "")),
            scale_factor=scale,
        )


@dataclass
class FigureExportConfig:
    """出版/PPT 级视图导出参数（支持序列化至 ConfigManager）。"""

    style: str = "axes"
    preset: str = "ppt"
    dpi: int = 300
    zero_time: bool = True
    time_unit: str = "auto"
    linewidth: float = 1.1
    color_scheme: str = "npa_blue"
    show_grid: bool = False
    show_title: bool = False
    custom_title: str = ""
    channel_overrides: dict[str, ChannelOverride] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "style": self.style,
            "preset": self.preset,
            "dpi": int(self.dpi),
            "zero_time": bool(self.zero_time),
            "time_unit": self.time_unit,
            "linewidth": float(self.linewidth),
            "color_scheme": self.color_scheme,
            "show_grid": bool(self.show_grid),
            "show_title": bool(self.show_title),
            "custom_title": str(self.custom_title),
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
            lw = float(data.get("linewidth", 1.1))
        except (TypeError, ValueError):
            lw = 1.1
        lw = max(0.3, min(4.0, lw))
        color_scheme = data.get("color_scheme", "npa_blue")
        if color_scheme not in ("npa_blue", "black", "palette"):
            color_scheme = "npa_blue"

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
            linewidth=lw,
            color_scheme=color_scheme,
            show_grid=bool(data.get("show_grid", False)),
            show_title=bool(data.get("show_title", False)),
            custom_title=str(data.get("custom_title", "")),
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

    scale_map = {
        "us": (1e6, "Time (µs)"),
        "ms": (1e3, "Time (ms)"),
        "s": (1.0, "Time (s)"),
    }
    factor, label = scale_map.get(chosen, (1.0, "Time (s)"))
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


def extract_visible_slices(
    visualizer, target_width_px: int = 2400
) -> list[ChannelViewSlice]:
    """从 DataVisualizer 提取当前可见通道与缩放窗口内的真实数据切片。"""
    data = getattr(visualizer, "data", None)
    axes = getattr(visualizer, "axes", None) or []
    if data is None or not axes:
        return []

    fs = float(getattr(visualizer, "sampling_rate", 1.0) or 1.0)
    heights = getattr(visualizer, "subplot_heights", {}) or {}
    time_fallback = getattr(visualizer, "current_time_axis", None)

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

        for ax, ch in zip(axes, plot_channels):
            vals = data.get(ch)
            if not isinstance(vals, np.ndarray) or len(vals) == 0:
                continue
            x0, x1 = ax.get_xlim()
            y0, y1 = ax.get_ylim()
            xs, ys = _slice_channel(vals, time_data, fs, x0, x1, target_width_px)
            slices.append(
                ChannelViewSlice(
                    raw_name=str(ch),
                    x=xs,
                    y=ys,
                    xlim=(float(min(x0, x1)), float(max(x0, x1))),
                    ylim=(float(min(y0, y1)), float(max(y0, y1))),
                    height_ratio=float(heights.get(ch, 1.0)),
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
            return [
                ChannelViewSlice(
                    raw_name="Data",
                    x=xs,
                    y=ys,
                    xlim=(float(min(x0, x1)), float(max(x0, x1))),
                    ylim=(float(min(y0, y1)), float(max(y0, y1))),
                    height_ratio=1.0,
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
                slices.append(
                    ChannelViewSlice(
                        raw_name=str(name),
                        x=xs,
                        y=ys,
                        xlim=(float(min(x0, x1)), float(max(x0, x1))),
                        ylim=(float(min(y0, y1)), float(max(y0, y1))),
                        height_ratio=float(heights.get(name, 1.0)),
                    )
                )
    return slices


_EXPORT_RC = {
    "font.family": "sans-serif",
    "font.sans-serif": ["Arial", "Helvetica Neue", "DejaVu Sans"],
    "axes.edgecolor": "#1f2933",
    "axes.labelcolor": "#1f2933",
    "xtick.color": "#1f2933",
    "ytick.color": "#1f2933",
    "text.color": "#1f2933",
    "pdf.fonttype": 42,
    "ps.fonttype": 42,
    "svg.fonttype": "none",
}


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


def _pick_line_color(scheme: str, idx: int) -> str:
    if scheme == "black":
        return "#111827"
    if scheme == "palette":
        return MAIN_PLOT_PALETTE[idx % len(MAIN_PLOT_PALETTE)]
    return MAIN_PLOT_COLOR


def _draw_scale_bars(
    fig: Figure,
    ax,
    xlim: tuple[float, float],
    ylim: tuple[float, float],
    amp_unit: str,
    time_unit_str: str,
    draw_time_bar: bool,
    font_pt: float,
) -> None:
    tx0, tx1 = xlim
    vy0, vy1 = ylim
    tw = max(tx1 - tx0, 1e-12)
    vh = max(vy1 - vy0, 1e-12)
    bar_x = _nice_scale_length(tw)
    bar_y = _nice_scale_length(vh)

    corner_trans = ax.transData + ScaledTranslation(6.0 / 72.0, -6.0 / 72.0, fig.dpi_scale_trans)
    bar_kw = dict(color="#111827", linewidth=1.4, solid_capstyle="butt", clip_on=False, transform=corner_trans)

    ax.plot([tx1, tx1], [vy0, vy0 + bar_y], **bar_kw)
    amp_text = f"{_format_scale_num(bar_y)} {amp_unit}".strip()
    amp_trans = corner_trans + ScaledTranslation(4.0 / 72.0, 0.0, fig.dpi_scale_trans)
    ax.text(
        tx1,
        vy0 + 0.5 * bar_y,
        amp_text,
        transform=amp_trans,
        ha="left",
        va="center",
        fontsize=max(font_pt - 1.0, 6.5),
        color="#111827",
        clip_on=False,
    )

    if draw_time_bar:
        ax.plot([tx1 - bar_x, tx1], [vy0, vy0], **bar_kw)
        time_text = f"{_format_scale_num(bar_x)} {time_unit_str}".strip()
        time_trans = corner_trans + ScaledTranslation(0.0, -4.0 / 72.0, fig.dpi_scale_trans)
        ax.text(
            tx1 - 0.5 * bar_x,
            vy0,
            time_text,
            transform=time_trans,
            ha="center",
            va="top",
            fontsize=max(font_pt - 1.0, 6.5),
            color="#111827",
            clip_on=False,
        )


def render_publication_figure(
    slices: list[ChannelViewSlice],
    config: FigureExportConfig,
    target_size_in: tuple[float, float] | None = None,
) -> Figure:
    """将提取好的数据切片渲染为独立的出版/PPT 级离屏 Figure。"""
    active = []
    for s in slices:
        ov = config.channel_overrides.get(s.raw_name)
        if ov is None or ov.visible:
            active.append((s, ov))
    if not active:
        raise ValueError("No visible channels selected for export")

    spec = PRESET_SPECS.get(config.preset, PRESET_SPECS["ppt"])
    n = len(active)
    if target_size_in is not None:
        width_in, height_in = target_size_in
    else:
        width_in = spec["width_in"]
        height_in = (
            spec["single_height_in"]
            if n == 1
            else min(spec["max_height_in"], spec["per_channel_height_in"] * n)
        )
    font_pt = float(spec["font_pt"])
    ratios = [max(float(s.height_ratio), 0.2) for s, _ in active]

    with matplotlib.rc_context(_EXPORT_RC):
        layout_mode = "constrained" if config.style == "axes" else None
        fig = Figure(figsize=(width_in, height_in), dpi=config.dpi, facecolor="white", layout=layout_mode)
        FigureCanvasAgg(fig)
        gs = fig.add_gridspec(n, 1, height_ratios=ratios, hspace=0.14 if n > 1 else 0.0)

        prev_ax = None
        time_label = "Time (s)"
        for i, (sl, ov) in enumerate(active):
            ax = fig.add_subplot(gs[i, 0], sharex=prev_ax) if i > 0 else fig.add_subplot(gs[i, 0])
            ax.set_facecolor("white")
            prev_ax = ax

            scale_factor = ov.scale_factor if ov is not None else 1.0
            label = (ov.label.strip() if (ov is not None and ov.label.strip()) else clean_channel_label(sl.raw_name))

            xs, x_lim, time_label = scale_time_axis(sl.x, sl.xlim, config.zero_time, config.time_unit)
            ys = np.asarray(sl.y, dtype=np.float64) * scale_factor
            y_lim = (
                min(sl.ylim[0] * scale_factor, sl.ylim[1] * scale_factor),
                max(sl.ylim[0] * scale_factor, sl.ylim[1] * scale_factor),
            )
            if y_lim[1] <= y_lim[0]:
                y_lim = (y_lim[0] - 0.5, y_lim[1] + 0.5)

            color = _pick_line_color(config.color_scheme, i)
            ax.plot(xs, ys, linewidth=config.linewidth, color=color, antialiased=True)
            ax.set_xlim(x_lim)
            ax.set_ylim(y_lim)

            is_bottom = (i == n - 1)
            if config.style == "scalebar":
                for side in ("top", "right", "left", "bottom"):
                    ax.spines[side].set_visible(False)
                ax.set_xticks([])
                ax.set_yticks([])
                ax.grid(False)
                ax.set_ylabel(label, fontsize=font_pt, color="#1f2933", labelpad=8)
                amp_unit = _extract_unit_from_label(label)
                time_unit_str = _extract_unit_from_label(time_label)
                _draw_scale_bars(
                    fig, ax, x_lim, y_lim, amp_unit, time_unit_str, is_bottom, font_pt
                )
            else:
                ax.spines["top"].set_visible(False)
                ax.spines["right"].set_visible(False)
                for side in ("left", "bottom"):
                    ax.spines[side].set_color("#1f2933")
                    ax.spines[side].set_linewidth(0.95)
                ax.yaxis.set_major_locator(MaxNLocator(nbins=5))
                ax.xaxis.set_major_locator(MaxNLocator(nbins=6))
                try:
                    ax.ticklabel_format(useOffset=False, style="plain", axis="both")
                except AttributeError:
                    pass
                ax.tick_params(
                    axis="both",
                    labelsize=max(font_pt - 1.0, 6.5),
                    colors="#1f2933",
                    width=0.9,
                    length=3.5,
                )
                if config.show_grid:
                    ax.grid(True, linestyle="-", linewidth=0.5, color="#e5e7eb", alpha=1.0)
                    ax.set_axisbelow(True)
                else:
                    ax.grid(False)
                ax.set_ylabel(label, fontsize=font_pt, color="#1f2933", labelpad=6)
                if is_bottom:
                    ax.set_xlabel(time_label, fontsize=font_pt, color="#1f2933", labelpad=5)
                else:
                    ax.tick_params(labelbottom=False)

        if config.show_title and config.custom_title.strip():
            fig.suptitle(
                config.custom_title.strip(),
                fontsize=font_pt + 1.0,
                fontweight="bold",
                color="#1f2933",
            )

        if config.style == "scalebar":
            fig.subplots_adjust(
                left=0.14,
                right=0.84,
                bottom=0.16,
                top=0.90 if (config.show_title and config.custom_title.strip()) else 0.96,
                hspace=0.22,
            )

    return fig


def render_figure_to_png_bytes(fig: Figure, dpi: int) -> bytes:
    """将离屏 Figure 导出为高 DPI PNG 字节流。"""
    buf = BytesIO()
    with matplotlib.rc_context(_EXPORT_RC):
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
    with matplotlib.rc_context(_EXPORT_RC):
        fig.savefig(
            path,
            format=fmt,
            dpi=int(dpi),
            bbox_inches="tight",
            pad_inches=0.06,
            facecolor="white",
            edgecolor="none",
        )
