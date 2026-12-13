# NPA 行为验收

按[安装说明](../README.md)准备 Python 3.13 环境。从干净的 Git 工作副本运行合成测试。下表的自动项列出测试文件和函数，参数化用例应覆盖全部参数。人工项需要用户在目标屏幕上操作，不能用离屏通过代替。

## 自动覆盖 · 加载与主窗口

| 准备条件 | 操作 | 预期结果 | 自动测试 |
|---|---|---|---|
| 含电流、电压、电导的普通 NPA H5 | 保留前两通道限制，重开 B7.4 及以后的结果 | 完整有效的通道清单按保存顺序全部载入，Info 说明已载入全部保存通道 | [test_release_channels.py](../tests/test_release_channels.py) · `test_reopen_saved_signals_in_recorded_order` |
| 带时间轴和多个信号的 TDMS、第三方 H5、CSV | 默认加载，再取消数量限制 | 保留时间轴，默认取前两个信号，取消限制后加载其余信号 | [test_channel_limit.py](../tests/test_channel_limit.py) · `test_tdms_loads_only_first_two_data_channels_plus_time_by_default`、`test_h5_keeps_time_and_first_two_data_channels`、`test_csv_keeps_time_and_first_two_data_columns` |
| 模拟多通道 ABF 读取器 | 默认加载，再读取全部 | 默认两通道，可读取全部。此项只验证适配层 | [test_channel_limit.py](../tests/test_channel_limit.py) · `test_abf_loads_only_first_two_channels_by_default` |
| LDA TDMS，含校准变化和采集间隙 | 加载并处理，再保存 H5 | 信号按样本区间校准，独立时钟的位移观测保留 | [test_lda_recording.py](../tests/test_lda_recording.py) · `test_piecewise_calibration_after_gap_and_optional_stage`、`test_hidden_stage_survives_processing_and_h5` |
| 灰度 OME-TIFF、RGB 位图和损坏图像 | 分别打开 | 支持的图像取得像素和可用元数据，损坏或缺失图像返回失败 | [test_image_loader.py](../tests/test_image_loader.py) · `test_load_ome_tiff_grayscale_and_metadata`、`test_load_rgb_png_jpg_bmp_and_exif_transpose`、`test_load_invalid_or_missing_image_returns_error` |
| 先加载有效记录 | 再打开空 CSV、不可读 CSV 或读到一半出错的 H5 | 失败不生成替代波形。空 CSV 在主窗口提示错误，保留原文件和显示数据 | [test_b7_provenance.py](../tests/test_b7_provenance.py) · `test_main_window_rejects_empty_csv`、`test_reject_unreadable_csv`、`test_h5_read_error_cannot_be_a_channel` |
| B7.8 两份只在中间样本不同的 H5、同内容改名副本 | 分别命名和标定，重开、查看工具和主图，再清除 | 自动 · 仅同内容共享名称和标定，通用名不污染配置，清除后恢复原始值 | [test_b78_ui.py](../tests/test_b78_ui.py) · `test_middle_diff`、`test_dialog_and_consumers`、`test_global_fallback` |
| B7.8 延迟核实，0.2 V，记录为 10 nA/V | 切换文件、手动编辑或先处理再等待保存、跳过等待、手动套用并另存 | 自动 · 晚到任务不覆盖编辑或其他文件，保存使用当时标定，套用后处理输入为 2 nA，重开及独立重放逐字节一致 | [test_b78_ui.py](../tests/test_b78_ui.py) · `test_late_result`、`test_overlap_save_apply_replay` |
| B7.8 核实期间编辑，0.2 V × 10 nA/V | 处理后分别等待核实或不等待直接保存 | 自动 · 两种方式都保存 2 nA、当前显示名和增益，状态栏保留成功提示，只有等待核实成功的文件带源指纹 | [test_b78_session.py](../tests/test_b78_session.py) · `test_save_during_file_check` |
| B7.8 已处理的文件，名称冲突或记录损坏、只读 | 重名后继续改增益、另存 H5、修正名称，或在记录不可写时标定 | 自动 · 保留当前会话和按名称记忆，不因冲突重跑处理。名称冲突挡住整次写入，磁盘 revision 不变。界面和 H5 都是 Sensor、5 pA/V、1 pA。保存提示列出未确认字段，改名后整组写入 | [test_b78_final.py](../tests/test_b78_final.py) · `test_back_to_back_edits`， [test_b78_session.py](../tests/test_b78_session.py) · `test_conflict_after_processing`、`test_store_failure_keeps_session` |
| B7.8 同步写入中继续编辑 | Sensor 和 4 pA/V 提交后只改名为 Probe，另测增益 4→5→4 | 自动 · 最终磁盘和重开结果均为 Probe、4 pA/V、0.8 pA，无过期冲突提示。后改回原值也需再次提交 | [test_b78_fields.py](../tests/test_b78_fields.py) · `test_replace_pending_name`、`test_new_generation` |
| B7.8 重名或记录损坏 | 改增益、修正名字、重开或修复记录后直接点 OK | 自动 · 未确认的增益随改名重试，取消不重试。最近一次写入失败时，普通重开先显示磁盘值，仍能找回未确认的编辑 | [test_b78_fields.py](../tests/test_b78_fields.py) · `test_rejected_name_holds_gain`、`test_retry_ok_only`、`test_retry_unchanged_name`、`test_retry_reopened_file` |
| B7.8 跨副本与清除 | 远端修改已确认或未确认的增益，另测写入中清除后再改名及离线清除 | 自动 · 已确认增益不重发，未确认增益以更高修订号写入。清除后只有新编辑生效，删除标记同步后仍有效 | [test_b78_fields.py](../tests/test_b78_fields.py) · `test_revision_priority`、`test_forget_pending` |
| B7.8 写入中切换前两通道限制 | 让成功或冲突结果在目标通道可见及隐藏时返回，另测替换同路径文件 | 自动 · 切回全部通道仍为 Manual、5 pA/V、1 pA。拒绝后可以改名，替换文件不继承手动编辑 | [test_b78_fields.py](../tests/test_b78_fields.py) · `test_reload_before_result` |
| B7.8 慢同步，两个文件含同名通道 | A 写入未完成时切到 B 编辑并分别另存。另测同步读写卡住时关窗 | 自动 · B 照常核实并读取本机记录。A 晚到的拒绝只在状态栏提示，切换文件后消失。约 5 秒后列出未确认文件，选等待可在完成后关闭。确认退出后进程结束，另一进程能读到本机最新合并值，已知冲突不污染记录 | [test_b78_session.py](../tests/test_b78_session.py) · `test_late_write_belongs_to_previous_file`、`test_close_with_blocked_sync`、`test_quit_exits_process_with_stalled_replica`、`test_quit_does_not_retry_known_conflict`，[test_b78_fields.py](../tests/test_b78_fields.py) · `test_lookup_and_close_files` |
| B7.8 核实前的编辑 | 关窗选退出或取消，再单测切换到另一文件 | 自动 · 询问点名文件和字段。取消后继续核实并写入，确认退出不使用未核实的身份写盘。换文件不阻断，Info 和状态栏说明草稿丢失原因 | [test_b78_effective.py](../tests/test_b78_effective.py) · `test_leave_unverified_draft` |
| B7.8 在途改名、标定或清除 | 直接重开、经 B 重开 A 或字节相同副本。另测 Forget 和 Forget 后只改名 | 自动 · 写入前后界面及 H5 均为 Probe、4 pA/V、0.8 pA，完成前不声称已记住。清除后样本为 0.2、没有增益，仅保留后来设置的名称 | [test_b78_effective.py](../tests/test_b78_effective.py) · `test_same_identity_in_flight` |
| B7.8 重开与拒绝的顺序 | 先重开再收到首次拒绝，或被拒后改增益再重开 | 自动 · 已叠加时收到拒绝，只提示并提供改名入口，界面不回滚，已经写出的 H5 保持不变。已有拒绝时整份不叠加，普通重开显示磁盘值，对话框预填未确认字段，修正后可重试 | [test_b78_effective.py](../tests/test_b78_effective.py) · `test_first_refusal_after_reopen`、`test_reopen_already_rejected_file` |
| B7.8 迟到的合并结果 | 初次同步、本文件或另一文件的写入带回远端修改。另测保存中、对话框打开时和远端清除 | 自动 · 未干预时自动校正。编辑、处理或撤销过时只提示差异，手动 Apply 后才改动。保存期间使用同一份名称和数据，结束后再校正 | [test_b78_effective.py](../tests/test_b78_effective.py) · `test_late_replica_correction`、`test_replace_applied_record` |
| B7.8 Apply 和退出 | 在途和被拒时分别点 Apply。重开写入卡住的文件或取消改名后关窗 | 自动 · 在途 Apply 使用叠加值并提升修订号。被拒时确认列出会丢弃的字段，取消保留编辑，确认恢复磁盘值。无正在执行的写入时立即询问，仍在写时约 5 秒后询问 | [test_b78_effective.py](../tests/test_b78_effective.py) · `test_apply_during_write`、`test_apply_discards_rejected_fields`、`test_close_rejected_idle`、`test_stalled_same_file_close` |
| B7.8 切换前两通道限制 | 叠加在途值后重载，或已确认的手动修改与远端更新冲突后重载，另测只改一项 | 自动 · 保留当前名称和标定，不丢未改的另一项。远端差异可手动 Apply，提示只列实际会覆盖的字段 | [test_b78_effective.py](../tests/test_b78_effective.py) · `test_limit_reload_of_inflight_overlay`、`test_confirmed_edit_survives_late_replica_and_reload`、`test_limit_reload_keeps_other_applied_fields` |
| B7.8 两个临时记录目录 | 分别修改，断开同步后清除，再连接并重启 | 自动 · 历史合并去重，清除的通道不复活，其余通道保留 | [test_b78_records.py](../tests/test_b78_records.py) · `test_sync_offline_forget` |
| B7.6 原始 0.2 V | 在 View → Channel Calibration… 设 10 nA/V，切换通道限制，再保存、重开并重放 | 物理值 = 原始值 × gain，显示 2 nA。gain = 1 等同只标单位，无处理时原始文件不能保存。通用名和冲突标定不套用到其他内容的文件 | [test_b76_calibration.py](../tests/test_b76_calibration.py) · `test_consumers`、`test_limit_reload_preserves_calibration`、`test_local_reload_round_trip`、`test_generations` |
| 旧配置与多步预设 | 分别用恒压、通道或通道均值计算电导，切换量纲并测试复制图像 | 通道或通道均值使用非 1 旧除数时整组拒绝应用预设，保留原结果。恒压忽略旧除数。量纲不匹配须重新选通道。Copy Figure 忽略旧独立倍率。新版保留共享旧键，同值确认后不再提示 | [test_b76_calibration.py](../tests/test_b76_calibration.py) · `test_whole_preset_rejected`、`test_presets`、`test_cross_quantity_live_edit`、`test_copy_figure_legacy_scale_ignored`、`test_legacy_gain_notice` |
| 普通 H5、TDMS 和无单位信号 | 补单位、换文件、清除记忆、选择冲突单位并另存 | NPA 文件单位优先，冲突选择限当前文件，读回保留来源和数值，普通 TDMS 的采集电压仅作原始单位提示 | [test_b73_units.py](../tests/test_b73_units.py) · `test_memory_and_roundtrip`、`test_conflict_and_legacy`、`test_conflict_is_local_and_saved_unit_is_explained`、`test_saved_user_unit_is_locked`、`test_ordinary_tdms_ignores_acquisition_units`、`test_gui_save_after_replay` |
| 通用名与普通通道混合，另有历史配置 | 补单位后换文件，另存单列数组 | 通用名只对当前文件生效，换文件重新提示，普通名称沿用，单列 H5 保留标注 | [test_b73_review.py](../tests/test_b73_review.py) · `test_generic_units_only_apply_to_open_file`、`test_generic_ignores_old_preference_and_saves_vector` |
| 第三方和 LDA H5，默认只载入前 2 个数据通道，可在 View 页关闭限制 | 处理后同名保存，分别取消、确认，另试全部载入或覆盖其他文件 | 仅部分载入且覆盖源文件时列出将删除的通道，超过 5 个显示前 5 个和总数。仅列出待删除通道时默认 No，其余确认框沿用原默认按钮。取消后原件逐字节不变，确认后未载入通道已删除，已处理数组和 LDA 位置数据一致 | [test_b73_save.py](../tests/test_b73_save.py) · `test_overwrite_prompt_and_result`、`test_overwrite_prompt_scope` |
| 只读文件、只读目录、权限位和符号链接 | 确认覆盖，模拟根属性被篡改、带路径的底层异常，另测不同 umask 下新建文件 | 只读或核验失败时原件不变，无路径泄漏。新文件使用系统默认权限，覆盖保留权限位，符号链接指向的真实文件得到更新 | [test_b73_save.py](../tests/test_b73_save.py) · `test_read_only_target_in_ui`、`test_read_only_folder_is_private`、`test_new_file_mode`、`test_existing_mode_and_symlink`、`test_root_attribute_mismatch`、`test_untrusted_exception_message_is_private` |
| 新建与覆盖 H5 | 第二个数据集写入失败、读回内容或单位不符、替换失败，另测含 NaN 的正常保存 | 先写同目录临时文件并读回再替换。失败返回 Save error，原件不变，无新目标和临时文件残留 | [test_b73_save.py](../tests/test_b73_save.py) · `test_midwrite_failure_in_ui`、`test_failed_save_never_publishes`、`test_new_file_readback_before_replace` |
| 多级分组、CH1、Unnamed: 1、带自定义标签与无单位通道 | 按末段匹配通用名，载入纯标签与混合文件，从菜单补单位 | 自定义标签不触发提示，混合文件只提示真正缺单位的通道，菜单可补单位 | [test_b73_save.py](../tests/test_b73_save.py) · `test_generic_channel_leaf`、`test_custom_tag_banner_and_menu` |
| 打开已处理 H5 | 再做低通，同名保存，依次取消和确认覆盖 | 取消后原数组不变，确认后重读得到滤波数组和用户单位 | [test_b73_review.py](../tests/test_b73_review.py) · `test_overwrite_open_processed_h5` |
| 含 `(raw)`、`(na)`、带分组的时间通道及 H5 冲突记录 | 重载、直接确认列表外记忆、清除、解决或保留冲突后连续另存两次 | 普通括号可补单位，分组时间通道仍可选。直接确认保留记忆，只有明确清除才移除。未解决冲突保留原证据，已解决按用户选择读回 | [test_b73_review.py](../tests/test_b73_review.py) · `test_non_unit_suffix_can_be_annotated`、`test_unlisted_unit_survives_accept`、`test_grouped_time_remains_available`、`test_conflict_survives_save_until_resolved` |
| 有效全零记录 | 分别读普通与示波器 CSV、H5、TDMS、模拟 ABF | 保留原零波形，不因振幅为零拒绝文件 | [test_b7_provenance.py](../tests/test_b7_provenance.py) · `test_zero_waveform_is_valid` |
| 同名通道、两种文件格式 | 在 View 改选择，先不 Apply，再 Apply 并切换格式 | 只有 Apply 改变显示和保存偏好。返回原格式后恢复选择 | [test_b4_navigation.py](../tests/test_b4_navigation.py) · `test_channels_only_applied_and_saved_on_apply` |
| 正式标签与 HEAD 一致，被跟踪文件无改动 | 分别用轻量标签、附注标签和分离头工作树启动，保留未跟踪文件 | 右下角显示 `NPA v4.1.0`，无警示色。Help → About 显示 `Version 4.1.0 · v4.1.0 · B9.0` | [test_version_info.py](../tests/test_version_info.py) · `test_matching_tag_ignores_untracked_files`、`test_detached_worktree` |
| 无标签、版本不符或标签后新提交 | 在任意分支启动，触发状态消息并查看 About | 警示色 `NPA v4.1.0-dev · 1a2b3c4`，短提交号与 HEAD 一致。About 显示 `Version 4.1.0-dev · 1a2b3c4 · B9.0`，启动只探测一次 | [test_b1_channel.py](../tests/test_b1_channel.py) · `test_startup_channel_text_color_and_single_detection` |
| 标签上有被跟踪文件改动 | 分别在暂存前后启动 | 警示色 `NPA v4.1.0-dev · 1a2b3c4 · modified` | [test_version_info.py](../tests/test_version_info.py) · `test_modified_tag` |
| 无 Git、无 `.git` 或探测失败 | 查看右下角与 About | 警示色 `NPA v4.1.0-dev · unverified`，About 中提交号为 `unverified` | [test_version_info.py](../tests/test_version_info.py) · `test_git_failure`、`test_unpacked_release_ignores_enclosing_repository` |
| 主窗口初始化在建好菜单栏后中断 | 关闭窗口 | 关闭事件被接受，不抛异常。更早阶段中断的情况未覆盖 | [test_main_window_init.py](../tests/test_main_window_init.py) · `test_close_after_menu_setup_interrupted` |

