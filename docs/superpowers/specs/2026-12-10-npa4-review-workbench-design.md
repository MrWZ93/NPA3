# NPA4 信号识别与审核工作台设计文档（AI-assisted Review Workbench）

**日期：** 2026-12-10  
**分支：** `npa4`（从 `main` = `ac7353c` 建出；本文件初稿提交为 `7ede2eb`）  
**状态：** 第 0 步已通过（2026-12-10，用户确认按第 12 节的建议执行）。第 4、5、6 节是第 1 期的实现依据；第 2 节的规则没有改动。第 1 期的范围和界面方案见 `2026-12-10-npa4-phase1-design.md`（已通过）；其中把工作台定为重做后的 Spikes Detector，本文第 3、6.2、9.4、11 节已相应修订。  

---

## 1. 目标与范围

在 NPA3 现有功能之上增加一个"AI 提议、人审核"的信号识别工作台，作为 NPA4 的核心新功能：

1. AI（任意一家）在 NPA3 之外编写并运行识别算法，结果作为**图层**推送进 NPA3。
2. 用户在 NPA3 里自由浏览、逐事件检查、修改识别结果。
3. 用户的修正和审核范围被完整记录，作为下一版算法的比对依据。
4. 多个文件、多轮迭代之后，逐步沉淀成可重复运行的算法库。

系统定位：AI 帮助设计识别算法；NPA 提供透明、可审核的识别结果和有出处的统计；科学分析、物理解释和结论由用户完成。

### 非目标（现阶段不做）

- 独立的统计引擎、分析会话对象、独立测试集、声明式规则、多人标注的对比界面。
- NPA 内部执行 AI 编写的代码（第 4 期再做；第 1 期只接收外部运行的结果）。
- 图层依赖的自动重算（只标记过期）。
- 手工编辑数组型图层（手画基线、拟合曲线）。

---

## 2. 已定的设计规则

以下规则经三轮讨论（Claude 与 GPT 交叉评审，用户裁决）确定，修改需要用户同意。

1. **状态全部存在 NPA 里。** 连接本身不带状态；每次调用带完整标识（数据集、图层、采样点区间）。换 AI 或断线重连都能接着做。
2. **AI 提议，人确认。** AI 不能确认或冻结运行与算法，不能删除任何东西，不能以用户名义写修正或审核区间。每条记录带操作者。权限在服务层强制执行，不靠提示词约束。
3. **第 1 期自由代码在外部执行。** AI 用自己熟悉的方式写 Python、读原始数据、运行，然后把标准化结果和运行出处推送进 NPA。
4. **坐标一律用原始文件的采样点，左闭右开 `[start_sample, end_sample)`。** 裁剪文件只支持纯偏移映射；经过重采样、拼接、"删除平移"式负剪切的文件当作独立数据集。识别始终在原始采样点上做，降采样只用于显示。
5. **运行和图层分开。** 一次运行可以产出多个图层（基线、事件、分段拟合、台阶标注、排除区间……）。图层记录父图层；上游变了只标记过期，不自动重算。
6. **修正存"断言"，不存"操作"。** 每条修正陈述事实："在 `[a, b)` 内，正确的事件是这几个"（列表可以为空）。修正独立于算法结果保存，永不被运行覆盖。新运行不"套用"旧修正，而是与它比对：一致则通过，不一致即回归失败；只有新事件跨过断言区间边界时才需要用户裁决。
7. **审核区间记录三件事：** 区间怎么选的（挑可疑处 / 按规则抽 / 全部）、查了什么（只看已识别事件 / 连空白处一起看）、针对哪次运行。前者决定统计有无偏差，后者决定能否计算漏检率。事件级"已确认"不单独存，由"落在完整审核过的区间内、针对同一次运行、且未被修正"推出，不跨运行继承。
8. **"人工确认过"和"可以复现"是两个独立标记。** 没有代码的历史结果可以导入、审核、确认，但标记为不可复现。
9. **用户的修改立即生效。** 界面和统计显示"算法结果 + 用户修正"；原始算法结果随时可调出；任何修改可撤销（撤销是追加一条记录，不是删除）。

---

## 3. 总体架构

```text
AI 客户端 (Claude / GPT / …)          外部 Python 脚本           用户脚本 / Jupyter
        │                              (AI 写的算法，直接只读          │
        ▼                               访问原始 TDMS)               │
MCP 适配层（独立进程，只做协议转换）          │                        │
        │                                  │                        │
        └──────────────┬───────────────────┴────────────────────────┘
                       ▼
┌──────────────── NPA 进程 ────────────────────────────────────────┐
│  本机接口（只监听 127.0.0.1，带令牌）                               │
│        │                                                         │
│        ▼                                                         │
│  服务层（权限检查、记录操作者）◄──── 界面（图层、检查器、修正）        │
│        │                                                         │
└────────┼─────────────────────────────────────────────────────────┘
         ▼
  分析库 SQLite（数据集、运行、图层、事件、修正、审核区间、代码快照）
  数组文件（基线、拟合曲线等数组型图层；库里只存引用）
  原始 TDMS / H5（只读，不复制）
```

要点：

- **MCP 适配层不在 NPA 进程内。** 本地 MCP 服务由 AI 客户端启动，因此适配层只能通过本机接口访问正在运行的 NPA。耗时操作不能阻塞界面；界面更新回到 Qt 主线程。
- **界面和 AI 走同一个服务层**，权限检查只在这一处实现。
- **适配层要薄。** MCP 在 2026-07-28 发布了不兼容的大改版（协议核心无状态，去掉握手和会话标识）；官方 Python SDK 2.0 把 `FastMCP` 改名为 `MCPServer`。以上是 2026-12-10 查到的信息，实现时需对照官方文档重新确认；本地服务在新版协议下的具体连接方式当时未能确认。
  - 第 0 步复核（2026-12-10）：官方 SDK v2 仍支持 stdio，写法是 `mcp.run(transport="stdio")`；`FastMCP` 改为 `from mcp.server.mcpserver import MCPServer`；返回图片用同一模块的 `Image`。1B 开始前在 PyPI 上确认：当前版本 `mcp` 2.3.0，要求 Python ≥ 3.10。
- **权限有上限。** 拥有用户电脑 shell 权限的 AI 可以绕过接口直接改库文件。能做的是：每条记录带操作者；库放在未授权给 AI 的目录。

### 建议的代码位置

```text
core/analysis/        不依赖界面
  model.py            数据结构
  store.py            SQLite 读写
  exchange.py         结果交换格式的读写与校验（导入外部运行）
api/
  service.py          服务层（权限、操作者）
  http_bridge.py      本机接口
  mcp_adapter.py      MCP 工具定义（独立进程入口）
gui/components/spikes_detector/  重做后的 Spikes Detector 就是审核工作台（2026-12-10 用户确认，结构见第 1 期设计文档第 5 节）
```

第 4 期再加：`core/analysis/registry.py`、`runner.py`、`steps/`（NPA 内部执行与算法库）。

---

## 4. 数据模型（第 0 步定稿）

### 4.1 通用约定

- **采样点 = 文件采样点**：通道数组里从 0 开始的下标。LDA TDMS 里另有一个 DAQ 累计计数（文件属性 `start_sample`、`markers_json[].sample`，0072 的 `start_sample` 是 323920013），NPA4 **不使用**它。LDA 自己写的 `markers_json[].file_sample` 与本约定一致。
- **区间**：`[start_sample, end_sample)`，要求 `0 ≤ start_sample < end_sample ≤ n_samples`。
- **时间只用于显示，不用于寻址**：`t = (文件采样点 + 该点之前的缺口总长) / sample_rate_hz`，缺口来自 LDA 的 `gaps_json`，算法与 `core/lda_recording.py::_recorded_samples` 相同。没有缺口时 `t = 文件采样点 / sample_rate_hz`。
- **单位**：电流 pA、电压 mV、电导 pS。特征名带单位后缀（`_pA`、`_pS`、`_mV`、`_ms`、`_us`、`_s`、`_fC`）；无量纲的不带后缀。
- **时间戳**：ISO 8601，带时区偏移。
- **id**：运行 `R_` + 16 位十六进制，图层 `L_` + 16 位十六进制，随机生成（导出到别处仍然唯一）。事件用库内整数 id；需要跨库指代事件时用（图层 id，`ordinal`）。
- **JSON 列**：UTF-8 文本，键按写入顺序保存。
- **只追加**：运行、图层、事件入库后不修改内容。允许变化的只有 `run.status` / `confirmed_*`（用户确认）和 `layer.stale`（标记过期）。

