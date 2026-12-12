# NPA3 - 神经物理数据可视化与分析工具

## 项目概览

**项目名称：** NPA3 - Neural Physics Data Visualization and Analysis Tool  
**开发者：** mr.curlyw  
**当前版本：** 3.6 (分支 `event_detection`，基于 `v3.6_psd` ← `v3.5_ui_unify` ← `v3.4_conductance_dialogs` ← `ui_polish` ← `plot_decimation`，均未合并到 main)  
**项目性质：** 个人持续优化项目  
**最后更新：** 2026-12-11（NPA4 开发中：`4.0.0a1`，分支 `npa4`，见下方"NPA4"一节和 `CHANGELOG.md`）  
**开发语言：** Python 3.13  

> **B 线（分支 `arch-ux`）说明，2026-12-13。** 本文件下方多为 v3.x 和 NPA4 的历史说明。当前架构、数据流和各模块职责以 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) 为准，进度与恢复入口见 [docs/HANDOFF.md](docs/HANDOFF.md) 和 [docs/project/ROADMAP.md](docs/project/ROADMAP.md)，安装与测试命令见 [README.md](README.md)。

## 项目描述

NPA3是一个功能强大的多格式神经物理数据可视化与分析工具，专门用于处理和分析实验数据。项目采用模块化设计，提供直观的图形界面，集成了数据可视化、处理和高级分析功能。

## 核心功能模块

### 🔧 数据处理核心
- **多格式支持**: TDMS、H5、ABF、CSV等实验数据格式；支持 `.tif`/`.tiff`（含 OME-TIFF）、`.png`、`.jpg`/`.jpeg`、`.bmp` 显微镜及位图图像预览
- **专业CSV加载器**: 优化的示波器CSV格式支持和大文件处理
- **数据处理工具**: 低通/高通滤波、基线校正、数据裁剪、工频噪音过滤
- **图像预览与元数据**: `core/image_loader.py` 读取图像与 OME-XML 采集信息，无损预览映射
- **文件系统模型**: 智能文件管理和组织

### 🖥️ 图形界面系统
- **主窗口**: 三区域布局设计 (文件浏览器 + 可视化/图像预览切换区域 + 处理文件区域)
- **可折叠侧边栏**: 支持左右侧边栏折叠以专注于可视化
- **标签页系统**: 数据处理、笔记管理等功能模块
- **现代化样式**: 基于Fusion风格的自定义样式系统

### 📊 高级分析工具

#### PSD分析器 (`psd_analyzer/`)
- 功率谱密度分析
- 多线程数据处理
- 专业的PSD可视化界面
- 支持参数调整和结果导出

#### 曲线拟合工具 (`fitter_dialog/`)
- **简单拟合器**: 基础曲线拟合功能
- **纳米孔计算器**: 专门的纳米孔数据分析工具
- 多种拟合算法支持
- 拟合参数可视化展示

#### 直方图分析器 (`histogram/`)
- **最新功能**: 新增cursor交互功能 (2025-09-03)
- **数据管理**: 完整的数据处理和导出工具
- **交互式控制**: 实时参数调整和可视化
- **一键复制**: 图像快速复制功能
- **拟合信息面板**: 可隐藏/显示的拟合结果展示
- **错误处理**: 支持NaN和Inf数据的处理

#### 峰值检测器 (`spikes_detector/`)
- **事件检测**: 双阈值 (Schmitt) / CUSUM，参考 Nanoscope（见下方"事件检测"说明）
- **台阶识别**: Levels 标签页，基于检测事件做一维高斯混合定电平与理想化（见下方"台阶识别"说明）
- **手动选择**: 交互式峰值选择模式
- **可视化展示**: 专业的峰值分析图表

### 🗂️ 文件与笔记管理
- **笔记系统**: 为数据文件添加注释和分析记录
- **文件索引**: JSON格式的笔记索引管理
- **处理文件追踪**: 已处理文件的状态管理和组织

## 技术架构

### 核心依赖
```
PyQt6==6.8.1          # 现代化GUI框架
numpy==2.2.3           # 数值计算核心
pandas==2.2.3          # 数据处理
matplotlib==3.10.1     # 可视化引擎
scipy==1.17.1          # 科学计算
h5py==3.13.0          # HDF5文件支持
pillow==11.1.0         # 图像处理支持
```

### 专业格式支持
```
npTDMS==1.10.0         # TDMS格式支持
pyabf==2.3.8           # ABF格式支持
```

### 项目结构（B 线 arch-ux）
```
main.py                        # 应用程序入口
core/                          # 不依赖界面的数据与算法（少数模块仍含 Qt 控件，待 B8 分层整理）
  data_processor.py            # FileDataProcessor：当前数据、加载调度与回滚、处理、H5 保存
  data_context.py              # 分析快照 DataContext 与通道单位信息
  units.py                     # 统一物理单位表与换算
  h5_save.py                   # H5 安全写入（临时文件、读回核对、替换）
  loaders/                     # tdms / h5 / abf / csv 读取与通道数限制
  processing/                  # 裁切、滤波、基线、电导等处理算法
  processing_chain.py、processing_ops.py   # 非破坏式处理链与操作标识
  lda_recording.py、load_oscilloscope_csv.py、image_loader.py
  analysis/                    # Spikes 工作台分析库
gui/
  main_window.py               # 主窗口（文件、视图、处理会话、分析窗口路由）
  main_window_extension.py     # 菜单栏定义（显式转调）
  tabs.py、process_controls.py # View / Process 面板
  channel_units.py             # 补单位对话框
  components/                  # histogram、psd_analyzer、fitter_dialog、spikes_detector、copy_figure 等工具窗口
  styles.py                    # 界面样式
api/                           # 本机接口与 MCP 适配器
utils/                         # 配置、笔记、文件工具
tests/                         # 自动测试，入口 scripts/run_tests.sh
docs/                          # 架构、验收、已知局限、交接与路线图
```

## 版本计划

