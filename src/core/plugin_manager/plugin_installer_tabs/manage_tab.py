from typing import TYPE_CHECKING

from PyQt6.QtCore import Qt, QSize
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QListWidget,
    QListWidgetItem, QPushButton, QLabel, QMessageBox,
)
from src.utils.resource import get_plugins_dir, resource_path
from src.utils.theme_manager import theme_manager
from src.core.plugin_manager.manager import PluginManager
from src.utils.logger_module.omix_logger import OmixForgeLogger
from pathlib import Path
logger = OmixForgeLogger.get_logger()

if TYPE_CHECKING:
    from src.core.plugin_manager.plugin_installer import PluginStore


class ManageTab(QWidget):
    """Show installed plugins and allow removing them"""

    def __init__(self, store: "PluginStore"):
        """Initialize the manage plugins tab.
        
        Parameters
        ----------
        store : PluginStore
            The plugin store instance for accessing plugins.
        """
        super().__init__()
        self.setObjectName("pluginManageTab")
        self.store = store
        self.plugin_manager: PluginManager = store.plugin_manager

        layout = QVBoxLayout(self)

        self.list_widget = QListWidget()
        self.list_widget.setObjectName("installedPluginsList")
        layout.addWidget(QLabel("Installed plugins:"))
        layout.addWidget(self.list_widget)

        self.plugins_dir = get_plugins_dir()
        self.delete_buttons = {}
        theme_manager.theme_changed.connect(self._refresh_delete_icons)

    def _refresh_delete_icons(self, _theme_name):
        icon_name = (
            "src/assets/delete_dark.svg"
            if theme_manager.is_dark()
            else "src/assets/delete.svg"
        )
        icon = QIcon(resource_path(icon_name))
        for delete_btn in self.delete_buttons.values():
            delete_btn.setIcon(icon)

    def refresh_installed_plugins(self):
        """Refresh the list of installed plugins in the manage tab."""
        self.list_widget.clear()
        self.delete_buttons.clear()
        installed = sorted(f.name for f in self.plugins_dir.glob("*.py"))

        for file_name in installed:
            item = QListWidgetItem(self.list_widget)
            row = QWidget()
            row_layout = QHBoxLayout(row)
            row_layout.setContentsMargins(8, 4, 8, 4)

            label = QLabel(file_name)
            delete_btn = QPushButton()
            delete_btn.setObjectName("deletePluginButton")
            delete_btn.setFixedSize(42, 40)
            delete_btn.setIcon(QIcon(resource_path(
                "src/assets/delete_dark.svg"
                if theme_manager.is_dark()
                else "src/assets/delete.svg"
            )))
            delete_btn.setIconSize(QSize(20, 20))
            delete_btn.setToolTip(f"Delete {file_name}")
            delete_btn.setAccessibleName(f"Delete {file_name}")
            delete_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            self.delete_buttons[file_name] = delete_btn
            delete_btn.clicked.connect(
                lambda checked=False, name=file_name: self.remove_plugin(name)
            )

            row_layout.addWidget(label)
            row_layout.addStretch()
            row_layout.addWidget(delete_btn)

            item.setSizeHint(row.sizeHint())
            self.list_widget.setItemWidget(item, row)

    def remove_plugin(self, file_name: str):
        """Remove one plugin file and unload it from the running app."""
        plugin_file = self.plugins_dir / file_name

        if not plugin_file.exists():
            return

        confirm = QMessageBox.question(
            self,
            "Confirm Remove",
            f"Are you sure you want to remove {file_name}?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )
        if confirm != QMessageBox.StandardButton.Yes:
            return

        try:
            plugin_manager = self.store.plugin_manager
            plugins_page = self.store.main_window.plugins_page

            # Get plugin object BEFORE deleting file
            plugin = None
            plugin_display_name = None

            for p in list(plugin_manager.plugins.values()):
                if hasattr(p, "file_path") and Path(p.file_path).name == file_name:
                    plugin = p
                    plugin_display_name = p.name()
                    break

            # Delete file
            plugin_file.unlink()
            logger.info(f"Removed plugin file: {file_name}")

            #  Fully unload plugin
            if plugin:
                try:
                    plugin.unload()
                except Exception as e:
                    logger.error(f"Error unloading {plugin_display_name}: {e}")

                plugin_manager.loaded_plugins = [
                    p for p in plugin_manager.loaded_plugins if p is not plugin
                ]

                plugin_manager.plugins.pop(plugin_display_name, None)

                # Remove widget
                widget = plugins_page.plugin_widgets.pop(plugin_display_name, None)
                if widget:
                    if plugins_page.stack.currentWidget() == widget:
                        plugins_page.stack.setCurrentWidget(QWidget())
                    widget.setParent(None)
                    widget.deleteLater()

                # Remove sidebar item (NOW using the display name)
                self.store.main_window.remove_plugin_sidebar_item(plugin_display_name)

            # Refresh list
            self.refresh_installed_plugins()

        except Exception as e:
            logger.error(f"Failed to remove plugin {file_name}: {e}")
            QMessageBox.warning(self, "Error", f"Failed to remove plugin: {e}")
