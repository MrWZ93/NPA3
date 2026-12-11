# NPA4 第 1 期设计文档：分析库、AI 接口与新的 Spikes Detector

**日期：** 2026-12-10  
**分支：** `npa4`  
**状态：** 已通过（2026-12-10，用户确认按第 10 节的建议执行）。1A、1B 已提交（`7aca5f3`，结果见 7.1）。1C 的代码和测试已写完（见 7.2），未提交，等用户在程序里验收（步骤见第 9 节）。  
**依据：** 总设计文档 `2026-12-10-npa4-review-workbench-design.md`（第 0 步已通过，提交 `754b594`）。本文不重复其中第 4、5、6 节的字段和接口定义。

---

## 1. 这一期交付什么

### 1.1 对用户指示的理解

2026-12-10 用户的指示："可以重构整个 Spikes Detector 的界面或代码以达到更好效果。最后要求输出的结果是界面优雅，引导清晰，使用方便，功能健全的 Spikes Detector。"

本文按下面的理解来写（用户已确认）：

- NPA4 的"信号识别与审核工作台"就是重做后的 Spikes Detector，不另开一个审核窗口，也不在主窗口上叠加图层。主窗口保持"浏览文件、处理数据"的角色不变。
- "界面优雅、引导清晰、使用方便、功能健全"是 Spikes Detector 最终要达到的状态。第 1 期完成骨架、图层显示、Gallery 的浏览和已有的自动功能；修改识别结果（在主窗口和 Gallery 里）放在第 2 期。
- 2026-12-10 用户补充：现有的 Manual Selection 是早期的分析方法，已经很少用，**原样保留、不改**；等分分段保留；新增 Gallery 窗口（4.12）。

### 1.2 交付物

1. **分析库**：`~/.npa/analysis/library.sqlite`，总设计文档 4.3 的第 1 期各表；内容指纹；LDA TDMS 数据集登记。
2. **运行包的校验和导入**：总设计文档第 5 节的 `npa-run-package/1`。
3. **本机接口和 MCP 适配层**：总设计文档 6.2 的十个方法。
4. **新的 Spikes Detector**：单窗口；同一条 trace 上叠加任意多个图层；结果列表、事件表、事件放大图、事件详情；内置的事件检测和台阶识别搬进新窗口并以图层的方式显示；可以同时显示和对比两次运行。
5. **Gallery 窗口**（浏览）：成批查看识别出来的信号，筛选、排序、分组、多选，与主窗口联动（4.12）。
6. **0072 的现有结果转换成运行包**的外部脚本（不属于 NPA 程序）。

### 1.3 这一期不做

- 修正（包括在 Gallery 里成批修改）、审核区间、事件的"已确认"状态、图层的数值比对（第 2 期）。
- 改动 Manual Selection（用户确认原样保留，见 4.6）。
- 把内置检测的结果存进分析库（它是 NPA 内部执行，属于第 4 期；第 1 期和现在一样只在本次会话里保留，可导出 CSV）。
- LDA TDMS 以外的格式进分析库；H5 指纹；裁剪文件溯源。
- 主窗口的任何功能改动（只改"Spikes Detector"按钮打开的窗口）。

### 1.4 验收

总设计文档第 11 节的第 1 期验收："0072 的现有结果和 AI 新写的一版同时显示在 NPA 里，可切换、可对比。"具体步骤见第 9 节。

---

## 2. 对总设计文档的改动（已同意并已改）

把工作台放进 Spikes Detector 之后，总设计文档有四处要跟着改。第 2 节的九条规则不受影响。

| 位置 | 现在的写法 | 改成 |
|---|---|---|
| 第 3 节"建议的代码位置" | `gui/components/review/` | `gui/components/spikes_detector/`（结构见本文第 5 节） |
| 9.4"定下的做法"第 1 条 | 图层管理器挂在 `DataVisualizer` 上，`plot_data()` 结束时重建 | 挂在 Spikes Detector 的 trace 视图上；主窗口的 `DataVisualizer` 不改。按可见范围取事件、过多时按像素列合并的画法不变 |
| 6.2 `get_focus` / `navigate` | "打开的文件""视图范围""选中事件"指主窗口 | 指 Spikes Detector 窗口；窗口没开时 `open_file` 为 `null` |
| 第 11 节第 1 期 | "图层叠加显示" | "新的 Spikes Detector（图层显示、内置检测并入）" |

---

## 3. Spikes Detector 的现状（2026-12-10 读代码）

共 8 008 行（`gui/components/spikes_detector/`），算法在 `core/event_detection.py`、`core/level_analysis.py`，与界面分开，有 27 个测试。界面部分没有测试。

| 现状 | 位置 | 问题 |
|---|---|---|
| 顶层是四个标签页：Setup / Event Detection / Manual Selection / Levels | `spikes_detector_dialog.py` | 文件、通道、采样率、分段都在 Setup 页，调参时看不到；代码里有 6 处按标签页下标判断当前页 |
| Event Detection、Manual Selection、Levels 各有自己的画布、工具栏和交互代码 | `event_detector.py`、`manual_selector.py`、`level_analyzer.py`、`spike_plot.py` | 同一条 trace 画了三遍，缩放位置不互通；三套结果（事件字典、手动 spike、电平段）结构各不相同，各自导出 |
| LDA 数据进来时换算成 nA，电压通道被丢掉 | `set_data()` → `LdaRecording.currents_in_na()` | 与分析库的 pA 约定不一致；不能按电压段分析 |
| 分段是"等分成 N 段"（默认 10） | `segment_manager.py` | 与电压协议无关；每段的结果只存在内存里 |
| 事件区间一次全部交给 `broken_barh`；事件表是 `QTableWidget` | `event_detector.py`、`level_analyzer.py` | 几千个事件可以，几万个会卡（总设计文档 9.4 的实测） |
| Manual Selection 一个文件 3 557 行，另带列表窗口、编辑对话框、分组统计窗口、分组管理 | `manual_selector.py` | 功能多但自成一体；仓库里还有一份 163 KB 的 `manual_selector.py.backup` |
| 用的是主窗口内存里的数据（可能已滤波、裁剪） | `main_window.open_spikes_detector()` | 结果的坐标是内存数组的下标，对不回原始文件 |
| 窗口默认 1000 × 700；关闭时弹窗问是否清除手动标记 | `spikes_detector_dialog.py` | — |

可以直接沿用的部分：两个算法模块及其测试；`trace_interaction.py`（主窗口同款的缩放平移）；`help_dialog.py`（中英文参数说明）；Event Detection 和 Levels 的参数表单。

---

## 4. 新 Spikes Detector 的设计

### 4.1 原则

1. **一条 trace，所有结果都是图层。** AI 推送的、历史导入的、内置检测刚算出来的，显示方式和操作方式完全一样。
2. **数据和范围始终可见。** 文件、通道、分析范围放在顶栏，不再藏在 Setup 页。
3. **中间区域固定，右侧工具可换。** trace、事件放大图、事件表三者不随工具切换而变；右侧面板在"查看 / 检测 / 台阶 / 手动"之间切换。
4. **每个空白处都说明下一步。** 没有数据、没有结果、没有选中事件时，对应的位置显示一句该做什么。
5. **界面文字用英文**（与程序其余部分一致），说明窗口保留中英文。

### 4.2 布局

默认 1280 × 820，最小 1100 × 700。左右两栏可以拖动宽度，左栏可以收起。下图里的文件名、数字和类别只作示意。

```text
┌─────────────────────────────────────────────────────────────────────────────────────────────┐
│ 0072-Detection … -045.tdms   ● Linked    Channel [Membrane Current (pA) ▾]                  │
│ Range [Epoch 2 · +180 mV · 102.2–132.0 s ▾]  ◀ ▶                          AI link ○ Off  ? │
├──────────────────┬───────────────────────────────────────────────────┬──────────────────────┤
│ RESULTS          │ ▬▬ ▬  ▬▬▬   ▬      ▬▬  ▬   events · ala v1         │ Inspect│Detect│Levels│Manual │
│ ▾ ala v1         │  ▬  ▬▬ ▬▬    ▬     ▬ ▬ ▬   events · claude v2      │──────────────────────│
│   imported · AI  │ ╭╮      ╭──╮                                      │ Event 37 of 114      │
│   ☑ events   993 │─╯╰──────╯  ╰───────────── trace + baseline ─────── │ 台阶型-L1             │
│   ☐ subevents    │                                                   │ 102.4731 s · 3.80 ms │
│   ☐ segments     │                                                   │                      │
│   ☑ baseline     ├───────────────────────────────────────────────────┤ Features             │
│ ▾ claude v2      │ Selected event                                    │  peak_pA      12.49  │
│   external · AI  │        ╭────────╮                                 │  mean_pS      47.3   │
│   ☑ events  1012 │ ───────╯        ╰──────                           │  …                   │
│ ▾ This session   ├───────────────────────────────────────────────────┤ Why this label       │
│   (not saved)    │ Events · ala v1 / events    [All labels ▾]  ◀ ▶   │  step: dur ≥ 0.5 ms, │
│   ☑ Threshold #1 │  #   Start (s)  Dur (ms)  Label      peak_pA  …   │  plateau_frac 0.97   │
│                  │  37  102.4731   3.80      台阶型-L1   12.49        │                      │
│ [Import run…]    │  38  102.6120   1.90      受硬件影响   7.10         │ [Zoom to event]      │
├──────────────────┴───────────────────────────────────────────────────┴──────────────────────┤
│ Click an event on the trace or in the table · ← → step through events · F zoom to event      │
└─────────────────────────────────────────────────────────────────────────────────────────────┘
```