| 版本 | 状态 | 内容 |
|---|---|---|
| v3.1 | 已提交，tag `v3.1` (main) | 组合滤波、滤波前后对比预览；大数据绘图优化前的基线 |
| v3.2 | 分支 `plot_decimation`，待真实 TDMS 数据验证后合并 | 主界面 min-max 降采样绘图 (`core/plot_decimation.py`) |
| v3.3 | 分支 `ui_polish`（基于 `plot_decimation`），待在 macOS 上实际查看后合并 | 主界面样式与布局精简 |
| v3.4 | 分支 `v3.4_conductance_dialogs`（基于 `ui_polish`），待实际使用验证后合并 | Trim 显示 bug 修复、曲线颜色、Conductance 换算、Histogram 外观、Curve Fit 重做 |
| v3.5 | 分支 `v3.5_ui_unify`（基于 `v3.4_conductance_dialogs`），待实际查看后合并 | 全应用统一外观：PSD Analyzer、Spikes Detector、State Label、滤波对比、消息框、菜单等 |
| v3.6 | 分支 `v3.6_psd`（基于 `v3.5_ui_unify`），待实际使用验证后合并 | PSD Analyzer 计算修正并重做为单窗口；TDMS 自动读取采样率 |
| — | 分支 `event_detection`（基于 `v3.6_psd`），待实际使用验证后合并 | Spikes Detector 自动检测重做为事件检测（双阈值 / CUSUM）+ 台阶识别 (`Levels`) + 显微镜图像预览 |
| v3.7 | 计划中，视 v3.2 实测效果决定是否需要 | 后台线程载入文件 + 最近文件缓存 + 预读下一个文件 |
| v4.0.0a1 | 分支 `npa4`（从 main `ac7353c` 建出）；第 1、2 期已提交，等用户验收 | NPA4：AI 协作的信号识别与审核工作台。第 1 期：分析库、运行包、本机接口、MCP、新 Spikes Detector、Gallery；第 2 期：修正、比对、审核区间、确认与归档、导出记录。见下方"NPA4"一节和 `CHANGELOG.md` |

### v3.2 说明：min-max 降采样绘图
- 只影响主界面曲线的显示。`DataVisualizer.data` / `FileDataProcessor.current_data` 始终是完整数据，处理、分析、保存均不受影响。
- 每个像素列分 2 个桶，每桶保留首尾点、最小/最大值点及其相邻点，全部是真实采样点；每次重绘按当前可见范围重新计算，放大后直接显示原始点。
- 不超过 50,000 点的通道、时间轴不单调的数据不做降采样，按原方式绘制。
- 关闭方法：`visualizer.decimation_enabled = False`。
- 已知限制：同一个桶（约半个像素宽）内的多个同向尖峰只显示幅度最大的一个，放大后可分辨。
- 测试：`python tests/test_plot_decimation.py`

### v3.3 说明：主界面样式与布局
- 主界面样式在 `gui/styles.py` 的 `UI` / `MAIN_WINDOW_STYLE`，只加在主窗口中央区域和状态栏上；各分析对话框仍用 `GLOBAL_STYLE`，外观未变。
- 布局：去掉深色标题栏和 "Data Visualization" 标题；顶部改为一行文字工具栏；侧栏折叠按钮移到绘图工具行两端；Process / View 标签页内容可滚动，参数表单改为标签在上、控件在下。
- 主界面曲线线宽 0.8（`MAIN_PLOT_LINEWIDTH`），不改全局 `PLOT_STYLE`。
- 版本号统一在 `gui/__init__.py` 的 `APP_VERSION`。
- 顺带修复：View 标签页的通道列表现在正确显示选中状态并保留已应用的选择；TDMS 的 Info 中 Channels 显示通道数（原来显示的是组数，现另列 Groups）。
- 下拉框/数字框的箭头图标在首次启动时生成到 `~/.npa/ui_icons/`。

### v3.4 说明
- **Trim 后数据只占窗口一小部分（bug）**：原因是十字准星用 `ax.axvline(x=0)` 创建，x=0 被计入坐标轴数据范围；Trim 后时间轴不从 0 开始，自动缩放就把视图拉到包含 0。改为不参与数据范围的 `add_artist`（`core/plot_interaction_controller.py`）。
- **Trim 生成的 `Time` 通道**：传给 Histogram / Curve Fit / Spikes / PSD 的数据不再包含 `Time`（`main_window._analysis_data`），Histogram 不会再把时间轴当成默认数据通道。
- **Trim 作用范围**：改变数据长度的裁切（Positive Trim、Delete & Shift）始终作用于所有通道，避免通道长度不一致。
- **曲线颜色**：主界面和 Histogram 的曲线改为 `MAIN_PLOT_COLOR = #2181a8`（`gui/styles.py`，配套色板 `MAIN_PLOT_PALETTE`）。
- **Conductance**：Process 标签页新增操作 `Conductance`（G = I / V，`ConductanceProcessor`）。电压可选恒定值 / 通道均值 / 通道逐点；结果作为新通道加入，可用 Save Results 保存。测试：`tests/test_conductance.py`。
- **通道标定**。View → Channel Calibration… 设置物理值 = 原始值 × gain，gain = 1 等同只标单位。Conductance、Curve Fit 和 Copy Figure 都使用统一标定后的数据，保留单位换算。旧 10 倍膜电压监视输出在单位相同时设置 0.1。旧全局键 `voltage_gain` 留给旧版本读取，新版仅在发现未确认的非 1 值时提示。旧预设的有效电压除数非 1 时整组拒绝，历史重放仍按旧顺序除以该值。
- **自动 Y 轴范围 (Auto Y)**：主界面每个子图的 Y 范围在每次重绘前贴合当前 X 可见区间内的数据（`DataVisualizer._apply_auto_y`）。Shift+滚轮或右键框选会把该子图的 Y 设为手动（`controller.manual_y_axes`），双击恢复自动；右键撤销会一并恢复当时的手动/自动状态。View 标签页的 `Auto-fit Y axis to visible data` 可整体关闭（配置项 `auto_y`）。自动状态下左键拖拽只平移 X。
- **Conductance 通道选择**：打开另一个文件（或处理后通道变化）时，电流/电压下拉框随数据重建（`ProcessingTab.refresh_channel_dependent_params`，由 `main_window.update_channel_selector` 调用）。默认通道依次按：上次用的通道名 → 通道名关键字（新格式）→ 上次所选通道的位置（旧格式没有可识别的名字）→ 固定位置。下拉框中每个通道附带均值和标准差，便于分辨未命名的通道。测试：`tests/test_conductance_channels.py`。
- **Histogram 对话框**：改用与主界面一致的样式（`gui.styles.dialog_style()`），布局和功能不变。
- **Curve Fit 对话框**：重做为单窗口。载入后自动拟合全范围，在原始数据图上拖动即按所选区间重新拟合；I-V 图和结果在同一窗口；通道/单位/κ/θ 修改后自动保存；对比曲线在右下列表。拟合公式和结果数值与旧版一致。导出 CSV 的数值现在与表头单位一致（旧版在选 mV/pA 时表头与数值不符）。

### v3.5 说明：全应用统一外观
- 应用级样式改为 `gui.styles.app_style()`（`main.py` 和主窗口都用它），所有对话框、消息框、输入框、右键菜单自动继承同一套外观；旧的 `GLOBAL_STYLE` 不再使用。
- 旧代码通过 `COLORS` / `PLOT_STYLE` / `PLOT_COLORS` 取的颜色统一映射到新配色；`main.py` 启动时即应用图表样式，所有窗口里的 matplotlib 图外观一致（白底、浅色实线网格、默认线宽 1.0、曲线色 `#2181a8`）。
- PSD Analyzer、Spikes Detector、State Label、Filter Comparison 中写死的彩色按钮改为三种类型：主操作（蓝色实心）、普通（白底描边）、删除类（红字）。需要单独设样式的按钮用 `gui.styles.button_css(kind)`。
- 图中有含义的颜色（峰值标记、起止时间/幅值游标、状态颜色）没有改。

