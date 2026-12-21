# OmixForge

OmixForge is a comprehensive, offline-capable bioinformatics workflow manager designed to simplify the execution and management of Nextflow pipelines (nf-core). It provides a user-friendly desktop interface for researchers and bioinformaticians to orchestrate complex data analysis pipelines without needing extensive command-line expertise 
[User guide](https://github.com/mohdsinanm/OmixForge/wiki).


## Features

OmixForge comes packed with features to streamline your bioinformatics workflows:

### Pipeline Dashboard
-   **Local Pipeline Management**: View and manage your locally available Nextflow pipelines from nf-core.
-   **One-Click Import**: Easily import pipelines from `nf-core` or other sources (TODO).
-   **Visual Launch Interface**: Configure pipeline parameters using a generated UI form instead of editing JSON/YAML files manually.

### Sample Preparation
-   **Smart Data Table**: An Excel-like interface to create and edit sample sheets.
-   **Auto-Discovery**: Automatically scan directories to find FASTQ/FASTA files and populate sample sheets, detecting paired-end reads intelligently.
-   **CSV Support**: Import and export your sample configurations to CSV format compatible with most pipelines.

### Pipeline Status
-   **Real-time Monitoring**: Track the progress of your running pipelines.
-   **Logs & Outputs**: Access execution logs and output directories directly from the interface.

### Plugin System
-   **Extensible Architecture**: Enhance OmixForge's capabilities with plugins.
-   **Plugin Store**: Browse and install plugins to add new tools or visualizations.
- Refer the repo Please refer this repo for more details [OmixForge-plugins](https://github.com/mohdsinanm/OmixForge-plugins)

### Model Context Protocol (MCP)
OmixForge provides a local stdio MCP server for compatible AI clients. The server
can discover and inspect installed workflows, read their parameter schemas,
validate and manage saved MCP configurations, and inspect public execution
history and logs.

MCP access can be enabled or disabled in **Settings → Application Settings**.
The setting takes effect immediately for connected clients and is checked when
the MCP server starts. Existing settings without an MCP preference remain
enabled for compatibility.

#### VS Code setup

1. Install OmixForge from the Debian package and make sure `omixforge` is
   available on your `PATH`.
2. Open **Settings → Application Settings** in OmixForge and enable **MCP
   access**. Click **Save**.
3. Add the following to `.vscode/mcp.json` in your VS Code workspace:

   ```json
   {
     "servers": {
       "omixforge": {
         "type": "stdio",
         "command": "omixforge",
         "args": ["--mcp"],
         "cwd": "${workspaceFolder}",
         "env": {
           "TMPDIR": "/var/tmp"
         }
       }
     }
   }
   ```

4. In VS Code, start the `omixforge` MCP server from the MCP server controls.
   The server uses local stdio; no separate MCP executable, repository checkout,
   Poetry environment, or network listener is required. `/var/tmp` gives the
   one-file executable disk-backed space for startup extraction, avoiding a
   small or full `/tmp` tmpfs.

The server is read-only by default. To permit configuration changes or
workflow runs, add `--allow-config-write` and/or `--allow-execution` to the
`args` array. For example:

```json
"args": ["--mcp", "--allow-config-write", "--allow-execution"]
```

Both operations still require interactive approval from an MCP client that
supports elicitation. When running OmixForge from source, use
`poetry run omixforge --mcp` instead of the installed `omixforge` command.

Available tools include `list_workflows`, `inspect_workflow`,
`read_workflow_config_file`, `get_workflow_parameters`,
`get_workflow_config`, `list_workflow_configs`,
`validate_workflow_config`, `create_workflow_config`,
`update_workflow_config`, `run_workflow`, `list_executions`,
`get_execution_status`, and `get_execution_logs`.

Workflow configuration files are stored under OmixForge's application config
directory with owner-only permissions. MCP tools restrict workflow access to
the configured pipeline directory, execution logs to the configured runs
directory, omit private/encrypted runs, redact common credential patterns, and
bound log output. MCP-launched workflows are always marked as public-mode runs;
private run files and paths resolving into private runs are rejected, and
configurations referencing them are hidden. MCP never decrypts private data.
Configuration parameter names that appear to contain secrets are rejected.
Plugins can register additional MCP tools through the server's
`plugin_registrars` extension hook; plugins are not exposed automatically.

### Access Modes

-   **Public Mode**: Use without restrictions for general pipeline execution.
-   **Private Mode**: Secure access for sensitive environments (requires configuration).

## Prerequisites

Before running OmixForge, ensure you have the following installed:

*   **Docker**: Required for containerized pipeline execution.
*   **Nextflow**: The workflow engine used to run the pipelines.
*   **Python 3.13+**: Required if running from source.

## Installation

### For Users (Debian/Ubuntu)

### Option-a
```
sudo add-apt-repository ppa:mohdsinanm/ppa
sudo apt update 
sudo apt install omixforge
```

### Option-b

1.  Download the latest `.deb` package from the [Releases](https://github.com/mohdsinanm/OmixForge/releases/) page (or build it yourself).
2.  Install the package:
    ```bash
    sudo dpkg -i omixforge_x.y.z_amd64.deb
    ```
3.  Launch OmixForge from your application menu.

### For Developers (Source)

1.  Clone the repository:
    ```bash
    git clone https://github.com/mohdsinanm/OmixForge.git
    cd OmixForge
    ```

2.  Install dependencies using Poetry:
    ```bash
    poetry install
    $(poetry env activate)
    ```

3.  Run the application:
    ```bash
    make dev
    ```

## Building from Source

To build a standalone executable or a Debian package, use the included `Makefile`.

### Build binary
```bash
make build-bin
```
This will create a single-file executable in `dist/omixforge`.

### Build Debian Package
```bash
make package
```
This will generate a `.deb` installer in the current directory.

## Contributing

Contributions are welcome! Please feel free to submit a Pull Request.
