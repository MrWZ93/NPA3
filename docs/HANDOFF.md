# NPA 项目交接与恢复入口(HANDOFF)

更新:2026-12-12 夜(B3、B6、B7 开发与文档完成,待用户真屏验收与早间决定)。本文件是项目持久化记录的核心入口,只在关键决策、阶段完成或状态变化时更新。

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
- 临时审查:Antigravity 额度用尽期间(2026-12-12 夜),B6.5 与整合审查 2 由 Claude 子代理临时承担;审查记录分别注明审查者与模型来源。是否请 Antigravity 补审由用户决定。
- 分支:`main`(远端默认)、`npa4`(A 线 Spikes)、`arch-ux`(B 线架构与UX,本地,未推送)、`stable`(日常版,本地,标签 `daily-20261212`,上一版 `daily-v1`)。
- 每期流程:规格派发 → 开发(TDD;纯搬迁先锁行为)→ 独立审查 → 修复复审 → 提交并 `--no-ff` 合入 arch-ux → 全量测试 → 整合审查 → 用户真屏验收;视觉项以用户满意为准。

## 当前状态(2026-12-12 夜)

- **B 线 arch-ux**(本地未推送,未合入 Daily):
  - B3 数据流统一 `e177dbf`(含两轮用户发现问题的修复;APP_STAGE="B3")——**待用户真屏验收**;
  - B6 代码健康:B6.1 `5e9a30f`、Histogram 三项缺陷 `b7287d5`、B6.2 合并 `7fdbfd6`、B6.3 `c77ae51`、B6.4 `e640b3e`、B6.5 `5af332f`;剩余见 Issue #9;
  - B7 验证与发布:B7.1 已知答案与溯源测试 `5dcc7ae`、B7.2 文档 `0325f52`,后续文档对齐提交;v4.0.0 **未发布**;
  - 全量测试:合成数据 995 passed / 5 skipped / 1 xfailed,含真实数据(T7 只读)1005 / 5 / 1;整合审查 1、2 均无确定缺陷(详见 ROADMAP 与 Issues #9、#10)。
- **A 线 npa4**:二期完成(`53f5758`);三期冻结,恢复前置条件见 Issues。
- **Daily stable**:仍为 `daily-20261212`(B0–B5),本轮未改动。

## 关键约束(不可自行放宽)

- /Volumes/T7 原始数据只读;未经用户同意不得主动挂载;合 stable 前 realdata 测试须通过。
- 提交/推送需用户授权;永不提交 `.DS_Store`;公开推送前另行确认公开范围(仓库公开,入库文档与 Issue 不写本机路径、会话地址、邮箱、真实样本数值)。
- 版本标签:`gui/__init__.py` 的 `APP_STAGE` 在每期收尾提交更新;状态栏右下显示 `NPA v{版本} · Stable/Test {期号}`。
- UI 文案英文、提示简洁。
- 模型:Codex 派单显式 `gpt-6.3-astra`(推理强度 medium 起);不可用时告知用户,不降级;启用任何新模型前须向用户说明并获明确同意。
- 等值/逐位一致测试只证明"未回归",不证明算法正确;两者不混用。
- B 线 rebase 到 npa4 时须通知 A 线协调(详见 Issue #8,含 Histogram `fit_list` 测试迁移)。

## 下一步(等用户决定)

1. 真屏验收:B3 与 `docs/ACCEPTANCE.md` 人工项;
2. 科学依据与数据保存:孔径公式文献、H5 单位保存、无单位对比、Curve Fit 单位选择、H5 处理溯源;
3. 工程与发布:日志规范、setup_venv 依赖固定、合入 Daily、合回 main/推送/公开范围/v4.0.0、Windows/Linux 验证、Antigravity 补审;
4. 范围:B6 剩余项去留、旧版 Spikes 去留;项目说明 `CLAUDE.md` 的项目结构与 `fit_list` 描述已过时,是否更新。
