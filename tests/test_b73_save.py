"""H5 overwrite decisions, verified replacement and annotation prompts."""
import errno
import logging
import os
import stat
from pathlib import Path

import h5py
import numpy as np
import pytest
from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QApplication, QFileDialog, QMessageBox

from core.data_context import is_generic_channel_name
from core.data_processor import FileDataProcessor
from core.lda_recording import LdaRecording
from tests.test_b4_navigation import window
from tests.test_b73_units import load

YES, NO = QMessageBox.StandardButton.Yes, QMessageBox.StandardButton.No


def _open_result(window, tmp_path, monkeypatch, wait, count=3, lda=False):
    path = tmp_path / "proc_0001.h5"
    x = np.random.default_rng(73).normal(size=8192)
    with h5py.File(path, "w") as h:
        h.attrs["sampling_rate"] = 8192
        if lda:
            LdaRecording({"V (V)": x, "I (pA)": x, "Aux (V)": x, "Time": np.arange(x.size)/8192},
                         [0., 1.], {"Motor Z (µm)": np.array([1., np.nan])}).write_h5(h)
        else:
            for i in range(count):
                h.create_dataset(f"G/Ch{i:02}", data=x+i).attrs["unit_string"] = "nA"
            h.create_dataset("Time", data=np.arange(x.size)/8192)
    assert window.viz_controls_tab.limit_channels_check.isChecked()
    assert window._load_timeseries_file(str(path), is_processed=True)
    wait(window)
    assert window._current_is_processed
    tab = window.processing_tab
    tab.operation_buttons["Low-pass"].click()
    assert window.process_data()
    wait(window)
    tab.filename_input.setText(path.stem)
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a: str(tmp_path))
    return path


@pytest.mark.parametrize("lda", [False, True])
def test_overwrite_prompt_and_result(window, tmp_path, monkeypatch, wait_for_background, lda):
    path = _open_result(window, tmp_path, monkeypatch, wait_for_background, lda=lda)
    original = path.read_bytes()
    before = {k: v.copy() for k, v in window.processed_data.items()}
    answers = iter([NO, YES])
    prompts = []

    def confirm(parent, title, text, buttons, default=None):
        prompts.append((text, default))
        return next(answers)

    monkeypatch.setattr(QMessageBox, "question", confirm)
    with monkeypatch.context() as patch:
        # The omission list must be captured at load, without reopening the source.
        patch.setattr(h5py, "File", lambda *a, **k: pytest.fail("Unexpected H5 read before confirmation"))
        window.processing_tab.save_button.click()
    assert path.read_bytes() == original
    missing = "Aux (V)" if lda else "G/Ch02"
    text, default = prompts[0]
    assert missing in text and "removed" in text and "new file" in text.lower()
    assert default == NO
    window.processing_tab.save_button.click()
    assert prompts[1] == prompts[0]
    assert not window.data_processor.unloaded_channels
    with h5py.File(path) as h:
        assert missing not in h
        if lda:
            assert set(h) == {"V (V)", "I (pA)", "Time", "XE Stage"}
            np.testing.assert_array_equal(h["XE Stage/Z"][:], [1., np.nan])
            np.testing.assert_array_equal(h["XE Stage/Elapsed"][:], [0., 1.])
        else:
            assert set(h["G"]) == {"Ch00", "Ch01"}
        for name, values in before.items():
            np.testing.assert_array_equal(h[name][:], values)


@pytest.mark.parametrize("count,other", [(2, False), (3, True), (15, False)])
def test_overwrite_prompt_scope(window, tmp_path, monkeypatch, wait_for_background, count, other):
    path = _open_result(window, tmp_path, monkeypatch, wait_for_background, count)
    if other:
        path = tmp_path / "other.h5"
        path.write_bytes(b"unrelated")
        window.processing_tab.filename_input.setText(path.stem)
    prompts = []
    defaults = []

    def confirm(parent, title, message, buttons, *default):
        prompts.append(message)
        defaults.append(default)
        return NO

    monkeypatch.setattr(QMessageBox, "question", confirm)
    window.processing_tab.save_button.click()
    original = f'"{path.name}" already exists in the selected folder.\nOverwrite it?'
    if count == 15:
        assert defaults == [(NO,)]
        assert prompts[0].startswith(original)
        assert "G/Ch02" in prompts[0] and "G/Ch14" not in prompts[0] and "13" in prompts[0]
    else:
        assert prompts == [original]
        assert defaults == [()]  # Baseline uses Qt's four-argument overload.


