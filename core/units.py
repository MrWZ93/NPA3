"""Shared physical units without importing the plotting stack in file readers."""
import re
from typing import TypedDict


class QuantitySpec(TypedDict):
    label: str
    symbol: str
    units: dict[str, float]
    default_unit: str


QUANTITY_SPECS: dict[str, QuantitySpec] = {
    "current": {
        "label": "Current",
        "symbol": "I",
        "units": {"pA": 1e-12, "nA": 1e-9, "µA": 1e-6, "mA": 1e-3, "A": 1.0},
        "default_unit": "nA",
    },
    "voltage": {
        "label": "Voltage",
        "symbol": "V",
        "units": {"µV": 1e-6, "mV": 1e-3, "V": 1.0},
        "default_unit": "V",
    },
    "conductance": {
        "label": "Conductance",
        "symbol": "G",
        "units": {"pS": 1e-12, "nS": 1e-9, "µS": 1e-6, "mS": 1e-3, "S": 1.0},
        "default_unit": "nS",
    },
    "resistance": {
        "label": "Resistance",
        "symbol": "R",
        "units": {"Ω": 1.0, "kΩ": 1e3, "MΩ": 1e6, "GΩ": 1e9},
        "default_unit": "MΩ",
    },
    "other": {
        "label": "Other",
        "symbol": "",
        "units": {},
        "default_unit": "",
    },
}


# Recognized scales include B3's femtoampere input. Keep the figure menu
# (QUANTITY_SPECS) stable even when a file uses an additional physical unit.
UNIT_SCALES = {key: spec["units"] for key, spec in QUANTITY_SPECS.items()}
UNIT_SCALES["current"] = {**UNIT_SCALES["current"], "fA": 1e-15}


def normalize_unit(unit: str) -> str:
    """统一单位写法：uA/μA → µA，Ohm/ohm → Ω。"""
    u = str(unit or "").strip()
    if not u:
        return ""
    u = u.replace("μ", "µ")
    if len(u) >= 2 and u[0] == "u":
        u = "µ" + u[1:]
    u = re.sub(r"(?i)ohms?$", "Ω", u)
    return u


def unit_quantity(unit: str) -> str:
    """返回单位所属物理量 key；未知单位返回空字符串。"""
    u = normalize_unit(unit)
    for key, scales in UNIT_SCALES.items():
        if u in scales:
            return key
    return ""
