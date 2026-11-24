#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
参数说明窗口（中文 / English）。

由参数面板底部的 "?" 按钮打开；非模态，可以一边看说明一边调参数。语言选择在本次运行中保留。
说明内容是 HTML，放在本文件里（EVENT_DETECTION_HELP），改说明只需改这里。
"""

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QButtonGroup, QDialog, QHBoxLayout, QLabel, QPushButton,
                             QTextBrowser, QToolButton, QVBoxLayout)

from gui.styles import UI, button_css

_CSS = f"""
<style>
  body {{ font-size: 13px; color: {UI['text']}; }}
  h2 {{ font-size: 15px; margin: 14px 0 4px 0; }}
  h3 {{ font-size: 13px; margin: 10px 0 2px 0; }}
  table {{ border-collapse: collapse; margin: 4px 0 6px 0; }}
  td, th {{ border: 1px solid {UI['border']}; padding: 4px 6px; vertical-align: top; }}
  th {{ background: {UI['bg']}; text-align: left; }}
  .muted {{ color: {UI['muted']}; }}
  .name {{ font-weight: bold; white-space: nowrap; }}
</style>
"""

_ZH = _CSS + """
<p class="muted">σ = 噪声大小（基线上下随机波动的幅度）。偏离 = 信号离开基线的距离。
阈值都以 σ 为单位，所以 σ 测得准不准会影响所有阈值。</p>

<p style="font-size:14px; font-weight:bold; margin-top:14px; margin-bottom:4px;">Detector：怎么判断"是不是事件"</p>
<table>
<tr><th>参数</th><th>含义</th><th>调大 / 调小</th></tr>
<tr><td class="name">Method</td><td><b>Threshold</b>：按阈值判断，偏离超过某个高度就是事件。<br>
<b>CUSUM</b>：把偏离不断累加，累计到一定量才算事件。对浅而持续的事件更敏感，对很短的事件不敏感。</td><td>—</td></tr>
<tr><td class="name">Enter (k_in)</td><td>一段偏离里至少有一个点超过 k_in·σ，这段才算事件。决定最浅能抓到多浅的事件。</td>
<td>调小能抓更浅的事件，但噪声误报急剧增加：纯噪声超过 5σ 的概率约百万分之三，超过 3σ 约千分之一。一般不低于 4。</td></tr>
<tr><td class="name">Exit (k_out)</td><td>事件的边界：偏离回到 k_out·σ 以内就算结束。只决定事件从哪开始、到哪结束，不决定有没有事件。必须小于 k_in。</td>
<td>调小：边界更宽，相邻事件更容易连成一个。调大：边界更紧，但事件容易被噪声切碎。</td></tr>
<tr><td class="name">Direction</td><td>事件让电流变大（Up）还是变小（Down）。Auto 根据数据判断。</td>
<td>摘要里显示的方向不对时才手动设。</td></tr>
</table>
<p>选 CUSUM 时换成下面两个参数：</p>
<table>
<tr><th>参数</th><th>含义</th><th>调大 / 调小</th></tr>
<tr><td class="name">Drift (k)</td><td>只有超过 k·σ 的偏离才会被累加；比这浅的偏离永远积累不起来。</td>
<td>调小能累加更浅的事件；调大对噪声更不敏感。</td></tr>
<tr><td class="name">Threshold (h)</td><td>累计到 h（单位 σ）判定为事件。例如持续 4σ 的偏离，每个点累加 4 − 0.75 = 3.25，约 9 个点后被确认。</td>
<td>调大误报更少，但确认更慢、短事件更容易漏；调小相反。</td></tr>
</table>