def test_midwrite_failure_in_ui(window, tmp_path, monkeypatch, wait_for_background):
    path = _open_result(window, tmp_path, monkeypatch, wait_for_background)
    contents, files = path.read_bytes(), set(tmp_path.iterdir())
    monkeypatch.setattr(QMessageBox, "question", lambda *a: YES)
    create = h5py.Group.create_dataset
    calls = []

    def fail_second(group, name, *args, **kwargs):
        calls.append(name)
        if len(calls) == 2:
            raise OSError(errno.ENOSPC, "simulated full disk", group.file.filename)
        return create(group, name, *args, **kwargs)

    monkeypatch.setattr(h5py.Group, "create_dataset", fail_second)
    window.processing_tab.save_button.click()
    assert len(calls) == 2
    assert QMessageBox.warning.call_args.args[2] == "Save error: Not enough disk space."
    assert "File saved" not in window.statusBar.currentMessage()
    assert window.processed_data is not None
    assert path.read_bytes() == contents and set(tmp_path.iterdir()) == files


def _processor():
    proc = FileDataProcessor()
    proc.file_path, proc.file_type = "synthetic.csv", ".csv"
    return proc


@pytest.mark.parametrize("fault", ["value", "shape", "extra", "name", "unit_string", "unit_source",
                                   "readback", "replace", "lda_position"])
@pytest.mark.parametrize("existing", [False, True])
def test_failed_save_never_publishes(tmp_path, monkeypatch, fault, existing):
    target = tmp_path / "result.h5"
    if existing:
        target.write_bytes(b"original")
    files = set(tmp_path.iterdir())
    values = np.arange(256.)
    data = {"Group/I (pA)": values}
    if fault == "lda_position":
        data = LdaRecording({"I (pA)": values, "Time": values}, [1., 2.],
                            {"Motor Z (µm)": np.array([0., np.nan])})
    create = h5py.Group.create_dataset
    assign = h5py.AttributeManager.__setitem__

    def changed(group, name, *args, **kwargs):
        if fault == "name":
            name = "Other"
        if fault == "shape":
            kwargs["data"] = kwargs["data"].reshape(16, 16)
        ds = create(group, name, *args, **kwargs)
        if fault == "value" or (fault == "lda_position" and ds.name == "/XE Stage/Z"):
            ds[-1] = -777.
        if fault == "extra":
            create(group, "Unexpected", data=values)
        return ds

    def attribute(attrs, key, value):
        return assign(attrs, key, "wrong" if key == fault else value)

    def reject(*args):
        raise OSError("cannot replace")

    monkeypatch.setattr(h5py.Group, "create_dataset", changed)
    monkeypatch.setattr(h5py.AttributeManager, "__setitem__", attribute)
    if fault == "readback":
        read = h5py.Dataset.__getitem__

        def incorrect(dataset, key):
            value = read(dataset, key)
            value[-1] += 1
            return value

        monkeypatch.setattr(h5py.Dataset, "__getitem__", incorrect)
    if fault == "replace":
        monkeypatch.setattr(os, "replace", reject)
    ok, message = _processor().save_processed_data(data, str(target))
    assert not ok and message.startswith("Save error:")
    assert set(tmp_path.iterdir()) == files
    if existing:
        assert target.read_bytes() == b"original"


def test_new_file_readback_before_replace(tmp_path, monkeypatch):
    target = tmp_path / "new.h5"
    values = np.array([0., -0., 3., np.nan, np.inf])
    events = []
    open_h5, replace = h5py.File, os.replace

    def track_open(filename, mode, *args, **kwargs):
        events.append((mode, Path(filename)))
        return open_h5(filename, mode, *args, **kwargs)

    def track_replace(source, dest):
        events.append(("replace", Path(source)))
        replace(source, dest)

    monkeypatch.setattr(h5py, "File", track_open)
    monkeypatch.setattr(os, "replace", track_replace)
    ok, message = _processor().save_processed_data({"x": values}, str(target))
    assert ok, message
    assert [e for e, _ in events] == ["w", "r", "replace"]
    temp = events[0][1]
    assert temp.parent == tmp_path and temp.name.startswith(".")
    assert all(p == temp for _, p in events) and not temp.exists()
    with open_h5(target) as h:
        assert h["x"][:].tobytes() == values.tobytes()