### v3.6 说明：PSD Analyzer
- **计算错误（已修）**：旧实现在数据超过 1000 万点时，把每个 1000 万点的数据块先整体乘了一个 Hanning 窗再做 Welch，结果整体偏低到 0.375 倍（-4.26 dB），总功率和谱线功率同样偏低；1000 万点以下的结果是对的。新实现现位于 `core/analysis/psd.py`（B8.0d 迁移，原 `psd_analyzer/psd_core.py` 保留为兼容转发），对任意长度都与 `scipy.signal.welch` 对整段数据的结果一致（长数据只是分批计算再按分段数加权平均）。
- **容易误读的地方（已改）**：旧版默认勾选 Normalize，纵轴是相对各自峰值的值，绝对水平看不到，Compare 里每条曲线也各自归一化，无法比较大小；单位写死为 V²/Hz。新版默认显示绝对值，单位取自通道名（如 nA²/Hz），对比曲线画在同一坐标上。
- **单窗口**：打开即计算，改任何设置自动重算。上方时域预览可拖动选择分析的时间段；在谱图上拖动选择频带，显示该频带的 RMS。设置自动保存（配置项 `psd_settings`）。
- **参数精简**：只保留 Resolution（= 采样率 ÷ 分段长度，同时显示平均的分段数）、Window、Overlap、Detrend。去掉了 NFFT 与 Segment Length 的重复设置、Scaling、Cutoff、Preset、Compute 按钮和单独的 Compare 标签页。
- **采样率**：频率轴完全取决于采样率。TDMS 文件带有 `wf_increment` 时，载入时自动得到采样率并填入主界面（`_load_tdms`）；没有该属性的文件行为不变。
- 测试：`tests/test_psd.py`（白噪声底、正弦功率、Parseval、与 scipy 一致、1200 万点无偏差）。
- 删除了不再使用的 `psd_analyzer/data_loader.py`、`psd_analyzer/psd_visualizer.py`。

### 事件检测（分支 `event_detection`）
- **替换**：删除旧的 `modules/auto_detector.py`（阈值 / scipy find_peaks + 半高宽），标签页改名 Event Detection。手动选择不变。
- **算法**：`core/event_detection.py`（纯 numpy/scipy），参考 Nanoscope (github.com/campos0170/Nanoscope) 的 `detect.py` / `detect_cusum.py` / `characterize.py` 移植。两种检测器共用基线、噪声、方向判断、合并和特征计算，只有找事件区间不同：
  - **Threshold (Schmitt)**：偏离 > k_out·σ 的连续段中，峰值 > k_in·σ 的算事件（默认 5σ / 2σ）。
  - **CUSUM**：g = max(0, g + z − k)，g ≥ h 判定开始，起点取 g 最后一次为 0 处；事件电平在检测延迟内估一次并冻结，再用反向 CUSUM 判定恢复（默认 k = 0.75σ、h = 28，最短 1 ms，合并间隔 0.5 ms）。浅而持续的事件和多台阶事件会保持完整；双阈值会把它们切碎或只取超过 5σ 的部分。
  - 基线：两遍中位数（长窗口 500 ms 粗基线 → 屏蔽偏离 > 3.5σ 的样本并扩 1 ms → 短窗口 100 ms 中位数），或全局中位数 / 固定值。屏蔽为双向（Nanoscope 只屏蔽一侧），因此不需要先知道方向。
  - 噪声：σ = 1.4826·MAD，可指定无事件区间测量。整段 σ 超过最安静 10 ms 窗口 σ（第 10 百分位）的 1.5 倍时给出警告——事件太密时整段 σ 被抬高、阈值偏高、事件反而检测不到，这时"事件占比"警告不会出现。
  - 深度 = 事件内偏离的中位数（不用最大值）；另有 max_dev、电荷量、SNR、子电平数（二分分段 + BIC，最多 4 个；滤波后数据有自相关会多分，>1 只作提示）。
  - 所有数值与输入数据同单位，不做 pA 换算。
- **基线和噪声的修正（实际数据上最小台阶出现得很频繁时，基线被抬到台阶上，噪声被高估 2 倍以上）**：
  - 噪声默认改为"最安静时段"：每 10 ms 窗口算 1.4826·MAD，取第 10 百分位（并校正这一取法在纯噪声上的偏低）。可选"整段 MAD"（旧行为）或指定区间。0020 上 σ 从 182 降到 27，0026 从 21.4 降到 18.2。
  - 自适应基线屏蔽事件时，阈值用最安静时段的 σ，不再用整段 MAD（被事件抬高后，浅台阶屏蔽不掉，被第二遍中位数算进基线）。
  - 自适应基线分两步：先用中位数得到初始基线并判断方向；方向确定后，第一遍粗基线改取滑动 25% 分位数（事件向上）或 75% 分位数（向下），即事件另一侧的下沿/上沿。只取中位数时，某个台阶占窗口一半以上时间，粗基线就落在台阶上。
  - 方向判断增加"尾部不对称"：幅值分布两侧尾长相差 2 倍以上时按长尾一侧定方向。初始基线落在台阶上时，回到基线的下凹会被按段数投票当成反方向的事件。
  - 原"屏蔽比例 > 50%"的警告改为：连续没有基线样本超过长窗口的一半时警告（那段基线只是插值）。
  - 合成数据（关闭态只占 41%，最小台阶 +5.5σ 占 36%）：基线误差中位数从 0.012（= 一个台阶）降到 0；264 段非关闭态中 262 段被检出。
- **一致性**：在同一固定基线下，与 Nanoscope 对 50 万点合成数据的两种检测结果（起止点、深度、子电平数）完全相同。
- **界面**：左侧参数面板占满整个高度（Detector / Baseline / Noise σ / Event filters，Reset 和 Detect Events 固定在底部）；右侧上方是图（trace 上显示基线、进入/退出阈值和事件区间，选中事件后下方显示放大图），下方是结果摘要（事件数、σ、方向、阈值、各类剔除计数和警告）和事件表格（Previous / Next / Remove / Export CSV，没有结果时按钮禁用）。切换标签页不再清空结果。分段功能沿用：每段结果通过 `get_detection_results` / `load_detection_results` 保存和恢复。
- **I-t Trace 交互**（`modules/trace_interaction.py`）：沿用主界面的 `PlotInteractionController`，只作用于上方 trace 子图（下方事件放大图不受影响）。左键拖拽平移、右键拖拽框选放大、右键单击撤销、双击恢复全图、滚轮 X 缩放、Shift+滚轮 Y 缩放（之后 Y 为手动），Y 自动时贴合可见范围内的数据（含基线和阈值线），工具栏右侧显示光标处时间和数值。左键单击（不拖动）选中所点位置的事件。trace 用主界面的 min-max 降采样绘制。
- **重画规则**：同一份数据重画（重新检测、删除事件、切换标签页）保留当前缩放范围和手动 Y；换数据、换分段时恢复全图。每次重画清空工具栏的视图历史（修复：Home / 后退会回到旧数据的范围）。表格重填时清除选中（修复：选中行与下方放大图不一致）。重画后重新排版（修复：上图 X 轴标签与下图标题重叠）。切换分段时先清空上一段结果（修复：没有结果的段显示上一段的事件）；修改采样率时清空结果。
- **参数说明**：参数面板底部的 "?" 按钮打开中英文说明窗口（非模态，可一边看一边调；语言选择在本次运行中保留）。内容在 `modules/help_dialog.py` 的 `EVENT_DETECTION_HELP`，改说明只改这里。
- **导出**：CSV，开头以 `#` 注释记录采样率、σ、方向、全部参数和警告；读取用 `pandas.read_csv(path, comment='#')`。
- 测试：`tests/test_event_detection.py`。

