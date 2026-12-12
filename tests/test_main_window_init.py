"""Main window shutdown after an interrupted constructor."""
import pytest
from PyQt6.QtGui import QCloseEvent
from PyQt6.QtWidgets import QApplication


def test_close_after_menu_setup_interrupted():
    from gui.main_window import FileExplorerApp

    class InterruptedWindow(FileExplorerApp):
        def setup_menu_bar(self):
            super().setup_menu_bar()
            raise RuntimeError("menu setup interrupted")

    app = QApplication.instance() or QApplication([])
    window = InterruptedWindow.__new__(InterruptedWindow)
    with pytest.raises(RuntimeError, match="menu setup interrupted"):
        window.__init__()

    # Call directly so pytest can catch any exception escaping the Qt handler.
    event = QCloseEvent()
    event.ignore()
    window.closeEvent(event)
    assert event.isAccepted()
    window.deleteLater()
    app.processEvents()
