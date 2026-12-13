# NPA：给 AI 开发者的项目说明

本文件给在本仓库工作的 AI（Codex、Claude 等）读，只写项目特有的约束和入口；通用协作规则以协调者派单和各工具的全局规则为准。仓库公开：不要在任何入库文件、提交信息或 Issue 中写本机绝对路径、会话地址、账号、邮箱或真实样本数值。

## 先读

1. `docs/HANDOFF.md`：当前状态、关键约束、下一步。
2. `docs/ARCHITECTURE.md`：模块职责与数据流。
3. 派单规格（协调者给出的 spec 文件）：本次范围、允许修改的文件、验收证据。规格与本文件冲突时以规格为准，并在报告中指出。

## 环境与测试

- Orca 新建工作树时由 `orca.yaml` 运行 `scripts/orca_setup.sh`，把 `./venv` 链接到按依赖文件哈希命名的共享开发环境。不要往共享环境里手工 `pip install`；需要新依赖先向协调者说明，确认后改 `requirements*.txt`。
- 全量合成数据测试：`cd -P . && PYTHON=venv/bin/python bash scripts/run_tests.sh --synthetic -q`。测试入口在临时目录中隔离配置、记录和 Qt 显示，不会写用户配置。
- 单个文件：`PYTHON=venv/bin/python bash scripts/run_tests.sh tests/<file>.py -q`。
- 真实数据测试只在协调者给出数据位置时运行，数据盘一律只读。
- 需要看界面时用沙盒启动（Orca 命令 “Dev launch (sandboxed)”），配置和文件记录写到本工作树的 `.npa-dev/`，不碰用户的正式配置和 `records/file_channels.json`。

## 必须遵守

- TDD：先写能复现问题的失败测试，再做最小充分修改。不删除、跳过或削弱已有测试。
- 只改规格允许的文件；不顺手重构、改名或格式化。`gui/components/spikes_detector/` 属 A 线，除非规格明确授权否则不改。
- 不提交、不推送、不改其他分支，除非规格明确要求；提交时只暂存明确路径，永不提交 `.DS_Store`、`venv`、`.npa-dev/`。
- 不修改 `stable` 分支、正式使用的工作树、用户配置目录或原始数据。
- UI 文案用英文；说明文档沿用中文。
- 报告区分：已实现、已验证（附命令与结果）、未验证。用户验收由用户本人完成，不代签。
