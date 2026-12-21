from src.utils.logger_module.omix_logger import OmixForgeLogger
from src.utils.constants import RUN_DIR, SAMPLE_PREP_DIR, CONFIG_FILE
from src.utils.fileops.file_handle import json_read
from pathlib import Path

logger = OmixForgeLogger.get_logger()


def _find_pipeline_schema(local_path):
    schema_path = Path(local_path) / "nextflow_schema.json"
    if schema_path.is_file():
        return schema_path

    clone_schemas = sorted(
        Path(local_path).glob("clones/*/nextflow_schema.json"),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )
    return clone_schemas[0] if clone_schemas else schema_path

from PyQt6.QtWidgets import (
     QVBoxLayout, QLabel,
    QHBoxLayout, QGridLayout, QPushButton, QDialog, QLineEdit, 
    QFileDialog, QComboBox, QCheckBox, QScrollArea, QWidget
)
from PyQt6.QtGui import QFont



class PipelineArgsDialog(QDialog):
    """Dialog to collect pipeline arguments and build JSON config."""

    def __init__(self, pipeline_name: str, run_dir:str,  pipeline_info :dict, sample_sheet_path=None, parent=None):
        super().__init__(parent)
        self.setObjectName("pipelineArgsDialog")
        self.setWindowTitle(f"Configure {pipeline_name}")
        self.setGeometry(100, 100, 600, 500)
        self.pipeline_name = pipeline_name
        self.pipeline_info = pipeline_info
        self.run_dir = run_dir
        self.params_list = {}
        self.config = {}

        self.constants = json_read(CONFIG_FILE)
        self.RUN_DIR = self.constants.get("folders",{}).get("RUN_DIR", RUN_DIR)
        self.SAMPLE_PREP_DIR =  self.constants.get("folders",{}).get("SAMPLE_PREP_DIR", SAMPLE_PREP_DIR)
  
        
        layout = QVBoxLayout()

        self.params_extraction()

        # Parameter group selector (populated from self.params_list)
        self.params_widgets = {}  # key -> widget for dynamic params
        self.def_combo = QComboBox()
        defs = list(self.params_list.keys()) if isinstance(self.params_list, dict) else []
        if defs:
            self.def_combo.addItem("-- Select parameter group --")
            for d in defs:
                self.def_combo.addItem(d)
        else:
            self.def_combo.addItem("-- No parameter groups available --")
            self.def_combo.setEnabled(False)

        self.def_combo.currentTextChanged.connect(self.on_def_change)
        layout.addWidget(QLabel("Parameter Groups:"))
        layout.addWidget(self.def_combo)

        # Container for dynamically rendered parameter widgets
        self.params_container = QWidget()
        self.params_container.setStyleSheet("background: transparent;")
        self.params_layout = QVBoxLayout(self.params_container)
        scroll = QScrollArea()
        scroll.viewport().setStyleSheet("background: transparent;")
        scroll.setWidgetResizable(True)
        scroll.setWidget(self.params_container)
        scroll.setFixedHeight(200)
        layout.addWidget(scroll)

        # Title
        title = QLabel(f"Pipeline Configuration: {pipeline_name}")
        title.setFont(QFont("Noto Sans", 12, QFont.Weight.Bold))
        layout.addWidget(title)
        
        # Mandatory args grid
        args_layout = QGridLayout()
        row = 0
        
        # Input (sample sheet)
        args_layout.addWidget(QLabel("input (sample sheet):"), row, 0)
        self.input_field = QLineEdit()
        if sample_sheet_path:
            self.input_field.setText(sample_sheet_path)
        browse_btn = QPushButton("Browse")
        browse_btn.clicked.connect(self.browse_input)
        input_h = QHBoxLayout()
        input_h.addWidget(self.input_field)
        input_h.addWidget(browse_btn)
        args_layout.addLayout(input_h, row, 1)
        row += 1
        
        # Output directory
        args_layout.addWidget(QLabel("outdir:"), row, 0)
        self.outdir_field = QLineEdit()
        self.outdir_field.setText(self.run_dir)
        args_layout.addWidget(self.outdir_field, row, 1)
        row += 1

        # Revision selector
        args_layout.addWidget(QLabel("revision:"), row, 0)
        self.revision_combo = QComboBox()
        revision_options = self._get_revision_options()
        for rev in revision_options:
            self.revision_combo.addItem(str(rev))
        if revision_options:
            default_revision = "master" if "master" in revision_options else revision_options[0]
            idx = revision_options.index(default_revision)
            self.revision_combo.setCurrentIndex(idx)
        args_layout.addWidget(self.revision_combo, row, 1)
        row += 1

        layout.addLayout(args_layout)
        
        # Submit to remote server option
        self.submit_to_server_checkbox = QCheckBox("Submit to server")
        self.submit_to_server_checkbox.setObjectName("submitToServerCheckbox")
        self.submit_to_server_checkbox.stateChanged.connect(self.on_submit_to_server_toggled)
        layout.addWidget(self.submit_to_server_checkbox)

        self.offline_mode_checkbox = QCheckBox(
            "Run in offline mode (use cached nf-core configs)"
        )
        self.offline_mode_checkbox.setObjectName("offlineModeCheckbox")
        self.offline_mode_checkbox.setChecked(True)
        layout.addWidget(self.offline_mode_checkbox)

        layout.addWidget(QLabel("Select SSH Server:"))
        self.server_selector = QComboBox()
        self.server_selector.setEnabled(False)
        layout.addWidget(self.server_selector)

        self.server_list = []
        self.load_server_list()

        # Optional args section
        opt_label = QLabel("Additional Arguments :")
        opt_label.setFont(QFont("Noto Sans", 10, QFont.Weight.Bold))
        layout.addWidget(opt_label)
        
        self.custom_args = []
        self.custom_args_layout = QVBoxLayout()
        layout.addLayout(self.custom_args_layout)
        
        # Add custom arg button
        add_arg_btn = QPushButton("+ Add Argument")
        add_arg_btn.clicked.connect(self.add_custom_arg)
        layout.addWidget(add_arg_btn)
        
        layout.addStretch()
        
        # Buttons
        btn_layout = QHBoxLayout()
        ok_btn = QPushButton("Run Pipeline")
        cancel_btn = QPushButton("Cancel")
        ok_btn.clicked.connect(self.accept)
        cancel_btn.clicked.connect(self.reject)
        btn_layout.addWidget(ok_btn)
        btn_layout.addWidget(cancel_btn)
        layout.addLayout(btn_layout)
        
        self.setLayout(layout)
    
    def browse_input(self):
        path, _ = QFileDialog.getOpenFileName(self, "Select sample sheet", str(self.SAMPLE_PREP_DIR), "CSV Files (*.csv)")
        if path:
            self.input_field.setText(path)

    

    
    def add_custom_arg(self):
        """Add a custom argument field."""
        arg_layout = QHBoxLayout()
        key_field = QLineEdit()
        key_field.setPlaceholderText("Key (e.g., max_cpus)")
        value_field = QLineEdit()
        value_field.setPlaceholderText("Value")
        remove_btn = QPushButton("Remove")
        remove_btn.setMaximumWidth(70)
        
        def remove_arg():
            # Remove from layout and custom_args list
            for i in range(self.custom_args_layout.count()):
                if self.custom_args_layout.itemAt(i) == arg_layout:
                    self.custom_args_layout.takeAt(i)
                    break
            self.custom_args.remove((key_field, value_field))
            # Clean up widgets
            key_field.deleteLater()
            value_field.deleteLater()
            remove_btn.deleteLater()
        
        remove_btn.clicked.connect(remove_arg)
        
        arg_layout.addWidget(key_field)
        arg_layout.addWidget(value_field)
        arg_layout.addWidget(remove_btn)
        
        self.custom_args_layout.addLayout(arg_layout)
        self.custom_args.append((key_field, value_field))
    
    def on_def_change(self, text):
        # Clear existing rendered widgets
        while self.params_layout.count() > 0:
            item = self.params_layout.takeAt(0)
            if item.layout():
                # It's a layout, clear all its widgets
                while item.layout().count() > 0:
                    child = item.layout().takeAt(0)
                    if child.widget():
                        child.widget().deleteLater()
            elif item.widget():
                item.widget().deleteLater()
        
        self.params_widgets.clear()

        if not text or text.startswith("--"):
            return

        definition = self.params_list.get(text, {})
        properties = definition.get('properties', {}) if isinstance(definition, dict) else {}

        for key, meta in properties.items():
            # Skip hidden properties
            if isinstance(meta, dict) and meta.get('hidden', False):
                continue
            if key in ['input', 'outdir']:
                continue  # already handled as mandatory args
            label = QLabel(f"{key}:")
            help_text = ''
            if isinstance(meta, dict):
                help_text = meta.get('description') or meta.get('help_text') or ''

            # Choose widget type based on declared type
            w = None
            if isinstance(meta, dict) and meta.get('type') == 'boolean':
                cb = QCheckBox()
                if meta.get('default') is True:
                    cb.setChecked(True)
                w = cb
            elif isinstance(meta, dict) and meta.get('type') == 'string' and 'enum' in meta:
                combo = QComboBox()
                for option in meta['enum']:
                    combo.addItem(str(option))
                w = combo
            elif 'path' in meta.get('format', "").lower():
                # FIXED: Store the QLineEdit directly, not the wrapper widget
                le = QLineEdit()
                if help_text:
                    le.setPlaceholderText(help_text)
                browse_btn = QPushButton("Browse")
                
                def make_browse_handler(line_edit, param_key):
                    def browse_path():
                        path, _ = QFileDialog.getOpenFileName(self, f"Select file for {param_key}", str(self.RUN_DIR))
                        if path:
                            line_edit.setText(path)
                    return browse_path
                
                browse_btn.clicked.connect(make_browse_handler(le, key))
                
                # Create wrapper for display but store the QLineEdit for data retrieval
                row_widget = QWidget()
                path_h = QHBoxLayout(row_widget)
                path_h.addWidget(le)
                path_h.addWidget(browse_btn)
                path_h.setContentsMargins(0, 0, 0, 0)
                
                row = QHBoxLayout()
                row.addWidget(label)
                row.addWidget(row_widget)
                self.params_layout.addLayout(row)
                
                # Store the QLineEdit, not the wrapper
                self.params_widgets[key] = le
                continue  # Skip the common layout code below
            else:
                le = QLineEdit()
                if help_text:
                    le.setPlaceholderText(help_text)
                w = le

            row = QHBoxLayout()
            row.addWidget(label)
            row.addWidget(w)
            self.params_layout.addLayout(row)
            self.params_widgets[key] = w

    def _get_revision_options(self):
        """Return revision choices with "master" preferred by default."""
        revisions = self.pipeline_info.get("revisions", []) if isinstance(self.pipeline_info, dict) else []
        if not isinstance(revisions, list):
            revisions = []

        cleaned = []
        for rev in revisions:
            value = str(rev).strip()
            if value and value not in cleaned:
                cleaned.append(value)

        if not cleaned:
            return ["master"]

        if "master" in cleaned:
            ordered = ["master"] + [rev for rev in cleaned if rev != "master"]
            return ordered

        return cleaned

    def get_config(self):
        """Return the config as a dictionary."""
        config = {}
        
        # Mandatory args
        if self.input_field.text():
            config["input"] = self.input_field.text()
        if self.outdir_field.text():
            config["outdir"] = self.outdir_field.text()
        if self.revision_combo.currentText():
            config["rev"] = self.revision_combo.currentText().strip()
        else:
            config["rev"] = "master"
        
        # Custom args
        for key_field, value_field in self.custom_args:
            k = key_field.text().strip()
            v = value_field.text().strip()
            if k and v:
                config[k] = v

        # Dynamic params from selected definition
        for k, widget in self.params_widgets.items():
            try:
                if isinstance(widget, QCheckBox):
                    config[k] = widget.isChecked()
                elif isinstance(widget, QComboBox):
                    val = widget.currentText()
                    if val:
                        config[k] = val
                elif isinstance(widget, QLineEdit):
                    val = widget.text().strip()
                    if val:
                        config[k] = val
            except Exception as e:
                logger.error(f"Error retrieving value for {k}: {e}")
                continue

        # server submit options
        config["submit_to_server"] = self.submit_to_server_checkbox.isChecked()
        config["offline_mode"] = self.offline_mode_checkbox.isChecked()
        if config["submit_to_server"] and self.server_selector.currentText():
            server_name = self.server_selector.currentText()
            config["ssh_server"] = next((s for s in self.server_list if s.get("name") == server_name), None)

        return config
    
    def load_server_list(self):
        data = self.constants.get("server", []) if isinstance(self.constants, dict) else []
        self.server_list = [s for s in data if isinstance(s, dict)]
        self.server_selector.clear()
        if not self.server_list:
            self.server_selector.addItem("No servers configured")
            self.server_selector.setEnabled(False)
            return

        self.server_selector.addItem("-- Select server --")
        for server in self.server_list:
            self.server_selector.addItem(server.get("name", server.get("host", "unnamed")))

    def on_submit_to_server_toggled(self, state):
        is_on = state == 2  # Qt.Checked
        if self.server_list:
            self.server_selector.setEnabled(is_on)
        else:
            self.server_selector.setEnabled(False)

    def params_extraction(self):
        """Extract parameters into a list of command-line arguments."""
        try:
            schema_path = _find_pipeline_schema(self.pipeline_info["local path"])
            json_content = json_read(str(schema_path))
            self.params_list = json_content.get("definitions", {})
            if "$defs" in json_content.keys():
                self.params_list = json_content.get("$defs", {})
        except Exception as json_e:
            logger.error(f"Error extracting pipeline parameters: {json_e}")
            self.pipeline_params = []