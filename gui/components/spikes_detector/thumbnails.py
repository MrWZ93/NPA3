"""Gallery thumbnails: which samples a cell shows, down-sampling, scales and drawing (design doc 4.12).

Everything except draw_thumbnail() is plain numpy and can be tested without Qt; draw_thumbnail()
imports Qt when it is called.
"""
import numpy as np

# 类别颜色：白底上都看得清，相邻两色有区分；类别多于颜色数时循环使用
LABEL_COLORS = ("#2f6fde", "#00876f", "#d0457f", "#a8861c", "#6a4ce2", "#a9423f", "#0f7ea8", "#8a5a2b",
                "#5b6770", "#3f8f3a")
NO_LABEL_COLOR = "#9aa3ad"
MARGIN_FACTOR = 0.5         # Fit event：每侧留事件长度的一半
MIN_MARGIN = 10             # …至少这么多个采样点


def label_color(code):
    """Colour of label number `code` (its position in the layer's label list); -1 = no label."""
    return NO_LABEL_COLOR if code is None or code < 0 else LABEL_COLORS[int(code) % len(LABEL_COLORS)]


def event_windows(starts, ends, n_samples, fixed=None):
    """Sample window [lo, hi) of each event's cell.

    fixed=None: the event plus a margin on each side (Fit event).
    fixed=N: N samples centred on the middle of the event, the same for every cell.
    Windows are shifted, not shrunk, at the ends of the recording.
    """
    starts = np.asarray(starts, dtype=np.int64)
    ends = np.asarray(ends, dtype=np.int64)
    n_samples = int(n_samples)
    if fixed is None:
        margin = np.maximum(np.round((ends - starts) * MARGIN_FACTOR).astype(np.int64), MIN_MARGIN)
        return np.maximum(starts - margin, 0), np.minimum(ends + margin, n_samples)
    width = int(min(max(int(fixed), 2), n_samples))
    lo = (starts + ends) // 2 - width // 2
    lo = np.clip(lo, 0, max(n_samples - width, 0))
    return lo, lo + width


def window_extremes(values, lo, hi):
    """(min, max) of values[lo[i]:hi[i]] for every window; NaN where a window has no finite sample."""
    low = np.full(len(lo), np.nan)
    high = np.full(len(lo), np.nan)
    for i, (a, b) in enumerate(zip(lo, hi)):
        piece = values[int(a):int(b)]
        if len(piece):
            with np.errstate(all="ignore"):
                low[i], high[i] = np.fmin.reduce(piece), np.fmax.reduce(piece)
    return low, high


def padded_range(low, high, fraction=0.08):
    """A drawable (lo, hi): padded a little, and never empty."""
    if low is None or high is None or not np.isfinite(low) or not np.isfinite(high):
        return -1.0, 1.0
    low, high = float(low), float(high)
    if high <= low:
        pad = max(abs(low) * 0.05, 1e-12)
        return low - pad, high + pad
    pad = (high - low) * fraction
    return low - pad, high + pad


def minmax_points(values, n_columns):
    """Polyline (x, y) for at most about 2 * n_columns points that keeps every column's extremes.

    x is the sample offset inside `values`. Short inputs are returned unchanged.
    """
    values = np.asarray(values, dtype=float)
    n, n_columns = len(values), max(int(n_columns), 1)
    if n <= 2 * n_columns:
        return np.arange(n, dtype=float), values
    edges = np.linspace(0, n, n_columns + 1).astype(np.int64)
    with np.errstate(all="ignore"):
        low = np.fmin.reduceat(values, edges[:-1])
        high = np.fmax.reduceat(values, edges[:-1])
    x = np.empty(2 * n_columns)
    y = np.empty(2 * n_columns)
    left, right = edges[:-1].astype(float), (edges[1:] - 1).astype(float)
    # 每列画两个点：先低后高还是先高后低，按这一列里先出现哪一个，折线才不会来回折返
    first_is_low = values[edges[:-1]] <= values[edges[1:] - 1]
    x[0::2], x[1::2] = left, right
    y[0::2] = np.where(first_is_low, low, high)
    y[1::2] = np.where(first_is_low, high, low)
    return x, y


def array_at(segments, samples):
    """Values of an array layer [(start, step, values), ...] at `samples` (linear in between, NaN outside)."""
    samples = np.asarray(samples, dtype=float)
    out = np.full(samples.shape, np.nan)
    for start, step, values in segments or ():
        if len(values) == 0:
            continue
        last = start + (len(values) - 1) * step
        inside = (samples >= start) & (samples <= last)
        if inside.any():
            out[inside] = np.interp(samples[inside], start + np.arange(len(values)) * step, values)
    return out


def draw_thumbnail(width, height, pixel_ratio, values, event_offsets, y_range, line_color,
                   baseline=None, span_rgba=(47, 111, 222, 26), baseline_color="#1c7d57"):
    """One cell's trace as a QPixmap.

    values: the samples of the cell's window; event_offsets: (start, end) of the event inside it;
    baseline: None or (value at the first sample, value at the last sample).
    """
    from PyQt6.QtCore import QPointF, QRectF, Qt
    from PyQt6.QtGui import QColor, QPainter, QPen, QPixmap, QPolygonF

    pixmap = QPixmap(max(int(width * pixel_ratio), 1), max(int(height * pixel_ratio), 1))
    pixmap.setDevicePixelRatio(pixel_ratio)
    pixmap.fill(Qt.GlobalColor.transparent)
    n = len(values)
    if n < 2 or width < 4 or height < 4:
        return pixmap
    low, high = y_range
    scale_x = (width - 1) / max(n - 1, 1)
    scale_y = (height - 1) / (high - low) if high > low else 0.0

    def to_y(value):
        return (height - 1) - (np.clip(value, low, high) - low) * scale_y

    painter = QPainter(pixmap)
    try:
        start, end = event_offsets
        # 事件所在的一段：半透明叠色，白底和选中底色上都比两侧略深
        painter.fillRect(QRectF(start * scale_x, 0, max((end - start) * scale_x, 1.0), height), QColor(*span_rgba))
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if baseline is not None and np.all(np.isfinite(baseline)):
            pen = QPen(QColor(baseline_color), 1.0, Qt.PenStyle.DashLine)
            pen.setCosmetic(True)
            painter.setPen(pen)
            painter.drawLine(QPointF(0, float(to_y(baseline[0]))), QPointF(width - 1, float(to_y(baseline[1]))))
        x, y = minmax_points(values, int(width))
        keep = np.isfinite(y)
        pen = QPen(QColor(line_color), 1.1)
        pen.setCosmetic(True)
        painter.setPen(pen)
        if keep.any():
            ys = to_y(y[keep])
            painter.drawPolyline(QPolygonF([QPointF(float(px), float(py)) for px, py in zip(x[keep] * scale_x, ys)]))
    finally:
        painter.end()
    return pixmap