<p style="font-size:14px; font-weight:bold; margin-top:14px; margin-bottom:4px;">Baseline：基线（没有事件时的电流）在哪</p>
<table>
<tr><th>参数</th><th>含义</th><th>什么时候改</th></tr>
<tr><td class="name">Mode</td><td><b>Adaptive</b>：自动估计并跟随漂移（默认）。<b>Global median</b>：整段一个中位数。<b>Fixed value</b>：手动填一个数。</td>
<td>基线完全不漂移时用 Fixed value 最稳定。</td></tr>
<tr><td class="name">Long window</td><td>第一步：在这个窗口里找信号的下沿（事件向上时）或上沿（事件向下时），把明显偏离它的点当作事件排除。</td>
<td>至少是最长事件的 4 倍。通道连续开放很久时调长。</td></tr>
<tr><td class="name">Short window</td><td>第二步：排除事件后在这个窗口里取中位数作为基线。决定基线能多快跟上漂移。</td>
<td>漂移快就调短；但要比"小台阶连续出现的时间"长，否则基线会被台阶拉走。</td></tr>
</table>

<p style="font-size:14px; font-weight:bold; margin-top:14px; margin-bottom:4px;">Noise σ：σ 怎么测</p>
<table>
<tr><th>选项</th><th>含义</th></tr>
<tr><td class="name">Quiet stretches</td><td>默认。每 10 ms 算一次噪声，取最安静的那部分。事件再多也不会被抬高。</td></tr>
<tr><td class="name">Whole trace (MAD)</td><td>整段一起算。事件占的时间超过约 20% 时会偏大，阈值随之偏高、浅事件漏掉。</td></tr>
<tr><td class="name">Region</td><td>用下面填的时间段（选一段没有事件的区间）。最可控。</td></tr>
</table>

<p style="font-size:14px; font-weight:bold; margin-top:14px; margin-bottom:4px;">Event filters：找到之后的筛选</p>
<table>
<tr><th>参数</th><th>含义</th><th>建议</th></tr>
<tr><td class="name">Min dwell</td><td>短于此时长的事件丢掉。0.02 ms 在 50 kHz 下 = 1 个采样点，相当于不筛。</td>
<td>过滤毛刺最有效的参数。真实事件都在 0.3 ms 以上时，设 0.2–0.5 ms。</td></tr>
<tr><td class="name">Max dwell</td><td>长于此时长的事件保留，但标为不接受（灰色），不参与后续统计。</td>
<td>有堵孔、异常长事件时再设。</td></tr>
<tr><td class="name">Merge gap</td><td>间隔不超过此值的两个事件合并成一个；合并后大部分时间是基线的不合并。</td>
<td>一次事件被噪声切成几段时，设 0.2–0.5 ms。</td></tr>
</table>

<p style="font-size:14px; font-weight:bold; margin-top:14px; margin-bottom:4px;">常见情况</p>
<table>
<tr><th>现象</th><th>先试</th></tr>
<tr><td>浅的小事件漏了</td><td>看摘要里的 σ 是否偏大（噪声选 Quiet stretches）；k_in 降到 4；或改用 CUSUM。</td></tr>
<tr><td>毛刺被当成事件</td><td>Min dwell 提到 0.2–0.5 ms。不要靠提高 k_in 压毛刺，会把浅事件一起压掉。</td></tr>
<tr><td>基线被台阶拉高（或拉低）</td><td>Short window 调长（如 300 ms）；或 Baseline 选 Fixed value。</td></tr>
<tr><td>一次事件被切成好几段</td><td>Merge gap 设 0.2–0.5 ms；或 k_out 调小。</td></tr>
<tr><td>方向判反了</td><td>Direction 手动设 Up / Down。</td></tr>
</table>
"""

_EN = _CSS + """
<p class="muted">σ = noise level (the random fluctuation around the baseline). Deviation = how far the
signal is from the baseline. All thresholds are in units of σ, so an inaccurate σ shifts every threshold.</p>

