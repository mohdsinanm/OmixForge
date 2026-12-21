import asyncio
import importlib
import json
import shutil
import sys
from io import BytesIO
from pathlib import Path
from subprocess import CompletedProcess

import pytest
from mcp.client.stdio import stdio_client
from mcp.shared.memory import create_connected_server_and_client_session
from mcp.types import ElicitResult

from src.core.mcp.server import create_mcp_server
from src.core.mcp.runner import main as run_mcp_runner
from src.core.mcp.service import MCPService


def _service(
    tmp_path, *, allow_config_write=False, allow_execution=False, settings_file=None
):
    pipeline_dir = tmp_path / "assets" / "nf-core"
    workflow_dir = pipeline_dir / "rnaseq"
    workflow_dir.mkdir(parents=True)
    (workflow_dir / "main.nf").write_text("workflow { }\n", encoding="utf-8")
    (workflow_dir / "nextflow.config").write_text("", encoding="utf-8")
    (workflow_dir / "nextflow_schema.json").write_text(
        json.dumps(
            {
                "$schema": "http://json-schema.org/draft-07/schema#",
                "name": "rnaseq",
                "description": "RNA-seq workflow",
                "type": "object",
                "required": ["input"],
                "additionalProperties": False,
                "properties": {
                    "input": {"type": "string", "format": "file-path"},
                    "outdir": {"type": "string", "format": "directory-path"},
                    "threads": {"type": "integer", "minimum": 1},
                    "mode": {"type": "string", "enum": ["fast", "full"]},
                },
                "definitions": {
                    "advanced": {
                        "properties": {
                            "extra": {"type": "boolean", "default": False}
                        }
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    run_dir = tmp_path / "runs"
    pipeline_runs_dir = tmp_path / "data" / "pipeline_runs"
    config_dir = tmp_path / "config" / "mcp_workflow_configs"
    settings_file = settings_file or tmp_path / "app.config"
    settings_file.parent.mkdir(parents=True, exist_ok=True)
    settings = (
        json.loads(settings_file.read_text(encoding="utf-8"))
        if settings_file.is_file()
        else {}
    )
    settings["folders"] = {
        "DATA_DIR": str(tmp_path / "data"),
        "RUN_DIR": str(run_dir),
        "PIPELINES_RUNS": str(pipeline_runs_dir),
        "SAMPLE_PREP_DIR": str(tmp_path / "sample_prep"),
        "PIPELINE_DIR": str(pipeline_dir),
    }
    settings_file.write_text(json.dumps(settings), encoding="utf-8")
    service = MCPService(
        pipeline_dir=pipeline_dir,
        run_dir=run_dir,
        pipeline_runs_dir=pipeline_runs_dir,
        config_dir=config_dir,
        settings_file=settings_file,
        allow_config_write=allow_config_write,
        allow_execution=allow_execution,
        nextflow_executable="nextflow-test",
    )
    return service, workflow_dir, run_dir, pipeline_runs_dir, config_dir


def test_workflow_discovery_and_parameter_schema_are_confined(tmp_path):
    service, workflow_dir, *_ = _service(tmp_path)
    outside_workflow = tmp_path / "outside"
    outside_workflow.mkdir()
    (service.pipeline_dir / "external").symlink_to(outside_workflow)
    (service.pipeline_dir / ".hidden").mkdir()

    assert [item["workflow_id"] for item in service.list_workflows()] == ["rnaseq"]
    assert service.inspect_workflow("rnaseq")["metadata"]["name"] == "rnaseq"
    assert '"input"' in service.read_workflow_config_file(
        "rnaseq", "nextflow_schema.json"
    )
    parameters = service.get_workflow_parameters("rnaseq")
    assert {item["name"] for item in parameters} == {
        "input",
        "outdir",
        "threads",
        "mode",
        "extra",
    }
    with pytest.raises(FileNotFoundError):
        service.inspect_workflow("external")
    with pytest.raises(ValueError):
        service.inspect_workflow("../outside")


def test_workflow_discovery_supports_nextflow_repo_clone_layout(tmp_path):
    pipeline_dir = tmp_path / ".nextflow" / "assets" / ".repos" / "nf-core"
    workflow_root = pipeline_dir / "demo"
    clone = workflow_root / "clones" / "revision-hash"
    clone.mkdir(parents=True)
    (clone / "main.nf").write_text("workflow { }\n", encoding="utf-8")
    (clone / "nextflow_schema.json").write_text(
        json.dumps(
            {
                "name": "demo",
                "description": "Cached demo pipeline",
                "type": "object",
                "properties": {},
            }
        ),
        encoding="utf-8",
    )
    (pipeline_dir / "incomplete").mkdir()

    service = MCPService(
        pipeline_dir=pipeline_dir,
        run_dir=tmp_path / "runs",
        pipeline_runs_dir=tmp_path / "data" / "pipeline_runs",
        config_dir=tmp_path / "config" / "mcp_workflow_configs",
        settings_file=tmp_path / "app.config",
    )

    workflows = service.list_workflows()

    assert [workflow["workflow_id"] for workflow in workflows] == ["demo"]
    assert service.inspect_workflow("demo")["metadata"]["description"] == (
        "Cached demo pipeline"
    )
    assert service._workflow_reference(workflow_root) == "nf-core/demo"


def test_validation_rejects_bad_schema_values_secrets_and_external_paths(tmp_path):
    service, workflow_dir, *_ = _service(tmp_path)
    sample_sheet = workflow_dir / "samples.csv"
    sample_sheet.write_text("sample,fastq_1\n", encoding="utf-8")

    valid = service.validate_workflow_config(
        "rnaseq", {"input": str(sample_sheet), "threads": 4}
    )
    invalid = service.validate_workflow_config(
        "rnaseq", {"input": str(sample_sheet), "threads": 0}
    )
    external = service.validate_workflow_config(
        "rnaseq", {"input": str(tmp_path.parent / "outside.csv")}
    )

    assert valid["valid"] is True
    assert invalid["valid"] is False
    assert invalid["errors"][0]["parameter"] == "threads"
    assert external["valid"] is False
    with pytest.raises(ValueError, match="Sensitive parameter"):
        service.validate_workflow_config(
            "rnaseq", {"input": str(sample_sheet), "api_token": "do-not-return"}
        )
    schema_path = workflow_dir / "nextflow_schema.json"
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    schema["properties"]["input"] = {"$ref": "https://example.test/schema.json"}
    schema_path.write_text(json.dumps(schema), encoding="utf-8")
    with pytest.raises(ValueError, match="External workflow schema references"):
        service.validate_workflow_config("rnaseq", {"input": str(sample_sheet)})


def test_saved_config_requires_opt_in_and_is_validated(tmp_path):
    readonly, workflow_dir, *_ = _service(tmp_path / "readonly")
    with pytest.raises(PermissionError, match="disabled"):
        readonly.create_workflow_config("rnaseq", "test", {"input": "sample.csv"})

    service, workflow_dir, _, _, config_dir = _service(
        tmp_path / "writable", allow_config_write=True
    )
    config = service.create_workflow_config(
        "rnaseq", "Test config", {"input": str(workflow_dir / "samples.csv")}
    )
    updated = service.update_workflow_config(
        config["config_id"], {"threads": 8}, revision="2.0"
    )

    assert updated["parameters"]["threads"] == 8
    assert service.get_workflow_config(config["config_id"]) == updated
    assert service.list_workflow_configs() == [
        {
            "config_id": config["config_id"],
            "workflow_id": "rnaseq",
            "name": "Test config",
            "revision": "2.0",
        }
    ]
    assert config_dir.joinpath(f"{config['config_id']}.json").stat().st_mode & 0o777 == 0o600


def test_relative_input_paths_are_normalized_to_the_workspace(tmp_path):
    service, *_ = _service(tmp_path, allow_config_write=True)

    config = service.create_workflow_config(
        "rnaseq", "Relative path", {"input": "samples/sample-sheet.csv"}
    )

    expected = service.sample_prep_dir / "samples/sample-sheet.csv"
    assert config["parameters"]["input"] == str(expected.resolve())


def test_mcp_rejects_private_run_paths_and_hides_saved_configs(tmp_path):
    service, _, run_dir, _, config_dir = _service(
        tmp_path, allow_config_write=True
    )
    private_run = run_dir / "private-run"
    private_run.mkdir(parents=True)
    private_file = private_run / "private-samples.csv"
    private_file.write_text("private\n", encoding="utf-8")
    marker_dir = run_dir / ".private_runs"
    marker_dir.mkdir()
    (marker_dir / "private-run.json").write_text(
        json.dumps({"run_name": "private-run"}), encoding="utf-8"
    )

    validation = service.validate_workflow_config(
        "rnaseq", {"input": str(private_file)}
    )
    assert validation["valid"] is False
    assert validation["errors"][0]["message"] == (
        "Private run files cannot be accessed through MCP."
    )

    config_dir.mkdir(parents=True)
    private_config = {
        "config_id": "a" * 32,
        "workflow_id": "rnaseq",
        "name": "Private input",
        "revision": "master",
        "parameters": {"input": str(private_file)},
    }
    service._write_config(private_config)
    with pytest.raises(PermissionError, match="private files"):
        service.get_workflow_config(private_config["config_id"])
    assert service.list_workflow_configs() == []

    service.sample_prep_dir.mkdir(parents=True)
    public_alias = service.sample_prep_dir / "private-input.csv"
    public_alias.symlink_to(private_file)
    alias_validation = service.validate_workflow_config(
        "rnaseq", {"input": str(public_alias)}
    )
    assert alias_validation["valid"] is False
    assert alias_validation["errors"][0]["message"] == (
        "Private run files cannot be accessed through MCP."
    )


def test_execution_logs_are_bounded_redacted_and_private_runs_are_hidden(tmp_path):
    service, _, run_dir, logs_dir, _ = _service(tmp_path)
    logs_dir.mkdir(parents=True)
    run_name = "rnaseq_2026-01-01_run.txt"
    (logs_dir / run_name).write_text(
        "password=topsecret\nAuthorization: Bearer abc123\n"
        "https://alice:secret@example.test\n" + "x" * 100,
        encoding="utf-8",
    )
    run_dir.mkdir()
    (run_dir / Path(run_name).stem).mkdir()
    (run_dir / Path(run_name).stem / "omixforge-run.exit").write_text("1\n")

    logs = service.get_execution_logs(run_name, max_chars=120)
    assert "topsecret" not in logs
    assert "abc123" not in logs
    assert "alice:secret" not in logs
    assert len(logs) <= 120
    assert service.get_execution_status(run_name)["status"] == "FAILED"

    marker = run_dir / ".private_runs"
    marker.mkdir()
    (marker / f"{Path(run_name).stem}.json").write_text("{}")
    assert service.list_executions() == []
    with pytest.raises(PermissionError, match="private"):
        service.get_execution_logs(run_name)


def test_execution_metadata_symlinks_cannot_read_outside_run_directory(tmp_path):
    service, _, run_dir, logs_dir, _ = _service(tmp_path)
    external = tmp_path / "external"
    external.mkdir()
    (external / "omixforge-run.json").write_text(
        json.dumps({"workflow_id": "sensitive-workflow", "pid": 1234}),
        encoding="utf-8",
    )
    run_dir.mkdir()
    (run_dir / "linked-run").symlink_to(external, target_is_directory=True)
    logs_dir.mkdir(parents=True)
    (logs_dir / "linked-run.txt").write_text(
        "Running pipeline: linked-run\n", encoding="utf-8"
    )

    status = service.get_execution_status("linked-run.txt")

    assert status["workflow_id"] is None
    assert status["status"] == "RUNNING"


def test_execution_log_symlink_cannot_expose_private_run_logs(tmp_path):
    service, _, run_dir, logs_dir, _ = _service(tmp_path)
    logs_dir.mkdir(parents=True)
    private_log = logs_dir / "private-run.txt"
    private_log.write_text("private workflow output\n", encoding="utf-8")
    (run_dir / ".private_runs").mkdir(parents=True)
    (run_dir / ".private_runs" / "private-run.json").write_text(
        json.dumps({"run_name": "private-run"}), encoding="utf-8"
    )
    (logs_dir / "public-alias.txt").symlink_to(private_log)

    with pytest.raises(PermissionError, match="symlinks"):
        service.get_execution_logs("public-alias.txt")


@pytest.mark.parametrize("frozen", [False, True])
def test_launch_uses_argv_and_persists_execution_metadata(
    tmp_path, monkeypatch, frozen
):
    service, workflow_dir, run_dir, logs_dir, _ = _service(
        tmp_path, allow_config_write=True, allow_execution=True
    )
    monkeypatch.setattr(sys, "frozen", frozen, raising=False)
    config = service.create_workflow_config(
        "rnaseq", "Run test", {"input": str(workflow_dir / "samples.csv")}
    )
    launched = {}

    class FakeStdin(BytesIO):
        def close(self):
            launched["start_signal"] = self.getvalue()
            super().close()

    class FakeProcess:
        pid = 1234

        def __init__(self):
            self.stdin = FakeStdin()

        def terminate(self):
            launched["terminated"] = True

        def wait(self, timeout):
            return 0

    def fake_popen(command, **kwargs):
        launched["command"] = command
        launched["kwargs"] = kwargs
        process = FakeProcess()
        launched["process"] = process
        return process

    monkeypatch.setattr("src.core.mcp.service.subprocess.Popen", fake_popen)
    result = service.launch_workflow(config["config_id"])

    metadata_path = run_dir / Path(result["execution_id"]).stem / "omixforge-run.json"
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    assert result["status"] == "RUNNING"
    assert metadata["pid"] == 1234
    assert metadata["pipeline"] == "nf-core/rnaseq"
    assert metadata["workflow_id"] == "rnaseq"
    assert metadata["encrypted"] is False
    assert metadata["access_mode"] == "public"
    params_path = run_dir / Path(result["execution_id"]).stem / "params.json"
    published_params = json.loads(params_path.read_text(encoding="utf-8"))
    assert Path(published_params["outdir"]).parent == run_dir
    assert Path(published_params["outdir"]).name == Path(result["execution_id"]).stem
    runner_entrypoint = (
        ["--mcp-runner"]
        if frozen
        else ["-m", "src.core.mcp.runner"]
    )
    assert launched["command"][: 1 + len(runner_entrypoint)] == [
        sys.executable,
        *runner_entrypoint,
    ]
    command_offset = 1 + len(runner_entrypoint)
    assert launched["command"][command_offset + 4 : command_offset + 11] == [
        "run",
        "nf-core/rnaseq",
        "-revision",
        "master",
        "-profile",
        "docker",
        "-params-file",
    ]
    assert launched["kwargs"]["env"]["NXF_OFFLINE"] == "1"
    assert launched["start_signal"] == b"start\n"
    assert (logs_dir / result["execution_id"]).is_file()


def test_launch_rejects_configuration_changes_after_approval(tmp_path, monkeypatch):
    service, workflow_dir, *_ = _service(
        tmp_path, allow_config_write=True, allow_execution=True
    )
    config = service.create_workflow_config(
        "rnaseq", "Run test", {"input": str(workflow_dir / "samples.csv")}
    )
    approved_snapshot = service.get_workflow_config(config["config_id"])
    service.update_workflow_config(config["config_id"], {"threads": 8})
    monkeypatch.setattr(
        "src.core.mcp.service.subprocess.Popen",
        lambda *_args, **_kwargs: pytest.fail("Changed config must not launch"),
    )

    with pytest.raises(RuntimeError, match="changed after approval"):
        service.launch_workflow(
            config["config_id"], expected_config=approved_snapshot
        )


def test_detached_runner_records_exit_code_and_preserves_argv(tmp_path, monkeypatch):
    log_path = tmp_path / "run.log"
    exit_path = tmp_path / "run.exit"
    log_path.write_text("Running pipeline: test\n", encoding="utf-8")
    calls = {}

    class StartSignal:
        buffer = BytesIO(b"start\n")

    monkeypatch.setattr("src.core.mcp.runner.sys.stdin", StartSignal())

    def fake_run(command, **kwargs):
        calls["command"] = command
        calls["kwargs"] = kwargs
        return CompletedProcess(command, 7)

    monkeypatch.setattr("src.core.mcp.runner.subprocess.run", fake_run)

    exit_code = run_mcp_runner(
        [
            str(log_path),
            str(exit_path),
            "--",
            "nextflow-test",
            "run",
            "nf-core/rnaseq",
        ]
    )

    assert exit_code == 7
    assert calls["command"] == ["nextflow-test", "run", "nf-core/rnaseq"]
    assert "stdin" in calls["kwargs"]
    assert exit_path.read_text(encoding="utf-8") == "7\n"
    assert "<<exit-code:7>>" in log_path.read_text(encoding="utf-8")


def test_mcp_server_tools_and_interactive_approval(tmp_path, monkeypatch):
    service, workflow_dir, run_dir, *_ = _service(
        tmp_path, allow_config_write=True, allow_execution=True
    )
    server = create_mcp_server(service)

    class FakeProcess:
        pid = 1234

        def __init__(self):
            self.stdin = BytesIO()

    monkeypatch.setattr(
        "src.core.mcp.service.subprocess.Popen",
        lambda *_args, **_kwargs: FakeProcess(),
    )

    async def run_client():
        async def approve(_context, _params):
            return ElicitResult(action="accept", content={"approved": True})

        async with create_connected_server_and_client_session(
            server, elicitation_callback=approve
        ) as session:
            tools = await session.list_tools()
            tool_names = {tool.name for tool in tools.tools}
            assert {
                "list_workflows",
                "inspect_workflow",
                "read_workflow_config_file",
                "get_workflow_parameters",
                "validate_workflow_config",
                "create_workflow_config",
                "run_workflow",
                "get_execution_logs",
            } <= tool_names

            response = await session.call_tool(
                "create_workflow_config",
                {
                    "workflow_id": "rnaseq",
                    "name": "Approved",
                    "parameters": {"input": str(workflow_dir / "samples.csv")},
                },
            )
            assert response.isError is False
            assert response.structuredContent["created"] is True
            config_id = response.structuredContent["configuration"]["config_id"]
            run_response = await session.call_tool(
                "run_workflow", {"config_id": config_id}
            )
            assert run_response.isError is False
            assert run_response.structuredContent["started"] is True

    asyncio.run(run_client())
    assert list(run_dir.glob("*/omixforge-run.json"))


def test_mcp_tools_follow_live_application_setting(tmp_path):
    settings_file = tmp_path / "app.config"
    settings_file.write_text(
        json.dumps({"app": {"mcp_enabled": True}}), encoding="utf-8"
    )
    service, *_ = _service(tmp_path, settings_file=settings_file)
    server = create_mcp_server(service)

    async def run_client():
        async with create_connected_server_and_client_session(server) as session:
            enabled_response = await session.call_tool("list_workflows", {})
            assert enabled_response.isError is False

            settings_file.write_text(
                json.dumps({"app": {"mcp_enabled": False}}), encoding="utf-8"
            )
            disabled_response = await session.call_tool("list_workflows", {})
            assert disabled_response.isError is True
            assert "disabled in OmixForge settings" in disabled_response.content[0].text

            settings_file.write_text(
                json.dumps({"app": {"mcp_enabled": True}}), encoding="utf-8"
            )
            reenabled_response = await session.call_tool("list_workflows", {})
            assert reenabled_response.isError is False

    asyncio.run(run_client())


def test_mcp_config_change_is_not_written_when_user_declines(tmp_path):
    service, workflow_dir, run_dir, *_ = _service(
        tmp_path, allow_config_write=True, allow_execution=True
    )
    config = service.create_workflow_config(
        "rnaseq", "Existing", {"input": str(workflow_dir / "samples.csv")}
    )
    server = create_mcp_server(service)

    async def run_client():
        async def decline(_context, _params):
            return ElicitResult(action="decline")

        async with create_connected_server_and_client_session(
            server, elicitation_callback=decline
        ) as session:
            response = await session.call_tool(
                "create_workflow_config",
                {
                    "workflow_id": "rnaseq",
                    "name": "Declined",
                    "parameters": {"input": str(workflow_dir / "samples.csv")},
                },
            )
            assert response.isError is False
            assert response.structuredContent["created"] is False
            run_response = await session.call_tool(
                "run_workflow", {"config_id": config["config_id"]}
            )
            assert run_response.isError is False
            assert run_response.structuredContent["started"] is False

    asyncio.run(run_client())
    assert len(service.list_workflow_configs()) == 1
    assert not run_dir.exists()


def test_plugin_registrar_can_add_tools(tmp_path):
    service, *_ = _service(tmp_path)

    def register_plugin_tool(server, _service):
        @server.tool()
        def plugin_health() -> str:
            return "available"

    server = create_mcp_server(service, plugin_registrars=[register_plugin_tool])

    async def run_client():
        async with create_connected_server_and_client_session(server) as session:
            tools = await session.list_tools()
            assert "plugin_health" in {tool.name for tool in tools.tools}

    asyncio.run(run_client())


def test_stdio_server_accepts_an_mcp_client():
    async def connect():
        from mcp import ClientSession, StdioServerParameters

        command = shutil.which("omixforge")
        assert command is not None
        async with stdio_client(
            StdioServerParameters(
                command=command,
                args=["--mcp"],
            )
        ) as (read_stream, write_stream):
            async with ClientSession(read_stream, write_stream) as session:
                await session.initialize()
                tools = await session.list_tools()
                assert any(tool.name == "list_workflows" for tool in tools.tools)

    asyncio.run(connect())


def test_app_entrypoint_dispatches_mcp_mode_before_starting_ui(monkeypatch):
    app_entrypoint = importlib.import_module("src.__main__")
    mcp_server = importlib.import_module("src.core.mcp.server")
    observed_args = {}
    monkeypatch.setattr(sys, "argv", ["omixforge", "--mcp", "--allow-execution"])
    monkeypatch.setattr(
        mcp_server,
        "main",
        lambda: observed_args.setdefault("args", sys.argv[1:]),
    )

    app_entrypoint.main()

    assert observed_args["args"] == ["--allow-execution"]


def test_app_entrypoint_dispatches_mcp_runner_before_starting_ui(monkeypatch):
    app_entrypoint = importlib.import_module("src.__main__")
    runner = importlib.import_module("src.core.mcp.runner")
    observed_args = {}
    monkeypatch.setattr(
        sys,
        "argv",
        ["omixforge", "--mcp-runner", "run.log", "run.exit", "--", "nextflow"],
    )

    def fake_runner_main(args):
        observed_args["args"] = args
        return 7

    monkeypatch.setattr(runner, "main", fake_runner_main)

    with pytest.raises(SystemExit) as error:
        app_entrypoint.main()

    assert error.value.code == 7
    assert observed_args["args"] == ["run.log", "run.exit", "--", "nextflow"]
