from types import SimpleNamespace

import src.core.dashboard.pipeline_dash_tab.local_pipeline as local_pipeline_module
from src.core.dashboard.pipeline_dash_tab.local_pipeline import PipelineLocal
from src.core.dashboard.pipeline_dash_tab.pipeline_card import PipelineCard


def test_installed_pipeline_cards_use_standard_height(qtbot, monkeypatch):
    monkeypatch.setattr(
        local_pipeline_module,
        "run_shell_command",
        lambda _: SimpleNamespace(stdout=""),
    )
    monkeypatch.setattr(local_pipeline_module, "json_read", lambda _: {})

    page = PipelineLocal()
    qtbot.addWidget(page)
    page.pipelines = ["nf-core/one", "nf-core/two"]
    page.render_cards()

    cards = page.findChildren(PipelineCard)
    assert len(cards) == 2
    assert all(card.height() == 90 for card in cards)
