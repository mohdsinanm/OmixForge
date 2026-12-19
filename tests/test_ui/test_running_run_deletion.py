from pathlib import Path

import pytest
from PyQt6.QtWidgets import QPushButton

import src.core.status_page.results.run_results as results_module
import src.core.status_page.status.run_status as status_module


def _configure_run_paths(monkeypatch, module, run_dir, logs_dir, run_names):
    monkeypatch.setattr(
        module,
        "json_read",
        lambda *_args: {
            "folders": {
                "RUN_DIR": str(run_dir),
                "PIPELINES_RUNS": str(logs_dir),
            }
        },
    )
    monkeypatch.setattr(
        module, "list_files_in_directory", lambda *_args: run_names
    )
    monkeypatch.setattr(module, "is_private_run", lambda *_args: False)


def test_status_batch_delete_rejects_running_run_and_allows_cancelled_run(
    qtbot, monkeypatch, tmp_path
):
    run_dir = tmp_path / "runs"
    logs_dir = tmp_path / "logs"
    logs_dir.mkdir()
    run_log = logs_dir / "active-run.txt"
    run_log.write_text("Running pipeline: nf-core/test\n")
    _configure_run_paths(monkeypatch, status_module, run_dir, logs_dir, ["active-run.txt"])
    monkeypatch.setattr(status_module.PipelineLocal, "active_runs", set())
    monkeypatch.setattr(
        status_module,
        "read_from_file",
        lambda path: Path(path).read_text(encoding="utf-8"),
    )
    deleted = []
    monkeypatch.setattr(status_module, "delete_file", lambda path: deleted.append(path))
    monkeypatch.setattr(
        status_module, "delete_directory", lambda path: deleted.append(path)
    )

    page = status_module.PipelineRunStatus()
    qtbot.addWidget(page)

    with pytest.raises(RuntimeError, match="still active"):
        page._delete_run_files("active-run.txt")
    assert not deleted

    run_log.write_text("Pipeline run cancelled by user <<exit-code:143>>\n")
    page._delete_run_files("active-run.txt")
    assert len(deleted) == 3


def test_results_batch_delete_rejects_running_run_and_allows_cancelled_run(
    qtbot, monkeypatch, tmp_path
):
    run_dir = tmp_path / "runs"
    logs_dir = tmp_path / "logs"
    logs_dir.mkdir()
    run_log = logs_dir / "active-run.txt"
    run_log.write_text("Running pipeline: nf-core/test\n")
    _configure_run_paths(monkeypatch, results_module, run_dir, logs_dir, ["active-run"])
    monkeypatch.setattr(results_module.PipelineLocal, "active_runs", set())
    deleted = []
    monkeypatch.setattr(
        results_module, "delete_directory", lambda path: deleted.append(path)
    )

    page = results_module.PipelineResultsPage()
    qtbot.addWidget(page)

    with pytest.raises(RuntimeError, match="still active"):
        page._delete_run_item("active-run")
    assert not deleted

    run_log.write_text("Pipeline run cancelled by user <<exit-code:143>>\n")
    page._delete_run_item("active-run")
    assert deleted == [str(run_dir / "active-run")]


def test_legacy_delete_button_is_aligned_at_bottom_of_status_details(
    qtbot, monkeypatch, tmp_path
):
    run_dir = tmp_path / "runs"
    logs_dir = tmp_path / "logs"
    logs_dir.mkdir()
    run_log = logs_dir / "completed-run.txt"
    run_log.write_text("Pipeline run completed <<exit-code:0>>\n")
    _configure_run_paths(
        monkeypatch, status_module, run_dir, logs_dir, ["completed-run.txt"]
    )
    monkeypatch.setattr(status_module.PipelineLocal, "active_runs", set())
    monkeypatch.setattr(
        status_module,
        "read_from_file",
        lambda path: Path(path).read_text(encoding="utf-8"),
    )

    page = status_module.PipelineRunStatus()
    qtbot.addWidget(page)
    page.on_card_clicked("completed-run.txt")

    delete_button = page.findChild(QPushButton, "legacyRunDeleteButton")
    header_layout = page.details_layout.itemAt(0).layout()
    bottom_actions = page.details_layout.itemAt(2).layout()

    assert delete_button is not None
    assert header_layout.indexOf(delete_button) == -1
    assert bottom_actions.indexOf(delete_button) >= 0