### 4.2 内容指纹（解决 12.2）

**方案 `file-sha256`**：整个文件全部字节的 SHA-256。指纹字符串写作 `file-sha256:<64 位小写十六进制>`。适用于 NPA 不会改写的原始文件（TDMS、ABF、CSV）。

选它的依据（2026-12-10 实测与读代码）：

- 速度足够，不需要"首尾若干 MB"这种部分哈希。经虚拟机挂载读 T7：0072（279 MB）0.34 s，0070（519 MB）0.77 s，折合 680–830 MB/s；内存内 SHA-256 约 2.6 GB/s。该文件夹里最大的文件 952 MB，约 1.2–1.4 s。部分哈希发现不了文件中段的改动，省下的时间不值得。
- 可以独立核对：`shasum -a 256 文件` 的输出就是指纹的十六进制部分，外部脚本一行就能算出同样的值。
- TDMS 的 `created` 属性不单独参与：它本来就在文件字节里。它和 `run_id`、`sample_count` 一起存进 `dataset.metadata_json`，只供显示和人工核对。
- NPA 不改写 TDMS：笔记对非 H5 文件只写到 `notes/` 备份（`utils/notes_manager.py::_store_in_file` 只处理 `.h5`）。

参考值（第 1 期测试用）：`0072-Detection 0.5 uM Alamethicin 120 mV ~ 200 mV-045.tdms`，278 901 938 字节，
`file-sha256:9c70745485e749ba37ed429c9ad642981bf73ab49d526b04c3f7681dcb74ac00`。

**缓存**：`dataset_location` 记录（路径、字节数、`mtime_ns`）→ 数据集。打开文件时三者都没变就直接取指纹，否则在后台线程重新计算，不阻塞界面。

**已知限制**：

- 文件只要被任何程序改写（哪怕只改元数据）就成为新的数据集。该文件夹 74 个 TDMS 里有一个 `file_status = incomplete`（0051）；如果 LDA-Studio 以后修复它，指纹会变。目前不做"旧指纹 → 新指纹"的关联。
- **H5 不能用文件哈希**：NPA 把笔记直接写进 H5 文件（`metadata` 组的属性），文件字节会变。H5 用 `h5data-sha256`：按路径的 UTF-8 字节序遍历文件内全部数据集，依次喂入 `路径 + \0 + dtype.str + \0 + 逗号分隔的 shape + \0 + C 顺序、小端的原始数据字节`；属性不参与。**第 1 期不实现**，与 9.2 的"裁剪文件溯源"一起做。

### 4.3 表结构

库的结构版本记在 `meta` 表；升级用按版本号顺序执行的迁移脚本。

**`meta`**（键值）：`schema_version`（第 1 期为 `1`）、`library_id`（建库时生成的 UUID）、`created_at`。

**`dataset` 数据集**

| 列 | 类型 | 说明 |
|---|---|---|
| `id` | INTEGER 主键 | 库内使用 |
| `fingerprint` | TEXT 唯一、非空 | 见 4.2；接口里用它指代数据集 |
| `file_type` | TEXT 非空 | 第 1 期只有 `tdms-lda1`（文件属性 `schema = LDA-Studio/1`） |
| `byte_size` | INTEGER | 文件字节数 |
| `n_samples` | INTEGER 非空 | `Raw` 组第一个通道的长度 |
| `sample_rate_hz` | REAL 非空 | 文件属性 `sample_rate` |
| `channels_json` | TEXT 非空 | 列表，每项 `{key, group, name, role, unit, scale, offset}`；`key = "组名/通道名"`，如 `Raw/Membrane Current`；`unit` 是换算后的物理单位（pA、mV） |
| `time_base_json` | TEXT 非空 | `{"daq_start_sample": 整数, "gaps": [[DAQ 采样点, 长度], …]}`，用于采样点 → 时间 |
| `source_fingerprint` | TEXT 可空 | 裁剪文件：源数据集的指纹（源可以尚未登记） |
| `source_offset_samples` | INTEGER 可空 | 裁剪文件：本文件第 0 点对应源文件的采样点 |
| `metadata_json` | TEXT 非空 | 文件级元数据快照：`created`、`app_version`、`protocol_name`、`trial_label`、`file_status`、`integrity`、`protocols_json`、`markers_json`、`hardware_json` 里的放大器设置、`metadata_json`（实验、电极、溶液、脂、肽） |
| `first_seen_at` | TEXT | |

**`dataset_location` 数据集位置**：`id`、`dataset_id`（外键）、`path`（唯一）、`byte_size`、`mtime_ns`、`last_seen_at`。"最近路径"取 `last_seen_at` 最新的一条。同一路径下内容变了（指纹不同）就把这一行改指向新的数据集。

**`code_snapshot` 代码快照**

| 列 | 类型 | 说明 |
|---|---|---|
| `sha256` | TEXT 主键 | 对规范化 JSON `{"entry": …, "files": [{"path", "sha256"}, …]}` 求 SHA-256（键排序、无空白、UTF-8、`files` 按 `path` 排序） |
| `entry` | TEXT 可空 | 入口命令，如 `python3 run_all.py <analysis_dir> <file.tdms>` |
| `files_json` | TEXT 非空 | `[{path, sha256, bytes}, …]` |
| `created_at` | TEXT | |

**`code_file`**：`sha256`（主键）、`content`（BLOB）。同一文件内容只存一份。限制：单个文件 ≤ 1 MB，一个快照合计 ≤ 5 MB，必须是 UTF-8 文本。

**`run` 运行**

| 列 | 类型 | 说明 |
|---|---|---|
| `id` | TEXT 主键 | `R_…` |
| `dataset_id` | INTEGER 外键、非空 | |
| `title` | TEXT 非空 | 列表里显示的短名称 |
| `input_start_sample`、`input_end_sample` | INTEGER 非空 | 这次运行读取的采样点区间 |
| `channels_json` | TEXT 非空 | 用到的通道 `key` 列表 |
| `code_sha256` | TEXT 可空，外键 | 没有代码时为空 |
| `params_json` | TEXT 非空 | 实际运行参数（任意 JSON 对象，可为 `{}`） |
| `overrides_json` | TEXT 可空 | 针对这个文件的覆盖项 |
| `env_json` | TEXT 可空 | `{python, platform, packages: {名称: 版本}, seed}` |
| `execution_mode` | TEXT 非空 | `external`（AI 在外部刚运行出来的）/ `imported`（历史结果转换而来）/ `internal`（第 4 期） |
| `actor_kind` | TEXT 非空 | `ai` / `script` / `user`：谁产生的结果 |
| `actor_name` | TEXT 非空 | 自报的名称，如 `Claude`、`run_all.py` |
| `ingest_channel` | TEXT 非空 | `http`（本机接口）/ `ui`（用户在界面里导入） |
| `executed_at` | TEXT 可空 | 结果产生的时间（来自 manifest） |
| `created_at` | TEXT 非空 | 入库时间 |
| `based_on_run_id` | TEXT 可空 | 这一版是在哪次运行的基础上改的 |
| `reproducible` | INTEGER 非空 | 1 = 代码快照、参数、环境、入口命令四项齐全；否则 0。第 1 期只判断"材料齐全"，不重新执行验证 |
| `status` | TEXT 非空 | `draft` / `confirmed`；入库一律 `draft` |
| `confirmed_by`、`confirmed_at` | TEXT 可空 | 只有界面能写 |
| `note_json` | TEXT 可空 | `{what, why, tests}`：改了什么、为什么、测试结果 |
| `manifest_sha256` | TEXT 非空 | manifest.json 原始字节的 SHA-256；`(dataset_id, manifest_sha256)` 唯一，用来识别重复推送 |

