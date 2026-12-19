from threading import Event

from PyQt6.QtCore import QObject, QRunnable, pyqtSignal, pyqtSlot
from PyQt6.QtWidgets import QCheckBox, QHBoxLayout, QLabel, QPushButton, QWidget

from src.utils.logger_module.omix_logger import OmixForgeLogger

logger = OmixForgeLogger.get_logger()


class BatchRunSignals(QObject):
    progress = pyqtSignal(int, int, str)
    finished = pyqtSignal(list, list, int)


class BatchRunWorker(QRunnable):
    def __init__(self, items, operation):
        super().__init__()
        self.items = list(items)
        self.operation = operation
        self.cancelled = Event()
        self.signals = BatchRunSignals()

    def cancel(self):
        self.cancelled.set()

    @pyqtSlot()
    def run(self):
        succeeded = []
        failed = []
        completed = 0

        for item in self.items:
            if self.cancelled.is_set():
                break
            try:
                self.operation(item)
                succeeded.append(item)
            except Exception as error:
                logger.exception("Batch operation failed for %s: %s", item, error)
                failed.append((item, str(error)))
            completed += 1
            self.signals.progress.emit(completed, len(self.items), item)

        self.signals.finished.emit(
            succeeded, failed, len(self.items) - completed
        )


class RunSelectionToolbar(QWidget):
    selection_mode_changed = pyqtSignal(bool)
    select_all = pyqtSignal()
    clear_selection = pyqtSignal()
    delete_selected = pyqtSignal()
    decrypt_selected = pyqtSignal()

    def __init__(self, allow_decrypt=False, parent=None):
        super().__init__(parent)
        self.allow_decrypt = allow_decrypt
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self.selection_mode_toggle = QCheckBox("Select runs")
        self.selection_mode_toggle.toggled.connect(self._set_selection_mode)
        layout.addWidget(self.selection_mode_toggle)

        self.selection_label = QLabel("0 selected")
        layout.addWidget(self.selection_label)
        layout.addStretch()

        self.select_all_button = QPushButton("Select all")
        self.select_all_button.clicked.connect(self.select_all)
        layout.addWidget(self.select_all_button)

        self.clear_button = QPushButton("Clear selection")
        self.clear_button.clicked.connect(self.clear_selection)
        layout.addWidget(self.clear_button)

        self.decrypt_button = QPushButton("Decrypt selected")
        self.decrypt_button.clicked.connect(self.decrypt_selected)
        self.decrypt_button.setVisible(allow_decrypt)
        layout.addWidget(self.decrypt_button)

        self.delete_button = QPushButton("Delete selected")
        self.delete_button.clicked.connect(self.delete_selected)
        layout.addWidget(self.delete_button)

        self._set_selection_mode(False)
        self.set_counts(0, 0)

    def _set_selection_mode(self, enabled):
        self.selection_label.setVisible(enabled)
        self.select_all_button.setVisible(enabled)
        self.clear_button.setVisible(enabled)
        self.decrypt_button.setVisible(enabled and self.allow_decrypt)
        self.delete_button.setVisible(enabled)
        self.selection_mode_changed.emit(enabled)

    def set_counts(self, selected_count, decryptable_count=0):
        self.selection_label.setText(f"{selected_count} selected")
        self.clear_button.setEnabled(selected_count > 0)
        self.delete_button.setEnabled(selected_count > 0)
        if self.allow_decrypt:
            self.decrypt_button.setEnabled(decryptable_count > 0)
