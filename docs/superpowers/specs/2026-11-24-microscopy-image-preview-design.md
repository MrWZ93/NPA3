# 显微镜照片预览设计文档（Microscopy Image Preview）

**日期：** 2026-11-24  
**分支：** `event_detection`  
**状态：** 待审阅  

---

## 1. 目标与范围

为 NPA3 主窗口增加显微镜及常见位图图像的原地预览能力，使实验文件夹中的电生理记录文件与显微镜照片可以在同一文件浏览器中浏览、查看元数据与记录笔记。

### 支持范围
- **支持格式**（扩展名大小写不敏感）：`.tif`、`.tiff`（含 Nikon NIS-Elements 等 OME-TIFF）、`.png`、`.jpg`、`.jpeg`、`.bmp`。
- **像素格式**：优先支持单帧 8-bit 灰度与 RGB / RGBA 彩色图像；对意外打开的高位深灰度 TIFF（如 16-bit）和多帧 TIFF 提供安全兜底显示（仅读取第 1 帧并按动态范围映射），避免程序崩溃。
- **预览位置与核心交互**：在主窗口中央区域直接切换为专用图像视图，支持滚轮以光标为中心缩放、左键拖拽平移、`Fit` / `1:1` 切换、实时像素坐标与原始数值读数、无损亮度/对比度调节及一键 `Auto`（Auto Contrast）与 `Reset`。
- **右侧面板联动**：`Info` 显示图像基础属性及解析后的 OME-XML 显微镜元数据；`Notes` 正常加载与保存图像文件笔记。

### 非目标（不在本次范围内）
- 不支持 Nikon 原生 `.nd2` 文件（不引入额外第三方解码依赖）。
- 不实现多帧 / 多通道 Z-stack 或 time-lapse 播放控制 UI。
- 不实现伪彩 LUT 切换、图像旋转/裁剪编辑或将预览调整写回原磁盘文件。
- “一键复制当前视图到剪切板（高水平论文/PPT 规范图形）”作为独立子项目后续单独设计与实现。

---

## 2. 总体架构

采用**独立图像加载/元数据模块 + 中央区域 `QStackedWidget` 切换专用 PyQt `QGraphicsView` 预览组件**的架构，不修改现有 `DataVisualizer` 与 `FileDataProcessor` 的一维时序处理路径：

```text
左侧文件列表 (main_window.file_list)
  ├── 时序文件 (.tdms / .h5 / .abf / .csv)
  │     └── FileDataProcessor.load_file()
  │           └── _set_view_mode("timeseries")
  │                 ├── header_stack[0]: NavigationToolbar
  │                 ├── center_stack[0]: DataVisualizer (Matplotlib)
  │                 └── Process / View / 时序分析工具全部可用
  └── 图像文件 (.tif / .tiff / .png / .jpg / .jpeg / .bmp)
        └── core.image_loader.load_image()
              └── _set_view_mode("image")
                    ├── header_stack[1]: ImageViewerWidget.toolbar
                    ├── center_stack[1]: ImageViewerWidget (QGraphicsView)
                    ├── Info 更新图像与 OME-XML 元数据；Notes 正常使用
                    └── Process / View 与时序分析工具安全禁用
```

---

## 3. 模块详细设计

### 3.1 图像加载、OME-XML 解析与显示映射（`core/image_loader.py`）

新建 `core/image_loader.py`，依赖现有 `Pillow`、`numpy` 与标准库 `xml.etree.ElementTree`（纯离线解析，不发起网络请求）。

#### 公共常量与数据结构
- `DATA_EXTENSIONS = {'.tdms', '.h5', '.abf', '.csv'}`
- `IMAGE_EXTENSIONS = {'.tif', '.tiff', '.png', '.jpg', '.jpeg', '.bmp'}`
- `is_image_file(file_path: str) -> bool`：按小写扩展名判断是否为支持的图像文件。
- `@dataclass class ImageData`：
  - `array: np.ndarray`：内存只读原始像素数组。灰度为 `(H, W)`；彩色为 `(H, W, 3)`（RGB）或 `(H, W, 4)`（RGBA）。
  - `mode: str`：标准化模式字符串，如 `"L"`、`"RGB"`、`"RGBA"`、`"I;16"`。
  - `width: int`、`height: int`
  - `bit_depth: int`：单通道位深（如 `8`、`16`、`32`）。
  - `n_frames: int`：帧数（单帧为 `1`）。
  - `default_window: tuple[float, float]`：默认显示窗口。8-bit 图像为 `(0.0, 255.0)`；高位深图像默认取 `(min, max)`（若为常数图则 `(min, min + 1.0)`），保证首次显示立即可见。

