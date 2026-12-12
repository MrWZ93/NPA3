# NPA 项目交接与恢复入口(HANDOFF)

更新:2026-12-12(B5.3 已验收,B5.4 开发中)。本文件是项目持久化记录的核心入口,只在关键决策、阶段完成或状态变化时更新。

## 恢复路径(新协调会话按序读取)

1. 本文件(状态/约束/下一步);
2. `docs/project/ROADMAP.md`(两条开发线的进度与合入状态);
3. `docs/project/DECISIONS.md`(关键决策记录);
4. GitHub Issues(逐任务的实现/测试/审查/遗留记录,仓库 MrWZ93/NPA3);
5. 设计文档:B 线 `docs/superpowers/specs/2026-12-11-arch-ux-design.md`,A 线 `docs/superpowers/specs/2026-12-10-npa4-review-workbench-design.md` 及 phase1/phase2 专项。

本机工作区绝对路径、Orca 会话地址、启动命令**不入库**(仓库公开):见协调者会话记忆与小亮(Orca bot)维护的打开命令台账。

## 协作结构

- 角色:Claude 总协调(规划/派发/验收/提交),Codex 开发(模型 gpt-6.3-astra,TDD),Antigravity/Gemini 独立审查,小亮(Orca bot)维护进度与启动命令台账。
- 分支:`main`(远端默认)、`npa4`(A 线 Spikes)、`arch-ux`(B 线架构与UX,本地)、`stable`(日常版,本地,标签 `daily-v1` = 53f5758)。
- 每期流程:规格派发 → 开发 → 独立审查 → 修复复审 → 用户真屏验收 → 协调者提交;视觉项以用户满意为准,可多轮。

## 当前状态(2026-12-12)

- **B 线 arch-ux**:B0 `0736095` → B1 `cf8ac81` → B2 `49add19` → B4 `237b2d4` → B5.1 `966d3e2` → B5.2 `7b93187` → B5.3 `cb43d5b`(863 passed/5 skipped,已验收);**B5.4(工具窗口精修,收官批)开发中,期末 APP_STAGE→"B5"**。
- **A 线 npa4**:二期完成(`53f5758`);三期冻结,恢复前置条件见 Issues。
- **Daily stable** = `daily-v1` = `53f5758`;B0–B5 均未合入,等用户指示「合入 daily」(realdata 前置条件已满足)。

## 关键约束(不可自行放宽)

- /Volumes/T7 原始数据只读;未经用户同意不得主动挂载;合 stable 前 realdata 测试须通过。
- 提交/推送需用户授权;永不提交 `.DS_Store`。
- 版本标签:`gui/__init__.py` 的 `APP_STAGE` 在每期收尾提交更新;状态栏右下显示 `NPA v{版本} · Stable/Test {期号}`。
- UI 文案英文、提示简洁(如 `Shift+drag: select`)。
- 模型:Codex 派单显式 `gpt-6.3-astra`(推理强度按复杂度 medium 起);启用任何新模型前须向用户说明优劣并获明确同意。
- B 线 rebase 到 npa4 时须通知 A 线协调(5 项,详见 Issue #8):共享控制器 log 防护、修饰键判定改原生 modifiers、滚轮步长 0.98、~16ms 事件合帧、触控板像素换算(TraceInteractionController 继承,公开接口未变)。

## 下一步

B5.4(工具窗口精修)→ `APP_STAGE="B5"` 收尾 → B3(数据流统一,最后一期)→ 按用户指示合入 daily 并打 `daily-YYYYMMDD` 标签。