### 台阶识别（Levels 标签页，分支 `event_detection`）
- **位置**：Spikes Detector 第 4 个标签页 Levels（加在最后，前三页下标不变），使用 Event Detection 页当前的检测结果。算法 `core/level_analysis.py`，界面 `modules/level_analyzer.py`。
- **定电平**：把事件内（含两侧边距，默认 0.5 ms，不与相邻事件重叠）的全部采样点（相对基线的偏离，事件内为正）做全点直方图，用一维高斯混合 (EM) 拟合；默认包含固定在 0 的基线电平。电平个数可固定，或在 2..Max 中按 BIC 选；自动选择时跳过"相邻电平间距小于自身 σ"（直方图上分不开）的解——否则 BIC 会用两个分量去拟合非高斯的基线噪声。拟合出的电平可在表中手动修改、增删。
- **拟合的三处修正（实际数据上出现过把两个明显的峰并成一个宽峰）**：(1) 加一个均匀"背景"分量，吸收不属于任何电平的样本（跳变过渡点、极短闪烁、稀少高电平）；没有它时 EM 用一个很宽的高斯去拟合这些样本，宽高斯与真实电平重叠，"电平分不开"的检查就会否决正确的个数，自动选择退到更少的电平。(2) 初值和 σ 下限用电平内部噪声（相邻样本差的 MAD）与传入噪声中较小者；整段 MAD 在事件密集时被抬高（0020 上约 7 倍），用它会把直方图平滑过度，相近的峰找不到。(3) 每个电平个数跑两组初值取似然高者：直方图峰；以及少一个电平的最优解 + 在直方图拟合不足最多处新加一个电平。另外，自动选择会跳过有电平样本少于 50 个的解。EM 最多用 10 万个样本。
- **为什么要边距**：Threshold 事件从 k_out·σ 开始，比它浅的台阶被切掉（0026 上 Threshold 事件的直方图在 2σ ≈ 43 以下为空）。
- **理想化**：半幅阈值穿越（相邻电平中点作阈值）+ 最短时长（默认 0.1 ms，短于它的片段并入与其平均值更接近的相邻片段）。输出逐段表（事件、段号、电平、实测平均幅值、起点、时长、前后电平、是否被截断）。每个事件窗口的首尾两段被窗口截断，不计入时长统计。
- **界面**：直方图可收起（Fit Levels 后自动展开，Idealize 后自动收起）。下面与 Event Detection 相同为两行：上为原始 trace（降采样绘制，基线、事件区间、事件内的台阶折线；使用主界面的缩放/平移交互，单击选中事件），下为所选事件（原始数据坐标，各电平虚线、台阶折线）。台阶只画在检测到的事件区间内（不含边距）。选中的事件不在上方视图内时，上方自动平移过去（保持缩放宽度）；重新理想化时保留当前事件和缩放。
- **结果**：电平统计（段数、完整段数、平均/中位时长、占用比例）、跳转次数矩阵、所选事件的理想化叠加图；导出 CSV（`#` 注释里有电平、拟合参数、BIC、统计和跳转矩阵）。
- **0026 实测（CUSUM 事件，数值为原始值 ×10⁴）**：电平 0 / 42 / 156 / 284 / 419 / 551；跳转几乎都发生在相邻电平之间。电平 0 和 1 间距只有约 1.6σ，两者之间的划分误差最大。
- 测试：`tests/test_level_analysis.py`。

### 主界面：通道高度拖动与通道配色（2026-12-09，未提交）
- **拖动调整高度**：鼠标移到两个子图之间（上下 ±5 px）光标变为上下箭头，按住左键拖动调整这两个子图的高度（两者之和不变，其它子图不动，最小 48 px）；在分隔处双击所有子图恢复等高。只改 GridSpec 的 `height_ratios` 并重新定位子图，不重绘数据、不改缩放。实现 `core/subplot_splitter.py`（`DataVisualizer.splitter`）；交互控制器在分隔处不响应左键（`_splitter_owns`），拖动时不画准星。
- 比例按通道名存进 `DataVisualizer.subplot_heights`（显示中各子图平均值归一为 1），重绘、换文件、导出图沿用。View 标签页 `Configure…` 对话框改为 `QDoubleSpinBox`（0.1–10，两位小数；原 `QSpinBox` 遇到小数会报错），Apply 后用 `apply_subplot_heights()` 只调布局、保留缩放。
- **通道配色**：每个通道一种颜色 `MAIN_TRACE_PALETTE`（`gui/styles.py`：蓝 `#2370cd`、橙 `#e0601f`、青绿 `#00876f`、紫 `#6a4ce2`、玫红 `#d0457f`、土黄 `#a8861c`），能从通道名认出的电流通道（current / nA / pA…）固定蓝色、电压通道（voltage / mV / V）固定橙色，与文件中的顺序无关；其余通道按顺序取剩下的颜色（`_assign_colors` / `channel_color`），隐藏其它通道时颜色不变。白底对比度均 ≥ 3:1，相邻色在色觉障碍模拟下 ΔE ≥ 8。只用于主界面；PSD 等对话框和导出图的 "main" 方案仍用 `MAIN_PLOT_PALETTE` / `MAIN_PLOT_COLOR`。Y 轴标签左右对齐（`fig.align_ylabels`）。
- **全应用统一曲线配色**：电流 = 蓝 `CURRENT_COLOR #2370cd`，电压 = 橙 `VOLTAGE_COLOR #e0601f`（`gui/styles.py`；按通道名判断用 `channel_kind` / `trace_color`，认不出名字的单条曲线按电流蓝）。`MAIN_PLOT_COLOR` 改为 `#2370cd`，`MAIN_PLOT_PALETTE` / `PLOT_COLORS` 改为新色板。对比 / 固定曲线用 `COMPARE_PALETTE`（不含蓝、橙）。
  - Histogram（主图、高亮区、直方图）、PSD（时域预览和当前谱线）、Spikes Detector 的 Event Detection / Levels（trace、事件放大图、直方图）、滤波对比（滤波后曲线和滤波后 PSD）都按所选通道取色；State Label 原始信号用电流蓝。
  - Curve Fit：电压橙、电流蓝；拟合线改为紫色，固定的对比曲线和 PSD 保留的对比曲线不再用蓝/橙。滤波对比的残差改为紫色。
  - 导出图：`npa_blue`（显示名改为 "NPA (I blue, V orange)"，键名不变，旧配置可读）和 `palette` 按物理量取色，`palette` 中其它通道用 `COMPARE_PALETTE`；Figure 4 两种配色和 Ink Black 不变。
  - 未改：有含义的颜色（Levels 的电平颜色保持原值 `_LEVEL_PALETTE`、事件区间、基线、阈值、游标、谐波/截止频率标记）。
