"""MCP adapter: exposes NPA's local interface to an AI client as tools (design doc 6.4).

Started by the AI client over stdio:

    <NPA venv>/bin/python -m api.mcp_adapter        (working directory: the NPA folder)

It holds no state. Every tool call reads ~/.npa/bridge.json (written by NPA while "AI link" is on)
and makes one request to http://127.0.0.1:<port>/v1/<method>. Requires the `mcp` package
(requirements-mcp.txt); NPA itself does not import this module.
"""
import base64
import json
import os
import urllib.error
import urllib.request
from typing import Any, Optional

from .http_bridge import discovery_path

INSTRUCTIONS = """\
NPA is a desktop program for nanopore / ion-channel current recordings. These tools let you read the
recording that the user has open in NPA's Spikes Detector and push detection results back as layers
that NPA draws on the trace. The user inspects them there; you cannot confirm, delete or correct anything.

Conventions
- A dataset is addressed by its fingerprint ("file-sha256:..."), taken from npa_get_focus.
- Positions are file samples: 0-based indices into the stored waveform. Ranges are half-open
  [start_sample, end_sample). Time is only for display: t = sample / sample_rate_hz when the file has no gaps.
- Currents are in pA, voltages in mV.

Typical loop
1. npa_get_focus -> dataset, view range, selected event. npa_get_dataset_info -> channels, protocol, path.
2. npa_get_trace / npa_get_trace_image / npa_get_stats to look at the data. Returned data is capped;
   for full-resolution analysis read the raw file at the path from npa_get_dataset_info (read-only).
3. Write and run your own code outside NPA, then write a run package folder:
     manifest.json   {"format": "npa-run-package/1", "title", "dataset": {"fingerprint", "n_samples",
                      "sample_rate_hz", "channels": [...]}, "execution": {"mode": "external"},
                      "actor": {"kind": "ai", "name"}, "code": {"entry", "files": [{"path", "sha256"}]} or null,
                      "params": {...}, "env": {...} or null, "note": {"what", "why", "tests"},
                      "layers": [{"name", "storage": "interval"|"array", "kind", "channel", "file",
                                  "depends_on": [...], "event_parent": "<layer name>"}]}
     <layer>.csv     interval layer: columns start_sample, end_sample, optional key, parent_key, label,
                     rationale (a JSON object); every other column is a feature (name it with its unit: peak_pA).
     <layer>.npz     array layer: start_sample[K], step[K] (int64) and values_0..values_{K-1} (float32/64).
   The full specification is docs/superpowers/specs/2026-12-10-npa4-review-workbench-design.md, section 5.
4. npa_push_run with dry_run=true to validate, then without it. The run appears in the Spikes Detector.
5. The user corrects results in NPA (relabels, removes false detections, fixes boundaries, adds missed
   events). Before the next version: npa_list_corrections to read what the user stated, and npa_check_run
   to see where a run disagrees with it. After pushing, the result of npa_push_run carries the same check
   summary. Corrections are the user's ground truth; set "based_on_run" in the manifest when a run is a
   revision of an earlier one. npa_compare_layers shows which events two runs share.
   npa_list_review_regions tells which stretches the user has gone through, and how. Only the user can
   confirm or archive a run; npa_list_runs shows each run's status (draft, confirmed, archived).
6. npa_list_runs / npa_query_events / npa_get_event to read back what is stored; npa_navigate to show
   the user an event or a range.
"""


class BridgeUnavailable(Exception):
    pass


class BridgeError(Exception):
    """The local interface answered with an error."""

    def __init__(self, code, message, details=None, status=None):
        super().__init__(f"{code}: {message}")
        self.code, self.message, self.details, self.status = code, message, details or {}, status