<p style="font-size:14px; font-weight:bold; margin-top:14px; margin-bottom:4px;">Detector: what counts as an event</p>
<table>
<tr><th>Parameter</th><th>Meaning</th><th>Larger / smaller</th></tr>
<tr><td class="name">Method</td><td><b>Threshold</b>: an event is a deviation that exceeds a height.<br>
<b>CUSUM</b>: deviations are accumulated; an event is declared when the sum reaches a limit. More sensitive to
shallow, sustained events; less sensitive to very short ones.</td><td>—</td></tr>
<tr><td class="name">Enter (k_in)</td><td>A run of deviation is an event only if at least one sample exceeds k_in·σ.
Sets how shallow an event can be and still be found.</td>
<td>Smaller finds shallower events, but false alarms rise steeply: pure noise exceeds 5σ about 3 times per million
samples, 3σ about once per thousand. Usually keep it ≥ 4.</td></tr>
<tr><td class="name">Exit (k_out)</td><td>The event boundary: the event ends when the deviation falls back within k_out·σ.
It sets where an event starts and ends, not whether there is one. Must be smaller than k_in.</td>
<td>Smaller: wider boundaries; neighbouring events merge more easily. Larger: tighter boundaries, but events
are more easily split by noise.</td></tr>
<tr><td class="name">Direction</td><td>Whether events increase (Up) or decrease (Down) the current. Auto measures it from the data.</td>
<td>Set it by hand only if the direction shown in the summary is wrong.</td></tr>
</table>
<p>With CUSUM these two replace k_in / k_out:</p>
<table>
<tr><th>Parameter</th><th>Meaning</th><th>Larger / smaller</th></tr>
<tr><td class="name">Drift (k)</td><td>Only the part of the deviation above k·σ is accumulated; shallower deviations never add up.</td>
<td>Smaller accumulates shallower events; larger is less sensitive to noise.</td></tr>
<tr><td class="name">Threshold (h)</td><td>An event is declared when the sum reaches h (in σ). A sustained 4σ deviation adds
4 − 0.75 = 3.25 per sample, so it is confirmed after about 9 samples.</td>
<td>Larger: fewer false alarms, slower confirmation, short events missed more easily. Smaller: the opposite.</td></tr>
</table>

<p style="font-size:14px; font-weight:bold; margin-top:14px; margin-bottom:4px;">Baseline: where the current sits without events</p>
<table>
<tr><th>Parameter</th><th>Meaning</th><th>When to change</th></tr>
<tr><td class="name">Mode</td><td><b>Adaptive</b>: estimated automatically and follows drift (default).
<b>Global median</b>: one median for the whole trace. <b>Fixed value</b>: a number you enter.</td>
<td>If the baseline does not drift at all, Fixed value is the most stable.</td></tr>
<tr><td class="name">Long window</td><td>Step 1: within this window, find the lower edge of the signal (for upward events) or
the upper edge (downward events) and exclude samples that clearly deviate from it as events.</td>
<td>At least 4× the longest event. Make it longer if the channel stays open for long periods.</td></tr>
<tr><td class="name">Short window</td><td>Step 2: after excluding events, the baseline is the median within this window.
It sets how fast the baseline can follow drift.</td>
<td>Shorter for fast drift; but keep it longer than the stretches in which a small level keeps recurring,
or the baseline is pulled onto that level.</td></tr>
</table>

<p style="font-size:14px; font-weight:bold; margin-top:14px; margin-bottom:4px;">Noise σ: how σ is measured</p>
<table>
<tr><th>Option</th><th>Meaning</th></tr>
<tr><td class="name">Quiet stretches</td><td>Default. Noise is measured in every 10 ms window and the quietest ones are used.
Not inflated by events, however frequent.</td></tr>
<tr><td class="name">Whole trace (MAD)</td><td>One estimate over everything. Inflated when events cover more than ~20% of the
trace; the thresholds then rise and shallow events are missed.</td></tr>
<tr><td class="name">Region</td><td>Uses the time range entered below (pick a stretch with no events). The most controlled option.</td></tr>
</table>

