# Microscopy Image Preview Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add in-place microscopy and bitmap image preview to NPA3's main window, including OME-TIFF metadata inspection, zoom/pan, pixel hover readout, non-destructive brightness/contrast/auto-contrast, and clean mode isolation with existing time-series tools.

**Architecture:** Build an independent `core/image_loader.py` module using existing `Pillow`, `numpy`, and stdlib `xml.etree.ElementTree`, paired with a dedicated `ImageViewerWidget` (`QGraphicsView`) in `gui/components/image_viewer.py`. Integrate into `gui/main_window.py` via two `QStackedWidget` containers (`header_stack` and `center_stack`) controlled by `_set_view_mode("timeseries" | "image")` so time-series plotting (`DataVisualizer`) and processing (`FileDataProcessor`) remain completely decoupled.

**Tech Stack:** Python 3.13, PyQt6 6.8.1, Pillow 11.1.0, NumPy 2.2.3, pytest 8.3.4 (`QT_QPA_PLATFORM=offscreen`, `--import-mode=importlib`).

**Spec:** `docs/superpowers/specs/2026-11-24-microscopy-image-preview-design.md`

## Global Constraints

- Supported extensions (case-insensitive): `.tif`, `.tiff`, `.png`, `.jpg`, `.jpeg`, `.bmp`; existing data extensions remain `.tdms`, `.h5`, `.abf`, `.csv`.
- No new third-party dependencies (`Pillow`, `numpy`, `PyQt6`, stdlib only).
- Preview operations are strictly read-only in memory; never write back to disk image files.
- Keep `self.visualizer` and `self.toolbar` attributes on `FileExplorerApp` intact for existing callers/tests.
- Every task must follow TDD (write failing test -> verify failure -> minimal implementation -> verify pass -> commit) and run tests via `QT_QPA_PLATFORM=offscreen ./venv/bin/python -m pytest --import-mode=importlib`.

---

### Task 1: Image Loading and OME-XML Metadata Extraction

**Files:**
- Create: `core/image_loader.py`
- Create: `tests/test_image_loader.py`

**Interfaces:**
- Produces:
  - `DATA_EXTENSIONS: set[str]` (`{'.tdms', '.h5', '.abf', '.csv'}`)
  - `IMAGE_EXTENSIONS: set[str]` (`{'.tif', '.tiff', '.png', '.jpg', '.jpeg', '.bmp'}`)
  - `is_image_file(file_path: str) -> bool`
  - `ImageData(array: np.ndarray, mode: str, width: int, height: int, bit_depth: int, n_frames: int, default_window: tuple[float, float])`
  - `load_image(file_path: str) -> tuple[bool, ImageData | None, dict[str, str]]`

- [ ] **Step 1: Write the failing tests for image loading and OME-XML metadata**

Create `tests/test_image_loader.py`:
```python
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
图像加载、OME-XML 元数据解析与显示映射的单元测试。
运行: pytest --import-mode=importlib tests/test_image_loader.py
"""
import os
import sys

import numpy as np
from PIL import Image, TiffImagePlugin

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core.image_loader import (  # noqa: E402
    DATA_EXTENSIONS,
    IMAGE_EXTENSIONS,
    ImageData,
    is_image_file,
    load_image,
)


OME_SAMPLE = """<?xml version="1.0" encoding="UTF-8"?>
<OME xmlns="http://www.openmicroscopy.org/Schemas/OME/2015-01">
   <Instrument ID="Instrument:1">
      <Objective ID="Objective:1" LensNA="-1.000000" Model="20x"/>
   </Instrument>
   <Image ID="Image:0" Name="sample.tif">
      <AcquisitionDate> 2026-11-18T18:39:03 </AcquisitionDate>
      <Description>
         Camera Name: DS-Qi1Mc-U2
 Name: Mono
 Modality: Widefield Fluorescence
 Camera Settings:
  Exposure: AE 1.5 s (-1.3 EV)
  Gain:  1.20x
  Noise Reduction: Off
      </Description>
      <ImagingEnvironment Temperature="-1.000000"/>
      <Pixels DimensionOrder="XYCZT" ID="Pixels:0" SizeC="1" SizeT="1" SizeX="64" SizeY="48" SizeZ="1" Type="uint8">
         <Channel AcquisitionMode="WideField" ID="Channel:0" Name="Mono"/>
         <Plane ExposureTime="1500.000000" TheC="0" TheT="0" TheZ="0"/>
      </Pixels>
   </Image>
</OME>
"""


def test_extensions_and_is_image_file():
    assert ".tdms" in DATA_EXTENSIONS
    assert {".tif", ".tiff", ".png", ".jpg", ".jpeg", ".bmp"} <= IMAGE_EXTENSIONS
    assert is_image_file("sample.TIF") is True
    assert is_image_file("photo.jpeg") is True
    assert is_image_file("trace.tdms") is False
    assert is_image_file("") is False


def test_load_ome_tiff_grayscale_and_metadata(tmp_path):
    arr = np.arange(48 * 64, dtype=np.uint8).reshape(48, 64)
    path = tmp_path / "cell.tif"
    info = TiffImagePlugin.ImageFileDirectory_v2()
    info[270] = OME_SAMPLE
    Image.fromarray(arr, mode="L").save(path, tiffinfo=info)

    ok, data, meta = load_image(str(path))
    assert ok is True
    assert isinstance(data, ImageData)
    assert data.array.shape == (48, 64)
    assert data.array.dtype == np.uint8
    assert data.width == 64 and data.height == 48
    assert data.bit_depth == 8
    assert data.n_frames == 1
    assert data.default_window == (0.0, 255.0)

    assert meta["File Type"] == "Image (OME-TIFF)"
    assert meta["Dimensions"] == "64 × 48 px"
    assert meta["Camera"] == "DS-Qi1Mc-U2"
    assert meta["Objective"] == "20x"
    assert meta["Modality"] == "Widefield Fluorescence"
    assert "AE 1.5 s" in meta["Exposure"]
    assert meta["Gain"] == "1.20x"
    assert meta["Acquisition Date"] == "2026-11-18T18:39:03"
    assert "-1.000000" not in str(meta.values())


def test_load_rgb_png_jpg_bmp_and_exif_transpose(tmp_path):
    rgb = np.zeros((20, 30, 3), dtype=np.uint8)
    rgb[:, :, 1] = 180
    for ext in (".png", ".bmp"):
        p = tmp_path / f"img{ext}"
        Image.fromarray(rgb, mode="RGB").save(p)
        ok, data, meta = load_image(str(p))
        assert ok is True
        assert data.array.shape == (20, 30, 3)
        assert data.mode == "RGB"
        assert meta["Dimensions"] == "30 × 20 px"

    # JPEG with EXIF orientation=6 (rotate 90 CW visually -> 30w x 20h becomes 20w x 30h)
    jpg_path = tmp_path / "rotated.jpg"
    im = Image.fromarray(rgb, mode="RGB")
    exif = im.getexif()
    exif[274] = 6
    im.save(jpg_path, exif=exif)
    ok, data, meta = load_image(str(jpg_path))
    assert ok is True
    assert (data.width, data.height) == (20, 30)
    assert data.array.shape == (30, 20, 3)


def test_load_16bit_and_multiframe_tiff_fallback(tmp_path):
    arr16 = (np.arange(16 * 20, dtype=np.uint16).reshape(16, 20) * 100)
    p16 = tmp_path / "raw16.tif"
    Image.fromarray(arr16, mode="I;16").save(p16)
    ok, data, meta = load_image(str(p16))
    assert ok is True
    assert data.array.shape == (16, 20)
    assert data.bit_depth == 16
    assert data.default_window == (0.0, float(arr16.max()))
    assert "16-bit" in meta["Color Mode"]

    f0 = np.full((10, 12), 50, dtype=np.uint8)
    f1 = np.full((10, 12), 200, dtype=np.uint8)
    pmulti = tmp_path / "stack.tif"
    Image.fromarray(f0, mode="L").save(
        pmulti, save_all=True, append_images=[Image.fromarray(f1, mode="L")]
    )
    ok, data, meta = load_image(str(pmulti))
    assert ok is True
    assert data.n_frames == 2
    assert int(data.array[0, 0]) == 50
    assert meta["Frames"] == "2 (showing frame 1)"


def test_load_invalid_or_missing_image_returns_error(tmp_path):
    ok, data, meta = load_image(str(tmp_path / "missing.tif"))
    assert ok is False
    assert data is None
    assert "Error" in meta

    bad = tmp_path / "corrupt.tif"
    bad.write_bytes(b"not a valid tiff")
    ok, data, meta = load_image(str(bad))
    assert ok is False
    assert data is None
    assert "Error" in meta
```