class BridgeClient:
    def __init__(self, config_dir=None, actor_name=None, actor_kind="ai", timeout=180.0):
        self.config_dir = config_dir
        self.actor_name = actor_name if actor_name is not None else os.environ.get("NPA_ACTOR_NAME", "AI")
        self.actor_kind = actor_kind
        self.timeout = timeout
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))     # never through a proxy

    def discover(self):
        path = discovery_path(self.config_dir)
        try:
            with open(path, encoding="utf-8") as handle:
                info = json.load(handle)
            return int(info["port"]), str(info["token"])
        except (OSError, ValueError, KeyError, TypeError):
            raise BridgeUnavailable("NPA is not reachable: start NPA, open the Spikes Detector and turn on "
                                    f"\"AI link\" (no usable {path}).") from None

    def call(self, method, params=None):
        port, token = self.discover()
        body = json.dumps({k: v for k, v in (params or {}).items() if v is not None}).encode("utf-8")
        request = urllib.request.Request(
            f"http://127.0.0.1:{port}/v1/{method}", data=body, method="POST",
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json",
                     "X-NPA-Actor-Kind": self.actor_kind, "X-NPA-Actor-Name": self.actor_name})
        try:
            with self._opener.open(request, timeout=self.timeout) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as error:
            try:
                payload = json.loads(error.read().decode("utf-8"))
                detail = payload["error"]
            except (ValueError, KeyError, TypeError):
                raise BridgeError("internal", f"HTTP {error.code} from NPA", status=error.code) from None
            raise BridgeError(detail.get("code", "internal"), detail.get("message", ""), detail.get("details"),
                              error.code) from None
        except (urllib.error.URLError, OSError):
            raise BridgeUnavailable("NPA is not reachable: it was running with AI link on, but no longer answers. "
                                    "Turn AI link on again in the Spikes Detector.") from None
        return payload["result"]


def _error_text(error):
    if isinstance(error, BridgeError):
        text = f"{error.code}: {error.message}"
        return text + (" " + json.dumps(error.details, ensure_ascii=False) if error.details else "")
    return str(error)


