import json
import os
from types import SimpleNamespace

from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtGui import QCloseEvent
from PyQt6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QFrame, QLabel, QToolButton, QLineEdit, QTabWidget, QComboBox, QPushButton, QApplication, QTableWidgetItem

from src.core.about_page.about import AboutPage
from src.core.dashboard.pipeline_dashboard import PipelineDashboard
from src.core.dashboard.pipeline_import_tab.pipeline_import import PipelineImport
from src.core.dashboard.pipeline_dash_tab.local_pipeline import PipelineLocal
from src.core.dashboard.pipeline_dash_tab.pipeline_args import _find_pipeline_schema
from src.core.dashboard.pipeline_dash_tab.pipeline_card import PipelineCard
from src.core.dashboard.pipeline_editor_tab.pipeline_editor import PipelineEditorTab, PipelineDataCard as EditorDataCard
from src.utils.widgets.filetree import FilesTreeWidget
from src.utils.widgets import fileview as fileview_module
from src.core.plugin_manager.plugin_page import PluginsPage
from src.core.plugin_manager.plugin_installer_tabs.manage_tab import ManageTab
from src.core.plugin_manager.plugin_installer_tabs.store_tab import StoreTab
from src.core.profile_page.profile import ProfilePage
from src.core.profile_page.startup_page import AccessModePage
from src.core.sample.sample_page import Sample
from src.core.sample.sample_prep_tab.sample_prep import SamplePrepPage
from src.core.sample.ena_fastq_downloader_tab.ena_fastq_downloader import ENAFastqDownloader
from src.core.settings_page.sections.folder_path_section import FolderPathsSection
from src.core.settings_page.settings import SettingsPage
from src.core.status_page.results.run_results import PipelineResultsPage, PipelineDataCard as ResultsDataCard
from src.utils.nfcore_utils import NfcoreUtils
from src.utils.widgets.fileview import FileViewerWindow


def test_store_tab_has_install_button_per_plugin(qtbot, monkeypatch, tmp_path):
    monkeypatch.setattr(
        "src.core.plugin_manager.plugin_installer_tabs.store_tab.get_plugins_dir",
        lambda: tmp_path,
    )

    store = SimpleNamespace(plugin_manager=SimpleNamespace(), main_window=SimpleNamespace())
    tab = StoreTab(store)
    qtbot.addWidget(tab)
    tab.available_plugins = ["alpha.py", "beta.py"]
    tab.filter_plugins("")

    assert tab.list_widget.count() == 2
    buttons = tab.list_widget.findChildren(QPushButton)
    assert len(buttons) >= 2
    assert all(button.text() == "" for button in buttons)
    assert all(button.width() == 42 and button.height() == 40 for button in buttons)


def test_manage_tab_has_delete_button_per_plugin(qtbot, monkeypatch, tmp_path):
    monkeypatch.setattr(
        "src.core.plugin_manager.plugin_installer_tabs.manage_tab.get_plugins_dir",
        lambda: tmp_path,
    )
    (tmp_path / "alpha.py").write_text("# alpha", encoding="utf-8")
    (tmp_path / "beta.py").write_text("# beta", encoding="utf-8")

    store = SimpleNamespace(plugin_manager=SimpleNamespace(), main_window=SimpleNamespace())
    tab = ManageTab(store)
    qtbot.addWidget(tab)
    tab.refresh_installed_plugins()

    assert tab.list_widget.count() == 2
    buttons = tab.list_widget.findChildren(QPushButton, "deletePluginButton")
    assert len(buttons) == 2
    assert all(button.text() == "" for button in buttons)
    assert all(button.width() == 42 and button.height() == 40 for button in buttons)
    assert any(button.toolTip() == "Delete alpha.py" for button in buttons)
    assert any(button.toolTip() == "Delete beta.py" for button in buttons)


def test_plugin_sidebar_item_can_be_removed_and_readded(window, monkeypatch):
    monkeypatch.setattr("src.__main__.PluginManager.load_all", lambda *_args: None)
    window.load_main_app()

    window.add_plugin_sidebar_item("Sidebar Removal Test")
    window.add_plugin_sidebar_item("Sidebar Order Test")

    window.remove_plugin_sidebar_item("Sidebar Removal Test")

    assert window.plugin_insert_row == window.sidebar_list.row(window.plugin_header) + 2
    assert [
        window.sidebar_list.item(row).data(Qt.ItemDataRole.UserRole)
        for row in range(window.sidebar_list.count())
    ].count(("plugin", "Sidebar Removal Test")) == 0

    window.add_plugin_sidebar_item("Sidebar Removal Test")
    assert window.sidebar_list.item(window.plugin_insert_row - 1).data(
        Qt.ItemDataRole.UserRole
    ) == ("plugin", "Sidebar Removal Test")


def test_sample_prep_column_rename_is_an_explicit_option(qtbot, monkeypatch):
    sample_prep = SamplePrepPage()
    qtbot.addWidget(sample_prep)
    rename_calls = []
    monkeypatch.setattr(
        sample_prep, "edit_column_header", lambda column: rename_calls.append(column)
    )

    sample_prep.table.horizontalHeader().sectionClicked.emit(1)
    sample_prep.table.horizontalHeader().sectionDoubleClicked.emit(1)
    assert rename_calls == []

    sample_prep.table.setCurrentCell(0, 1)
    rename_button = next(
        button
        for button in sample_prep.findChildren(QPushButton)
        if button.text() == "Rename Column"
    )
    rename_button.click()

    assert rename_calls == [1]


def test_sample_tool_titles_use_shared_section_heading_style(qtbot):
    sample_prep = SamplePrepPage()
    ena_downloader = ENAFastqDownloader()
    qtbot.addWidget(sample_prep)
    qtbot.addWidget(ena_downloader)
    sample_prep.resize(800, 600)
    ena_downloader.resize(800, 600)
    sample_prep.show()
    ena_downloader.show()
    qtbot.wait(10)

    sample_prep_title = sample_prep.findChild(QLabel, "dashboardSectionTitle")
    ena_downloader_title = ena_downloader.findChild(QLabel, "dashboardSectionTitle")

    assert sample_prep_title.text() == "Sample Preparation - Data Table"
    assert ena_downloader_title.text() == "ENA FASTQ Downloader"
    assert sample_prep.layout().contentsMargins().left() == 18
    assert sample_prep.layout().contentsMargins().top() == 18
    assert ena_downloader.layout().contentsMargins().left() == 18
    assert ena_downloader.layout().contentsMargins().top() == 18
    assert sample_prep_title.mapTo(sample_prep, QPoint(0, 0)).x() == 18
    assert ena_downloader_title.mapTo(ena_downloader, QPoint(0, 0)).x() == 18


def test_pipeline_import_action_buttons_have_equal_width(qtbot):
    widget = PipelineImport()
    qtbot.addWidget(widget)

    assert widget.url_import_btn.minimumWidth() == widget.btn.minimumWidth()
    assert widget.url_import_btn.maximumWidth() == widget.btn.maximumWidth()


