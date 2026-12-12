# Architecture & UX 优化设计(B line)

日期:2026-12-11
状态:**定稿(2026-12-11 用户批准)。** 已决:分期顺序 B0→B1→B2→B4→B5→B3(B5 视觉精修与功能盘点,2026-12-12 用户立项);仓库里的笔记迁出后 git 停止跟踪、历史保留(不改写历史);PSD / Curve Fit 改为非模态(B4 实施,见 §2 B4.3 的分步说明);旧版 Spikes Detector 按"工作台吸收后再定去留"处理。
依据:两份只读审计(架构审计 + UX/导航审计,均基于 npa4 @ fe1b6f8),发现均有 文件:行号 证据。
基线:`daily-v1`(npa4 二期修复 + AI 循环改进提交后的提交点);分支 `arch-ux`,独立 worktree。

---

## 1. 目标与不做的事

**目标**:在不改变任何分析结果和数据格式的前提下,解决日常使用中最高频的摩擦(卡顿无反馈、弹窗轰炸、手势矛盾、窗口不同步),并偿还阻碍后续开发的架构债(配置路径混乱、数据接口不统一)。

**明确不做**:
- 不动 A line 领地:`core/analysis/`、`api/`、`npa_mcp.py`、spikes_detector 工作台内部(window.py、session.py、gallery.py 等)。涉及主窗口 → 工作台路由(main_window.py:1376-1387)的改动需先出接口变更说明,与 A line 协调。
- 不重写旧版 Spikes Detector 巨石(manual_selector.py 3557 行、spikes_detector_dialog.py 1230 行,无测试、hasattr 吞错 111+55 处)。只做外围统一,整体重写记为已知技术债,等 NPA4 工作台吸收其功能后再定去留。
- 不换框架、不做视觉重设计(沿用 gui/styles.py 现有体系,只做归并)。

**总验收标准(每期都适用)**:
- 全量测试不低于基线(515 passed);每期新增针对性回归测试。
- 处理、保存、导出的数值结果与基线完全一致(行为变化仅限交互与反馈)。
- 每期结束出一份真实屏幕人工验收清单,用户验收通过后才集成进 `stable`。

---

## 2. 分期

### B0 环境隔离与基建(先行,保护所有开发线)