## 自动覆盖 · 处理、撤销与保存

| 准备条件 | 操作 | 预期结果 | 自动测试 |
|---|---|---|---|
| 可裁切的时序信号 | 依次 Apply Trim、Low-pass，删除首步，再 Undo 和 Clear | 后续步骤从源数据重放，清空后原数组未改动 | [test_process_ui.py](../tests/test_process_ui.py) · `test_remove_replays_successors_undo_clear_and_stale` |
| 带 Time 通道的等间隔时序文件 | 选择中间区间，执行 Trim → Delete & Shift，放大拼接处并与原曲线对照 | 保留的数据值原样不变，时间不重复、严格递增，拼接处仍相隔一个采样周期 | [test_trim.py](../tests/test_trim.py) · `test_delete_keeps_signal_samples` |
| 已提交至少一步 | 预览后取消、输入非法参数或删除被依赖的步骤 | 取消及失败保留上次有效结果。接受预览只增加一步 | [test_process_ui.py](../tests/test_process_ui.py) · `test_preview_compares_to_current_result_and_accepts_one_step`、`test_closed_preview_releases_both_waveforms`、`test_invalid_apply_keeps_last_commit`、`test_cannot_remove_step_needed_by_successor` |
| 多步处理结果 | 保存预设和 H5，撤销，再换文件 | 预设可恢复整链，H5 仍是保存时的最终数组，换文件后旧步骤清空 | [test_process_ui.py](../tests/test_process_ui.py) · `test_preset_round_trip_replace_delete`、`test_save_final_result_survives_undo_then_file_change` |
| 主窗口加载后暂停第一次散列 | 处理数据、换文件或关闭窗口 | 先显示，处理不受阻。旧任务完成后不写回原处理器或新处理器，无关闭异常 | [test_b74_provenance.py](../tests/test_b74_provenance.py) · `test_display_and_processing_before_hash`、`test_discard_verification` |
| 显示后、第一次散列前等长改写并恢复时间戳 | 模拟 stat 信息不变，改变一个样本的零符号位 | 重读逐字节核对失败，不记录新文件的指纹 | [test_b74_provenance.py](../tests/test_b74_provenance.py) · `test_new_content_before_first_hash_is_not_original` |
| 指纹待定时保存 | 分别等待成功、取消等待、模拟核对失败，另测打开损坏文件后保存原文件 | 打开失败不影响原核对，等待成功后写入已确认指纹。取消等待或核对失败仍保存数据，写空指纹及原因，状态栏提示无法重放核验。取消等待后再保存可使用核对结果 | [test_b74_provenance.py](../tests/test_b74_provenance.py) · `test_save_while_verifying` |
| 模拟不同物理内存，计入时间轴和 LDA 位移 | 载入数组占比低于、等于和超过 20%，另存后重开再保存 | 不超过阈值时正常核对。超过时跳过核对，无等待框，保存不记录指纹，父链保留原因。状态栏提示无法重放核验，磁盘重放明确拒绝 | [test_b74_provenance.py](../tests/test_b74_provenance.py) · `test_verification_within_memory_limit`、`test_memory_limit_includes_lda_positions`、`test_large_recording_parent_and_replay` |
| 源文件超过两个散列块 | 比较标准库摘要，另测读完首块时取消 | SHA-256 一致，两次散列都接收任务取消信号，取消后不再读下一块 | [test_b74_provenance.py](../tests/test_b74_provenance.py) · `test_chunked_fingerprint`、`test_both_hash_passes_use_worker_cancellation` |
| 部分载入 H5，低通、裁切、基线、智能填补后撤销最后追加的高通 | 修改采样率后保存，重开并计算电导，再保存 | 后台计算指纹。两代按各自记录重放逐位一致，上一代记录完整，步骤没有本机路径 | [test_b74_provenance.py](../tests/test_b74_provenance.py) · `test_undo_and_parent_replay` |
| 记录损坏、版本未知，或计算指纹前源文件被删除或更换 | 加载或保存 | 无效记录只产生脱敏警告，不继承历史。无法核实指纹时仍可保存，指纹为空并有原因 | [test_b74_provenance.py](../tests/test_b74_provenance.py) · `test_bad_record_still_loads`、`test_missing_or_changed_source` |
| 加载 A 期间请求 B，载入后替换同一路径文件，另测覆盖后再次保存 | 分别核对各次结果的源指纹、父记录 | 忙碌时拒绝新请求，重试后 B 只关联 B。保存只引用加载时的输入，磁盘重放拒绝不匹配的原件 | [test_b74_provenance.py](../tests/test_b74_provenance.py) · `test_busy_load_fingerprint_isolation`、`test_source_replacement_and_repeat_overwrite` |
| 多级历史中含 Windows 和 POSIX 路径 | 另存并模拟替换失败 | 父链每级只保留文件名，参数、根属性、错误提示和日志均不泄露上游目录 | [test_b74_provenance.py](../tests/test_b74_provenance.py) · `test_scrub_all_generations` |
| 部分通道，用户补 pA 和 V，修改采样率并计算电导 | 分别保留和移除原电流，在新配置目录的独立进程重放 | 仅凭原件和结果文件还原输入通道数、采样率及换算系数，逐位相同 | [test_b74_provenance.py](../tests/test_b74_provenance.py) · `test_clean_process_replay` |
| H5、CSV 解析期间等长原地改写并恢复修改时间，另测只读调用 | 模拟修改前后 stat 不变，比较显式核对与默认读取 | 内容不同时指纹为空并记录原因，默认加载不计算指纹 | [test_b74_provenance.py](../tests/test_b74_provenance.py) · `test_same_size_rewrite_during_load`、`test_default_loader_skips_hash` |
| 普通波形及 LDA 位移含正负零和不同位型的 NaN | 正常保存并重放，再分别改动临时文件或结果中的零符号位、NaN 位型 | 正常写入保留原字节。临时文件不符则保留原件，结果不符时两个重放入口均拒绝 | [test_b741_byte_verification.py](../tests/test_b741_byte_verification.py) · `test_exact_save_and_replay`、`test_readback_rejects_changed_bits`、`test_replay_rejects_changed_bits` |
| 通道名含冒号、分组、反斜杠或点，LDA 位移含 NaN | 保存后重放，再篡改波形或位移 | 保留完整通道参数。正常数据逐位一致，篡改后重放失败 | [test_b74_provenance.py](../tests/test_b74_provenance.py) · `test_exact_channel_and_tampered_waveform`、`test_replay_checks_lda_stage_including_nan` |
| 独立调用保存，步骤省略或为空，含谐波拟合、陷波、非有限数或不可序列化对象 | 保存并读回步骤和结果 | 区分未知和空链，能表示的参数可还原，部分记录失败仍保留波形并标明异常类型 | [test_b74_provenance.py](../tests/test_b74_provenance.py) · `test_unknown_steps_distinct_from_no_processing`、`test_extended_operations_roundtrip`、`test_partial_serialization_keeps_data` |
| 普通与 LDA 记录 | 裁切、低通、保存，用 h5py 读回 | 数组、来源、时间戳、采样率和通道名可核对。两者都记录步骤、NPA 版本、源文件名与指纹，普通 H5 保留单位及来源，LDA 原读取器可读 | [test_b7_provenance.py](../tests/test_b7_provenance.py) · `test_saved_metadata` |