def test_ena_downloader_marks_failed_files_for_retry(qtbot):
    downloader = ENAFastqDownloader()
    qtbot.addWidget(downloader)
    downloader.successful_results = [{
        "accession": "SRR1",
        "fastq_urls": ["https://example.test/read1.fastq.gz"],
    }]
    downloader.results_table.setRowCount(1)
    downloader.results_table.setItem(0, 1, QTableWidgetItem("SRR1"))
    downloader.results_table.setItem(0, 5, QTableWidgetItem("Ready"))
    downloader.download_results = {"https://example.test/read1.fastq.gz": False}

    downloader._update_download_statuses()

    assert downloader.results_table.item(0, 5).text() == "Failed (1/1)"


def test_pipeline_card_repeated_click_does_not_reload_current_pipeline(
    qtbot, monkeypatch
):
    import src.core.dashboard.pipeline_dash_tab.local_pipeline as local_pipeline_module

    monkeypatch.setattr(
        local_pipeline_module,
        "run_shell_command",
        lambda _: SimpleNamespace(stdout=""),
    )
    monkeypatch.setattr(local_pipeline_module, "json_read", lambda _: {})
    page = PipelineLocal()
    qtbot.addWidget(page)
    page.current_pipeline_name = "nf-core/demo"
    page.info_worker_thread = SimpleNamespace(isRunning=lambda: True)

    def unexpected_worker(_name):
        raise AssertionError("Repeated click started another info worker")

    monkeypatch.setattr(local_pipeline_module, "PipelineInfoWorker", unexpected_worker)

    page.on_card_clicked("nf-core/demo")
    page.show()
    page.info_worker_thread = SimpleNamespace(isRunning=lambda: False)
    page._loaded_pipeline_name = "nf-core/demo"
    page.details_box.show()
    QApplication.processEvents()
    page.on_card_clicked("nf-core/demo")

    assert page.current_pipeline_name == "nf-core/demo"


def test_file_tree_keeps_multiqc_plot_directories_expandable(tmp_path, qtbot):
    for folder, filename in (
        ("pdf", "plot.pdf"),
        ("png", "plot.png"),
        ("svg", "plot.svg"),
    ):
        folder_path = tmp_path / "multiqc_plots" / folder
        folder_path.mkdir(parents=True)
        (folder_path / filename).write_bytes(b"plot")

    tree_widget = FilesTreeWidget(
        str(tmp_path / "multiqc_plots"),
        allowed_exts=[".pdf", ".png", ".svg"],
    )
    qtbot.addWidget(tree_widget)

    root_item = tree_widget.tree.topLevelItem(0)
    assert [root_item.child(index).text(0) for index in range(root_item.childCount())] == [
        "pdf", "png", "svg"
    ]
    assert all(root_item.child(index).childCount() == 1 for index in range(3))


def test_file_tree_opens_pdf_in_windows_from_wsl(tmp_path, qtbot, monkeypatch):
    pdf_path = tmp_path / "plot.pdf"
    pdf_path.write_bytes(b"pdf")
    tree_widget = FilesTreeWidget(str(tmp_path), allowed_exts=[".pdf"])
    qtbot.addWidget(tree_widget)
    item = tree_widget.tree.topLevelItem(0).child(0)
    calls = []
    path_conversions = []

    def convert_to_windows_path(*args, **kwargs):
        path_conversions.append((args, kwargs))
        return SimpleNamespace(stdout=r"\\wsl.localhost\Ubuntu\tmp\plot.pdf")

    monkeypatch.setenv("WSL_DISTRO_NAME", "Ubuntu")
    monkeypatch.setattr(
        fileview_module.subprocess,
        "run",
        convert_to_windows_path,
    )
    monkeypatch.setattr(
        fileview_module.subprocess,
        "Popen",
        lambda args: calls.append(args),
    )

    tree_widget._on_item_double_clicked(item, 0)

    assert path_conversions == [(
        (["wslpath", "-w", str(pdf_path)],),
        {"check": True, "capture_output": True, "text": True},
    )]
    assert calls == [[
        "explorer.exe",
        r"\\wsl.localhost\Ubuntu\tmp\plot.pdf",
    ]]


def test_external_file_uses_qt_opener_outside_wsl(monkeypatch):
    opened_urls = []
    monkeypatch.delenv("WSL_DISTRO_NAME", raising=False)
    monkeypatch.delenv("WSL_INTEROP", raising=False)
    monkeypatch.setattr(fileview_module.platform, "release", lambda: "6.8.0-linux")
    monkeypatch.setattr(
        fileview_module.QDesktopServices,
        "openUrl",
        lambda url: opened_urls.append(url) or True,
    )

    fileview_module.open_file_externally("/tmp/plot.pdf")

    assert len(opened_urls) == 1
    assert opened_urls[0].toLocalFile() == "/tmp/plot.pdf"


def test_external_file_falls_back_to_qt_when_wsl_bridge_is_unavailable(monkeypatch):
    opened_urls = []

    def missing_wslpath(*args, **kwargs):
        raise FileNotFoundError("wslpath")

    monkeypatch.setenv("WSL_DISTRO_NAME", "Ubuntu")
    monkeypatch.setattr(
        fileview_module.subprocess,
        "run",
        missing_wslpath,
    )
    monkeypatch.setattr(
        fileview_module.QDesktopServices,
        "openUrl",
        lambda url: opened_urls.append(url) or True,
    )

    fileview_module.open_file_externally("/tmp/plot.pdf")

    assert len(opened_urls) == 1
    assert opened_urls[0].toLocalFile() == "/tmp/plot.pdf"


def test_png_file_viewer_loads_image_not_text(tmp_path, qtbot):
    from PyQt6.QtGui import QImage

    image_path = tmp_path / "plot.png"
    image = QImage(8, 6, QImage.Format.Format_RGB32)
    image.fill(Qt.GlobalColor.red)
    assert image.save(str(image_path))

    viewer = FileViewerWindow(str(image_path))
    qtbot.addWidget(viewer)

    assert viewer.image_label.pixmap() is not None
    assert viewer.image_label.pixmap().size().width() == 8
    assert not hasattr(viewer, "editor")