`actor_kind` 由通道决定上限：经本机接口进来的只能是 `ai` 或 `script`，永远不会是 `user`（服务层强制）。

**`layer` 图层**

| 列 | 类型 | 说明 |
|---|---|---|
| `id` | TEXT 主键 | `L_…` |
| `run_id` | TEXT 外键、非空 | |
| `name` | TEXT 非空 | 运行内唯一，来自 manifest，如 `events` |
| `storage` | TEXT 非空 | `interval`（区间型）/ `array`（数组型） |
| `kind` | TEXT 非空 | 自由字符串。建议用词：`voltage_epoch`、`baseline`、`cleaned_trace`、`event`、`subevent`、`segment`、`exclusion` |
| `channel` | TEXT 可空 | 这个图层针对的通道 `key` |
| `unit` | TEXT 可空 | 数组型图层的数值单位 |
| `event_parent_layer_id` | TEXT 可空 | 区间型：本图层事件的父事件所在的图层（如子事件 → 事件） |
| `stale` | INTEGER 非空，默认 0 | 上游变化后置 1。第 1 期只有这一列，没有置位逻辑（上游变化来自第 2 期的修正） |
| `array_file` | TEXT 可空 | 数组型：库目录下的相对路径 `arrays/<图层 id>.npz` |
| `array_sha256` | TEXT 可空 | 数组文件的 SHA-256 |
| `summary_json` | TEXT 非空 | 区间型：`{n_events, label_counts, first_sample, last_sample}`；数组型：`{n_segments, n_points, min, max}` |

**`layer_dependency`**：`layer_id`、`depends_on_layer_id`（联合主键）。这是规则 5 说的"父图层"（计算上的上游），与 `event_parent_layer_id`（事件之间的包含关系）是两回事。

**`event` 事件**

| 列 | 类型 | 说明 |
|---|---|---|
| `id` | INTEGER 主键 | |
| `layer_id` | TEXT 外键、非空 | |
| `ordinal` | INTEGER 非空 | 图层内按（`start_sample`，`end_sample`）排序后的序号，从 0 开始；`(layer_id, ordinal)` 唯一 |
| `start_sample`、`end_sample` | INTEGER 非空 | |
| `label` | TEXT 可空 | 类别，自由字符串 |
| `features_json` | TEXT 非空 | 一层的对象，值为数字、字符串或 null |
| `rationale_json` | TEXT 可空 | 判定依据（结构不限，建议 `{rule, values, thresholds}`） |
| `parent_event_id` | INTEGER 可空 | 父事件（在 `event_parent_layer_id` 指的图层里） |
| `source_key` | TEXT 可空 | 产生方自己的编号，如 `ep1/ev12` |

索引：`(layer_id, start_sample)`、`(layer_id, end_sample)`、`(parent_event_id)`。同一图层内允许事件重叠，入库时不拒收，只在返回的 `warnings` 里提示。

**`correction` 修正** 与 **`review_region` 审核区间**（第 2 期建表；这里定下字段，保证第 1 期的结构不挡路）

| 表 | 列 |
|---|---|
| `correction` | `id`、`dataset_id`、`layer_kind`、`start_sample`、`end_sample`、`asserted_events_json`（`[{start_sample, end_sample, label}]`，可为空列表）、`action`（仅说明：`relabel`/`move_boundary`/`merge`/`split`/`delete`/`add`/`exclude`/`uncertain`/`comment`）、`before_json`（修正时该区间内的算法结果）、`target_run_id`、`reason`、`actor_name`、`created_at`、`superseded_by`、`status`（`active`/`superseded`/`needs_ruling`） |
| `review_region` | `id`、`dataset_id`、`layer_kind`、`start_sample`、`end_sample`、`selection`（`exploratory`/`systematic`/`complete`）、`scope`（`events_only`/`including_gaps`）、`target_run_id`、`actor_name`、`created_at` |

相对草案新增 `layer_kind`（2026-12-10 用户确认）：同一次运行有事件、子事件、拟合段多个图层，一条断言必须说明它讲的是哪一种，否则新运行不知道拿哪个图层来比。

不入库、需要时推算的量：事件的"已确认"状态（规则 7）、"算法结果 + 用户修正"的合并结果（规则 9）。

### 4.4 分期建表

- 第 1 期（`schema_version = 1`）：`meta`、`dataset`、`dataset_location`、`code_snapshot`、`code_file`、`run`、`layer`、`layer_dependency`、`event`。
- 第 2 期（`schema_version = 2`）：加 `correction`、`review_region`。

### 4.5 库的位置（2026-12-10 用户确认）

放在 **`~/.npa/analysis/`**：

```text
~/.npa/
  config.json            NPA3 现有配置（utils/config_manager.py）
  ui_icons/              NPA3 现有
  analysis/
    library.sqlite       分析库（WAL 模式，另有 -wal、-shm 两个伴随文件）
    arrays/<图层 id>.npz  数组型图层
  bridge.json            本机接口的端口和令牌，NPA 运行期间存在（见 6.1）
```

理由：

- **不在已授权给 AI 的目录里。** 2026-12-10 查到的授权情况：两个本地 Filesystem MCP 服务允许 `~/Desktop` 和 `~/Downloads`；本次会话被授权的是 `~/Desktop/NPA3`（读写）和 T7 上的 Pipette-02 文件夹（只读）。`~/.npa` 是主目录下的隐藏配置目录，都不在其中。NPA3 项目目录本身在 `~/Desktop` 下，所以库不能放在项目目录里。
- **沿用现有位置。** NPA3 的配置已经在 `~/.npa/`，不新增一处；`~` 展开在 macOS 和 Windows 上都能用。
- **不在外置硬盘上。** T7 会被拔掉，库要在数据盘不在时也能打开（看记录、导出）。
- **不在云同步目录里。** SQLite 被同步程序中途复制会损坏；主目录下的 OneDrive、iCloud 文件夹都不合适。

备选：`~/Library/Application Support/NPA/`（macOS 的惯例位置，效果相同，但 Windows 要另定路径）。

路径可以用环境变量 `NPA_LIBRARY_DIR` 覆盖，pytest 用它指向临时目录。

能做到的上限见第 3 节"权限有上限"：这台电脑的 Claude 桌面端装有能执行 AppleScript / shell 的本地 MCP 服务（Control your Mac），拥有那个工具的 AI 会话可以读写任何用户文件，目录位置挡不住；能留下的是每条记录的操作者和按文件夹的导出备份。

---

## 5. 结果交换格式 `npa-run-package/1`（第 0 步定稿）

外部运行推送给 NPA 的内容，也用于导入历史结果。一个"运行包"是一个文件夹：

```text
<运行包>/
  manifest.json          必需，UTF-8，≤ 1 MB
  <区间型图层>.csv        每个区间型图层一个
  <数组型图层>.npz        每个数组型图层一个
  code/…                 可选，manifest 里列出的代码文件
```

manifest 里引用的文件一律用相对路径，解析后必须仍在运行包文件夹内（不跟随指向包外的符号链接）。NPA 只读取 manifest 列出的文件，不执行其中任何代码。

### 5.1 manifest.json