<p style="font-size:14px; font-weight:bold; margin-top:14px; margin-bottom:4px;">Event filters: applied after detection</p>
<table>
<tr><th>Parameter</th><th>Meaning</th><th>Suggestion</th></tr>
<tr><td class="name">Min dwell</td><td>Events shorter than this are dropped. 0.02 ms = 1 sample at 50 kHz, i.e. no filtering.</td>
<td>The most effective way to remove spikes. If real events all last &gt; 0.3 ms, use 0.2–0.5 ms.</td></tr>
<tr><td class="name">Max dwell</td><td>Longer events are kept but marked not accepted (grey) and left out of later statistics.</td>
<td>Set it when there are clogs or abnormally long events.</td></tr>
<tr><td class="name">Merge gap</td><td>Two events separated by no more than this are merged; a merge that would be mostly baseline is refused.</td>
<td>If one event is split into several by noise, use 0.2–0.5 ms.</td></tr>
</table>

<p style="font-size:14px; font-weight:bold; margin-top:14px; margin-bottom:4px;">Common situations</p>
<table>
<tr><th>What you see</th><th>Try first</th></tr>
<tr><td>Small, shallow events are missed</td><td>Check whether σ in the summary is too large (use Quiet stretches);
lower k_in to 4; or switch to CUSUM.</td></tr>
<tr><td>Spikes are counted as events</td><td>Raise Min dwell to 0.2–0.5 ms. Do not raise k_in for this; it removes
shallow events too.</td></tr>
<tr><td>Baseline pulled up (or down) by a level</td><td>Lengthen Short window (e.g. 300 ms), or use Fixed value.</td></tr>
<tr><td>One event split into several</td><td>Set Merge gap to 0.2–0.5 ms, or lower k_out.</td></tr>
<tr><td>Direction is wrong</td><td>Set Direction to Up / Down by hand.</td></tr>
</table>
"""

EVENT_DETECTION_HELP = {"title": "Event Detection — 参数说明 / Parameters", "zh": _ZH, "en": _EN}

_language = "zh"   # 本次运行中记住上次选的语言


class HelpDialog(QDialog):
    """非模态说明窗口，顶部切换中文 / English。"""

    def __init__(self, content, parent=None):
        super().__init__(parent)
        self.content = content
        self.setWindowTitle(content["title"])
        self.setWindowFlags(Qt.WindowType.Window)
        self.resize(720, 760)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 10, 10, 10)
        top = QHBoxLayout()
        self.zh_btn = QPushButton("中文")
        self.en_btn = QPushButton("English")
        group = QButtonGroup(self)
        for b in (self.zh_btn, self.en_btn):
            b.setCheckable(True)
            b.setStyleSheet(button_css("normal"))
            group.addButton(b)
            top.addWidget(b)
        top.addStretch(1)
        lay.addLayout(top)
        self.browser = QTextBrowser()
        self.browser.setOpenExternalLinks(False)
        lay.addWidget(self.browser, 1)
        self.zh_btn.clicked.connect(lambda: self.set_language("zh"))
        self.en_btn.clicked.connect(lambda: self.set_language("en"))
        self.set_language(_language)

    def set_language(self, lang):
        global _language
        _language = lang
        self.zh_btn.setChecked(lang == "zh")
        self.en_btn.setChecked(lang == "en")
        self.browser.setHtml(self.content[lang])


def help_button(parent, content, tooltip="参数说明 / Parameter guide"):
    """小的圆形 "?" 按钮，点开对应的说明窗口（同一个窗口重复使用）。"""
    btn = QToolButton(parent)
    btn.setText("?")
    btn.setToolTip(tooltip)
    btn.setFixedSize(26, 26)
    btn.setCursor(Qt.CursorShape.PointingHandCursor)
    btn.setStyleSheet(
        f"QToolButton {{ border: 1px solid {UI['border_strong']}; border-radius: 13px;"
        f" background: {UI['surface']}; color: {UI['muted']}; font-weight: bold; }}"
        f"QToolButton:hover {{ background: {UI['hover']}; color: {UI['text']}; }}")
    state = {"dlg": None}

    def show():
        if state["dlg"] is None:
            state["dlg"] = HelpDialog(content, parent.window())
        state["dlg"].show()
        state["dlg"].raise_()
        state["dlg"].activateWindow()

    btn.clicked.connect(show)
    btn.help_dialog = lambda: state["dlg"]
    return btn
