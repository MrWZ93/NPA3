# NPA 架构与数据流

[main.py](../main.py) 建立 Qt 应用、样式和异常保护，启动 [FileExplorerApp](../gui/main_window.py)。主窗口负责协调文件、视图、处理步骤和分析窗口。需要排查“当前看到的是哪份数据”时，先区分下面三种状态。

| 状态 | 所在位置 | 何时变化 |
|---|---|---|
| 本次处理的源数据 | 主窗口 `_source_data` | 成功加载文件后重置。重放从它开始，避免对上轮结果重复处理 |
| 当前波形 | [FileDataProcessor](../core/data_processor.py) 的 `current_data` | 加载或重放成功后替换。[DataVisualizer](../core/data_visualizer.py) 读取同一份数据 |
| 分析快照 | [DataContext](../core/data_context.py) | 打开工具或主动刷新时建立。复制通道映射，共享数组，因此处理代码不能原地改写源数组 |

## 从打开文件到 Refresh

1. **加载。** 主窗口 `_start_file_load` 为本次请求新建处理器。[BackgroundJob](../gui/background_job.py) 在工作线程读取，`_finish_job` 在界面线程接收结果。失败显示状态和警告，保留旧记录。成功才调用 `_apply_timeseries` 或 `_apply_image`。
2. **选择通道。** [gui/tabs.py](../gui/tabs.py) 提供 View 和 Process 控件。View 的 Apply 更新可见集合及按格式记忆的偏好。隐藏已载入的通道与从未读取该通道不同。默认读取数限制由加载器执行。
3. **重放。** 操作按钮生成步骤，[ProcessingOp](../core/processing_ops.py) 统一内部标识并兼容 v1 预设键。[run_chain](../core/processing_chain.py) 按序调用 `process_data`，需要时重取裁切后的时间轴。失败包含步骤号。预览取消或中途失败不提交部分结果。成功时 `_apply_processed_result` 经 `replace_data` 发布最终数组，并同步新增或移除的派生通道。
4. **建立快照。** `analysis_context()` 收集当前波形、主窗口采样率、来源、通道可见性与派生标记。单位从通道名提取。Histogram、PSD 和 Curve Fit 通过 `set_data(context)` 接收，默认优先使用 View 可见通道。State Label 跟随 Histogram 的通道。
5. **通知与刷新。** 主窗口用 `_analysis_windows` 管理非模态实例。[AnalysisSourceTitle](../gui/analysis_window.py) 提供来源标题和变化横幅。切换文件、成功重放或采样率变化时，旧分析继续显示。Dismiss 只收起横幅。Refresh 请求当前上下文，替换当前分析并保留窗口内的对比项。切到图像后没有可刷新的时序数据。

## 模块边界

| 位置 | 负责什么 |
|---|---|
| [core/data_processor.py](../core/data_processor.py) | FileDataProcessor：持有当前数据，调度加载（失败回滚）、处理和 H5 保存。为兼容旧导入，仍从本模块导出各处理器类和可选依赖；测试要替换读取器使用的可选依赖时，应 patch `core.loaders.*`，见文件开头注释 |
| [core/processing/](../core/processing/base.py) | 处理算法：裁切（trim）、滤波与谐波拟合、陷波、组合滤波（filters）、基线校正（baseline）、电导换算（conductance），共同基类在 base |
| [core/loaders/](../core/loaders/common.py)、[示波器 CSV](../core/load_oscilloscope_csv.py)、[LDA](../core/lda_recording.py)、[图像](../core/image_loader.py) | 各格式读取：csv、tdms、h5、abf，共享的时间通道判断和通道数量限制在 common。示波器 CSV 解析和 LDA 读写仍在各自模块。LDA 区分电信号和独立计时的位移观测。普通 H5 与 LDA 的元数据不同，见[已知局限](KNOWN_LIMITATIONS.md) |
| [绘图交互](../core/plot_interaction_controller.py)、[降采样](../core/plot_decimation.py)、[导出](../gui/export_tools.py) | 共享导航、显示抽稀、文件选择及复制导出。分析使用数据数组，不从屏幕像素反推数值 |
| [Histogram](../gui/components/histogram/histogram_dialog.py)、[拟合](../gui/components/histogram/fitting_manager.py)、[游标](../gui/components/histogram/cursor_manager.py)、[HMM](../gui/components/histogram/state_label/hmm_engine.py) | 分布、选区高斯拟合、读数和状态解码。State Label 的刷新与父窗口同步 |
| [PSD 界面](../gui/components/psd_analyzer/psd_analyzer_dialog.py)、[计算线程](../gui/components/psd_analyzer/psd_worker.py)、[谱计算](../gui/components/psd_analyzer/psd_core.py) | 计算单边 Welch 功率谱及频带 RMS。保留谱的单位换算和归一化发生在绘图阶段，导出当前原单位谱 |
| [Curve Fit](../gui/components/fitter_dialog/simple_fitter.py) | 按输入单位和电压增益转换到 V、nA，再拟合斜率和截距。电导以 nS 表示。固定曲线按显示轴换算，CSV 按各自输入单位导出 |
| [Spikes 工作台](../gui/components/spikes_detector/window.py)、[Classic](../gui/components/spikes_detector/spikes_detector_dialog.py)、[分析库](../core/analysis/store.py) | LDA TDMS 工作台按来源文件读取，保存运行、修正和审核记录。Classic 接收适配后的可见数据与采样率。两者与普通分析快照的刷新路径不同 |
| [本机接口](../api/http_bridge.py)、[服务](../api/service.py)、[MCP](../api/mcp_adapter.py) | AI link 开启时提供本机接口，服务层处理查询与运行包。外部客户端通过可选的标准输入输出适配器连接 |
| [配置](../utils/config_manager.py)、[笔记](../utils/notes_manager.py)、[异常保护](../gui/error_guard.py) | 配置读取与迁移、笔记存取、未捕获异常提示。配置目录和分析库可分别指定，见[安装说明](../README.md) |

## 修改前核对的约束

下表按[决策记录](project/DECISIONS.md)中的日期和条目定位。代码层的枚举、类名和存储位置以本分支为准。

| 决策条目 | 修改时应保持 |
|---|---|
| [12-12 · F16 Process 非破坏式处理链设计定稿](project/DECISIONS.md) | 撤销重放内存步骤，预设保存整链，撤销不回写已保存文件 |
| [12-12 · 通道可见性单一来源](project/DECISIONS.md) | 只有 Apply 写入通道选择，旧配置仅作迁移回退 |
| [12-12 · B3 采样率裁定](project/DECISIONS.md) | PSD 与 State Label 只读主窗口采样率，State Label 不另设通道选择器 |
| [12-11 · B4 非模态设计](project/DECISIONS.md) | 重复打开唤起已有窗口，主窗口变化不自动覆盖分析 |
| [12-12 · 跨文件对比](project/DECISIONS.md) | Refresh 保留比较项，关窗清空，名称反映保留时的来源 |
| [12-12 · 对比曲线单位规则](project/DECISIONS.md) | PSD 先换算功率再转 dB。不兼容时仅允许归一化比较形状。Curve Fit 虚线跟随当前坐标轴 |
| [12-11 · B2 手势方案](project/DECISIONS.md) | 以原生修饰键判定 Shift，选区优先于拖游标 |
| [12-12 · 产品 UI 命名统一为 NPA](project/DECISIONS.md)、[12-11 · 版本标签规则](project/DECISIONS.md) | 英文界面和 NPA 名称，版本与阶段取自 [gui 常量](../gui/__init__.py) |
