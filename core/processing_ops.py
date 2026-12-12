"""Processing identifiers and the process_presets v1 wire format."""
from enum import Enum


class ProcessingOp(Enum):
    TRIM = "trim"
    LOW_PASS = "low_pass"
    HIGH_PASS = "high_pass"
    AC_NOTCH = "ac_notch"
    COMBO = "combo"
    BASELINE = "baseline"
    CONDUCTANCE = "conductance"
    HARMONIC_FIT = "harmonic_fit"
    NOTCH = "notch"

    @property
    def v1_key(self):
        return _V1_KEYS[self]

    @classmethod
    def _missing_(cls, value):
        if isinstance(value, str):
            return _LEGACY.get(value)
        return None


_V1_KEYS = {
    ProcessingOp.TRIM: "裁切",
    ProcessingOp.LOW_PASS: "低通滤波",
    ProcessingOp.HIGH_PASS: "高通滤波",
    ProcessingOp.AC_NOTCH: "AC_Notch_Filter",
    ProcessingOp.COMBO: "Combo_Filter",
    ProcessingOp.BASELINE: "基线校正",
    ProcessingOp.CONDUCTANCE: "Conductance",
}

# Older processor callers also use operations not exposed in the Process tab.
_LEGACY = {key: op for op, key in _V1_KEYS.items()}
_LEGACY.update({
    "组合滤波": ProcessingOp.COMBO,
    "Harmonic_Fit": ProcessingOp.HARMONIC_FIT,
    "工频谐波拟合": ProcessingOp.HARMONIC_FIT,
    "陷波滤波": ProcessingOp.NOTCH,
    "交流电去噪": ProcessingOp.NOTCH,
})
