
from pathlib import Path
from src.assets.stylesheet import close_button_style
from src.utils.logger_module.omix_logger import OmixForgeLogger
from src.utils.constants import RUN_DIR, PIPELINES_RUNS, CONFIG_FILE, RUN_CARD_HEIGHT
from src.utils.fileops.file_handle import list_files_in_directory, delete_directory, delete_file, untar_folder, json_read, file_exists
from src.utils.encryption.handle import generate_key, decrypt_file
from src.utils.widgets.filetree import FilesTreeWidget
from src.utils.widgets.loading import LoadingDialog
from src.utils.resource import resource_path
from src.utils.widgets.credential_popup import CredentialsDialog
from src.core.status_page.run_state import classify_run_log, is_private_run, is_run_active
from src.core.status_page.run_management import BatchRunWorker, RunSelectionToolbar
from src.core.dashboard.pipeline_dash_tab.local_pipeline import PipelineLocal
from src.utils.theme_manager import theme_manager
from src.utils.logger_module.error_reporting import show_error_dialog
logger = OmixForgeLogger.get_logger()

from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QLabel, QFrame, QScrollArea,
    QHBoxLayout, QGridLayout, QPushButton, QApplication, QMessageBox, QDialog,
    QSplitter, QCheckBox, QProgressDialog
)

from PyQt6.QtSvgWidgets import QSvgWidget
from PyQt6.QtGui import QFont, QIcon
from PyQt6.QtCore import Qt, QSize, pyqtSignal, QTimer,  QProcess, QThread, QObject,  QRunnable, QThreadPool, pyqtSlot, QObject, pyqtSignal


class TarDecryptSignals(QObject):
    finished = pyqtSignal(str)     # emits run_name on success
    error = pyqtSignal(str, str)   # emits run_name, error message


class TarDecryptWorker(QRunnable):
    def __init__(self, run_name, run_dir, tar_name, cred):
        super().__init__()
        self.run_name = run_name
        self.run_dir = run_dir
        self.tar_name = tar_name
        self.cred = cred
        self.signals = TarDecryptSignals()

    @pyqtSlot()
    def run(self):
        try:
            decrypt_run(
                self.run_name, self.run_dir, self.cred, self.tar_name
            )
            self.signals.finished.emit(self.run_name)

        except Exception as e:
            logger.exception(f"Failed to decrypt pipeline archive {self.run_name}: {e}")
            self.signals.error.emit(self.run_name, str(e))

def decrypt_run(run_name, run_dir, cred, tar_name=None):
    key = generate_key(
        f"{cred.get('user', '')}:{cred.get('password', '')}"
    )
    archive_path = decrypt_file(
        tar_name or str(Path(run_dir) / run_name), key
    )
    untar_folder(archive_path, str(Path(run_dir).parent))
    delete_file(archive_path)