def test_close_prompt_respects_run_mode_permissions(window, monkeypatch):
    import src.__main__ as main_module

    class Prompt:
        class Icon:
            Question = object()

        class ButtonRole:
            AcceptRole = object()
            DestructiveRole = object()
            RejectRole = object()

        instances = []
        selected_button = None

        def __init__(self, _parent):
            self.buttons = []
            self.instances.append(self)

        def setWindowTitle(self, _title):
            pass

        def setText(self, _text):
            pass

        def setIcon(self, _icon):
            pass

        def addButton(self, label, _role):
            self.buttons.append(label)
            return label

        def exec(self):
            pass

        def clickedButton(self):
            return self.selected_button or self.buttons[0]

    monkeypatch.setattr(main_module, "QMessageBox", Prompt)
    app = QApplication.instance()
    monkeypatch.setattr(app, "cred", None, raising=False)
    monkeypatch.setattr(PipelineLocal, "active_runs", {"demo_run"})

    local_pipeline = SimpleNamespace(
        processes={
            "demo_run": {
                "proc": SimpleNamespace(poll=lambda: 0),
                "metadata": {"encrypted": False},
            }
        },
        active_runs=PipelineLocal.active_runs,
        _pid_is_running=lambda *_args: False,
        _encrypting_runs=set(),
        completed_detached_runs={},
        cancel_active_runs=lambda: None,
    )
    local_pipeline.get_active_run_names = lambda: PipelineLocal.get_active_run_names(
        local_pipeline
    )
    window._main_ui_loaded = True
    window.pipeline_dashboard = SimpleNamespace(local_pipeline_tab=local_pipeline)
    cleanup_calls = []
    window.plugin_manager = SimpleNamespace(unload_all=lambda: cleanup_calls.append(True))

    window.closeEvent(QCloseEvent())
    assert Prompt.instances[-1].buttons == [
        "Continue after closing", "Cancel runs and close", "Keep app open"
    ]

    local_pipeline.processes["demo_run"]["metadata"]["encrypted"] = True
    access_page_calls = []
    window.show_access_page = lambda: access_page_calls.append(True)
    window.closeEvent(QCloseEvent())
    assert Prompt.instances[-1].buttons == [
        "Log out and cancel from private mode", "Keep app open"
    ]
    assert access_page_calls

    app.cred = {"user": "private-user", "password": "test-password"}
    window.closeEvent(QCloseEvent())
    assert "Cancel runs and close" in Prompt.instances[-1].buttons
    assert "Close; encrypt on next login" in Prompt.instances[-1].buttons

    app.cred = None
    local_pipeline.processes["demo_run"]["metadata"]["encrypted"] = False
    Prompt.selected_button = "Keep app open"
    cleanup_count = len(cleanup_calls)

    first_close = QCloseEvent()
    window.closeEvent(first_close)
    assert not first_close.isAccepted()

    second_close = QCloseEvent()
    window.closeEvent(second_close)
    assert not second_close.isAccepted()
    assert len(Prompt.instances) == 5
    assert len(cleanup_calls) == cleanup_count


def test_instance_confirmation_dialogs_choose_non_destructive_action(qtbot):
    from PyQt6.QtWidgets import QMessageBox

    prompt = QMessageBox()
    qtbot.addWidget(prompt)
    continue_button = prompt.addButton(
        "Continue after closing", QMessageBox.ButtonRole.AcceptRole
    )

    prompt.exec()

    assert prompt.clickedButton() is continue_button


def test_public_session_cannot_cancel_private_pipeline_run(qtbot, monkeypatch):
    import src.core.dashboard.pipeline_dash_tab.local_pipeline as local_pipeline_module

    app = QApplication.instance()
    monkeypatch.setattr(app, "cred", None, raising=False)
    cancel_calls = []
    information_calls = []
    local_pipeline = SimpleNamespace(
        current_run_name="private_run",
        processes={"private_run": {"metadata": {"encrypted": True}, "detached": True}},
        _can_cancel_run=lambda run_name: PipelineLocal._can_cancel_run(local_pipeline, run_name),
        _cancel_detached_run=lambda run_name: cancel_calls.append(run_name),
        run_btn=SimpleNamespace(setEnabled=lambda _enabled: None),
        cancel_btn=SimpleNamespace(setEnabled=lambda _enabled: None),
    )
    monkeypatch.setattr(
        local_pipeline_module.QMessageBox,
        "information",
        lambda *args: information_calls.append(args),
    )

    PipelineLocal.on_cancel_clicked(local_pipeline)

    assert not cancel_calls
    assert information_calls


def test_public_logout_can_switch_to_private_mode_for_private_run(window, monkeypatch):
    import src.__main__ as main_module

    class Prompt:
        class Icon:
            Question = object()

        class ButtonRole:
            AcceptRole = object()
            DestructiveRole = object()
            RejectRole = object()

        instances = []

        def __init__(self, _parent):
            self.buttons = []
            self.instances.append(self)

        def setWindowTitle(self, _title):
            pass

        def setText(self, _text):
            pass

        def setIcon(self, _icon):
            pass

        def addButton(self, label, _role):
            self.buttons.append(label)
            return label

        def exec(self):
            pass

        def clickedButton(self):
            return self.buttons[0]

    monkeypatch.setattr(main_module, "QMessageBox", Prompt)
    app = QApplication.instance()
    monkeypatch.setattr(app, "cred", None, raising=False)
    cancel_calls = []
    local_pipeline = SimpleNamespace(
        get_active_run_names=lambda: ["demo_run"],
        processes={"demo_run": {"metadata": {"encrypted": True}}},
        cancel_active_runs=lambda: cancel_calls.append(True),
    )
    window.pipeline_dashboard = SimpleNamespace(local_pipeline_tab=local_pipeline)
    logout_calls = []
    window.show_access_page = lambda: logout_calls.append(True)

    window.logout_to_startup()

    assert app.cred is None
    assert logout_calls
    assert Prompt.instances[-1].buttons == [
        "Log out to cancel from private mode", "Stay here"
    ]
    assert not cancel_calls


def test_private_logout_can_leave_run_in_background(window, monkeypatch):
    import src.__main__ as main_module

    class Prompt:
        class Icon:
            Question = object()

        class ButtonRole:
            AcceptRole = object()
            DestructiveRole = object()
            RejectRole = object()

        def __init__(self, _parent):
            self.buttons = []

        def setWindowTitle(self, _title):
            pass

        def setText(self, _text):
            pass

        def setIcon(self, _icon):
            pass

        def addButton(self, label, _role):
            self.buttons.append(label)
            return label

        def exec(self):
            pass

        def clickedButton(self):
            return self.buttons[0]

    monkeypatch.setattr(main_module, "QMessageBox", Prompt)
    app = QApplication.instance()
    monkeypatch.setattr(app, "cred", {"user": "private-user"}, raising=False)
    cancel_calls = []
    local_pipeline = SimpleNamespace(
        get_active_run_names=lambda: ["demo_run"],
        processes={"demo_run": {"metadata": {"encrypted": True}}},
        cancel_active_runs=lambda: cancel_calls.append(True),
    )
    window.pipeline_dashboard = SimpleNamespace(local_pipeline_tab=local_pipeline)
    logout_calls = []
    window.show_access_page = lambda: logout_calls.append(True)

    window.logout_to_startup()

    assert app.cred is None
    assert logout_calls
    assert not cancel_calls


