"""
Spikes Detector Package - 峰值检测器包

SpikesDetectorDialog  旧版四标签页窗口（1E、1F 完成前仍在使用）
SpikesWorkbench       NPA4 的新窗口（一条 trace + 图层）

两个类都在第一次用到时才导入，这样不依赖 Qt 的模块（如 session.py）可以单独导入和测试。
"""


def __getattr__(name):
    if name == "SpikesDetectorDialog":
        from .spikes_detector_dialog import SpikesDetectorDialog
        return SpikesDetectorDialog
    if name == "SpikesWorkbench":
        from .window import SpikesWorkbench
        return SpikesWorkbench
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
