# 一键复制论文/PPT 级当前视图设计文档（Copy Publication Figure）

**日期：** 2026-11-24  
**分支：** `event_detection`  
**状态：** 已确认设计，待实现  

---

## 1. 目标与范围

为 NPA3 主窗口增加“一键复制当前视图到剪切板”能力，将主窗口当前正在查看的电生理波形切片（或显微镜图像）渲染为可直接粘贴进 PPT 或论文草稿的高分辨率、排版规范的科研图形，解决直接截屏带来的清晰度低、坐标单位不清晰、文件名与屏幕网格干扰等问题。

### 核心要求
- **真正一键复制**：主工具栏点击 `Copy Figure`（或按 `Ctrl+Shift+C` / macOS `Cmd+Shift+C`）立刻渲染写入剪切板并在状态栏提示结果，不打断工作流。
- **可选预览与设置弹窗**：点击旁边的 `Figure Style` 按钮打开单窗口实时预览与配置弹窗，支持切换 `Classic Axes`（默认）与 `Scale Bar`、预设尺寸（PPT / 单栏 / 双栏）、DPI（300 / 600）、时间归零、时间单位自动缩放、通道改名与量纲倍率换算、以及直接另存为 `.png` / `.svg` / `.pdf`。
- **所见即所得切片**：默认导出主窗口当前可见通道与当前 `xlim` / `ylim` 可见区间内的真实数据切片，并完全保留主窗口屏幕状态不被污染。
- **图像模式兼容**：主窗口处于显微镜图像预览模式时，点击 `Copy Figure` 直接把当前经亮度/对比度调整后的完整高清图像写入剪切板。

---

## 2. 总体架构

采用**独立离屏重绘核心（`core/figure_exporter.py`） + 按需打开的预览设置弹窗（`gui/components/copy_figure_dialog.py`） + 主窗口工具栏与快捷键集成（`gui/main_window.py`）**：

```text
主窗口点击 Copy Figure / Ctrl+Shift+C
  ├── 当前为 Image 模式
  │     └── 读取 ImageViewerWidget 当前图像与亮度/对比度窗口
  │           └── apply_display_adjustments() -> uint8 QImage -> QClipboard
  └── 当前为 Time-Series 模式
        ├── extract_visible_slices(visualizer, target_width_px)
        │     └── 从原始数组按当前 xlim/ylim 切片（超 5 万点用 MinMaxDecimator 按导出宽重采样）
        └── render_publication_figure(slices, FigureExportConfig)
              ├── Classic Open Axes (默认): 左/下开放坐标轴、去网格、稀疏刻度、规范单位
              └── Scale Bar: 隐藏外框，右下角精确数据长度 L 型比例尺
                    └── 写入 PNG (300/600 DPI) + QImage 到 QClipboard（可选保存 PNG/SVG/PDF）
```

---

## 3. 模块详细设计

### 3.1 切片提取、单位清理与离屏渲染（`core/figure_exporter.py`）

#### 数据结构
- `@dataclass class ChannelViewSlice`：
  - `raw_name: str`
  - `x: np.ndarray`、`y: np.ndarray`（对应当前可见窗口切片，单调时间轴两端各保留 1 个边界点避免曲线被提前截断）
  - `xlim: tuple[float, float]`、`ylim: tuple[float, float]`
  - `height_ratio: float`
- `@dataclass class ChannelOverride`：
  - `visible: bool = True`
  - `label: str = ""`（为空时使用清理后的默认标签）
  - `scale_factor: float = 1.0`（导出倍率，如 `1000.0` 将 `nA` 换算为 `pA`）
- `@dataclass class FigureExportConfig`：
  - `style: str = "axes"`（`"axes"` | `"scalebar"`）
  - `preset: str = "ppt"`（`"ppt"` | `"paper_single"` | `"paper_double"`）
  - `dpi: int = 300`（`300` | `600`）
  - `zero_time: bool = True`
  - `time_unit: str = "auto"`（`"auto"` | `"us"` | `"ms"` | `"s"`）
  - `linewidth: float = 1.1`
  - `color_scheme: str = "npa_blue"`（`"npa_blue"` | `"black"` | `"palette"`）
  - `show_grid: bool = False`
  - `show_title: bool = False`
  - `custom_title: str = ""`
  - `channel_overrides: dict[str, ChannelOverride]`
  - `to_dict()` / `from_dict(d)`：供 `ConfigManager` 安全序列化与反序列化。