### 4.3 顶栏

| 控件 | 行为 |
|---|---|
| 文件名 | 显示当前文件；悬停显示完整路径 |
| 状态标记 | `● Linked`：LDA TDMS，指纹已算好，结果可以进分析库。`◌ Fingerprinting…`：正在算指纹。`○ Not linked`：其他格式，或用的是主窗口处理后的数据；点它显示一句解释（"结果只在本次会话保留，可导出 CSV"） |
| Channel | 选分析哪个通道。LDA 文件默认电流通道，单位 pA |
| Signal（只在 LDA 文件且主窗口做过处理时出现） | `Raw file` / `Main-window data (processed)`。选后者时按"未关联"对待（见 4.8） |
| Range | 分析和显示的范围。选项：`Whole recording`；`Epoch k · 电压 · 起止时间`（LDA 文件，按命令通道的电压跳变切分，每段一项）；`N equal parts…`（原来的等分分段）；`Current view`；`Custom…`（输入起止时间）。◀ ▶ 切到上一个 / 下一个范围。**选电压段时自动跳过变压后的电容瞬变**（2026-12-11 用户同意；原定 1E，用户试用后要求现在就做，规则见 7.6） |
| Sampling rate | 只在文件本身不带采样率时显示为可编辑 |
| AI link | 开关本机接口（见 6.4）。开着时显示端口；收到新运行时左栏出现该运行并提示一次 |
| ? | 打开说明窗口（现有 `help_dialog`，加一页"界面与操作"） |

### 4.4 左栏：结果

- 一棵两层的树：运行 → 图层。运行分两组显示：分析库里的运行（标明 `imported` / `external`、操作者、是否可复现），和本次会话的内置检测结果（`This session · not saved`）。
- 每个图层一个勾选框（是否显示）和一个色块（横带颜色）；区间型图层显示事件数。
- 单击一个区间型图层把它设为**活动图层**：事件表列出它的事件，← → 在它的事件间移动。
- 悬停运行显示变更说明（改了什么、为什么、测试结果）、参数摘要、入库时间。
- `Import run…`：选一个运行包文件夹导入（与 AI 推送走同一段校验代码）。
- 没有任何结果时显示："No results yet. Use Detect on the right, import a run package, or turn on AI link and let your AI push one."

### 4.5 中间：trace、事件放大图、事件表

**Trace**

- 画法和交互与主窗口相同（`plot_line` 降采样 + `TraceInteractionController`）：左键拖动平移、右键拖动框选放大、右键单击撤销、双击恢复、滚轮缩放、Shift + 滚轮缩放 Y。
- 每个勾选的区间型图层在图的顶部占一条横带，自上而下按左栏的顺序排列；两次运行的同类图层上下相邻，哪里多了、少了、边界不同一眼能看出来。
- 数组型图层（基线、去工频后的电流）画成曲线。内置检测的基线、进入 / 退出阈值线也按数组型图层处理。
- 单击横带上或曲线上的事件位置 → 选中活动图层里的那个事件；选中的事件画一条全高的淡色带。
- 画法按总设计文档 9.4：只取可见范围内的事件，超过 2 000 个时按像素列合并。

**Selected event**（放大图）

- 显示选中事件及两侧各一倍事件长度（至少 2 ms）的原始数据，叠加经过该事件的各图层：子事件、拟合段画成台阶线，基线画成虚线。
- 没有选中事件时显示："Select an event to see it here."

**Events**（事件表）

- 列出活动图层的事件：`#`、`Start (s)`、`Dur (ms)`、`Label`，后面是特征列。默认显示前 6 个数值特征，`Columns…` 里勾选要显示的列（按图层 `kind` 记住）。
- 用 `QTableView` + 自定义模型，只画看得见的行，6 万多行也不卡。点列头排序。
- `All labels ▾` 按类别筛选。◀ ▶ 上一个 / 下一个。`Gallery` 打开 Gallery 窗口（4.12）。
- 表格、trace、放大图、右侧详情四处的选中状态同步。
- 对本次会话的内置检测结果，保留现有的 `Remove`（从列表里去掉选中的事件）和 `Export CSV…`（格式不变）。对分析库里的图层没有 `Remove`（入库的结果不可改，第 2 期用修正来表达）；`Export CSV…` 导出该图层的全部事件和特征。

### 4.6 右栏：四种工具

> **2026-12-11 调整（见 7.9）：** Detect、Levels、Manual 三种工具不搬进新窗口。右栏只有 Inspect，底部有一个打开旧窗口的按钮。下面 Detect / Levels / Manual 三段是原设计，保留作记录，不再实现。

**Inspect**（默认；选中事件时自动切到这里，除非正在 Detect / Levels 里操作）

- 事件序号、类别、起止时间、时长、所属运行和图层。
- 全部特征（名称、数值，单位在名称后缀里）。
- `Why this label`：显示判定依据（`rationale`）；没有时写 "No rationale provided by this run."
- 父事件 / 子事件的链接，点了跳过去。
- `Zoom to event`。
- 第 2 期在这里加"修改"的按钮。

**Detect**（内置事件检测）

- 现有 Event Detection 的参数表单原样搬过来（Detector / Baseline / Noise σ / Event filters，Reset、Detect Events、?）。
- 对顶栏的 Channel 和 Range 运行。结果成为 `This session` 下的一个运行（名称如 `Threshold #1`），带三个图层：事件（区间型）、基线（数组型）、阈值线（数组型）；并自动设为活动图层。
- 每次检测产生一个新的运行而不是覆盖上一次，所以可以把两组参数的结果上下对比；不要的在左栏右键 `Discard`。
- 结果摘要（事件数、σ、方向、阈值、剔除计数、警告）显示在 Detect 面板底部；警告同时出现在底部引导条。

**Levels**（台阶识别）

- 现有 Levels 的控件搬过来：电平个数 / 自动、Fit Levels、电平表（可改、增、删）、Idealize、直方图（可收起）、电平统计、跳转矩阵、Export CSV。
- 作用对象是 `This session` 里当前的内置检测结果（和现在一样）。理想化的结果作为该运行下的一个区间型图层（`kind = segment`，类别是电平号），画在横带上和放大图里。
- 直方图和统计表放在右栏；trace 和放大图用中间的公共视图，不再另画一份。

**Manual**（手动标记）

- 这个模式下中间区域换成现有的 Manual Selection 界面，原样嵌入，功能和代码都不改（Span Select / Click Peak、幅值模式、基线校正、分组、列表窗口、编辑、分组统计、导出）。它仍用自己的画布。
- 用户 2026-12-10 确认：这是早期的分析方法，已经很少用，保留即可，不并入新的修改工具。`manual_selector.py` 和 `spike_plot.py` 因此长期保留。

### 4.7 引导

- **底部引导条**：一行灰字，随状态变化，只说当前能做的下一步：

  | 状态 | 文字 |
  |---|---|
  | 刚打开，没有结果 | Choose a range above, then run Detect — or import results. |
  | 有结果，没勾选图层 | Tick a layer on the left to show it on the trace. |
  | 有图层，没选事件 | Click an event on the trace or in the table. |
  | 选中了事件 | ← → step through events · F zoom to event · Esc clear selection |
  | 检测有警告 | ⚠ + 警告内容（点击跳到 Detect 面板的摘要） |
  | 未关联 | Results stay in this session only. Export CSV to keep them. |

- **各面板的空状态**：左栏、放大图、事件表、Inspect 在没有内容时各显示一句话（见 4.4–4.6）。
- **悬停说明**：每个参数保留现有的 tooltip；顶栏每个控件加 tooltip。
- **说明窗口**：现有的参数说明加一页"界面与操作"（布局、鼠标键盘、图层是什么、Linked 是什么意思）。

### 4.8 两种数据来源

