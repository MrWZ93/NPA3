"""Read modifiers from the current native pointer event, never a stale key cache."""
from PyQt6.QtCore import Qt


def shift_pressed(event):
    gui_event = getattr(event, 'guiEvent', None)
    if gui_event is not None and callable(getattr(gui_event, 'modifiers', None)):
        return bool(gui_event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
    return bool(getattr(event, 'key', None) and 'shift' in event.key)