def test_generic_channel_leaf():
    for name in ("Untitled/Untitled", "Group/Dev1/ai0", "PXI1Slot2/ai0", "CH1", "Unnamed: 1",
                 "g/ch11", "d/UNNAMED: 12", "abc/Channel 2", "p/data"):
        assert is_generic_channel_name(name), name
    for name in ("Data Current", "ai0 (pA)", "Current", "Channel A", "G/CH1-X", "Ch 1"):
        assert not is_generic_channel_name(name), name


def test_custom_tag_banner_and_menu(window, tmp_path):
    x = np.arange(128.)
    tags = {"x (counts)": (x, ""), "I (raw)": (x, "")}
    load(window, tmp_path / "tags.h5", tags)
    assert not window.unit_banner.isVisible() and window.units_action.isEnabled()

    def annotate():
        dialog = QApplication.activeModalWidget()
        dialog.choices["I (raw)"].setCurrentText("pA")
        dialog.accept()

    QTimer.singleShot(0, annotate)
    window.units_action.trigger()
    assert window.analysis_context().channels["I (raw)"].unit == "pA"
    window.set_channel_units({"I (raw)": ""})
    load(window, tmp_path / "mix.h5", {**tags, "Current": (x, "")})
    assert window.unit_banner.isVisible()
    details = window.unit_banner.text() + window.unit_banner.toolTip()
    assert "Current" in window.unit_banner.text() and all(tag not in details for tag in tags)
    window.set_channel_units({"Current": "pA"})
    assert not window.unit_banner.isVisible()


def test_read_only_target_in_ui(window, tmp_path, monkeypatch, wait_for_background, caplog):
    path = _open_result(window, tmp_path, monkeypatch, wait_for_background, count=2)
    contents, files = path.read_bytes(), set(tmp_path.iterdir())
    monkeypatch.setattr(QMessageBox, "question", lambda *args: YES)
    path.chmod(0o444)
    try:
        assert os.access(path.parent, os.W_OK)
        if os.access(path, os.W_OK):
            pytest.skip("Current account can write mode 0444")
        window.processing_tab.save_button.click()
        assert path.read_bytes() == contents and stat.S_IMODE(path.stat().st_mode) == 0o444
        assert set(tmp_path.iterdir()) == files
        assert QMessageBox.warning.call_args.args[2] == "Save error: The target file is read-only."
        assert str(tmp_path) not in caplog.text
        assert "File saved" not in window.statusBar.currentMessage()
    finally:
        path.chmod(0o644)


def test_read_only_checked_before_temp(tmp_path, monkeypatch):
    path = tmp_path / "raw.h5"
    path.write_bytes(b"original")
    files = set(tmp_path.iterdir())
    access = os.access
    monkeypatch.setattr(os, "access",
                        lambda p, mode: False if Path(p) == path and mode == os.W_OK else access(p, mode))
    monkeypatch.setattr(os, "open", lambda *a, **k: pytest.fail("Temporary file opened for read-only target"))
    monkeypatch.setattr(h5py, "File", lambda *a, **k: pytest.fail("H5 writer started on read-only target"))
    ok, msg = _processor().save_processed_data({"I": np.arange(5)}, path)
    assert not ok and msg == "Save error: The target file is read-only."
    assert path.read_bytes() == b"original" and set(tmp_path.iterdir()) == files


@pytest.mark.skipif(os.name != "posix", reason="POSIX permission bits")
@pytest.mark.parametrize("mask", [0o022, 0o027, 0o077])
def test_new_file_mode(tmp_path, mask):
    target = tmp_path / "fresh.h5"
    previous = os.umask(mask)
    try:
        ok, msg = _processor().save_processed_data({"Current": np.arange(8)}, target)
    finally:
        os.umask(previous)
    assert ok, msg
    assert stat.S_IMODE(target.stat().st_mode) == 0o666 & ~mask


@pytest.mark.skipif(os.name != "posix", reason="POSIX modes and symlinks")
@pytest.mark.parametrize("linked", [False, True])
def test_existing_mode_and_symlink(tmp_path, linked):
    folder = tmp_path / "data"
    folder.mkdir()
    target = folder / "raw.h5"
    target.write_bytes(b"original")
    target.chmod(0o640)
    path = target
    if linked:
        path = tmp_path / "link.h5"
        path.symlink_to(target.relative_to(tmp_path))
    x = np.arange(8.)
    ok, msg = _processor().save_processed_data({"Current": x}, path)
    assert ok, msg
    if linked:
        assert path.is_symlink() and path.resolve() == target
    assert stat.S_IMODE(target.stat().st_mode) == 0o640
    with h5py.File(target) as h:
        np.testing.assert_array_equal(h["Current"][:], x)