```json
{
  "format": "npa-run-package/1",
  "title": "ala 流程 v1（历史结果）",
  "dataset": {
    "fingerprint": "file-sha256:9c70…ac00",
    "path": "/Volumes/T7/…/0072-….tdms",
    "n_samples": 11600000,
    "sample_rate_hz": 50000.0,
    "input_range": [0, 11600000],
    "channels": ["Raw/Membrane Current", "Command/Voltage Command"]
  },
  "execution": {"mode": "imported", "executed_at": "2026-12-10T18:17:00-05:00"},
  "actor": {"kind": "ai", "name": "Claude"},
  "based_on_run": null,
  "code": {
    "entry": "python3 run_all.py <analysis_dir> --figs <file.tdms>",
    "files": [{"path": "code/ala_stage1.py", "sha256": "…"}]
  },
  "params": {"stage1": {"trim_s": 0.2, "k_fast_hi": 6.0}},
  "overrides": null,
  "env": {"python": "3.12.4", "platform": "macOS-15-arm64", "packages": {"numpy": "2.2.3"}, "seed": null},
  "note": {"what": "", "why": "", "tests": ""},
  "layers": [
    {"name": "epochs", "storage": "interval", "kind": "voltage_epoch",
     "channel": "Command/Voltage Command", "file": "epochs.csv"},
    {"name": "baseline", "storage": "array", "kind": "baseline", "unit": "pA",
     "channel": "Raw/Membrane Current", "depends_on": ["epochs"], "file": "baseline.npz"},
    {"name": "events", "storage": "interval", "kind": "event",
     "channel": "Raw/Membrane Current", "depends_on": ["baseline"], "file": "events.csv"},
    {"name": "subevents", "storage": "interval", "kind": "subevent",
     "channel": "Raw/Membrane Current", "depends_on": ["baseline"],
     "event_parent": "events", "file": "subevents.csv"}
  ]
}
```

| 键 | 必需 | 说明 |
|---|---|---|
| `format` | 是 | 固定为 `npa-run-package/1` |
| `title` | 是 | 1–80 个字符 |
| `dataset.fingerprint` | 是 | 见 4.2 |
| `dataset.n_samples`、`dataset.sample_rate_hz` | 是 | 与库里登记的值核对，不一致则拒收 |
| `dataset.path` | 否 | NPA 所在电脑上的绝对路径。数据集尚未登记时，NPA 按这个路径计算指纹并登记；指纹对不上则拒收。已登记的数据集忽略此项 |
| `dataset.input_range` | 否 | 缺省为 `[0, n_samples]` |
| `dataset.channels` | 是 | 至少一个，必须是该数据集的通道 `key` |
| `execution.mode` | 是 | `external` 或 `imported`（`internal` 不接受外部推送） |
| `execution.executed_at` | 否 | |
| `actor.kind`、`actor.name` | 是 | 经本机接口推送时 `kind` 只能是 `ai` 或 `script` |
| `based_on_run` | 否 | 库里已有的运行 id |
| `code` | 否 | `null` 或缺省 → 不可复现。`files[].sha256` 与文件实际内容核对 |
| `params` | 是 | JSON 对象，可为 `{}` |
| `overrides`、`env`、`note` | 否 | |
| `layers` | 是 | 至少一个；`name` 在包内唯一，只能含字母、数字、`_`、`-` |
| `layers[].storage`、`kind`、`file` | 是 | |
| `layers[].channel`、`unit` | 否 | 数组型图层必须有 `channel` |
| `layers[].depends_on` | 否 | 本包内的图层 `name` 列表，不能成环 |
| `layers[].depends_on_existing` | 否 | 库里已有的图层 id 列表（必须属于同一数据集） |
| `layers[].event_parent` | 否 | 本包内另一个区间型图层的 `name` |

`reproducible` 由 NPA 判定（`code`、`params`、`env`、`code.entry` 齐全为 1），manifest 里不写。

### 5.2 区间型图层文件（CSV）

UTF-8，逗号分隔，第一行是列名，按 RFC 4180 加引号。

| 列 | 必需 | 说明 |
|---|---|---|
| `start_sample`、`end_sample` | 是 | 整数，文件采样点，左闭右开 |
| `key` | 被别的图层当作父图层时必需 | 图层内唯一的字符串，存入 `event.source_key` |
| `parent_key` | 否 | 父事件的 `key`（在 `event_parent` 指的图层里）；写了就必须找得到。不要求区间落在父事件之内（现有流程的拟合段向事件两侧各多拟合 25 个点） |
| `label` | 否 | 类别 |
| `rationale` | 否 | 一个 JSON 对象的文本 |
| 其余任意列 | 否 | 特征，存入 `features_json` |

特征值的解析：空串 → null；符合 JSON 数字写法的 → 数字；其余 → 字符串。行的顺序不限，入库时按（`start_sample`，`end_sample`）排序并编 `ordinal`。

只支持 CSV。草案里的 parquet 暂不做（要新增 pyarrow 依赖，现在用不到，见 12.11）。

### 5.3 数组型图层文件（NPZ）

一个图层由 K 段组成（例如每个电压段一段），每段可以有自己的抽样步长：

| 键 | 类型 | 说明 |
|---|---|---|
| `start_sample` | int64，形状 (K,) | 每段第 0 个点对应的文件采样点 |
| `step` | int64，形状 (K,) | 每段相邻两点相隔的采样点数，≥ 1 |
| `values_0` … `values_{K-1}` | float32 或 float64，一维 | 第 k 段的数值；第 i 个点位于 `start_sample[k] + i * step[k]` |

要求：各段按 `start_sample` 升序、互不重叠，全部落在 `[0, n_samples)` 内。NaN 表示该点无值（不画）。显示时段内相邻点之间连线，段与段之间不连。读取时 `allow_pickle=False`。

### 5.4 校验与入库

- 整个包在一个事务里入库；任何一项校验不过就什么都不写，返回错误清单（最多 50 条，每条带文件名、行号或键名）。
- 重复推送：`(数据集, manifest_sha256)` 已存在时不重复入库，返回已有的运行 id 和 `already_existed = true`。
- 上限（超出拒收）：区间型图层每个 ≤ 1 000 000 行、≤ 200 个特征列；数组型图层每个文件 ≤ 512 MB；一个包 ≤ 32 个图层。
- 入库后：事件进 `event` 表；数组文件复制到 `arrays/<图层 id>.npz`；代码进 `code_file` / `code_snapshot`。运行包文件夹之后可以删除，NPA 不再引用它。

### 5.5 第一个测试：现有 alamethicin 流程 → 运行包

把 `by_file/0072/` 的输出转换成一个运行包（转换脚本属于外部代码，不放进 NPA）。对应关系（坐标换算见第 10 节）：

| 图层 `name` | `kind` | 形态 | 来源 | 0072 的数量 |
|---|---|---|---|---|
| `epochs` | `voltage_epoch` | 区间 | `state.npz` 的 `epN_meta`：`[a2, a2 + n)`；特征取自 `epochs.csv`（电压、质量、σ、阈值） | 3 |
| `baseline` | `baseline` | 数组 | `traces_clean.npz` 的 `epN_base`（每 50 点一个），`start_sample = a2`，`step = 50` | 3 段 |
| `cleaned` | `cleaned_trace` | 数组 | `traces_clean.npz` 的 `epN_xc`（去基线、去工频后的电流，float32），`step = 1` | 3 段，各 1 490 000 点 |
| `events` | `event` | 区间 | `state.npz` 的 `epN_s` / `epN_e`；`label` 取 `5_classified` 的 `signal_type`；特征合并 `2_features`、`3_steps/events_shape`、`4_levels/events_levels`、`5_classified` 各表的列 | 993 |
| `subevents` | `subevent` | 区间 | `state.npz` 的 `epN_s2` / `epN_e2` / `epN_parent`；特征取 `2_features/subevents_features.csv` | 1 394 |
| `segments` | `segment` | 区间 | `3_steps/steps.csv`（`start_s`、`dur_ms`）；`label` 取 `4_levels/segments_levels.csv` 的 `level`（只有高于 3 pA 的段有）；特征含 `inside`（是否在事件之内）；父事件是 `events` | 8 517 |

