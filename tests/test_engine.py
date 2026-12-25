"""Unit tests for baseline tracking and the 10-minute hybrid save+timer throttle."""

from pathlib import Path

from tracker.config import ConfigStore
from tracker.engine import TrackerEngine


class FakeClient:
    def __init__(self) -> None:
        self.calls: list[dict] = []

    def create_tally(self, **kwargs):
        self.calls.append(kwargs)
        return {"ok": True}


def _make_engine(tmp_path: Path, now_box: list[float], fake_client: FakeClient) -> TrackerEngine:
    store = ConfigStore(directory=tmp_path / "appdata")
    engine = TrackerEngine(
        store=store,
        client_factory=lambda _cfg: fake_client,
        clock=lambda: now_box[0],
    )
    engine.config.api_token = "test-token"
    engine.config.default_work_id = 42
    engine.config.interval_minutes = 10
    engine.config.enabled_measures = ["word"]
    engine.save_config()
    return engine


def test_baseline_prevents_logging_existing_content(tmp_path: Path):
    now = [1000.0]
    client = FakeClient()
    engine = _make_engine(tmp_path, now, client)

    doc = tmp_path / "chapter1.tex"
    doc.write_text("One two three four five.", encoding="utf-8")

    # Enabling tracking sets baseline without logging
    engine.set_file_tracked(str(doc), True, baseline_now=True)
    assert engine.get_baseline(str(doc))["word"] == 5
    assert client.calls == []

    # First save with +3 words logs immediately (no prior log yet)
    doc.write_text("One two three four five six seven eight.", encoding="utf-8")
    assert engine.handle_file_saved(str(doc)) is True
    assert len(client.calls) == 1
    assert client.calls[0]["count"] == 3
    assert client.calls[0]["work_id"] == 42


def test_hybrid_throttle_queues_then_flushes_at_interval(tmp_path: Path):
    now = [1000.0]
    client = FakeClient()
    engine = _make_engine(tmp_path, now, client)

    doc = tmp_path / "notes.md"
    doc.write_text("Start text.", encoding="utf-8")
    engine.set_file_tracked(str(doc), True, baseline_now=True)

    # First save logs immediately at t=1000
    doc.write_text("Start text plus three words.", encoding="utf-8")
    engine.handle_file_saved(str(doc))
    assert len(client.calls) == 1
    assert client.calls[0]["count"] == 3

    # Second save at t=1200 (200s < 600s) should queue instead of sending
    now[0] = 1200.0
    doc.write_text("Start text plus three words and two.", encoding="utf-8")
    engine.handle_file_saved(str(doc))
    assert len(client.calls) == 1

    totals, rem = engine.get_pending_summary()
    assert totals == {"word": 2}
    assert rem == 400

    # Tick at t=1599 (still 1s short) does not flush
    now[0] = 1599.0
    assert engine.tick() == []
    assert len(client.calls) == 1

    # Tick at t=1600 (exact 10-min mark) flushes automatically
    now[0] = 1600.0
    flushed = engine.tick()
    assert flushed == ["42"]
    assert len(client.calls) == 2
    assert client.calls[1]["count"] == 2
    assert engine.get_pending_summary()[0] == {}
