"""Shared byte comparison for source verification, H5 readback and replay."""
import numpy as np


def same_array_bytes(left, right, cancelled=None):
    """Compare an array with another array or an H5 dataset in 4 MiB row blocks."""
    if left.shape != right.shape or left.dtype != right.dtype:
        return False
    if left.ndim:
        row_bytes = left.nbytes // max(1, len(left))
        rows = max(1, (4 << 20) // max(1, row_bytes))
        blocks = (slice(i, i + rows) for i in range(0, len(left), rows))
    else:
        # Ellipsis retains a zero-dimensional array's byte order on both sides.
        blocks = [Ellipsis]
    for block in blocks:
        if cancelled is not None and cancelled.is_set():
            return False
        # Preserve signed zero and NaN payloads, including in strided inputs.
        a = np.ascontiguousarray(left[block]).view(np.uint8)
        b = np.ascontiguousarray(right[block]).view(np.uint8)
        if not np.array_equal(a, b):
            return False
    return True