`key` 的写法：事件 `ep<电压段>/ev<事件号>`，子事件 `ep<电压段>/ev<事件号>/sub<序号>`，拟合段 `ep<电压段>/ev<事件号>/seg<序号>`。

跨文件的结果（`summary/` 里的电导台阶表、间隔分析、事件簇、时间变化）不属于单个数据集的图层，不导入；它们是第 3 期"带出处的统计"的对照材料。

---

## 6. 本机接口与 MCP 工具（第 0 步定稿）

### 6.1 本机接口

- **实现**：Python 标准库 `http.server.ThreadingHTTPServer`，跑在 NPA 进程内的后台线程，不新增依赖。只绑定 `127.0.0.1`。
- **端口与发现**：默认端口 47231，被占用时依次往后试 20 个。启动后写 `~/.npa/bridge.json`：`{"port", "token", "pid", "api_version": 1, "started_at"}`，文件权限 0600，退出时删除（目录可用环境变量 `NPA_CONFIG_DIR` 改，测试用）。MCP 适配层和用户脚本从这个文件读端口和令牌。
- **令牌**：每次启动随机生成（32 字节，URL 安全编码）。请求头 `Authorization: Bearer <令牌>`，不对则 401。
- **防浏览器跨站调用**：`Host` 必须是 `127.0.0.1:<端口>` 或 `localhost:<端口>`；带 `Origin` 头的请求一律拒绝。
- **调用方式**：`POST /v1/<方法名>`，请求体和响应体都是 JSON（UTF-8）。
- **操作者**：请求头 `X-NPA-Actor-Kind`（`ai` 或 `script`，缺省 `script`）和 `X-NPA-Actor-Name`。服务层把经本机接口进来的调用固定为非 `user`。
- **响应**：成功 `{"ok": true, "result": {…}}`；失败 `{"ok": false, "error": {"code", "message", "details"}}`，同时用对应的 HTTP 状态码。
- **线程**：读库和读数据文件在请求线程里做（每个线程自己的 SQLite 连接；写库由服务层加锁串行）。界面状态不跨线程读取：界面在文件打开、视图范围变化、选中事件变化时更新一份带锁的"焦点快照"，接口只读快照。需要界面动作的调用（`navigate`）通过 Qt 信号排队到主线程执行，接口立即返回。
- **数据来源**：轨迹、统计、图片一律从磁盘上的原始文件按数据集读取（nptdms 按片读取，只读），换算成物理单位；**不读**界面里可能已被滤波、裁剪过的内存数据。这样同一个请求在任何时候结果相同。

错误码：

| `code` | HTTP | 含义 |
|---|---|---|
| `unauthorized` | 401 | 令牌缺失或不对 |
| `invalid_argument` | 400 | 参数缺失、类型不对、取值不允许 |
| `range_out_of_bounds` | 400 | 采样点区间超出 `[0, n_samples]` 或 `start ≥ end` |
| `not_found` | 404 | 数据集、运行、图层、事件或方法不存在（`details.what` 说明是哪一种） |
| `unsupported_dataset_type` | 400 | 第 1 期只支持 `tdms-lda1` |
| `dataset_unavailable` | 409 | 数据文件在登记的路径上找不到，或内容已变 |
| `too_large` | 413 | 请求的范围或返回量超过上限 |
| `package_invalid` | 422 | 运行包校验不过，`details.errors` 是清单 |
| `actor_not_allowed` | 403 | 操作者类别不允许做这件事 |
| `internal` | 500 | 其他 |

### 6.2 第 1 期的方法

所有方法都用数据集指纹、图层 id、事件 id、采样点区间指明对象，不依赖之前的调用。下面示例里的数值只作示意。

**`get_focus`** — 当前焦点。输入：无。输出：

```json
{
  "npa_version": "…", "api_version": 1, "library_id": "…",
  "open_file": {
    "path": "/Volumes/T7/…/0072-….tdms",
    "dataset": "file-sha256:…",
    "fingerprint_status": "ready",
    "view": {"start_sample": 5110000, "end_sample": 5160000, "start_s": 102.2, "end_s": 103.2},
    "displayed_channels": ["Raw/Membrane Voltage", "Raw/Membrane Current"],
    "displayed_data": "raw",
    "visible_layers": ["L_…"],
    "selected_event": {"layer_id": "L_…", "event_id": 1234}
  }
}
```

这里的"打开的文件、视图范围、选中事件"指 Spikes Detector 窗口（2026-12-10 修订）。Spikes Detector 没开、或开着但数据未关联时 `open_file` 为 `null`。`fingerprint_status`：`ready` / `computing`（`dataset` 为 `null`，稍后再问）/ `unsupported`。`displayed_data`：`raw` / `processed`（界面上做过滤波等处理，采样点位置不变）/ `resampled`（做过"删除平移"等改变采样点位置的处理；此时 `view` 为 `null`，图层不显示）。`selected_event` 可为 `null`。

**`get_dataset_info`** — 文件信息。输入：`{"dataset"}`。输出：

```json
{
  "dataset": "file-sha256:…", "file_type": "tdms-lda1",
  "path": "…", "available": true, "byte_size": 278901938,
  "n_samples": 11600000, "sample_rate_hz": 50000.0, "duration_s": 232.0,
  "channels": [{"key": "Raw/Membrane Current", "role": "Current", "unit": "pA", "scale": 1000.0, "offset": 0.0}],
  "time_base": {"gaps": []},
  "recording": {"created": "2026-12-07T23:13:38.099-05:00", "app_version": "4.1.0-alpha.8",
                "protocol_name": "Cycling × 1", "trial_label": "120 mV ~ 200 mV",
                "file_status": "completed", "integrity": "ok"},
  "amplifier": {"model": "Axopatch 200B", "filter_khz": 5.0},
  "protocol": [{"name": "Cycling × 1", "segments": [{"type": "hold", "level": 0.0, "duration_s": 2.0}]}],
  "experiment": {"…": "LDA 的 metadata_json 原样"},
  "source": null
}
```

`protocol` 是文件里记录的电压协议（`protocols_json`），不是从命令通道推算的电压段。`source`：裁剪文件为 `{"dataset", "offset_samples"}`。

**`get_trace`** — 取轨迹。输入：

| 参数 | 必需 | 说明 |
|---|---|---|
| `dataset` | 是 | |
| `channels` | 是 | 通道 `key` 列表，1–4 个 |
| `start_sample`、`end_sample` | 是 | 每次最多 50 000 000 个采样点 |
| `max_points` | 否 | 缺省 2000，上限 20000 |

区间内的点数 ≤ `max_points` 时返回原始点，否则按等宽分箱返回每箱的最小值、最大值和均值：

```json
{"mode": "raw", "start_sample": 150097, "end_sample": 150287, "unit_time": "sample",
 "channels": {"Raw/Membrane Current": {"unit": "pA", "values": [20.1, 19.8]}}}
```

```json
{"mode": "binned", "start_sample": 0, "end_sample": 11600000, "bin_size": 11600, "n_bins": 1000,
 "channels": {"Raw/Membrane Current": {"unit": "pA", "min": [], "max": [], "mean": []}}}
```

`bin_size = ceil(点数 / (max_points // 2))`，最后一箱可以不满。数值保留 6 位有效数字。

**`get_trace_image`** — 取轨迹图片。输入：`dataset`、`channels`（1–4 个，每个一行子图）、`start_sample`、`end_sample`、`layers`（可选，要叠加的图层 id，≤ 8 个）、`width_px`（缺省 1200，范围 400–2000）、`height_px`（缺省每个通道 300，总高 ≤ 2000）。输出：

```json
{"image_png_base64": "…", "width_px": 1200, "height_px": 600,
 "start_sample": 0, "end_sample": 50000,
 "y_ranges": {"Raw/Membrane Current": [12.3, 45.6]},
 "layers_drawn": [{"layer_id": "L_…", "n_events": 37}]}
```

