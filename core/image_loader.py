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
    return str(value).strip().lower() not in _INVALID_OME_VALUES


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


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
        target_key = key_map.get(k.strip())
        v = v.strip()
        if target_key and _is_valid_meta_value(v) and target_key not in meta:
            meta[target_key] = v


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

    objectives = []
    for elem in root.iter():
        if _local_name(elem.tag) == "Objective":
            model = (elem.attrib.get("Model") or "").strip()
            mag = (elem.attrib.get("NominalMagnification") or "").strip()
            if _is_valid_meta_value(model):
                objectives.append(model)
            elif _is_valid_meta_value(mag) and mag != "1":
                objectives.append(f"{mag}x")

    image_elem = next(
        (elem for elem in root.iter() if _local_name(elem.tag) == "Image"),
        None,
    )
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


def _format_file_size(size_bytes: int) -> str:
    if size_bytes >= 1024 * 1024:
        return f"{size_bytes / (1024 * 1024):.2f} MB"
    return f"{size_bytes / 1024:.1f} KB"


def _pillow_to_array(im: Image.Image) -> tuple[np.ndarray, str, int, tuple[float, float]]:
    """将打开的 Pillow 图像转换为独立只读 NumPy 数组并推导位深与默认窗口。"""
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
            and all(isinstance(v, (int, float)) and v > 1 for v in dpi)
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


def _map_channels_u8(
    values: np.ndarray, vmin: float, span: float, brightness_offset: float, contrast_gain: float
) -> np.ndarray:
    norm = (values.astype(np.float32) - vmin) / span
    adj = (norm - 0.5) * contrast_gain + 0.5 + brightness_offset
    return np.clip(np.rint(adj * 255.0), 0, 255).astype(np.uint8)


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
        out = np.empty_like(array, dtype=np.uint8)
        out[:, :, :3] = _map_channels_u8(
            array[:, :, :3], vmin, span, brightness_offset, contrast_gain
        )
        out[:, :, 3] = np.clip(array[:, :, 3], 0, 255).astype(np.uint8)
        return np.ascontiguousarray(out)

    out = _map_channels_u8(array, vmin, span, brightness_offset, contrast_gain)
    return np.ascontiguousarray(out)
