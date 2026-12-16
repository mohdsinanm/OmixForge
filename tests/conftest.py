import pytest, os, sys
sys.path.append(os.getcwd())
from src.__main__ import MainWindow
from unittest.mock import MagicMock
from PyQt6.QtWidgets import QMessageBox


@pytest.fixture(autouse=True)
def auto_confirm_dialogs(monkeypatch):
    """Prevent modal dialogs from blocking pytest UI tests."""
    def auto_click_button(dialog):
        non_destructive_choices = {
            "Continue after closing",
            "Close; encrypt on next login",
            "Continue in background",
        }
        return next(
            (
                button for button in dialog.buttons()
                if button.text() in non_destructive_choices
            ),
            None,
        )

    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *args, **kwargs: QMessageBox.StandardButton.Yes,
    )
    monkeypatch.setattr(QMessageBox, "exec", lambda *_args, **_kwargs: 0)
    monkeypatch.setattr(QMessageBox, "clickedButton", auto_click_button)
    monkeypatch.setattr(
        QMessageBox,
        "information",
        lambda *args, **kwargs: None,
    )
    monkeypatch.setattr(
        QMessageBox,
        "warning",
        lambda *args, **kwargs: None,
    )
    monkeypatch.setattr(
        QMessageBox,
        "critical",
        lambda *args, **kwargs: None,
    )


@pytest.fixture
def get_test_files():
    return {"file_path" : "tests/test_files/text.txt"}

@pytest.fixture
def get_lock_key():
    return {"lock" : "LHDhK3oGRvkiefQnx7OOczTY5Tic_xZ6HcMOc_gmtoM=", "key": "key"}

@pytest.fixture
def sidebar_items():
    return ["Pipeline Dashboard", "Sample Prep", "Pipeline Status", "Settings"]


@pytest.fixture
def mock_initiate():
    """Mock InitiateApp so tests don't hit filesystem/network/system bins."""
    mock = MagicMock(name="InitiateAppMock")

    # What your MainWindow likely expects:
    mock.cache_json_data = {"pipelines": []}
    mock.docker_installed = True
    mock.nextflow_installed = True
    mock.constants = {"SOME_CONST": "value"}

    # If your MainWindow ever calls these:
    mock.load_json_data.return_value = None
    mock.check_docker_installed.return_value = True
    mock.check_nextflow_installed.return_value = True

    return mock

@pytest.fixture
def window(qtbot, mock_initiate):
    app = MainWindow(mock_initiate)
    qtbot.addWidget(app)
    return app