#### 预设规格表
| 预设 (`preset`) | 宽度 (in) | 默认高度计算（1 通道 / 多通道） | 基准字号 (pt) | 默认推荐 DPI |
|---|---|---|---|---|
| `ppt` | `6.5` | `3.6` / `min(6.8, 2.2 * n)` | `11.0` | `300` |
| `paper_single` | `88 / 25.4` (`3.46`) | `2.3` / `min(5.5, 1.55 * n)` | `7.5` | `600` |
| `paper_double` | `180 / 25.4` (`7.09`) | `3.2` / `min(6.8, 1.9 * n)` | `8.0` | `600` |

#### 核心纯函数与渲染规则
1. `clean_channel_label(raw_name: str) -> str`：
   - 若含 `"/"`（如 `"Dev1/Current (nA)"`），剥离前缀并保留末端部分；对 `"Untitled"` / `"Untitled 1"` 这类空占位名在无意义时转为简洁名称（如 `"Untitled 1"` -> `"Channel 2"` 或保留末尾可读名称），避免出现 `Dev1/` 等硬件路径噪声。
2. `scale_time_axis(x: np.ndarray, xlim: tuple[float, float], zero_time: bool, unit: str) -> tuple[np.ndarray, tuple[float, float], str]`：
   - 若 `zero_time` 为 `True`，计算 `x - lo` 与 `(0.0, hi - lo)`；否则保持原时间区间 `(lo, hi)`。
   - 根据时间跨度 `span` 选择倍率与单位标签：
     - `"auto"`：`span < 1e-3` 选 `"us"`（`× 1e6`，标签 `"Time (µs)"`）；`span < 1.0` 选 `"ms"`（`× 1e3`，标签 `"Time (ms)"`）；否则 `"s"`（`× 1.0`，标签 `"Time (s)"`）。
3. `extract_visible_slices(visualizer, target_width_px: int = 2400) -> list[ChannelViewSlice]`：
   - 兼容 `dict`、`1D np.ndarray`、`2D np.ndarray`（与 `DataVisualizer.plot_data` 一致）。
   - 对于单调时间轴，用 `np.searchsorted` 在 $O(\log N)$ 内切片；若切片长度仍 `> MIN_POINTS_FOR_DECIMATION` (`50_000`)，复用 `MinMaxDecimator.select_visible(x0, x1, target_width_px)`（新增于 `core/plot_decimation.py`，只返回可见区间的极值点，不带范围外粗包络）保证大跨度导出依然保留所有尖峰。
4. `render_publication_figure(slices, config) -> Figure`：
   - 构造独立 `matplotlib.figure.Figure(figsize=(w, h), dpi=config.dpi, facecolor="white")`，不修改全局 `plt.rcParams`。
   - **Classic Open Axes (`style == "axes"`)**：
     - 白底画布，隐藏 `top` 和 `right` spine；保留 `left` 和 `bottom`（`#1f2933`，线宽 `0.9 pt`），`MaxNLocator(nbins=5)` 控制刻度数量，禁用繁琐偏移文本；仅在 `config.show_grid` 时绘制极浅辅助网格。
     - 多通道垂直堆叠共享 X 轴，中间子图隐藏底轴刻度标签与冗余 `Time` 标签。
   - **Scale Bar (`style == "scalebar"`)**：
     - 隐藏四边 spine 与全部刻度线/数字，仅在每个子图左侧居中标注简洁通道名称。
     - 通过 `ax.transData + ScaledTranslation(6/72, -6/72, fig.dpi_scale_trans)` 在数据右下角外侧 6 pt 处绘制精确数据长度的 L 型比例尺（按 `1/2/5 × 10^k` 自动取约占跨度 `18%–25%` 的整数值），各子图绘制各自垂直幅值比例尺，底部子图绘制共用水平时间比例尺。