- 测试：`tests/test_subplot_splitter.py`、`tests/test_trace_colors.py`。

### Histogram 台阶分析基线 I₀（2026-12-09，未提交）
- **用途**：拟合各台阶后把基线减掉，得到 Δμ = μ − I₀。原始数据不做减法、不重新拟合，只多给出 Δμ。所有数值在显示坐标下（勾选 Invert 后为取反后的值）。模型在 `gui/components/histogram/baseline.py`（`HistogramBaseline`、`estimate_level`）。
- **I₀ 的来源**（Fit Results 上方的 Baseline 区域）：
  - `Auto`（默认）：当前拟合中 μ **离 0 最近**的那个（关闭态），正负电压都适用；随拟合增删自动更新。注意：高亮区里没有基线时，Auto 会把最低的台阶当成基线，这时要用下面的固定方式。
  - `Lock`：把当前自动值固定下来，之后移动高亮区、重新拟合都不变（截取段没有基线时先在有基线的段 Lock）。
  - `Window…`：在 Main View 全数据图上拖选一段只有基线的时间窗（高亮区不变），对该段做高斯拟合得到 I₀；标准误差按滞后 1 自相关修正了有效样本数，滤波数据仍可能偏乐观。时间窗在全图上以绿色标出。
  - `Cursor`：用选中的 cursor（只有一个时直接用它）的幅值。
  - 手动输入：`Set value` 输入后回车。
  - 拟合列表右键 `Set as Baseline (I₀)`：固定为该拟合的 μ。
  - 换文件、换通道时回到 Auto；切换 Invert 时固定的 I₀ 随之取反。
- **显示**：拟合列表和图上标签在 μ 后显示 `Δ=`，作为基线的拟合标 `[I₀]`；统计区和 tooltip 有 Δμ ± 误差。直方图和 Main View 三个子图画 I₀ 虚线，不改坐标轴范围（I₀ 在视图外时在边上标注）。`Axis relative to I₀` 勾选后幅值轴读数为 x − I₀（刻度取相对坐标的整齐值），数据、拟合、cursor 都不变；对数轴不切换。
- **误差**：拟合时保存 μ 的标准误差（`curve_fit` 协方差，字段 `mu_se`）；Δμ 误差为 μ 与 I₀ 误差的平方和开方，手动 / cursor 的 I₀ 不计误差。注意高斯 σ 是噪声宽度，不是 μ 的误差。
- **导出 / 复制**：拟合 CSV 增加 `mu_se`、`delta_mu`、`delta_mu_se`、`is_baseline` 列，表头 `#` 注释记录 I₀、误差、来源、时间窗和是否 Invert；`μσ` 复制在有基线时多一列 Δμ；Copy 的拟合信息含 I₀ 和每个拟合的 Delta。
- **刷新机制**：`FitDataManager.listeners`（拟合保存/清除时回调）、`FitInfoPanel.items_changed`（列表重建时）和 `HistogramBaseline.changed` 都触发 `HistogramDialog.refresh_baseline()`；两个画布在每次重画后调用 `draw_baseline_markers()`。
- 顺带修复：切换到 Histogram 标签页时 `_update_subplot3_histogram` 引用已删除的 `popup_cursor_manager` 报错。
- 已知未修（原有问题）：拟合列表右键 `Edit Parameters` 调用不存在的 `update_specific_fit`，编辑拟合参数没有效果。
- **Δ std**（2026-12-09 晚）：Δ std = √(σ² + σ₀²)，σ 为该台阶高斯的宽度，σ₀ 为基线的噪声宽度。σ₀ 来源：Auto / 右键设为基线 / Lock → 该拟合的 σ；Window → 时间窗高斯拟合的 σ；手动输入可写 `I₀ ± σ₀`（也接受 `I₀, σ₀`）；Cursor 和只输入 I₀ 时 σ₀ 未知，Δ std 显示 —。`resolve()` 返回 `Resolved(value, se, label, fit_index, sigma)`。CSV 增加 `delta_std` 列和 `# Baseline sigma0`。另保留 SE of Δ（拟合标准误差合成，表示位置估计精度，远小于 std）。
- **Fit Results 面板重做**（`fit_info_panel.py`）：拟合列表改为表格（G# / μ / σ / Δ / Δ std，基线行 Δ 列显示 I₀），下方 Details 显示所选拟合的全部数值（含 μ 与 Δ 的 SE）；Baseline 区域显示 I₀、σ₀ 和来源，按钮一行、输入框一行，高度固定不被压缩。原 Copy（文字报告）和 μσ 两个按钮合并为 **Copy**（按设置复制表格，制表符分隔，6 位有效数字）+ **⚙** 菜单：勾选复制哪些列（Fit # / Amplitude / μ / SE of μ / σ / FWHM / Δ / Δ std / SE of Δ / 拟合范围）、是否带表头、是否包含基线行、是否只复制选中的拟合；"Copy text report" 在菜单里（两个标签页都可用）。设置保存在 `~/.npa3/histogram_copy_settings.json`，默认 μ / σ / Δ / Δ std、无表头、含基线行。`fit_list` 兼容接口已在 B 线 B6.3 移除，拟合数据从拟合表格与共享拟合数据读取（B 线与 npa4 合并时须迁移相关测试，见 Issue #8）。
- **外观修正**：右侧卡片恢复白底（与左侧侧栏一致），去掉卡片内重复的 "Fit Results" 标题（外面已有 Gaussian Fit Results）。Baseline 区域改为与 Details 相同的 QGroupBox（标题在边框上，不另设灰底；原来自设的浅灰底与面板背景几乎相同，里面的标签还各自带一块底色）。全局 `QToolTip` 改为白底深字加边框（原为深底白字 + `border: none`，macOS 上背景色常常不生效，变成浅底白字看不清）。
- **右侧面板**：宽度 300（左侧仍 270）；Fit Results 与 Cursor Management 的分割器不再允许把某一部分压到最小尺寸以下，窗口太矮时右侧整体滚动；Cursor List 最小高度 120 → 70。
- 测试：`tests/test_histogram_baseline.py`。

