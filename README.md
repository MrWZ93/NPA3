# NPA

NPA 是用于查看、处理和分析纳米孔电信号的桌面工具。当前开发目标为 **4.1.0**（B9.0）。从主窗口打开记录，在 **View** 选择通道，在 **Process** 组合处理步骤，再用 Histogram、State Label、PSD 或 Curve Fit 分析当前结果。

状态栏右下角只有在 HEAD 与正式标签 `v4.1.0` 一致且被跟踪文件无改动时才显示 `NPA v4.1.0`。其他检出以警示色显示 `4.1.0-dev` 和短提交号，有改动时追加 `modified`，无法核实时显示 `unverified`。在 Help → About 核对标签或提交号及期号，详见[发布规则](docs/RELEASE.md)。

- 时序输入支持 TDMS（含 LDA-Studio/1）、HDF5（`.h5`）、ABF 和 CSV。TDMS、ABF 分别需要 npTDMS、pyabf。可将处理后的波形另存为 H5。
- 图像查看支持 TIFF、PNG、JPEG 和 BMP。图像模式不提供时序分析。
- LDA TDMS 使用 Spikes 工作台。其他时序格式使用 Classic Spikes。

**按文件记住名称和标定。** 在 **View → Channel Calibration…** 填写 Name、Gain 和 Unit。Name 留空使用原始通道名。重开文件或其副本时，先显示数据，等 Info 的 checking… 结束再核对标定。已处理时可点 **Apply saved record** 重算。**Forget for this file** 清除本文件设置，按名称保存的全局标定仍有效。源文件保持只读。

记录主副本在程序目录的 `records/file_channels.json`（可用 `NPA_RECORDS_DIR` 指定其他目录）。**需要自己提交 `records/file_channels.json`**，程序不会自动提交。提交前检查原始通道名、显示名和修改历史，避免在名称中填写私人信息。可通过 **File → Records Sync Folder…** 选择已有的同步目录，例如 iCloud。**Clear Records Sync Folder** 停止同步，保留两份文件。

**跨文件比较前先核对通道标定。** 在 View 页点击 **Calibration…** 或通过 **View → Channel Calibration…** 设置乘数和物理单位。程序在处理前计算物理值 = 原始值 × gain。例如 0.2 V 乘 10 nA/V 得到 2 nA。gain = 1 等同只标单位。主图、分析和导出使用相同的标定值，已打开的分析窗口需点击 **Refresh**。旧电压除数 10 在单位相同时应填乘数 0.1。详见[已知局限](docs/KNOWN_LIMITATIONS.md)。

## 安装和启动

使用 Python 3.13 和桌面图形环境。以下命令都从项目根目录运行。macOS 已验证离屏启动，Linux 未验证。建议使用全新的 Git 工作副本，版本测试需要 Git。

### macOS / Linux · Bash

推荐按 [requirements.txt](requirements.txt) 安装固定版本，包含 pytest。

```bash
python3 -m venv venv
source activate.sh
python -m pip install -r requirements.txt
python main.py
```

以后新开终端只需重新激活并启动。首次安装也可直接运行安装脚本。脚本按 requirements.txt 中的固定版本安装依赖（含 pytest、npTDMS 和 pyabf），不会改写该文件。

```bash
bash setup_venv.sh
source activate.sh
python main.py
```

### Windows · 命令提示符（未在 Windows 上验证）

安装脚本同样按 requirements.txt 安装固定版本。先确认默认 Python 是 3.13。

```bat
setup_venv.bat
activate.bat
python main.py
```

## 外部程序集成

外部程序可用 `npa-results/1` 启动 NPA 并接收处理和导出记录。先运行 `python npa_integration.py capabilities`，从返回的 JSON 查看接口版本和各模块支持的事件。探测不会启动 Qt 或访问用户配置。经典 Spikes 暂不产生事件。

```sh
python main.py --start-dir "$experiment" --title "Experiment A" --event-dir "$events"
```

三个参数均可省略，命令行优先于对应环境变量。用 `--start-dir`（`NPA_START_DIR`）指定本次浏览的绝对起始目录，不改变默认目录。`--title`（`NPA_WINDOW_TITLE`）追加到窗口标题。`--event-dir`（`NPA_EVENT_DIR`）指定事件目录，未提供时不写事件。每个进程在该目录追加一个 `npa-<session_id>.jsonl`。登记失败不影响已保存的结果。事件及启用登记后保存的 H5 来源信息可能包含绝对路径，分享前请检查。

版本 1 只增不改，可新增类型、模块和可选字段，已有字段的名称、类型和含义保持不变。读取方应忽略未知字段和类型。定稿见 Lab Notebook 仓库的 `contracts/NPA_RESULT_EVENTS.md`。

## 配置和测试

默认配置目录为用户主目录下的 `.npa`，包括配置、笔记和异常日志。启动前可用 `NPA_CONFIG_DIR` 指定其他目录。Spikes 分析库单独使用 `NPA_LIBRARY_DIR`，默认在用户主目录的 `.npa/analysis`。

在固定版本环境中先切到项目的物理路径，避免符号链接影响工作树检测测试。后两条命令任选其一，可显式指定解释器并排除外置数据测试，也可在已激活的环境里只跑一个文件。

```bash
cd -P .
PYTHON=venv/bin/python scripts/run_tests.sh --synthetic -q
scripts/run_tests.sh tests/test_b7_known_answer.py -q
```

[测试入口](scripts/run_tests.sh) 默认使用 python3，在临时工作目录中隔离配置并使用 Qt 离屏模式。不指定文件且省略 `--synthetic` 时也会收集真实数据测试，找不到指定数据时自动跳过。可一次指定多个测试文件，相对路径按仓库根目录解析。参数顺序为：`--synthetic`（可选，必须放第一个）、测试路径、pytest 选项。

## Orca 工作树（开发用）

仓库根目录的 [orca.yaml](orca.yaml) 供 Orca 新建工作树时使用：运行 [scripts/orca_setup.sh](scripts/orca_setup.sh)，把 `./venv` 链接到用户缓存目录中按 Python 版本和依赖文件哈希命名的共享开发环境（含 MCP 适配器依赖），首次需要联网安装，之后各工作树复用；依赖文件改变时自动另建新环境。也可在任意工作副本中手动运行 `bash scripts/orca_setup.sh`，已有真实 `venv` 目录时不会改动。

Orca 的命令面板提供两项：`Synthetic tests`（同上文合成数据测试）和 `Dev launch (sandboxed)`（配置、文件记录和分析库写到本工作树的 `.npa-dev/`，不影响正式使用的配置）。AI 开发者的项目约束见 [AGENTS.md](AGENTS.md)。

## 可选 MCP 适配器

仅在需要外部客户端连接 Spikes 工作台时安装 [requirements-mcp.txt](requirements-mcp.txt)。未安装 mcp 时，有 5 项适配器测试会跳过。

```bash
python -m pip install -r requirements-mcp.txt
```

打开工作台的 **AI link**，按面板提示配置客户端。客户端使用同一虚拟环境，以项目根目录为工作目录，通过标准输入输出启动 `python -m api.mcp_adapter`。仅在需要连接时开启，并核对允许客户端访问的记录。

## 项目文档

[更新日志](CHANGELOG.md) · [行为验收](docs/ACCEPTANCE.md) · [架构](docs/ARCHITECTURE.md) · [已知局限](docs/KNOWN_LIMITATIONS.md) · [发布草案](docs/RELEASE.md) · [日志提案](docs/LOGGING.md) · [交接入口](docs/HANDOFF.md)
