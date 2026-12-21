from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import sys
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from jsonschema.validators import validator_for

from src.core.status_page.run_state import (
    classify_run_log,
    is_private_run,
    pid_is_running,
    process_start_token,
)
from src.utils.constants import (
    CONFIG_DIR,
    CONFIG_FILE,
    DATA_DIR,
    PIPELINES_RUNS,
    PIPELINE_DIR,
    RUN_DIR,
    SAMPLE_PREP_DIR,
)

logger = logging.getLogger(__name__)


_CONFIG_ID_PATTERN = re.compile(r"^[0-9a-f]{32}$")
_REVISION_PATTERN = re.compile(r"^[A-Za-z0-9_./-]{1,128}$")
_SECRET_KEY_PARTS = (
    "password",
    "passwd",
    "token",
    "secret",
    "api_key",
    "access_key",
    "private_key",
    "credential",
    "authorization",
)
_SECRET_VALUE_PATTERN = re.compile(
    r"(?i)\b(password|passwd|token|secret|api[_-]?key|access[_-]?key|"
    r"private[_-]?key|credential|authorization)\b(\s*[:=]\s*)"
    r'("[^"]*"|\'[^\']*\'|[^\s,;]+)'
)
_BEARER_PATTERN = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/-]+=*")
_URL_CREDENTIAL_PATTERN = re.compile(r"(?i)(https?://)[^/@\s]+:[^/@\s]+@")