def test_public_pipeline_logout_keeps_existing_choices(window, monkeypatch):
    import src.__main__ as main_module

    class Prompt:
        class Icon:
            Question = object()

        class ButtonRole:
            AcceptRole = object()
            DestructiveRole = object()
            RejectRole = object()

        def __init__(self, _parent):
            self.buttons = []

        def setWindowTitle(self, _title):
            pass

        def setText(self, _text):
            pass

        def setIcon(self, _icon):
            pass

        def addButton(self, label, _role):
            self.buttons.append(label)
            return label

        def exec(self):
            pass

        def clickedButton(self):
            return self.buttons[0]

    monkeypatch.setattr(main_module, "QMessageBox", Prompt)
    app = QApplication.instance()
    monkeypatch.setattr(app, "cred", None, raising=False)
    cancel_calls = []
    local_pipeline = SimpleNamespace(
        get_active_run_names=lambda: ["demo_run"],
        processes={"demo_run": {"metadata": {"encrypted": False}}},
        cancel_active_runs=lambda: cancel_calls.append(True),
    )
    window.pipeline_dashboard = SimpleNamespace(local_pipeline_tab=local_pipeline)
    logout_calls = []
    window.show_access_page = lambda: logout_calls.append(True)

    window.logout_to_startup()

    assert logout_calls
    assert not cancel_calls


def test_ui_nextflow_environment_enables_offline_mode(monkeypatch):
    import src.core.dashboard.pipeline_dash_tab.local_pipeline as local_pipeline_module

    monkeypatch.delenv("NXF_OFFLINE", raising=False)
    monkeypatch.setenv("OMIXFORGE_TEST_ENV", "preserved")
    environment = local_pipeline_module._nextflow_environment()

    assert environment["NXF_OFFLINE"] == "1"
    assert environment["OMIXFORGE_TEST_ENV"] == "preserved"
    assert "NXF_OFFLINE" not in os.environ

    monkeypatch.setenv("NXF_OFFLINE", "1")
    online_environment = local_pipeline_module._nextflow_environment(False)
    assert "NXF_OFFLINE" not in online_environment
    assert os.environ["NXF_OFFLINE"] == "1"

    assert local_pipeline_module._pipeline_parameters(
        {"input": "samples.csv", "offline_mode": False}
    ) == {"input": "samples.csv"}


def test_pipeline_args_dialog_defaults_to_offline_mode(qtbot, monkeypatch, tmp_path):
    import src.core.dashboard.pipeline_dash_tab.pipeline_args as pipeline_args_module

    monkeypatch.setattr(pipeline_args_module, "json_read", lambda _path: {})
    dialog = pipeline_args_module.PipelineArgsDialog(
        "nf-core/demo",
        str(tmp_path),
        {"local path": str(tmp_path)},
    )
    qtbot.addWidget(dialog)

    assert dialog.offline_mode_checkbox.isChecked()
    assert dialog.get_config()["offline_mode"] is True
    dialog.offline_mode_checkbox.setChecked(False)
    assert dialog.get_config()["offline_mode"] is False


def test_pipeline_schema_is_found_in_nextflow_clone(tmp_path):
    schema_path = tmp_path / "clones" / "revision" / "nextflow_schema.json"
    schema_path.parent.mkdir(parents=True)
    schema_path.write_text("{}", encoding="utf-8")

    assert _find_pipeline_schema(tmp_path) == schema_path

def test_starts_on_access_page(window):
    assert window.centralWidget().__class__.__name__ == "AccessModePage"
    title = window.findChild(QLabel, "titleLabel")
    assert title.text() == "Your science,\nin motion."
    brand_name = window.findChild(QLabel, "brandName")
    assert brand_name.text() == "OmixForge"

    subtitleLabel = window.findChild(QLabel, "subtitleLabel")
    assert subtitleLabel.text() == (
        "Bring samples, pipelines, and results together in one calm workspace.\n"
        "Build a reproducible path from raw data to discovery."
    )


def test_public_access_button(window):
    start_button = window.findChild(QPushButton, "publicStartButton")
    assert start_button is not None
    assert start_button.text() == "Open workspace"


def test_access_page_uses_original_padding(window):
    margins = window.access_page.layout().contentsMargins()
    assert margins.left() == 56
    assert margins.right() == 56
    assert margins.bottom() == 30


def test_private_access_button(window):
    private_button = window.findChild(QToolButton, "privateModeButton")
    assert private_button is not None
    assert not private_button.icon().isNull()
    assert "encrypted" in private_button.toolTip().lower()


def test_public_mode_loads_main_ui(window, sidebar_items):
    # test the public mode ui has all the sidebar elements
    window.access_page.public_selected.emit()

    list_widget = window.sidebar.widget()

    assert window._main_ui_loaded is True
    assert list_widget

    for i in sidebar_items:
        items = list_widget.findItems(i, Qt.MatchFlag.MatchExactly)
        assert items[0].text() == i

def test_sidebar_navigation_pipeline_status(window, qtbot):
    # Load the main UI
    window.access_page.public_selected.emit()

    list_widget = window.sidebar.widget()

    # Find the target list item (may have badge)
    pipeline_status_item = None
    for i in range(list_widget.count()):
        item = list_widget.item(i)
        if item.text().startswith("Pipeline Status"):
            pipeline_status_item = item
            break
    assert pipeline_status_item, "Pipeline Status item not found in sidebar"

    # Click the item visually where it is rendered
    rect = list_widget.visualItemRect(pipeline_status_item)
    qtbot.mouseClick(
        list_widget.viewport(),
        Qt.MouseButton.LeftButton,
        pos=rect.center()
    )

    # Verify page switched
    assert window.stack.currentWidget() is window.pipeline_status.widget


def test_sidebar_navigation_pipeline_dashboard(window, qtbot):
    # Load the main UI
    window.access_page.public_selected.emit()

    list_widget = window.sidebar.widget()

    # Find the target list item
    items = list_widget.findItems("Pipeline Dashboard", Qt.MatchFlag.MatchExactly)
    assert items, "Pipeline Dashboard item not found in sidebar"
    pipeline_dash_item = items[0]

    # Click the item visually where it is rendered
    rect = list_widget.visualItemRect(pipeline_dash_item)
    qtbot.mouseClick(
        list_widget.viewport(),
        Qt.MouseButton.LeftButton,
        pos=rect.center()
    )

    # Verify page switched
    assert window.stack.currentWidget() is window.pipeline_dashboard.widget


def test_sidebar_navigation_sample_prep(window, qtbot):
    # Load the main UI
    window.access_page.public_selected.emit()

    list_widget = window.sidebar.widget()

    # Find the target list item
    items = list_widget.findItems("Sample Prep", Qt.MatchFlag.MatchExactly)
    assert items, "Sample Prep item not found in sidebar"
    sample_prep_page_item = items[0]

    # Click the item visually where it is rendered
    rect = list_widget.visualItemRect(sample_prep_page_item)
    qtbot.mouseClick(
        list_widget.viewport(),
        Qt.MouseButton.LeftButton,
        pos=rect.center()
    )

    # Verify page switched
    assert window.stack.currentWidget() is window.sample_prep_page.widget