- [ ] **Step 2: Run test to verify it fails**

Run: `QT_QPA_PLATFORM=offscreen ./venv/bin/python -m pytest --import-mode=importlib tests/test_image_loader.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'core.image_loader'`

- [ ] **Step 3: Implement `core/image_loader.py` (constants, `ImageData`, `load_image`, OME-XML parser)**

Create `core/image_loader.py` with clean single-purpose helpers (`is_image_file`, `_format_file_size`, `_parse_ome_xml`, `_extract_image_info`, `_pillow_to_array`, `load_image`):
```python
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
显微镜与常见位图图像加载及 OME-XML 元数据解析模块。
"""

from dataclasses import dataclass
from datetime import datetime
import os
import xml.etree.ElementTree as ET

import numpy as np
from PIL import Image, ImageOps

DATA_EXTENSIONS = {".tdms", ".h5", ".abf", ".csv"}
IMAGE_EXTENSIONS = {".tif", ".tiff", ".png", ".jpg", ".jpeg", ".bmp"}

_INVALID_OME_VALUES = {"", "-1", "-1.0", "-1.000000", "none", "null"}


@dataclass(frozen=True)
class ImageData:
    """只读内存图像容器，保留原始像素数组供显示调节与悬停读数使用。"""

    array: np.ndarray
    mode: str
    width: int
    height: int
    bit_depth: int
    n_frames: int
    default_window: tuple[float, float]


def is_image_file(file_path: str) -> bool:
    """判断路径扩展名是否属于受支持的图像格式。"""
    if not file_path:
        return False
    return os.path.splitext(file_path)[1].lower() in IMAGE_EXTENSIONS


def _is_valid_meta_value(value: object) -> bool:
    if value is None:
        return False
    s = str(value).strip()
    return s.lower() not in _INVALID_OME_VALUES


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _parse_ome_xml(xml_text: str) -> dict[str, str]:
    """安全解析 OME-XML 中的常用显微镜采集参数，忽略无效占位值。"""
    if not xml_text or "<OME" not in xml_text:
        return {}
    try:
        root = ET.fromstring(xml_text.strip())
    except ET.ParseError:
        return {}
    if _local_name(root.tag) != "OME":
        return {}

    meta: dict[str, str] = {"_is_ome": "1"}

    # 从 Instrument/Objective 提取物镜信息（优先选带 Model 或放大倍率 > 1 的物镜）
    objectives = []
    for elem in root.iter():
        if _local_name(elem.tag) == "Objective":
            model = (elem.attrib.get("Model") or "").strip()
            mag = (elem.attrib.get("NominalMagnification") or "").strip()
            if _is_valid_meta_value(model):
                objectives.append(model)
            elif _is_valid_meta_value(mag) and mag != "1":
                objectives.append(f"{mag}x")

    image_elem = None
    for elem in root.iter():
        if _local_name(elem.tag) == "Image":
            image_elem = elem
            break

    if image_elem is not None:
        for child in image_elem:
            tag = _local_name(child.tag)
            if tag == "AcquisitionDate" and _is_valid_meta_value(child.text):
                meta["Acquisition Date"] = child.text.strip()
            elif tag == "Description" and child.text:
                _parse_description_lines(child.text, meta)
            elif tag == "Pixels":
                for pchild in child:
                    ptag = _local_name(pchild.tag)
                    if ptag == "Channel":
                        ch_name = (pchild.attrib.get("Name") or "").strip()
                        acq_mode = (pchild.attrib.get("AcquisitionMode") or "").strip()
                        if _is_valid_meta_value(ch_name) and "Channel" not in meta:
                            meta["Channel"] = ch_name
                        if _is_valid_meta_value(acq_mode) and "Acquisition Mode" not in meta:
                            meta["Acquisition Mode"] = acq_mode
                    elif ptag == "Plane":
                        exp = (pchild.attrib.get("ExposureTime") or "").strip()
                        if _is_valid_meta_value(exp) and "Exposure" not in meta:
                            meta["Exposure"] = f"{exp} ms"

    if objectives:
        meta["Objective"] = objectives[-1]

    return meta


def _parse_description_lines(desc_text: str, meta: dict[str, str]) -> None:
    """解析 Nikon NIS-Elements OME Description 中的键值行。"""
    key_map = {
        "Camera Name": "Camera",
        "Modality": "Modality",
        "Exposure": "Exposure",
        "Gain": "Gain",
        "Noise Reduction": "Noise Reduction",
        "Binning": "Binning",
    }
    for raw_line in desc_text.splitlines():
        line = raw_line.strip()
        if ":" not in line:
            continue
        k, v = line.split(":", 1)
        k, v = k.strip(), v.strip()
        target_key = key_map.get(k)
        if target_key and _is_valid_meta_value(v) and target_key not in meta:
            meta[target_key] = v


def _format_file_size(size_bytes: int) -> str:
    if size_bytes >= 1024 * 1024:
        return f"{size_bytes / (1024 * 1024):.2f} MB"
    return f"{size_bytes / 1024:.1f} KB"


def _pillow_to_array(im: Image.Image) -> tuple[np.ndarray, str, int, tuple[float, float]]:
    """将打开的 Pillow 图像转换为只读 NumPy 数组并推导位深与默认窗口。"""
    mode = im.mode
    if mode == "1":
        im = im.convert("L")
        mode = "L"
    elif mode == "P":
        mode = "RGBA" if "transparency" in im.info else "RGB"
        im = im.convert(mode)
    elif mode == "LA":
        im = im.convert("RGBA")
        mode = "RGBA"
    elif mode in ("CMYK", "YCbCr"):
        im = im.convert("RGB")
        mode = "RGB"

    arr = np.array(im, copy=True)
    if arr.ndim == 2:
        if arr.dtype == np.uint8:
            return arr, "L", 8, (0.0, 255.0)
        lo = float(np.nanmin(arr))
        hi = float(np.nanmax(arr))
        if hi <= lo:
            hi = lo + 1.0
        bit_depth = 16 if arr.dtype in (np.uint16, np.int16) else 32
        return arr, mode, bit_depth, (lo, hi)

    if arr.ndim == 3 and arr.shape[2] in (3, 4):
        if arr.dtype != np.uint8:
            lo = float(np.nanmin(arr))
            hi = float(np.nanmax(arr))
            span = hi - lo if hi > lo else 1.0
            arr = np.clip((arr.astype(np.float64) - lo) / span * 255.0, 0, 255).astype(np.uint8)
        ch_mode = "RGBA" if arr.shape[2] == 4 else "RGB"
        return arr, ch_mode, 8, (0.0, 255.0)

    raise ValueError(f"Unsupported image array shape/mode: {arr.shape}, {mode}")


def _color_mode_label(mode: str, bit_depth: int) -> str:
    if mode == "RGB":
        return "RGB (24-bit)"
    if mode == "RGBA":
        return "RGBA (32-bit)"
    if bit_depth == 8:
        return "8-bit Grayscale"
    return f"{bit_depth}-bit Grayscale"


def load_image(file_path: str) -> tuple[bool, ImageData | None, dict[str, str]]:
    """读取图像与元数据，返回 (success, ImageData | None, info_dict)。"""
    try:
        if not file_path or not os.path.isfile(file_path):
            raise FileNotFoundError(f"Image file not found: {file_path}")

        with Image.open(file_path) as im:
            fmt = (im.format or os.path.splitext(file_path)[1].lstrip(".")).upper()
            n_frames = int(getattr(im, "n_frames", 1) or 1)
            if n_frames > 1:
                im.seek(0)

            # 在 exif_transpose 创建新 Image 之前先提取原始标签与 OME-XML
            raw_info = dict(im.info)
            desc = ""
            if hasattr(im, "tag_v2"):
                raw_desc = im.tag_v2.get(270, "")
                if isinstance(raw_desc, bytes):
                    raw_desc = raw_desc.decode("utf-8", errors="ignore")
                if isinstance(raw_desc, str):
                    desc = raw_desc
            if not desc and isinstance(raw_info.get("description"), str):
                desc = raw_info["description"]

            exif_orientation = 1
            try:
                exif_orientation = int(im.getexif().get(274, 1))
            except Exception:
                exif_orientation = 1

            im.load()
            if exif_orientation != 1:
                im = ImageOps.exif_transpose(im)

            w, h = im.size
            if w <= 0 or h <= 0:
                raise ValueError(f"Invalid image dimensions: {w}x{h}")

            arr, mode, bit_depth, default_window = _pillow_to_array(im)

        ome_meta = _parse_ome_xml(desc)
        is_ome = ome_meta.pop("_is_ome", None) == "1"
        file_type = "Image (OME-TIFF)" if is_ome else f"Image ({fmt})"

        info_dict: dict[str, str] = {
            "File Type": file_type,
            "File Path": file_path,
            "File Size": _format_file_size(os.path.getsize(file_path)),
            "Modified Time": datetime.fromtimestamp(os.path.getmtime(file_path)).strftime(
                "%Y-%m-%d %H:%M:%S"
            ),
            "Dimensions": f"{w} × {h} px",
            "Color Mode": _color_mode_label(mode, bit_depth),
        }
        if n_frames > 1:
            info_dict["Frames"] = f"{n_frames} (showing frame 1)"

        dpi = raw_info.get("dpi")
        if (
            isinstance(dpi, tuple)
            and len(dpi) == 2
            and all(isinstance(v, (int, float)) and v > 0 for v in dpi)
        ):
            info_dict["Resolution"] = f"{dpi[0]:.0f} × {dpi[1]:.0f} dpi"

        for key, value in ome_meta.items():
            info_dict[key] = value

        if not is_ome and desc and desc.isprintable():
            clean_desc = desc.strip()
            if clean_desc:
                info_dict["Description"] = (
                    clean_desc[:300] + "…" if len(clean_desc) > 300 else clean_desc
                )

        image_data = ImageData(
            array=arr,
            mode=mode,
            width=w,
            height=h,
            bit_depth=bit_depth,
            n_frames=n_frames,
            default_window=default_window,
        )
        return True, image_data, info_dict

    except Exception as exc:
        return False, None, {"Error": str(exc)}
```

