import src.core.dashboard.pipeline_editor_tab.pipeline_editor as editor_module


def test_pipeline_editor_cards_use_shared_run_card_height(qtbot, monkeypatch):
    monkeypatch.setattr(editor_module, "json_read", lambda *_args: {})
    monkeypatch.setattr(
        editor_module,
        "list_files_in_directory",
        lambda *_args: ["pipeline-one", "pipeline-two"],
    )

    page = editor_module.PipelineEditorTab()
    qtbot.addWidget(page)
    cards = [
        page.cards_grid.itemAt(index).widget()
        for index in range(page.cards_grid.count())
    ]

    assert len(cards) == 2
    assert all(card.height() == 90 for card in cards)