用 Matplotlib 的 Agg 后端在请求线程里画（直接用 `Figure`，不经过 pyplot），曲线用主视图同一套 min-max 降采样（`core/plot_decimation.py`），叠加图层的画法与主视图一致。

**`get_stats`** — 统计与直方图。输入：`dataset`、`channel`、`start_sample`、`end_sample`（最多 50 000 000 点）、`bins`（可选，缺省 100，上限 1000）、`range`（可选 `[下限, 上限]`，缺省取数据的最小最大值）。输出：

```json
{"unit": "pA", "n": 1490000, "n_nan": 0, "mean": 21.4, "std": 1.9, "min": 15.2, "max": 96.0,
 "median": 21.2, "mad_sigma": 1.14,
 "percentiles": {"p1": 18.9, "p5": 19.6, "p25": 20.5, "p75": 22.0, "p95": 23.4, "p99": 31.0},
 "histogram": {"edges": [], "counts": []}}
```

`mad_sigma = 1.4826 × 中位数绝对偏差`。`edges` 比 `counts` 多一个元素。

**`list_runs`** — 列出运行和图层。输入：`{"dataset"}`。输出：

```json
{"runs": [{
  "run_id": "R_…", "title": "…", "status": "draft", "execution_mode": "imported",
  "actor": {"kind": "ai", "name": "Claude"}, "reproducible": true,
  "executed_at": "…", "created_at": "…", "based_on_run": null,
  "input_range": [0, 11600000], "note": {"what": "", "why": "", "tests": ""},
  "layers": [{"layer_id": "L_…", "name": "events", "kind": "event", "storage": "interval",
              "channel": "Raw/Membrane Current", "unit": null, "stale": false,
              "depends_on": ["L_…"], "event_parent_layer": null,
              "summary": {"n_events": 993, "label_counts": {"台阶型-L1": 120}}}]
}]}
```

按 `created_at` 从新到旧。`label_counts` 最多列 50 个类别。

**`query_events`** — 查询事件。输入：

| 参数 | 必需 | 说明 |
|---|---|---|
| `layer_id` | 是 | |
| `start_sample`、`end_sample` | 否 | 只返回与该区间有重叠的事件 |
| `labels` | 否 | 类别列表，只返回这些类别 |
| `fields` | 否 | 要带回的特征名列表；缺省不带特征 |
| `limit` | 否 | 缺省 200，上限 1000 |
| `cursor` | 否 | 上一页返回的 `next_cursor` |

输出：

```json
{"total_matching": 993,
 "events": [{"event_id": 1234, "ordinal": 0, "start_sample": 150097, "end_sample": 150287,
             "label": "台阶型-L1", "features": {"peak_pA": 12.49}}],
 "next_cursor": "…"}
```

按 `ordinal` 升序。没有下一页时 `next_cursor` 为 `null`。按特征筛选和排序第 1 期不做（见 12.12）。

**`get_event`** — 单个事件详情。输入：`{"event_id"}`。输出：

```json
{"event_id": 1234, "layer_id": "L_…", "run_id": "R_…", "dataset": "file-sha256:…",
 "ordinal": 0, "source_key": "ep1/ev1",
 "start_sample": 150097, "end_sample": 150287, "start_s": 3.00194, "end_s": 3.00574, "duration_ms": 3.8,
 "label": "台阶型-L1", "features": {}, "rationale": null,
 "parent": null,
 "children": [{"layer_id": "L_…", "event_id": 2001, "start_sample": 150098, "end_sample": 150104, "label": null}]}
```

`features` 是全部特征。`children` 最多 200 个，超出时另有 `children_truncated: true`。

**`push_run`** — 推送一次运行。输入：`{"package_path", "dry_run"}`；`package_path` 是 NPA 所在电脑上运行包文件夹的绝对路径，`dry_run`（缺省 `false`）为 `true` 时只校验不入库。输出：

```json
{"run_id": "R_…", "already_existed": false, "dataset": "file-sha256:…", "reproducible": true,
 "layers": [{"name": "events", "layer_id": "L_…", "n_events": 993}],
 "warnings": ["events.csv: 3 个事件互相重叠"]}
```

`dry_run` 时 `run_id` 和各 `layer_id` 为 `null`。入库成功后，如果该数据集正开着，界面的图层列表里出现新运行（不自动显示，由用户勾选）。

**`navigate`** — 跳转。输入：`{"event_id"}`，或 `{"dataset", "start_sample", "end_sample"}`；可选 `show_layers`（图层 id 列表，跳转时一并显示）。输出：`{"accepted": true}`，或 `{"accepted": false, "reason": "dataset_not_open"}`。只在已打开的文件内跳转；NPA 不应 AI 的请求打开或切换文件。跳到事件时视图取事件两侧各留事件长度 2 倍（至少 5 ms）。

### 6.3 不提供的操作

本机接口里**没有**对应的方法：确认或冻结运行、删除任何记录、写修正、写审核区间、修改已入库的运行或图层。这些只存在于界面调用的服务层方法里，服务层再检查一次操作者类别（必须是 `user`）。

草案里第 1 期的"加批注"先不做（见 12.10）：七个对象里没有存放 AI 批注的地方，而"批注"是修正的一种动作，只有用户能写。AI 想标记某一段，可以在推送的运行里放一个 `kind = "note"` 的区间型图层。

### 6.4 MCP 适配层

- 独立进程，由 AI 客户端通过 stdio 启动；读 `~/.npa/bridge.json`，把每个工具调用转成一次本机接口请求。NPA 没在运行时返回一句明确的错误。
- 工具与 6.2 的方法一一对应，名称加前缀：`npa_get_focus`、`npa_get_dataset_info`、`npa_get_trace`、`npa_get_trace_image`、`npa_get_stats`、`npa_list_runs`、`npa_query_events`、`npa_get_event`、`npa_push_run`、`npa_navigate`。参数和返回的 JSON 与本机接口相同；`npa_get_trace_image` 把 PNG 作为图片内容返回，其余字段作为结构化结果。
- 操作者：`X-NPA-Actor-Kind: ai`；名称取适配层启动时的环境变量 `NPA_ACTOR_NAME`（在 AI 客户端的 MCP 配置里写，如 `Claude`、`GPT`）。
- 依赖只有官方 `mcp` Python SDK，单独列在 `requirements-mcp.txt`，NPA 主程序不依赖它。写代码时按当时的 SDK 文档确定版本和写法（第 3 节的说明）。

### 6.5 以后各期（只列名称，到那一期再定输入输出）

| 期次 | 方法 |
|---|---|
| 2 | 读取修正、读取审核区间、图层对比、与修正的比对结果、按特征筛选和排序事件 |
| 2 或以后 | AI 批注（如果确定要做） |

---

## 7. 审核界面

**浏览（不设限制）**

- 任意位置、任意缩放；放大后显示原始采样点。
- 图层随意开关和叠加。
- 按类别、电压、时间、任意特征筛选和排序，点一条即跳转。
- 每个事件可查看判定依据。

**修改（只有用户能做）**

- 改类别（可当场新建类别）、拖动起止边界、合并、拆分、删除误检、补上漏检。
- 把一段标为排除区间；标"不确定"；只加批注不改结果。
- 撤销任何一步。理由选填。

**第 1 版不走手工修改的两类情况**

1. 数组型图层（基线、拟合曲线）不支持手改；可把该段标为"基线不对"，由算法重算。
2. 成批的规则性修改（例如"所有半宽小于 90 µs 的改成另一类"）属于改算法，应产生新的运行，而不是几千条手工修正。

---

## 8. 一次完整的工作循环

1. 用户在 NPA 打开文件，向 AI 说明目标。
2. AI 通过 MCP 读文件信息和数据片段。
3. AI 写算法并在外部运行（自由代码）。
4. AI 推送运行档案和图层。
5. NPA 显示新图层，并自动与已有修正比对。
6. 用户检查、修正、标审核区间。
7. 不满意 → AI 读修正、改算法，回到第 3 步。满意 → 用户在界面上确认这次运行。

