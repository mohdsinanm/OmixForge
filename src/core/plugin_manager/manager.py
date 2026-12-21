import importlib.util
import json
import sys
from pathlib import Path
from typing import List

from src.core.plugin_manager.plugin_api import PluginBase, API_VERSION
from src.utils.logger_module.omix_logger import OmixForgeLogger
from src.utils.constants import PLUGIN_DIR
from src.utils.theme_manager import theme_manager


logger  = OmixForgeLogger.get_logger()

class PluginManager:

    def __init__(self):
        """Initialize the PluginManager and discover plugins directory."""
        self.plugins_dir = self.get_plugins_dir()
        self.loaded_plugins: List[PluginBase] = []
        self.plugins = {}

        # Notify all loaded plugins whenever the application theme changes
        theme_manager.theme_changed.connect(self._on_theme_changed)

    def discover_plugin_files(self):
        """Discover all plugin Python files in the plugins directory.
        
        Returns
        -------
        list
            List of Path objects to plugin files.
        """
        return list(self.plugins_dir.glob("*.py"))

    def load_all(self, window):
        """Load all available plugins and register them with the main window.
        
        Parameters
        ----------
        window : MainWindow
            The main application window to register plugins with.
        """
        self.window = window
        self.plugins_page = window.plugins_page

        for file in self.discover_plugin_files():
            try:
                plugin = self._load_plugin_file(file)

                if plugin.api_version() != API_VERSION:
                    logger.warning(f"Plugin {plugin.name()} incompatible API")
                    continue

                plugin.load(window, self.plugins_page)

                self.plugins[plugin.name()] = plugin

                window.add_plugin_sidebar_item(plugin.name())

                self.loaded_plugins.append(plugin)

                logger.info(f"Loaded plugin: {plugin.name()}")

            except Exception as e:
                logger.error(f"Failed loading {file.name}: {e}")


    def _load_plugin_file(self, path: Path) -> PluginBase:
        """Dynamically load a plugin module from file path.
        
        Parameters
        ----------
        path : Path
            Path to the plugin Python file.
        
        Returns
        -------
        PluginBase
            Instantiated plugin object.
        
        Raises
        ------
        RuntimeError
            If plugin class is missing or doesn't inherit PluginBase.
        """
        spec = importlib.util.spec_from_file_location(path.stem, path)
        module = importlib.util.module_from_spec(spec)
        sys.modules[path.stem] = module
        spec.loader.exec_module(module)

        plugin_class = getattr(module, "Plugin", None)

        if plugin_class is None:
            raise RuntimeError("Plugin must define class Plugin")

        instance = plugin_class()
        instance.file_path = str(path)

        if not isinstance(instance, PluginBase):
            raise RuntimeError("Plugin must inherit PluginBase")

        return instance

    def unload_all(self):
        """Unload all loaded plugins and perform cleanup."""
        for plugin in self.loaded_plugins:
            try:
                plugin.unload()
            except Exception as e:
                logger.error(f"Failed unloading {plugin.name()}: {e}")

        self.loaded_plugins.clear()

    def get_plugins_dir(self) -> Path:
        """Get or create the plugins directory configured in app settings."""
        from src.utils.constants import CONFIG_FILE

        plugins = PLUGIN_DIR
        try:
            with CONFIG_FILE.open("r", encoding="utf-8") as config_file:
                app_config = json.load(config_file)
            configured = app_config.get("folders", {}).get("PLUGIN_DIR")
            if configured:
                plugins = Path(configured).expanduser()
        except (OSError, json.JSONDecodeError, AttributeError):
            pass

        plugins.mkdir(parents=True, exist_ok=True)
        return plugins
    def _on_theme_changed(self, theme_name: str):
        """Dispatch theme change event to all loaded plugins.

        Parameters
        ----------
        theme_name : str
            Either "light" or "dark".
        """
        for plugin in self.loaded_plugins:
            try:
                plugin.on_theme_changed(theme_name)
            except Exception as e:
                logger.error(f"Plugin {plugin.name()} raised error in on_theme_changed: {e}")
