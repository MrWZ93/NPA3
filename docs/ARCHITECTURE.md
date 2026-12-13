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

## H5 处理溯源

主窗口在 `BackgroundJob` 中按默认方式解析，`_apply_timeseries` 发布波形后再向 Qt 线程池提交[源文件核对](../core/source_verification.py)。核对不占用主窗口的 `_job`。任务保留这次加载的原始数组引用、通道上限和采样率。计算第一次 SHA-256 后，用独立处理器重读并分块逐字节核对原始波形、时间轴和 LDA 位移，再计算第二次 SHA-256。核对内容和两次摘要都一致才接受指纹。Spikes 等只读调用方沿用默认读取方式。磁盘重放仍用 `compute_fingerprint=True` 进行同步核对。

主窗口在提交核对前统计已载入数组的字节数，含 LDA 的独立时间轴和位移。超过物理内存的 20% 时跳过核对，以免重新解析时复制大数组。物理内存由 POSIX `sysconf` 或 Windows `GlobalMemoryStatusEx` 提供，查询失败时按 8 GiB 计算。

窗口自己的 `QTimer` 只接收当前任务的结果，确认处理器和源数据对象仍一致后才写回。新文件成功替换显示或关窗时才停止接收，打开失败会保留原任务。两次散列都在 4 MiB 块之间检查取消标志，重新解析仍须等待读取器返回。工作线程不回调窗口。保存时若核对未完成，可在等待框中选择 **Save without waiting**，只为本次保存写入空指纹和等待取消原因。

同名覆盖后，未重新加载前连续保存均引用原输入及其上级记录。H5 读取器校验历史，成功加载后处理器的 `source_record` 持有上一级记录。重放不会替换它。版本常量在不依赖 Qt 的 `core` 定义，由 `gui` 重新导出。

[溯源模块](../core/provenance.py) 采用 v1 操作键，独立调用的谐波拟合及陷波用枚举值。保留处理器接受的参数名，不按内容删改通道名。各级 `source_file` 只保留文件名。非有限浮点以字符串存储，仅对数值参数解码。独立调用 `save_processed_data` 时应传入实际执行的 `steps`，省略表示未知。不可序列化的参数会留下异常类型标记，仍保存其余信息及数据。

[磁盘重放](../core/processing_chain.py) 通过 `replay_saved_h5(source_path, result_path)` 从输出信号数扣除保留原电流时新增的电导通道数，恢复载入的前 N 个信号，核对指纹和通道顺序。新增改变通道数的操作时需同步更新此规则。`replay_saved_steps(source, steps, sampling_rate, saved_h5=h5)` 接受原始数组和已打开的结果文件。两个入口都复用 `run_chain` 和 [H5 分块核验](../core/h5_save.py)，核对每个数据集的名称、形状和类型，包括独立的 LDA 位移及其时钟。源文件核对、保存读回和重放共用[分块字节比较](../core/array_verification.py)，零的符号位和 NaN 位型也必须相同。普通和 LDA 文件保存时还会核对全部根属性和单位属性。

## 对外结果事件

[能力探测入口](../npa_integration.py) 和 [事件写入模块](../core/result_events.py) 共用模块声明表，不依赖 Qt。[main.py](../main.py) 解析本次启动参数，建立进程级会话，用 Qt 信号将首次写入失败转到界面线程作非模态提示，正常退出时结束会话。未指定事件目录时禁用登记。

主窗口成功载入、应用处理或撤销后更新最近的数据事件 ID。处理器在加载时保留原输入的真实路径、大小和 H5 来源属性，使用后台核对取得的 SHA-256。分析快照随数据保留来源与事件 ID，固定曲线和保留谱沿用各自快照。快照没有指纹时，事件模块只在快照、后台核对记录和导出时的磁盘文件三者的真实路径、字节数和纳秒修改时间均一致时回填 SHA-256。工作台直接取分析库中的录制身份，多来源记录包的单一来源字段留空。

主窗口保存 H5 前分配 ID，把 `npa_event_id` 和 JSON 格式的 `npa_origin` 加入根属性和读回校验。校验通过且原子替换成功后才登记。重开时前者成为 `input_save_id`，后者跨代继承。独立调用底层保存接口时沿用原有属性集合。其他导出先记录目标是否存在，成功关闭文件并同步到磁盘后登记。写入模块持锁分配序号，每行一次追加并同步，失败留空号，下次继续尝试。若只写入了部分字节，下一条事件写入前会补一个换行，因此残片可能留在文件中段。接口由[契约测试](../tests/test_result_events_contract.py)覆盖。

## 模块边界

| 位置 | 负责什么 |
|---|---|
| [core/data_processor.py](../core/data_processor.py) | FileDataProcessor：持有当前数据，调度加载（失败回滚）、处理和 H5 保存。为兼容旧导入，仍从本模块导出各处理器类和可选依赖；测试要替换读取器使用的可选依赖时，应 patch `core.loaders.*`，见文件开头注释 |
| [core/processing/](../core/processing/base.py) | 处理算法：裁切（trim）、滤波与谐波拟合、陷波、组合滤波（filters）、基线校正（baseline）、电导换算（conductance），共同基类在 base |
| [core/loaders/](../core/loaders/common.py)、[示波器 CSV](../core/load_oscilloscope_csv.py)、[LDA](../core/lda_recording.py)、[图像](../core/image_loader.py) | 各格式读取：csv、tdms、h5、abf，共享的时间通道判断和通道数量限制在 common。示波器 CSV 解析和 LDA 读写仍在各自模块。LDA 区分电信号和独立计时的位移观测。普通 H5 与 LDA 的元数据不同，见[已知局限](KNOWN_LIMITATIONS.md) |
| [绘图交互](../core/plot_interaction_controller.py)、[降采样](../core/plot_decimation.py)、[导出](../gui/export_tools.py) | 共享导航、显示抽稀、文件选择及复制导出。分析使用数据数组，不从屏幕像素反推数值 |
| [Histogram](../gui/components/histogram/histogram_dialog.py)、[拟合](../gui/components/histogram/fitting_manager.py)、[游标](../gui/components/histogram/cursor_manager.py)、[HMM](../core/analysis/hmm.py) | 分布、选区高斯拟合、读数和状态解码。State Label 的刷新与父窗口同步 |
| [PSD 界面](../gui/components/psd_analyzer/psd_analyzer_dialog.py)、[计算线程](../gui/components/psd_analyzer/psd_worker.py)、[谱计算](../core/analysis/psd.py) | 计算单边 Welch 功率谱及频带 RMS。保留谱的单位换算和归一化发生在绘图阶段，导出当前原单位谱 |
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
