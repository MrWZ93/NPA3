"""Plain data records of the analysis library (design doc 4.3)."""
from dataclasses import asdict, dataclass, field
from typing import Any, Optional


@dataclass
class Dataset:
    id: int
    fingerprint: str
    file_type: str
    byte_size: int
    n_samples: int
    sample_rate_hz: float
    channels: list
    time_base: dict
    metadata: dict
    source_fingerprint: Optional[str] = None
    source_offset_samples: Optional[int] = None
    first_seen_at: Optional[str] = None

    def channel_keys(self):
        return [c["key"] for c in self.channels]

    def channel(self, key):
        return next((c for c in self.channels if c["key"] == key), None)


@dataclass
class Layer:
    id: str
    run_id: str
    name: str
    storage: str                      # "interval" | "array"
    kind: str
    channel: Optional[str] = None
    unit: Optional[str] = None
    event_parent_layer_id: Optional[str] = None
    stale: bool = False
    array_file: Optional[str] = None
    array_sha256: Optional[str] = None
    summary: dict = field(default_factory=dict)
    depends_on: list = field(default_factory=list)

    def to_api(self):
        summary = dict(self.summary)
        counts = summary.get("label_counts")
        if counts and len(counts) > 50:
            top = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:50]
            summary["label_counts"] = dict(top)
            summary["label_counts_truncated"] = True
        return {"layer_id": self.id, "name": self.name, "kind": self.kind, "storage": self.storage,
                "channel": self.channel, "unit": self.unit, "stale": bool(self.stale),
                "depends_on": list(self.depends_on), "event_parent_layer": self.event_parent_layer_id,
                "summary": summary}


@dataclass
class Run:
    id: str
    dataset_id: int
    title: str
    input_start_sample: int
    input_end_sample: int
    channels: list
    code_sha256: Optional[str]
    params: dict
    overrides: Any
    env: Any
    execution_mode: str
    actor_kind: str
    actor_name: str
    ingest_channel: str
    executed_at: Optional[str]
    created_at: str
    based_on_run_id: Optional[str]
    reproducible: bool
    status: str
    confirmed_by: Optional[str]
    confirmed_at: Optional[str]
    note: Any
    manifest_sha256: str
    layers: list = field(default_factory=list)
    saved_name: Optional[str] = None
    saved_note: Optional[str] = None

    def to_api(self):
        return {"run_id": self.id, "title": self.title, "status": self.status,
                "saved_name": self.saved_name, "saved_note": self.saved_note,
                "execution_mode": self.execution_mode,
                "actor": {"kind": self.actor_kind, "name": self.actor_name},
                "reproducible": bool(self.reproducible), "executed_at": self.executed_at,
                "created_at": self.created_at, "based_on_run": self.based_on_run_id,
                "input_range": [self.input_start_sample, self.input_end_sample], "note": self.note,
                "layers": [layer.to_api() for layer in self.layers]}


@dataclass
class Event:
    id: int
    layer_id: str
    ordinal: int
    start_sample: int
    end_sample: int
    label: Optional[str] = None
    features: dict = field(default_factory=dict)
    rationale: Any = None
    parent_event_id: Optional[int] = None
    source_key: Optional[str] = None

    def to_dict(self):
        return asdict(self)