5. `render_figure_to_png_bytes(fig, dpi: int) -> bytes` 与 `save_figure_to_file(fig, path: str, dpi: int) -> None`：
   - 在 `matplotlib.rc_context({"pdf.fonttype": 42, "svg.fonttype": "none", "font.sans-serif": ["Arial", "Helvetica Neue", "DejaVu Sans"]})` 下保存，使用 `bbox_inches="tight", pad_inches=0.06, facecolor="white"`。

---

### 3.2 剪切板写入与预览设置弹窗（`gui/components/copy_figure_dialog.py`）

1. **剪切板写入辅助函数**（放入 `core/figure_exporter.py` 或 UI 导出工具中，GUI 层调用）：
   - `copy_png_bytes_to_clipboard(png_bytes: bytes) -> tuple[int, int]`：将 PNG 写入 `QMimeData.setData("image/png", png_bytes)` 与 `QMimeData.setImageData(qimage)` 后置入 `QApplication.clipboard()`，返回像素宽高 `(w, h)`。
   - `copy_image_data_to_clipboard(arr_u8: np.ndarray) -> tuple[int, int]`：由 `ImageViewerWidget.render_adjusted_array()` 提供的连续 `uint8` 数组转为 `QImage` / PNG 写入剪切板。
2. **`CopyFigureDialog(QDialog)`**：
   - 接收 `(slices, config, parent=None)`，采用左右两栏布局并应用 `gui/styles.py` 的统一外观：
     - **左侧参数面板**：`Preset`、`Style`、`Color`、`Line Width`、`DPI`、`Zero Time`、`Time Unit`、`Show Grid`、`Title` 开关与输入框，以及当前可见通道列表（每行含复选框、可编辑轴名称输入框、倍率选择 `×1 / ×1000 / ×0.001`）。
     - **右侧预览区**：白底卡片中嵌入 `FigureCanvasQTAgg`，每次改动参数通过 120 ms 防抖定时器调用 `render_publication_figure` 更新预览。
     - **底部按钮**：`Reset Defaults`、`Export File…`（调用 `QFileDialog.getSaveFileName` 支持 `.png` / `.svg` / `.pdf`）、`Save Settings`、`Copy & Close`（主操作按钮，保存设置并立即复制到剪切板关闭弹窗）。

---

### 3.3 主窗口集成与边界保护（`gui/main_window.py`）

- 在 `createToolbar` 增加 `Copy Figure`（绑定 `copy_current_view` 与快捷键 `Ctrl+Shift+C`）与 `Figure Style`（绑定 `open_copy_figure_dialog`）。
- `_set_view_mode` 中：
  - `"timeseries"` 模式：`Copy Figure` 与 `Figure Style` 均启用。
  - `"image"` 模式：`Copy Figure` 保持启用，`Figure Style` 禁用并提示 `"Style settings apply to curve figures"`。
- `copy_current_view()`：
  - 图像模式：校验 `image_viewer._image_data` 非空，直接调用剪切板复制当前调整后的全图并在状态栏提示；
  - 时序模式：校验 `visualizer.data` 非空，按 `ConfigManager` 中的 `'figure_export'` 配置（仅对当前存在的通道匹配 `channel_overrides`）执行 `extract_visible_slices` → `render_publication_figure` → `copy_png_bytes_to_clipboard`，状态栏显示成功信息与像素尺寸。
  - 空状态：弹出提示请先加载文件。

---

## 4. 测试与验收

- **`tests/test_figure_exporter.py`**：验证 `MinMaxDecimator.select_visible`、`extract_visible_slices`（`dict`/`1D`/`2D`/放大区间裁剪/超 5 万点保真降采样）、`clean_channel_label`、`scale_time_axis`（`µs`/`ms`/`s` 与归零）、`Classic Axes` 与 `Scale Bar` 离屏渲染、PNG 物理 DPI 元数据以及 `.svg`/`.pdf` 导出。
- **`tests/test_copy_figure_ui.py`**（`QT_QPA_PLATFORM=offscreen`）：验证 `CopyFigureDialog` 参数联动/实时预览/导出文件/写入剪切板，以及 `FileExplorerApp` 在空状态、时序缩放区间复制（剪切板有效图像且不改变主画布状态）、图像模式调节对比度后复制与 `Figure Style` 按钮禁用/恢复状态。
- 回归命令：`QT_QPA_PLATFORM=offscreen ./venv/bin/python -m pytest --import-mode=importlib tests/ -v`。
