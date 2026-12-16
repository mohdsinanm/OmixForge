from src.core.status_page.run_management import BatchRunWorker


def test_batch_worker_reports_partial_failures_and_continues():
    def operation(item):
        if item == "broken":
            raise RuntimeError("disk error")

    worker = BatchRunWorker(["first", "broken", "last"], operation)
    results = []
    worker.signals.finished.connect(
        lambda succeeded, failed, skipped: results.append(
            (succeeded, failed, skipped)
        )
    )

    worker.run()

    assert results == [
        (["first", "last"], [("broken", "disk error")], 0)
    ]


def test_batch_worker_stops_between_items_when_cancelled():
    worker = None

    def operation(item):
        if item == "first":
            worker.cancel()

    worker = BatchRunWorker(["first", "second", "third"], operation)
    results = []
    worker.signals.finished.connect(
        lambda succeeded, failed, skipped: results.append(
            (succeeded, failed, skipped)
        )
    )

    worker.run()

    assert results == [(["first"], [], 2)]
