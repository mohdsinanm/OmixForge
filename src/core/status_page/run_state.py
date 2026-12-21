import os
import re
import json
from pathlib import Path


_EXIT_CODE_PATTERN = re.compile(r"<<exit-code:([^>]+)>>", re.IGNORECASE)


def process_start_token(pid):
    """Return Linux /proc start time so callers can guard against PID reuse."""
    try:
        stat = Path(f"/proc/{int(pid)}/stat").read_text()
        fields_after_name = stat[stat.rfind(")") + 1:].split()
        return fields_after_name[19]
    except (OSError, IndexError, ValueError, TypeError):
        return None


def pid_is_running(pid, start_token=None) -> bool:
    """Check that a process exists and, when available, still has the same PID identity."""
    if not pid:
        return False
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        pass
    except (OSError, ValueError, TypeError):
        return False

    try:
        stat = Path(f"/proc/{int(pid)}/stat").read_text()
        fields_after_name = stat[stat.rfind(")") + 1:].split()
        if fields_after_name[0] == "Z":
            return False
        current_token = fields_after_name[19]
    except OSError:
        return True
    except (IndexError, ValueError, TypeError):
        return False
    return current_token == start_token if start_token is not None else True


def classify_run_log(log_content: str) -> str:
    """Classify a run by its final recorded exit code, with legacy log fallback."""
    normalized = (log_content or "").casefold()
    exit_codes = _EXIT_CODE_PATTERN.findall(log_content or "")

    if exit_codes:
        final_code = exit_codes[-1].strip().casefold()
        if final_code == "interrupted":
            return "Interrupted"
        try:
            exit_code = int(final_code)
        except ValueError:
            return "Failed"
        if exit_code == 0:
            return "Completed"
        if exit_code == 143:
            return "Cancelled"
        return "Failed"

    if "pipeline run cancelled by user" in normalized:
        return "Cancelled"
    if "running pipeline:" in normalized:
        return "Running"
    return "Unknown"


def is_run_active(
    run_name: str,
    run_dir,
    pipeline_runs_dir,
    active_run_names,
    pid_is_running,
) -> bool:
    """Return whether a run is active based on its registry, metadata, or log."""
    base_name = Path(str(run_name)).name
    for suffix in (".txt", ".tar.gz.enc"):
        if base_name.endswith(suffix):
            base_name = base_name[:-len(suffix)]
            break

    if base_name in active_run_names:
        return True

    metadata_path = Path(run_dir) / base_name / "omixforge-run.json"
    try:
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        if isinstance(metadata, dict):
            pid = int(metadata.get("pid"))
            if pid_is_running(pid, metadata.get("process_start_token")):
                return True
    except (OSError, ValueError, TypeError):
        pass

    log_path = Path(pipeline_runs_dir) / f"{base_name}.txt"
    try:
        log_content = log_path.read_text(encoding="utf-8", errors="ignore")
        return classify_run_log(log_content) == "Running"
    except OSError:
        return False


def is_private_run(run_name: str, run_dir) -> bool:
    """Recognize private runs from a durable marker or their run metadata/archive."""
    base_name = Path(str(run_name)).name
    for suffix in (".txt", ".tar.gz.enc"):
        if base_name.endswith(suffix):
            base_name = base_name[:-len(suffix)]
            break

    root = Path(run_dir)
    marker = root / ".private_runs" / f"{base_name}.json"
    if marker.exists():
        return True
    if (root / f"{base_name}.tar.gz.enc").exists():
        return True
    metadata_path = root / base_name / "omixforge-run.json"
    try:
        return bool(json.loads(metadata_path.read_text(encoding="utf-8")).get("encrypted"))
    except (OSError, ValueError, TypeError):
        return False
