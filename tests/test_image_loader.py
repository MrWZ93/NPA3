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
    arr16 = np.arange(16 * 20, dtype=np.uint16).reshape(16, 20) * 100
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


def test_compute_auto_window_grayscale_rgb_and_constant():
    from core.image_loader import compute_auto_window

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
    from core.image_loader import apply_display_adjustments

    orig = np.array([[0, 128, 255]], dtype=np.uint8)
    snap = orig.copy()

    ident = apply_display_adjustments(orig, 0.0, 255.0, brightness=0.0, contrast=1.0)
    assert ident.flags["C_CONTIGUOUS"]
    assert ident.dtype == np.uint8
    assert np.array_equal(ident, orig)

    bright = apply_display_adjustments(orig, 0.0, 255.0, brightness=50.0, contrast=1.0)
    assert bright[0, 0] > 0 and bright[0, 1] > 128 and bright[0, 2] == 255
    assert np.array_equal(orig, snap)

    stretched = apply_display_adjustments(
        np.array([[40, 100, 160]], dtype=np.uint8), 50.0, 150.0
    )
    assert list(stretched[0]) == [0, 128, 255]

    rgba = np.array([[[50, 100, 150, 42]]], dtype=np.uint8)
    out_rgba = apply_display_adjustments(rgba, 0.0, 255.0, brightness=50.0, contrast=2.0)
    assert out_rgba.shape == (1, 1, 4)
    assert out_rgba[0, 0, 3] == 42
