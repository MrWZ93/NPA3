"""说明窗口的"界面与操作"页（中文 / English），由顶栏的 "?" 按钮打开。"""
from gui.styles import UI

_CSS = f"""
<style>
  body {{ font-size: 13px; color: {UI['text']}; }}
  h3 {{ font-size: 13px; margin: 12px 0 2px 0; }}
  table {{ border-collapse: collapse; margin: 4px 0 6px 0; }}
  td, th {{ border: 1px solid {UI['border']}; padding: 4px 6px; vertical-align: top; }}
  th {{ background: {UI['bg']}; text-align: left; }}
  .muted {{ color: {UI['muted']}; }}
</style>
"""

_ZH = _CSS + """
<h3>这个窗口是什么</h3>
<p>同一条 trace 上叠加任意多组识别结果。每一组结果叫一个<b>图层</b>：区间型图层（事件、子事件、拟合段）
画成图顶部的一条横带，曲线型图层（基线等）画成叠在数据上的线。算法跑一次的全部图层合起来是一次<b>运行</b>。</p>
<p class="muted">图始终是程序根据原始文件画的；AI 或导入的结果只提供"第几个采样点到第几个采样点是什么"。</p>

<h3>三个区域</h3>
<table>
<tr><th>左：Results</th><td>运行和它的图层。<b>勾选框</b> = 显示或隐藏；第一个勾上的事件图层会直接列进表格。
同时显示几个图层时，<b>单击名称</b> = 表格换成这一层（<b>活动图层</b>）；<b>双击名称</b> = 只显示这一个。
取消当前列出的图层时，表格自动换成另一个还在显示的。鼠标停在运行上看它的说明。
<b>Import run…</b> 导入一个运行包文件夹。</td></tr>
<tr><th>中：trace / 放大图 / 表格</th><td>上面是整段数据和各图层的横带，中间是选中事件的放大图，下面是活动图层的事件表。
三处的选中状态是同步的。点列头排序，Label 下拉框按类别筛选，Columns… 选择显示哪些特征，
<b>Gallery</b> 打开成批查看的窗口。</td></tr>
<tr><th>右：Inspect</th><td>选中事件的全部数值、判定依据（Why this label）、它所在的上一级事件和它包含的下一级事件。
底部的 <b>Classic Spikes Detector…</b> 打开以前的窗口：内置的 Threshold / CUSUM 检测、台阶识别、手动标记都在那里，
它的结果不进分析库，也不显示在这里。</td></tr>
</table>

<h3>修改识别结果</h3>
<p>选中一个事件后，右栏 Edit 里的按钮和下面的键可以直接改。改动立即生效，存成你的修正，不会被新一版算法覆盖；
算法原来的结果始终保留。</p>
<table>
<tr><th>1–9 / Relabel</th><td>改类别。数字对应 Relabel 菜单里（和 Gallery 类别按钮上）的编号；New label… 新建类别。</td></tr>
<tr><th>Delete / Not an event</th><td>这不是事件（误检），从结果里去掉。</td></tr>
<tr><th>U / Uncertain</th><td>标为不确定；再按一次取消。</td></tr>
<tr><th>Note…</th><td>给这个事件写一句批注。</td></tr>
<tr><th>⌘Z / Ctrl+Z</th><td>撤销最近一步，可以连续撤。</td></tr>
<tr><th>Restore original</th><td>放弃对这个事件的修正，回到算法的结果。</td></tr>
<tr><th>Corrected / Original</th><td>事件表上方的切换：看修正后的结果，还是算法原样的结果（此时不能修改）。</td></tr>
<tr><th>Boundaries</th><td>改起止边界：下面的放大图里出现两条线，拖到位后按回车（或再点一次按钮）；Esc 放弃。</td></tr>
<tr><th>Split / Merge ▾</th><td>拆分：在放大图里点一下，从那里切开。合并：与前一个或后一个事件并成一个。</td></tr>
<tr><th>Add event</th><td>补漏检：点按钮后在 trace 上拖过那个事件，再选类别。</td></tr>
<tr><th>Exclude range</th><td>排除一段（伪迹、坏数据）：在 trace 上拖过它。这一段画成灰色斜纹，不参加比对。</td></tr>
<tr><th>标记</th><td>横带下面的细线 = 改过；空心灰条 = 被去掉的事件；表格 Status 一列可排序，筛选框里可以只看改过的。</td></tr>
</table>

<h3>Check：新结果与你的修正</h3>
<p>右栏的 Check 页列出某一次运行自己的结果与你的修正是否一致；左栏每次运行下面有一行小结。</p>
<table>
<tr><th>agrees</th><td>这次运行在这里做对了。</td></tr>
<tr><th>label differs</th><td>位置对，类别不同。</td></tr>
<tr><th>differs</th><td>漏检、仍然误检、个数不对，或者你确定过边界而它的边界差得太多。</td></tr>
<tr><th>needs ruling</th><td>这次运行在这里给了一个更长的事件，跨出了你修正的范围。选 Keep my correction（我的修正算数）
或 Accept this result（这次是对的）。</td></tr>
<tr><th>容差</th><td>只用于你自己确定过边界的修正：取毫秒数和事件时长百分比中较大的。</td></tr>
</table>

<h3>两套结果对比</h3>
<table>
<tr><th>点横带</th><td>点哪一排横带上的事件，就选中那一套的事件，表格也换过去。</td></tr>
<tr><th>Other layers here</th><td>详情里列出其他已显示的同类图层在同一位置的事件和边界差，点一下跳过去。</td></tr>
<tr><th>筛选框</th><td>同时显示两套同类结果时，多出 Only here / In both / Split / merged 三项：只有这套有、两套都有、
一套的一个对应另一套的几个。Gallery 跟着这个筛选。</td></tr>
</table>

<h3>Reviewed：记下看过哪一段</h3>
<table>
<tr><th>Mark reviewed…</th><td>顶栏 Range 右边。记下你把哪一段看过了：范围（当前 Range 或屏幕上这一段）、
看了其中的什么（全部 / 按规则抽 / 挑可疑处）、查了什么（只看识别出的事件 / 连事件之间的空白一起看）。
针对的是表格里列着的那套结果，不带到别的运行上。</td></tr>
<tr><th>confirmed</th><td>在"全部"看过的范围里、你没改过也没标不确定的事件，Status 一列显示 confirmed。
不单独存，随审核范围和修改现算。</td></tr>
<tr><th>细带</th><td>trace 下沿：绿色 = 全部看过，土黄 = 只看了一部分。</td></tr>
<tr><th>Reviewed 页</th><td>右栏第三页，列出看过的范围；点一行跳过去；Retract 撤回（库里留着，标为已撤回）。</td></tr>
</table>

<h3>运行：确认、归档；记录：导出、导入</h3>
<table>
<tr><th>右键运行</th><td>Save version…：起名、写备注并确认保留，记下你的名字和时间，标题显示 Saved；可以取消确认。
Archive run：从列表里收起来，不删除，不参加比对。只有你能做，AI 不能。</td></tr>
<tr><th>More</th><td>左栏底部。Show archived runs 把归档的运行显示出来（再右键可取回）。
Export records… 选一个文件夹，把里面各个记录文件的修正、审核范围、运行确认状态写成一个文件；
Import records… 读回来，已有的跳过。运行本身不导出，从运行包重新导入。</td></tr>
</table>
<p class="muted">修正对同一文件的所有运行都生效：换一版算法后，你改过的地方仍然按你的修正显示。只有你能改，AI 不能。</p>

<h3>Gallery 窗口</h3>
<p>一次看很多个事件，每个事件一小格。跟着主窗口当前列出的图层。</p>
<table>
<tr><th>每一格</th><td>事件和它前后的一小段数据；浅色底是事件本身；虚线是基线；左边的颜色条是类别。</td></tr>
<tr><th>Labels</th><td>每个类别一个按钮，点了只看这一类，可以点多个；All 恢复全部。</td></tr>
<tr><th>Sort / Group by label</th><td>按时间、时长或任意一个数值特征排序，箭头切换升降序；勾选分组后每个类别一节。</td></tr>
<tr><th>Y scale</th><td>Shared：所有格子同一个纵轴范围，幅值可以直接比。Per event：每格各自撑满，看形状。</td></tr>
<tr><th>Window</th><td>Fit event：每格显示整个事件。选一个固定宽度：所有格子同样长的时间，时长可以直接比。</td></tr>
<tr><th>选择</th><td>单击；Shift / ⌘ 单击多选；拖框选一片；方向键移动。</td></tr>
<tr><th>双击 / 回车</th><td>回到主窗口并放大到这个事件。</td></tr>
<tr><th>空格</th><td>浮出带刻度的放大图；再按空格、Esc 或点一下收起。</td></tr>
<tr><th>Follow in main window</th><td>打开时两个窗口的选中同步；关掉后各选各的。</td></tr>
<tr><th>修改</th><td>选中一个或多个格子后：1–9 改类别，L 新类别，Delete 误检，U 不确定，⌘Z 撤销；上方有同样的按钮。
改过的格子右上角有三角标记，不确定的有"?"。</td></tr>
</table>

<h3>鼠标和键盘</h3>
<table>
<tr><th>在 trace 上</th><td>左键拖动平移；右键拖动框选放大；右键单击撤销；双击恢复全图；滚轮缩放时间轴；
Shift + 滚轮缩放纵轴。与主窗口相同。</td></tr>
<tr><th>单击 trace</th><td>选中该位置的事件（活动图层）</td></tr>
<tr><th>← / →</th><td>上一个 / 下一个事件（按表格当前的顺序）</td></tr>
<tr><th>F</th><td>视图对准选中的事件</td></tr>
<tr><th>Esc</th><td>取消选中</td></tr>
<tr><th>Home</th><td>回到当前 Range 的全图</td></tr>
</table>

<h3>连接 AI</h3>
<p>点击 AI link 打开 Connect your AI，先 Turn link on，再复制 Claude Desktop / Claude Code / Codex 的配置。
Claude Desktop 的位置是 ~/Library/Application Support/Claude/claude_desktop_config.json；
Claude Code 在终端执行面板命令；Codex 写入 ~/.codex/config.toml。配置后重启客户端。
面板会检查 MCP 依赖，缺少时复制 Install 中的命令安装。</p>
<p>Copy opening message for your AI 复制带当前文件、采样率、时长、通道的中文开场白。
AI 先读 focus / dataset info、和你讨论，再在 NPA 外运行并推结果；检查修改后告诉 AI，
让它先读 list_corrections / check_run 再改算法。新版填 based_on_run 与 what/why/tests，
自动和上一版一起显示。顶栏显示最近调用，左下显示修正是否已被读取；这些只是调用记录，不代表 AI 一直在后台运行。</p>
<p>满意后点左下 Save version…，起名、写可选备注并确认保留。More → Saved versions only 只列保存的版本。
原算法标题与出处保持不变；AI 不能保存版本。</p>
<h3>顶栏</h3>
<table>
<tr><th>Linked</th><td>文件已按内容指纹登记，结果存进分析库；文件改名、移动之后仍然对得上。</td></tr>
<tr><th>Range</th><td>显示哪一段：整条记录，或某个电压段（命令电压保持不变的一段）。◀ ▶ 切换。
电压段从变压后的电容瞬变结束处开始（按数据测，通常几十毫秒），纵轴才不会被瞬变撑满；
想看瞬变就选 Whole recording。</td></tr>
<tr><th>AI link</th><td>打开后，本机上的 AI 助手可以读取这个文件并推送识别结果。只监听本机，带令牌。
AI 不能确认、删除或修改任何结果。</td></tr>
</table>
"""