#### 图像加载接口
- `load_image(file_path: str) -> tuple[bool, ImageData | None, dict[str, str]]`
  1. 校验文件存在与可读性；用 `with Image.open(file_path) as im:` 读取。
  2. 记录 `n_frames = getattr(im, "n_frames", 1)`；若 `n_frames > 1`，显式 `im.seek(0)` 仅取第 1 帧，并先从原始 `im` 提取 `info` / TIFF `tag_v2` / OME-XML 元数据（避免后续旋转拷贝丢失扩展标签）。
  3. 检查 EXIF Orientation（tag `274`），仅当存在非 `1` 的方向标记时调用 `ImageOps.exif_transpose(im)` 自动转正；普通科研 TIFF 保持原方向。
  4. 调用 `im.load()` 并转换到受支持数组：
     - `"1"` 转为 `"L"`（`uint8` `0/255`）；
     - `"P"` 根据是否含透明信息转为 `"RGBA"` 或 `"RGB"`；
     - `"LA"` 转为 `"RGBA"`；`"CMYK"` / `"YCbCr"` 转为 `"RGB"`；
     - `"L"`、`"RGB"`、`"RGBA"` 直接复制为独立 `np.ndarray`（`uint8`）；
     - `"I;16"` / `"I;16L"` / `"I;16B"` / `"I;16S"` / `"I"` / `"F"` 保留数值型 `np.ndarray` 副本，确保悬停读数保留原始像素强度；
     - 校验 `width > 0` 且 `height > 0`。
  5. 提取信息字典 `info_dict`（键名使用英文以匹配 `FileDetailsTab.update_info`）：
     - 基础字段：`File Type`（有 OME-XML 时为 `"Image (OME-TIFF)"`，否则 `"Image (<FORMAT>)"`）、`File Path`、`File Size`（小于 1 MB 用 `KB`，否则 `MB`）、`Modified Time`、`Dimensions`（`"{w} × {h} px"`）、`Color Mode`（如 `"8-bit Grayscale"`、`"RGB (24-bit)"`、`"RGBA (32-bit)"`、`"16-bit Grayscale"`）。
     - 条件字段：`Frames`（仅 `n_frames > 1` 时显示 `"{n} (showing frame 1)"`）、`Resolution`（存在正数 DPI 时显示）。
     - OME-XML 元数据（读取 TIFF tag `270` `ImageDescription` 或 `im.info` 中的 XML 字符串）：使用 `ElementTree` 解析并忽略命名空间前缀差异，提取非空且非无效占位值（过滤 `-1`、`-1.0`、`-1.000000`）：
       - `Acquisition Date`（`<AcquisitionDate>`）
       - `Objective`（`<Objective>` 的 `Model` / `NominalMagnification`）
       - `Channel`（`<Channel>` 的 `Name` / `AcquisitionMode`）
       - `<Image>/<Description>` 内的键值行（如 Nikon NIS-Elements 常见的 `Camera Name`、`Modality`、`Exposure`、`Gain`、`Noise Reduction`）
       - 若 `<Plane>` 含有效 `ExposureTime` 且前面未提取 `Exposure`，作为补充字段展示。
     - 非 OME-XML 的普通可读 `ImageDescription` 可作为 `Description` 展示（过长时截断）；忽略二进制私有 TIFF tag（如 `65330`–`65332`）。
  6. 失败处理：路径不存在、无权限、文件损坏或无法解码时，返回 `(False, None, {"Error": str(exc)})`。

#### 纯函数显示映射（无损、可独立单测）
- `compute_auto_window(array: np.ndarray, low_pct: float = 0.5, high_pct: float = 99.5) -> tuple[float, float]`
  - 灰度图直接取全部有限值；RGB / RGBA（`ndim == 3` 且通道数 ≥ 3）先按亮度 `0.299 * R + 0.587 * G + 0.114 * B` 计算标量分布再求分位数，保持色彩白平衡不被单通道拉伸破坏。
  - 计算 `[p_low, p_high]`；若 `p_high <= p_low`，退回到 `(min_val, max_val)`；若仍相等（常数图像），返回 `(min_val, min_val + 1.0)` 防止除零。
- `apply_display_adjustments(array: np.ndarray, vmin: float, vmax: float, brightness: float = 0.0, contrast: float = 1.0) -> np.ndarray`
  - 仅在内存中返回 `np.ascontiguousarray(..., dtype=np.uint8)`，绝不修改输入 `array`。
  - `brightness` 取值 `[-100.0, 100.0]`（归一化偏移 `brightness / 100.0`）；`contrast` 为正增益系数（默认 `1.0`，UI 滑块 `[-100, 100]` 按 `2.0 ** (val / 50.0)` 映射到 `[0.25, 4.0]`）。
  - 计算公式：
    ```python
    span = vmax - vmin if vmax > vmin else 1.0
    norm = (data_f32 - vmin) / span
    adjusted = (norm - 0.5) * contrast + 0.5 + (brightness / 100.0)
    out = np.clip(np.rint(adjusted * 255.0), 0, 255).astype(np.uint8)
    ```
  - 若为 RGBA `(H, W, 4)`，只对前 3 个通道做亮度/对比度映射，第 4 个 Alpha 通道裁剪为 `uint8` 后原样保留。