> **2026-12-11 调整（见 7.9）：** 新窗口只有"已关联"一种。非 LDA 文件和主窗口处理后的数据仍然打开旧窗口。

| | 已关联（Linked） | 未关联（Not linked） |
|---|---|---|
| 什么时候 | 当前文件是 LDA TDMS，且 Signal 选 `Raw file` | 其他格式；或 Signal 选了主窗口处理后的数据 |
| 数据从哪来 | Spikes Detector 自己从文件读所选通道（后台线程，pA / mV）；电压段从命令通道算一次 | 主窗口传进来的内存数据（和现在一样），单位不换算 |
| 坐标 | 文件采样点 | 内存数组下标 |
| 分析库里的运行和图层 | 显示 | 不显示 |
| AI 推送、导入运行包 | 可以 | 不可以 |
| 内置检测、台阶、手动标记、导出 CSV | 可以 | 可以 |

第 1 期不做"处理后的数据也对回原始采样点"（总设计文档 9.2 的裁剪溯源还没做）。

### 4.9 鼠标和键盘

| 操作 | 作用 |
|---|---|
| Trace 上的拖动、滚轮、双击、右键 | 与主窗口相同 |
| 单击 trace | 选中该位置的事件（活动图层） |
| ← / → | 上一个 / 下一个事件 |
| F | 视图对准选中的事件 |
| Esc | 取消选中 |
| Home | 回到当前 Range 的全图 |
| 单击左栏图层 | 设为活动图层 |
| 双击左栏图层 | 只显示这一个区间型图层 |

### 4.10 现有功能的去向

> **2026-12-11 调整（见 7.9）：** 表里 Setup、Event Detection、Levels、Manual Selection、每段结果的保存和恢复这几行不再执行：这些功能留在旧窗口里，原样不动。

| 现有功能 | 新位置 | 期次 |
|---|---|---|
| Setup：Load File | 去掉。文件由主窗口打开；再次点主窗口的 Spikes Detector 按钮时换成主窗口当前的文件（和现在一样） | 1 |
| Setup：Channel、Sampling Rate | 顶栏 | 1 |
| Setup：等分分段、Prev / Next | 顶栏 Range 的 `N equal parts…` 和 ◀ ▶（用户确认保留） | 1 |
| Event Detection：参数、Detect、摘要、表格、Previous / Next / Remove / Export CSV、参数说明 | Detect 面板 + 公共事件表 | 1 |
| Levels：拟合、电平表、理想化、直方图、统计、跳转矩阵、导出 | Levels 面板 + 公共视图 | 1 |
| Manual Selection 全部功能 | Manual 模式，原样嵌入，不改 | 1 |
| 每段结果的保存和恢复 | 每次检测是一个独立的会话内运行，切换 Range 不丢 | 1 |
| （新）分析库里的运行和图层、导入、AI 推送、两次运行对比、事件详情和判定依据 | 左栏、横带、Inspect | 1 |
| （新）Gallery：成批浏览、筛选、排序、多选 | Gallery 窗口 | 1 |
| （新）修正（主窗口和 Gallery）、审核区间、数值比对 | Inspect 和 Gallery 的修改工具 | 2 |

### 4.11 外观

沿用 `gui/styles.py` 现有的一套：`UI` 色板、`button_css()` 的三种按钮（主操作 / 普通 / 删除）、`dialog_style()`、白底卡片、侧栏宽度 270–300。曲线用现有的电流蓝 / 电压橙；图层横带用 `COMPARE_PALETTE`（不含蓝、橙），选中事件用现有的事件色。不引入新的配色。

### 4.12 Gallery 窗口（2026-12-10 用户新增的要求）

用途：一次看很多个识别出来的信号，快速发现分错类、误检和形状异常的，并成批修改。

**打开方式**：事件表标题行的 `Gallery` 按钮。它是 Spikes Detector 的第二个窗口，非模态，可以放到另一块屏幕上；两个窗口看的是同一份数据、同一个活动图层、同一个选中事件。

```text
┌──────────────────────────────────────────────────────────────────────────────────────────┐
│ Gallery · ala v1 / events        993 events · 214 shown · 3 selected                      │
│ Labels  [All 993] [台阶型-L1 120] [台阶型-L2 94] [尖峰-L1 86] [受硬件影响 371] …             │
│ Sort [Time ▾]   Group by label ☐   Y scale [Shared ▾]   Window [Fit event ▾]   Size ━━●━━  │
├──────────────────────────────────────────────────────────────────────────────────────────┤
│ ┌────────┐ ┌────────┐ ┌────────┐ ┌────────┐ ┌────────┐ ┌────────┐ ┌────────┐ ┌────────┐   │
│ │  ╭──╮  │ │   ╭╮   │ │ ╭───╮  │ │  ╭─╮   │ │   │    │ │ ╭──╮╭╮ │ │  ╭──╮  │ │   ╭╮   │   │
│ │──╯  ╰──│ │───╯╰───│ │─╯   ╰──│ │──╯ ╰───│ │───┴────│ │─╯  ╰╯╰─│ │──╯  ╰──│ │───╯╰───│   │
│ │#37 L1  │ │#38 hw  │ │#39 L2  │ │#40 L1  │ │#41 尖峰 │ │#42 burst│ │#43 L1  │ │#44 hw  │   │
│ │3.80 ms │ │1.90 ms │ │6.12 ms │ │2.04 ms │ │0.16 ms │ │4.40 ms │ │3.10 ms │ │0.90 ms │   │
│ └────────┘ └────────┘ └────────┘ └────────┘ └────────┘ └────────┘ └────────┘ └────────┘   │
│  …                                                                                        │
├──────────────────────────────────────────────────────────────────────────────────────────┤
│ Click to select · Shift / ⌘ click for several · double-click to open in the main window   │
└──────────────────────────────────────────────────────────────────────────────────────────┘
```

**每一格**：该事件的原始数据（两侧留边），基线画成虚线，可选叠加拟合段的台阶线；下面两行小字：序号 + 类别、时长。类别用颜色条区分（每个类别一种颜色，与主窗口横带按类别着色时相同）。

**顶部控件**

| 控件 | 作用 |
|---|---|
| Labels | 每个类别一个带数量的按钮，点了只看该类别，可多选 |
| Sort | 按时间、时长、幅值或任意一个特征排序 |
| Group by label | 勾选后按类别分成几节，每节一个标题 |
| Y scale | `Shared`：所有格子用同一个纵轴范围，幅值可以直接比；`Per event`：每格各自撑满 |
| Window | `Fit event`：每格显示整个事件；`Fixed…`：所有格子用同一个时间宽度，时长可以直接比 |
| Size | 格子大小，从每屏约 40 个到约 150 个 |

**操作**

- 单击选中；Shift 单击选一段；⌘ / Ctrl 单击加选；拖框选一片。方向键移动。
- 选中一个时，主窗口同步选中并把 trace 平移过去（主窗口顶上有 `Follow gallery` 开关）。
- 双击：回到主窗口并放大到该事件。
- 空格：把当前这一个放大到悬浮预览（带刻度），再按一次收起。

**修改（第 2 期，主窗口和 Gallery 同时具备）**

- 选中一个或多个后：数字键 1–9 改成对应的类别（类别与数字的对应显示在 Labels 一行）；`L` 输入一个新类别；`Delete` 标为误检；`U` 标为不确定；`⌘Z` 撤销。工具栏上有同样的按钮。
- 改边界、合并、拆分、补漏检要看清楚波形，在主窗口的 Inspect 里做；Gallery 里双击就过去。
- 每次修改按总设计文档的规则 6、9 存成修正：立即在两个窗口生效，原来的算法结果随时可以调出来，不会被新的运行覆盖。被改过的格子右上角有一个小标记。
- 按规则成批改（例如"半高宽小于 90 µs 的全部改成另一类"）不在这里做，那是改算法，应该让 AI 出一版新的运行（总设计文档第 7 节）。Gallery 的成批修改指的是人挑出来的那些。

**实现**

- Qt 自带的 `QListView`（图标模式）+ 模型 + 自绘代理。多选、拖框、键盘移动、只画看得见的格子，这些 Qt 已经做好。
- 缩略图用 `QPainter` 直接画折线并缓存成位图，不用 Matplotlib。实测（云端工作区，无显示器模式）：96 个缩略图、每个 300 个点共 59 ms，每个 2 000 个点共 132 ms；同样 96 个用 Matplotlib 子图要约 600 ms。每格的点数先按格子宽度做 min-max 降采样。
- 对未关联的数据和本次会话的内置检测结果也能用（只看，加现有的 `Remove`）。

### 4.13 几个概念的说明