def test_sidebar_navigation_settings_page(window, qtbot):
    # Load the main UI
    window.access_page.public_selected.emit()

    list_widget = window.sidebar.widget()

    # Find the target list item
    items = list_widget.findItems("Settings", Qt.MatchFlag.MatchExactly)
    assert items, "Settings page item not found in sidebar"
    settings_page_item = items[0]

    # Click the item visually where it is rendered
    rect = list_widget.visualItemRect(settings_page_item)
    qtbot.mouseClick(
        list_widget.viewport(),
        Qt.MouseButton.LeftButton,
        pos=rect.center()
    )

    # Verify page switched
    assert window.stack.currentWidget() is window.settings_page.widget


def test_check_pipeline_import_page(window, qtbot, monkeypatch):
    sample_pipelines = [
        SimpleNamespace(
            name="demo",
            full_name="nf-core/demo",
            description="Demo workflow",
            topics=["demo", "test"],
            archived=False,
        )
    ]
    monkeypatch.setattr(NfcoreUtils, "get_pipelines", lambda self: sample_pipelines)

    window.show()
    window.access_page.public_selected.emit()
    QApplication.processEvents()

    list_widget = window.sidebar.widget()
    window.badge_label.setText("1")
    window.badge_label.show()
    QApplication.processEvents()
    status_rect = window.sidebar_list.visualItemRect(window.pipeline_status_item)
    badge_center_y = window.badge_label.mapTo(
        window.sidebar_list.viewport(), window.badge_label.rect().center()
    ).y()
    status_widget = window.sidebar_list.itemWidget(window.pipeline_status_item)
    assert abs(badge_center_y - status_rect.center().y()) <= 1, (
        f"badge={window.badge_label.geometry()}, row={status_rect}, "
        f"widget={status_widget.geometry()}, "
        f"widget_in_viewport={status_widget.mapTo(window.sidebar_list.viewport(), status_widget.rect().topLeft())}"
    )

    items = list_widget.findItems("Pipeline Dashboard", Qt.MatchFlag.MatchExactly)
    assert items, "Pipeline Dashboard item not found in sidebar"
    pipeline_dash_item = items[0]

    rect = list_widget.visualItemRect(pipeline_dash_item)
    qtbot.mouseClick(list_widget.viewport(), Qt.MouseButton.LeftButton, pos=rect.center())

    dashboard = window.pipeline_dashboard.widget
    assert window.stack.currentWidget() is dashboard

    tab = dashboard.findChild(QTabWidget)
    tabbar = tab.tabBar()
    for i in range(tab.count()):
        if tab.tabText(i) == "Import":
            rect = tabbar.tabRect(i)
            qtbot.mouseClick(tab.tabBar(), Qt.MouseButton.LeftButton, pos=rect.center())

    assert tab.currentIndex() == 1, "Not on the import tab"

    refresh_btn = dashboard.findChild(QPushButton, "refersh_pipeline")
    assert refresh_btn is not None, "Could not find refresh button"
    qtbot.mouseClick(refresh_btn, Qt.MouseButton.LeftButton)

    combo = dashboard.findChild(QComboBox, "select_pipelines_box")
    assert combo is not None, "Could not find combobox"
    qtbot.waitUntil(lambda: combo.count() > 0, timeout=15000)
    assert combo.count() > 0, "Pipeline list did not populate"
    assert combo.findText("demo") != -1, "Expected demo pipeline in the mocked results"

    combo.setCurrentIndex(combo.findText("demo"))
    QApplication.processEvents()

    def get_import_btn():
        return dashboard.findChild(QPushButton, "import_selected_pipeline")

    qtbot.waitUntil(lambda: get_import_btn() is not None, timeout=15000)
    assert get_import_btn() is not None, "Could not find import button"


def test_pipeline_import_search_filters_name_and_topic(qtbot):
    import_tab = PipelineImport()
    qtbot.addWidget(import_tab)
    import_tab._on_pipelines_ready([
        SimpleNamespace(
            name="rnaseq",
            full_name="nf-core/rnaseq",
            description="RNA workflow",
            topics=["transcriptomics"],
            archived=False,
        ),
        SimpleNamespace(
            name="chipseq",
            full_name="nf-core/chipseq",
            description="ChIP workflow",
            topics=["epigenomics"],
            archived=False,
        ),
    ])

    import_tab.search_input.setText("EPI")

    assert import_tab.combobox.count() == 1
    assert import_tab.combobox.currentText() == "chipseq"
    assert import_tab.status_label.text() == "Showing 1 of 2 workflows."

    import_tab.search_input.setText("rnaseq")
    assert import_tab.combobox.count() == 1
    assert import_tab.combobox.currentText() == "rnaseq"

    import_tab.search_input.setText("no-match")

    assert import_tab.combobox.count() == 0
    assert "Adjust or clear your search" in import_tab.status_label.text()


def test_pipeline_import_empty_state_keeps_controls_at_top(qtbot):
    import_tab = PipelineImport()
    qtbot.addWidget(import_tab)
    import_tab.resize(1000, 600)
    import_tab.show()
    QApplication.processEvents()

    title = import_tab.content.findChild(QLabel, "dashboardSectionTitle")
    assert title is not None
    assert title.height() < 50
    assert import_tab.url_input.y() < 100
    assert import_tab.status_label.height() < 60


