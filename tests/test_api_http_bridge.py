"""本机接口：只听 127.0.0.1、令牌、Host / Origin 检查、JSON 约定（总设计文档 6.1）。"""
import http.client
import json
import os
import stat
import sys

import pytest

from api.http_bridge import Bridge, discovery_path
from api.service import Service

I = "Raw/Membrane Current"


@pytest.fixture
def bridge(imported, tmp_path):
    service = Service(imported["library"], npa_version="4.0.0a1")
    bridge = Bridge(service, config_dir=str(tmp_path / "config"), port=0)      # 0：由系统挑一个空闲端口
    bridge.start()
    yield bridge
    bridge.stop()


def request(bridge, method="get_focus", params=None, *, token=None, headers=None, verb="POST", path=None, body=None):
    connection = http.client.HTTPConnection("127.0.0.1", bridge.port, timeout=30)
    send = {"Authorization": f"Bearer {bridge.token if token is None else token}", "Content-Type": "application/json"}
    send.update(headers or {})
    send = {k: v for k, v in send.items() if v is not None}
    data = body if body is not None else json.dumps(params or {}).encode("utf-8")
    connection.request(verb, path or f"/v1/{method}", body=data, headers=send)
    response = connection.getresponse()
    payload = json.loads(response.read().decode("utf-8"))
    connection.close()
    return response.status, payload


def test_listens_on_loopback_only_and_writes_discovery_file(bridge, tmp_path):
    assert bridge._server.server_address[0] == "127.0.0.1" and bridge.running
    path = discovery_path(str(tmp_path / "config"))
    info = json.load(open(path, encoding="utf-8"))
    assert info["port"] == bridge.port and info["token"] == bridge.token and info["api_version"] == 1
    assert info["pid"] == os.getpid() and len(bridge.token) >= 40
    if sys.platform != "win32":
        assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    assert bridge.start() == {"port": bridge.port, "token": bridge.token}          # 再次 start 不换端口和令牌


def test_stop_removes_discovery_file_and_a_new_start_gets_a_new_token(bridge, tmp_path):
    path, old_token = discovery_path(str(tmp_path / "config")), bridge.token
    bridge.stop()
    assert not os.path.exists(path) and not bridge.running
    bridge.stop()                                                                  # 重复 stop 无害
    bridge.start()
    assert bridge.token != old_token and os.path.exists(path)


def test_success_envelope(bridge, imported):
    status, payload = request(bridge, "get_focus")
    assert status == 200 and payload["ok"] is True and payload["result"]["api_version"] == 1
    status, payload = request(bridge, "get_trace", {"dataset": imported["result"]["dataset"], "channels": [I],
                                                     "start_sample": 0, "end_sample": 4})
    assert status == 200 and len(payload["result"]["channels"][I]["values"]) == 4
    status, payload = request(bridge, "get_focus", body=b"")                       # 空请求体当作 {}
    assert status == 200 and payload["ok"] is True


@pytest.mark.parametrize("token", ["", "wrong", "Bearer x"])
def test_wrong_token_is_401(bridge, token):
    status, payload = request(bridge, token=token)
    assert status == 401 and payload == {"ok": False, "error": {"code": "unauthorized", "message": "Missing or wrong token", "details": {}}}


def test_missing_authorization_header_is_401(bridge):
    assert request(bridge, headers={"Authorization": None})[0] == 401


def test_browser_style_requests_are_refused(bridge):
    status, payload = request(bridge, headers={"Origin": "http://evil.example"})
    assert status == 401 and payload["error"]["code"] == "unauthorized"
    status, payload = request(bridge, headers={"Host": f"evil.example:{bridge.port}"})          # DNS 重绑定
    assert status == 401 and payload["error"]["message"] == "Unexpected Host header"
    assert request(bridge, headers={"Host": f"localhost:{bridge.port}"})[0] == 200


