"""Save readback and replay must preserve every bit of each H5 sample."""
import h5py
import numpy as np
import pytest

from core.data_processor import FileDataProcessor
from core.lda_recording import LdaRecording
from core.processing_chain import replay_saved_h5, replay_saved_steps


# Adjacent pairs have equal numerical values under equal_nan=True, but different bits.
BITS = [0, 0x8000000000000000, 0x7ff8000000000001, 0x7ff8000000000002]
CHANGES = [pytest.param(0, id="zero-sign"), pytest.param(2, id="nan-payload")]


@pytest.fixture(params=["ordinary", "lda"])
def recording(tmp_path, request):
    source = tmp_path / "raw.h5"
    samples = np.array(BITS, dtype=np.uint64).view(np.float64)
    with h5py.File(source, "w") as h:
        h.attrs["sampling_rate"] = 1000
        if request.param == "lda":
            clock = np.arange(4.) / 1000
            LdaRecording({"I (pA)": samples, "Time": clock}, clock,
                         {"Motor Z (µm)": samples}).write_h5(h)
            name = "XE Stage/Z"
        else:
            name = "A"
            h[name] = samples
    processor = FileDataProcessor()
    ok, data, _ = processor.load_file(source, compute_fingerprint=True)
    assert ok
    return processor, data, name, source, tmp_path / "saved.h5"


def test_exact_save_and_replay(recording):
    processor, data, name, source, target = recording
    ok, message = processor.save_processed_data(data, target, steps=[])
    assert ok, message
    expected = np.array(BITS, dtype=np.uint64).tobytes()
    with h5py.File(target) as h:
        assert h[name][:].tobytes() == expected
        if isinstance(data, LdaRecording):
            assert h["I (pA)"][:].tobytes() == expected
        replay_saved_steps(data, [], 1000, saved_h5=h)
    replay = replay_saved_h5(source, target)
    signal = "I (pA)" if isinstance(data, LdaRecording) else "A"
    assert replay[signal].tobytes() == expected


def _change_bits(ds, index):
    ds[index:index + 1] = np.array([BITS[index + 1]], dtype=np.uint64).view(np.float64)
    assert ds[index:index + 1].view(np.uint64)[0] == BITS[index + 1]


@pytest.mark.parametrize("index", CHANGES)
def test_readback_rejects_changed_bits(recording, monkeypatch, index):
    processor, data, name, _, target = recording
    target.write_bytes(b"original")
    create = h5py.Group.create_dataset

    def altered(group, key, *args, **kwargs):
        ds = create(group, key, *args, **kwargs)
        if key == name:
            _change_bits(ds, index)
        return ds

    monkeypatch.setattr(h5py.Group, "create_dataset", altered)
    ok, message = processor.save_processed_data(data, target, steps=[])
    assert not ok and message == "Save error: H5 sample values do not match"
    assert target.read_bytes() == b"original"
    assert not list(target.parent.glob(".npa-*.tmp"))


@pytest.mark.parametrize("index", CHANGES)
@pytest.mark.parametrize("entry", ["steps", "disk"])
def test_replay_rejects_changed_bits(recording, index, entry):
    processor, data, name, source, target = recording
    assert processor.save_processed_data(data, target, steps=[])[0]
    with h5py.File(target, "r+") as h:
        _change_bits(h[name], index)
    with pytest.raises(ValueError, match="Replay mismatch: H5 sample values do not match"):
        if entry == "disk":
            replay_saved_h5(source, target)
        else:
            with h5py.File(target) as h:
                replay_saved_steps(data, [], 1000, saved_h5=h)


def test_strided_big_endian_readback_and_replay(tmp_path, monkeypatch):
    target = tmp_path / "saved.h5"
    # Two float64 columns per row, with one row beyond the first 4 MiB.
    values = np.zeros(((1 << 18) + 1, 4), dtype=">f8")[:, ::2]
    values[-1, 1] = -0.
    processor = FileDataProcessor()
    processor.file_path, processor.file_type = "raw.h5", ".h5"
    sizes = []
    read = h5py.Dataset.__getitem__

    def observed(ds, key):
        block = read(ds, key)
        sizes.append(block.nbytes)
        return block

    monkeypatch.setattr(h5py.Dataset, "__getitem__", observed)
    assert processor.save_processed_data(values, target, steps=[])[0]
    assert sizes == [4 << 20, 16]
    with h5py.File(target, "r+") as h:
        assert h["data"].dtype == values.dtype
        replay_saved_steps(values, [], 1000, saved_h5=h)
        h["data"][-1, 1] = 0.
        with pytest.raises(ValueError, match="sample values"):
            replay_saved_steps(values, [], 1000, saved_h5=h)
    assert sizes == [4 << 20, 16] * 3


def test_scalar_and_empty_array_readback(tmp_path):
    data = {"scalar": np.array(-0., dtype=">f8"), "empty": np.empty((0, 2), dtype="i4")}
    processor = FileDataProcessor()
    processor.file_path, processor.file_type = "raw.h5", ".h5"
    target = tmp_path / "saved.h5"
    assert processor.save_processed_data(data, target, steps=[])[0]
    with h5py.File(target, "r+") as h:
        replay_saved_steps(data, [], 1000, saved_h5=h)
        h["scalar"][()] = 0.
        with pytest.raises(ValueError, match="sample values"):
            replay_saved_steps(data, [], 1000, saved_h5=h)


@pytest.mark.parametrize("dtype", ["S4", "U4", object, h5py.string_dtype()])
def test_unsupported_string_arrays_not_published(tmp_path, dtype):
    processor = FileDataProcessor()
    processor.file_path, processor.file_type = "raw.h5", ".h5"
    target = tmp_path / "saved.h5"
    ok, _ = processor.save_processed_data({"A": np.array(["abc"], dtype=dtype)}, target, steps=[])
    assert not ok and not target.exists()
