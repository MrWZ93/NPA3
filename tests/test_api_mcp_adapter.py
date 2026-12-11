"""MCP 适配层：发现本机接口、转发调用、把十个方法注册成工具（总设计文档 6.4）。"""
import asyncio
import json

import pytest

from api.http_bridge import Bridge
from api.mcp_adapter import TOOL_NAMES, BridgeClient, BridgeError, BridgeUnavailable, build_server
from api.service import Service

I = "Raw/Membrane Current"


@pytest.fixture
def bridge(imported, tmp_path):
    bridge = Bridge(Service(imported["library"], npa_version="4.0.0a1"), config_dir=str(tmp_path / "config"), port=0)
    bridge.start()
    yield bridge
    bridge.stop()


@pytest.fixture
def client(bridge, tmp_path):
    return BridgeClient(config_dir=str(tmp_path / "config"), actor_name="pytest-ai")


def test_client_calls_the_local_interface(client, imported):
    assert client.call("get_focus")["api_version"] == 1
    out = client.call("get_trace", {"dataset": imported["result"]["dataset"], "channels": [I], "start_sample": 0,
                                    "end_sample": 3, "max_points": None})          # None 的参数不发送
    assert out["mode"] == "raw" and len(out["channels"][I]["values"]) == 3


def test_client_reports_errors_with_code_and_details(client):
    with pytest.raises(BridgeError) as caught:
        client.call("get_dataset_info", {"dataset": "file-sha256:nope"})
    assert (caught.value.code, caught.value.status, caught.value.details) == ("not_found", 404, {"what": "dataset"})


def test_client_explains_when_npa_is_not_running(tmp_path, bridge, client):
    with pytest.raises(BridgeUnavailable) as caught:
        BridgeClient(config_dir=str(tmp_path / "nowhere")).call("get_focus")
    assert "AI link" in str(caught.value)
    bridge.stop()                                   # 停止后发现文件被删除
    with pytest.raises(BridgeUnavailable):
        client.call("get_focus")


def test_client_ignores_proxy_settings(client, monkeypatch):
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:9")
    monkeypatch.setenv("http_proxy", "http://127.0.0.1:9")
    assert client.call("get_focus")["api_version"] == 1


def test_actor_is_ai_with_the_configured_name(bridge, client, monkeypatch):
    seen = {}
    original = bridge.service.call

    def spy(method, params, actor_kind="script", actor_name=""):
        seen.update(kind=actor_kind, name=actor_name)
        return original(method, params, actor_kind=actor_kind, actor_name=actor_name)

    bridge.service.call = spy
    client.call("get_focus")
    assert seen == {"kind": "ai", "name": "pytest-ai"}
    monkeypatch.setenv("NPA_ACTOR_NAME", "Claude")
    assert BridgeClient().actor_name == "Claude"


# ------------------------------------------------------------------ 需要 mcp SDK 的部分
def run(coroutine):
    return asyncio.run(coroutine)


def test_server_exposes_exactly_the_ten_tools(client):
    pytest.importorskip("mcp")
    server = build_server(client)
    tools = {tool.name: tool for tool in run(server.list_tools())}
    assert tuple(tools) == TOOL_NAMES and len(tools) == 14                 # 第 2 期加了四个只读工具
    for name in ("npa_list_corrections", "npa_check_run", "npa_compare_layers", "npa_list_review_regions"):
        assert tools[name].annotations.read_only_hint is True
    for name in ("npa_get_focus", "npa_get_trace", "npa_query_events", "npa_get_event"):
        assert tools[name].annotations.read_only_hint is True
    assert tools["npa_push_run"].annotations.read_only_hint is False
    assert tools["npa_push_run"].annotations.destructive_hint is False
    schema = tools["npa_get_trace"].input_schema
    assert set(schema["required"]) == {"dataset", "channels", "start_sample", "end_sample"}
    assert set(tools["npa_navigate"].input_schema.get("required", [])) == set()
    # 第 2 期：AI 可以读修正（list / check / compare），仍然没有任何写修正、确认、删除的工具
    for name in ("npa_list_corrections", "npa_check_run", "npa_compare_layers"):
        assert tools[name].annotations.read_only_hint is True
    writers = [name for name in tools if tools[name].annotations.read_only_hint is not True]
    assert sorted(writers) == ["npa_navigate", "npa_push_run"]
    writing = [name for name in tools if name != "npa_list_review_regions"]       # 读审核区间可以，写不行
    assert not any(word in name for name in writing
                   for word in ("confirm", "delete", "review", "edit", "undo", "mark", "archive", "retract", "records"))