**图层是什么。** 主窗口那条可以缩放、平移的 trace 始终是 NPA 自己根据原始文件画的，AI 不传图片。AI（或内置检测、或导入的历史结果）交给 NPA 的只是一张表："第几个采样点到第几个采样点是一个事件，类别是什么，各项特征是多少"，或者一条曲线（比如基线）。NPA 把它们画在同一条 trace 上：区间画成顶部的一条横带，曲线画成叠在 trace 上的线。这样的一组结果叫一个图层。同一个文件可以有很多个图层（不同的算法版本、事件和子事件、基线），各自可以勾选显示或隐藏，互不覆盖；点任何一个事件都能看放大图和它的全部数值。

**运行是什么。** 算法跑一次的全部产出：几个图层，加上这次用的代码、参数和说明。左栏按运行分组。

**AI 怎么用。** NPA 里没有聊天框。在 AI 自己的应用里对话（比如 Claude 桌面端），NPA 通过 MCP 适配层成为那个 AI 可以调用的一组工具，一次配置好之后每次都能用：

1. 打开 NPA，打开文件，点 Spikes Detector，打开 AI link。
2. 在 AI 的窗口里说要做什么，例如"看一下现在打开的文件 +180 mV 这一段，把通道开放事件找出来"。
3. AI 通过工具看文件信息、取数据片段和图片，然后在你的电脑上写代码、读原始文件、运行（规则 3：第 1 期自由代码在 NPA 之外执行）。
4. AI 把结果推送进来，Spikes Detector 左栏出现一次新的运行，勾选就能看到。
5. 你在 Spikes Detector 和 Gallery 里检查，在 AI 的窗口里说哪里不对（第 2 期起直接改，AI 能读到你的修正）；AI 改算法，再推送一版，新旧两版同屏对比。

条件：这个 AI 应用要能连接本地 MCP 服务，并且能在你的电脑上运行代码、读到原始数据文件。只能聊天、不能运行代码的 AI 做不了第 3 步。不连 MCP 也有退路：让 AI 生成一个运行包文件夹，用 `Import run…` 导入。

---

## 5. 代码结构

```text
core/analysis/                 不依赖界面，Python ≥ 3.10 的语法（真实数据测试要在只有 3.10 的环境里跑）
  fingerprint.py               file_sha256(path) → "file-sha256:…"
  lda_file.py                  LDA TDMS 的只读访问：文件信息、按片读取并换算成物理单位、电压段
  model.py                     Dataset / Run / Layer / Event 的数据类
  store.py                     分析库：建库与迁移、登记数据集、写入运行、查询
  exchange.py                  运行包：读取、校验、导入
  trace_tools.py               分箱（最小 / 最大 / 均值）、统计与直方图、轨迹图片
  intervals.py                 区间图层的可见范围选取与按像素列合并（纯函数）
api/
  service.py                   服务层：权限、操作者、焦点快照；界面和本机接口都调用它
  http_bridge.py               本机接口
  mcp_adapter.py               MCP 适配层（独立进程入口：python -m api.mcp_adapter）
gui/components/spikes_detector/
  __init__.py                  仍然导出 SpikesDetectorDialog（主窗口的调用方式不变）
  window.py                    新窗口：顶栏、三栏布局、引导条、模式切换
  session.py                   不依赖 Qt 的会话状态：数据来源、通道、范围、图层、活动图层、选中事件
  top_bar.py
  results_panel.py             左栏
  trace_panel.py               trace + 图层横带 + 事件放大图
  layer_artists.py             横带和选中标记的 Matplotlib 图元（调用 core/analysis/intervals.py）
  events_table.py              QTableView + 模型
  inspect_panel.py
  detect_panel.py              由 modules/event_detector.py 的参数表单改成
  levels_panel.py              由 modules/level_analyzer.py 改成
  manual_page.py               嵌入现有 ManualSpikeSelector
  gallery.py                   Gallery 窗口：QListView + 模型 + 自绘代理 + 放大预览
  gallery_state.py             Gallery 显示什么（不依赖 Qt）：筛选、排序、分组、每格的窗口和纵轴范围
  thumbnails.py                缩略图：每格取哪一段、降采样、纵轴范围、绘制
  modules/
    trace_interaction.py       保留
    help_dialog.py             保留，加一页
    manual_selector.py         保留，不改
    spike_plot.py              保留（只剩 Manual 在用）
    event_detector.py          1E 验收后删除
    level_analyzer.py          1E 验收后删除
    segment_manager.py         1E 验收后删除
  spikes_detector_dialog.py    1F 验收后删除
tools/
  ala_to_run_package.py        外部转换脚本（NPA 不导入它）
tests/
  test_analysis_*.py、test_api_*.py、test_spikes_window.py …（见第 8 节）
requirements-mcp.txt           只给 MCP 适配层用
```

`core/event_detection.py`、`core/level_analysis.py` 不改。主窗口只改 `open_spikes_detector()` 里传参的几行（把文件路径和"数据是否处理过"传给新窗口）。

删除旧文件都放在对应步骤验收之后，一步一步删，不提前删。

---

## 6. 非界面部分

字段、格式、接口的定义以总设计文档第 4、5、6 节为准，这里只列模块对外的函数。

### 6.1 `core/analysis`

```python
# fingerprint.py
def file_sha256(path: str, chunk_bytes: int = 8 << 20) -> str            # "file-sha256:<hex>"

# lda_file.py
def is_lda_tdms(path: str) -> bool
def read_info(path: str) -> dict        # n_samples, sample_rate_hz, channels, time_base, metadata
def read_slice(path: str, channel_key: str, start: int, end: int) -> np.ndarray   # 物理单位
def command_epochs(path: str) -> list[tuple[int, int, float]]            # (start, end, 电平 mV)
def sample_to_time(samples, sample_rate_hz: float, time_base: dict) -> np.ndarray

# store.py
class Library:
    def __init__(self, directory: str | None = None)       # 不存在则建库
    def probe(self, path) -> tuple[str, dict]              # 只算指纹和文件信息，不写库（校验运行包时用）
    def register_dataset(self, path: str) -> Dataset       # 命中 (路径, 大小, mtime_ns) 缓存则不重算指纹
    def get_dataset(self, fingerprint: str) -> Dataset | None
    def dataset_path(self, fingerprint: str) -> str | None # 最近路径；文件不在或已变返回 None
    def last_known_path(self, fingerprint: str) -> str | None
    def list_runs(self, fingerprint: str) -> list[Run]     # 含图层和摘要
    def get_run(self, run_id) / get_layer(self, layer_id) / get_code(self, snapshot_sha256)
    def add_run(self, dataset_id, run, code, layers) -> tuple[str, dict]   # 一个事务写入整次运行
    def query_events(self, layer_id, start=None, end=None, labels=None, fields=None,
                     limit=200, cursor=None) -> tuple[int, list[Event], str | None]
    def get_event(self, event_id: int) -> Event | None
    def event_children(self, event_id, limit=200) -> tuple[list[Event], bool]
    def layer_intervals(self, layer_id) -> tuple[start, end, 类别编号, 类别表, 事件 id]   # 界面画横带用
    def layer_array(self, layer_id) -> list[tuple[int, int, np.ndarray]]   # (start_sample, step, values)

# exchange.py
class PackageError(Exception):  errors: list[dict]        # {file, where, message}
class ActorNotAllowed(Exception)                           # 经本机接口推送却自称 user
def validate_package(package_dir: str, library: Library, *, ingest_channel="http") -> ValidatedPackage
def import_package(package_dir: str, library: Library, *, ingest_channel="http",
                   dry_run: bool = False) -> dict          # 总设计文档 6.2 push_run 的输出

# trace_tools.py
def bin_trace(y: np.ndarray, max_points: int) -> dict      # raw 或 binned，定义见总设计文档 6.2
def stats(y: np.ndarray, bins: int = 100, value_range=None) -> dict
def render_trace_png(channels: dict, start_sample: int, sample_rate_hz: float,
                     layers: list, width_px: int, height_px: int) -> bytes

# intervals.py
def visible(starts, ends, lo: int, hi: int) -> np.ndarray  # starts 升序；返回与 [lo, hi) 有重叠的事件下标
def merge_to_columns(starts, ends, lo: int, hi: int, n_columns: int) -> tuple[np.ndarray, np.ndarray]
```

`store.py` 用标准库 `sqlite3`，WAL 模式，`foreign_keys = ON`。写入由一把锁串行化；每个线程用自己的连接。库目录取环境变量 `NPA_LIBRARY_DIR`，没有则 `~/.npa/analysis/`。

### 6.2 `api`

