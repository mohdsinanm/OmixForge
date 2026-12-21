
import json
from pathlib import Path

from src.assets.stylesheet import close_button_style
from src.utils.logger_module.omix_logger import OmixForgeLogger
from src.utils.constants import RUN_DIR, PIPELINES_RUNS, CONFIG_FILE, RUN_CARD_HEIGHT
from src.utils.fileops.file_handle import list_files_in_directory, read_from_file, delete_directory, delete_file, json_read
from src.core.status_page.run_state import classify_run_log, is_private_run, is_run_active
from src.core.status_page.run_management import BatchRunWorker, RunSelectionToolbar
from src.utils.theme_manager import theme_manager
from src.utils.resource import resource_path

logger = OmixForgeLogger.get_logger()

from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QLabel, QFrame, QScrollArea, QSizePolicy,
    QHBoxLayout, QGridLayout, QPushButton, QApplication, QSplitter,
    QCheckBox, QMessageBox, QProgressDialog
)
from PyQt6.QtCore import Qt, QSize, pyqtSignal, QTimer, QThreadPool
from PyQt6.QtGui import QFont, QIcon

from src.core.dashboard.pipeline_dash_tab.local_pipeline import PipelineLocal


class PipelineCard(QFrame):
    clicked = pyqtSignal(str)
    selection_changed = pyqtSignal(str, bool)

    # Maps run status to (accent_token, bg_token) theme token attribute names
    _STATUS_TOKENS = {
        "FAILED":      ("error",   "error_bg"),
        "INTERRUPTED": ("error",   "error_bg"),
        "COMPLETED":   ("success", "success_bg"),
        "RUNNING":     ("warning", "warning_bg"),
        "CANCELLED":   ("badge_neutral_border", "badge_neutral_bg"),
    }

    def __init__(
        self, name, status="UNKNOWN", pid=None, selected=False,
        selection_mode=False,
    ):
        super().__init__()
        self.name = name
        self.status = status

        self.setObjectName("pipelineResultCard")
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        layout = QVBoxLayout()
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(5)
        name_row = QHBoxLayout()
        self.selection_checkbox = QCheckBox()
        self.selection_checkbox.setAccessibleName(f"Select {name}")
        self.selection_checkbox.setChecked(selected)
        self.selection_checkbox.setVisible(selection_mode)
        self.selection_checkbox.toggled.connect(
            lambda checked: self.selection_changed.emit(self.name, checked)
        )
        name_row.addWidget(self.selection_checkbox)
        self._name_label = QLabel(name.removesuffix(".txt"))
        self._name_label.setObjectName("pipelineCardName")
        name_row.addWidget(self._name_label)
        name_row.addStretch()
        layout.addLayout(name_row)

        self._detail_label = QLabel(f"PID {pid}  ·  {status}" if pid else status)
        self._detail_label.setObjectName("pipelineCardRunStatus")
        layout.addWidget(self._detail_label)
        self.setLayout(layout)

        self.update_style()

    def update_style(self):
        """Refresh card colors from the active theme tokens."""
        t = theme_manager.get_tokens()
        accent_attr, bg_attr = self._STATUS_TOKENS.get(
            self.status, ("badge_neutral_border", "badge_neutral_bg")
        )
        accent = getattr(t, accent_attr)
        bg = getattr(t, bg_attr)
        self.setStyleSheet(f"""
            QFrame#pipelineResultCard {{
                border: 1px solid {t.border_standard};
                border-left: 4px solid {accent};
                border-radius: 8px;
                padding: 10px;
                background: {bg};
                color: {t.text_primary};
            }}
            QFrame#pipelineResultCard:hover {{
                border-color: {t.accent_primary};
            }}
        """)

    def mousePressEvent(self, event):
        self.clicked.emit(self.name)
        event.accept()