def test_download_checkbox_renders_a_check_mark(qtbot):
    from PyQt6.QtGui import QImage
    from PyQt6.QtWidgets import QCheckBox, QStyle, QStyleOptionButton
    from src.assets.stylesheet import global_style_sheet

    checkbox = QCheckBox()
    checkbox.setStyleSheet(global_style_sheet())
    checkbox.setChecked(True)
    checkbox.resize(30, 24)
    qtbot.addWidget(checkbox)
    checkbox.show()
    QApplication.processEvents()

    option = QStyleOptionButton()
    checkbox.initStyleOption(option)
    indicator = checkbox.style().subElementRect(
        QStyle.SubElement.SE_CheckBoxIndicator, option, checkbox
    )
    image = QImage(checkbox.size(), QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    checkbox.render(image)

    white_pixels = sum(
        image.pixelColor(x, y).red() > 220
        and image.pixelColor(x, y).green() > 220
        and image.pixelColor(x, y).blue() > 220
        for x in range(indicator.left(), indicator.right() + 1)
        for y in range(indicator.top(), indicator.bottom() + 1)
    )
    assert white_pixels > 0


def test_pipeline_import_empty_results_offer_refresh_guidance(qtbot):
    import_tab = PipelineImport()
    qtbot.addWidget(import_tab)

    import_tab._on_pipelines_ready([])

    assert import_tab.combobox.count() == 0
    assert "refresh to try again" in import_tab.status_label.text()


def test_git_import_error_shows_inline_retry_guidance(qtbot, monkeypatch):
    import src.core.dashboard.pipeline_import_tab.pipeline_import as import_module

    monkeypatch.setattr(import_module, "show_error_dialog", lambda *_args, **_kwargs: None)
    import_tab = PipelineImport()
    qtbot.addWidget(import_tab)

    import_tab._on_git_import_error("connection timed out")

    assert "Check the repository URL and your network connection" in import_tab.status_label.text()
    assert import_tab.url_import_btn.isEnabled()


def test_access_page_requirement_warning_on_missing_tools():
    page = AccessModePage(False, False)
    texts = [label.text() for label in page.findChildren(QLabel) if label.text()]
    assert "Oops — Requirements Missing" in texts
    assert any("Docker" in text for text in texts)
    assert any("Nextflow" in text for text in texts)


def test_profile_page_renders_signup_form(monkeypatch):
    monkeypatch.setattr("src.core.profile_page.profile.file_exists", lambda path: False)
    page = ProfilePage()
    assert page.findChild(QPushButton, "backButton") is not None
    assert page.findChild(QLineEdit, "inputField") is not None
    assert page.findChild(QPushButton, "loginButton") is not None
    assert page.findChild(QPushButton, "loginButton").text() == "Sign Up"


def test_about_page_is_populated():
    page = AboutPage()
    labels = [label.text() for label in page.findChildren(QLabel) if label.text()]
    assert page.findChild(QLabel, "dashboardTitle").text() == "About"
    assert any(
        button.text() == "View / Export Application Log"
        for button in page.findChildren(QPushButton)
    )
    assert any("OmixForge" in text for text in labels)
    assert any("Version:" in text for text in labels)
    assert any("License" in text for text in labels)
    assert any("Authors & Contributors" in text for text in labels)


def test_sample_page_has_expected_tabs():
    page = Sample()
    assert page.findChild(QLabel, "dashboardTitle").text() == "Sample Prep"
    tab_widget = page.findChild(QTabWidget)
    assert tab_widget is not None
    assert tab_widget.tabText(0) == "Sample Prep"
    assert tab_widget.tabText(1) == "ENA Fastq Downloader"


def test_plugins_page_can_register_and_show_widget():
    page = PluginsPage(object())
    assert page.findChild(QLabel, "dashboardTitle").text() == "Plugins"
    widget = QWidget()
    widget.setObjectName("plugin_widget")
    page.add_plugin_widget("Alpha", widget)
    page.show_plugin("Alpha")
    assert page.stack.currentWidget() is widget
    assert page.findChild(QLabel, "dashboardTitle").text() == "Alpha"


def test_settings_page_save_and_load_round_trip(tmp_path, monkeypatch):
    config_dir = tmp_path / "config"
    config_file = config_dir / "app.config"

    import src.core.settings_page.settings as settings_module

    monkeypatch.setattr(settings_module, "CONFIG_DIR", config_dir)
    monkeypatch.setattr(settings_module, "CONFIG_FILE", config_file)

    page = SettingsPage()
    assert page.findChild(QLabel, "dashboardTitle").text() == "Settings"
    page.folder_section.data_dir.setText("/tmp/data")
    page.folder_section.run_dir.setText("/tmp/run")
    page.folder_section.pipeline_runs.setText("/tmp/pipeline-runs")
    page.folder_section.sample_prep_dir.setText("/tmp/sample")

    page.server_section.add_server()
    server = page.server_section.servers[0]
    server.name_edit.setText("Test Server")
    server.host_edit.setText("example.com")
    server.port_edit.setText("2222")
    server.username_edit.setText("demo-user")
    server.key_edit.setText("/tmp/key.pem")

    page.save_settings()

    assert config_file.exists()
    loaded = json.loads(config_file.read_text())
    assert loaded["folders"]["DATA_DIR"] == "/tmp/data"
    assert loaded["server"][0]["host"] == "example.com"

    restored = SettingsPage()
    assert restored.folder_section.data_dir.text() == "/tmp/data"
    assert restored.server_section.servers[0].host_edit.text() == "example.com"


def test_settings_folder_path_inputs_are_aligned(qtbot):
    section = FolderPathsSection()
    qtbot.addWidget(section)
    section.resize(900, 250)
    section.show()
    QApplication.processEvents()

    inputs = [
        section.data_dir,
        section.run_dir,
        section.pipeline_runs,
        section.sample_prep_dir,
    ]
    assert len({field.geometry().left() for field in inputs}) == 1


def test_pipeline_cards_scroll_after_fifteenth_pipeline(qtbot, monkeypatch):
    import src.core.dashboard.pipeline_dash_tab.local_pipeline as local_pipeline_module

    monkeypatch.setattr(
        local_pipeline_module,
        "run_shell_command",
        lambda _: SimpleNamespace(stdout=""),
    )
    monkeypatch.setattr(local_pipeline_module, "json_read", lambda _: {})

    page = PipelineLocal()
    qtbot.addWidget(page)
    page.resize(900, 600)
    page.show()

    page.pipelines = [f"nf-core/test-{index}" for index in range(15)]
    page.render_cards()
    QApplication.processEvents()
    assert page.cards_scroll.verticalScrollBar().maximum() == 0

    page.pipelines.append("nf-core/test-15")
    page.render_cards()
    QApplication.processEvents()
    assert page.cards_scroll.verticalScrollBar().maximum() > 0


def test_access_page_renders_mode_controls(qtbot):
    page = AccessModePage(True, True)
    qtbot.addWidget(page)
    page.resize(800, 600)
    page.show()
    QApplication.processEvents()

    assert page.findChild(QWidget, "public_access_card") is None
    assert page.findChild(QWidget, "private_access_card") is None
    assert page.public_start_button.text() == "Open workspace"
    assert not page.private_mode_button.icon().isNull()
    assert page.public_start_button.minimumWidth() == 190
    assert page.public_start_button.size().height() == 48
    assert page.private_mode_button.size().width() == 154
    assert page.private_mode_button.size().height() == 48
    assert page.private_mode_button.y() > page.findChild(QLabel, "titleLabel").y()
    margins = page.layout().contentsMargins()
    assert margins.left() == 56
    assert margins.bottom() == 30


def test_access_mode_buttons_emit_their_existing_signals(qtbot):
    page = AccessModePage(True, True)
    qtbot.addWidget(page)

    with qtbot.waitSignal(page.private_selected, timeout=1000):
        page.private_mode_button.click()
    with qtbot.waitSignal(page.public_selected, timeout=1000):
        page.public_start_button.click()
    page.loading_spinner.stop_loading()


def test_pipeline_dashboard_has_expected_tabs(monkeypatch):
    import src.core.dashboard.pipeline_dash_tab.local_pipeline as local_module
    monkeypatch.setattr(local_module, "run_shell_command", lambda *_args, **_kwargs: SimpleNamespace(stdout="demo\n"))
    monkeypatch.setattr(local_module, "json_read", lambda *_args, **_kwargs: {"folders": {"RUN_DIR": "/tmp", "PIPELINES_RUNS": "/tmp", "SAMPLE_PREP_DIR": "/tmp"}})

    page = PipelineDashboard()
    assert page.findChild(QLabel, "dashboardTitle").text() == "Pipeline workspace"
    tab_widget = page.findChild(QTabWidget)
    assert tab_widget is not None
    assert tab_widget.tabText(0) == "Pipeline"
    assert tab_widget.tabText(1) == "Import"
    assert tab_widget.tabText(2) == "Pipeline Editor"
    assert page.findChild(PipelineLocal) is not None


def test_pipeline_local_editor_and_results_pages_render_cards(monkeypatch, tmp_path):
    import src.core.dashboard.pipeline_dash_tab.local_pipeline as local_module
    import src.core.dashboard.pipeline_editor_tab.pipeline_editor as editor_module
    import src.core.status_page.results.run_results as results_module

    monkeypatch.setattr(local_module, "json_read", lambda *_args, **_kwargs: {"folders": {"RUN_DIR": str(tmp_path), "PIPELINES_RUNS": str(tmp_path), "SAMPLE_PREP_DIR": str(tmp_path)}})
    monkeypatch.setattr(local_module, "run_shell_command", lambda *_args, **_kwargs: SimpleNamespace(stdout="demo\n"))

    monkeypatch.setattr(editor_module, "json_read", lambda *_args, **_kwargs: {"folders": {"PIPELINE_DIR": str(tmp_path)}})
    monkeypatch.setattr(editor_module, "list_files_in_directory", lambda *_args, **_kwargs: ["editor_pipeline"])

    monkeypatch.setattr(results_module, "json_read", lambda *_args, **_kwargs: {"folders": {"RUN_DIR": str(tmp_path)}})
    monkeypatch.setattr(results_module, "list_files_in_directory", lambda *_args, **_kwargs: ["result_run"])

    local_page = PipelineLocal()
    assert any(card.name == "demo" for card in local_page.findChildren(PipelineCard))

    editor_page = PipelineEditorTab()
    assert any(card.name == "editor_pipeline" for card in editor_page.findChildren(EditorDataCard))

    results_page = PipelineResultsPage()
    assert any(card.name == "result_run" for card in results_page.findChildren(ResultsDataCard))


def test_installed_pipeline_cards_resize_with_four_column_grid(
    qtbot, monkeypatch, tmp_path,
):
    import src.core.dashboard.pipeline_dash_tab.local_pipeline as local_module

    monkeypatch.setattr(
        local_module,
        "json_read",
        lambda *_args, **_kwargs: {
            "folders": {
                "RUN_DIR": str(tmp_path),
                "PIPELINES_RUNS": str(tmp_path),
                "SAMPLE_PREP_DIR": str(tmp_path),
            }
        },
    )
    monkeypatch.setattr(
        local_module,
        "run_shell_command",
        lambda *_args, **_kwargs: SimpleNamespace(
            stdout="first\nsecond\nthird\nfourth\n"
        ),
    )

    page = PipelineLocal()
    qtbot.addWidget(page)
    page.resize(1000, 700)
    page.show()
    qtbot.wait(50)
    cards = page.findChildren(PipelineCard)

    assert len(cards) == 4
    assert [page.cards_grid.getItemPosition(i) for i in range(4)] == [
        (0, 0, 1, 1),
        (0, 1, 1, 1),
        (0, 2, 1, 1),
        (0, 3, 1, 1),
    ]
    assert all(card.height() == 70 for card in cards)
    narrow_width = cards[0].width()

    page.resize(1400, 700)
    qtbot.wait(50)

    assert cards[0].width() > narrow_width


def test_pipeline_editor_refresh_is_manual(qtbot, monkeypatch):
    import src.core.dashboard.pipeline_editor_tab.pipeline_editor as editor_module

    pipeline_lists = iter([["first"], ["first", "second"]])
    monkeypatch.setattr(editor_module, "json_read", lambda *_args, **_kwargs: {})
    monkeypatch.setattr(
        editor_module,
        "list_files_in_directory",
        lambda *_args, **_kwargs: next(pipeline_lists),
    )

    page = PipelineEditorTab()
    qtbot.addWidget(page)

    assert not hasattr(page, "_refresh_timer")
    assert len(page.findChildren(EditorDataCard)) == 1
    page.findChild(QPushButton, "refreshPipelineEditorButton").click()
    assert len(page.findChildren(EditorDataCard)) == 2


def test_pipeline_status_page_has_expected_tabs_and_cards(tmp_path, monkeypatch):
    from src.core.status_page.pipeline_status import PipelineStatus
    from src.core.status_page.status.run_status import PipelineCard

    run_dir = tmp_path / "runs"
    run_dir.mkdir(exist_ok=True)
    (run_dir / "demo_run.log").write_text("<<exit-code:0>>\ncompleted successfully\n")

    import src.core.status_page.status.run_status as run_status_module
    monkeypatch.setattr(run_status_module, "CONFIG_FILE", tmp_path / "app.config")
    monkeypatch.setattr(run_status_module, "PIPELINES_RUNS", str(run_dir))
    monkeypatch.setattr(run_status_module, "RUN_DIR", str(run_dir))
    monkeypatch.setattr(run_status_module, "json_read", lambda *_args, **_kwargs: {"folders": {"RUN_DIR": str(run_dir), "PIPELINES_RUNS": str(run_dir)}})

    page = PipelineStatus()
    assert page.findChild(QLabel, "dashboardTitle").text() == "Pipeline Status"
    tab_widget = page.findChild(QTabWidget)
    assert tab_widget is not None
    assert tab_widget.tabText(0) == "Status"
    assert tab_widget.tabText(1) == "Results"

    cards = page.findChildren(PipelineCard)
    assert any(card.name == "demo_run.log" for card in cards)


def test_pipeline_status_cards_resize_with_four_column_grid(
    qtbot, monkeypatch, tmp_path,
):
    import src.core.status_page.status.run_status as run_status_module

    monkeypatch.setattr(run_status_module, "CONFIG_FILE", tmp_path / "app.config")
    monkeypatch.setattr(run_status_module, "json_read", lambda *_args, **_kwargs: {})
    monkeypatch.setattr(
        run_status_module,
        "list_files_in_directory",
        lambda *_args, **_kwargs: ["first.log", "second.log", "third.log", "fourth.log"],
    )
    monkeypatch.setattr(run_status_module, "read_from_file", lambda *_args, **_kwargs: "")

    page = run_status_module.PipelineRunStatus()
    qtbot.addWidget(page)
    page.resize(1000, 700)
    page.show()
    qtbot.wait(50)
    cards = page.findChildren(run_status_module.PipelineCard)

    assert len(cards) == 4
    assert [page.cards_grid.getItemPosition(i) for i in range(4)] == [
        (0, 0, 1, 1),
        (0, 1, 1, 1),
        (0, 2, 1, 1),
        (0, 3, 1, 1),
    ]
    assert all(card.height() == 90 for card in cards)
    narrow_width = cards[0].width()

    page.resize(1400, 700)
    qtbot.wait(50)

    assert cards[0].width() > narrow_width


def test_pipeline_status_summary_counts_and_refreshes_statuses(
    qtbot, monkeypatch, tmp_path,
):
    import src.core.status_page.status.run_status as run_status_module

    statuses = {
        "failed-one.log": "FAILED",
        "failed-two.log": "FAILED",
        "cancelled.log": "CANCELLED",
        "completed.log": "COMPLETED",
        "running.log": "RUNNING",
    }
    monkeypatch.setattr(run_status_module, "CONFIG_FILE", tmp_path / "app.config")
    monkeypatch.setattr(run_status_module, "json_read", lambda *_args, **_kwargs: {})
    monkeypatch.setattr(
        run_status_module,
        "list_files_in_directory",
        lambda *_args, **_kwargs: list(statuses),
    )
    monkeypatch.setattr(run_status_module, "read_from_file", lambda *_args, **_kwargs: "")
    monkeypatch.setattr(
        run_status_module.PipelineRunStatus,
        "_run_card_status",
        lambda _self, name, _content: (statuses[name], None),
    )

    page = run_status_module.PipelineRunStatus()
    qtbot.addWidget(page)
    assert page.summary_heading.text() == "Summary"
    assert page.layout().contentsMargins().left() == 18
    assert page.layout().contentsMargins().top() == 16
    heading_style = run_status_module.theme_manager.get_stylesheet()
    assert "QLabel#dashboardSectionTitle" in heading_style
    assert "font-size: 17px;" in heading_style
    assert "font-weight: 700;" in heading_style
    initial_summary = page.summary_label.text()
    assert "Completed: 1" in initial_summary
    assert "Failed: 2" in initial_summary
    assert "Running: 1" in initial_summary
    assert "Cancelled: 1" in initial_summary
    assert run_status_module.theme_manager.get_tokens().success in initial_summary
    assert run_status_module.theme_manager.get_tokens().error in initial_summary
    assert run_status_module.theme_manager.get_tokens().warning in initial_summary
    assert run_status_module.theme_manager.get_tokens().badge_neutral_fg in initial_summary

    statuses["running.log"] = "COMPLETED"
    page.render_cards()

    assert "Completed: 2" in page.summary_label.text()
    assert "Running: 0" in page.summary_label.text()


def test_pipeline_result_cards_show_run_status(monkeypatch, qtbot):
    from pathlib import Path
    from tempfile import TemporaryDirectory

    import src.core.status_page.results.run_results as results_module

    with TemporaryDirectory() as temp_dir:
        run_root = Path(temp_dir)
        run_logs = run_root / "logs"
        run_logs.mkdir()
        (run_logs / "complete.txt").write_text("<<exit-code:0>>")
        (run_logs / "failed.txt").write_text("<<exit-code:1>>")
        (run_logs / "cancelled.txt").write_text("Pipeline run cancelled by user.")
        (run_logs / "running.txt").write_text("Running pipeline: nf-core/demo")
        (run_logs / "failed_with_cancel_text.txt").write_text(
            "A task was cancelled after an upstream failure.\n<<exit-code:1>>"
        )
        (run_logs / "locked_failure.txt").write_text("<<exit-code:1>>")

        monkeypatch.setattr(
            results_module,
            "json_read",
            lambda *_args, **_kwargs: {
                "folders": {"RUN_DIR": str(run_root), "PIPELINES_RUNS": str(run_logs)}
            },
        )
        monkeypatch.setattr(
            results_module,
            "list_files_in_directory",
            lambda *_args, **_kwargs: [
                "complete",
                "failed",
                "cancelled",
                "running",
                "failed_with_cancel_text",
                "locked.tar.gz.enc",
                "locked_failure.tar.gz.enc",
            ],
        )

        page = PipelineResultsPage()
        qtbot.addWidget(page)
        statuses = {card.name: card.status for card in page.findChildren(ResultsDataCard)}

        assert statuses == {
            "complete": "Completed",
            "failed": "Failed",
            "cancelled": "Cancelled",
            "running": "Running",
            "failed_with_cancel_text": "Failed",
            "locked.tar.gz.enc": "Encrypted",
            "locked_failure.tar.gz.enc": "Failed",
        }
        encrypted_card = next(
            card for card in page.findChildren(ResultsDataCard)
            if card.name == "locked.tar.gz.enc"
        )
        assert encrypted_card.status_group_layout.indexOf(encrypted_card.status_badge) < (
            encrypted_card.status_group_layout.indexOf(encrypted_card.lock_icon)
        )
        page._refresh_timer.stop()


def test_plugin_store_page_has_tabs_search_and_refresh(qtbot, monkeypatch):
    from src.core.plugin_manager.plugin_installer import PluginStore
    import src.core.plugin_manager.plugin_installer_tabs.store_tab as store_tab_module

    responses = iter([
        [{"name": "charts.py"}, {"name": "calculator.py"}],
        [{"name": "charts.py"}, {"name": "calculator.py"}, {"name": "new_chart.py"}],
    ])

    class Response:
        def __init__(self, contents):
            self.contents = contents

        def raise_for_status(self):
            pass

        def json(self):
            return self.contents

    monkeypatch.setattr(
        store_tab_module.requests,
        "get",
        lambda *_args, **_kwargs: Response(next(responses)),
    )

    class DummyPluginManager:
        def __init__(self):
            self.plugins = {}
            self.loaded_plugins = []

    class DummyWindow:
        def __init__(self):
            self.plugin_manager = DummyPluginManager()
            self.plugins_page = object()
            self.sidebar_list = object()

    window = DummyWindow()
    page = PluginStore(window)
    qtbot.addWidget(page)

    assert page.findChild(QLabel, "dashboardTitle").text() == "Plugin Store"
    tab_widget = page.findChild(QTabWidget)
    assert tab_widget is not None
    assert tab_widget.tabText(0) == "Store"
    assert tab_widget.tabText(1) == "Manage"
    assert page.store_tab.findChild(QLineEdit) is not None
    assert page.store_tab.refresh_button.text() == "Refresh"

    page.store_tab.fetch_available_plugins()
    page.store_tab.search_input.setText("chart")
    page.store_tab.refresh_button.click()

    assert page.store_tab.available_plugins == ["charts.py", "calculator.py", "new_chart.py"]
    assert [
        page.store_tab.list_widget.item(index).text()
        for index in range(page.store_tab.list_widget.count())
    ] == ["charts.py", "new_chart.py"]