- `service.py`：`Service(library)`。对本机接口暴露总设计文档 6.2 的十个方法；对界面另有 `import_package_from_ui()`。`FocusSnapshot` 由 Spikes Detector 更新、带锁；`navigate` 通过回调交给界面。操作者类别在这里强制：从本机接口进来的不可能是 `user`。
- `http_bridge.py`：`Bridge(service).start()` / `.stop()`；端口、令牌、`~/.npa/bridge.json`、`Host` / `Origin` 检查、错误码，都按总设计文档 6.1。
- `mcp_adapter.py`：按总设计文档 6.4。已确认（2026-12-10，PyPI）：`mcp` 2.3.0，要求 Python ≥ 3.10；`MCPServer(name, instructions=…)`、`@server.tool(name=…, description=…)`、`server.run(transport="stdio")`、`Image(data=…, format="png")`。`requirements-mcp.txt` 写 `mcp>=2.3,<3`。

### 6.3 外部转换脚本 `tools/ala_to_run_package.py`

`python tools/ala_to_run_package.py <by_file/0072 目录> <0072 的 TDMS> <输出文件夹> [--recorded-path <NPA 所在电脑上的 TDMS 路径>]`。按总设计文档 5.5 的对应关系生成运行包：位置取 `state.npz` 的整数采样点，特征取各 CSV，同时用 CSV 的时间核对位置，不一致就报错退出。代码快照收录 `code/` 下的全部脚本。只读取输入，不写回 T7。

### 6.4 AI link 的开关

本机接口默认**关闭**。在 Spikes Detector 顶栏打开后才开始监听，状态记在 `~/.npa/config.json`（`ai_bridge_enabled`），下次启动沿用。理由：不让程序在用户不知情的情况下开一个端口（见 10.3）。

---

## 7. 分步与检查点

每一步结束时测试全部通过，再请用户看；用户没通过不进下一步。提交由用户决定。

| 步 | 内容 | 自动测试 | 用户在程序里看什么 |
|---|---|---|---|
| 1A | `core/analysis` 全部模块；`tools/ala_to_run_package.py`；把 0072 转成运行包并导入一个临时库 | 指纹、LDA 读取、建库、校验的每一种错误、导入、重复导入、查询、分箱与统计、区间选取与合并；真实数据测试（见 8.3） | 无界面。给出导入结果的数字（3 个电压段、993 个事件、1 394 个子事件、8 517 个拟合段）和指纹 |
| 1B | `api` 三个模块 | 起一个真实的本机接口：令牌、`Host` / `Origin`、十个方法、每个错误码、权限（没有确认、删除、写修正的方法；操作者不能是 `user`） | 无界面。用 `curl` 的示例命令可以自己试 |
| 1C | 新窗口的骨架：顶栏、左栏、trace + 横带、放大图、事件表、Inspect、引导条、Import run、AI link。此时 Detect / Levels / Manual 三个模式显示"仍在旧窗口"并提供打开旧窗口的按钮（到 1E、1F 才搬进来） | 会话状态；窗口能建起来、载入数据集、勾选图层、选中同步（无显示器模式） | **第 1 期验收**（第 9 节）：0072 的两次运行同屏对比。同时看布局、配色、引导是否顺手 |
| 1D | Gallery 窗口（浏览）：缩略图、筛选、排序、分组、多选、与主窗口联动 | 缩略图的降采样和纵轴范围计算；窗口能建起来、筛选和排序的结果正确、两个窗口的选中同步（无显示器模式） | 用 0072 的事件图层成批看信号：滚动是否顺、格子里的信息够不够、联动是否顺手 |
| ~~1E~~ | **取消（2026-12-11，见 7.9）。** 原内容：Detect 和 Levels 搬进新窗口；Range 取代分段；LDA 数据改用 pA 并保留电压 | — | — |
| 1F | **缩小（2026-12-11，见 7.9）：** 右栏只留 Inspect 和打开旧窗口的按钮；帮助页；更新 Claude.md。不嵌入 Manual，不删旧对话框 | 窗口测试相应更新 | 和第 1 期验收一起看 |

估计的规模：新增和改写约 5 000–6 000 行代码，另加测试。1A、1B 没有界面，可以连续做完再一起给你看结果。

### 7.1 1A、1B 的结果（2026-12-10）

- 新增文件：`core/analysis/`（7 个模块）、`api/`（3 个模块）、`tools/ala_to_run_package.py`、`requirements-mcp.txt`、`tests/conftest.py` 和 10 个测试文件。现有程序代码没有改动。
- 0072 真实数据：转换 1.1 s，导入 0.9 s；指纹等于参考值；3 个电压段、993 个事件、1 394 个子事件、8 517 个拟合段，没有警告；每个事件和子事件的位置与 `state.npz` 相等；第一个事件 `[150097, 150287)` 在原始数据上比前面的基线高 7.8 pA。库文件 5.7 MB，另有两个数组文件（基线、去工频后的电流）。
- 这次运行入库后 `reproducible = false`：代码和参数都收进去了，但当时的 Python 和依赖版本没有记录。
- 测试：云端工作区（Python 3.13.18，`requirements.txt` 的固定版本，`mcp` 2.3.0，无显示器模式）全部测试 259 个通过、9 个跳过（跳过的是真实数据测试，那里看不到 T7）；用户电脑的 Linux 虚拟机（Python 3.10）里新测试加现有非界面测试共 184 个通过，其中真实数据测试 9 个。
- MCP 适配层按 AI 客户端的方式启动（`python -m api.mcp_adapter`，stdio）并用官方 SDK 的客户端调用过，十个工具都能列出、能调用。
- 与文档的出入：本机接口的发现文件位置可以用环境变量 `NPA_CONFIG_DIR` 改（测试用）；`store.py` 的函数表按实际写法更新在 6.1。


### 7.2 1C 的结果（2026-12-10，等用户在程序里验收）

**做了什么**

- 新窗口 `gui/components/spikes_detector/window.py`（`SpikesWorkbench`）和它的各部分：`session.py`（不依赖 Qt 的状态）、`top_bar.py`、`results_panel.py`、`trace_panel.py`、`layer_artists.py`、`events_table.py`、`inspect_panel.py`、`workbench_help.py`。约 2 300 行。
- 主窗口只改了 `open_spikes_detector()`：当前文件是 LDA TDMS 就打开新窗口，否则和以前一样打开旧窗口。新窗口的 Detect / Levels / Manual 三个模式里各有一个 `Open classic Spikes Detector` 按钮。
- `gui/components/spikes_detector/__init__.py` 改成用到时才导入，这样 `session.py` 可以在没有 Qt 的环境里测试。
- `npa_mcp.py`：MCP 适配层的启动脚本，AI 客户端按文件路径启动它，不依赖工作目录。
- `core/analysis/store.py` 加了 `layer_features()`（一次取出一个图层全部事件的特征）。

**与 4.x 的设计相比，这一步还没有的**

- Range 只有"整条记录"和各个电压段；`N equal parts…`、`Current view`、`Custom…` 在 1E 和内置检测一起做。
- 放大图里叠加的是各图层的横带和曲线；"拟合段画成台阶线"还没做。
- `Signal` 选择（原始文件 / 主窗口处理后的数据）和未关联模式在 1E 做；现在非 LDA 文件直接走旧窗口。
- Gallery 按钮在 1D 加。

**自动测试**

- 新增 `tests/test_spikes_session.py`（11 个，不需要 Qt）和 `tests/test_spikes_window.py`（26 个，无显示器模式）；`tests/test_api_mcp_adapter.py` 加了启动脚本的测试。
- 云端工作区（Python 3.13.18，固定版本，无显示器模式）：全部 298 个通过，9 个跳过（真实数据）。用户电脑的 Linux 虚拟机（Python 3.10）：非界面测试加真实数据测试 197 个通过。
- 用 0072 真实数据在会话层试过（不含界面）：算指纹 0.4 s、读电流通道 0.2 s、算电压段 0.3 s；激活 8 517 个拟合段的图层 22 ms，排序 2 ms；整条记录下 8 517 个拟合段的横带合并成 64 个矩形，每次重绘 0.16 ms。
- 我在无显示器模式下截了图检查布局（用合成数据）。**真实屏幕上的样子、字体、手感我看不到**，需要你验收。特别请看一眼：类别是中文时，放大图上方的那行标题能不能正常显示（图表默认字体没有中文，我加了回退到系统中文字体的处理，但没法在 Mac 上验证）。

### 7.3 AI 连接测试的结果（2026-12-10，真实 Claude 桌面端 + 0073）

**环境**：用户在 `claude_desktop_config.json` 里手动加了 `npa` 服务，`venv` 里装了 `mcp`；NPA 打开 0073，AI link 开启。