- [ ] **Step 4: Run test to verify it passes**

Run: `QT_QPA_PLATFORM=offscreen ./venv/bin/python -m pytest --import-mode=importlib tests/test_image_loader.py -v`
Expected: PASS (5 passed)

- [ ] **Step 5: Commit Task 1**

```bash
git add core/image_loader.py tests/test_image_loader.py
git commit -m "feat(image): 添加图像加载与 OME-XML 元数据解析模块"
```

---

### Task 2: Non-Destructive Display Adjustments and Auto Contrast

**Files:**
- Modify: `core/image_loader.py`
- Modify: `tests/test_image_loader.py`

**Interfaces:**
- Produces:
  - `compute_auto_window(array: np.ndarray, low_pct: float = 0.5, high_pct: float = 99.5) -> tuple[float, float]`
  - `apply_display_adjustments(array: np.ndarray, vmin: float, vmax: float, brightness: float = 0.0, contrast: float = 1.0) -> np.ndarray`

- [ ] **Step 1: Add failing display-mapping tests to `tests/test_image_loader.py`**

Append to `tests/test_image_loader.py`:
```python
from core.image_loader import apply_display_adjustments, compute_auto_window


def test_compute_auto_window_grayscale_rgb_and_constant():
    gray = np.linspace(40, 200, 1000, dtype=np.uint8).reshape(20, 50)
    lo, hi = compute_auto_window(gray)
    assert 40.0 <= lo < 45.0
    assert 195.0 < hi <= 200.0

    const = np.full((16, 16), 77, dtype=np.uint8)
    clo, chi = compute_auto_window(const)
    assert clo == 77.0 and chi == 78.0

    rgb = np.zeros((10, 10, 3), dtype=np.uint8)
    rgb[:, :, 0] = np.arange(100, dtype=np.uint8).reshape(10, 10) + 50
    rlo, rhi = compute_auto_window(rgb)
    assert rhi > rlo


def test_apply_display_adjustments_preserves_input_and_alpha():
    orig = np.array([[0, 128, 255]], dtype=np.uint8)
    snap = orig.copy()

    # Identity mapping
    ident = apply_display_adjustments(orig, 0.0, 255.0, brightness=0.0, contrast=1.0)
    assert ident.flags["C_CONTIGUOUS"]
    assert ident.dtype == np.uint8
    assert np.array_equal(ident, orig)

    # Brightness +50 raises mid-gray without clipping input
    bright = apply_display_adjustments(orig, 0.0, 255.0, brightness=50.0, contrast=1.0)
    assert bright[0, 0] > 0 and bright[0, 1] > 128 and bright[0, 2] == 255
    assert np.array_equal(orig, snap)

    # Window stretch [50, 150] maps <=50 to 0 and >=150 to 255
    stretched = apply_display_adjustments(
        np.array([[40, 100, 160]], dtype=np.uint8), 50.0, 150.0
    )
    assert list(stretched[0]) == [0, 128, 255]

    # RGBA keeps alpha channel unmodified
    rgba = np.array([[[50, 100, 150, 42]]], dtype=np.uint8)
    out_rgba = apply_display_adjustments(rgba, 0.0, 255.0, brightness=50.0, contrast=2.0)
    assert out_rgba.shape == (1, 1, 4)
    assert out_rgba[0, 0, 3] == 42
```

