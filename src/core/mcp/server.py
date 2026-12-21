"""Local stdio MCP server for OmixForge."""

import argparse
import json
from collections.abc import Callable, Iterable
from typing import Any

from pydantic import BaseModel
from mcp.server.fastmcp import Context, FastMCP
from mcp.types import ToolAnnotations

from src.core.mcp.service import MCPService


class UserApproval(BaseModel):
    approved: bool


def _approved(result: Any) -> bool:
    return result.action == "accept" and getattr(result.data, "approved", False) is True


def create_mcp_server(
    service: MCPService,
    *,
    plugin_registrars: Iterable[Callable[[FastMCP, MCPService], None]] = (),
) -> FastMCP:
    """Create the MCP server and allow extensions to register additional tools."""
    server = FastMCP(
        name="OmixForge",
        instructions=(
            "Inspect locally installed OmixForge workflows and public executions. "
            "MCP-started workflows always run in public mode and cannot access private run files. "
            "Configuration writes and workflow runs require server opt-in and "
            "interactive user approval. Private runs are not available."
        ),
    )

    @server.tool(
        description="List installed workflows available in the configured OmixForge pipeline directory.",
        annotations=ToolAnnotations(readOnlyHint=True),
    )
    def list_workflows() -> list[dict[str, str]]:
        service.ensure_enabled()
        return service.list_workflows()

    @server.tool(
        description="Inspect metadata and configuration files for an installed workflow.",
        annotations=ToolAnnotations(readOnlyHint=True),
    )
    def inspect_workflow(workflow_id: str) -> dict[str, Any]:
        service.ensure_enabled()
        return service.inspect_workflow(workflow_id)

    @server.tool(
        description="Read an allowlisted workflow config or schema file from the installed workflow directory.",
        annotations=ToolAnnotations(readOnlyHint=True),
    )
    def read_workflow_config_file(workflow_id: str, filename: str) -> str:
        service.ensure_enabled()
        return service.read_workflow_config_file(workflow_id, filename)

    @server.tool(
        description="Read parameter names, types, descriptions, defaults, and required fields from a workflow schema.",
        annotations=ToolAnnotations(readOnlyHint=True),
    )
    def get_workflow_parameters(workflow_id: str) -> list[dict[str, Any]]:
        service.ensure_enabled()
        return service.get_workflow_parameters(workflow_id)

    @server.tool(
        description="Validate proposed parameters against the installed workflow's JSON schema.",
        annotations=ToolAnnotations(readOnlyHint=True),
    )
    def validate_workflow_config(
        workflow_id: str, parameters: dict[str, Any]
    ) -> dict[str, Any]:
        service.ensure_enabled()
        return service.validate_workflow_config(workflow_id, parameters)

    @server.tool(
        description="List MCP-managed saved workflow configurations without exposing their parameter values.",
        annotations=ToolAnnotations(readOnlyHint=True),
    )
    def list_workflow_configs() -> list[dict[str, str]]:
        service.ensure_enabled()
        return service.list_workflow_configs()

    @server.tool(
        description="Read an MCP-managed saved workflow configuration.",
        annotations=ToolAnnotations(readOnlyHint=True),
    )
    def get_workflow_config(config_id: str) -> dict[str, Any]:
        service.ensure_enabled()
        return service.get_workflow_config(config_id)

    @server.tool(
        description="Create a validated workflow configuration after interactive user approval. Requires --allow-config-write.",
        annotations=ToolAnnotations(
            readOnlyHint=False, destructiveHint=False, idempotentHint=False
        ),
    )
    async def create_workflow_config(
        workflow_id: str,
        name: str,
        parameters: dict[str, Any],
        ctx: Context,
        revision: str = "master",
    ) -> dict[str, Any]:
        service.ensure_enabled()
        service.ensure_config_write_enabled()
        validation = service.validate_workflow_config(workflow_id, parameters)
        if not validation["valid"]:
            raise ValueError(f"Invalid workflow configuration: {validation['errors']}")
        result = await ctx.elicit(
            message=(
                f"Create OmixForge configuration {json.dumps(name)} for "
                f"'{workflow_id}' at revision '{revision}' with parameters "
                f"{json.dumps(parameters, sort_keys=True)}?"
            ),
            schema=UserApproval,
        )
        if not _approved(result):
            return {"created": False, "reason": "The user did not approve this change."}
        config = service.create_workflow_config(
            workflow_id, name, parameters, revision
        )
        return {"created": True, "configuration": config}

    @server.tool(
        description="Update a saved workflow configuration after interactive user approval. Requires --allow-config-write.",
        annotations=ToolAnnotations(
            readOnlyHint=False, destructiveHint=True, idempotentHint=False
        ),
    )
    async def update_workflow_config(
        config_id: str,
        parameters: dict[str, Any],
        ctx: Context,
        revision: str | None = None,
    ) -> dict[str, Any]:
        service.ensure_enabled()
        service.ensure_config_write_enabled()
        config = service.get_workflow_config(config_id)
        updated_parameters = dict(config["parameters"])
        updated_parameters.update(parameters)
        validation = service.validate_workflow_config(
            config["workflow_id"], updated_parameters
        )
        if not validation["valid"]:
            raise ValueError(f"Invalid workflow configuration: {validation['errors']}")
        result = await ctx.elicit(
            message=(
                f"Update the OmixForge configuration '{config['name']}' "
                f"for '{config['workflow_id']}' with parameters "
                f"{json.dumps(parameters, sort_keys=True)}?"
            ),
            schema=UserApproval,
        )
        if not _approved(result):
            return {"updated": False, "reason": "The user did not approve this change."}
        updated = service.update_workflow_config(
            config_id,
            parameters,
            revision,
            expected_config=config,
        )
        return {"updated": True, "configuration": updated}

    @server.tool(
        description="Launch a workflow using a saved configuration. Requires --allow-execution and interactive user approval.",
        annotations=ToolAnnotations(
            readOnlyHint=False, destructiveHint=True, idempotentHint=False, openWorldHint=True
        ),
    )
    async def run_workflow(config_id: str, ctx: Context) -> dict[str, Any]:
        service.ensure_enabled()
        service.ensure_execution_enabled()
        config = service.get_workflow_config(config_id)
        validation = service.validate_workflow_config(
            config["workflow_id"], config["parameters"]
        )
        if not validation["valid"]:
            raise ValueError(f"Invalid workflow configuration: {validation['errors']}")
        resource_settings = {
            key: value
            for key, value in config["parameters"].items()
            if key.casefold()
            in {
                "cpus",
                "max_cpus",
                "memory",
                "max_memory",
                "max_time",
                "outdir",
            }
        }
        resource_summary = (
            json.dumps(resource_settings, sort_keys=True)
            if resource_settings
            else "no explicit resource limits"
        )
        result = await ctx.elicit(
            message=(
                f"Run '{config['workflow_id']}' with configuration '{config['name']}' "
                f"using the Docker profile ({resource_summary})? "
                "This starts a resource-intensive workflow in public mode. "
                "Private run files cannot be accessed."
            ),
            schema=UserApproval,
        )
        if not _approved(result):
            return {"started": False, "reason": "The user did not approve this run."}
        return {
            "started": True,
            **service.launch_workflow(config_id, expected_config=config),
        }

    @server.tool(
        description="List recent public workflow executions and their status.",
        annotations=ToolAnnotations(readOnlyHint=True),
    )
    def list_executions(limit: int = 20) -> list[dict[str, Any]]:
        service.ensure_enabled()
        return service.list_executions(limit)

    @server.tool(
        description="Get the status of a public workflow execution.",
        annotations=ToolAnnotations(readOnlyHint=True),
    )
    def get_execution_status(execution_id: str) -> dict[str, Any]:
        service.ensure_enabled()
        return service.get_execution_status(execution_id)

    @server.tool(
        description="Read a bounded, credential-redacted tail of a public execution log.",
        annotations=ToolAnnotations(readOnlyHint=True),
    )
    def get_execution_logs(execution_id: str, max_chars: int = 8000) -> str:
        service.ensure_enabled()
        return service.get_execution_logs(execution_id, max_chars)

    for register_plugin in plugin_registrars:
        register_plugin(server, service)

    return server


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run OmixForge's local stdio Model Context Protocol server."
    )
    parser.add_argument(
        "--allow-config-write",
        action="store_true",
        help="Allow MCP clients to create or update saved workflow configs.",
    )
    parser.add_argument(
        "--allow-execution",
        action="store_true",
        help="Allow MCP clients to request workflow execution after user approval.",
    )
    args = parser.parse_args()
    service = MCPService(
        allow_config_write=args.allow_config_write,
        allow_execution=args.allow_execution,
    )
    service.ensure_enabled()
    create_mcp_server(service).run(transport="stdio")


if __name__ == "__main__":
    main()