### 浅色调色板（2026-12-09 晚）
- **问题**：macOS 深色模式下 Histogram 右侧面板黑底、复选框显示为黑色方块、matplotlib 工具栏图标看不见。原因：样式表按浅色界面写，Fusion 风格的底色取自系统调色板，样式表没覆盖的部分（滚动区域视口、复选框方框、工具栏图标颜色——matplotlib 按调色板明暗选图标颜色）变成深色。Qt 只在启动时读取系统外观，所以切到浅色模式后不重启仍是黑的。
- **修改**：`gui/styles.py` 新增 `light_palette()`，`main.py` 在 `setStyle("Fusion")` 之后 `app.setPalette(light_palette())`，界面不再随系统外观变化。右侧滚动区域的视口只开启 `setAutoFillBackground`，底色用调色板的窗口色。（曾给视口设过无选择器的样式表 `background-color: ...`，它会作用到视口里所有控件，把右侧的白色卡片全部染成灰色、与背景融在一起；已去掉。）

### Histogram 高亮区域选择与鼠标交互（2026-12-09 晚）
- **问题**：Full Data 图显示整条记录（如 30 s），短事件（几十 ms）只能在全图上拖选，位置很难对准，往往框进大量基线；第一版加的滚轮缩放过于灵敏，整体操作也和主界面不一致。另外 Full Data 画的是全部原始点（30 s × 50 kHz = 150 万点），每次缩放 / 平移都很慢。
- **交互改为与主界面相同**（`gui/components/histogram/plot_interaction.py`：`RegionInteraction` 继承主界面的 `PlotInteractionController`，Full Data 和 Highlighted Region 各一个，互不联动）：
  | 操作 | 主界面 | Full Data | Highlighted Region |
  |---|---|---|---|
  | 滚轮 / Shift+滚轮 | X / Y 缩放 | 同 | 同 |
  | 左键拖拽 | 平移 | 同（Y 自动贴合可见数据） | 平移；按在 cursor 线附近时拖动 cursor |
  | **右键拖拽** | 框选放大 | **选定高亮区域**（Window… 拾取基线时为基线时间窗，绿色） | **重新选定 / 收紧高亮区域** |
  | Shift+左键拖拽 | — | 同右键拖拽（触控板方便） | 同右键拖拽 |
  | 右键单击 | 撤销视图 | 同 | 同 |
  | 双击 | 恢复全图 | 同 | 回到"选区 ± 上下文" |
  - 思路：主界面右键框选 = "把这段放大来看"；本窗口放大的那一段就是下方的 Highlighted Region，所以右键拖拽 = 选择要分析的时间段。
  - 右键添加 cursor 只在右侧 Histogram 子图（与 Highlighted Region 共用 Y 轴）；Highlighted Region 中右键改为撤销 / 选区。
  - 触控板左右滑动平移（按像素跟手），两个子图都支持。
  - 原 Full Data 的 SpanSelector（左键拖选）、第一版的滚轮 / 右键全图处理、Highlighted Region 的左键 SpanSelector 已去掉。
- **重画速度**：Full Data 改用主界面的 min-max 降采样（`plot_line`），降采样曲线加 `snap=True`（Agg 按像素对齐，重画快约 2.5 倍，外观几乎不变），右侧小直方图改为 `histtype='stepfilled'`（一个填充形状代替 200 个矩形）。150 万点记录缩放时整幅重画从 566 ms 降到 87 ms。
- **Highlighted Region 上下文**：显示选区两侧各 50% 选区宽度的数据（浅灰），选区为曲线颜色并有淡黄背景；直方图只用选区内数据。
- **Start / End 输入框**（左侧，秒，4 位小数，方向键步进 1 ms，回车生效），显示选区宽度；`Zoom to region` / `Full view` 按钮（可右键撤销）。任何方式改变选区后输入框同步（`highlight_changed` 信号）。
- 顺带修复：Spikes Detector 的 `TraceView` 缺少 `original_data`，而主界面控制器的读数（未提交的 LDA 改动）会读取它，鼠标在 trace 上移动时会报错；已补上。
- 实现：`plot_interaction.py`（新）、`base_plot.py`（`_setup_interaction`、`_on_drag_select`、`_apply_ax1_auto_y`、`_draw_ax2_trace`、`set_region_times`、`zoom_to_region`、`full_view`、`wheelEvent`）、`controls.py`、`plot_coordinator.py`（右键 cursor 只在 ax3）、`histogram_dialog.py`。测试：`tests/test_histogram_baseline.py`（含模拟鼠标的交互测试）。

### 待办：复杂信号（暂缓，先处理稳定信号）
以 13 s、基线约 3.9、σ ≈ 0.003 的记录为例，两类问题：
- **开头的稳定段被整段当成一个事件**：加电压后 0.45 s 内下降约 0.1（≈ 33σ），与长窗口 500 ms 同一时间尺度，窗口内大部分点被当成事件屏蔽，0–0.46 s 没有基线样本，基线由 0.46 s 处的值往前平推。思路：(1) 排除稳定段（裁掉或增加"排除区间"）；(2) 这类文件缩短 Long window；(3) 落在"无基线样本、仅插值"区段里的事件自动标为不可靠。
- **连续多电平、台阶间距只有约 3σ（漏检 + 拆分）**：电平约 3.938 / 3.947 / 3.957 / 3.975，基线落在第二个电平上（最低电平在基线之下）；+4.3σ 的电平达不到 5σ 进入线而漏检；退出线 2σ 恰好落在两个电平之间，噪声反复穿越导致拆分。阈值检测的前提（明确基线 + 事件远高于噪声）不成立。思路：(1) 平滑后检测、原始数据上测量（10 点平均可把 3σ 的间距变成约 9σ）；(2) 基线取最低电平；(3) Levels 增加"整条记录"模式：整段理想化，电平 0 即基线，离开电平 0 的段即事件，慢漂移用下沿基线扣除。
- 另一个未做的选项：Event Detection 中显示"减去基线后的信号"。

### NPA4：AI 协作的信号识别与审核工作台（第 1、2 期代码完成，2026-12-11）

下一个大版本的核心功能。开发分支 `npa4`。设计文档：`docs/superpowers/specs/2026-12-10-npa4-review-workbench-design.md`（状态：第 0 步已于 2026-12-10 通过，第 4–6 节是第 1 期的实现依据）。**动代码之前先读这份文档，并等用户通过。**

一句话：AI 在 NPA 之外写算法并运行，结果作为图层推送进来；用户在程序里自由浏览、逐事件检查和修改；修正与审核范围留存，作为下一版算法的比对依据。

已定的规则（修改需用户同意）：

