# NPA 项目交接与恢复入口(HANDOFF)

更新:2026-12-13(4.0.0rc1 最终候选含 B7.8 文件记录与 Antigravity 终审修复,已合入 arch-ux `12cd40c`,复审无确定缺陷;待用户实际使用验收后并入 main。同日加入 Orca 项目配置,见下文"开发环境")。本文件是项目持久化记录的核心入口,只在关键决策、阶段完成或状态变化时更新。

## 恢复路径(新协调会话按序读取)

1. 本文件(状态/约束/下一步);
2. `docs/project/ROADMAP.md`(两条开发线的进度与合入状态);
3. `docs/project/DECISIONS.md`(关键决策记录);
4. GitHub Issues(逐任务的实现/测试/审查/遗留记录,仓库 MrWZ93/NPA3;B3 #6、Daily #7、跨线义务 #8、B6 #9、B7 #10);
5. 设计文档:B 线 `docs/superpowers/specs/2026-12-11-arch-ux-design.md`,A 线 `docs/superpowers/specs/2026-12-10-npa4-review-workbench-design.md` 及 phase1/phase2 专项;
6. 面向使用者与维护者的文档:`README.md`、`CHANGELOG.md`、`docs/ARCHITECTURE.md`、`docs/ACCEPTANCE.md`、`docs/KNOWN_LIMITATIONS.md`、`docs/RELEASE.md`、`docs/LOGGING.md`(提案)。

本机工作区绝对路径、Orca 会话地址、启动命令**不入库**(仓库公开):见协调者会话记忆与小亮(Orca bot)维护的打开命令台账。

## 开发环境(Orca)

- 三类环境分开:**开发**=各任务独立工作树,`orca.yaml` 的 setup 把 `./venv` 链接到共享开发环境(见 README"Orca 工作树"),界面用 `Dev launch (sandboxed)` 启动,配置与记录写入工作树内 `.npa-dev/`;**测试**=`scripts/run_tests.sh`,每次在临时目录隔离配置与记录;**正式使用**=用户的使用工作树与 `stable` 日常版,使用自己的环境和正式配置,开发与测试不改动。
- AI 开发者约束见根目录 `AGENTS.md`;派单规格优先。
- 仓库定义的 setup 脚本需用户在 Orca 中批准一次(按内容哈希;脚本改动后需重新批准),未批准时 CLI 创建工作树可加 `--setup run`。
- 原始数据盘不进入任何自动流程;真实数据测试只在协调者指定时手动运行,只读。
- 工作区树状结构(用户决定):B 线集成工作区(分支 `arch-ux`)是常驻开发父节点,不置顶,备注写当前阶段;主管工作区置顶。每个开发、审查或验证任务建子工作区挂在父节点下(`orca worktree create --parent-worktree <父节点> --base-branch arch-ux ...`,再用 `worker-start --worktree <子工作区>` 派 worker;不要用 `new-child`,它会挂到主管工作区下),名称写阶段和任务(如 `B8.1-导出`),需要时用备注写一句当前状态。任务合并或放弃后删除子工作区,父节点保留(分支保留)。日常版工作区与 A 线主检出保持独立,不挂在 B 线下:前者是正式使用环境,后者归 A 线协调管理。

## 协作结构

- 角色与模型(用户决定,2026-12-13 起的新任务适用,三个项目统一):主管 Claude(Opus 5.5 或 Fable 5.2,规划/派发/验收/提交);开发写代码 Codex(`--agent codex --model gpt-6.3-astra`,TDD);检查与审查 Antigravity(`--agent antigravity --model gemini-4-hydrogen`);小亮(Orca bot)维护进度与启动命令台账。报告中注明每次审查的执行者与模型。
- 历史:Antigravity 额度用尽期间,B 线各批独立审查曾由 Claude 子代理承担;4.0.0rc1 候选由 Antigravity 终审一次,未回头补审历史提交。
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
  - B7.4 H5 处理溯源与源文件后台核对 `d3cd3ae`(合并 `70aa407`),独立审查四轮,第四轮无确定缺陷;B7.4.1 核对改为逐字节比较 `3841cb7`(合并 `330e835`)——**待用户真屏验收**;
  - B7.7 裁剪数据正确性 `794dd94`(合并 `05073f7`):负剪切不再改写保留区信号、Smart Fill 不再改写时间轴、各通道共用同一闭区间、异常输入明确拒绝;独立审查四轮;
  - B7.6 通道标定 `b7d8f39`(合并 `482cad2`):每通道 物理值 = 原始值 × 系数,处理链前统一换算,去掉各处局部电压系数;与 Daily 共用的旧配置键保留不删;独立审查三轮——**待用户真屏验收**;
  - B7.3 通道单位、覆盖保存与安全写入 `953839a`(合并 `d1d3570`,`d757ed7` 修正合并时遗留在 CHANGELOG 的冲突标记)——**待用户真屏验收**;
  - 全量测试(arch-ux `482cad2`):合成数据 1433 passed / 5 skipped / 1 xfailed,另跑真实数据(T7 只读)10 passed;此前 `70aa407` 为 1198/5/1,`e1b2719` 为 1147/5/1,`1dfaa8c` 为 1134/5/1,`d757ed7` 为 1116/5/1。B7.3 第四轮独立审查(Claude 子代理)无确定缺陷,审查时为 1098/5/1;审查后的日志与文档小修在分支上为 1102/5/1(详见 ROADMAP 与 Issues #9、#10)。
- **A 线 npa4**:二期完成(`53f5758`);三期冻结,恢复前置条件见 Issues。
- **Daily stable**:仍为 `daily-20261212`(B0–B5),本轮未改动。用户决定:Daily 不再回移修复(含负剪切缺陷),B 线完成后直接并入 main 作为正式版。

## 关键约束(不可自行放宽)

- T7 原始数据只读;未经用户同意不得主动挂载;合 stable 前 realdata 测试须通过。
- 提交/推送需用户授权;永不提交 `.DS_Store`;公开推送前另行确认公开范围(仓库公开,入库文档与 Issue 不写本机路径、会话地址、邮箱、真实样本数值)。
- **版本标签**　`APP_VERSION` 和 `APP_STAGE` 定义在 `core/__init__.py`。在 `main`、分离头、无 Git、无 `.git` 或其他无法识别分支的情况下，状态栏右下角只显示 `NPA v4.0.0rc1`。`stable` 追加 `· Stable B8.0`，不加警示色。其他已识别分支追加 `· Test B8.0` 并使用警示色。所有渠道均可在 Help → About 核对期号。
- UI 文案英文、提示简洁。
- 模型:按上文"角色与模型"分工,派单显式写 `--model`(Codex 推理强度 medium 起);指定模型不可用时告知用户,不降级、不换用其他模型;启用任何新模型前须向用户说明并获明确同意。
- 等值/逐位一致测试只证明"未回归",不证明算法正确;两者不混用。
- B 线 rebase 到 npa4 时须通知 A 线协调(详见 Issue #8,含 Histogram `fit_list` 测试迁移)。

## 下一步

1. 发版收尾批已完成(release-prep `757ae23`,合并入 arch-ux):剩余 print 改日志(Spikes 目录仅改新版工作台两处,其余归 A 线)、候选 4.0.0rc1 与渠道标识、NPA H5 重开载入全部已保存通道、整合端到端测试、隐私清理;
2. Claude 最终整合审查与复审无确定缺陷;Antigravity 按用户决定只补审本次 4.0.0rc1 候选一次;
3. 用户真屏验收:B3、B7.3、B7.4、B7.5/孔径模型下拉、B7.6、B7.7 与 `docs/ACCEPTANCE.md` 人工项;
4. 并入 main(arch-ux 已包含 origin/main 与 origin/npa4,为快进)、推送与公开范围、改为正式 4.0.0 并打标签:均需用户明确确认;推送前扫描提交历史的隐私信息;
5. 发版后继续 B8 第 1 波(先请用户定 4 项口径:Histogram 不变量、G/Time、四个工具无数据时的打开行为、Add Cursor 落在 Y=0.5)与第 2 波,质量优先、做完即用;依赖升级 8.U 单列;Windows/Linux 验证。