---

## 9. 与现有 NPA3 的衔接

### 9.1 已核对的事实（2026-12-10，只读检查）

- `core/event_detection.py` 的事件字典里 `end_idx` **不含末点**，与左闭右开一致。
- Spikes Detector 把 LDA 电流换算成 **nA** 并**丢弃电压通道**；主窗口默认只加载前两个数据通道。
- Spikes Detector 的分段是等数量分段，不按电压协议分段。
- `core/lda_recording.py` 提供 `read_lda_tdms()` 和 `LdaRecording`，能读到电压通道和 `protocols_json` 等元数据。
- 现有事件检测（Schmitt / CUSUM、掩蔽中位数基线）和 Levels（GMM + 半幅理想化）保留不动，它们的结果以后可以作为一种运行来源接入。

第 0 步补充核对（2026-12-10）：

- **LDA TDMS 的结构**（0072 及同文件夹 74 个文件，2026-12-10）：三个电学通道 `Raw/Membrane Voltage`、`Raw/Membrane Current`、`Command/Voltage Command`，文件里存的是 DAQ 电压（float64），乘通道属性 `scale` 再加 `offset` 得到 mV / pA；`calibration_json` 可以记录录制中途改过的换算系数（`_physical_values` 分段处理）。74 个文件全部只有一条换算记录、没有 `Calibrated` 组、`gaps_json` 为空；一个文件（0051）`file_status = incomplete`。
- **两种采样点计数**：文件属性 `start_sample`（0072 为 323920013）和 `markers_json[].sample` 是 DAQ 累计计数；`markers_json[].file_sample` 才是从 0 开始的文件采样点。NPA4 用后者（见 4.1）。
- **主窗口默认加载的两个通道**是电压和电流（`read_lda_tdms` 把 `role` 为 Voltage、Current 的排在前面），命令通道排第三，默认不加载。
- **主视图的横轴**是 LDA 的 `Time` 通道 =（记录采样点 − `start_sample`）/ 采样率；没有缺口时等于 文件采样点 / 采样率。
- **`DataVisualizer.plot_data()` 每次调用都先 `fig.clear()` 再重建子图**（换显示通道、改同步模式、处理数据之后都会调用），结束时调用 `controller.on_plot_updated()`。
- **主窗口里的裁剪**：正剪切保留原来的时间轴；"删除平移"会把后面的时间整体前移（`LdaRecording.trim`）。
- **对数据文件的写入**只有两处：`save_processed_data` 新建 H5，`NotesManager` 往已有 H5 的 `metadata` 组写笔记。TDMS 从不被改写。

### 9.2 需要调整或补充的地方

| 问题 | 现状 | 需要做的 |
|---|---|---|
| 数据集指纹 | 笔记的文件 id 是 `md5(路径 + 大小 + 修改时间)`（`utils/notes_manager.py`），文件移动或换盘符就变 | 分析库另建基于内容的指纹，不复用笔记 id（算法见 4.2） |
| 裁剪文件溯源 | 处理后的 H5 只写了 `source_file`（路径）、`source_type`、`processed_date`、`sampling_rate`，没有采样点偏移 | 保存时补写源数据集指纹和起始采样点偏移；负剪切的"删除平移"不是纯偏移，按独立数据集处理 |
| 单位 | Spikes Detector 内部用 nA | 分析库内部统一 pA / pS / 采样点，在 nA 边界处换算 |
| 电压通道 | 进入 Spikes Detector 后丢失 | 保留；电压段图层和电导计算都依赖它 |
| 图层叠加显示 | 已核对（见 9.4）：全部区间一次画出时，重绘耗时与区间总数成正比 | 按可见范围取事件，过多时按像素列合并；`plot_data()` 重建子图后要重新挂上图层 |
| 采样点的含义 | LDA 文件里有 DAQ 累计计数和文件采样点两种 | 统一用文件采样点（4.1） |
| 缺口 | LDA 用 `gaps_json` 记录丢失的采样点，有缺口时 时间 ≠ 下标 / 采样率 | 采样点 → 时间一律走数据集的换算（4.1）；目前见到的文件都没有缺口 |

### 9.3 运行环境

`requirements.txt`：PyQt6 6.8.1、numpy 2.2.3、scipy 1.17.1、npTDMS 1.10.0、matplotlib 3.10.1、pandas、h5py、pyabf。测试用 pytest，GUI 测试用 `QT_QPA_PLATFORM=offscreen`。

### 9.4 主视图叠加图层的实现方式（解决 12.3）

**读代码的结论**

- 主视图已经有"每次重绘按当前可见范围重新取数"的做法：`core/plot_decimation.py` 的 `DecimatedLine.draw()` 先 `refresh_for_view()` 再画。图层叠加照这个模式做。
- Spikes Detector 现在的做法是把全部事件一次交给 `ax.broken_barh()`（`event_detector.py`、`level_analyzer.py`），用 `ax.get_xaxis_transform()` 让区间不影响坐标范围。事件少时可行，但 Matplotlib 不按可见范围剔除，重绘耗时与区间总数成正比，放大后也不减少。
- 自动 Y 轴（`_visible_y_range`）只看 `ax.get_lines()`，集合类图元不影响它。
- 十字准星用 blit，背景在每次 `draw_event` 之后重新抓取；图层作为普通图元会包含在背景里，两者不冲突。

**实测**（2026-12-10；Linux 虚拟机，Agg 后端，Matplotlib 3.10.9，1200 × 600 像素；空子图重绘一次 9 ms。用户电脑上的绝对值会不同，比例可参考）

| 画法 | 区间总数 | 每次重绘多花的时间 |
|---|---|---|
| 全部交给一个 `broken_barh` | 1 000 | 约 4 ms |
| | 5 000 | 约 30 ms |
| | 20 000 | 约 90–105 ms |
| | 100 000 | 约 430 ms（放大到 1 s 窗口后仍是 430 ms） |
| 每个事件一个 `axvspan` | 1 000 | 约 45 ms（另加创建 210 ms） |
| | 5 000 | 约 250 ms（另加创建 1 s） |
| 只取可见范围、按像素列合并后再画 | 20 000 / 100 000 | 不到 1 ms |

实际规模：0072 是 993 个事件、1 394 个子事件、8 517 个拟合段；0071 是 3 320 个事件、5 962 个子事件、65 999 个拟合段。一个事件图层直接全画没有问题，但第 1 期要同时显示两次运行的多个图层，拟合段图层必须按可见范围处理。

**定下的做法**

1. 图层叠加放在重做后的 Spikes Detector 的 trace 视图上（2026-12-10 用户确认：工作台就是 Spikes Detector，主窗口不叠加图层，`DataVisualizer` 不改）。
2. 区间型图层：显示时把该图层的 `start_sample`、`end_sample`、类别编号读成三个数组放在内存里。自定义图元在 `draw()` 时取当前横轴范围 → 用 `searchsorted` 找出可见事件 → 可见数不超过 2 000 就逐个画矩形（一个集合图元），超过就先按像素列合并成"这一列有没有事件"再画。
3. 位置：每个显示中的区间型图层在子图顶部占一条横带（轴坐标，约 4% 高，自上而下排列，一个图层一种颜色），两次运行的同类图层上下相邻，便于对比。横带用 `ax.get_xaxis_transform()`，不影响坐标范围和自动 Y。图层的 `channel` 对应的子图没显示时，画在所有子图上。
4. 数组型图层：用现有的 `plot_line()` 画在它的 `channel` 对应的子图上（自带降采样）；该通道没显示就不画。
5. 采样点 → 横坐标一律用数据集的时间换算（4.1），不用内存数据的下标。主窗口做过滤波或正剪切时图层仍然对得上；做过"删除平移"之后隐藏全部图层（`displayed_data = resampled`）。

具体的颜色、图层列表面板、开关方式放在第 1 期的文档里定，由用户在程序里验收。

---