- [ ] **Step 2: Run test to verify it fails**

Run: `QT_QPA_PLATFORM=offscreen ./venv/bin/python -m pytest --import-mode=importlib tests/test_image_loader.py -v`
Expected: FAIL with `ImportError: cannot import name 'apply_display_adjustments' from 'core.image_loader'`

- [ ] **Step 3: Implement `compute_auto_window` and `apply_display_adjustments` in `core/image_loader.py`**

Add to `core/image_loader.py`:
```python
def compute_auto_window(
    array: np.ndarray, low_pct: float = 0.5, high_pct: float = 99.5
) -> tuple[float, float]:
    """计算用于 Auto Contrast 的百分位显示窗口，对常数图像安全兜底。"""
    if array.ndim == 3 and array.shape[2] >= 3:
        rgb = array[:, :, :3].astype(np.float64, copy=False)
        sample = 0.299 * rgb[:, :, 0] + 0.587 * rgb[:, :, 1] + 0.114 * rgb[:, :, 2]
    else:
        sample = array.astype(np.float64, copy=False)

    finite = sample[np.isfinite(sample)]
    if finite.size == 0:
        return (0.0, 255.0)

    lo, hi = np.percentile(finite, [low_pct, high_pct])
    lo, hi = float(lo), float(hi)
    if hi <= lo:
        lo, hi = float(finite.min()), float(finite.max())
    if hi <= lo:
        hi = lo + 1.0
    return (lo, hi)


def apply_display_adjustments(
    array: np.ndarray,
    vmin: float,
    vmax: float,
    brightness: float = 0.0,
    contrast: float = 1.0,
) -> np.ndarray:
    """无损计算预览用 uint8 像素数组；输入数组不会被修改。"""
    span = vmax - vmin if vmax > vmin else 1.0
    brightness_offset = float(brightness) / 100.0
    contrast_gain = max(float(contrast), 1e-3)

    if array.ndim == 3 and array.shape[2] == 4:
        rgb = array[:, :, :3].astype(np.float32)
        norm = (rgb - vmin) / span
        adj = (norm - 0.5) * contrast_gain + 0.5 + brightness_offset
        out_rgb = np.clip(np.rint(adj * 255.0), 0, 255).astype(np.uint8)
        alpha = np.clip(array[:, :, 3], 0, 255).astype(np.uint8)
        out = np.empty_like(array, dtype=np.uint8)
        out[:, :, :3] = out_rgb
        out[:, :, 3] = alpha
        return np.ascontiguousarray(out)

    data_f32 = array.astype(np.float32)
    norm = (data_f32 - vmin) / span
    adj = (norm - 0.5) * contrast_gain + 0.5 + brightness_offset
    out = np.clip(np.rint(adj * 255.0), 0, 255).astype(np.uint8)
    return np.ascontiguousarray(out)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `QT_QPA_PLATFORM=offscreen ./venv/bin/python -m pytest --import-mode=importlib tests/test_image_loader.py -v`
Expected: PASS (7 passed)

- [ ] **Step 5: Commit Task 2**

```bash
git add core/image_loader.py tests/test_image_loader.py
git commit -m "feat(image): 添加无损亮度/对比度映射与 Auto Contrast 算法"
```

---

### Task 3: `ImageViewerWidget` Canvas and Controls

**Files:**
- Create: `gui/components/image_viewer.py`
- Create: `tests/test_image_preview_ui.py`

**Interfaces:**
- Consumes: `ImageData`, `compute_auto_window`, `apply_display_adjustments` from `core.image_loader`, and `UI` from `gui.styles`
- Produces:
  - `ImageViewerWidget(QWidget)` with attributes:
    - `toolbar: QWidget`
    - `fit_button: QPushButton`, `actual_size_button: QPushButton`, `zoom_label: QLabel`
    - `auto_contrast_button: QPushButton`, `brightness_slider: QSlider`, `contrast_slider: QSlider`, `reset_button: QPushButton`
    - `info_label: QLabel`, `pixel_readout_label: QLabel`
  - Public methods:
    - `set_image(image_data: ImageData, title: str = "") -> None`
    - `clear() -> None`
    - `fit_to_window() -> None`
    - `zoom_actual_size() -> None`
    - `apply_auto_contrast() -> None`
    - `reset_adjustments() -> None`
    - `format_pixel_readout(ix: int, iy: int) -> str`

- [ ] **Step 1: Write failing tests for `ImageViewerWidget` in `tests/test_image_preview_ui.py`**

Create `tests/test_image_preview_ui.py`:
```python
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
显微镜图像预览组件与主窗口集成的无头 UI 测试。
运行: QT_QPA_PLATFORM=offscreen pytest --import-mode=importlib tests/test_image_preview_ui.py
"""
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
from PyQt6.QtWidgets import QApplication

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core.image_loader import ImageData  # noqa: E402
from gui.components.image_viewer import ImageViewerWidget  # noqa: E402


def _app():
    return QApplication.instance() or QApplication([])


def test_image_viewer_zoom_adjustments_and_pixel_readout():
    _app()
    viewer = ImageViewerWidget()
    viewer.resize(640, 480)
    viewer.show()
    QApplication.processEvents()

    arr = np.full((100, 200), 60, dtype=np.uint8)
    arr[20, 40] = 210
    img = ImageData(
        array=arr,
        mode="L",
        width=200,
        height=100,
        bit_depth=8,
        n_frames=1,
        default_window=(0.0, 255.0),
    )

    viewer.set_image(img, title="lipid_edge.tif")
    QApplication.processEvents()

    assert "lipid_edge.tif" in viewer.info_label.text()
    assert "200 × 100 px" in viewer.info_label.text()
    assert viewer.format_pixel_readout(40, 20) == "x=40, y=20  |  val=210"
    assert viewer.format_pixel_readout(5, 5) == "x=5, y=5  |  val=60"
    assert viewer.format_pixel_readout(-1, 5) == ""

    viewer.zoom_actual_size()
    assert viewer.zoom_label.text() == "100%"

    viewer.fit_to_window()
    assert viewer._fit_mode is True

    # Auto contrast tightens window and resets fine sliders
    viewer.brightness_slider.setValue(30)
    viewer.contrast_slider.setValue(40)
    viewer.apply_auto_contrast()
    assert viewer.brightness_slider.value() == 0
    assert viewer.contrast_slider.value() == 0

    viewer.brightness_slider.setValue(-25)
    viewer.reset_adjustments()
    assert viewer.brightness_slider.value() == 0
    assert viewer.contrast_slider.value() == 0
    assert (viewer._vmin, viewer._vmax) == (0.0, 255.0)
    # Raw pixel readout must stay unaffected by display adjustments
    assert viewer.format_pixel_readout(40, 20) == "x=40, y=20  |  val=210"

    viewer.close()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `QT_QPA_PLATFORM=offscreen ./venv/bin/python -m pytest --import-mode=importlib tests/test_image_preview_ui.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'gui.components.image_viewer'`

- [ ] **Step 3: Implement `gui/components/image_viewer.py`**

Create `gui/components/image_viewer.py`:
```python
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
显微镜与位图图像预览组件（QGraphicsView）。
"""