_EN = _CSS + """
<h3>What this window is</h3>
<p>Any number of detection results drawn on one trace. Each set is a <b>layer</b>: interval layers (events,
sub-events, fitted segments) are lanes along the top of the plot, curve layers (baseline …) are lines over the data.
All layers produced by one execution of an algorithm form a <b>run</b>.</p>
<p class="muted">The plot is always drawn by the program from the raw file. An AI or an imported result only says
"samples a to b are this".</p>

<h3>Three areas</h3>
<table>
<tr><th>Left: Results</th><td>Runs and their layers. The <b>check box</b> shows or hides a layer; the first event
layer you tick is listed in the table straight away. With several layers shown, <b>click a name</b> to list that
layer (the <b>active layer</b>); <b>double-click a name</b> to show only that one. When you untick the listed layer,
the table moves to another shown layer. Hover a run for its notes. <b>Import run…</b> adds a run package folder.</td></tr>
<tr><th>Middle: trace / zoom / table</th><td>The data with one lane per layer, the selected event enlarged, and the
events of the active layer. The selection is shared. Click a column header to sort, use the label box to filter,
Columns… to choose features, <b>Gallery</b> to open the window for looking at many events at once.</td></tr>
<tr><th>Right: Inspect</th><td>All values of the selected event, why it got its label, the event it lies in and the
events it contains. <b>Classic Spikes Detector…</b> at the bottom opens the previous window: built-in Threshold /
CUSUM detection, level analysis and manual selection live there. Its results are not stored in the analysis library
and are not shown here.</td></tr>
</table>

<h3>Changing results</h3>
<p>With an event selected, the Edit buttons on the right and the keys below change it directly. A change takes
effect at once and is stored as your correction: a new version of the algorithm does not overwrite it, and the
algorithm's own result is always kept.</p>
<table>
<tr><th>1–9 / Relabel</th><td>Another label. The numbers are those in the Relabel menu (and on the Gallery's label
buttons); New label… makes a new one.</td></tr>
<tr><th>Delete / Not an event</th><td>Not an event (a false detection): removed from the result.</td></tr>
<tr><th>U / Uncertain</th><td>Mark as uncertain; press again to take the mark off.</td></tr>
<tr><th>Note…</th><td>Attach a note to the event.</td></tr>
<tr><th>⌘Z / Ctrl+Z</th><td>Undo the latest step; repeat to go further back.</td></tr>
<tr><th>Restore original</th><td>Drop your corrections of this event and go back to the algorithm's result.</td></tr>
<tr><th>Corrected / Original</th><td>The switch above the table: the corrected result, or the algorithm's result as
it was (nothing can be edited then).</td></tr>
<tr><th>Boundaries</th><td>Move the start and end: two lines appear in the lower plot; drag them, then press Enter
(or click the button again); Esc cancels.</td></tr>
<tr><th>Split / Merge ▾</th><td>Split: click in the lower plot to cut the event there. Merge: join it with the event
before or after.</td></tr>
<tr><th>Add event</th><td>A missed event: click the button, drag across the event on the trace, choose a label.</td></tr>
<tr><th>Exclude range</th><td>Leave a stretch out (an artefact, bad data): drag across it on the trace. It is hatched
in grey and not compared.</td></tr>
<tr><th>Marks</th><td>A thin line under a lane bar = edited; a hollow grey bar = removed; the Status column can be
sorted, and the filter box can show only edited events.</td></tr>
</table>

<h3>Check: a new result against your corrections</h3>
<p>The Check page on the right lists how one run's own result agrees with your corrections; each run on the left
has a one-line summary.</p>
<table>
<tr><th>agrees</th><td>The run got it right here.</td></tr>
<tr><th>label differs</th><td>Right place, another label.</td></tr>
<tr><th>differs</th><td>Missed, still detected, the wrong number of events, or boundaries too far off where you
stated them.</td></tr>
<tr><th>needs ruling</th><td>The run has a longer event here that reaches beyond your correction. Choose Keep my
correction or Accept this result.</td></tr>
<tr><th>Tolerance</th><td>Only for corrections where you stated the boundaries: the larger of the time and the share
of the event's duration.</td></tr>
</table>

<h3>Comparing two results</h3>
<table>
<tr><th>Click a lane</th><td>Clicking an event on any lane selects that result's event and lists that layer.</td></tr>
<tr><th>Other layers here</th><td>Inspect lists the same event in the other shown layers of that kind, with the
boundary differences; click to go there.</td></tr>
<tr><th>Filter box</th><td>With two results of the same kind shown it offers Only here / In both / Split / merged.
The Gallery follows this filter.</td></tr>
</table>

<h3>Reviewed: what you have gone through</h3>
<table>
<tr><th>Mark reviewed…</th><td>Right of Range in the top bar. Records the stretch you went through: the range
(the current Range or what is on screen), what you looked at in it (everything / a sample by a rule / suspicious
places) and what you checked (the detected events / the stretches between them too). It is about the result
listed in the table and does not carry over to another run.</td></tr>
<tr><th>confirmed</th><td>Events in a completely reviewed range that you neither changed nor marked uncertain show
“confirmed” in the Status column. Nothing is stored for this; it follows the reviews and your edits.</td></tr>
<tr><th>Band</th><td>Along the bottom of the trace: green = reviewed completely, ochre = partly.</td></tr>
<tr><th>Reviewed page</th><td>Third page on the right: the reviewed ranges; click a row to go there; Retract takes
one back (it stays in the library, marked as retracted).</td></tr>
</table>

<h3>Runs: confirm, archive. Records: export, import</h3>
<table>
<tr><th>Right-click a run</th><td>Save version…: name, annotate and confirm this result; your name and the time are recorded.
Saved appears before the title; confirmation can be taken back. Archive run: put it away; nothing is deleted, and it is left out of
comparisons. Only you can do this, an AI cannot.</td></tr>
<tr><th>More</th><td>Bottom left. Show archived runs brings archived runs into view (right-click to bring one back).
Export records… writes the corrections, reviews and run confirmations of the recordings in a folder to one file;
Import records… reads it back and skips what is already there. Runs are not exported: import their run packages.</td></tr>
</table>
<p class="muted">Corrections apply to every run of the same file: after a new version of the algorithm, the places
you corrected are still shown your way. Only you can make them; an AI cannot.</p>

<h3>Gallery window</h3>
<p>Many events at once, one small cell each. It follows the layer listed in the main window.</p>
<table>
<tr><th>Each cell</th><td>The event with a little data on both sides; the tinted band is the event itself; the dashed
line is the baseline; the colour bar on the left is the label.</td></tr>
<tr><th>Labels</th><td>One button per label; click to see only that label, several can be on; All shows everything.</td></tr>
<tr><th>Sort / Group by label</th><td>Sort by time, duration or any numeric feature, the arrow flips the order; grouping
makes one section per label.</td></tr>
<tr><th>Y scale</th><td>Shared: the same vertical range in every cell, so amplitudes can be compared. Per event: each
cell fills its own range, for looking at shapes.</td></tr>
<tr><th>Window</th><td>Fit event: each cell shows its whole event. A fixed width: every cell covers the same time, so
durations can be compared.</td></tr>
<tr><th>Selecting</th><td>Click; Shift / ⌘ click for several; drag for a block; arrow keys to move.</td></tr>
<tr><th>Double-click / Enter</th><td>Back to the main window, zoomed to this event.</td></tr>
<tr><th>Space</th><td>A larger view with axes; Space, Esc or a click closes it.</td></tr>
<tr><th>Follow in main window</th><td>On: the two windows share the selection. Off: each keeps its own.</td></tr>
<tr><th>Editing</th><td>With one or more cells selected: 1–9 relabel, L new label, Delete not an event, U uncertain,
⌘Z undo; the same as buttons above the grid. Edited cells have a corner mark, uncertain ones a "?".</td></tr>
</table>

<h3>Mouse and keyboard</h3>
<table>
<tr><th>On the trace</th><td>Drag = pan; right-drag = zoom to box; right-click = undo; double-click = full view;
wheel = zoom time; Shift + wheel = zoom the value axis. Same as the main window.</td></tr>
<tr><th>Click the trace</th><td>Select the event at that position (active layer)</td></tr>
<tr><th>← / →</th><td>Previous / next event (in the table's current order)</td></tr>
<tr><th>F</th><td>Fit the view to the selected event</td></tr>
<tr><th>Esc</th><td>Clear the selection</td></tr>
<tr><th>Home</th><td>Full view of the current range</td></tr>
</table>

<h3>Connect your AI</h3>
<p>Open AI link, turn the link on, then copy your client setup. Claude Desktop: merge into
~/Library/Application Support/Claude/claude_desktop_config.json. Claude Code: run the command.
Codex: add the snippet to ~/.codex/config.toml. Restart the client after configuration.
The panel checks MCP dependencies; copy the Install command if they are missing.</p>
<p>Copy opening message for your AI includes the recording details and the review loop.
Discuss detection before coding; the AI runs outside NPA and pushes a package. When you finish checking,
tell the AI to read list_corrections and check_run before revising. New versions include based_on_run and
what/why/tests, and appear beside the previous version. The top bar shows the latest call; the left panel
shows whether corrections have been read. These are call records, not a claim that the AI is still running.</p>
<p>Save version… names, annotates and confirms the version you want to keep. More → Saved versions only
filters the list. Original algorithm titles and provenance are preserved. Only you can save a version.</p>
<h3>Top bar</h3>
<table>
<tr><th>Linked</th><td>The file is registered by its content fingerprint and results go to the analysis library; they
are found again after the file is renamed or moved.</td></tr>
<tr><th>Range</th><td>What is shown: the whole recording or one voltage epoch (a stretch of constant command
voltage). ◀ ▶ step through them. An epoch starts where the capacitive transient after the voltage step has settled
(measured from the data, usually tens of milliseconds), so the transient does not set the vertical scale; choose
Whole recording to see it.</td></tr>
<tr><th>AI link</th><td>When on, an AI assistant on this computer can read this file and push results. Local only,
protected by a token. The AI cannot confirm, delete or change any result.</td></tr>
</table>
"""

WORKBENCH_HELP = {"title": "Spikes Detector — 界面与操作 / Interface", "zh": _ZH, "en": _EN}