class PipelineRunStatus(QWidget):

    running_jobs_count_changed = pyqtSignal(int)

    def __init__(self, parent=None):
        super().__init__(parent)

        self.constants = json_read(CONFIG_FILE)
        self.RUN_DIR = self.constants.get("folders",{}).get("RUN_DIR", RUN_DIR)
        self.PIPELINES_RUNS = self.constants.get("folders",{}).get("PIPELINES_RUNS", PIPELINES_RUNS)
       
        self.pipeline_runs = []
        self.selected_runs = set()
        self.selection_mode = False
        self._batch_in_progress = False
        self.get_local_pipelines_status()

        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(18, 18, 18, 18)
        main_layout.setSpacing(12)

        summary_header = QHBoxLayout()
        summary_header.setSpacing(10)
        self.summary_heading = QLabel("Summary")
        self.summary_heading.setObjectName("dashboardSectionTitle")
        summary_header.addWidget(self.summary_heading)

        self.summary_label = QLabel()
        self.summary_label.setObjectName("runStatusSummary")
        self.summary_label.setTextFormat(Qt.TextFormat.RichText)
        summary_header.addWidget(self.summary_label)
        summary_header.addStretch()
        main_layout.addLayout(summary_header)

        self.selection_toolbar = RunSelectionToolbar()
        self.selection_toolbar.selection_mode_changed.connect(
            self._on_selection_mode_changed
        )
        self.selection_toolbar.select_all.connect(self.select_all_runs)
        self.selection_toolbar.clear_selection.connect(self.clear_selection)
        self.selection_toolbar.delete_selected.connect(self.delete_selected_runs)
        main_layout.addWidget(self.selection_toolbar)

        # GRID LAYOUT FOR CARDS
        self.cards_grid = QGridLayout()
        self.cards_grid.setAlignment(Qt.AlignmentFlag.AlignTop)

        scroll = QScrollArea()
        scroll.setObjectName("runStatusScroll")
        scroll.setWidgetResizable(True)

        # scroll only in vertical direction
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)

        scroll_widget = QWidget()
        scroll_widget.setObjectName("runStatusScrollContent")
        scroll_widget.setLayout(self.cards_grid)
        scroll.setWidget(scroll_widget)

        # DETAILS BOX
        self.details_box = QFrame()
        self.details_box.hide()
        self.details_box.setMinimumHeight(160)
        self.details_layout = QVBoxLayout(self.details_box)

        # A splitter lets users choose how much space the run list and log view
        # receive. The detail pane remains hidden until a run is selected.
        self.content_splitter = QSplitter(Qt.Orientation.Vertical)
        self.content_splitter.setObjectName("runStatusSplitter")
        self.content_splitter.setHandleWidth(8)
        self.content_splitter.setChildrenCollapsible(False)
        self.content_splitter.addWidget(scroll)
        self.content_splitter.addWidget(self.details_box)
        self.content_splitter.setStretchFactor(0, 2)
        self.content_splitter.setStretchFactor(1, 3)
        self._details_splitter_initialized = False
        main_layout.addWidget(self.content_splitter, 1)

        self.render_cards()

        # Periodically refresh the run list so status updates while processes write logs
        self._refresh_timer = QTimer(self)
        self._refresh_timer.setInterval(2000)
        self._refresh_timer.timeout.connect(self._periodic_refresh)
        self._refresh_timer.start()

        # Timer used to refresh the details content when a run is selected
        self._details_timer = None

        # Apply theme and respond to future theme changes
        theme_manager.theme_changed.connect(self._on_theme_changed)


    def get_local_pipelines_status(self):

        items_collected = list_files_in_directory(self.PIPELINES_RUNS )
        app = QApplication.instance()
        private_session = bool(getattr(app, "cred", None))
        self.pipeline_runs = [
            name for name in items_collected
            if private_session or not is_private_run(name, self.RUN_DIR)
        ]

    def refresh_visibility(self):
        """Immediately discard a selected private log when the session becomes public."""
        self.get_local_pipelines_status()
        self.selected_runs.intersection_update(self.pipeline_runs)
        selected = getattr(self, "_selected_run", None)
        if selected and selected not in self.pipeline_runs:
            self._on_close_button_click()
        self.render_cards()


    def get_running_jobs_count(self):
        # Get the number of running pipeline jobs from PipelineLocal
        return len(PipelineLocal.active_runs)


    def render_cards(self):
        columns = 4
        row = 0
        col = 0
        status_counts = {
            "FAILED": 0,
            "CANCELLED": 0,
            "COMPLETED": 0,
            "RUNNING": 0,
        }
        for column in range(columns):
            self.cards_grid.setColumnStretch(column, 1)

        # Clear existing cards so re-rendering doesn't duplicate widgets
        for i in reversed(range(self.cards_grid.count())):
            item = self.cards_grid.takeAt(i)
            if item.widget():
                item.widget().deleteLater()

        for index, name in enumerate(self.pipeline_runs):
            content = read_from_file(f"{self.PIPELINES_RUNS}/{name}")
            status, pid = self._run_card_status(name, content)
            if status in status_counts:
                status_counts[status] += 1
            card = PipelineCard(
                name, status, pid, name in self.selected_runs,
                self.selection_mode,
            )

            card.clicked.connect(self.on_card_clicked)
            card.selection_changed.connect(self._on_selection_changed)

            card.setFixedHeight(RUN_CARD_HEIGHT)
            card.setSizePolicy(
                QSizePolicy.Policy.Expanding,
                QSizePolicy.Policy.Fixed,
            )
            # Add card to grid
            self.cards_grid.addWidget(card, row, col)

            # next column
            col += 1

            # wrap to next row
            if col >= columns:
                col = 0
                row += 1
        self.selection_toolbar.set_counts(len(self.selected_runs))

        tokens = theme_manager.get_tokens()
        self.summary_label.setText(
            f'<span style="color: {tokens.success};">'
            f"Completed: {status_counts['COMPLETED']}</span>"
            '&nbsp;&nbsp;'
            f'<span style="color: {tokens.error};">'
            f"Failed: {status_counts['FAILED']}</span>"
            '&nbsp;&nbsp;'
            f'<span style="color: {tokens.warning};">'
            f"Running: {status_counts['RUNNING']}</span>"
            '&nbsp;&nbsp;'
            f'<span style="color: {tokens.badge_neutral_fg};">'
            f"Cancelled: {status_counts['CANCELLED']}</span>"
        )
        self.summary_label.setStyleSheet(
            "font-weight: 700; font-size: 12px; padding: 4px 12px;"
        )

    def _on_selection_changed(self, name, checked):
        if checked:
            self.selected_runs.add(name)
        else:
            self.selected_runs.discard(name)
        self.selection_toolbar.set_counts(len(self.selected_runs))

    def _on_selection_mode_changed(self, enabled):
        self.selection_mode = enabled
        if not enabled:
            self.selected_runs.clear()
        self.render_cards()

    def select_all_runs(self):
        self.selected_runs = set(self.pipeline_runs)
        self.render_cards()

    def clear_selection(self):
        self.selected_runs.clear()
        self.render_cards()

    def _is_run_active(self, file_name):
        return is_run_active(
            file_name,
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
        self._start_delete_batch(deletable, running)

    def _start_delete_batch(self, names, running=()):
        self._batch_in_progress = True
        self._refresh_timer.stop()
        self.selection_toolbar.setEnabled(False)
        dialog = QProgressDialog(
            "Deleting selected runs...", "Cancel", 0, len(names), self
        )
        dialog.setWindowTitle("Batch delete")
        dialog.setWindowModality(Qt.WindowModality.WindowModal)
        dialog.setMinimumDuration(0)

        worker = BatchRunWorker(names, self._delete_run_files)
        worker.signals.progress.connect(
            lambda current, total, name: self._update_batch_progress(
                dialog, current, total, name
            )
        )
        worker.signals.finished.connect(
            lambda succeeded, failed, skipped: self._on_delete_batch_finished(
                dialog, succeeded, failed, skipped, running
            )
        )
        dialog.canceled.connect(worker.cancel)
        self._batch_dialog = dialog
        self._batch_worker = worker
        dialog.show()
        QThreadPool.globalInstance().start(worker)

    def _delete_run_files(self, file_name):
        if self._is_run_active(file_name):
            raise RuntimeError("Run is still active; cancel it before deleting.")
        run_name = file_name.removesuffix(".txt")
        delete_file(str(Path(self.RUN_DIR) / f"{run_name}.tar.gz.enc"))
        delete_file(str(Path(self.PIPELINES_RUNS) / file_name))
        delete_directory(str(Path(self.RUN_DIR) / run_name))
        marker = Path(self.RUN_DIR) / ".private_runs" / f"{run_name}.json"
        marker.unlink(missing_ok=True)

    @staticmethod
    def _update_batch_progress(dialog, current, total, name):
        dialog.setLabelText(f"Deleting {name} ({current}/{total})")
        dialog.setValue(current)

    def _on_delete_batch_finished(
        self, dialog, succeeded, failed, skipped, running=()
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
        self.running_jobs_count_changed.emit(self.get_running_jobs_count())

        summary = (
            f"Succeeded: {len(succeeded)}\n"
            f"Failed: {len(failed)}\n"
            f"Not started: {skipped}\n"
            f"Running jobs skipped: {len(running)}"
        )
        details = "\n".join(f"{name}: {error}" for name, error in failed)
        if running:
            details += ("\n" if details else "") + "\n".join(
                f"{name}: cancel the run before deleting" for name in running
            )
        if skipped:
            summary += "\nThe remaining items were not started after cancellation."
        QMessageBox.information(
            self, "Batch delete complete",
            summary + (f"\n\n{details}" if details else ""),
        )

    def _run_card_status(self, name, content):
        """Return the visible run state and live supervisor PID, when available."""
        metadata_path = Path(self.RUN_DIR) / name.removesuffix(".txt") / "omixforge-run.json"
        try:
            metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
            pid = int(metadata.get("pid"))
            if PipelineLocal._pid_is_running(pid, metadata.get("process_start_token")):
                return "RUNNING", pid
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            pass

        log_status = classify_run_log(content)
        if log_status != "Unknown":
            return log_status.upper(), None
        return "RUNNING" if name in PipelineLocal.active_runs else "STARTING", None
    

    def on_card_clicked(self, name):
        # if same card selected again, do nothing (avoid rebuild / duplicate buttons)
        if hasattr(self, '_selected_run') and self._selected_run == name and self.details_box.isVisible():
            return

        self._selected_run = name

        # Clear previous details completely
        self.clear_layout(self.details_layout)
        self.details_box.hide()
        
        # Reset any existing timers
        if self._details_timer:
            try:
                self._details_timer.stop()
            except Exception:
                pass
            self._details_timer = None


        self.action_items_top = QHBoxLayout()

        close_btn = QPushButton("X", parent=self.details_box)
        close_btn.setObjectName("close_status_details")
        close_btn.setStyleSheet(close_button_style(theme_manager.current_theme()))
        close_btn.setFixedSize(40,30)
        close_btn.clicked.connect(self._on_close_button_click)

        title = QLabel(f"Details for pipeline: {name}")
        self.action_items_top.addWidget(title, 1)
        self.action_items_top.addWidget(close_btn)

        self.details_layout.addLayout(self.action_items_top)


        # Read file content and create a label that we will refresh periodically
        content = read_from_file(f"{self.PIPELINES_RUNS}/{name}")
        self._details_content_label = QLabel(content)
        self._details_content_label.setObjectName("runLogContent")
        self._details_content_label.setWordWrap(True)
        self._details_content_label.setFont(QFont("Courier New", 10))

        # Scroll area – transparent so the global theme controls the background
        scroll = QScrollArea()
        scroll.setObjectName("runStatusDetailsScroll")
        scroll.setStyleSheet("QScrollArea#runStatusDetailsScroll { border: 1px solid; border-color: palette(mid); }")
        scroll.viewport().setStyleSheet("background: transparent;")
        scroll.setWidgetResizable(True)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        scroll.setWidget(self._details_content_label)

        self.details_layout.addWidget(scroll)

        # start a short timer to refresh the contents of the details view
        if self._details_timer:
            try:
                self._details_timer.stop()
            except Exception:
                pass
        self._details_timer = QTimer(self)
        self._details_timer.setInterval(1000)
        self._details_timer.timeout.connect(lambda: self._refresh_details_content(name))
        self._details_timer.start()

        action_section = QHBoxLayout()
        action_section.addStretch()
        if self._is_run_active(name):
            action_section.addWidget(
                QLabel("Cancel this run before deleting it.", parent=self.details_box)
            )
        else:
            delete_btn = QPushButton(parent=self.details_box)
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
            action_section.addWidget(delete_btn)
        self.details_layout.addLayout(action_section)

        self.details_box.show()
        if not self._details_splitter_initialized:
            available_height = max(self.content_splitter.height(), 400)
            detail_height = max(220, int(available_height * 0.58))
            self.content_splitter.setSizes([
                max(160, available_height - detail_height),
                detail_height,
            ])
            self._details_splitter_initialized = True

    
    def on_delete_clicked(self,file_name):
        if self._is_run_active(file_name):
            QMessageBox.warning(
                self,
                "Running job cannot be deleted",
                "Cancel the run before deleting it.",
            )
            return
        if not self._confirm_delete([file_name]):
            return
        if self._details_timer:
            self._details_timer.stop()
            self._details_timer = None
        self.details_box.hide()
        self.clear_details_layout()
        self.selected_runs.add(file_name)
        self._start_delete_batch([file_name])

    def clear_details_layout(self):
        # Fully clear widgets and nested layouts from the details area.
        self.clear_layout(self.details_layout)

    def _on_close_button_click(self):
        self.details_box.hide()
        self._selected_run = None

        if self._details_timer:
            try:
                self._details_timer.stop()
            except Exception:
                pass
            self._details_timer = None

        try:
            self.clear_details_layout()
        except Exception:
            pass

    def clear_layout(self, layout):
        if layout is None:
            return

        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget()
            child_layout = item.layout()

            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()
            elif child_layout is not None:
                self.clear_layout(child_layout)
                child_layout.deleteLater()

    def _periodic_refresh(self):
        # Called by timer to refresh list and cards
        try:
            self.get_local_pipelines_status()
            self.selected_runs.intersection_update(self.pipeline_runs)
            selected = getattr(self, "_selected_run", None)
            if selected and selected not in self.pipeline_runs:
                self._on_close_button_click()
            self.render_cards()
            self.running_jobs_count_changed.emit(self.get_running_jobs_count())
        except Exception:
            pass

    def _refresh_details_content(self, name):
        try:
            content = read_from_file(f"{self.PIPELINES_RUNS}/{name}")
            if hasattr(self, '_details_content_label') and self._details_content_label:
                self._details_content_label.setText(content)
        except Exception:
            pass

    def _on_theme_changed(self, theme_name: str):
        """Re-render cards and refresh open close buttons."""
        try:
            delete_icon = resource_path(
                "src/assets/delete_dark.svg" if theme_manager.is_dark()
                else "src/assets/delete.svg"
            )
            for close_btn in self.details_box.findChildren(QPushButton, "close_status_details"):
                close_btn.setStyleSheet(close_button_style(theme_name))
            for delete_btn in self.details_box.findChildren(QPushButton, "legacyRunDeleteButton"):
                delete_btn.setIcon(QIcon(delete_icon))
            self.render_cards()
        except Exception:
            pass
