"""Main window shutdown after an interrupted constructor."""
import pytest
from PyQt6.QtGui import QCloseEvent
from PyQt6.QtWidgets import QApplication


@pytest.mark.parametrize("stage", ["ConfigManager", "ImageViewerWidget", "_assemble_panels"])
def test_close_after_early_init_failure(stage, monkeypatch, caplog, capsys):
    from gui import main_window

    def interrupt(*args):
        raise RuntimeError("interrupted")

    app = QApplication.instance() or QApplication([])
    cls = main_window.FileExplorerApp
    monkeypatch.setattr(cls if stage == "_assemble_panels" else main_window, stage, interrupt)
    window = cls.__new__(cls)
    with pytest.raises(RuntimeError, match="interrupted"):
        window.__init__()

    cleaned = []
    if stage != "ConfigManager":
        monkeypatch.setattr(window.data_processor, "replace_data", cleaned.append)
        monkeypatch.setattr(window.config_manager, "update_config",
                            lambda key, value: cleaned.append(key))
    if stage == "_assemble_panels":
        monkeypatch.setattr(window.processed_files_widget, "cancel_pending_load",
                            lambda: cleaned.append("cancel"))
        monkeypatch.setattr(window.image_viewer, "clear", lambda: cleaned.append("clear"))

    event = QCloseEvent()
    event.ignore()
    window.closeEvent(event)
    assert event.isAccepted()
    window.deleteLater()
    app.processEvents()
    assert "AttributeError" not in caplog.text + capsys.readouterr().err
    if stage != "ConfigManager":
        assert None in cleaned and "window_size" in cleaned
        assert "splitter_sizes" not in cleaned and "sampling_rate" not in cleaned
    if stage == "_assemble_panels":
        assert "cancel" in cleaned and "clear" in cleaned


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
