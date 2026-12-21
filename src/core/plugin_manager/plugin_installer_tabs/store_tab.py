from typing import TYPE_CHECKING

from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QListWidget, QListWidgetItem, QPushButton,
    QLabel, QMessageBox, QLineEdit, QHBoxLayout
)
from src.utils.resource import get_plugins_dir, resource_path
from src.utils.theme_manager import theme_manager
import requests
from PyQt6.QtCore import Qt, QSize
from PyQt6.QtGui import QIcon
from src.utils.logger_module.omix_logger import OmixForgeLogger
from src.core.plugin_manager.plugin_installer_tabs.lib_imports import *
from src.utils.constants import PLUGINS_API_URL

logger = OmixForgeLogger.get_logger()

if TYPE_CHECKING:
    from src.core.plugin_manager.plugin_installer import PluginStore

class StoreTab(QWidget):
    """Fetch plugins from public GitHub repo with search functionality"""

    def __init__(self, store: "PluginStore"):
        super().__init__()
        self.setObjectName("pluginStoreTab")
        self.store = store

        layout = QVBoxLayout(self)

        # Search and refresh controls
        search_layout = QHBoxLayout()
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Search plugins...")
        self.search_input.textChanged.connect(self.filter_plugins)
        search_layout.addWidget(self.search_input, 1)

        self.refresh_button = QPushButton("Refresh")
        self.refresh_button.setObjectName("refreshPluginStoreButton")
        self.refresh_button.clicked.connect(self.fetch_available_plugins)
        search_layout.addWidget(self.refresh_button)
        layout.addLayout(search_layout)

        # Plugin list
        self.list_widget = QListWidget()
        self.list_widget.setObjectName("availablePluginsList")
        layout.addWidget(QLabel("Available plugins:"))
        layout.addWidget(self.list_widget)

        self.plugins_dir = get_plugins_dir()
        self.install_buttons = {}
        theme_manager.theme_changed.connect(self._refresh_install_icons)
        self.available_plugins = []       # Full list
        self.filtered_plugins = []        # Filtered by search

        # self.fetch_available_plugins()

    def fetch_available_plugins(self):
        """Fetch plugin files from GitHub repo"""
        try:
            api_url = PLUGINS_API_URL
            r = requests.get(api_url)
            r.raise_for_status()
            contents = r.json()
            self.available_plugins = [f['name'] for f in contents if f['name'].endswith(".py") and f['name'] !='check_plugins.py']
            self.filter_plugins(self.search_input.text())
        except Exception as e:
            logger.error(f"Failed to fetch plugins: {e}")
            QMessageBox.warning(self, "Error", f"Failed to fetch plugins: {e}")

    def _refresh_install_icons(self, _theme_name):
        icon_name = (
            "src/assets/install_dark.svg"
            if theme_manager.is_dark()
            else "src/assets/install.svg"
        )
        icon = QIcon(resource_path(icon_name))
        for install_btn in self.install_buttons.values():
            install_btn.setIcon(icon)

    def update_list(self):
        """Update QListWidget with filtered plugins and row actions."""
        self.list_widget.clear()
        self.install_buttons.clear()

        for plugin_name in self.filtered_plugins:
            item = QListWidgetItem(self.list_widget)
            row = QWidget()
            row_layout = QHBoxLayout(row)
            row_layout.setContentsMargins(8, 4, 8, 4)

            label = QLabel(plugin_name)
            install_btn = QPushButton()
            install_btn.setObjectName("deletePluginButton")
            install_btn.setFixedSize(42, 40)
            install_btn.setIconSize(QSize(20, 20))
            install_btn.setIcon(QIcon(resource_path(
                "src/assets/install_dark.svg"
                if theme_manager.is_dark()
                else "src/assets/install.svg"
            )))
            install_btn.setEnabled(not (self.plugins_dir / plugin_name).exists())
            install_btn.setToolTip(
                f"{plugin_name} is already installed"
                if not install_btn.isEnabled()
                else f"Install {plugin_name}"
            )
            install_btn.clicked.connect(
                lambda checked=False, name=plugin_name: self.install_plugin(name)
            )
            install_btn.setAccessibleName(f"Install {plugin_name}")
            install_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            self.install_buttons[plugin_name] = install_btn

            row_layout.addWidget(label)
            row_layout.addStretch()
            row_layout.addWidget(install_btn)

            item.setSizeHint(row.sizeHint())
            self.list_widget.setItemWidget(item, row)

    def filter_plugins(self, text: str):
        """Filter available plugins based on search input"""
        text = text.lower()
        self.filtered_plugins = [p for p in self.available_plugins if text in p.lower()]
        self.update_list()

    def install_plugin(self, plugin_name: str):
        dest_file = self.plugins_dir / plugin_name

        if dest_file.exists():
            QMessageBox.information(self, "Already Installed", f"{plugin_name} is already installed.")
            return

        try:
            url = f"https://raw.githubusercontent.com/mohdsinanm/OmixForge-plugins/main/{plugin_name}"
            r = requests.get(url)
            r.raise_for_status()
            dest_file.write_bytes(r.content)
            QMessageBox.information(self, "Installed", f"{plugin_name} installed successfully.")
            logger.info(f"Installed plugin: {plugin_name}")

            # --- Load only the newly installed plugin ---
            plugin = self.store.plugin_manager._load_plugin_file(dest_file)
            plugin.load(self.store.main_window, self.store.main_window.plugins_page)

            # Add to plugin manager dict
            self.store.plugin_manager.plugins[plugin.name()] = plugin
            self.store.plugin_manager.loaded_plugins.append(plugin)

            # Add to sidebar if not present
            sidebar = self.store.main_window.sidebar_list
            existing_names = [
                sidebar.item(i).data(Qt.ItemDataRole.UserRole)[1]
                for i in range(sidebar.count())
                if sidebar.item(i).data(Qt.ItemDataRole.UserRole)
            ]
            if plugin.name() not in existing_names:
                self.store.main_window.add_plugin_sidebar_item(plugin.name())

            # Refresh both plugin views
            self.store.manage_tab.refresh_installed_plugins()
            self.update_list()

        except Exception as e:
            logger.error(f"Failed to install plugin {plugin_name}: {e}")
            QMessageBox.warning(self, "Error", f"Failed to install plugin: {e}")

