# npa-results/1 示例事件

对应 `contracts/NPA_RESULT_EVENTS.md`（定稿，2026-12-13）。路径、哈希、提交号均为虚构。`id` 与 `session_id` 是合法的 UUID4 十六进制（由固定种子生成，重新生成结果不变），每个文件各用一个会话 ID。实际事件文件按会话命名为 `npa-<session_id>.jsonl`；这里按场景命名，便于读取方测试。

| 文件 | 覆盖内容 |
|---|---|
| `capabilities.json` | `npa_integration.py capabilities` 的输出示例，4.1.0 时 `spikes_classic` 为空 |
| `session-first-generation.jsonl` | 会话边界；原始 TDMS 载入、两步处理、撤销一步、第一代 H5 保存（`origin.rel`、`origin.path` 由第一代给出） |
| `session-second-generation-and-exports.jsonl` | 重开第一代 H5（`input_save_id` 指向第一代保存，`origin` 原样继承）；第二代 H5 `overwrote=true`；Histogram 导出含目录输出且 `complete=false`；State Label；PSD（NPY 与 metadata）；两条 I–V 曲线写同一文件（第二条 `overwrote=false`，来源不同）；图导出到 `--start-dir` 之外（`rel=null`）；工作台三类事件（保存版本无输出） |
| `spikes-classic-step2.jsonl` | 经典 Spikes 三类事件，4.1.0 不产生，第二步落地后才有 |
| `edge-truncated-last-line.jsonl` | 末行没有换行且不完整，读取方应忽略该行 |
| `edge-unknown-fields-and-types.jsonl` | 未知字段、未知事件类型与模块，以及与第一行完全相同的重复行（按 `id` 去重） |

NPA 测试目录中的副本注明来源：本目录，生成于 2026-12-13，对应规格定稿版。
