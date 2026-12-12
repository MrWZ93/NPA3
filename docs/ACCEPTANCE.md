# NPA 行为验收

按[安装说明](../README.md)准备 Python 3.13 环境。从干净的 Git 工作副本运行合成测试。下表的自动项列出测试文件和函数，参数化用例应覆盖全部参数。人工项需要用户在目标屏幕上操作，不能用离屏通过代替。

## 自动覆盖 · 加载与主窗口

| 准备条件 | 操作 | 预期结果 | 自动测试 |
|---|---|---|---|
| 带时间轴和多个信号的 TDMS、H5、CSV | 默认加载，再取消数量限制 | 保留时间轴，默认取前两个信号，取消限制后加载其余信号 | [test_channel_limit.py](../tests/test_channel_limit.py) · `test_tdms_loads_only_first_two_data_channels_plus_time_by_default`、`test_h5_keeps_time_and_first_two_data_channels`、`test_csv_keeps_time_and_first_two_data_columns` |
| 模拟多通道 ABF 读取器 | 默认加载，再读取全部 | 默认两通道，可读取全部。此项只验证适配层 | [test_channel_limit.py](../tests/test_channel_limit.py) · `test_abf_loads_only_first_two_channels_by_default` |
| LDA TDMS，含校准变化和采集间隙 | 加载并处理，再保存 H5 | 信号按样本区间校准，独立时钟的位移观测保留 | [test_lda_recording.py](../tests/test_lda_recording.py) · `test_piecewise_calibration_after_gap_and_optional_stage`、`test_hidden_stage_survives_processing_and_h5` |
| 灰度 OME-TIFF、RGB 位图和损坏图像 | 分别打开 | 支持的图像取得像素和可用元数据，损坏或缺失图像返回失败 | [test_image_loader.py](../tests/test_image_loader.py) · `test_load_ome_tiff_grayscale_and_metadata`、`test_load_rgb_png_jpg_bmp_and_exif_transpose`、`test_load_invalid_or_missing_image_returns_error` |
| 先加载有效记录 | 再打开空 CSV、不可读 CSV 或读到一半出错的 H5 | 失败不生成替代波形。空 CSV 在主窗口提示错误，保留原文件和显示数据 | [test_b7_provenance.py](../tests/test_b7_provenance.py) · `test_main_window_rejects_empty_csv`、`test_reject_unreadable_csv`、`test_h5_read_error_cannot_be_a_channel` |
| 有效全零记录 | 分别读普通与示波器 CSV、H5、TDMS、模拟 ABF | 保留原零波形，不因振幅为零拒绝文件 | [test_b7_provenance.py](../tests/test_b7_provenance.py) · `test_zero_waveform_is_valid` |
| 同名通道、两种文件格式 | 在 View 改选择，先不 Apply，再 Apply 并切换格式 | 只有 Apply 改变显示和保存偏好。返回原格式后恢复选择 | [test_b4_navigation.py](../tests/test_b4_navigation.py) · `test_channels_only_applied_and_saved_on_apply` |
| 已识别 stable、其他分支或无法识别分支 | 启动，观察状态栏右下角 | 依次显示 NPA v版本 · Stable 期号、Test 期号或仅期号后缀。启动探测一次 | [test_b1_channel.py](../tests/test_b1_channel.py) · `test_startup_channel_text_color_and_single_detection`、`test_app_stage_constant_exists_and_has_phase_format` |
| 主窗口初始化在建好菜单栏后中断 | 关闭窗口 | 关闭事件被接受，不抛异常。更早阶段中断的情况未覆盖 | [test_main_window_init.py](../tests/test_main_window_init.py) · `test_close_after_menu_setup_interrupted` |

## 自动覆盖 · 处理、撤销与保存