## 10. 现有的 alamethicin 分析流程（第 1 期的测试数据来源）

位置（外置硬盘）：

```text
/Volumes/T7/Experiment/12_squalene biphase coating trial/Nanolipid Tube-018/
  Pipette-02__Program 039__150 mM KCl+10 mM HEPES__DPhPC__Alamethicin 0.5 µM/
    Processed/alamethicin_event_analysis/            0070–0073 四个文件
    Processed/alamethicin_event_analysis_0045-0063/  另一批（代码是前者的超集）
```

- `README_说明.md`：方法、参数、每列含义。
- `code/`：`ala_detect.py`、`ala_steps.py`、`ala_stage1.py` … `ala_stage5.py`、`run_all.py`。
- `by_file/<编号>/`：`1_events`（事件、子事件、状态与去工频后的轨迹）、`2_features`、`3_steps`、`4_levels`、`5_classified`、`check_figures`。
- `summary/`：`all_events_classified.csv`（总表）等。

数据：LDA-Studio TDMS，50 kHz，5 kHz 四阶贝塞尔低通；0072 的正电压段为 +160 / +180 / +200 mV 各 30 s。

这套流程一次运行自然对应多个图层：电压段、基线、工频模板、事件、子事件、分段拟合、台阶标注、类别。它的局部运行有一个约束：基线和工频模板按整个 30 s 电压段估计，所以"只跑当前视图"实际是上游按整段计算并缓存，下游才按局部计算。

### 坐标换算（已核对，解决 12.4）

- CSV 里的 `start_s`、`end_s` 是**文件内的绝对时间**，等于 文件采样点 / 采样率：`ala_stage1.py` 写的是 `round((a2 + s) / fs, 6)`，`a2` 是电压段（已去掉开头 0.2 s）在原始文件里的起始采样点，`s`、`e` 是段内下标。
- 50 kHz 下一个采样点是 20 µs，保留 6 位小数没有损失，`start_sample = round(start_s × fs)` 是精确的。
- 结束位置不含末点（`ala_detect.runs()` 取的是掩码下降沿的下标），与左闭右开一致。
- `1_events/state.npz` 直接存了整数采样点：`epN_meta = [电压, a2, 段长, σ_fast, σ_slow, 电压跳变点]`，`epN_s` / `epN_e`（事件）、`epN_s2` / `epN_e2` / `epN_parent`（子事件）。**转换时以它为准**，CSV 的时间只用来核对。
- 核对结果：0070–0073 四个文件、15 个可用电压段，7 564 个事件和 12 111 个子事件，CSV 时间换算出的采样点与 `state.npz` 完全相等；事件之间没有重叠。
- `3_steps/steps.csv` 只有 `start_s` 和 `dur_ms`：`start_sample = round(start_s × fs)`，`end_sample = start_sample + round(dur_ms × fs / 1000)`。四个文件全部拟合段的这两个量都是整数个采样点（核对过）。拟合段向事件两侧各多拟合 25 个点，所以首尾的段会伸到事件之外（`inside` 列标明）。
- `epochs.csv` 的 `t_step_s`、`t_start_s` 只保留 4 位小数（0.1 ms = 5 个采样点），不保证精确；电压段的位置取 `state.npz`。被判为 unusable 的电压段（0071 的 240 mV）不在 `state.npz` 里，也没有事件，不导入。
- 这套流程的"采样点 ↔ 时间"没有考虑缺口。这四个文件的 `gaps_json` 为空，所以与 NPA 的时间轴一致；有缺口的文件要另行处理。
- 电压段是按命令通道（`Command/Voltage Command`）切的，不是按实测膜电压。电流换算用的是通道属性 `scale`（× 1000 → pA），在这些文件上与 NPA 的读法结果相同。

---

## 11. 分期与验收

| 期次 | 内容 | 验收 |
|---|---|---|
| 0 | 余下的只读核对；本文件第 4、5、6 节定稿 | 用户审过设计文档 |
| 1 | 分析库、导入器、本机接口、MCP 适配层（只读工具 + 推送）、新的 Spikes Detector（图层显示、Gallery 浏览；见第 1 期设计文档。原定的"内置检测并入"2026-12-11 取消：旧的 Threshold / CUSUM、台阶识别、手动标记留在旧窗口里原样不动，理由见第 1 期设计文档 7.9） | 0072 的现有结果和 AI 新写的一版同时显示在 NPA 里，可切换、可对比 |
| 2 | 事件检查器（含判定依据）、修正、审核区间、图层对比、局部重跑（见第 2 期设计文档 `2026-12-11-npa4-phase2-design.md`；代码 2026-12-11 写完，结果和验收清单见该文档 8.1–8.6。"局部重跑"这一期没有做成 NPA 里的功能：算法仍由 AI 在外部重新运行并推新一版，NPA 内部执行放在第 4 期） | 重跑后修正仍在；新运行给出与修正一致和不一致的清单 |
| 3 | 带出处的统计查询（分母、观察时长、排除项），可点回原始信号 | 待定 |
| 4 | 算法库、NPA 内部执行、单文件覆盖项、回归 | 待定 |
| 5 | 独立测试集、批量、多人标注 | 待定 |

第 3–5 期只定方向，具体内容等前两期用过之后再定。

工作方式：每一期先写文档，用户通过后再动代码；代码改在新分支上；非界面部分写 pytest 测试；界面效果由用户在程序里验收；提交和合并由用户决定。

---

## 12. 未决事项

第 0 步之后的状态：

1. ~~分析库文件的存放位置~~ —— **已确认**（2026-12-10）：`~/.npa/analysis/`，见 4.5。
2. ~~内容指纹的具体算法~~ —— **已解决**：整文件 SHA-256，见 4.2。
3. ~~主视图叠加图层的实现方式和性能~~ —— **已解决**：按可见范围取事件、过多时按像素列合并，见 9.4。
4. ~~现有分析结果 CSV 的坐标换算~~ —— **已解决**：CSV 是文件内绝对时间，换算精确；转换以 `state.npz` 的整数采样点为准，见第 10 节。
5. 版本号：分支上用 `4.0.0a1`（2026-12-10 用户确认）。是否给 `ac7353c` 打 NPA3 的收尾标签仍未定。（分支已建：`npa4`。）
6. 统计时"只用已审核数据"有选择偏差（用户优先看可疑处）；要用它出统计，审核区间必须随机或按规则抽取。
7. "2×L1" 是两个通道叠加还是独立状态、基线上升的来源等科学问题不属于本设计，但会影响类别体系。

第 0 步新提出的第 8–14 项（都是对草案的收窄或补充，没有改动第 2 节的规则），**用户已于 2026-12-10 确认按下面的写法执行**：

8. **第 1 期只登记 LDA TDMS**（`tdms-lda1`）。其他格式（旧 TDMS、H5、ABF、CSV）打开时照常显示，但没有指纹、不能挂图层。H5 的指纹和裁剪溯源一起放到后面做。
9. **`correction` 和 `review_region` 增加 `layer_kind` 字段**（4.3）：断言和审核针对的是哪一种图层（事件 / 子事件 / 拟合段）。
10. **第 1 期不做"加批注"工具**（6.3）：没有存放 AI 批注的对象。要做的话需要新增第八个对象，建议到第 2 期和修正界面一起定。
11. **交换格式第 1 期只支持 CSV**，不做 parquet（5.2）。
12. **按特征筛选和排序事件放到第 2 期**（6.2 的 `query_events` 第 1 期只按区间和类别筛选）。
13. **"按文件夹导出记录"放到第 2 期**（已在 2E 做完，格式 `npa-records/1`，见第 2 期设计文档 4.7 和 8.5）：第 1 期库里只有运行，都能从运行包重新导入；需要备份的是第 2 期才出现的修正和审核区间。第 11 节的分期表里原来没有写导出放在哪一期。
14. **NPA 不应 AI 的请求打开或切换文件**（6.2 的 `navigate` 只在已打开的文件内跳转）。