def test_error_codes_and_statuses(bridge, imported, make_package):
    fp = imported["result"]["dataset"]
    cases = [
        ("nope", {}, 404, "not_found"),
        ("confirm_run", {"run_id": imported["result"]["run_id"]}, 404, "not_found"),
        ("get_dataset_info", {"dataset": "file-sha256:x"}, 404, "not_found"),
        ("get_dataset_info", {}, 400, "invalid_argument"),
        ("get_trace", {"dataset": fp, "channels": [I], "start_sample": 0, "end_sample": 99999}, 400, "range_out_of_bounds"),
        ("get_trace", {"dataset": fp, "channels": [I] * 5, "start_sample": 0, "end_sample": 9}, 413, "too_large"),
        ("push_run", {"package_path": os.path.abspath("definitely-not-here")}, 422, "package_invalid"),
    ]
    for method, params, status, code in cases:
        got_status, payload = request(bridge, method, params)
        assert (got_status, payload["ok"], payload["error"]["code"]) == (status, False, code), method
    status, payload = request(bridge, body=b"{not json")
    assert (status, payload["error"]["code"]) == (400, "invalid_argument")
    status, payload = request(bridge, body=b"[1, 2]")
    assert (status, payload["error"]["code"]) == (400, "invalid_argument")
    status, payload = request(bridge, path="/v2/get_focus")
    assert (status, payload["error"]["code"]) == (404, "not_found")
    status, payload = request(bridge, verb="GET")
    assert (status, payload["error"]["code"]) == (404, "not_found")
    status, payload = request(bridge, verb="DELETE", path="/v1/list_runs")
    assert (status, payload["error"]["code"]) == (404, "not_found")


def test_actor_headers(bridge, make_package):
    directory, _ = make_package(title="from script")
    status, payload = request(bridge, "push_run", {"package_path": directory},
                              headers={"X-NPA-Actor-Kind": "script", "X-NPA-Actor-Name": "jupyter"})
    assert status == 200 and payload["result"]["already_existed"] is False
    status, payload = request(bridge, "get_focus", headers={"X-NPA-Actor-Kind": "user"})        # 自称用户也不行
    assert (status, payload["error"]["code"]) == (403, "actor_not_allowed")
    directory, _ = make_package(title="claims user", mutate=lambda m, d: m["actor"].update(kind="user"))
    status, payload = request(bridge, "push_run", {"package_path": directory}, headers={"X-NPA-Actor-Kind": "ai"})
    assert (status, payload["error"]["code"]) == (403, "actor_not_allowed")


def test_oversized_body_is_413(bridge):
    """The size is refused from Content-Length alone; the server does not read the body.

    Only the headers are sent: writing 1 MB into a connection the server has already answered and
    closed sometimes fails on the client side with BrokenPipeError, which made this test flaky.
    """
    connection = http.client.HTTPConnection("127.0.0.1", bridge.port, timeout=30)
    connection.putrequest("POST", "/v1/get_focus")
    connection.putheader("Authorization", f"Bearer {bridge.token}")
    connection.putheader("Content-Type", "application/json")
    connection.putheader("Content-Length", str((1 << 20) + 1))
    connection.endheaders()
    response = connection.getresponse()
    payload = json.loads(response.read().decode("utf-8"))
    connection.close()
    assert (response.status, payload["error"]["code"]) == (413, "too_large")


def test_internal_errors_do_not_leak_tracebacks(bridge):
    def boom(params, **actor):
        raise RuntimeError("secret detail")

    bridge.service.get_focus = boom
    status, payload = request(bridge, "get_focus")
    assert status == 500 and payload["error"] == {"code": "internal", "message": "RuntimeError: secret detail", "details": {}}
    assert "Traceback" not in json.dumps(payload)


def test_port_fallback(imported, tmp_path):
    first = Bridge(Service(imported["library"]), config_dir=str(tmp_path / "a"), port=0)
    first.start()
    second = Bridge(Service(imported["library"]), config_dir=str(tmp_path / "b"), port=first.port)
    try:
        second.start()
        assert first.port < second.port < first.port + 20          # 被占用时往后试
    finally:
        second.stop()
        first.stop()