def build_server(client=None):
    """Create the MCP server with one tool per local-interface method."""
    from mcp.server.mcpserver import Image, MCPServer
    from mcp.server.mcpserver.exceptions import ToolError
    from mcp.types import ToolAnnotations

    client = client or BridgeClient()
    server = MCPServer("npa", instructions=INSTRUCTIONS, version="1")
    read_only = ToolAnnotations(read_only_hint=True, open_world_hint=False)
    writes = ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=True, open_world_hint=False)

    def call(method, **params):
        try:
            return client.call(method, params)
        except (BridgeError, BridgeUnavailable) as error:
            raise ToolError(_error_text(error)) from None

    @server.tool(name="npa_get_focus", annotations=read_only, description=(
        "What the user is looking at in NPA's Spikes Detector: the open file and its dataset fingerprint, the "
        "visible sample range, the shown layers and the selected event. open_file is null when nothing is open."))
    def npa_get_focus() -> dict[str, Any]:
        return call("get_focus")

    @server.tool(name="npa_get_dataset_info", annotations=read_only, description=(
        "File information of a dataset: path, sample count, sample rate, channels (key, role, unit), recorded "
        "voltage protocol, amplifier settings (filter), experiment metadata."))
    def npa_get_dataset_info(dataset: str) -> dict[str, Any]:
        return call("get_dataset_info", dataset=dataset)

    @server.tool(name="npa_get_trace", annotations=read_only, description=(
        "Values of up to 4 channels for file samples [start_sample, end_sample), in physical units, read from the "
        "raw file. Returns raw points when the range has at most max_points samples (default 2000, max 20000), "
        "otherwise per-bin min / max / mean. At most 50,000,000 samples per call."))
    def npa_get_trace(dataset: str, channels: list[str], start_sample: int, end_sample: int,
                      max_points: int = 2000) -> dict[str, Any]:
        return call("get_trace", dataset=dataset, channels=channels, start_sample=start_sample,
                    end_sample=end_sample, max_points=max_points)

    @server.tool(name="npa_get_trace_image", annotations=read_only, description=(
        "A PNG of up to 4 channels for [start_sample, end_sample), one subplot per channel, optionally with up to "
        "8 stored layers drawn on top (interval layers as bars along the top, array layers as dashed lines)."))
    def npa_get_trace_image(dataset: str, channels: list[str], start_sample: int, end_sample: int,
                            layers: Optional[list[str]] = None, width_px: int = 1200,
                            height_px: Optional[int] = None) -> list:
        result = call("get_trace_image", dataset=dataset, channels=channels, start_sample=start_sample,
                      end_sample=end_sample, layers=layers, width_px=width_px, height_px=height_px)
        png = base64.b64decode(result.pop("image_png_base64"))
        return [Image(data=png, format="png"), result]

    @server.tool(name="npa_get_stats", annotations=read_only, description=(
        "Statistics of one channel over [start_sample, end_sample): mean, std, median, MAD-based sigma, "
        "percentiles and a histogram (bins default 100, max 1000; range = [low, high] optional)."))
    def npa_get_stats(dataset: str, channel: str, start_sample: int, end_sample: int, bins: int = 100,
                      range: Optional[list[float]] = None) -> dict[str, Any]:
        return call("get_stats", dataset=dataset, channel=channel, start_sample=start_sample,
                    end_sample=end_sample, bins=bins, range=range)

    @server.tool(name="npa_list_runs", annotations=read_only, description=(
        "All runs stored for a dataset, newest first, each with its layers (id, name, kind, storage, event count, "
        "label counts), who produced it, whether it is reproducible and its change note."))
    def npa_list_runs(dataset: str) -> dict[str, Any]:
        return call("list_runs", dataset=dataset)

    @server.tool(name="npa_query_events", annotations=read_only, description=(
        "Events of an interval layer in time order. Optional filters: a sample range (events overlapping it) and "
        "labels. `fields` names the features to include (none by default). limit default 200, max 1000; pass "
        "next_cursor back as cursor for the next page. `where` filters by features: a list of "
        "{field, op, value} with op one of < <= > >= == != in; field is a feature name, dur_ms or label. "
        "`order_by` sorts by a feature, dur_ms or label. view='corrected' returns the result with the user's "
        "corrections applied (events the user removed are gone, relabelled ones carry the user's label); the "
        "default 'original' is what the algorithm produced."))
    def npa_query_events(layer_id: str, start_sample: Optional[int] = None, end_sample: Optional[int] = None,
                         labels: Optional[list[str]] = None, fields: Optional[list[str]] = None, limit: int = 200,
                         cursor: Optional[str] = None, where: Optional[list[dict[str, Any]]] = None,
                         order_by: Optional[str] = None, descending: bool = False,
                         view: str = "original") -> dict[str, Any]:
        return call("query_events", layer_id=layer_id, start_sample=start_sample, end_sample=end_sample,
                    labels=labels, fields=fields, limit=limit, cursor=cursor, where=where, order_by=order_by,
                    descending=descending, view=view)

    @server.tool(name="npa_get_event", annotations=read_only, description=(
        "Everything stored about one event: position, label, all features, the rationale for its label, its "
        "parent event and child events (sub-events, fitted segments). When the user has corrected something at "
        "this event's position, `corrections` lists what the user stated there (see npa_list_corrections)."))
    def npa_get_event(event_id: int) -> dict[str, Any]:
        return call("get_event", event_id=event_id)

    @server.tool(name="npa_push_run", annotations=writes, description=(
        "Store one run package (a folder with manifest.json and layer files, format npa-run-package/1) in NPA's "
        "analysis library. package_path is an absolute path on the computer running NPA. Use dry_run=true first: "
        "it validates and reports every problem without storing anything. Pushing the same manifest twice returns "
        "the existing run. Stored runs cannot be changed or deleted through this interface."))
    def npa_push_run(package_path: str, dry_run: bool = False) -> dict[str, Any]:
        return call("push_run", package_path=package_path, dry_run=dry_run)

    @server.tool(name="npa_navigate", annotations=writes, description=(
        "Move the Spikes Detector view to an event (event_id) or to a sample range (dataset + start_sample + "
        "end_sample), optionally showing some layers. Only works inside the file that is already open; NPA does "
        "not open files on request. Returns accepted=false with a reason otherwise."))
    def npa_navigate(event_id: Optional[int] = None, dataset: Optional[str] = None,
                     start_sample: Optional[int] = None, end_sample: Optional[int] = None,
                     show_layers: Optional[list[str]] = None) -> dict[str, Any]:
        return call("navigate", event_id=event_id, dataset=dataset, start_sample=start_sample,
                    end_sample=end_sample, show_layers=show_layers)

    @server.tool(name="npa_list_corrections", annotations=read_only, description=(
        "The user's corrections of a dataset. Each one states what is right inside a sample range: "
        "asserted_events is the complete list of events of that layer kind in [start_sample, end_sample) (an empty "
        "list means 'no event here: a false detection'); null means a mark only (uncertain, a note, an excluded "
        "range). boundaries_asserted=false means the user only confirmed that the event exists and its label; the "
        "boundaries are the algorithm's. algorithm_result_then is what the run showed when the user corrected it. "
        "Read these before changing an algorithm. Only the user can make corrections."))
    def npa_list_corrections(dataset: str, layer_kind: Optional[str] = None, start_sample: Optional[int] = None,
                             end_sample: Optional[int] = None, include_superseded: bool = False) -> dict[str, Any]:
        return call("list_corrections", dataset=dataset, layer_kind=layer_kind, start_sample=start_sample,
                    end_sample=end_sample, include_superseded=include_superseded)

    @server.tool(name="npa_check_run", annotations=read_only, description=(
        "How one run's own events agree with the user's corrections. counts: agree, label_differs (right place, "
        "other label), disagree (missed, still detected, wrong number of events, or boundaries off where the "
        "user stated them), needs_ruling (an event of this run extends beyond the corrected range; the user "
        "decides), not_covered, skipped. items lists the corrections with the chosen verdicts (default: "
        "disagree, label_differs, needs_ruling) with what was expected and what this run found. Boundary "
        "tolerance: max(tolerance_ms, tolerance_fraction * event duration), default max(0.2 ms, 25%)."))
    def npa_check_run(run_id: str, verdicts: Optional[list[str]] = None, limit: int = 200,
                      tolerance_ms: float = 0.2, tolerance_fraction: float = 0.25) -> dict[str, Any]:
        return call("check_run", run_id=run_id, verdicts=verdicts, limit=limit, tolerance_ms=tolerance_ms,
                    tolerance_fraction=tolerance_fraction)

    @server.tool(name="npa_compare_layers", annotations=read_only, description=(
        "Compare the events of two interval layers of the same dataset (the algorithms' own results). Two events "
        "are the same event when they share at least half of the shorter one. counts: one_to_one, multi_a / "
        "multi_b (one event on one side corresponds to several on the other), only_a, only_b. items lists the "
        "events of the chosen relation (default only_a); for one_to_one they include the boundary differences."))
    def npa_compare_layers(layer_a: str, layer_b: str, relation: str = "only_a", limit: int = 200) -> dict[str, Any]:
        return call("compare_layers", layer_a=layer_a, layer_b=layer_b, relation=relation, limit=limit)

    @server.tool(name="npa_list_review_regions", annotations=read_only, description=(
        "The stretches of a dataset the user has reviewed. selection says how the stretch was chosen: complete "
        "(everything in it was looked at), systematic (sampled by a rule) or exploratory (picked because it "
        "looked suspicious: biased, not for statistics). scope: events_only (the detected events were checked) "
        "or including_gaps (the stretches between them too, so missed events would have been noticed). "
        "made_on_run is the run that was on screen; a review says nothing about other runs. Only the user "
        "can make or retract review regions."))
    def npa_list_review_regions(dataset: str, layer_kind: Optional[str] = None, start_sample: Optional[int] = None,
                                end_sample: Optional[int] = None) -> dict[str, Any]:
        return call("list_review_regions", dataset=dataset, layer_kind=layer_kind, start_sample=start_sample,
                    end_sample=end_sample)

    return server


TOOL_NAMES = ("npa_get_focus", "npa_get_dataset_info", "npa_get_trace", "npa_get_trace_image", "npa_get_stats",
              "npa_list_runs", "npa_query_events", "npa_get_event", "npa_push_run", "npa_navigate",
              "npa_list_corrections", "npa_check_run", "npa_compare_layers", "npa_list_review_regions")


def main():
    build_server().run(transport="stdio")


if __name__ == "__main__":
    main()