class PipelineDataCard(QFrame):
    clicked = pyqtSignal(str)
    selection_changed = pyqtSignal(str, bool)

    def __init__(
        self, name: str, locked: bool = False, status: str = "Unknown",
        selected: bool = False, selection_mode: bool = False,
    ):
        super().__init__()
        self.name = name
        self.locked = locked
        self.status = status

        self.setObjectName("pipelineResultCard")
        self.setProperty("state", status.casefold())
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 8, 12, 8)
        layout.setSpacing(8)

        self.selection_checkbox = QCheckBox()
        self.selection_checkbox.setAccessibleName(f"Select {name}")
        self.selection_checkbox.setChecked(selected)
        self.selection_checkbox.setVisible(selection_mode)
        self.selection_checkbox.toggled.connect(
            lambda checked: self.selection_changed.emit(self.name, checked)
        )
        layout.addWidget(self.selection_checkbox)

        # Pipeline name
        self.label = QLabel(name)
        self.label.setObjectName("pipelineCardName")
        self.label.setAlignment(Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(self.label)

        layout.addStretch()

        self.status_badge = QLabel(status)
        self.status_badge.setObjectName("resultStatusBadge")
        self.status_badge.setProperty("state", status.casefold())
        self.status_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status_badge.setFixedHeight(32)

        self.status_group = QWidget(self)
        self.status_group.setStyleSheet("background: transparent;")
        self.status_group_layout = QHBoxLayout(self.status_group)
        self.status_group_layout.setContentsMargins(0, 0, 0, 0)
        self.status_group_layout.setSpacing(6)
        self.status_group_layout.addWidget(self.status_badge)

        if locked:
            self.lock_icon = QSvgWidget(theme_manager.get_svg_path("lock"))
            self.lock_icon.setFixedSize(16, 16)
            self.status_group_layout.addWidget(
                self.lock_icon, 0, Qt.AlignmentFlag.AlignVCenter
            )

        layout.addWidget(self.status_group, 0, Qt.AlignmentFlag.AlignVCenter)

    def update_lock_icon(self):
        """Refresh the lock icon for the active theme."""
        if self.locked and hasattr(self, "lock_icon"):
            try:
                self.lock_icon.load(theme_manager.get_svg_path("lock"))
            except Exception:
                pass

    def mousePressEvent(self, event):
        self.clicked.emit(self.name)
        event.accept()



class PipelineResultsPage(QWidget):

    def __init__(self, parent=None):
        super().__init__(parent)

        self.pipeline_runs = []
        self.selected_runs = set()
        self.selection_mode = False
        self._batch_in_progress = False
        self.files_tree_window = None

        self.constants = json_read(CONFIG_FILE)
        self.RUN_DIR = self.constants.get("folders",{}).get("RUN_DIR", RUN_DIR)
        self.PIPELINES_RUNS = self.constants.get("folders",{}).get("PIPELINES_RUNS", PIPELINES_RUNS)
  

        self.get_local_pipelines_status()

        main_layout = QVBoxLayout(self)
        self.selection_toolbar = RunSelectionToolbar(allow_decrypt=True)
        self.selection_toolbar.selection_mode_changed.connect(
            self._on_selection_mode_changed
        )
        self.selection_toolbar.select_all.connect(self.select_all_runs)
        self.selection_toolbar.clear_selection.connect(self.clear_selection)
        self.selection_toolbar.delete_selected.connect(self.delete_selected_runs)
        self.selection_toolbar.decrypt_selected.connect(self.decrypt_selected_runs)
        main_layout.addWidget(self.selection_toolbar)

        # Cards Grid
        self.cards_grid = QGridLayout()
        self.cards_grid.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.cards_grid.setVerticalSpacing(8)

        scroll = QScrollArea()
        scroll.setObjectName("runResultsScroll")
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)

        scroll_widget = QWidget()
        scroll_widget.setObjectName("runResultsScrollContent")
        scroll_widget.setLayout(self.cards_grid)
        scroll.setWidget(scroll_widget)

        self.details_box = QFrame()
        self.details_box.hide()
        self.details_box.setMinimumHeight(160)
        self.details_layout = QVBoxLayout(self.details_box)

        title = QLabel("Result files")
        title.setObjectName("dashboardSectionTitle")
        title.setContentsMargins(5, 8, 5, 10)
        main_layout.addWidget(title)

        self.content_splitter = QSplitter(Qt.Orientation.Vertical)
        self.content_splitter.setObjectName("runResultsSplitter")
        self.content_splitter.setHandleWidth(8)
        self.content_splitter.setChildrenCollapsible(False)
        self.content_splitter.addWidget(scroll)
        self.content_splitter.addWidget(self.details_box)
        self.content_splitter.setStretchFactor(0, 2)
        self.content_splitter.setStretchFactor(1, 3)
        self._details_splitter_initialized = False
        main_layout.addWidget(self.content_splitter, 1)

        self.render_cards()

        # Periodic refresh
        self._refresh_timer = QTimer(self)
        self._refresh_timer.setInterval(2000)
        self._refresh_timer.timeout.connect(self._periodic_refresh)
        self._refresh_timer.start()

        # Re-render cards on theme change so lock icons update
        theme_manager.theme_changed.connect(self._on_theme_changed)


    def get_local_pipelines_status(self):
        items = list_files_in_directory(self.RUN_DIR)
        app = QApplication.instance()
        private_session = bool(getattr(app, "cred", None))
        self.pipeline_runs = [
            name for name in items
            if name != ".private_runs"
            and (private_session or not is_private_run(name, self.RUN_DIR))
        ]

    def refresh_visibility(self):
        self.get_local_pipelines_status()
        self.selected_runs.intersection_update(self.pipeline_runs)
        selected = getattr(self, "_selected_run", None)
        if selected and selected not in self.pipeline_runs:
            self._on_close_button_click()
        self.render_cards()


    def render_cards(self):
        columns = 1
        row = col = 0

        # Clear grid
        for i in reversed(range(self.cards_grid.count())):
            item = self.cards_grid.takeAt(i)
            if item.widget():
                item.widget().deleteLater()

        for name in self.pipeline_runs:
            locked = name.endswith(".tar.gz.enc")
            card = PipelineDataCard(
                name, locked, self._get_run_status(name, locked),
                name in self.selected_runs, self.selection_mode,
            )
            card.clicked.connect(self.on_card_clicked)
            card.selection_changed.connect(self._on_selection_changed)

            card.setFixedHeight(RUN_CARD_HEIGHT)

            self.cards_grid.addWidget(card, row, col)

            col += 1
            if col >= columns:
                col = 0
                row += 1
        self._update_selection_toolbar()

    def _on_selection_changed(self, name, checked):
        if checked:
            self.selected_runs.add(name)
        else:
            self.selected_runs.discard(name)
        self._update_selection_toolbar()

    def _on_selection_mode_changed(self, enabled):
        self.selection_mode = enabled
        if not enabled:
            self.selected_runs.clear()
        self.render_cards()

    def _update_selection_toolbar(self):
        decryptable = sum(
            name.endswith(".tar.gz.enc") for name in self.selected_runs
        )
        self.selection_toolbar.set_counts(len(self.selected_runs), decryptable)

    def select_all_runs(self):
        self.selected_runs = set(self.pipeline_runs)
        self.render_cards()

    def clear_selection(self):
        self.selected_runs.clear()
        self.render_cards()

    def _is_run_active(self, name):
        return is_run_active(
            name,
            self.RUN_DIR,
            self.PIPELINES_RUNS,
            PipelineLocal.active_runs,
            PipelineLocal._pid_is_running,
        )

    def _confirm_delete(self, names, running=()):
        if not names:
            QMessageBox.warning(
                self,
                "Running jobs cannot be deleted",
                "Cancel the running job before deleting it:\n"
                + "\n".join(running),
            )
            return False

        message = f"Delete {len(names)} non-running run(s)? This cannot be undone."
        if running:
            message += (
                "\n\nRunning jobs will be skipped. Cancel them before deleting:\n"
                + "\n".join(running)
            )
        response = QMessageBox.question(
            self,
            "Confirm deletion",
            message,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        return response == QMessageBox.StandardButton.Yes

    def delete_selected_runs(self):
        names = sorted(self.selected_runs)
        if not names:
            return
        running = [name for name in names if self._is_run_active(name)]
        deletable = [name for name in names if name not in running]
        if not self._confirm_delete(deletable, running):
            return

        self._start_batch_operation(
            "delete", deletable, self._delete_run_item, running
        )

    def _delete_run_item(self, name):
        if self._is_run_active(name):
            raise RuntimeError("Run is still active; cancel it before deleting.")
        path = Path(self.RUN_DIR) / name
        if name.endswith(".tar.gz.enc"):
            delete_file(str(path))
        else:
            delete_directory(str(path))

    def decrypt_selected_runs(self):
        names = sorted(
            name for name in self.selected_runs
            if name.endswith(".tar.gz.enc")
        )
        if not names:
            return

        dialog = CredentialsDialog(self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        username, password = dialog.get_credentials()
        if not username or not password:
            QMessageBox.warning(self, "Error", "Username and password required")
            return

        cred = {"user": username, "password": password}
        app = QApplication.instance()
        if getattr(app, "cred", None) != cred:
            QMessageBox.warning(self, "Error", "Credentials do not match")
            return

        self._start_batch_operation(
            "decrypt", names,
            lambda name: decrypt_run(
                name,
                str(Path(self.RUN_DIR) / name.removesuffix(".tar.gz.enc")),
                cred,
                str(Path(self.RUN_DIR) / name),
            ),
        )

    def _start_batch_operation(self, action, names, operation, running=()):
        self._batch_in_progress = True
        self._refresh_timer.stop()
        self.selection_toolbar.setEnabled(False)
        verb = {"delete": "Deleting", "decrypt": "Decrypting"}[action]
        dialog = QProgressDialog(
            f"{verb} selected runs...", "Cancel", 0, len(names), self
        )
        dialog.setWindowTitle(f"Batch {action}")
        dialog.setWindowModality(Qt.WindowModality.WindowModal)
        dialog.setMinimumDuration(0)

        worker = BatchRunWorker(names, operation)
        worker.signals.progress.connect(
            lambda current, total, name: self._update_batch_progress(
                dialog, verb, current, total, name
            )
        )
        worker.signals.finished.connect(
            lambda succeeded, failed, skipped: self._on_batch_finished(
                dialog, action, succeeded, failed, skipped, running
            )
        )
        dialog.canceled.connect(worker.cancel)
        self._batch_dialog = dialog
        self._batch_worker = worker
        dialog.show()
        QThreadPool.globalInstance().start(worker)

    @staticmethod
    def _update_batch_progress(dialog, verb, current, total, name):
        dialog.setLabelText(f"{verb} {name} ({current}/{total})")
        dialog.setValue(current)

    def _on_batch_finished(
        self, dialog, action, succeeded, failed, skipped, running=()
    ):
        dialog.close()
        dialog.deleteLater()
        self._batch_in_progress = False
        self._refresh_timer.start()
        self.selection_toolbar.setEnabled(True)
        self.selected_runs.difference_update(succeeded)
        self.get_local_pipelines_status()
        self.selected_runs.intersection_update(self.pipeline_runs)
        if getattr(self, "_selected_run", None) not in self.pipeline_runs:
            self._on_close_button_click()
        self.render_cards()

        summary = (
            f"Succeeded: {len(succeeded)}\n"
            f"Failed: {len(failed)}\n"
            f"Not started: {skipped}"
        )
        details = "\n".join(f"{name}: {error}" for name, error in failed)
        if action == "delete":
            summary += f"\nRunning jobs skipped: {len(running)}"
            if running:
                details += ("\n" if details else "") + "\n".join(
                    f"{name}: cancel the run before deleting" for name in running
                )
        if skipped:
            summary += "\nThe remaining items were not started after cancellation."
        QMessageBox.information(
            self, f"Batch {action} complete", summary + (f"\n\n{details}" if details else "")
        )

    def _get_run_status(self, name: str, locked: bool = False) -> str:
        run_name = name.removesuffix(".tar.gz.enc") if locked else name
        log_path = Path(self.PIPELINES_RUNS) / f"{run_name}.txt"
        try:
            log_content = log_path.read_text(encoding="utf-8", errors="ignore").casefold()
        except OSError:
            return "Encrypted" if locked else "Unknown"

        status = classify_run_log(log_content)
        if status != "Unknown":
            return status
        if locked:
            return "Encrypted"
        return "Unknown"


    def _get_result_directory(self, name: str) -> Path:
        launch_dir = Path(self.RUN_DIR) / name
        params_path = launch_dir / "params.json"

        try:
            params = json_read(params_path)
            outdir = params.get("outdir") if isinstance(params, dict) else None
            if outdir:
                result_dir = Path(outdir)
                if result_dir.is_dir():
                    return result_dir
        except (OSError, TypeError, ValueError):
            pass

        return launch_dir

    def on_card_clicked(self, name: str):
        """Open file tree window + show delete action"""
        if name not in self.pipeline_runs:
            return
        app = QApplication.instance()
        if not getattr(app, "cred", None) and is_private_run(name, self.RUN_DIR):
            return
        self._selected_run = name

        # Clear previous details
        self.clear_details_layout()

        # Title
        title = QLabel(f"Pipeline: {name}")
        title.setFont(QFont("Noto Sans", 11, QFont.Weight.Bold))

        self.action_items_top = QHBoxLayout()

        close_btn = QPushButton("X", parent=self.details_box)
        close_btn.setObjectName("close_result_details")
        close_btn.setStyleSheet(close_button_style(theme_manager.current_theme()))
        close_btn.setFixedSize(40,30)
        close_btn.clicked.connect(self._on_close_button_click)
        self.action_items_top.addWidget(title)
        self.action_items_top.addWidget(close_btn)

        self.details_layout.addLayout(self.action_items_top)

        if name.endswith(".tar.gz.enc"):
            notice = QLabel("This run is encrypted. Decrypt it to browse its files.")
            notice.setObjectName("encryptedRunNotice")
            notice.setWordWrap(True)
            self.details_layout.addWidget(notice)
        else:
            self.open_files_tree(self._get_result_directory(name))

        # Actions
        actions = QHBoxLayout()
        delete_btn = QPushButton()
        delete_btn.setObjectName("legacyRunDeleteButton")
        delete_btn.setFixedSize(42, 40)
        delete_btn.setIconSize(QSize(20, 20))
        delete_btn.setIcon(QIcon(resource_path(
            "src/assets/delete_dark.svg" if theme_manager.is_dark()
            else "src/assets/delete.svg"
        )))
        delete_btn.setToolTip("Delete run")
        delete_btn.setAccessibleName("Delete run")
        delete_btn.clicked.connect(lambda: self.on_delete_clicked(name))

        decrept_btn = QPushButton("Decrypt")
        decrept_btn.setFixedSize(80, 32)
        decrept_btn.clicked.connect(lambda: self.on_decrypt_clicked(name))

        actions.addStretch()
        if ".tar.gz.enc" in name:
            app = QApplication.instance()
            try:
                if app.cred and ".tar.gz.enc" in name:
                    actions.addWidget(decrept_btn)
                    if self._is_run_active(name):
                        actions.addWidget(
                            QLabel(
                                "Cancel this run before deleting it.",
                                parent=self.details_box,
                            )
                        )
                    else:
                        actions.addWidget(delete_btn)
            except:
                pass
        else:
            if self._is_run_active(name):
                actions.addWidget(
                    QLabel(
                        "Cancel this run before deleting it.",
                        parent=self.details_box,
                    )
                )
            else:
                actions.addWidget(delete_btn)

        self.details_layout.addLayout(actions)
        self._show_details_pane()

    def _show_details_pane(self):
        self.details_box.show()
        if self._details_splitter_initialized:
            return
        available_height = max(self.content_splitter.height(), 400)
        detail_height = max(200, int(available_height * 0.52))
        self.content_splitter.setSizes([
            max(160, available_height - detail_height),
            detail_height,
        ])
        self._details_splitter_initialized = True

    
    def clear_layout(self, layout):
        if layout is not None:
            while layout.count():
                item = layout.takeAt(0)
                widget = item.widget()
                child_layout = item.layout()

                if widget is not None:
                    widget.deleteLater()

                elif child_layout is not None:
                    self.clear_layout(child_layout)

    def _on_close_button_click(self):
        self.details_box.hide()
        self._selected_run = None

        try:
            self.clear_layout(self.details_layout)
        except:
            pass

    def open_files_tree(self, run_dir: Path):
        """Embed file tree inside details_box"""

        if not file_exists(run_dir):
            logger.warning(f"Run directory does not exist: {run_dir}")
            return


        self.files_tree_window = FilesTreeWidget(
            root_dir=run_dir,
            allowed_exts=[
                ".md", ".MD", ".txt", ".json", ".csv", ".config", ".yaml", ".yml",
                ".pdf", ".png", ".svg",
            ],
            parent=self.details_box,
            exclude_dirs=[".nextflow", "work",]
        )

        self.details_layout.addWidget(self.files_tree_window)

    def on_decrypt_clicked(self, name: str):
        try:
            dialog = CredentialsDialog(self)

            if dialog.exec() != QDialog.DialogCode.Accepted:
                return  # user cancelled

            username, password = dialog.get_credentials()

            if not username or not password:
                QMessageBox.warning(self, "Error", "Username and password required")
                return

            # Store credentials safely (example)
            app = QApplication.instance()
            
            cred = {
                "user": username,
                "password": password
            }
            if app.cred == cred:
                tar_name = f"{self.RUN_DIR}/{name}"
                run_dir = f"{self.RUN_DIR}/{name.replace('.tar.gz.enc','')}"

                self.loading_dialog = LoadingDialog(
                    message="Decrypting pipeline…",
                    parent=self
                )
                self.loading_dialog.show()

                worker = TarDecryptWorker(name, run_dir, tar_name, cred)

                # Connect callbacks
                worker.signals.finished.connect(self._on_tar_decrypt_done)
                worker.signals.error.connect(self._on_tar_decrypt_error)

                # Start async
                QThreadPool.globalInstance().start(worker)

            else:
                logger.error(app.cred)
                logger.error(cred)
                QMessageBox.warning(self, "Error", "Credentials does not match")

        except Exception as e:
            logger.exception(f"Error decrypting pipeline {name}: {e}")
            if hasattr(self, "loading_dialog") and self.loading_dialog:
                self.loading_dialog.close()
                self.loading_dialog.deleteLater()
                self.loading_dialog = None
            show_error_dialog(
                self,
                "Decryption Failed",
                "The run could not be decrypted. Verify the credentials and try again.",
                str(e),
            )

    def _on_tar_decrypt_done(self, runname):
        if hasattr(self, "loading_dialog"):
            self.loading_dialog.close()
            self.loading_dialog.deleteLater()
            self.loading_dialog = None

        QMessageBox.information(
            self,
            "Decryption Complete",
            f"{runname} decrypted successfully")
        self.clear_details_layout()
        self.details_box.hide()
        self.get_local_pipelines_status()
        self.render_cards()

    def _on_tar_decrypt_error(self, runname, e):
        if hasattr(self, "loading_dialog"):
            self.loading_dialog.close()
            self.loading_dialog.deleteLater()
            self.loading_dialog = None
        show_error_dialog(
            self,
            "Decryption Failed",
            f"{runname} could not be decrypted. Verify the credentials and try again.",
            e,
        )

    def on_delete_clicked(self, name: str):
        if self._is_run_active(name):
            QMessageBox.warning(
                self,
                "Running job cannot be deleted",
                "Cancel the run before deleting it.",
            )
            return
        if not self._confirm_delete([name]):
            return

        self.selected_runs.add(name)
        self._start_batch_operation(
            "delete", [name], self._delete_run_item
        )

    def clear_details_layout(self):
        while self.details_layout.count():
            item = self.details_layout.takeAt(0)

            widget = item.widget()
            if widget:
                widget.setParent(None)
                widget.deleteLater()

            layout = item.layout()
            if layout:
                self._clear_layout(layout)
    
    def _clear_layout(self, layout):
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget()
            if widget:
                widget.setParent(None)
                widget.deleteLater()

    def _periodic_refresh(self):
        try:
            self.get_local_pipelines_status()
            self.selected_runs.intersection_update(self.pipeline_runs)
            selected = getattr(self, "_selected_run", None)
            if selected and selected not in self.pipeline_runs:
                self._on_close_button_click()
            self.render_cards()
        except Exception:
            pass

    def _on_theme_changed(self, theme_name: str):
        """Re-render cards and refresh open close buttons."""
        try:
            delete_icon = resource_path(
                "src/assets/delete_dark.svg" if theme_manager.is_dark()
                else "src/assets/delete.svg"
            )
            for close_btn in self.details_box.findChildren(QPushButton, "close_result_details"):
                close_btn.setStyleSheet(close_button_style(theme_name))
            for delete_btn in self.details_box.findChildren(QPushButton, "legacyRunDeleteButton"):
                delete_btn.setIcon(QIcon(delete_icon))
            self.render_cards()
        except Exception:
            pass