class MCPService:
    """Expose filesystem-backed workflow and execution data to MCP tools."""

    def __init__(
        self,
        *,
        pipeline_dir: str | Path | None = None,
        run_dir: str | Path | None = None,
        pipeline_runs_dir: str | Path | None = None,
        config_dir: str | Path | None = None,
        settings_file: str | Path | None = None,
        allow_config_write: bool = False,
        allow_execution: bool = False,
        nextflow_executable: str | None = None,
    ) -> None:
        self.settings_file = Path(settings_file or CONFIG_FILE)
        app_config: dict[str, Any] = {}
        if self.settings_file.is_file():
            loaded_config = json.loads(self.settings_file.read_text(encoding="utf-8"))
            if isinstance(loaded_config, dict):
                app_config = loaded_config

        folders = app_config.get("folders", {})
        if not isinstance(folders, dict):
            folders = {}

        self.pipeline_dir = Path(
            pipeline_dir or folders.get("PIPELINE_DIR", PIPELINE_DIR)
        ).expanduser()
        self.run_dir = Path(run_dir or folders.get("RUN_DIR", RUN_DIR)).expanduser()
        self.pipeline_runs_dir = Path(
            pipeline_runs_dir or folders.get("PIPELINES_RUNS", PIPELINES_RUNS)
        ).expanduser()
        self.config_dir = Path(
            config_dir or Path(folders.get("CONFIG_DIR", CONFIG_DIR)) / "mcp_workflow_configs"
        ).expanduser()
        self.data_dir = Path(folders.get("DATA_DIR", DATA_DIR)).expanduser()
        self.sample_prep_dir = Path(
            folders.get("SAMPLE_PREP_DIR", SAMPLE_PREP_DIR)
        ).expanduser()
        self.authorized_workspace_roots = tuple(
            path.resolve()
            for path in (
                self.data_dir,
                self.run_dir,
                self.sample_prep_dir,
                self.pipeline_dir,
            )
        )
        self.allow_config_write = allow_config_write
        self.allow_execution = allow_execution
        self.nextflow_executable = nextflow_executable or shutil.which("nextflow") or "nextflow"

    def ensure_enabled(self) -> None:
        """Reject MCP access when disabled in the live application settings."""
        if not self.settings_file.is_file():
            return

        app_config = json.loads(self.settings_file.read_text(encoding="utf-8"))
        if not isinstance(app_config, dict):
            raise ValueError("OmixForge settings must contain a JSON object.")
        app_settings = app_config.get("app", {})
        if not isinstance(app_settings, dict):
            raise ValueError("OmixForge application settings must contain a JSON object.")
        enabled = app_settings.get("mcp_enabled", True)
        if not isinstance(enabled, bool):
            raise ValueError("The MCP enabled setting must be a boolean.")
        if not enabled:
            raise PermissionError("MCP access is disabled in OmixForge settings.")

    def list_workflows(self) -> list[dict[str, str]]:
        root = self.pipeline_dir.resolve()
        if not root.exists():
            return []
        if not root.is_dir():
            raise NotADirectoryError(f"Configured pipeline location is not a directory: {root}")

        workflows = []
        for path in sorted(root.iterdir(), key=lambda item: item.name.casefold()):
            if path.name.startswith(".") or path.is_symlink() or not path.is_dir():
                continue
            workflow_path = path.resolve()
            if not workflow_path.is_relative_to(root):
                continue
            if not self._has_workflow_source(workflow_path):
                continue
            workflow_id = workflow_path.relative_to(root).as_posix()
            workflows.append(
                {
                    "workflow_id": workflow_id,
                    "name": workflow_path.name,
                    "path": str(workflow_path),
                }
            )
        return workflows

    @staticmethod
    def _has_workflow_source(workflow_path: Path) -> bool:
        if (
            (workflow_path / "main.nf").is_file()
            or (workflow_path / "nextflow_schema.json").is_file()
        ):
            return True

        clones_dir = workflow_path / "clones"
        if clones_dir.is_symlink() or not clones_dir.is_dir():
            return False
        for clone in clones_dir.iterdir():
            if clone.is_symlink() or not clone.is_dir():
                continue
            resolved_clone = clone.resolve()
            if not resolved_clone.is_relative_to(workflow_path.resolve()):
                continue
            if (
                (resolved_clone / "main.nf").is_file()
                or (resolved_clone / "nextflow_schema.json").is_file()
            ):
                return True
        return False

    def inspect_workflow(self, workflow_id: str) -> dict[str, Any]:
        workflow_path = self._workflow_path(workflow_id)
        canonical_id = workflow_path.relative_to(self.pipeline_dir.resolve()).as_posix()
        schema = self._read_schema(workflow_path, required=False)
        metadata = {}
        if schema:
            for key in (
                "name",
                "title",
                "description",
                "version",
                "homepage",
                "documentation",
            ):
                value = schema.get(key)
                if isinstance(value, (str, int, float)):
                    metadata[key] = value
        configuration_files = []
        nextflow_config = workflow_path / "nextflow.config"
        if (
            nextflow_config.resolve().is_relative_to(workflow_path)
            and nextflow_config.is_file()
        ):
            configuration_files.append(nextflow_config.name)
        if schema:
            configuration_files.append("nextflow_schema.json")
        return {
            "workflow_id": canonical_id,
            "name": workflow_path.name,
            "path": str(workflow_path),
            "metadata": metadata,
            "has_parameter_schema": bool(schema),
            "configuration_files": configuration_files,
        }

    def read_workflow_config_file(self, workflow_id: str, filename: str) -> str:
        if filename not in {"nextflow.config", "nextflow_schema.json"}:
            raise ValueError(
                "Only nextflow.config and nextflow_schema.json can be read through MCP."
            )
        workflow_path = self._workflow_path(workflow_id)
        if filename == "nextflow_schema.json":
            content = json.dumps(self._read_schema(workflow_path), indent=2)
            return self._redact_log(content[-20_000:])
        path = (workflow_path / filename).resolve()
        if not path.is_relative_to(workflow_path) or not path.is_file():
            raise FileNotFoundError(f"Workflow configuration file not found: {filename}")
        return self._redact_log(self._read_log_tail(path, 20_000))

    def get_workflow_parameters(self, workflow_id: str) -> list[dict[str, Any]]:
        schema = self._read_schema(self._workflow_path(workflow_id))
        properties, required_names = self._schema_properties(schema)

        parameters = []
        for name, details in properties.items():
            normalized_name = name.casefold().replace("-", "_")
            if any(part in normalized_name for part in _SECRET_KEY_PARTS):
                continue
            if not isinstance(details, dict):
                details = {}
            parameter = {
                "name": name,
                "type": details.get("type"),
                "description": details.get("description", ""),
                "required": name in required_names,
            }
            for field in ("default", "enum", "format", "examples"):
                if field in details:
                    parameter[field] = details[field]
            parameters.append(parameter)
        return parameters

    def validate_workflow_config(
        self, workflow_id: str, parameters: dict[str, Any]
    ) -> dict[str, Any]:
        if not isinstance(parameters, dict):
            raise TypeError("Workflow parameters must be a JSON object.")
        self._reject_secret_parameters(parameters)
        schema = self._read_schema(self._workflow_path(workflow_id))
        self._reject_external_schema_refs(schema)
        validator_type = validator_for(schema)
        validator_type.check_schema(schema)
        validator = validator_type(schema)

        errors = []
        for error in sorted(
            validator.iter_errors(parameters),
            key=lambda item: tuple(str(part) for part in item.absolute_path),
        ):
            parameter = ".".join(str(part) for part in error.absolute_path) or "$"
            message = (
                "A required parameter is missing."
                if error.validator == "required"
                else "The value does not match the workflow parameter schema."
            )
            errors.append({"parameter": parameter, "message": message})
        errors.extend(self._workspace_path_errors(parameters, schema))
        canonical_id = self._canonical_workflow_id(workflow_id)
        return {"workflow_id": canonical_id, "valid": not errors, "errors": errors}

    def list_workflow_configs(self) -> list[dict[str, str]]:
        if self.config_dir.is_symlink():
            raise PermissionError("Workflow configuration directory must not be a symlink.")
        if not self.config_dir.exists():
            return []
        configs = []
        for path in sorted(self.config_dir.glob("*.json")):
            if not _CONFIG_ID_PATTERN.fullmatch(path.stem):
                continue
            try:
                config = self._read_config(path.stem)
            except PermissionError as error:
                logger.warning(
                    "Hiding MCP configuration %s from public access: %s",
                    path.stem,
                    error,
                )
                continue
            configs.append(
                {
                    "config_id": config["config_id"],
                    "workflow_id": config["workflow_id"],
                    "name": config["name"],
                    "revision": config["revision"],
                }
            )
        return configs

    def get_workflow_config(self, config_id: str) -> dict[str, Any]:
        return self._read_config(config_id)

    def create_workflow_config(
        self,
        workflow_id: str,
        name: str,
        parameters: dict[str, Any],
        revision: str = "master",
    ) -> dict[str, Any]:
        self.ensure_config_write_enabled()
        self._validate_revision(revision)
        if not isinstance(parameters, dict):
            raise TypeError("Workflow parameters must be a JSON object.")
        if not isinstance(name, str):
            raise TypeError("Configuration name must be a string.")

        config_id = uuid.uuid4().hex
        normalized_parameters = self._normalize_workspace_paths(workflow_id, parameters)
        validation = self.validate_workflow_config(workflow_id, normalized_parameters)
        if not validation["valid"]:
            raise ValueError(f"Invalid workflow configuration: {validation['errors']}")
        config = {
            "config_id": config_id,
            "workflow_id": self._canonical_workflow_id(workflow_id),
            "name": name.strip(),
            "revision": revision,
            "parameters": normalized_parameters,
        }
        if not config["name"] or len(config["name"]) > 128:
            raise ValueError("Configuration name must contain 1 to 128 characters.")
        self._write_config(config)
        return config

    def update_workflow_config(
        self,
        config_id: str,
        parameters: dict[str, Any],
        revision: str | None = None,
        *,
        expected_config: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        self.ensure_config_write_enabled()
        if not isinstance(parameters, dict):
            raise TypeError("Workflow parameters must be a JSON object.")
        config = self._read_config(config_id)
        if expected_config is not None and config != expected_config:
            raise RuntimeError(
                "Workflow configuration changed after approval. Review it and retry."
            )
        updated_parameters = dict(config["parameters"])
        updated_parameters.update(parameters)
        updated_parameters = self._normalize_workspace_paths(
            config["workflow_id"], updated_parameters
        )
        self._reject_secret_parameters(updated_parameters)
        validation = self.validate_workflow_config(config["workflow_id"], updated_parameters)
        if not validation["valid"]:
            raise ValueError(f"Invalid workflow configuration: {validation['errors']}")
        if revision is not None:
            self._validate_revision(revision)
            config["revision"] = revision
        config["parameters"] = updated_parameters
        self._write_config(config)
        return config

    def ensure_execution_enabled(self) -> None:
        if not self.allow_execution:
            raise PermissionError(
                "Workflow execution is disabled. Start the MCP server with "
                "--allow-execution to enable it."
            )

    def launch_workflow(
        self,
        config_id: str,
        *,
        expected_config: dict[str, Any] | None = None,
    ) -> dict[str, str]:
        self.ensure_execution_enabled()
        config = self._read_config(config_id)
        if expected_config is not None and config != expected_config:
            raise RuntimeError(
                "Workflow configuration changed after approval. Review it and retry."
            )
        self._validate_revision(config["revision"])
        execution_parameters = self._normalize_workspace_paths(
            config["workflow_id"], config["parameters"]
        )

        workflow_path = self._workflow_path(config["workflow_id"])
        workflow_ref = self._workflow_reference(workflow_path)
        timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S-%f")
        stem = f"{workflow_path.name}_{timestamp}"
        execution_id = f"{stem}.txt"
        execution_dir = self.run_dir / stem
        execution_parameters["outdir"] = str(execution_dir)

        validation = self.validate_workflow_config(
            config["workflow_id"], execution_parameters
        )
        if not validation["valid"]:
            raise ValueError(f"Invalid workflow configuration: {validation['errors']}")

        log_path = self.pipeline_runs_dir / execution_id
        exit_path = execution_dir / "omixforge-run.exit"
        metadata_path = execution_dir / "omixforge-run.json"

        execution_dir.mkdir(parents=True, mode=0o700)
        self.pipeline_runs_dir.mkdir(parents=True, exist_ok=True)
        params_path = execution_dir / "params.json"
        self._write_private_json(params_path, execution_parameters)
        self._write_private_text(log_path, f"Running pipeline: {config['workflow_id']}\n")

        runner_entrypoint = (
            ["--mcp-runner"]
            if getattr(sys, "frozen", False)
            else ["-m", "src.core.mcp.runner"]
        )
        command = [
            sys.executable,
            *runner_entrypoint,
            str(log_path),
            str(exit_path),
            "--",
            self.nextflow_executable,
            "run",
            workflow_ref,
            "-revision",
            config["revision"],
            "-profile",
            "docker",
            "-params-file",
            str(params_path),
        ]
        log_descriptor = os.open(
            log_path,
            os.O_WRONLY | os.O_APPEND | getattr(os, "O_NOFOLLOW", 0),
        )
        runner_env = os.environ.copy()
        runner_env["NXF_OFFLINE"] = "1"
        with os.fdopen(log_descriptor, "a", encoding="utf-8") as runner_output:
            process = subprocess.Popen(
                command,
                cwd=execution_dir,
                stdin=subprocess.PIPE,
                stdout=runner_output,
                stderr=subprocess.STDOUT,
                start_new_session=True,
                close_fds=True,
                env=runner_env,
            )
        metadata = {
            "run_name": execution_id,
            "pipeline": workflow_ref,
            "workflow_id": config["workflow_id"],
            "pid": process.pid,
            "process_start_token": process_start_token(process.pid),
            "started_at": datetime.now().isoformat(timespec="seconds"),
            "log_path": str(log_path),
            "exit_path": str(exit_path),
            "encrypted": False,
            "access_mode": "public",
            "mcp_config_id": config_id,
        }
        try:
            self._write_private_json(metadata_path, metadata)
            if process.stdin is None:
                raise RuntimeError("Could not establish the workflow runner start gate.")
            process.stdin.write(b"start\n")
            process.stdin.close()
        except Exception:
            if process.stdin is not None:
                try:
                    process.stdin.close()
                except OSError:
                    pass
            try:
                process.terminate()
            except OSError:
                pass
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
            raise

        return {
            "execution_id": execution_id,
            "workflow_id": config["workflow_id"],
            "status": "RUNNING",
            "access_mode": "public",
        }

    def list_executions(self, limit: int = 20) -> list[dict[str, Any]]:
        if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 100:
            raise ValueError("Execution limit must be an integer from 1 to 100.")
        if not self.pipeline_runs_dir.exists():
            return []
        records = []
        for path in self.pipeline_runs_dir.glob("*.txt"):
            try:
                execution_id = path.name
                self._public_log_path(execution_id)
                log_content = self._read_log_tail(path, 20_000)
                metadata = self._read_run_metadata(execution_id)
                status = self._execution_status(execution_id, log_content, metadata)
                records.append(
                    {
                        "execution_id": execution_id,
                        "workflow_id": metadata.get(
                            "workflow_id", metadata.get("pipeline")
                        ),
                        "started_at": metadata.get("started_at"),
                        "status": status,
                        "runtime_seconds": self._runtime_seconds(
                            execution_id, metadata, status
                        ),
                        "_modified": path.stat().st_mtime,
                    }
                )
            except (FileNotFoundError, PermissionError):
                continue
        records.sort(key=lambda item: item["_modified"], reverse=True)
        for record in records:
            record.pop("_modified")
        return records[:limit]

    def get_execution_status(self, execution_id: str) -> dict[str, Any]:
        log_path = self._public_log_path(execution_id)
        metadata = self._read_run_metadata(execution_id)
        log_content = self._read_log_tail(log_path, 20_000)
        status = self._execution_status(execution_id, log_content, metadata)
        return {
            "execution_id": execution_id,
            "workflow_id": metadata.get("workflow_id", metadata.get("pipeline")),
            "started_at": metadata.get("started_at"),
            "status": status,
            "runtime_seconds": self._runtime_seconds(execution_id, metadata, status),
        }

    def get_execution_logs(self, execution_id: str, max_chars: int = 8000) -> str:
        if (
            not isinstance(max_chars, int)
            or isinstance(max_chars, bool)
            or not 1 <= max_chars <= 20_000
        ):
            raise ValueError("Log limit must be an integer from 1 to 20000 characters.")
        log_path = self._public_log_path(execution_id)
        return self._redact_log(self._read_log_tail(log_path, max_chars))

    def _workflow_path(self, workflow_id: str) -> Path:
        if not isinstance(workflow_id, str) or not workflow_id.strip():
            raise ValueError("Workflow ID must be a non-empty string.")
        parts = workflow_id.split("/")
        if any(part in ("", ".", "..") or part.startswith(".") for part in parts):
            raise ValueError("Workflow ID is not a valid installed workflow path.")

        root = self.pipeline_dir.resolve()
        if parts[0] == root.name:
            parts = parts[1:]
        if not parts:
            raise ValueError("Workflow ID must identify a workflow within the pipeline directory.")
        path = (root / Path(*parts)).resolve()
        if not path.is_relative_to(root) or not path.is_dir():
            raise FileNotFoundError(f"Installed workflow not found: {workflow_id}")
        return path

    def _canonical_workflow_id(self, workflow_id: str) -> str:
        return self._workflow_path(workflow_id).relative_to(
            self.pipeline_dir.resolve()
        ).as_posix()

    def _workflow_reference(self, workflow_path: Path) -> str:
        root = self.pipeline_dir.resolve()
        relative = workflow_path.relative_to(root).as_posix()
        if root.parent.name in {"assets", ".repos"}:
            return f"{root.name}/{relative}"
        return str(workflow_path)

    def _read_schema(self, workflow_path: Path, *, required: bool = True) -> dict[str, Any]:
        candidates = [workflow_path / "nextflow_schema.json"]
        clone_candidates = []
        for candidate in workflow_path.glob("clones/*/nextflow_schema.json"):
            resolved = candidate.resolve()
            if resolved.is_relative_to(workflow_path.resolve()) and resolved.is_file():
                clone_candidates.append(resolved)
        candidates.extend(
            sorted(clone_candidates, key=lambda item: item.stat().st_mtime, reverse=True)
        )
        for candidate in candidates:
            resolved = candidate.resolve()
            if not resolved.is_relative_to(workflow_path.resolve()) or not resolved.is_file():
                continue
            schema = json.loads(resolved.read_text(encoding="utf-8"))
            if not isinstance(schema, dict):
                raise ValueError(f"Workflow schema must contain a JSON object: {resolved}")
            return schema
        if required:
            raise FileNotFoundError(f"No Nextflow parameter schema found for {workflow_path.name}.")
        return {}

    def ensure_config_write_enabled(self) -> None:
        if not self.allow_config_write:
            raise PermissionError(
                "Workflow configuration writes are disabled. Start the MCP server with "
                "--allow-config-write to enable them."
            )

    @staticmethod
    def _validate_revision(revision: str) -> None:
        if not isinstance(revision, str) or not _REVISION_PATTERN.fullmatch(revision):
            raise ValueError("Revision must contain only letters, numbers, '.', '_', '/', or '-'.")

    @staticmethod
    def _reject_secret_parameters(value: Any, path: str = "") -> None:
        if isinstance(value, dict):
            for key, child in value.items():
                normalized = str(key).casefold().replace("-", "_")
                if any(part in normalized for part in _SECRET_KEY_PARTS):
                    raise ValueError(
                        f"Sensitive parameter names are not accepted in MCP workflow configs: "
                        f"{path + '.' if path else ''}{key}"
                    )
                MCPService._reject_secret_parameters(
                    child, f"{path}.{key}" if path else str(key)
                )
        elif isinstance(value, list):
            for index, child in enumerate(value):
                MCPService._reject_secret_parameters(child, f"{path}[{index}]")

    @staticmethod
    def _reject_external_schema_refs(value: Any) -> None:
        if isinstance(value, dict):
            reference = value.get("$ref")
            if isinstance(reference, str) and not reference.startswith("#"):
                raise ValueError("External workflow schema references are not allowed.")
            for child in value.values():
                MCPService._reject_external_schema_refs(child)
        elif isinstance(value, list):
            for child in value:
                MCPService._reject_external_schema_refs(child)

    def _config_path(self, config_id: str) -> Path:
        if not isinstance(config_id, str) or not _CONFIG_ID_PATTERN.fullmatch(config_id):
            raise ValueError("Configuration ID must be a valid OmixForge config ID.")
        if self.config_dir.is_symlink():
            raise PermissionError("Workflow configuration directory must not be a symlink.")
        root = self.config_dir.resolve()
        path = root / f"{config_id}.json"
        if path.parent != root:
            raise ValueError("Invalid configuration ID.")
        return path

    def _read_config(self, config_id: str) -> dict[str, Any]:
        path = self._config_path(config_id)
        if path.is_symlink():
            raise PermissionError("Workflow configuration symlinks are not allowed.")
        config = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(config, dict) or config.get("config_id") != config_id:
            raise ValueError(f"Invalid workflow configuration: {config_id}")
        if set(config) != {
            "config_id",
            "workflow_id",
            "name",
            "revision",
            "parameters",
        }:
            raise ValueError(f"Invalid workflow configuration fields: {config_id}")
        if not isinstance(config.get("parameters"), dict):
            raise ValueError(f"Invalid workflow configuration parameters: {config_id}")
        if not isinstance(config.get("workflow_id"), str) or not isinstance(
            config.get("name"), str
        ):
            raise ValueError(f"Invalid workflow configuration metadata: {config_id}")
        self._validate_revision(config.get("revision"))
        self._reject_secret_parameters(config["parameters"])
        validation = self.validate_workflow_config(
            config["workflow_id"], config["parameters"]
        )
        if not validation["valid"]:
            private_path_error = any(
                error["message"] == "Private run files cannot be accessed through MCP."
                for error in validation["errors"]
            )
            if private_path_error:
                raise PermissionError(
                    "This workflow configuration references private files and is "
                    "not available over MCP."
                )
            raise ValueError(f"Invalid workflow configuration: {validation['errors']}")
        return config

    def _write_config(self, config: dict[str, Any]) -> None:
        if self.config_dir.is_symlink():
            raise PermissionError("Workflow configuration directory must not be a symlink.")
        self.config_dir.mkdir(parents=True, mode=0o700, exist_ok=True)
        self.config_dir.chmod(0o700)
        self._write_private_json(self._config_path(config["config_id"]), config)

    @staticmethod
    def _write_private_text(path: Path, content: str) -> None:
        path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        descriptor = os.open(
            path,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0),
            0o600,
        )
        with os.fdopen(descriptor, "w", encoding="utf-8") as output:
            output.write(content)

    @staticmethod
    def _write_private_json(path: Path, value: dict[str, Any]) -> None:
        path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        temporary_path = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
        descriptor = os.open(
            temporary_path,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0),
            0o600,
        )
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as output:
                json.dump(value, output, indent=2)
                output.flush()
                os.fsync(output.fileno())
            temporary_path.replace(path)
        except Exception:
            temporary_path.unlink(missing_ok=True)
            raise

    def _public_log_path(self, execution_id: str) -> Path:
        if (
            not isinstance(execution_id, str)
            or Path(execution_id).name != execution_id
            or not execution_id.endswith(".txt")
            or execution_id.startswith(".")
        ):
            raise ValueError("Execution ID is not valid.")
        log_root = self.pipeline_runs_dir.resolve()
        candidate = log_root / execution_id
        if candidate.is_symlink():
            raise PermissionError("Execution log symlinks are not available over MCP.")
        log_path = candidate.resolve()
        if log_path.parent != log_root or not log_path.is_file():
            raise FileNotFoundError(f"Execution log not found: {execution_id}")

        stem = Path(execution_id).stem
        run_root = self.run_dir.resolve()
        marker = run_root / ".private_runs" / f"{stem}.json"
        archive_path = run_root / f"{stem}.tar.gz.enc"
        if marker.exists() or archive_path.exists():
            raise PermissionError("This execution is private and is not available over MCP.")
        metadata = self._read_run_metadata(execution_id)
        if metadata.get("encrypted"):
            raise PermissionError("This execution is private and is not available over MCP.")
        return log_path

    def _read_run_metadata(self, execution_id: str) -> dict[str, Any]:
        run_directory = self._run_directory(execution_id)
        if run_directory is None:
            return {}
        metadata_path = run_directory / "omixforge-run.json"
        if metadata_path.is_symlink() or not metadata_path.is_file():
            return {}
        try:
            metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            logger.warning(
                "Could not read metadata for execution %s: %s",
                execution_id,
                error,
            )
            return {}
        if not isinstance(metadata, dict):
            logger.warning("Ignoring non-object metadata for execution %s", execution_id)
            return {}
        return metadata

    def _run_directory(self, execution_id: str) -> Path | None:
        run_root = self.run_dir.resolve()
        run_directory = run_root / Path(execution_id).stem
        if run_directory.is_symlink():
            return None
        resolved = run_directory.resolve()
        return resolved if resolved.is_relative_to(run_root) else None

    @staticmethod
    def _read_log_tail(path: Path, max_chars: int) -> str:
        max_bytes = max_chars * 4
        descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        with os.fdopen(descriptor, "rb") as log_file:
            log_file.seek(0, os.SEEK_END)
            size = log_file.tell()
            log_file.seek(max(0, size - max_bytes))
            content = log_file.read().decode("utf-8", errors="replace")
        return content[-max_chars:]

    def _execution_status(
        self, execution_id: str, log_content: str, metadata: dict[str, Any]
    ) -> str:
        run_path = self._run_directory(execution_id)
        exit_candidate = run_path / "omixforge-run.exit" if run_path else None
        exit_path = exit_candidate.resolve() if exit_candidate else None
        if (
            run_path is not None
            and exit_path is not None
            and exit_path.is_relative_to(run_path)
            and exit_path.is_file()
        ):
            exit_code = exit_path.read_text(encoding="utf-8").strip()
            if exit_code == "0":
                return "COMPLETED"
            if exit_code == "143":
                return "CANCELLED"
            if exit_code == "interrupted":
                return "INTERRUPTED"
            if exit_code:
                return "FAILED"
        status = classify_run_log(log_content)
        if status not in {"Unknown", "Running"}:
            return status.upper()
        pid = metadata.get("pid")
        if pid:
            if pid_is_running(pid, metadata.get("process_start_token")):
                return "RUNNING"
            return "INTERRUPTED"
        return status.upper()

    def _runtime_seconds(
        self, execution_id: str, metadata: dict[str, Any], status: str
    ) -> float | None:
        started_at = metadata.get("started_at")
        if not isinstance(started_at, str):
            return None
        try:
            started = datetime.fromisoformat(started_at).timestamp()
            if status == "RUNNING":
                ended = time.time()
            else:
                run_directory = self._run_directory(execution_id)
                log_path = self.pipeline_runs_dir / execution_id
                exit_candidate = (
                    run_directory / "omixforge-run.exit"
                    if run_directory
                    else None
                )
                resolved_exit = exit_candidate.resolve() if exit_candidate else None
                ended = (
                    resolved_exit.stat().st_mtime
                    if run_directory
                    and resolved_exit
                    and resolved_exit.is_relative_to(run_directory)
                    and resolved_exit.is_file()
                    else log_path.stat().st_mtime
                )
        except (OSError, ValueError):
            return None
        return round(max(0.0, ended - started), 2)

    @staticmethod
    def _redact_log(content: str) -> str:
        redacted = _SECRET_VALUE_PATTERN.sub(r"\1\2[REDACTED]", content)
        redacted = _BEARER_PATTERN.sub("Bearer [REDACTED]", redacted)
        return _URL_CREDENTIAL_PATTERN.sub(r"\1[REDACTED]@", redacted)

    def _workspace_path_errors(
        self, parameters: dict[str, Any], schema: dict[str, Any]
    ) -> list[dict[str, str]]:
        properties, _ = self._schema_properties(schema)
        errors = []
        for name, value in parameters.items():
            details = properties.get(name, {})
            path_parameter = name in {"input", "outdir"}
            if isinstance(details, dict):
                path_parameter = path_parameter or "path" in str(
                    details.get("format", "")
                ).casefold()
            if not path_parameter:
                continue
            pending_values = [value]
            while pending_values:
                item = pending_values.pop()
                if isinstance(item, list):
                    pending_values.extend(item)
                    continue
                if not isinstance(item, str) or not item or "://" in item:
                    continue
                candidate = Path(item).expanduser()
                if not candidate.is_absolute():
                    base_dir = {
                        "input": self.sample_prep_dir,
                        "outdir": self.run_dir,
                    }.get(name, self.data_dir)
                    candidate = base_dir / candidate
                resolved = candidate.resolve()
                if self._is_private_run_path(resolved):
                    errors.append(
                        {
                            "parameter": name,
                            "message": "Private run files cannot be accessed through MCP.",
                        }
                    )
                    continue
                if not any(
                    resolved.is_relative_to(root)
                    for root in self.authorized_workspace_roots
                ):
                    errors.append(
                        {
                            "parameter": name,
                            "message": (
                                "Path must be inside an authorized OmixForge workspace folder."
                            ),
                        }
                    )
        return errors

    def _is_private_run_path(self, path: Path) -> bool:
        run_root = self.run_dir.resolve()
        if not path.is_relative_to(run_root):
            return False

        relative = path.relative_to(run_root)
        if not relative.parts:
            return False
        if relative.parts[0] == ".private_runs" or any(
            part.endswith(".tar.gz.enc") for part in relative.parts
        ):
            return True
        return is_private_run(relative.parts[0], run_root)

    @staticmethod
    def _schema_properties(
        schema: dict[str, Any],
    ) -> tuple[dict[str, Any], set[str]]:
        properties = schema.get("properties", {})
        if not isinstance(properties, dict):
            properties = {}
        else:
            properties = dict(properties)
        required_names = set()
        required = schema.get("required", [])
        if isinstance(required, list):
            required_names.update(required)
        groups = schema.get("$defs", schema.get("definitions", {}))
        if isinstance(groups, dict):
            for group in groups.values():
                if not isinstance(group, dict):
                    continue
                group_properties = group.get("properties", {})
                if isinstance(group_properties, dict):
                    for name, details in group_properties.items():
                        properties.setdefault(name, details)
                group_required = group.get("required", [])
                if isinstance(group_required, list):
                    required_names.update(group_required)
        return properties, required_names

    def _normalize_workspace_paths(
        self, workflow_id: str, parameters: dict[str, Any]
    ) -> dict[str, Any]:
        schema = self._read_schema(self._workflow_path(workflow_id))
        properties, _ = self._schema_properties(schema)
        normalized = dict(parameters)
        for name, value in parameters.items():
            details = properties.get(name, {})
            path_parameter = name in {"input", "outdir"}
            if isinstance(details, dict):
                path_parameter = path_parameter or "path" in str(
                    details.get("format", "")
                ).casefold()
            if not path_parameter:
                continue

            def resolve_path(item: Any) -> Any:
                if isinstance(item, list):
                    return [resolve_path(child) for child in item]
                if not isinstance(item, str) or not item or "://" in item:
                    return item
                path = Path(item).expanduser()
                if not path.is_absolute():
                    base_dir = {
                        "input": self.sample_prep_dir,
                        "outdir": self.run_dir,
                    }.get(name, self.data_dir)
                    path = base_dir / path
                return str(path.resolve())

            normalized[name] = resolve_path(value)
        return normalized