def test_tools_forward_to_npa(client, imported, make_package):
    pytest.importorskip("mcp")
    server = build_server(client)
    fp, layers = imported["result"]["dataset"], imported["layers"]
    focus = run(server.call_tool("npa_get_focus", {}))
    assert focus.structured_content["npa_version"] == "4.0.0a1" and not focus.is_error
    events = run(server.call_tool("npa_query_events", {"layer_id": layers["events"], "fields": ["peak_pA"]}))
    assert [e["start_sample"] for e in events.structured_content["events"]] == [1100, 1500, 3200]
    stats = run(server.call_tool("npa_get_stats", {"dataset": fp, "channel": I, "start_sample": 0, "end_sample": 4000,
                                                   "range": [10.0, 30.0], "bins": 4}))
    assert stats.structured_content["histogram"]["edges"] == [10.0, 15.0, 20.0, 25.0, 30.0]
    image = run(server.call_tool("npa_get_trace_image", {"dataset": fp, "channels": [I], "start_sample": 1000,
                                                         "end_sample": 2000, "layers": [layers["events"]], "width_px": 500}))
    assert image.content[0].type == "image" and image.content[0].mime_type == "image/png"
    meta = json.loads(image.content[1].text)
    assert meta["width_px"] == 500 and "image_png_base64" not in meta
    directory, _ = make_package(title="pushed through MCP")
    dry = run(server.call_tool("npa_push_run", {"package_path": directory, "dry_run": True}))
    assert dry.structured_content["run_id"] is None
    pushed = run(server.call_tool("npa_push_run", {"package_path": directory}))
    assert pushed.structured_content["run_id"].startswith("R_")
    runs = run(server.call_tool("npa_list_runs", {"dataset": fp}))
    assert [r["title"] for r in runs.structured_content["runs"]] == ["pushed through MCP", "test run"]
    assert runs.structured_content["runs"][0]["actor"] == {"kind": "ai", "name": "pytest"}
    moved = run(server.call_tool("npa_navigate", {"dataset": fp, "start_sample": 0, "end_sample": 100}))
    assert moved.structured_content == {"accepted": False, "reason": "dataset_not_open"}


def test_tool_errors_carry_the_npa_error_code(client, bridge):
    pytest.importorskip("mcp")
    from mcp.server.mcpserver.exceptions import ToolError

    server = build_server(client)
    with pytest.raises(ToolError) as caught:
        run(server.call_tool("npa_get_dataset_info", {"dataset": "file-sha256:nope"}))
    assert 'not_found: Unknown dataset: file-sha256:nope {"what": "dataset"}' in str(caught.value)
    bridge.stop()
    with pytest.raises(ToolError) as caught:
        run(server.call_tool("npa_get_focus", {}))
    assert "AI link" in str(caught.value)


def test_adapter_runs_as_a_stdio_subprocess(bridge, tmp_path, imported):
    """和 AI 客户端的启动方式相同：python -m api.mcp_adapter，经 stdio 通信。"""
    pytest.importorskip("mcp")
    import os
    import sys

    from mcp import Client, StdioServerParameters

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    parameters = StdioServerParameters(
        command=sys.executable, args=["-m", "api.mcp_adapter"], cwd=root,
        env={**os.environ, "NPA_CONFIG_DIR": str(tmp_path / "config"), "NPA_ACTOR_NAME": "stdio-test"})

    async def session():
        async with Client(parameters) as client:
            tools = await client.list_tools()
            focus = await client.call_tool("npa_get_focus", {})
            runs = await client.call_tool("npa_list_runs", {"dataset": imported["result"]["dataset"]})
            return [t.name for t in tools.tools], focus, runs

    names, focus, runs = asyncio.run(asyncio.wait_for(session(), timeout=60))
    assert tuple(names) == TOOL_NAMES
    assert focus.structured_content["api_version"] == 1 and focus.structured_content["open_file"] is None
    assert runs.structured_content["runs"][0]["run_id"] == imported["result"]["run_id"]


def test_launcher_script_works_from_any_directory(bridge, tmp_path, imported):
    """AI 客户端按文件路径启动：python /…/NPA3/npa_mcp.py，工作目录不在项目里。"""
    pytest.importorskip("mcp")
    import os
    import sys

    from mcp import Client, StdioServerParameters

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    environment = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    parameters = StdioServerParameters(
        command=sys.executable, args=[os.path.join(root, "npa_mcp.py")], cwd=str(elsewhere),
        env={**environment, "NPA_CONFIG_DIR": str(tmp_path / "config")})

    async def session():
        async with Client(parameters) as client:
            tools = await client.list_tools()
            focus = await client.call_tool("npa_get_focus", {})
            return [t.name for t in tools.tools], focus

    names, focus = asyncio.run(asyncio.wait_for(session(), timeout=60))
    assert tuple(names) == TOOL_NAMES and focus.structured_content["api_version"] == 1
