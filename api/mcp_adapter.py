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

PACKAGE_GUIDE = """Run package: create a folder containing manifest.json and the referenced files.
Replace the example dataset values with npa_get_dataset_info values and use the actual channel keys.
A complete editable manifest skeleton (JSON):
```json
{
  "format": "npa-run-package/1",
  "title": "Detection v1",
  "dataset": {"fingerprint": "file-sha256:REPLACE", "path": "/absolute/recording.tdms",
              "n_samples": 4000, "sample_rate_hz": 1000.0,
              "input_range": [0, 4000], "channels": ["Raw/Membrane Current"]},
  "execution": {"mode": "external", "executed_at": "2026-12-11T12:00:00-05:00"},
  "actor": {"kind": "ai", "name": "Your AI name"},
  "based_on_run": null,
  "code": null,
  "params": {},
  "overrides": null,
  "env": null,
  "note": {"what": "Initial detection", "why": "Discussed with user", "tests": "Describe validation"},
  "layers": [
    {"name": "events", "storage": "interval", "kind": "event",
     "channel": "Raw/Membrane Current", "file": "events.csv", "depends_on": []},
    {"name": "baseline", "storage": "array", "kind": "baseline",
     "channel": "Raw/Membrane Current", "unit": "pA", "file": "baseline.npz", "depends_on": []}
  ]
}
```
Required: format, title (1–80 characters), dataset fingerprint/n_samples/sample_rate_hz,
execution.mode (external or imported), actor.kind/name, params (an object, {} is valid), nonempty layers.
dataset.path is needed when the file has not been registered; use the known read-only path.
dataset.channels selects actual channel keys; input_range is [start,end) within [0,n_samples].
based_on_run is a TOP-LEVEL key: null for the first version, an existing run id of this dataset for a revision.
Keep note.what/why/tests informative on each revision. code/env may be null, but then the run is not reproducible.
To include code, replace null with {"entry":"python code/detect.py","files":[{"path":"code/detect.py","sha256":"<64 lowercase hex characters>"}]}.
Compute sha256 from the actual file bytes: hashlib.sha256(content).hexdigest(), NO sha256: prefix.
env may be {"python":"3.13","packages":{"numpy":"2.2.3"},"seed":0}; record your actual environment.
All code/layer file paths are relative and must stay inside the package. Do not include secrets.
Layer names: letters, digits, underscores and hyphens, unique within this package.
kind conventions: event, subevent, baseline, voltage_epoch, exclusion, note; other nonempty kinds are allowed.
Corrections match across runs by dataset AND kind: use event consistently for detection versions,
not a new kind per version. Use a distinct kind for genuinely different meanings.
depends_on names layers in this package; depends_on_existing may contain stored layer ids of this dataset.
For parent-child events, event_parent names an interval layer in this package, and parent_key matches its key.
Do not declare event_parent unless the referenced keys exist.
events.csv: integer start_sample,end_sample columns, 0 <= start < end <= n_samples, absolute FILE samples.
Optional key (unique), parent_key, label, flags, rationale (JSON object); other columns are features.
Example CSV: start_sample,end_sample,key,label,peak_pA followed by 1100,1110,e1,spike,7.
Overlapping intervals are allowed; no timestamps in place of integer samples.
baseline.npz: np.savez with start_sample and step as 1-D integer arrays of equal length K >= 1,
and values_0 ... values_{K-1} as nonempty 1-D float32 or float64 arrays, loaded without pickle.
For segment k, sample positions = start_sample[k] + arange(len(values_k))*step[k].
step >= 1; positions inside [0,n_samples); segments sorted and non-overlapping.
Example: np.savez(path, start_sample=np.array([0],dtype=np.int64), step=np.array([1],dtype=np.int64),
values_0=np.zeros(n_samples,dtype=np.float32)). Array layers require a channel; use its physical unit.
Validate with npa_push_run(dry_run=true), fix every reported error, then push without dry_run.
"""

INSTRUCTIONS = """NPA is a desktop review workbench for nanopore / ion-channel recordings.
Positions are 0-based file sample indices, half-open [start,end); currents pA, voltages mV.
1. Call npa_get_focus and npa_get_dataset_info; inspect npa_get_trace / npa_get_trace_image / npa_get_stats.
2. Discuss detection ideas with the user BEFORE writing code. Read the original file only; never modify it.
3. Write and run algorithms outside NPA. Package results using the self-contained specification below.
4. Validate and npa_push_run; the user checks the events and fixes mistakes in NPA.
5. When the user says checking is done, call npa_list_corrections AND npa_check_run before revising.
   Respect those corrections, fill based_on_run and note.what/why/tests, then push the new version.
6. Repeat until satisfied. Only the user can save/confirm a version in NPA with a name and note.
   You cannot confirm, archive, delete, edit corrections or save versions through these tools.
npa_list_runs includes status and check counts; npa_compare_layers compares versions.
npa_list_review_regions describes what the user reviewed; selected samples are not unbiased statistics.
""" + PACKAGE_GUIDE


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
        "label counts), who produced it, whether it is reproducible, its change note, status (draft/confirmed/archived), saved_name/saved_note, and check counts against corrections when available."))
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
        "the existing run. Stored runs cannot be changed or deleted through this interface. " + PACKAGE_GUIDE))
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
