# NPA3 - 神经物理数据可视化与分析工具

## 项目概览

**项目名称：** NPA3 - Neural Physics Data Visualization and Analysis Tool  
**开发者：** mr.curlyw (zwang094@fiu.edu)  
**当前版本：** 3.6 (分支 `v3.6_psd`，基于 `v3.5_ui_unify` ← `v3.4_conductance_dialogs` ← `ui_polish` ← `plot_decimation`，均未合并到 main)  
**项目性质：** 个人持续优化项目  
**最后更新：** 2025-09-03  
**开发语言：** Python 3.13  

## 项目描述

NPA3是一个功能强大的多格式神经物理数据可视化与分析工具，专门用于处理和分析实验数据。项目采用模块化设计，提供直观的图形界面，集成了数据可视化、处理和高级分析功能。

## 核心功能模块

### 🔧 数据处理核心
- **多格式支持**: TDMS、H5、ABF、CSV等实验数据格式
- **专业CSV加载器**: 优化的示波器CSV格式支持和大文件处理
- **数据处理工具**: 低通/高通滤波、基线校正、数据裁剪、工频噪音过滤
- **文件系统模型**: 智能文件管理和组织

### 🖥️ 图形界面系统
- **主窗口**: 三区域布局设计 (文件浏览器 + 可视化区域 + 处理文件区域)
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
scipy==1.15.2          # 科学计算
h5py==3.13.0          # HDF5文件支持
```

### 专业格式支持
```
npTDMS==1.10.0         # TDMS格式支持
pyabf==2.3.8           # ABF格式支持
```

### 项目结构
```
NPA3/
├── main.py                    # 应用程序入口
├── core/                      # 核心数据处理模块
│   ├── data_processor.py      # 数据处理引擎
│   ├── data_visualizer.py     # 可视化组件
│   └── load_oscilloscope_csv.py # 示波器CSV专用加载器
├── gui/                       # 图形界面系统
│   ├── main_window.py         # 主窗口框架
│   ├── components/            # 分析工具组件
│   │   ├── psd_analyzer/      # PSD分析器
│   │   ├── fitter_dialog/     # 曲线拟合工具
│   │   ├── histogram/         # 直方图分析器
│   │   └── spikes_detector/   # 峰值检测器
│   └── styles.py              # 界面样式定义
└── utils/                     # 工具模块
    ├── config_manager.py      # 配置管理
    └── notes_manager.py       # 笔记管理系统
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
| — | 分支 `event_detection`（基于 `v3.6_psd`），待实际使用验证后合并 | Spikes Detector 的自动检测重做为事件检测（双阈值 / CUSUM） |
| v3.7 | 计划中，视 v3.2 实测效果决定是否需要 | 后台线程载入文件 + 最近文件缓存 + 预读下一个文件 |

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
- **电压倍数因子 (Voltage Gain)**：实际电压 = 记录值 ÷ 因子（Axopatch 200B 的 10 Vm 输出填 10）。Conductance 的电压通道模式和 Curve Fit 共用同一个设置（配置项 `voltage_gain`，`utils/config_manager.py`），默认 1；Conductance 的恒定值模式直接填实际电压，不使用该因子。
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
- **计算错误（已修）**：旧实现在数据超过 1000 万点时，把每个 1000 万点的数据块先整体乘了一个 Hanning 窗再做 Welch，结果整体偏低到 0.375 倍（-4.26 dB），总功率和谱线功率同样偏低；1000 万点以下的结果是对的。新实现在 `psd_analyzer/psd_core.py`，对任意长度都与 `scipy.signal.welch` 对整段数据的结果一致（长数据只是分批计算再按分段数加权平均）。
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
- **一致性**：在同一固定基线下，与 Nanoscope 对 50 万点合成数据的两种检测结果（起止点、深度、子电平数）完全相同。
- **界面**：左侧参数面板占满整个高度（Detector / Baseline / Noise σ / Event filters，Reset 和 Detect Events 固定在底部）；右侧上方是图（trace 上显示基线、进入/退出阈值和事件区间，选中事件后下方显示放大图），下方是结果摘要（事件数、σ、方向、阈值、各类剔除计数和警告）和事件表格（Previous / Next / Remove / Export CSV，没有结果时按钮禁用）。切换标签页不再清空结果。分段功能沿用：每段结果通过 `get_detection_results` / `load_detection_results` 保存和恢复。
- **I-t Trace 交互**（`modules/trace_interaction.py`）：沿用主界面的 `PlotInteractionController`，只作用于上方 trace 子图（下方事件放大图不受影响）。左键拖拽平移、右键拖拽框选放大、右键单击撤销、双击恢复全图、滚轮 X 缩放、Shift+滚轮 Y 缩放（之后 Y 为手动），Y 自动时贴合可见范围内的数据（含基线和阈值线），工具栏右侧显示光标处时间和数值。左键单击（不拖动）选中所点位置的事件。trace 用主界面的 min-max 降采样绘制。
- **重画规则**：同一份数据重画（重新检测、删除事件、切换标签页）保留当前缩放范围和手动 Y；换数据、换分段时恢复全图。每次重画清空工具栏的视图历史（修复：Home / 后退会回到旧数据的范围）。表格重填时清除选中（修复：选中行与下方放大图不一致）。重画后重新排版（修复：上图 X 轴标签与下图标题重叠）。切换分段时先清空上一段结果（修复：没有结果的段显示上一段的事件）；修改采样率时清空结果。
- **导出**：CSV，开头以 `#` 注释记录采样率、σ、方向、全部参数和警告；读取用 `pandas.read_csv(path, comment='#')`。
- 测试：`tests/test_event_detection.py`。

## 最新开发进展

### 2025年9月更新 (当前)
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

**最新提交**: `b4c53c8` - histogram cursor功能和fit曲线bug修复 (2025-09-03)

项目保持活跃开发状态，定期提交代码改进和功能更新。

---

**维护者**: mr.curlyw  
**联系方式**: zwang094@fiu.edu  
**项目类型**: 持续优化的个人科研工具  
**更新频率**: 根据需求持续更新