## 自动覆盖 · 分析窗口

| 准备条件 | 操作 | 预期结果 | 自动测试 |
|---|---|---|---|
| View 仅显示部分已读通道 | 打开 Histogram、PSD、Curve Fit，切换工具通道 | 默认优先可见通道，其他已读通道仍可选。View 不变，State Label 跟随 Histogram | [test_b3_context.py](../tests/test_b3_context.py) · `test_all_channels_with_view_defaults` |
| 分析窗口已打开 | 改采样率、Dismiss、换文件、Refresh，另试 Apply 和 Undo | 变化时保留旧快照并提示。Dismiss 不替换数据，Refresh 更新来源、通道和采样率。State Label 清旧解码 | [test_b3_context.py](../tests/test_b3_context.py) · `test_banner_dismiss_and_refresh`、`test_replay_and_undo_notify`、`test_refresh_reselects_from_view` |
| PSD 已 Keep 或 I–V 已固定曲线 | 换文件后刷新 | 旧比较项、来源名和选择状态保留，当前分析被替换。关闭 PSD 再打开无旧曲线 | [test_b3_context.py](../tests/test_b3_context.py) · `test_psd_refresh_preserves_comparisons_and_replaces_result`、`test_curve_refresh_preserves_selected_fits_and_sources` |
| 已选 Current，另有 Leak (pA) 和两个未标注电流通道 | 重载、手选 μA 后往返切换、计算、导出 CSV，另试编辑导出图单位 | Curve Fit 和 Process 保留通道选择，未知单位保留手选值。拟合、电导数组与 CSV 对应原通道，可单独修改导出图的物理量和单位 | [test_b73_review.py](../tests/test_b73_review.py) · `test_fit_keeps_saved_channels`、`test_conductance_keeps_saved_channels`、`test_unknown_switch_keeps_manual_unit`、`test_fit_results_and_csv`、`test_conductance_results_and_csv`、`test_figure_units_are_editable_per_figure` |
| 自定义后缀和带 µV 标注的电压 | 比较相同与不同标签，补 pA 或读取 H5 属性，再计算微伏输入的电导 | 标签只按原文匹配，标注后 PSD 峰值比为 1，属性不冲突。Process 电压系数为 10⁻⁶，得到 2 nS | [test_b73_review.py](../tests/test_b73_review.py) · `test_custom_label_is_only_for_comparison`、`test_equal_custom_labels_are_specified`、`test_process_voltage_microvolts` |
| 同一信号以 nA 和无单位的千倍数值存储 | 补 pA，Refresh，再手改单位，右键导出保留谱 | PSD 峰值比 1，改为 nA 后为 10⁶；双侧缺单位提示。拟合和电导为 2 nS，固定结果按原单位导出，图轴同步标注 | [test_b73_units.py](../tests/test_b73_units.py) · `test_keep_refresh`、`test_unspecified`、`test_fit`、`test_process_and_export`、`test_histogram_state_refresh`、`test_snapshot_exports_survive_relabel`、`test_anonymous_channel_roles_and_stale_style` |
| 同量纲不同单位、异量纲或缺单位的 PSD | 对比绝对谱，再切 Normalize to peak | 同量纲按系数平方换算后再转 dB。异量纲或单侧缺单位时旧谱置灰隐藏，归一化可比较形状。两侧均缺单位时提示并按原值叠加 | [test_b3_comparison_units.py](../tests/test_b3_comparison_units.py) · `test_psd_converts_power_before_display`、`test_incompatible_psd_hidden_until_normalized`、`test_matching_unspecified_or_custom_units_overlay_as_is` |
| Histogram 已有可见游标 | 近线普通左拖，再按 Shift 左拖。切到拟合区选峰 | 普通近线拖动移动游标，Shift 优先选区。拟合区 Shift 选峰，同一拟合可在两视图查看和删除 | [test_b2_interactions.py](../tests/test_b2_interactions.py) · `test_histogram_cursor_priority`、`test_histogram_fit_selection_requires_shift`、`test_histogram_side_fit_and_analysis_share_table_and_deletion` |
| 两平台合成记录，Histogram 已打开 | 改 bins、开关 KDE、Log X/Log Y；添加、选择、删除游标；拟合后导入 State Label 并导出 | 直方图计数与边界不变，KDE 唯一且数值有限；游标编号、颜色、面板与两视图一致；HMM 路径与导出一致 | [test_b6_histogram.py](../tests/test_b6_histogram.py) · `test_bins_kde_and_log_redraw_preserve_counts`、`test_cursor_list_selection_visibility_and_delete`、`test_fit_import_hmm_overlay_and_export` |
| Histogram 已有拟合 | 将选区终点设为文件末尾（End、Position、Size、拖选四个入口），或超出总时长 | 高亮正常更新并清除旧拟合，选区包含最后一个采样点，超出部分截断到末尾 | [test_b6_histogram.py](../tests/test_b6_histogram.py) · `test_region_end_updates_highlight_and_clears_fits`、`test_region_end_includes_last_sample_from_controls` |
| Histogram 有多个游标 | 删除其中一个或批量删除后再添加；删掉最后一个游标 | 编号不重复，颜色与选中状态跟随正确的游标；删空时面板立即清空 | [test_b6_histogram.py](../tests/test_b6_histogram.py) · `test_cursor_delete_add_keeps_ids_colors_and_selection_together`、`test_cursor_batch_delete_uses_original_ids_and_keeps_custom_color`、`test_cursor_delete_last_refreshes_without_another_action` |
| Histogram 已有游标 | 选中、隐藏后移动、再显示游标，拖动时局部重绘 | 两个坐标轴上的游标线同步更新位置、颜色、选中样式和可见性；拖动时走局部重绘 | [test_b6_histogram.py](../tests/test_b6_histogram.py) · `test_cursor_artists_and_blit_on_both_axes` |
| Histogram 已打开，外部监听绘图信号 | 重复连接绘图信号，再在拟合区选峰 | 外部监听仍各收到一次信号；拟合区选峰只增加拟合，不触发主图选区 | [test_b6_histogram.py](../tests/test_b6_histogram.py) · `test_plot_reconnect_preserves_listeners_and_separates_fit_ranges` |
| Histogram 添加游标时绘图出错 | 添加游标 | 添加失败但不卡在更新状态；日志写明错误类型和出错函数，不含文件路径 | [test_b6_histogram.py](../tests/test_b6_histogram.py) · `test_cursor_failure_logs_code_location_without_private_values` |
| 合成高斯峰 | 覆盖峰区拟合 | 峰高、均值与标准差误差落在计数统计和有限箱宽所给范围内 | [test_b7_known_answer.py](../tests/test_b7_known_answer.py) · `test_histogram_gaussian` |
| 已知频率与振幅的正弦和白噪声 | 计算 PSD，积分并核对频带 RMS | 峰频正确，正弦总功率为幅度平方的一半，白噪声谱密度和频带读数符合测试容差 | [test_b7_known_answer.py](../tests/test_b7_known_answer.py) · `test_default_welch_sine`、`test_default_welch_white_floor`，另见 [test_psd.py](../tests/test_psd.py) · `test_sine_power_and_parseval` |
| 线性 I–V，V/mV 与 nA/pA/μA 六组输入 | 拟合、复制、固定曲线，换单位叠图并导出 | G 用 nS，截距用所选电流单位。虚线按当前轴换算。CSV 为各自输入单位的电压和电流 | [test_b7_known_answer.py](../tests/test_b7_known_answer.py) · `test_iv_units`、`test_iv_display_copy_and_export`，另见 [test_b3_comparison_units.py](../tests/test_b3_comparison_units.py) · `test_iv_overlay_uses_current_then_first_selected_scales` |
| B7.5 孔径（默认 Perry 2016），κ = 10.5 S/m、θ = 5° | 拟合 1 nS 和 −2 nS 的 I–V，复制报告，另测零和非有限电导 | 1 GΩ 对应 0.7406283138 nm，界面显示 0.74 nm，报告标注估算及适用条件。负电导保留 G、R 负号，可复制报告，直径和半径为 `n/a`。非有限电导显示 `n/a`，禁用复制且无报告，零电导仍提示电阻未定义 | [test_b7_known_answer.py](../tests/test_b7_known_answer.py) · `test_pore_known_answer`、`test_pore_documented_units`、`test_pore_round_trip`、`test_pore_fit_report` |
| Curve Fit 孔径模型，R = 1 GΩ、κ = 10.5 S/m、内半锥角 θ = 5° | 从默认 Perry 2016 切到 Empirical (small pores)，分别固定曲线，重开窗口，另测负、零和非有限电导 | 两式分别得 0.7406283138 和 1.3860185324 nm（相对误差 ≤ 1e−9）。无需重新拟合，显示从 0.74 变为 1.39 nm，公式、提示和报告同步，固定报告保留各自模型，重开仍为经验式。两模型的异常电导处理同上 | [test_b7_known_answer.py](../tests/test_b7_known_answer.py) · `test_pore_known_answer`、`test_pore_angle_label`、`test_pore_fit_report`、`test_pore_model_switch_and_persistence` |
| 已加载 LDA TDMS 或普通 CSV | 从主窗口打开 Spikes | LDA TDMS 路由到工作台，包括处理后视图。普通 CSV 路由到 Classic | [test_b4_navigation.py](../tests/test_b4_navigation.py) · `test_spikes_routing_stays_file_based` |

