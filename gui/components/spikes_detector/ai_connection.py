"""Copyable client setup and an opening message; never edits the user's client configuration."""
import importlib
import json
import os
import shlex
import sys
from datetime import datetime
from pathlib import Path

from PyQt6.QtWidgets import (QApplication, QDialog, QHBoxLayout, QLabel, QPlainTextEdit,
                             QPushButton, QTabWidget, QVBoxLayout, QWidget)

from gui.styles import button_css, dialog_style


def client_configs():
    python = os.path.abspath(sys.executable)
    repo = str(Path(__file__).resolve().parents[3])
    script = os.path.join(repo, "npa_mcp.py")
    return {
        "Claude Desktop": ("Merge into ~/Library/Application Support/Claude/claude_desktop_config.json, then restart Claude.",
                           json.dumps({"mcpServers": {"npa": {"command": python, "args": [script],
                                       "env": {"NPA_ACTOR_NAME": "Claude Desktop"}}}}, indent=2)),
        "Claude Code": ("Run in your terminal, then restart Claude Code.",
                        'claude mcp add npa -e NPA_ACTOR_NAME="Claude Code" -- ' + shlex.join([python, script])),
        "Codex": ("Add to ~/.codex/config.toml, then restart Codex.",
                  '[mcp_servers.npa]\ncommand = ' + json.dumps(python) + '\nargs = ' + json.dumps([script])
                  + '\n\n[mcp_servers.npa.env]\nNPA_ACTOR_NAME = "Codex"'),
        "Install": ("Install only if the MCP dependency is missing.",
                    shlex.join([python, "-m", "pip", "install", "-r", os.path.join(repo, "requirements-mcp.txt")]))}


def opening_message(session):
    if session.dataset is None:
        context = "我会在 NPA 中载入数据，请先等待文件打开。"
    else:
        ds = session.dataset
        context = (f"当前文件：{os.path.basename(session.path)}；采样率 {ds.sample_rate_hz:g} Hz；"
                   f"时长 {ds.n_samples / ds.sample_rate_hz:g} s；通道：{', '.join(ds.channel_keys())}。")
    return context + ("\n请先调用 npa_get_focus 和 npa_get_dataset_info 看数据，先和我讨论识别思路再写代码。"
                      "算法在 NPA 之外运行，原文件只读；按 npa-run-package/1 打包，先 dry_run 校验再 npa_push_run。"
                      "推新一版时填 based_on_run 和 note（what 改了什么、why 为什么、tests 测试结果）。"
                      "我在 NPA 里检查并修改；我说检查完后，请先读 npa_list_corrections 和 npa_check_run，"
                      "再改算法并推新版，反复比对直到满意。AI 不能确认或保存版本，最后由我在 NPA 中 Save version，起名写备注。")


class ConnectAIDialog(QDialog):
    def __init__(self, workbench):
        super().__init__(workbench)
        self.workbench = workbench
        self.setWindowTitle("Connect your AI")
        self.setStyleSheet(dialog_style())
        self.resize(720, 500)
        layout = QVBoxLayout(self)
        heading = QLabel("Connect your AI")
        heading.setStyleSheet("font-size: 16px; font-weight: 600;")
        layout.addWidget(heading)
        top = QHBoxLayout()
        self.status = QLabel()
        top.addWidget(self.status, 1)
        self.toggle = QPushButton()
        self.toggle.setStyleSheet(button_css("normal"))
        self.toggle.clicked.connect(self.toggle_link)
        top.addWidget(self.toggle)
        layout.addLayout(top)
        intro = QLabel("1  Turn on the link   ·   2  Configure your client   ·   3  Copy the opening message")
        intro.setWordWrap(True)
        layout.addWidget(intro)
        try:
            importlib.import_module("mcp")
            dependency = "MCP dependency ready"
        except ImportError:
            dependency = "MCP dependency missing — copy the command in Install and run it in a terminal."
        self.dependency = QLabel(dependency)
        self.dependency.setWordWrap(True)
        layout.addWidget(self.dependency)
        tabs = QTabWidget()
        self.configs = client_configs()
        self.copy_buttons = {}
        for name, (hint, content) in self.configs.items():
            page = QWidget()
            inner = QVBoxLayout(page)
            label = QLabel(hint)
            label.setWordWrap(True)
            inner.addWidget(label)
            editor = QPlainTextEdit(content)
            editor.setReadOnly(True)
            inner.addWidget(editor)
            button = QPushButton("Copy " + ("install command" if name == "Install" else name + " setup"))
            button.clicked.connect(lambda checked=False, text=content: QApplication.clipboard().setText(text))
            inner.addWidget(button)
            self.copy_buttons[name] = button
            tabs.addTab(page, name)
        layout.addWidget(tabs, 1)
        self.opening_btn = QPushButton("Copy opening message for your AI")
        self.opening_btn.setStyleSheet(button_css("normal"))
        self.opening_btn.clicked.connect(lambda: QApplication.clipboard().setText(opening_message(workbench.session)))
        layout.addWidget(self.opening_btn)
        close = QPushButton("Done")
        close.clicked.connect(self.accept)
        layout.addWidget(close)
        self.refresh()

    def toggle_link(self):
        self.workbench.set_ai_link(not self.workbench.bridge.running)
        self.refresh()

    def refresh(self):
        on = self.workbench.bridge.running
        last = self.workbench.service.activity()["last"]
        if last and last["time"] < self.workbench._link_started:
            last = None
        state = "Off" if not on else "On · waiting for AI"
        if on and last:
            state = f"On · {last['actor_name']} active {datetime.fromtimestamp(last['time']):%H:%M}"
        self.status.setText(state)
        self.toggle.setText("Turn link off" if on else "Turn link on")