@pytest.mark.parametrize("key", ["sampling_rate", "source_file", "source_type", "processed_date",
                                 "npa_schema", "signal_order", "channels", "processing_json",
                                 "source_sha256", "npa_version", "npa_commit", "npa_stage"])
def test_root_attribute_mismatch(tmp_path, monkeypatch, key):
    target = tmp_path / "original.h5"
    target.write_bytes(b"original")
    files = set(tmp_path.iterdir())
    values = np.arange(32.)
    data = {"Current": values}
    if key in {"npa_schema", "signal_order"}:
        data = LdaRecording({"I (pA)": values, "Time": values})
    assign = h5py.AttributeManager.__setitem__
    changed = []

    def corrupt(attrs, name, value):
        if name == key:
            changed.append(name)
            value = float(value) * 10 if key == "sampling_rate" else "wrong"
        return assign(attrs, name, value)

    monkeypatch.setattr(h5py.AttributeManager, "__setitem__", corrupt)
    ok, msg = _processor().save_processed_data(data, target)
    assert changed == [key]
    assert not ok and msg.startswith("Save error:")
    assert target.read_bytes() == b"original" and set(tmp_path.iterdir()) == files


@pytest.mark.parametrize("existing", [True, False])
def test_read_only_folder_is_private(tmp_path, caplog, existing):
    directory = tmp_path / "private-folder"
    directory.mkdir()
    target = directory / "source.h5"
    if existing:
        target.write_bytes(b"original")
    directory.chmod(0o555)
    try:
        if os.access(directory, os.W_OK):
            pytest.skip("Current account can write mode 0555")
        ok, msg = _processor().save_processed_data({"Current": np.arange(8)}, target)
        assert not ok and msg == "Save error: Folder is not writable."
        assert str(directory) not in msg + caplog.text
        assert set(directory.iterdir()) == ({target} if existing else set())
        if existing:
            assert target.read_bytes() == b"original"
    finally:
        directory.chmod(0o755)


@pytest.mark.parametrize("exception", [OSError, ValueError, RuntimeError])
def test_untrusted_exception_message_is_private(tmp_path, monkeypatch, caplog, exception):
    target = tmp_path / "private-source.h5"
    files = set(tmp_path.iterdir())

    def fail(*args, **kwargs):
        raise exception(f"cannot open {target}")

    monkeypatch.setattr(h5py, "File", fail)
    ok, msg = _processor().save_processed_data({"I": np.arange(8)}, target)
    assert not ok and msg.startswith("Save error:")
    assert str(tmp_path) not in msg + caplog.text
    assert set(tmp_path.iterdir()) == files
    assert caplog.record_tuples == [
        ("core.h5_save", logging.WARNING, f"stage=write exception={exception.__name__}")
    ]


@pytest.mark.parametrize("stage,owner,method", [
    ("permission_check", os, "access"),
    ("write", h5py.Group, "create_dataset"),
    ("readback", h5py.Dataset, "__getitem__"),
    ("replace", os, "replace"),
])
def test_save_warning_is_private(tmp_path, monkeypatch, caplog, stage, owner, method):
    target = tmp_path / "private-source.h5"
    target.write_bytes(b"original")

    def fail(*args, **kwargs):
        raise OSError(errno.EIO, "PrivateChannel value 123.45", str(target))

    monkeypatch.setattr(owner, method, fail)
    ok, msg = _processor().save_processed_data({"PrivateChannel": np.array([123.45])}, target)
    assert not ok and msg == "Save error: Could not save the H5 file."
    assert target.read_bytes() == b"original"
    assert caplog.record_tuples == [
        ("core.h5_save", logging.WARNING, f"stage={stage} exception=OSError errno={errno.EIO}")
    ]
    assert caplog.records[0].exc_info is None
    assert all(private not in caplog.text for private in (str(tmp_path), target.name, "PrivateChannel", "123.45"))


def test_empty_data_error(tmp_path):
    target = tmp_path / "empty.h5"
    files = set(tmp_path.iterdir())
    ok, msg = _processor().save_processed_data({}, target)
    assert not ok and msg == "Save error: No data to save"
    assert set(tmp_path.iterdir()) == files