## 人工检查 · 每个候选版本单独记录

| 准备条件 | 操作 | 预期结果 |
|---|---|---|
| 人工 · 两台设备与同一个同步目录，使用合成 H5 副本 | 两边选择 Records Sync Folder，在一台编辑后等待云盘同步，在另一台重启并打开副本 | Info 核实后显示相同名称和标定，View、主图和导出图显示一致，Clear Records Sync Folder 后不再同步 |
| 真屏，同一组 nA 与未标注 pA 的信号和 2 nS 线性 I–V | 先保留 nA 谱和拟合，再从提示条补 pA，Refresh，在 View → Channel Calibration… 复查，试选 (none) 并打开单位冲突和通用名样例 | 提示条不挡操作，NPA 文件单位只读，第三方 H5 的原始单位可标定，用户来源可见，清除后再次提示，冲突两种来源均可读，通用名注明仅限本文件。两谱重合，拟合自动选 pA 并显示 2 nS，手改 nA 后出现单位提示和 2000 nS |
| 真屏、外接鼠标或触控板、Histogram 可见游标 | 在不同缩放比例和窗口尺寸下拖动，Shift 选区、右拖缩放、双击复位 | 不抢焦点、不误移动游标，能复位，标签与手势提示可读 |
| 两份合成记录、并排打开分析窗口 | 切换文件并检查来源、横幅和 Refresh，调整窗口大小 | 用户能区分当前数据与旧快照，按钮、比较项和图轴不被截断 |
| 含已知频率信号的 PSD，另有一条 I–V 拟合 | Shift 拖频带，复制 Curve Fit 结果到文本编辑器 | 频带和 RMS 单位可读，粘贴文本与屏幕 G 值及 nS 单位一致 |
| 目标桌面的候选构建 | 从实际入口启动，查看状态栏右下角和 Help → About，再试载有效记录和坏文件 | 状态栏符合上方标签与改动规则，About 的版本、提交或标签和期号均与候选记录一致。错误提示可读，原图仍可操作，退出无残留对话框 |

记录候选提交、系统、显示比例、通过项与偏差。发布前还需执行[发布清单](RELEASE.md)中的真实数据复跑和独立审查。

## 用户验收记录

| 日期 | 版本与提交 | 环境 | 结论 |
|---|---|---|---|
| 2026-12-13 | 4.0.0rc1 候选，`12cd40c` | macOS，真屏，用户日常使用环境 | 用户实际使用并测试后确认可以定版，未发现问题。以实际使用代替逐条勾选上方人工检查表。未在真实工作中使用：Spikes 工作台 AI 功能（AI link / MCP 协作），列为跟进验证项。 |