import numpy as np
from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QColor, QImage, QPainter, QPixmap
from PyQt6.QtWidgets import (
    QFrame,
    QGraphicsPixmapItem,
    QGraphicsScene,
    QGraphicsView,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from core.image_loader import (
    ImageData,
    apply_display_adjustments,
    compute_auto_window,
)
from gui.styles import UI

MIN_SCALE = 0.05
MAX_SCALE = 32.0
FAST_TRANSFORM_THRESHOLD = 3.0


def _contrast_from_slider(slider_value: int) -> float:
    """将 [-100, 100] 滑块值对称映射为 [0.25, 4.0] 对比度倍率（0 -> 1.0）。"""
    return float(2.0 ** (slider_value / 50.0))


def _array_to_qpixmap(arr_u8: np.ndarray) -> QPixmap:
    """将连续 uint8 数组拷贝转换为 QPixmap，避免悬空缓冲区。"""
    arr = np.ascontiguousarray(arr_u8, dtype=np.uint8)
    h, w = arr.shape[:2]
    if arr.ndim == 2:
        qimg = QImage(arr.data, w, h, w, QImage.Format.Format_Grayscale8)
    elif arr.ndim == 3 and arr.shape[2] == 3:
        qimg = QImage(arr.data, w, h, w * 3, QImage.Format.Format_RGB888)
    elif arr.ndim == 3 and arr.shape[2] == 4:
        qimg = QImage(arr.data, w, h, w * 4, QImage.Format.Format_RGBA8888)
    else:
        raise ValueError(f"Unsupported display array shape: {arr.shape}")
    return QPixmap.fromImage(qimg.copy())


class _ImageGraphicsView(QGraphicsView):
    """支持光标中心缩放、左键平移、双击切换及像素坐标悬停的画布。"""

    zoom_changed = pyqtSignal(float)
    pixel_hovered = pyqtSignal(int, int)
    double_clicked = pyqtSignal()
    resized = pyqtSignal()

    def __init__(self, scene: QGraphicsScene, parent=None):
        super().__init__(scene, parent)
        self.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setBackgroundBrush(QColor(UI["surface"]))
        self.setMouseTracking(True)
        self.viewport().setMouseTracking(True)

    def current_scale(self) -> float:
        return float(self.transform().m11())

    def set_scale(self, factor: float) -> None:
        clamped = max(MIN_SCALE, min(MAX_SCALE, float(factor)))
        self.resetTransform()
        self.scale(clamped, clamped)
        self._emit_scale()

    def _emit_scale(self) -> None:
        scale = self.current_scale()
        self.setRenderHint(
            QPainter.RenderHint.SmoothPixmapTransform,
            scale < FAST_TRANSFORM_THRESHOLD,
        )
        self.zoom_changed.emit(scale)

    def wheelEvent(self, event):
        delta = event.angleDelta().y()
        if delta == 0:
            super().wheelEvent(event)
            return
        step = 1.15 if delta > 0 else (1.0 / 1.15)
        cur = self.current_scale()
        target = max(MIN_SCALE, min(MAX_SCALE, cur * step))
        actual_factor = target / cur if cur > 0 else 1.0
        self.scale(actual_factor, actual_factor)
        self._emit_scale()
        event.accept()

    def mouseMoveEvent(self, event):
        scene_pt = self.mapToScene(event.position().toPoint())
        self.pixel_hovered.emit(int(np.floor(scene_pt.x())), int(np.floor(scene_pt.y())))
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):
        self.pixel_hovered.emit(-1, -1)
        super().leaveEvent(event)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.double_clicked.emit()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.resized.emit()