1. **配置路径环境变量化**:`ConfigManager` 支持 `NPA_CONFIG_DIR`(utils/config_manager.py:15 写死 `~/.npa`),与 error_guard.py:22、http_bridge.py:18 已有的行为对齐;`gui/styles.py:782` 的 `ui_icons` 跟随。
2. **合并第二套存储**:histogram 的 `SettingsManager` 写到 `~/.npa3`(settings_manager.py:29),并入 ConfigManager。
3. **笔记路径修复**:`NotesManager` 默认 `./notes` 相对当前工作目录(notes_manager.py:17),用户笔记已被提交进仓库(notes/*.txt)。改为配置目录下固定路径 + 一次性迁移;仓库里已有笔记的处置需用户决定(见 §4)。
4. **确定 bug 修复**:双击处理后文件同时触发"加载"和"重命名"(processed_files_widget.py:53 + main_window.py:785)。
5. **只写不读的设置读回**:window_size、splitter_sizes、right_splitter_sizes、sampling_rate、visible_channels(main_window.py:65-79 写入,启动从不读取)。
6. **测试基建**:加 pytest 配置;给 ConfigManager/NotesManager 加可注入路径,替换 4 处 monkeypatch;修复 test_ui_and_filter.py:18 污染真实 `~/.npa` 的问题。
7. 版本号统一(`__init__.py:7` 是 "2.1.0",`gui/__init__.py:6` 是 "4.0.0a1")。

### B1 响应性与反馈(日常痛点最大)

1. **文件加载移到后台线程**(main_window.py:865 同步执行 TDMS 读取),加载中显示忙碌状态,禁止重入。
2. **Process/Preview 移到后台线程**(:1037、:1068),套用 PSD 已有的 Worker 模式。
3. **弹窗精简**:Process 成功改 statusBar 通知(:1119-1120);Save 流程一次完成(自动填名后不再打断,:1145-1158);保存成功改非模态提示(:1191)。
4. **文件列表体验**:方向键/回车加载(目前只认鼠标单击,:191)、记住最近文件夹(recent_folders 已有写入函数但无人调用)、支持拖放。

### B2 交互与风格统一

1. **手势统一**:PlotInteractionController(a416cef 引入)推广到 Histogram 时间图、PSD、Curve Fit;消除右键拖/左键拖/双击在不同窗口语义相反的问题(各窗口专用选区工具保留,用一致的修饰键进入)。
2. **样式归并**:histogram 的 `StyleSheets`(dialog_config.py:116)并入 gui/styles.py;旧版 Spikes 和 State Label 的硬编码颜色改走统一样式;清理 styles.py 中 0 引用的 DARK_COLORS 等死符号。
3. **导出/复制统一**:剪贴板复制三种实现、CSV 导出八处实现收敛为一个工具模块;统一默认导出目录(旧版 Spikes 目前落在进程当前目录,event_detector.py:821)。

### B3 数据接口与状态模型(架构核心,风险最高)

1. **统一分析工具数据接口**:四种不同的 `set_data` 签名收敛为一个带采样率、来源路径、单位的上下文对象;采样率单一来源(目前主窗口/PSD/旧版 Spikes/State Label 各自维护)。
2. **文件切换通知**:主窗口换文件时通知已打开的非模态工具(默认提示可刷新,不强制)。
3. **当前数据单份持有**:`main_window.processed_data` / `data_processor.current_data` / `visualizer.data` 三份手动同步(:1100-1101、:1006-1012)收敛为单一数据模型。
4. **显式化隐藏规则**:View 标签页的通道可见性目前会悄悄决定分析工具拿到的通道(data_visualizer.py:221-237)——改为分析入口处明示并可选。
5. 处理操作的中文字符串协议(tabs.py:562-570 ↔ data_processor.py:1682)改为枚举。

### B4 导航与用户引导

1. **Help 重写**:现内容过时(main_window.py:1451-1486),补鼠标规则、快捷键表、各工具简介;菜单栏补全(目前只有 File/Help 两项且无快捷键)。
2. **新旧 Spikes Detector 关系明示**:两窗口同名、按文件类型静默分流(:1376-1387)且按钮无 tooltip——改为命名区分 + 入口说明;分流规则变更需与 A line 协调。
3. **非模态化(已批准)**:PSD、Curve Fit 由模态(:1233、:1367)改为非模态。B4 先改窗口模式并在标题栏明示数据来源文件,主窗口换文件后窗口显示过期提示;完整的"文件切换自动通知刷新"在 B3.2 补齐。
4. 空状态提示、statusBar 提示文案修正("Data Processing tab" 实际叫 "Process",:913)。

### B5 视觉精修与功能盘点(2026-12-12 用户立项)

1. **只读评审先行**:真实截图逐窗口评审布局合理性、视觉层级、留白、对齐、配色与装饰质感,产出「优化空间清单 + 效果示意」;同时盘点全部功能,标注"临时实现/考虑不全/低价值"候选。两份清单由用户逐项批准后才实施。
2. **视觉与布局精修**:按批准清单改进三区布局比例、控件密度、字号层级、视觉引导与装饰,目标优雅美观;以 B2 统一样式体系为基础,不引入第二套样式来源。
3. **功能优化与删减**:按批准清单重做或移除临时功能;每项删减单独列出影响(数据、配置、习惯)并保留恢复途径(git 历史);A 线领地功能只列入清单供决策,不在本期动。
4. 验收方式:视觉项以用户真实屏幕满意为准(可多轮微调),功能项照常测试 + 验收。

### 顺带清理(随各期,不单独立项)

0 引用文件(oscilloscope_loader.py、file_system_model.py、integrate_theme_switcher.py、temp_test_csv.py、debug_csv_load.py)、main.py 无效代码(:75、:99-110)、main_window.py:1376 过时注释。每项删除前再核实一次引用。

---

## 3. 与 A line 的边界协议

- 共用文件:`gui/main_window.py`、`gui/styles.py`、`gui/tabs.py` 归 B line;`gui/components/spikes_detector/`、`core/analysis/`、`api/` 归 A line。
- 任一方需要动对方文件:先出接口变更说明,对方确认后才动。
- B line 每完成一期 rebase 到 npa4 最新,冲突在 B line 侧解决。
- B 不动 `modules/__init__.py` 的导入结构(工作台间接依赖它,window.py:29、trace_panel.py:16)。

## 4. 已决事项(2026-12-11 用户批准)

1. **分期顺序**:B0 → B1 → B2 → B4 → B5 → B3(B5 于 2026-12-12 经用户批准加入:视觉与布局精修 + 功能优化删减)。
2. **仓库里已提交的笔记**(notes/*.txt):迁出到配置目录,git 停止跟踪(`git rm --cached` + .gitignore),历史保留、不改写。
3. **PSD / Curve Fit 非模态化**:做。B4 改窗口模式 + 来源标注 + 过期提示,B3.2 补自动通知。
4. **旧版 Spikes Detector**:本线不重写,等工作台吸收其功能后再定去留。

## 5. 验收与集成流程

每期:Codex 实现 + 自测 → Antigravity 独立审查 → 全量测试(≥515 passed)→ 用户真实屏幕验收 → 合入 `stable` 并打 `daily-YYYYMMDD` 标签。任何一步不过,不进 stable。
