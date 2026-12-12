# NPA 路线图与进度(两条开发线)

更新:2026-12-12 夜。状态口径:已验收 = 用户真屏验收通过;已提交 = 在 arch-ux/npa4 上有提交;合入 = 进入 stable 日常版(目前全部未合入)。

## B 线:架构与 UX(分支 arch-ux,设计文档 docs/superpowers/specs/2026-12-11-arch-ux-design.md)

**B 线总目标(用户 2026-12-12 明确)**:把整个项目整理并规范起来,做一次大版本更新——专业化、规范化、修复 bug;严谨、高效、好用、美观,易于后期维护,做好版本管理,**并且经得起推敲**(结果算得对、来历可追溯、决策有据、局限明示)。

分期顺序(用户批准):B0 → B1 → B2 → B4 → B5 → B3 → B6 → B7。B3 起均未合入 Daily,待用户真屏验收。

| 期 | 内容 | 提交 | 测试 | 状态 |
|---|---|---|---|---|
| B0 | 状态与配置治理(NPA_CONFIG_DIR、配置迁移) | 0736095 | 558/5 | 已验收已提交 |
| B1 | 响应性与反馈(后台加载/处理线程化、忙碌守卫、弹窗精简、键盘/最近目录/拖放、版本标签 APP_STAGE) | cf8ac81 | 611/5 | 已验收已提交 |
| B2 | 交互与样式统一(Shift+左键选择手势、log 轴修复、样式归并、导出收敛 export_tools、真屏修复、手势提示) | 49add19 | 750/5 | 已验收已提交 |
| B4 | 导航与引导(菜单栏、Help 重写、动态 Spikes 入口、非模态 PSD/CurveFit+stale 标记、空状态、死文件清理) | 237b2d4 | 800/5 | 已验收已提交 |
| B5 | 视觉精修与功能盘点(四批,见下) | dc548e0 | 888/5 | 已完成 |
| B3 | 数据流统一(DataContext 快照、单一写入点 replace_data、数据变化提示条与 Refresh、通道选择、ProcessingOp 枚举);修复:Refresh 保留 PSD/Curve Fit 对比曲线、对比曲线同量纲自动换算异量纲隐藏;APP_STAGE="B3" | e177dbf | 934/5 | 已提交,待真屏验收 |
| B6 | 代码健康(不改行为的结构整理):B6.1 Histogram 异常与 hasattr 清理;Histogram 三项缺陷修复(选区到文件末尾、删游标后编号重复、删空面板残留);B6.2 data_processor 拆为 core/processing 与 core/loaders;B6.3 Histogram 删兼容转发层、合并 ax2/ax3 游标绘制;B6.4 主窗口与处理面板长函数拆分;B6.5 Histogram 信号连接层并入 Dialog。旧版 Spikes 不做 | 5e9a30f、b7287d5、7fdbfd6、c77ae51、e640b3e、5af332f | 995/5/1 | 已提交;Histogram 角色合并第 2、3 步未做,待用户定去留(Issue #9) |
| B7 | 验证与发布:B7.1 已知答案与溯源测试(滤波、PSD、高斯/电导拟合、孔径公式与注释一致、HMM 边界 xfail)、加载失败不再伪造通道、测试脚本 scripts/run_tests.sh;B7.2 README、CHANGELOG 4.0.0(未发布)、ARCHITECTURE、ACCEPTANCE、KNOWN_LIMITATIONS、RELEASE、LOGGING(提案) | 5dcc7ae、0325f52 及后续文档提交 | 995/5/1;真实数据 1005/5/1 | 已提交;科学依据、H5 单位与溯源、发布事项待用户决定(Issue #10) |

### B5 分批(清单 V1-V12/F1-F16 已获用户 2026-12-12 全部批准,逐项内容见 Issues)

| 批 | 内容 | 提交 | 测试 | 状态 |
|---|---|---|---|---|
| B5.1 | 清理与确定缺陷(调试输出/死代码/遗留文件、文案修正、助记符 bug、产品名 NPA、英文化、双连接与 Refresh 修复、文件夹拖入) | 966d3e2 | 809/5 | 已验收已提交 |
| B5.2 | 全局样式规范 styles.py、工具栏 11→6 且三横栏并两条、空状态体系、状态栏摘要、删子图高度对话框、通道可见性单源仅 Apply 写盘 | 7b93187 | 816/5 | 已验收已提交 |
| B5.3 | F16 Process 非破坏式处理链:操作按钮化(去下拉)、步骤链逐步撤销(⌘Z,源数据重算)、预设=整条链、批处理仅右键附赠;验收轮修复:下拉弹出过矮、视图保持+单帧重绘+滚轮平滑 | cb43d5b | 863/5 | 已验收已提交 |
| B5.4 | 工具窗口精修(Histogram 布局/标签避让/生命周期/持久化、主视图直方图直接拟合、PSD 右缘修复、CurveFit 两栏、F4 加载入口收敛、F6 导出统一、F11/F12/V9)+APP_STAGE="B5" | dc548e0 | 888/5 | 已验收已提交 |

## A 线:Spikes Detector / NPA4(分支 npa4,设计文档 docs/superpowers/specs/2026-12-10-npa4-review-workbench-design.md)

- 一期、二期完成,HEAD 53f5758(2026-12-11);三期**冻结**。
- 三期恢复前置:设计第 10 节用户未定;用户 12-10 晚自改过观察窗口代码,须先与三期草稿 3.1 节核对;分析库需用 v4(v3 已被"保存版本"占用);三期草稿未提交,留在 A 线工作区。
- B 线 rebase 到 npa4 时的接口通知义务见 HANDOFF 约束节。

## Daily 稳定版(分支 stable)

- 现状 = 标签 daily-20261212 = arch-ux dc548e0(B0–B5 全量);上一版 daily-v1 = 53f5758。B3、B6、B7 尚未合入。
- 合入条件:用户明确指示;realdata 测试(tests/test_realdata_0072.py,T7 在线)通过——2026-12-12 已满足(800/5);合入后打 daily-YYYYMMDD 标签,并经小亮更新启动命令台账;首次启动做一次性配置迁移(~/.npa3 合并 + notes 复制,不删旧)。
- 回退方式:checkout 旧标签。

## 搁置/延后事项

- 旧版 Spikes(Legacy)去留:等 Workbench 吸收后定;其硬编码颜色、event_detector 导出目录、Setup 页空白均挂起。
- Histogram 切 Tab 1 双入口重绘冗余(B5.1 审查记录)→ B5.4 考虑。
- Processed Files 重命名提示仍依赖 activeWindow(B5.1 记录)→ B5.4。
- 预存 tight_layout UserWarning 清理:候选,未立项。
- CSV 边界情况(用户决定暂不深入,见 DECISIONS):后续需要时再开发。
- B6/B7 遗留小问题(初始化更早阶段失败后关窗报错、scripts/run_tests.sh 第二个相对路径报错且 0 项运行、关窗后延时面板同步的 RuntimeError 日志)见 Issue #9。
- 批处理(文件多选套预设):等测试流程标准化后再议。