class ImageViewerWidget(QWidget):
    """显微镜图像预览控件（含外部控制栏与中央画布）。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._image_data: ImageData | None = None
        self._title = ""
        self._vmin = 0.0
        self._vmax = 255.0
        self._fit_mode = True

        self.toolbar = self._build_toolbar()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)

        self._scene = QGraphicsScene(self)
        self._pixmap_item = QGraphicsPixmapItem()
        self._scene.addItem(self._pixmap_item)

        self.view = _ImageGraphicsView(self._scene, self)
        self.view.zoom_changed.connect(self._on_view_zoom_changed)
        self.view.pixel_hovered.connect(self._on_pixel_hovered)
        self.view.double_clicked.connect(self._toggle_fit_actual)
        self.view.resized.connect(self._on_view_resized)

        bottom_bar = QWidget()
        bottom_layout = QHBoxLayout(bottom_bar)
        bottom_layout.setContentsMargins(6, 2, 6, 2)
        bottom_layout.setSpacing(10)

        self.info_label = QLabel("No image loaded")
        self.info_label.setProperty("role", "hint")
        self.pixel_readout_label = QLabel("")
        self.pixel_readout_label.setProperty("role", "hint")

        bottom_layout.addWidget(self.info_label, 1)
        bottom_layout.addWidget(self.pixel_readout_label)

        layout.addWidget(self.view, 1)
        layout.addWidget(bottom_bar)

    def _build_toolbar(self) -> QWidget:
        bar = QWidget()
        bar.setStyleSheet(
            f"""
            QSlider::groove:horizontal {{
                height: 4px;
                background: {UI["border"]};
                border-radius: 2px;
            }}
            QSlider::sub-page:horizontal {{
                background: {UI["accent"]};
                border-radius: 2px;
            }}
            QSlider::handle:horizontal {{
                background: {UI["surface"]};
                border: 1px solid {UI["border_strong"]};
                width: 12px;
                height: 12px;
                margin: -4px 0;
                border-radius: 6px;
            }}
            """
        )
        hl = QHBoxLayout(bar)
        hl.setContentsMargins(2, 0, 2, 0)
        hl.setSpacing(4)

        self.fit_button = QPushButton("Fit")
        self.fit_button.setProperty("variant", "tool")
        self.fit_button.setToolTip("Fit image to window")
        self.fit_button.clicked.connect(self.fit_to_window)

        self.actual_size_button = QPushButton("1:1")
        self.actual_size_button.setProperty("variant", "tool")
        self.actual_size_button.setToolTip("Show at 100% original pixel size")
        self.actual_size_button.clicked.connect(self.zoom_actual_size)

        self.zoom_label = QLabel("100%")
        self.zoom_label.setProperty("role", "hint")
        self.zoom_label.setMinimumWidth(44)
        self.zoom_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.VLine)
        sep.setFixedSize(1, 16)
        sep.setStyleSheet(f"background-color: {UI['border']}; border: none;")

        self.auto_contrast_button = QPushButton("Auto")
        self.auto_contrast_button.setProperty("variant", "tool")
        self.auto_contrast_button.setToolTip("Auto contrast (0.5% - 99.5% percentile stretch)")
        self.auto_contrast_button.clicked.connect(self.apply_auto_contrast)

        bright_lbl = QLabel("Bright")
        bright_lbl.setProperty("role", "hint")
        self.brightness_slider = QSlider(Qt.Orientation.Horizontal)
        self.brightness_slider.setRange(-100, 100)
        self.brightness_slider.setValue(0)
        self.brightness_slider.setFixedWidth(84)
        self.brightness_slider.setToolTip("Preview brightness offset (-100 to +100)")
        self.brightness_slider.valueChanged.connect(self._on_adjustments_changed)

        contrast_lbl = QLabel("Contrast")
        contrast_lbl.setProperty("role", "hint")
        self.contrast_slider = QSlider(Qt.Orientation.Horizontal)
        self.contrast_slider.setRange(-100, 100)
        self.contrast_slider.setValue(0)
        self.contrast_slider.setFixedWidth(84)
        self.contrast_slider.setToolTip("Preview contrast gain (0.25x to 4.0x)")
        self.contrast_slider.valueChanged.connect(self._on_adjustments_changed)

        self.reset_button = QPushButton("Reset")
        self.reset_button.setProperty("variant", "tool")
        self.reset_button.setToolTip("Reset brightness and contrast")
        self.reset_button.clicked.connect(self.reset_adjustments)

        hl.addWidget(self.fit_button)
        hl.addWidget(self.actual_size_button)
        hl.addWidget(self.zoom_label)
        hl.addSpacing(4)
        hl.addWidget(sep)
        hl.addSpacing(4)
        hl.addWidget(self.auto_contrast_button)
        hl.addWidget(bright_lbl)
        hl.addWidget(self.brightness_slider)
        hl.addWidget(contrast_lbl)
        hl.addWidget(self.contrast_slider)
        hl.addWidget(self.reset_button)
        hl.addStretch(1)
        return bar

    def set_image(self, image_data: ImageData, title: str = "") -> None:
        self._image_data = image_data
        self._title = title
        self._vmin, self._vmax = image_data.default_window
        self._reset_sliders_silently()
        self._render_pixmap()
        self._scene.setSceneRect(0, 0, image_data.width, image_data.height)
        self.info_label.setText(
            f"{title}  |  {image_data.width} × {image_data.height} px  |  "
            f"{image_data.bit_depth}-bit {image_data.mode}"
        )
        self.pixel_readout_label.setText("")
        self.fit_to_window()

    def clear(self) -> None:
        self._image_data = None
        self._title = ""
        self._pixmap_item.setPixmap(QPixmap())
        self.info_label.setText("No image loaded")
        self.pixel_readout_label.setText("")

    def fit_to_window(self) -> None:
        self._fit_mode = True
        if self._image_data is None or self._pixmap_item.pixmap().isNull():
            return
        self.view.resetTransform()
        self.view.fitInView(self._pixmap_item, Qt.AspectRatioMode.KeepAspectRatio)
        self._update_zoom_label(self.view.current_scale())

    def zoom_actual_size(self) -> None:
        self._fit_mode = False
        if self._image_data is None:
            return
        self.view.set_scale(1.0)

    def apply_auto_contrast(self) -> None:
        if self._image_data is None:
            return
        self._vmin, self._vmax = compute_auto_window(self._image_data.array)
        self._reset_sliders_silently()
        self._render_pixmap()

    def reset_adjustments(self) -> None:
        if self._image_data is None:
            return
        self._vmin, self._vmax = self._image_data.default_window
        self._reset_sliders_silently()
        self._render_pixmap()

    def format_pixel_readout(self, ix: int, iy: int) -> str:
        if self._image_data is None:
            return ""
        if not (0 <= ix < self._image_data.width and 0 <= iy < self._image_data.height):
            return ""
        val = self._image_data.array[iy, ix]
        if np.ndim(val) == 0:
            return f"x={ix}, y={iy}  |  val={int(val) if np.issubdtype(self._image_data.array.dtype, np.integer) else f'{float(val):.4g}'}"
        if len(val) == 3:
            return f"x={ix}, y={iy}  |  RGB=({int(val[0])}, {int(val[1])}, {int(val[2])})"
        if len(val) >= 4:
            return f"x={ix}, y={iy}  |  RGBA=({int(val[0])}, {int(val[1])}, {int(val[2])}, {int(val[3])})"
        return ""

    def _reset_sliders_silently(self) -> None:
        self.brightness_slider.blockSignals(True)
        self.contrast_slider.blockSignals(True)
        self.brightness_slider.setValue(0)
        self.contrast_slider.setValue(0)
        self.brightness_slider.blockSignals(False)
        self.contrast_slider.blockSignals(False)

    def _on_adjustments_changed(self) -> None:
        self._render_pixmap()

    def _render_pixmap(self) -> None:
        if self._image_data is None:
            return
        arr_u8 = apply_display_adjustments(
            self._image_data.array,
            self._vmin,
            self._vmax,
            brightness=float(self.brightness_slider.value()),
            contrast=_contrast_from_slider(self.contrast_slider.value()),
        )
        pixmap = _array_to_qpixmap(arr_u8)
        mode = (
            Qt.TransformationMode.FastTransformation
            if self.view.current_scale() >= FAST_TRANSFORM_THRESHOLD
            else Qt.TransformationMode.SmoothTransformation
        )
        self._pixmap_item.setTransformationMode(mode)
        self._pixmap_item.setPixmap(pixmap)

    def _toggle_fit_actual(self) -> None:
        if self._fit_mode:
            self.zoom_actual_size()
        else:
            self.fit_to_window()

    def _on_view_zoom_changed(self, scale: float) -> None:
        self._fit_mode = False
        self._pixmap_item.setTransformationMode(
            Qt.TransformationMode.FastTransformation
            if scale >= FAST_TRANSFORM_THRESHOLD
            else Qt.TransformationMode.SmoothTransformation
        )
        self._update_zoom_label(scale)

    def _on_view_resized(self) -> None:
        if self._fit_mode and self._image_data is not None:
            self.fit_to_window()

    def _on_pixel_hovered(self, ix: int, iy: int) -> None:
        self.pixel_readout_label.setText(self.format_pixel_readout(ix, iy))

    def _update_zoom_label(self, scale: float) -> None:
        self.zoom_label.setText(f"{round(scale * 100):.0f}%")
```

- [ ] **Step 4: Run test to verify it passes**

Run: `QT_QPA_PLATFORM=offscreen ./venv/bin/python -m pytest --import-mode=importlib tests/test_image_preview_ui.py -v`
Expected: PASS (1 passed)

- [ ] **Step 5: Commit Task 3**

```bash
git add gui/components/image_viewer.py tests/test_image_preview_ui.py
git commit -m "feat(image): 实现 ImageViewerWidget 缩放平移、读数与对比度控件"
```

---

### Task 4: Main Window Integration, Mode Isolation, and End-to-End Tests

**Files:**
- Modify: `gui/main_window.py:185-282,454-472,508-534,660-721,799-822,1210-1221`
- Modify: `gui/main_window_extension.py:63-70`
- Modify: `tests/test_image_preview_ui.py`

**Interfaces:**
- Consumes: `DATA_EXTENSIONS`, `is_image_file`, `load_image` from `core.image_loader`; `ImageViewerWidget` from `gui.components.image_viewer`
- Produces:
  - `FileExplorerApp.image_viewer: ImageViewerWidget`
  - `FileExplorerApp.header_stack: QStackedWidget`
  - `FileExplorerApp.center_stack: QStackedWidget`
  - `FileExplorerApp._set_view_mode(mode: str)`

- [ ] **Step 1: Add failing main-window integration tests to `tests/test_image_preview_ui.py`**

Append to `tests/test_image_preview_ui.py`:
```python
import h5py
from PIL import Image, TiffImagePlugin
from PyQt6.QtWidgets import QMessageBox

from gui.main_window import FileExplorerApp
from utils.config_manager import ConfigManager
from utils.notes_manager import NotesManager


OME_XML = """<?xml version="1.0" encoding="UTF-8"?>
<OME xmlns="http://www.openmicroscopy.org/Schemas/OME/2015-01">
   <Instrument ID="Instrument:1">
      <Objective ID="Objective:1" Model="20x"/>
   </Instrument>
   <Image ID="Image:0" Name="lipid.tif">
      <AcquisitionDate>2026-11-18T18:39:03</AcquisitionDate>
      <Description>Camera Name: DS-Qi1Mc-U2