- 状态全部存在 NPA 里，连接不带状态，换 AI 可以接着做。
- AI 提议，人确认：AI 不能确认/冻结、不能删除、不能以用户名义写修正或审核区间；权限在服务层强制。
- 第 1 期 AI 在外部执行自由代码，推送标准化结果和运行出处；NPA 内部执行放到第 4 期。
- 坐标一律用原始文件采样点，左闭右开；裁剪文件只支持纯偏移。
- 运行和图层分开；图层记录父图层，上游变了只标记过期。
- 修正存"区间内正确的事件是哪几个"这样的断言，独立于算法结果；新运行与它比对，不套用。
- 审核区间记录：怎么选的、查了什么、针对哪次运行。
- "人工确认过"和"可复现"是两个独立标记。
- 分析库集中一个（SQLite，按内容指纹关联所有数据文件），另提供按文件夹导出记录的功能。

架构：AI 客户端 → MCP 适配层（独立进程）→ 本机接口（127.0.0.1 + 令牌）→ 服务层（界面共用）→ SQLite 分析库 + 数组文件；原始数据只读。

分期：0 核对与文档定稿 → 1 最小闭环（库、导入、本机接口、MCP、图层显示；用 0072 的真实数据验收）→ 2 检查与修正 → 3 带出处的统计 → 4 算法库 → 5 批量与多人。

已知的衔接问题：笔记的文件 id 基于路径，不能当数据集指纹用；处理后的 H5 没有记录相对源文件的采样点偏移；Spikes Detector 内部用 nA 且丢弃电压通道。详见设计文档第 9 节。

**进度（2026-12-11）**

| 期 | 设计文档（`docs/superpowers/specs/`） | 状态 |
|---|---|---|
| 0 | 总设计 `2026-12-10-npa4-review-workbench-design.md` 第 4–6、12 节 | 2026-12-10 通过 |
| 1 | `2026-12-10-npa4-phase1-design.md` | 代码完成，已提交：`7aca5f3`（1A、1B）、`290a6b0`（收尾）。原分 1A–1F 六步，实际做了 1A–1D 和缩小后的 1F；1E 取消（该文档 7.9） |
| 2 | `2026-12-11-npa4-phase2-design.md` | 代码完成（2026-12-11）。已提交：`562d392`（2A）、`68cf5c6`（2B）、`3c253ea`（2C–2E）。验收循环（用户改 → AI 读 → AI 推新版 → 看 Check）和界面在真实屏幕上的效果还没有由用户验收，清单在该文档 8.6 |
| 2+ | 第 2 期设计文档 8.7、8.8 | 2026-12-11 已提交：第 2 期 6 处核心缺陷修复（`b1b999d`，Antigravity 独立审查并复核通过）；AI 协作循环可用性（Connect your AI 面板、自足的 MCP 打包说明、AI 活动与"修改是否已读"、新版本自动显示、分阶段引导、Save version 命名保存，库升到第 3 版：run 加 `saved_name`/`saved_note`）。全量 515 通过；真实客户端连接和屏幕效果等用户今晚验收 |
| 3 | `2026-12-11-npa4-phase3-design.md`（草稿，未提交） | 2026-12-11 用户决定暂停；第 10 节未决。观察窗口相关代码用户已于 2026-12-10 晚提前改过，恢复前先核对代码、与用户确认。库第 3 版已被上一行占用，第 3 期顺延 |
| 4–5 | 未写 | |

版本号 `4.0.0a1`（`gui/__init__.py`）。提交和合并由用户决定。2026-12-11 用户决定把 `npa4` 推送到 `origin`（`github.com/MrWZ93/NPA3`）；AI 的工作环境不能推送，由用户在本机终端执行 `git push -u origin npa4`。面向使用者的更新日志在 `CHANGELOG.md`。

**第 1 期做了什么**

- 分析库（`core/analysis/store.py`，SQLite，`~/.npa/analysis/library.sqlite`，环境变量 `NPA_LIBRARY_DIR` 可改位置）、运行包 `npa-run-package/1` 的校验和导入（`exchange.py`）、本机接口（`api/http_bridge.py`，127.0.0.1 + 令牌，连接信息在 `~/.npa/bridge.json`）、MCP 适配层（`api/mcp_adapter.py`，入口 `npa_mcp.py`，依赖见 `requirements-mcp.txt`）。
- 审核工作台就是重做后的 Spikes Detector（`gui/components/spikes_detector/window.py` 的 `SpikesWorkbench`）：单窗口、一条 trace、所有结果都是图层；主窗口不叠加图层。另有 Gallery 窗口成批查看信号（`gallery.py`）。
- 新窗口只支持 LDA 的 TDMS；其他格式仍打开旧窗口。旧的 Threshold / CUSUM、台阶识别、Manual Selection 留在旧窗口里原样不动，可从新窗口右下的 `Classic Spikes Detector…` 打开。
- Range 选电压段时自动跳过变压后的电容瞬变（`core/analysis/settle.py`）。
- `gui/error_guard.py` 是全局异常处理：界面回调里的异常写入 `~/.npa/errors.log` 并提示，程序不退出。
- 用真实的 Claude 桌面端在 0073 上做过 AI 连接测试，推入了两套结果（第 1 期设计文档 7.3）。

**第 2 期做了什么**（各步结果见第 2 期设计文档 8.1–8.5）

- 分析库第 2 版：`correction`、`review_region` 两张表；打开第 1 版的库会自动升级，并在旁边留 `library.sqlite.v1.bak`。
- 修正存成断言（`core/analysis/corrections.py`、`review.py`、`matching.py`）：改类别、标误检、不确定、批注、改边界、拆分、合并、补漏检、排除区间；撤销和恢复都是追加记录。显示的是"算法结果 + 修正"，可切回只看算法结果。修正对同一数据集的所有运行生效。
- 新运行与修正的比对：右栏 `Check` 页、左栏每次运行的小结、"需要裁决"的两种选择。两套结果对比：点横带、Inspect 的 `Other layers here`、表格筛选。
- 审核区间和"已确认"（现算，不存）、确认和归档运行、按文件夹导出 / 导入记录（`core/analysis/records.py`，格式 `npa-records/1`）。
- 本机接口 14 个方法、MCP 14 个工具。第 2 期新增的 4 个都是只读（`list_corrections`、`check_run`、`compare_layers`、`list_review_regions`）。写修正、审核、确认、归档、导出导入只有界面能做，服务层按操作者类别拦截（`api/service.py` 里不在 `METHODS` 表中的那些方法）。
- 界面文件都在 `gui/components/spikes_detector/`：`session.py`（状态，不依赖 Qt）、`window.py`、`results_panel.py`、`trace_panel.py`、`events_table.py`、`inspect_panel.py`、`check_panel.py`、`review_panel.py`、`edit_tools.py`、`gallery.py`、`workbench_help.py`（窗口里的中英文说明）。

**测试**

- 全量：`QT_QPA_PLATFORM=offscreen python -m pytest --import-mode=importlib tests -q`。2026-12-11 在云端（Python 3.13）458 个通过、10 个跳过；用户电脑的 `venv` 里还没有跑过。
- 界面只在无显示器模式下测动作和状态，真实屏幕上的效果由用户验收。
- 真实数据的核对用临时库做，不写用户的库（`~/.npa/analysis/`）；T7 上的原始 TDMS 只读。