---

### 3.2 图像预览组件（`gui/components/image_viewer.py`）

新建 `ImageViewerWidget(QWidget)`，视觉风格复用 `gui/styles.py` 的 `UI` 配色、`variant="tool"` 按钮与 `#plotCard` 卡片规范。

#### 内部结构
1. **`self.toolbar`（`QWidget`）**：由 `main_window.py` 放入 `plot_header` 的 `header_stack` 第 1 页，保持单行紧凑布局：
   - 视图控制：`Fit` 按钮、`1:1` 按钮、缩放百分比只读标签（`zoom_label`，如 `75%`）。
   - 分隔线。
   - 亮度/对比度控制：`Auto` 按钮（Auto Contrast）、`Brightness` 滑块（`-100..100`，默认 `0`）、`Contrast` 滑块（`-100..100`，默认 `0`）、`Reset` 按钮（仅重置亮度/对比度及显示窗口到 `default_window`）。
2. **`_ImageGraphicsView(QGraphicsView)` + `QGraphicsScene` + `QGraphicsPixmapItem`**：
   - `DragMode.ScrollHandDrag`，`TransformationAnchor.AnchorUnderMouse`，`ResizeAnchor.AnchorViewCenter`。
   - 滚轮事件以光标位置为中心缩放（因子 `1.15` / `1/1.15`），缩放倍率限制在 `[0.05, 32.0]`；手动缩放后退出 `_fit_mode`。
   - 鼠标双击画布在 `Fit` 与 `1:1` 之间切换。
   - `resizeEvent`：当 `_fit_mode` 为 `True` 且存在当前图像时，自动调用 `fitInView` 适配新视口尺寸（例如折叠/展开侧边栏或缩放主窗口时）。
   - 插值模式：当前缩放倍率 `< 3.0` 使用 `SmoothTransformation`；`>= 3.0` 自动切换为 `FastTransformation`（最近邻像素块显示）。
   - 鼠标悬停：开启 `setMouseTracking(True)`，将视口坐标映射到图像像素整数坐标 `(ix, iy)`；若在图像边界内，读取 `ImageData.array` 原始值并通过底部状态条右侧显示：
     - 灰度：`x={ix}, y={iy}  |  val={val}`
     - RGB：`x={ix}, y={iy}  |  RGB=({r}, {g}, {b})`
     - RGBA：`x={ix}, y={iy}  |  RGBA=({r}, {g}, {b}, {a})`
     - 离开图像区域时清空右侧实时坐标读数。
3. **底部状态条**：
   - 左侧固定显示当前图像摘要：`{title}  |  {width} × {height} px  |  {bit_depth}-bit {mode}`；右侧显示悬停坐标与原始像素值。

#### 内存安全规则
- 由 `apply_display_adjustments` 生成的 `uint8` 数组需保证 `C_CONTIGUOUS`；构造 `QImage` 时显式传入 `bytes_per_line`（`w` / `w * 3` / `w * 4`），紧接着调用 `QPixmap.fromImage(qimg.copy())` 完成像素拷贝后再交给 `QGraphicsPixmapItem`，避免 Python GC 回收底层 buffer 导致崩溃或显示花屏。

---

### 3.3 主窗口集成与模式隔离（`gui/main_window.py`、`gui/main_window_extension.py`）

#### 文件浏览器（`left_widget`）
- `load_folder_contents` 收录条件扩展为 `ext in DATA_EXTENSIONS or is_image_file(item)`。
- 在 `__init__` 中绘制统一的 16×16 `self._image_icon`（确保 macOS 与无头环境下图标一致可见），`load_folder_contents` 为图像文件使用该图标，保持 `UserRole` 存完整路径以复用 `navigation_history` 高亮与右键菜单（`Copy File` / `Copy Path` / `Open File Location`）。