Modality: Widefield Fluorescence
Exposure: AE 1.5 s
Gain: 1.20x</Description>
      <Pixels DimensionOrder="XYCZT" ID="Pixels:0" SizeC="1" SizeT="1" SizeX="32" SizeY="24" SizeZ="1" Type="uint8"/>
   </Image>
</OME>
"""


def test_main_window_image_and_timeseries_mode_switching(tmp_path, monkeypatch):
    _app()
    # Isolate user config and notes directories in tmp_path
    cfg_dir = tmp_path / ".npa"
    cfg_dir.mkdir()
    monkeypatch.setattr(
        ConfigManager,
        "__init__",
        lambda self, config_file="config.json": (
            setattr(self, "config_dir", str(cfg_dir)),
            setattr(self, "config_file", str(cfg_dir / config_file)),
            setattr(self, "config", self.load_config()),
        )[-1]
        and None,
    )
    notes_dir = tmp_path / "notes"
    orig_notes_init = NotesManager.__init__
    monkeypatch.setattr(
        NotesManager,
        "__init__",
        lambda self, notes_dir=str(notes_dir): orig_notes_init(self, str(tmp_path / "notes")),
    )

    # Prepare folder containing CSV, H5, OME-TIF, and corrupt PNG
    csv_path = tmp_path / "trace.csv"
    csv_path.write_text("Time,Current\n0.0,1.0\n0.001,1.5\n0.002,1.2\n", encoding="utf-8")

    h5_path = tmp_path / "proc_trace.h5"
    with h5py.File(h5_path, "w") as f:
        f.create_dataset("Current", data=np.array([1.0, 1.5, 1.2]))

    tif_path = tmp_path / "lipid.tif"
    info = TiffImagePlugin.ImageFileDirectory_v2()
    info[270] = OME_XML
    Image.fromarray(np.full((24, 32), 120, dtype=np.uint8), mode="L").save(
        tif_path, tiffinfo=info
    )

    bad_png = tmp_path / "broken.png"
    bad_png.write_bytes(b"corrupted")

    # Avoid modal warnings blocking offscreen test
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: warnings.append(args))

    window = FileExplorerApp()
    window.current_folder = str(tmp_path)
    window.folder_path.setText(str(tmp_path))
    window.load_folder_contents(str(tmp_path))
    window.scan_processed_files()

    names = [window.file_list.item(i).text() for i in range(window.file_list.count())]
    assert "lipid.tif" in names
    assert "trace.csv" in names

    # 1. Load CSV -> timeseries mode
    csv_item = next(
        window.file_list.item(i)
        for i in range(window.file_list.count())
        if window.file_list.item(i).text() == "trace.csv"
    )
    window.on_file_selected(csv_item)
    assert window.center_stack.currentIndex() == 0
    assert window.header_stack.currentIndex() == 0
    assert window.tabs.isTabEnabled(1) is True
    assert window.tabs.isTabEnabled(2) is True
    assert all(btn.isEnabled() for btn in window._timeseries_toolbar_buttons)

    # 2. Load TIF -> switches to image mode and disables timeseries tabs/tools
    window.tabs.setCurrentIndex(1)  # stay on Process tab beforehand
    tif_item = next(
        window.file_list.item(i)
        for i in range(window.file_list.count())
        if window.file_list.item(i).text() == "lipid.tif"
    )
    window.on_file_selected(tif_item)
    assert window.center_stack.currentIndex() == 1
    assert window.header_stack.currentIndex() == 1
    assert window.tabs.currentIndex() == 0
    assert window.tabs.isTabEnabled(1) is False
    assert window.tabs.isTabEnabled(2) is False
    assert all(not btn.isEnabled() for btn in window._timeseries_toolbar_buttons)
    assert "DS-Qi1Mc-U2" in window.details_tab.info_label.toPlainText()
    assert "lipid.tif" in window.notes_tab.info_label.text()

    # 3. Selecting broken image shows warning and preserves current valid image view
    bad_item = next(
        window.file_list.item(i)
        for i in range(window.file_list.count())
        if window.file_list.item(i).text() == "broken.png"
    )
    window.on_file_selected(bad_item)
    assert len(warnings) == 1
    assert window.current_file_path == str(tif_path)
    assert window.center_stack.currentIndex() == 1

    # 4. Selecting processed H5 from right list restores timeseries mode
    proc_item = window.processed_files_widget.files_list.item(0)
    window.processed_files_widget.files_list.setCurrentItem(proc_item)
    window.on_processed_file_selected(proc_item)
    assert window.center_stack.currentIndex() == 0
    assert window.header_stack.currentIndex() == 0
    assert window.tabs.isTabEnabled(1) is True
    assert all(btn.isEnabled() for btn in window._timeseries_toolbar_buttons)

    window.close()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `QT_QPA_PLATFORM=offscreen ./venv/bin/python -m pytest --import-mode=importlib tests/test_image_preview_ui.py -v`
Expected: FAIL with `AttributeError: 'FileExplorerApp' object has no attribute 'center_stack'`

- [ ] **Step 3: Update `gui/main_window.py` and `gui/main_window_extension.py`**

In `gui/main_window.py`:
1. Import `QStackedWidget` from `PyQt6.QtWidgets` and `QPainter, QPixmap, QColor, QPen` from `PyQt6.QtGui`.
2. Import `DATA_EXTENSIONS, is_image_file, load_image` from `core.image_loader` and `ImageViewerWidget` from `gui.components.image_viewer`.
3. Add helper `_create_image_icon()` returning a crisp 16×16 `QIcon` (`self._image_icon`) representing a framed photo/mountain icon using `UI` colors.
4. In `__init__`, replace direct placement of `self.visualizer` and `self.toolbar` with:
   - `self.image_viewer = ImageViewerWidget(self.plot_card)`
   - `self.center_stack = QStackedWidget()` containing `self.visualizer` (0) and `self.image_viewer` (1)
   - `self.header_stack = QStackedWidget()` containing `self.toolbar` (0) and `self.image_viewer.toolbar` (1)
   - Initialize `self._view_mode = "timeseries"`
5. In `createToolbar`, collect `self._timeseries_toolbar_buttons: list[QPushButton]` (the 6 buttons: `Process Data`, `Save Results`, `PSD Analyzer`, `Curve Fit`, `Spikes Detector`, `Histogram`) and store each button's original tooltip in `self._timeseries_toolbar_tooltips: dict[QPushButton, str]`.
6. Add `_set_view_mode(self, mode)`:
   - Switches `header_stack` & `center_stack` between `0` (`"timeseries"`) and `1` (`"image"`).
   - Enables/disables `self.tabs` indices `1` (`Process`) and `2` (`View`); if entering `"image"` while on `1` or `2`, switches to `0` (`Info`).
   - Enables/disables `self._timeseries_toolbar_buttons` and sets `"Available for time-series data files"` when disabled or restores from `self._timeseries_toolbar_tooltips` when enabled.
7. In `load_folder_contents`: accept `ext in DATA_EXTENSIONS or is_image_file(item)` and assign `self._image_icon` when `is_image_file(file_name)` else `self._file_icon`.
8. In `on_file_selected`:
   - If `is_image_file(file_path)`: call `load_image(file_path)`. On failure warn and return untouched. On success clear time-series state (`processed_data`, `data_processor.current_data`, `visualizer.data`, `visualizer.original_data`), update `current_file_path`, switch `_set_view_mode("image")`, call `image_viewer.set_image(image_data, os.path.basename(file_path))`, `details_tab.update_info(info)`, `notes_tab.load_file_note(file_path)`, and `statusBar.showMessage(...)`.
   - Else if `ext in DATA_EXTENSIONS`: call `data_processor.load_file(file_path)`, on success update `current_file_path`, call `_set_view_mode("timeseries")`, and run existing plot/details/notes flow.
9. In `on_processed_file_selected`: on success call `_set_view_mode("timeseries")` before plotting.
10. Update `show_help` in `gui/main_window.py` and `show_about` in `gui/main_window_extension.py` to list supported image extensions.

- [ ] **Step 4: Run full test suite to verify everything passes**

Run: `QT_QPA_PLATFORM=offscreen ./venv/bin/python -m pytest --import-mode=importlib tests/ -v`
Expected: All existing 59 tests + new `test_image_loader.py` + `test_image_preview_ui.py` PASS.

- [ ] **Step 5: Update `Claude.md` and commit**

Update `Claude.md` concisely with the new `core/image_loader.py` & `gui/components/image_viewer.py` feature note on `event_detection`, re-run `QT_QPA_PLATFORM=offscreen ./venv/bin/python -m pytest --import-mode=importlib tests/`, and commit.