| 准备条件 | 操作 | 预期结果 | 自动测试 |
|---|---|---|---|
| 可裁切的时序信号 | 依次 Apply Trim、Low-pass，删除首步，再 Undo 和 Clear | 后续步骤从源数据重放，清空后原数组未改动 | [test_process_ui.py](../tests/test_process_ui.py) · `test_remove_replays_successors_undo_clear_and_stale` |
| 已提交至少一步 | 预览后取消、输入非法参数或删除被依赖的步骤 | 取消及失败保留上次有效结果。接受预览只增加一步 | [test_process_ui.py](../tests/test_process_ui.py) · `test_preview_compares_to_current_result_and_accepts_one_step`、`test_closed_preview_releases_both_waveforms`、`test_invalid_apply_keeps_last_commit`、`test_cannot_remove_step_needed_by_successor` |
| 多步处理结果 | 保存预设和 H5，撤销，再换文件 | 预设可恢复整链，H5 仍是保存时的最终数组，换文件后旧步骤清空 | [test_process_ui.py](../tests/test_process_ui.py) · `test_preset_round_trip_replace_delete`、`test_save_final_result_survives_undo_then_file_change` |
| 普通与 LDA 记录 | 裁切、低通、保存，用 h5py 读回 | 数组、来源、时间戳、采样率和通道名可核对。两者都无完整步骤历史，普通 H5 无独立单位属性 | [test_b7_provenance.py](../tests/test_b7_provenance.py) · `test_saved_metadata` |

## 自动覆盖 · 分析窗口

| 准备条件 | 操作 | 预期结果 | 自动测试 |
|---|---|---|---|
| View 仅显示部分已读通道 | 打开 Histogram、PSD、Curve Fit，切换工具通道 | 默认优先可见通道，其他已读通道仍可选。View 不变，State Label 跟随 Histogram | [test_b3_context.py](../tests/test_b3_context.py) · `test_all_channels_with_view_defaults` |
| 分析窗口已打开 | 改采样率、Dismiss、换文件、Refresh，另试 Apply 和 Undo | 变化时保留旧快照并提示。Dismiss 不替换数据，Refresh 更新来源、通道和采样率。State Label 清旧解码 | [test_b3_context.py](../tests/test_b3_context.py) · `test_banner_dismiss_and_refresh`、`test_replay_and_undo_notify`、`test_refresh_reselects_from_view` |
| PSD 已 Keep 或 I–V 已固定曲线 | 换文件后刷新 | 旧比较项、来源名和选择状态保留，当前分析被替换。关闭 PSD 再打开无旧曲线 | [test_b3_context.py](../tests/test_b3_context.py) · `test_psd_refresh_preserves_comparisons_and_replaces_result`、`test_curve_refresh_preserves_selected_fits_and_sources` |
| 同量纲不同单位、异量纲或缺单位的 PSD | 对比绝对谱，再切 Normalize to peak | 同量纲按系数平方换算后再转 dB。异量纲或单侧缺单位时旧谱置灰隐藏，归一化可比较形状。两侧均缺单位时原值叠加 | [test_b3_comparison_units.py](../tests/test_b3_comparison_units.py) · `test_psd_converts_power_before_display`、`test_incompatible_psd_hidden_until_normalized`、`test_matching_unspecified_or_custom_units_overlay_as_is` |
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
| 已加载 LDA TDMS 或普通 CSV | 从主窗口打开 Spikes | LDA TDMS 路由到工作台，包括处理后视图。普通 CSV 路由到 Classic | [test_b4_navigation.py](../tests/test_b4_navigation.py) · `test_spikes_routing_stays_file_based` |

## 人工检查 · 每个候选版本单独记录

| 准备条件 | 操作 | 预期结果 |
|---|---|---|
| 真屏、外接鼠标或触控板、Histogram 可见游标 | 在不同缩放比例和窗口尺寸下拖动，Shift 选区、右拖缩放、双击复位 | 不抢焦点、不误移动游标，能复位，标签与手势提示可读 |
| 两份合成记录、并排打开分析窗口 | 切换文件并检查来源、横幅和 Refresh，调整窗口大小 | 用户能区分当前数据与旧快照，按钮、比较项和图轴不被截断 |
| 含已知频率信号的 PSD，另有一条 I–V 拟合 | Shift 拖频带，复制 Curve Fit 结果到文本编辑器 | 频带和 RMS 单位可读，粘贴文本与屏幕 G 值及 nS 单位一致 |
| 目标桌面的候选构建 | 从实际启动入口打开，试载有效记录和坏文件 | 核对版本、期号与渠道。错误提示可读，原图仍可操作，退出无残留对话框 |

记录候选提交、系统、显示比例、通过项与偏差。发布前还需执行[发布清单](RELEASE.md)中的真实数据复跑和独立审查。