#### 中央切换与状态管理
- `plot_header_layout` 两端保留 `left_toggle_btn`（`◀`）与 `right_toggle_btn`（`▶`），中间放入 `self.header_stack = QStackedWidget()`（page 0 为 `self.toolbar`，page 1 为 `self.image_viewer.toolbar`）。
- `plot_card_layout` 内放入 `self.center_stack = QStackedWidget()`（page 0 为 `self.visualizer`，page 1 为 `self.image_viewer`）。
- 保留 `self.visualizer` 与 `self.toolbar` 原有实例属性以兼容已有调用与测试。
- 工具栏按钮引用保存为 `self._timeseries_toolbar_buttons`（`Process Data`、`Save Results`、`PSD Analyzer`、`Curve Fit`、`Spikes Detector`、`Histogram`）及其原始 tooltip。
- 新增 `_set_view_mode(mode: Literal["timeseries", "image"])`：
  - 切换到 `"image"`：
    - `self.header_stack.setCurrentIndex(1)`，`self.center_stack.setCurrentIndex(1)`；
    - 禁用右侧 `Process`（index 1）和 `View`（index 2）标签页，若当前选中这二者之一则切回 `Info`（index 0）；`Info` 与 `Notes` 保持可用；
    - 禁用 `self._timeseries_toolbar_buttons`，tooltip 提示 `"Available for time-series data files"`；`Open Folder`、`Set Default Path`、`Help` 保持可用。
  - 切换到 `"timeseries"`：
    - `self.header_stack.setCurrentIndex(0)`，`self.center_stack.setCurrentIndex(0)`；
    - 启用 `Process`、`View` 标签页及所有时序工具栏按钮并恢复原有 tooltip。

#### 文件选择与错误处理流程
- `on_file_selected(item)`：
  - 若 `is_image_file(file_path)`：
    1. 调用 `success, image_data, info = load_image(file_path)`；
    2. 若 `not success`：弹出 `QMessageBox.warning`，**直接返回且不改变当前视图模式、不清空原有数据**；
    3. 若 `success`：清空时序状态（`processed_data = None`、`data_processor.current_data = None`、`visualizer.data = None`、`visualizer.original_data = None`），记录 `current_file_path = file_path`，调用 `_set_view_mode("image")`，调用 `image_viewer.set_image(image_data, title=os.path.basename(file_path))`，刷新 `details_tab.update_info(info)` 与 `notes_tab.load_file_note(file_path)`，并在状态栏提示 `Loaded image: {name} ({w}×{h})`。
  - 若 `ext in DATA_EXTENSIONS`：调用 `data_processor.load_file(file_path)`，仅在 `success` 后调用 `_set_view_mode("timeseries")` 并走原绘图流程。
- `on_processed_file_selected(item)`：在 `data_processor.load_file(file_path)` 成功后同样调用 `_set_view_mode("timeseries")` 再绘图，确保从图像切回右侧已处理 `.h5` 文件时正常恢复曲线视图。
- 同步更新 `main_window.show_help` 与 `main_window_extension.show_about` 的支持文件格式列表。

---

## 4. 测试与验收

### 单元测试：`tests/test_image_loader.py`
- 构造测试图像验证：`.png`、`.jpg`（含 EXIF Orientation=6 转正）、`.bmp`、8-bit 灰度 `.tif`、RGB / RGBA `.tif`、16-bit 灰度 `.tif` 兜底、多帧 `.tif` 仅读取第 1 帧并输出 `Frames` 说明。
- 构造含标准 OME-XML（包含相机、物镜、模式、曝光、增益、采集时间及 `-1.000000` 无效值）的 `.tif` 验证元数据提取结果与占位值过滤；验证非文本私有 tag 不污染输出。
- 验证缺失文件与损坏文件返回 `(False, None, {"Error": ...})`。
- 验证 `compute_auto_window` 与 `apply_display_adjustments`：0–255 裁剪、亮度/对比度增减方向、RGBA Alpha 保留、常数图像不除零、原数组只读不被修改。

### 无头 GUI 集成测试：`tests/test_image_preview_ui.py`（`QT_QPA_PLATFORM=offscreen`）
- `ImageViewerWidget`：`set_image` 初始自适应缩放、`zoom_actual_size` 切到 `100%`、`fit_to_window` 恢复、`apply_auto_contrast` 与 `reset_adjustments` 更新像素及滑块复位、悬停像素坐标与原始灰度/RGB 读数格式化。
- `FileExplorerApp`：加载同时包含 `.csv` 与 `.tif`/`.png` 的临时目录，验证图像文件正常入列并使用独立图标；选中 `.tif` 后切换到图像模式（`center_stack` / `header_stack` 为索引 1、`Info` 包含 OME 信息、`Notes` 可记录并持久化笔记、`Process`/`View` 与时序工具按钮禁用）；打开损坏图片保留当前模式不崩溃；再点击 `.csv` 与右侧 `.h5` 正常恢复时序模式及所有处理/分析工具可用状态。

### 统一回归命令
```bash
QT_QPA_PLATFORM=offscreen ./venv/bin/python -m pytest --import-mode=importlib tests/
```