**只读调用**（全部正常）：`get_focus`、`get_dataset_info`、`list_runs`、`get_stats`、`get_trace_image`、`query_events`、`navigate`。第二次 `navigate`（带 `show_layers`）之后读焦点，视图范围与请求一致，请求的 3 个图层都在显示；另有 1 个基线图层也在显示，不确定是用户勾的还是 `show_layers` 没有取消其他图层。第一次 `navigate` 后读到的范围与请求不同，不确定是用户切了 Range 还是没生效，待用户确认。

**写入**：`push_run` 先 `dry_run` 再正式推入，两次：

| 运行 | 来源 | 图层 | 可复现 |
|---|---|---|---|
| `R_b43aafd63b3a4f4f` ala pipeline v1 (imported) | `tools/ala_to_run_package.py` 转换现有结果 | 3 个电压段、1 986 个事件、2 975 个子事件、16 777 个拟合段、基线、清理后曲线 | 否（没有环境信息） |
| `R_49641009067305b8` vseg threshold v1 | AI 在外部写的 `vseg_detect.py`（代码随包存入） | 6 个电压段、5 个瞬变排除段、基线、1 279 个事件 | 是 |

**vseg threshold v1 的做法**（用户要求：按电压分段，去掉每次变压后的电容瞬变）：按命令电压分段；每段开头丢掉一小段，长度按数据测（5 ms 分块的中位数与 20 ms 之后相差不到 0.5σ），0073 上是 45–95 ms；每段内用 20 ms 分块求基线，0.2 ms 滑动平均超过 6σ 记为事件，方向跟电压符号。对照：把信号反向再检测一次，6σ 时各段都是 0 个（5σ 时 +160 mV 段有 20 个）。

**与现有流程对比（正电压三段）**：vseg 1 243 个事件里 1 240 个落在现有流程的事件上；现有流程另有 795 个 vseg 没有，其中 561 个它自己标为"受硬件影响·噪声"。

**测试中发现并修掉的问题**：`render_trace_png` 画事件少于 2 000 个的图层时没有保证最小宽度，不足一个像素的横条会被画没（整段 30 s 的图上大部分事件没有横条）。已改为每条至少约 1.5 像素宽，加了测试 `test_render_draws_every_sparse_short_event`（不改时失败，改后通过）。程序界面里的横带（`LaneCollection`）原本就有最小宽度，不受影响。

**提出但没做的**：`get_trace_image` 画整条记录时纵轴被 ±10 500 pA 的瞬变撑满，看不到信号。AI 侧现在的做法是按电压段取图并跳过瞬变。程序界面的 Range 选电压段时也自动跳过瞬变：用户 2026-12-11 同意，已提前做（见 7.6）。

**当时没处理的**：`test_api_http_bridge.py::test_oversized_body_is_413` 在云端全量测试里偶尔失败（BrokenPipe），是测试本身的时序问题；已在 7.5 改掉。

### 7.4 用户试用 1C 时发现的两个问题（2026-12-11，已改，等用户重启程序后确认）

用户反馈：左栏有些图层能勾上但取消不了；连续点击后程序报 `IndexError`（`events_table.py` 的 `headerData`）并退出。

| 问题 | 原因 | 改动 |
|---|---|---|
| 事件类图层取消勾选无效 | Qt 把点勾选框也算作"点了这一行"，而点这一行会把图层设为活动图层，设为活动图层又会把它勾上。曲线类图层不能当活动图层，所以不受影响 | `results_panel.py` 新增 `LayerTree`：点在勾选框上只改显示与否，点名称才设为活动图层 |
| 连点勾选框触发"只显示这一层" | Qt 把第二次快速点击报成双击 | 同上：落在勾选框上的双击按又点了一次处理 |
| `IndexError` 后程序退出 | `reload_layer` 先直接改了模型的列，再做模型重置；两者之间表头一重绘，就按旧列数来问，下标越界。PyQt6 里这类函数抛异常会让整个程序退出 | `events_table.py`：列只在模型重置期间更换；`headerData`、`data`、`sort_key` 越界时返回 `None` |

**测试**：`tests/test_spikes_window.py` 新增 5 个，用真实的鼠标点击事件（之前的测试直接改勾选状态或直接发信号，所以没测到）。改之前其中 4 个失败、1 个通过（点名称设为活动图层，本来就对）；改之后全部通过。表头在两步之间按旧列数来问这一点，单独做了实验确认。云端全量 304 个通过，9 个跳过。

### 7.5 全局异常处理（2026-12-11 用户同意）

**问题**：PyQt6 里，界面回调（按钮响应、表格取数、重绘等）抛出的 Python 异常如果没人接，整个程序直接退出。程序原来没有装任何处理。

**做法**：新文件 `gui/error_guard.py`，`main.py` 在创建应用后调用 `install_error_guard()`。

| 情况 | 行为 |
|---|---|
| 界面回调或后台线程里出现未处理的异常 | 完整的错误信息追加写入 `~/.npa/errors.log`（带时间），同时照旧打印到终端；程序不退出 |
| 提示 | 弹一个不阻塞的提示框：说明出了什么错、程序仍在运行、日志在哪里，可展开看详细信息。提示框在出错的回调返回之后才弹出（不在重绘过程中开对话框） |
| 同一个错误反复出现（比如每次重绘都错） | 30 秒内同一位置的同一种错误只提示一次，其余只记日志；已有提示框开着时也只记日志 |
| Ctrl+C、正常退出 | 不拦截 |
| 启动阶段（应用对象还没建好）出错 | 不拦截，和以前一样报错退出 |
| 日志大小 | 超过 2 MB 时把旧的改名为 `errors.log.1`，重新开始 |

**不做的**：不自动上报、不自动重启、不尝试恢复界面状态。出错后界面可能处于不一致的状态，提示框里会建议保存并重启。

**测试**：`tests/test_error_guard.py`（12 个）。其中一项在子进程里真的让按钮回调抛异常：不装时进程异常退出，装了以后进程正常结束并且日志里有错误信息。

**结果（2026-12-11）**：云端全量 316 个通过，9 个跳过。另外在无显示器模式下启动真实的 `main.py`，在定时器回调里抛异常：程序继续运行，提示框弹出，日志写入。真实屏幕上提示框的样子没验证。

**顺带改的测试**：`test_api_http_bridge.py::test_oversized_body_is_413` 原来真的发送 1 MB 请求体，而服务端只看长度就拒绝并关连接，客户端偶尔写到一半报 BrokenPipe（全量测试 4 次里失败 2 次）。改成只发请求头；单独连跑 15 次、全量 1 次都通过。服务端代码没动。

### 7.6 用户重启后的两条反馈（2026-12-11）

**反馈 1："label 信息又没有了"。** 7.4 改成"勾选框只管显示"之后，勾上事件图层不再自动列出事件，表格和右侧详情是空的，要再点一次图层名称才有。改之前勾选就能看到（那是 7.4 那个问题的副作用），用户已经习惯这样用。

规则改为：

| 操作 | 结果 |
|---|---|
| 勾上一个事件类图层，当时没有活动图层 | 它成为活动图层，表格列出它的事件 |
| 勾上一个事件类图层，当时已有活动图层 | 只显示，活动图层不变 |
| 取消勾选活动图层 | 活动图层换成另一个仍在显示的事件类图层（优先 `kind` 为 `event` 的，其次按左栏顺序第一个）；一个都没有时表格清空 |
| 点图层名称 | 设为活动图层（不变） |
| 双击图层名称 | 只显示这一层（不变） |

引导条和空表格的提示文字相应改为"勾选或点名称"。

**反馈 2：切到电压段时瞬变还在。** 原定 1E 做，现在提前做。

- 每个电压段的 Range 从瞬变结束处开始。`Whole recording` 不变，仍然包含瞬变。不设开关：想看瞬变就选 `Whole recording`。
- 瞬变多长按数据测，规则和 vseg threshold v1 相同：变压后按 5 ms 分块取中位数，第一个"与 20 ms 之后相差不到 0.5σ"且下一块也满足的块就是结束处；最短 20 ms，最长 500 ms。σ 取该段末尾（最多 2 s）的稳健噪声。
- 变压后头 5 ms 的中位数与稳定值相差不到 3σ 时，认为没有瞬变，不跳过（合成数据、补偿调得很好的记录）。第一段前面没有变压，也不跳过。
- 始终用电流通道来测，这样切换显示通道时 Range 不变。
- Range 下拉项的时间按新的起点显示，鼠标停在上面会说明跳过了多少毫秒。
- 新文件 `core/analysis/settle.py`（纯 numpy），测试 `tests/test_analysis_settle.py`；会话和窗口的测试各加一项；真实数据测试加一项（0072 各段跳过的长度在 20–200 ms 之间）。

**结果（2026-12-11）**