第 0 步的结论（2026-12-10，用户已确认）：

- 采样点指文件采样点（通道数组下标，从 0 开始），不是 LDA 文件属性 `start_sample` 那个 DAQ 累计计数；时间只用于显示。
- 数据集指纹 = 整个文件的 SHA-256（`file-sha256:…`）；H5 因为笔记会写进文件，另用数据内容哈希，第 1 期不做。
- 现有 alamethicin 流程的 CSV 时间是文件内绝对时间，可精确换算成采样点；转换以 `1_events/state.npz` 的整数采样点为准。
- 主视图叠加图层：按可见范围取事件，过多时按像素列合并；`plot_data()` 每次重建子图，图层要重新挂上。
- 分析库位置：`~/.npa/analysis/`。

## 最新开发进展

### 2026年12月更新 (当前)
- **NPA4（分支 `npa4`，版本 `4.0.0a1`）**：第 1 期和第 2 期的代码写完。AI 在 NPA 之外写算法，把结果作为图层推进来；用户在新的 Spikes Detector 里浏览、对比、修改、标审核范围；修改存成断言，新一版结果推进来时自动与它比对。逐项内容见 `CHANGELOG.md`，设计和每一步的结果见 `docs/superpowers/specs/` 下的三份 NPA4 文档。第 1、2 期都已提交（最后一个代码提交 `3c253ea`），界面效果和验收循环等用户验收。

### 2026年11月更新
- **v3.2–v3.6（待合并到 main）**: 大数据 min-max 降采样绘图、主界面样式与布局精简、Auto Y / 通道标定（B7.6 统一） / Curve Fit 重做 / Conductance 换算、全应用统一样式、PSD Analyzer 修正与单窗口重做（详见上方 `版本计划` 与各版本说明）。
- **分支 `event_detection`**:
  - Spikes Detector 自动检测重做为事件检测（双阈值 / CUSUM，含安静时段噪声与两遍分位数基线修正及中英文参数说明窗口），并新增第 4 个标签页 `Levels` 做多电平高斯混合拟合与理想化分析。
  - 主窗口新增显微镜图像预览：`core/image_loader.py`（单帧/OME-TIFF 元数据解析与无损亮度/对比度映射）+ `gui/components/image_viewer.py`（`QGraphicsView` 缩放/平移、`Fit`/`1:1`、`Auto`/亮度/对比度/复位、悬停像素读数），通过 `header_stack` / `center_stack` 与时序模式隔离切换，测试见 `tests/test_image_loader.py`、`tests/test_image_preview_ui.py`。
  - 电生理数据加载默认只读 `Time` 与前 2 个非时间数据通道（`FileDataProcessor.max_data_channels = 2`，TDMS 改用 `TdmsFile.open` 按需读取），可在 `View` 标签页勾选/取消 `Load only first 2 data channels`，测试见 `tests/test_channel_limit.py`。
  - 主窗口新增一键复制出版/PPT 级视图：`Copy Figure`（`Ctrl+Shift+C` / macOS `Cmd+Shift+C`）与 `Figure Style` 预览设置窗口（`core/figure_exporter.py` + `gui/components/copy_figure_dialog.py`，配合 `MinMaxDecimator.select_visible`）。支持按当前缩放范围零起点相对时间（自动 `µs`/`ms`/`s`）、`Classic Open Axes` 与 `Scale Bar` 双风格、`PPT`/`Paper Single`/`Paper Double` 预设、300/600 DPI 剪切板复制、`.png`/`.svg`/`.pdf` 导出及图像模式下复制调节后全分辨率图像；配置持久化于 `figure_export`，测试见 `tests/test_figure_exporter.py`、`tests/test_copy_figure_ui.py`。

### 2025年9月更新
- **新增功能**: 组合滤波 `Combo Filter (60Hz + 10kHz)`（60Hz及前10次谐波最小二乘拟合去除工频，无边沿振铃 + 零相位 `sosfiltfilt` 10kHz低通）
- **新增功能**: 滤波前后对比预览窗口 `FilterComparisonDialog`（时域叠加对比、残差差值显示、Welch PSD功率谱对比及降噪倍数/dB实时统计）
- **新增功能**: histogram cursor交互功能
- **Bug修复**: fit曲线切换tab后消失的问题
- **优化改进**: histogram线宽调整为0.7，提升查看体验
- **路径优化**: histogram文件存储路径管理改进

### 2025年8月更新
- **功能完善**: histogram一键图像复制功能
- **Bug修复**: fit选中删除与实际删除不一致的问题
- **新增滤波**: 工频噪音过滤功能
- **数据处理**: NaN和Inf数据显示bug修复

### 历史重要更新
- **2025年5月**: 大文件和低频信息处理优化
- **2025年4月**: manual select peak模式优化
- **2025年3月**: PSD功能增强和histogram功能重构

## 环境配置

### 快速启动 (Unix/macOS)
```bash
./setup_venv.sh    # 创建虚拟环境
source activate.sh  # 激活环境
python main.py     # 启动应用
```

### 快速启动 (Windows)
```cmd
setup_venv.bat     # 创建虚拟环境
activate.bat       # 激活环境
python main.py     # 启动应用
```

## 功能特色

### 专业数据处理
- 支持多种实验数据格式的无缝读取
- 专业级信号处理算法集成
- 大文件处理优化和内存管理

### 交互式分析
- 实时参数调整和结果预览
- 多线程处理保证界面响应性
- 可视化参数精细控制

### 数据管理
- 完整的数据处理流程追踪
- 笔记和注释系统
- 结果导出和文件管理

### 用户体验
- 现代化界面设计
- 可折叠界面布局
- 直观的三区域工作流程

## 持续优化计划

作为个人持续优化项目，NPA3将根据实际使用需求不断添加新功能和改进现有功能：

- **性能优化**: 大数据集处理性能提升
- **功能扩展**: 更多分析算法集成
- **界面改进**: 用户体验持续优化
- **稳定性**: Bug修复和代码优化

## Git提交历史

- **`main` 基线**: `fdd4507` (tag `v3.1`) - 新增组合滤波与滤波前后对比预览窗口，并加入相关测试 (2025-09)
- **NPA3 收尾基线**: `main` = `ac7353c`（2026-12-10，把 `event_detection` 上的全部未提交改动一次性提交；本地领先 `origin/main` 18 个提交，未推送）
- **当前分支**: `event_detection`（基于 `v3.6_psd` ← `v3.5_ui_unify` ← `v3.4_conductance_dialogs` ← `ui_polish` ← `plot_decimation`，2026-11 持续开发中）

项目保持活跃开发状态，定期提交代码改进和功能更新。

---

**维护者**: mr.curlyw  
**项目类型**: 持续优化的个人科研工具  
**更新频率**: 根据需求持续更新
