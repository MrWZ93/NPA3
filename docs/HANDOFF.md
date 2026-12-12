# NPA 项目交接与恢复入口(HANDOFF)

更新:2026-12-13(B8 第 0 波与 B7.4 处理溯源已合入 arch-ux;B7.7 裁剪数据正确性修复中;B3/B7.3/B7.4/B7.5 待用户真屏验收)。本文件是项目持久化记录的核心入口,只在关键决策、阶段完成或状态变化时更新。

## 恢复路径(新协调会话按序读取)

1. 本文件(状态/约束/下一步);
2. `docs/project/ROADMAP.md`(两条开发线的进度与合入状态);
3. `docs/project/DECISIONS.md`(关键决策记录);
4. GitHub Issues(逐任务的实现/测试/审查/遗留记录,仓库 MrWZ93/NPA3;B3 #6、Daily #7、跨线义务 #8、B6 #9、B7 #10);
5. 设计文档:B 线 `docs/superpowers/specs/2026-12-11-arch-ux-design.md`,A 线 `docs/superpowers/specs/2026-12-10-npa4-review-workbench-design.md` 及 phase1/phase2 专项;
6. 面向使用者与维护者的文档:`README.md`、`CHANGELOG.md`、`docs/ARCHITECTURE.md`、`docs/ACCEPTANCE.md`、`docs/KNOWN_LIMITATIONS.md`、`docs/RELEASE.md`、`docs/LOGGING.md`(提案)。

本机工作区绝对路径、Orca 会话地址、启动命令**不入库**(仓库公开):见协调者会话记忆与小亮(Orca bot)维护的打开命令台账。

## 协作结构

- 角色:Claude 总协调(规划/派发/验收/提交),Codex 开发(模型 gpt-6.3-astra,TDD),Antigravity/Gemini 独立审查,小亮(Orca bot)维护进度与启动命令台账。
- 临时审查:Antigravity 额度用尽期间,各批独立审查由 Claude 子代理承担,记录分别注明审查者与模型来源。用户决定:Antigravity 只在最终整合候选提交上补审一次(覆盖原缺口、跨批交互与数据一致性,含 B7.3 最后的日志改动),不回头补审历史提交。
- 分支:`main`(远端默认)、`npa4`(A 线 Spikes)、`arch-ux`(B 线架构与UX,本地,未推送)、`stable`(日常版,本地,标签 `daily-20261212`,上一版 `daily-v1`)。
- 每期流程:规格派发 → 开发(TDD;纯搬迁先锁行为)→ 独立审查 → 修复复审 → 提交并 `--no-ff` 合入 arch-ux → 全量测试 → 整合审查 → 用户真屏验收;视觉项以用户满意为准。

## 当前状态(2026-12-13)

- **B 线 arch-ux**(本地未推送,未合入 Daily):
  - B3 数据流统一 `e177dbf`(含两轮用户发现问题的修复;APP_STAGE="B3")——**待用户真屏验收**;
  - B6 代码健康:B6.1 `5e9a30f`、Histogram 三项缺陷 `b7287d5`、B6.2 合并 `7fdbfd6`、B6.3 `c77ae51`、B6.4 `e640b3e`、B6.5 `5af332f`;剩余见 Issue #9;
  - B7 验证与发布:B7.1 已知答案与溯源测试 `5dcc7ae`、B7.2 文档 `0325f52`,后续文档对齐提交;v4.0.0 **未发布**;
  - Spikes 扫描文件 Range 修复 `681359c`(合并 `98208b6`);
  - B8.0a 依赖固定与测试脚本多路径 `b43ada1`(合并 `3d6391e`);
  - B7.5 孔径估算改用 Perry 2016 式 (3) `14a0296`(合并 `46bf3aa`);B8.L 关窗遗留修复 `c858d02`(合并 `1dfaa8c`);
  - B8 第 0 波:孔径模型可选 `fd96243`、8.0b 日志 `2d63cfb`、8.0c 死代码 `f8976d4`、8.0d 算法移入 core `0dbda2d`(合并 `e1b2719`);各批独立审查(Claude 子代理)无确定缺陷;
  - B7.4 H5 处理溯源与源文件后台核对 `d3cd3ae`(合并 `70aa407`),独立审查四轮,第四轮无确定缺陷——**待用户真屏验收**;
  - B7.3 通道单位、覆盖保存与安全写入 `953839a`(合并 `d1d3570`,`d757ed7` 修正合并时遗留在 CHANGELOG 的冲突标记)——**待用户真屏验收**;
  - 全量测试(arch-ux `70aa407`):合成数据 1198 passed / 5 skipped / 1 xfailed,另跑真实数据(T7 只读)10 passed;此前 `e1b2719` 为 1147/5/1,`1dfaa8c` 为 1134/5/1,`d757ed7` 为 1116/5/1。B7.3 第四轮独立审查(Claude 子代理)无确定缺陷,审查时为 1098/5/1;审查后的日志与文档小修在分支上为 1102/5/1(详见 ROADMAP 与 Issues #9、#10)。
- **A 线 npa4**:二期完成(`53f5758`);三期冻结,恢复前置条件见 Issues。
- **Daily stable**:仍为 `daily-20261212`(B0–B5),本轮未改动。

## 关键约束(不可自行放宽)

- T7 原始数据只读;未经用户同意不得主动挂载;合 stable 前 realdata 测试须通过。
- 提交/推送需用户授权;永不提交 `.DS_Store`;公开推送前另行确认公开范围(仓库公开,入库文档与 Issue 不写本机路径、会话地址、邮箱、真实样本数值)。
- **版本标签**　`APP_VERSION` 和 `APP_STAGE` 定义在 `core/__init__.py`。在 `main`、分离头、无 Git、无 `.git` 或其他无法识别分支的情况下，状态栏右下角只显示 `NPA v4.0.0rc1`。`stable` 追加 `· Stable B8.0`，不加警示色。其他已识别分支追加 `· Test B8.0` 并使用警示色。所有渠道均可在 Help → About 核对期号。
- UI 文案英文、提示简洁。
- 模型:Codex 派单显式 `gpt-6.3-astra`(推理强度 medium 起);不可用时告知用户,不降级;启用任何新模型前须向用户说明并获明确同意。
- 等值/逐位一致测试只证明"未回归",不证明算法正确;两者不混用。
- B 线 rebase 到 npa4 时须通知 A 线协调(详见 Issue #8,含 Histogram `fit_list` 测试迁移)。

## 下一步

1. 用户真屏验收:B3、B7.3(补单位、PSD/Curve Fit 换算、覆盖确认框)、B7.5(孔径显示与报告)与 `docs/ACCEPTANCE.md` 人工项;
2. B7.7 裁剪数据正确性(高优先级):负剪切 Delete & Shift 会改写保留区信号、Smart Fill 会用随机数改写 Time 通道、不传时间轴时各通道区间不一致;Daily 同样受影响(修 Daily 需用户授权),修复前请避免使用负剪切。第一版审查发现回归与边界问题,fix1 进行中;
3. B7.6 通道标定(每通道系数 × 单位,替代 Curve Fit 与 Process 各自的电压系数;入口 View 页):B7.4 合入后开工(Issue #10);
4. B8 第 1 波(Issue #9):Histogram 不变量口径、"G/Time" 口径、四个工具无数据时的打开行为、Add Cursor 问题,待用户确认;
5. 工程与发布:依赖升级阶段(8.U,B 线后单列)、合入 Daily、合回 main/推送/公开范围/v4.0.0、Windows/Linux 验证、Antigravity 最终补审。