- 真实数据实测跳过的长度：0072 各段 45 / 85 / 70 / 90 / 95 ms，0073 各段 45 / 95 / 70 / 75 / 85 ms（0073 与 vseg threshold v1 测得的完全相同）。从文件读每段的头尾来测，两个文件各约 0.5 s（Linux 虚拟机）。
- 测试：`test_analysis_settle.py` 7 个；`test_spikes_session.py` 加 2 个；`test_spikes_window.py` 加 3 个、改 2 个（勾选规则变了）；`test_realdata_0072.py` 加 1 个。云端全量 328 个通过，10 个跳过；虚拟机上 settle、会话、真实数据三个文件 30 个通过。
- 真实屏幕上的效果等用户重启后确认。

### 7.7 两套结果对比时只看到一套的 label（2026-12-11 讨论，用户决定先不改）

现状：表格和右侧详情只跟当前列出的那个图层；点另一排横带上的事件没有反应；两个图层都叫 `events` 时，表格列的是哪一套不够明显。

讨论过的改法（都没做）：A 点哪排横带就选中哪排的事件并切换表格；B 详情里加一栏"其他图层在这个位置"的事件和 label；C 鼠标悬停提示；D 横带上写 label（不建议）；E 按"两套都有 / 只有甲 / 只有乙"的对比表（原计划第 2 期）。我的建议是 A + B，再给表格标题加图层色块。

用户决定：先不改，继续做后面的步骤。以后要做时从这里接着谈。

### 7.8 1D 的结果：Gallery 窗口（2026-12-11，等用户在程序里验收）

**做了什么**

- 事件表标题行多了 `Gallery` 按钮（有活动图层时可用）。Gallery 是第二个窗口，非模态，跟着主窗口的活动图层；主窗口关闭时一起关。
- 新文件 `gallery.py`（窗口，约 630 行）、`gallery_state.py`（不依赖 Qt 的状态，约 170 行）、`thumbnails.py`（约 150 行）。`session.py` 把排序抽成 `sort_indices()` 供事件表和 Gallery 共用，加了 `baseline_segments()`。
- 每格：事件前后各留半个事件长度的原始数据，事件所在的一段有浅色底，同一次运行里的基线画成虚线，左边一条类别颜色，下面两行字（序号 + 类别；时长，按某个特征排序时再加上它的值）。鼠标悬停有完整信息。
- Labels 按钮（可多选）、Sort（时间 / 时长 / 任一数值特征，可倒序）、Group by label（每个类别一节带标题）、Y scale（Shared / Per event）、Window（Fit event 或固定 2–100 ms）、Size。
- 单击、Shift / ⌘ 单击、拖框多选，方向键移动；双击或回车回到主窗口并放大到该事件；空格在窗口里浮出带刻度的放大图，跟着当前格子换，再按空格或 Esc 或点一下收起。
- `Follow in main window`（默认开）：Gallery 里选中 → 主窗口选中并平移过去（必要时换 Range）；主窗口里选中 → Gallery 里选中并滚动到它。关掉后两边各选各的。
- Gallery 的筛选、排序、分组是它自己的，不改事件表的筛选和排序。换活动图层时回到默认。

**与 4.12 的设计相比的出入**

| 设计里写的 | 实际 | 原因 |
|---|---|---|
| `Follow gallery` 开关在主窗口顶上 | 在 Gallery 窗口的控件行，叫 `Follow in main window` | 用的时候眼睛在 Gallery 上 |
| Window 的 `Fixed…` 输入一个宽度 | 下拉里直接给 2 / 5 / 10 / 20 / 50 / 100 ms | 少一个输入框 |
| 可选叠加拟合段的台阶线 | 没做 | 设计里是可选项；主窗口放大图里也还没有 |
| 类别颜色与主窗口横带按类别着色时相同 | Gallery 有自己的一组类别颜色 | 主窗口横带现在按图层着色，没有按类别着色 |
| 格子大小从每屏约 40 个到约 150 个 | 默认窗口大小下约 17–85 个，最大化后更多 | 再小字就放不下了 |
| 对未关联的数据和内置检测结果也能用 | 还不能 | 这两样在 1E 才进新窗口 |
| 放大预览是悬浮窗 | 浮在 Gallery 窗口里面的一块面板 | 独立的悬浮窗在不同系统上抢焦点、自动隐藏的行为不一致 |

**一个需要用户看了再定的地方**：Y scale 默认是 Shared。0073 的现有流程事件全部显示时，共同范围是 −17 到 448 pA，几个 400 pA 的事件把刻度撑大，5–10 pA 的事件看起来几乎是平的。先按类别筛选，或者换成 Per event，就看得清。默认值要不要改成 Per event，等用户用过再说。

**自动测试**

- `tests/test_spikes_thumbnails.py` 15 个（不需要 Qt）：每格的窗口、降采样保留极值、纵轴范围、基线插值、多类别筛选、排序、分组、没有类别的事件、换图层后复位。
- `tests/test_spikes_gallery.py` 19 个（无显示器模式）：打开、格子确实画出了曲线并用缓存、类别按钮、排序分组、各控件、两个方向的联动、Follow 关掉、多选、真实鼠标点击（含 Ctrl、Shift）、双击和回车、空格预览、跟着活动图层和通道变、网格得到焦点时不会误选第一个事件、关主窗口时一起关。
- 云端全量 362 个通过，10 个跳过。用户电脑的 Linux 虚拟机上不依赖 Qt 的三个文件 35 个通过。
- 真实数据（0073，虚拟机，不含界面）：现有流程的 1 986 个事件，排序 0.1 ms、共同纵轴范围 4 ms、100 格的数据 5 ms、分组加排序 1 ms（25 节）；16 777 个拟合段，排序 1.3 ms、共同范围 30 ms。
- 合成数据（云端，含界面，约 1 万个事件）：打开 Gallery 到第一屏画完 0.4 s；筛选、排序、分组、改大小各约 0.2 s；滚动到中间 0.1 s。
- 我在无显示器模式下截了图检查布局（合成数据）。真实屏幕上的滚动是否顺、字体、拖框选择的手感，我看不到。

**检查点（用户）**：打开 0073，勾上现有流程的 `events`，点 `Gallery`。看滚动是否顺、格子里的信息够不够、联动是否顺手。

### 7.9 计划调整：1E 取消，1F 缩小，第 1 期收尾（2026-12-11 用户决定）

**讨论的结论**

- 内置的 Threshold / CUSUM 检测和台阶识别是旧代码。它们是写死的算法，只能调参数；结果不进分析库，没有代码版本和出处，没法和下一版逐个比对。对"AI 写算法 → 人审核 → 再改"这个循环没有用处。
- 它们能做的事，AI 在外部写一版几秒钟就能做到，而且带代码、可复现、能对比（vseg threshold v1 就是这样）。
- 对后续迭代真正缺的是第 2 期：修正、审核区间、新旧结果与修正的比对。

**决定**

| 原计划 | 现在 |
|---|---|
| 1E：把 Detect、Levels 搬进新窗口，Range 的等分 / 当前视图 / 自定义选项，未关联模式，新旧结果逐个相等的测试，验收后删 `event_detector.py`、`level_analyzer.py`、`segment_manager.py` | **取消。** 旧窗口和这些文件原样保留，不搬也不删 |
| 1F：把 Manual 嵌进新窗口，帮助页，删除旧对话框 `spikes_detector_dialog.py`，更新 Claude.md | **缩小**为：新窗口右栏去掉 Detect / Levels / Manual 三个模式，只留 Inspect 和一个 `Classic Spikes Detector…` 按钮；更新帮助页和 Claude.md。旧对话框不删 |
| 非 LDA 文件、主窗口处理后的数据 | 和现在一样打开旧窗口（新窗口只支持 LDA 的 TDMS） |
| Range 的 `N equal parts…`、`Current view`、`Custom…` | 不做。它们是给内置检测选范围用的；等分分段在旧窗口里照旧可用 |

**留下的缺口**：新窗口里没有 AI 就不能检测。换一个文件想用同一版算法，要让 AI 再跑一次，或者自己在终端运行存进分析库的脚本。"在 NPA 里把某次运行的算法用到当前文件"属于总设计文档的第 4 期，用户确认先不提前。

**之后**：第 1 期验收、提交；然后写第 2 期设计文档（修正、审核区间、比对），7.7 讨论的"两套结果对比"并进去一起设计。

**收尾做了什么**

- `window.py`：去掉模式切换和三个"仍在旧窗口"的占位页；右栏标题 `Inspect`，底部 `Classic Spikes Detector…` 按钮（提示里写明旧窗口里有什么）。
- `workbench_help.py`：按现在的行为重写了勾选规则、Range 跳过瞬变，加了 Gallery 一节和旧窗口的说明。
- 测试相应更新。
- 云端全量 363 个通过，10 个跳过。

