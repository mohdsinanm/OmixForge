import src.core.status_page.results.run_results as results_module
import src.core.status_page.status.run_status as status_module
from PyQt6.QtCore import Qt


def test_result_page_uses_published_outdir(qtbot, monkeypatch, tmp_path):
    monkeypatch.setattr(results_module, "json_read", lambda *_args: {})
    monkeypatch.setattr(
        results_module,
        "list_files_in_directory",
        lambda *_args: ["demo-run"],
    )
    monkeypatch.setattr(results_module, "is_private_run", lambda *_args: False)

    launch_dir = tmp_path / "runs" / "demo-run"
    launch_dir.mkdir(parents=True)
    outdir = tmp_path / "results" / "demo"
    outdir.mkdir(parents=True)

    page = results_module.PipelineResultsPage()
    qtbot.addWidget(page)
    page.RUN_DIR = str(tmp_path / "runs")

    monkeypatch.setattr(
        results_module,
        "json_read",
        lambda *_args: {"outdir": str(outdir)},
    )

    assert page._get_result_directory("demo-run") == outdir


def test_result_page_selects_runs_and_enables_archive_decryption(
    qtbot, monkeypatch
):
    monkeypatch.setattr(results_module, "json_read", lambda *_args: {})
    monkeypatch.setattr(
        results_module,
        "list_files_in_directory",
        lambda *_args: ["plain-run", "locked-run.tar.gz.enc"],
    )
    monkeypatch.setattr(results_module, "is_private_run", lambda *_args: False)

    page = results_module.PipelineResultsPage()
    qtbot.addWidget(page)
    assert page.cards_grid.alignment() & Qt.AlignmentFlag.AlignTop

    cards = [
        page.cards_grid.itemAt(index).widget()
        for index in range(page.cards_grid.count())
    ]
    assert all(card.height() == 90 for card in cards)
    assert all(card.selection_checkbox.isHidden() for card in cards)
    assert page.selection_toolbar.select_all_button.isHidden()

    page.selection_toolbar.selection_mode_toggle.setChecked(True)

    cards = [
        page.cards_grid.itemAt(index).widget()
        for index in range(page.cards_grid.count())
    ]
    assert all(not card.selection_checkbox.isHidden() for card in cards)
    page.selection_toolbar.select_all_button.click()

    assert page.selected_runs == {"plain-run", "locked-run.tar.gz.enc"}
    assert page.selection_toolbar.selection_label.text() == "2 selected"
    assert page.selection_toolbar.decrypt_button.isEnabled()

    page.selection_toolbar.clear_button.click()

    assert not page.selected_runs
    assert not page.selection_toolbar.decrypt_button.isEnabled()

    cards = [
        page.cards_grid.itemAt(index).widget()
        for index in range(page.cards_grid.count())
    ]
    cards[0].selection_checkbox.setChecked(True)
    cards[1].selection_checkbox.setChecked(True)

    assert page.selected_runs == {"plain-run", "locked-run.tar.gz.enc"}
    page.selection_toolbar.selection_mode_toggle.setChecked(False)
    assert not page.selected_runs
    assert all(card.selection_checkbox.isHidden() for card in (
        page.cards_grid.itemAt(index).widget()
        for index in range(page.cards_grid.count())
    ))


def test_status_page_selects_multiple_runs(qtbot, monkeypatch):
    monkeypatch.setattr(status_module, "json_read", lambda *_args: {})
    monkeypatch.setattr(
        status_module,
        "list_files_in_directory",
        lambda *_args: ["first.txt", "second.txt"],
    )
    monkeypatch.setattr(status_module, "is_private_run", lambda *_args: False)
    monkeypatch.setattr(status_module, "read_from_file", lambda *_args: "")

    page = status_module.PipelineRunStatus()
    qtbot.addWidget(page)

    cards = [
        page.cards_grid.itemAt(index).widget()
        for index in range(page.cards_grid.count())
    ]
    assert all(card.height() == 90 for card in cards)
    assert all(card.selection_checkbox.isHidden() for card in cards)
    assert cards[0]._name_label.text() == "first"
    assert cards[0].name == "first.txt"

    page.selection_toolbar.selection_mode_toggle.setChecked(True)
    page.selection_toolbar.select_all_button.click()

    assert page.selected_runs == {"first.txt", "second.txt"}
    assert page.selection_toolbar.selection_label.text() == "2 selected"

    page.selection_toolbar.clear_button.click()

    assert not page.selected_runs
    assert page.selection_toolbar.selection_label.text() == "0 selected"

    cards = [
        page.cards_grid.itemAt(index).widget()
        for index in range(page.cards_grid.count())
    ]
    cards[0].selection_checkbox.setChecked(True)
    cards[1].selection_checkbox.setChecked(True)

    assert page.selected_runs == {"first.txt", "second.txt"}