**第 1 期验收清单（用户，重启 NPA 后）**

1. 打开 0073，点 Spikes Detector：左栏有两套结果；勾选即显示，第一个勾上的事件图层直接列进表格；勾选框能取消；点名称切换表格。
2. Range 切到某个电压段：起点在瞬变之后，纵轴是信号的量级。
3. 点 `Gallery`：成批看事件，筛选、排序、分组、多选、与主窗口联动、空格放大。
4. 右栏只有 Inspect；底部 `Classic Spikes Detector…` 能打开旧窗口。打开一个非 LDA 文件再点 Spikes Detector，直接是旧窗口，功能和以前一样。
5. `?` 帮助页的内容与实际一致。
6. AI link：已在 2026-12-10/11 用真实 Claude 桌面端验证过（7.3）。

**还没定的小事**：`gui/components/spikes_detector/modules/manual_selector.py.backup` 要不要删；`ac7353c` 要不要打标签。

---

## 8. 测试

### 8.1 在哪里跑（2026-12-10 实测）

| 环境 | 能跑什么 | 说明 |
|---|---|---|
| 云端工作区：Python 3.13.18，可装 `requirements.txt` 里的全部固定版本（PyQt6 6.8.1 无显示器模式可用） | 全部测试，含界面测试 | 在项目的一份拷贝上跑；看不到 T7 |
| 用户电脑上的 Linux 虚拟机：Python 3.10，numpy 2.2.6、scipy 1.15.3、nptdms 1.13 | 非界面测试、真实数据测试 | 直接对项目目录和 T7（只读）跑；PyQt6 在这里缺系统库，界面测试跑不了。现有的 `test_event_detection`、`test_level_analysis`、`test_plot_decimation` 共 37 个在这里通过 |
| 用户的 Mac（项目 `venv`，Python 3.13） | 全部 | 最终以这里为准。命令：`QT_QPA_PLATFORM=offscreen ./venv/bin/python -m pytest --import-mode=importlib tests` |

我在前两个环境里跑；Mac 上的那一遍需要你跑，或者你授权后我再想办法。

### 8.2 新增的测试文件

- `test_analysis_fingerprint.py`、`test_analysis_lda_file.py`（用 `TdmsWriter` 造 LDA 文件，沿用 `test_lda_recording.py` 的写法，含有缺口的文件）
- `test_analysis_store.py`、`test_analysis_exchange.py`（每条校验规则一个用例）
- `test_analysis_trace_tools.py`、`test_analysis_intervals.py`
- `test_api_service.py`、`test_api_http_bridge.py`、`test_api_mcp_adapter.py`
- `test_ala_to_run_package.py`（造一个很小的 `by_file` 目录）
- `test_spikes_session.py`（不需要 Qt）、`test_spikes_window.py`（无显示器模式）
- `test_spikes_gallery.py`（1D：缩略图计算；筛选、排序、选中同步）
- `test_spikes_detect_parity.py`（1E：新旧窗口的检测和台阶结果逐个相等）

### 8.3 真实数据测试

`tests/test_realdata_0072.py`，T7 没挂载时自动跳过。检查：

- 0072 的指纹等于总设计文档 4.2 的参考值。
- 转换 → 导入后：电压段 3、事件 993、子事件 1 394、拟合段 8 517。
- 第一个事件是 `[150097, 150287)`；从原始文件读这一段，均值比它前面的基线高 7–8 pA。
- 每个事件的 `start_sample`、`end_sample` 与 `state.npz` 相等。

运行包输出到临时目录，库用临时目录（`NPA_LIBRARY_DIR`），不碰 `~/.npa/analysis/`，不写 T7。

---

## 9. 第 1 期验收步骤（1C 结束时）

准备工作我已做完：0072 的现有结果已转成运行包，放在 `run_packages/0072_ala_v1/`（19 MB，不进版本库）。

**第一部分：不需要 AI，先看窗口**

1. 启动 NPA，打开 `0072-Detection 0.5 uM Alamethicin 120 mV ~ 200 mV-045.tdms`，点 Spikes Detector。顶栏应先显示 `Fingerprinting…`，约一秒后变成 `Linked`。第一次打开会新建分析库 `~/.npa/analysis/`。
2. 左下角 `Import run…`，选 `run_packages/0072_ala_v1` 文件夹。左栏出现 `ala pipeline v1 (imported)`，下面六个图层。
3. 勾选 `events`、`baseline`；单击 `events` 让它成为活动图层。trace 顶部出现一条横带，下面的表格列出 993 个事件。
4. 试一遍：点表格里的行、点 trace 上的事件、← →、F、Esc；Range 换到 `Epoch 6 · +200 mV`；勾选 `subevents` 和 `segments` 看多条横带；表头排序、`All labels` 筛选、`Columns…`；右侧 Inspect 里的数值和判定依据。
5. 看布局、配色、文字、引导是否顺手，告诉我要改的地方。

**第二部分：AI 推送一版新的（MCP）**

| 步骤 | 谁做 |
|---|---|
| 1. 在项目 `venv` 里装 MCP SDK：`./venv/bin/python -m pip install -r requirements-mcp.txt` | 用户 |
| 2. 在 Claude 桌面端的本地 MCP 服务配置里加入下面这一段，然后重启桌面端（配置入口以 Claude 的文档为准） | 用户 |
| 3. 在 Spikes Detector 顶栏打开 `AI link` | 用户 |
| 4. 我通过 MCP 工具读 0072 的信息和数据片段，在外部写一版新的检测并运行，推送进来 | 我 |
| 5. 左栏出现新的运行；勾选两次运行的 `events`，两条横带上下对比；切换活动图层，表格和详情随之变化 | 用户 |

```json
{
  "mcpServers": {
    "npa": {
      "command": "/Users/mr.curlyw/Desktop/NPA3/venv/bin/python",
      "args": ["/Users/mr.curlyw/Desktop/NPA3/npa_mcp.py"],
      "env": {"NPA_ACTOR_NAME": "Claude"}
    }
  }
}
```

第 4 步的"新一版"改什么到时候再商量；验收只要求流程走通、两次运行能同屏对比。MCP 配置如果遇到问题，第 4 步可以先改成我生成运行包、你用 `Import run…` 导入，MCP 的问题单独解决。

说明：我的命令在你电脑上的一个 Linux 虚拟机里运行，它访问不到你 Mac 上的 `127.0.0.1`，所以我不能直接调用本机接口，只能经过 MCP 适配层。这正是设计里 AI 的正常路径。

---

## 10. 用户的决定（2026-12-10：除第 7 项外按建议执行）

1. **1.1 的理解对不对**：工作台 = 重做后的 Spikes Detector，主窗口不叠加图层。对应第 2 节的四处改动。
2. **运行包输出到哪里**。建议在项目下新建 `run_packages/` 并加进 `.gitignore`（不提交）。T7 我只有只读权限；`Claude outputs/` 你说过不要动。
3. **AI link 默认关闭**，在 Spikes Detector 里手动打开（6.4）。另一种做法是随 NPA 启动自动开。
4. **修改功能什么时候做。** 建议按上面的顺序：第 1 期把两个窗口的浏览做扎实，第 2 期一开始就做修改（主窗口和 Gallery 共用同一套修正）。如果你想更早能改，可以把第 2 期的修正提到 1D 之后、搬 Detect / Levels（1E）之前。
5. **`Load File` 按钮去掉**（4.10）：以后只从主窗口打开文件。
6. **内置检测每次产生一个新的会话内运行、不覆盖上一次**（4.6）。
7. **`manual_selector.py.backup`**（163 KB，在版本库里）要不要在 1F 一并删除——**未定**，到 1F 再问。Manual Selection 本身不动。
8. **版本号**：`gui/__init__.py` 里现在是 `3.6`。建议这一期在分支上改成 `4.0.0a1`。

---

## 11. 风险

- **新旧窗口结果必须一致。** Detect 和 Levels 只搬界面、不动算法，用 `test_spikes_detect_parity.py` 保证。LDA 数据从 nA 改成 pA 后，以 σ 为单位的阈值不受影响；Baseline 的 `Fixed value`、Levels 表里手填的电平值单位会从 nA 变成 pA，界面上标明单位。
- **内存。** 已关联时 Spikes Detector 自己读一份所选通道。0072 一个通道 93 MB；该文件夹最大的文件（952 MB）一个通道约 315 MB，加上主窗口已有的两个通道。只读所选通道，命令通道算完电压段就释放。
- **界面只能由用户验收。** 我能跑无显示器的界面测试（能建窗口、不报错、状态同步），看不到实际的样子。1C、1D 留了专门看布局和引导的检查点，这两步预计要来回改几次。
