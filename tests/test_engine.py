"""Unit tests for baseline tracking, H1-H7, M2, M5, M6, M7, M9."""

import json
from pathlib import Path
from unittest.mock import patch

from tracker.config import ConfigStore
from tracker.engine import TrackerEngine
from tracker.trackbear_api import TrackBearAPIError


class FakeClient:
    def __init__(self) -> None:
        self.calls: list[dict] = []
        self.existing_tallies: list[dict] = []
        self.next_error: Exception | None = None

    def list_tallies(self, *, work_id=None, tally_date=None):
        return list(self.existing_tallies)

    def create_tally(self, **kwargs):
        if self.next_error is not None:
            err = self.next_error
            self.next_error = None
            raise err
        self.calls.append(kwargs)
        self.existing_tallies.append({"note": kwargs.get("note", "")})
        return {"ok": True}


def _make_engine(
    tmp_path: Path,
    now_box: list[float],
    fake_client: FakeClient,
    date_box: list[str] | None = None,
) -> TrackerEngine:
    store = ConfigStore(directory=tmp_path / "appdata")
    today_fn = (lambda: date_box[0]) if date_box else (lambda: "2026-12-25")
    engine = TrackerEngine(
        store=store,
        client_factory=lambda _cfg: fake_client,
        clock=lambda: now_box[0],
        today_fn=today_fn,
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

    engine.set_file_tracked(str(doc), True, baseline_now=True)
    assert engine.get_baseline(str(doc))["word"] == 5
    assert client.calls == []

    doc.write_text("One two three four five six seven eight.", encoding="utf-8")
    assert engine.handle_file_saved(str(doc)) is True
    # S1: handle_file_saved only queues pending; tick() sends due words
    assert client.calls == []
    engine.tick()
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

    doc.write_text("Start text plus three words.", encoding="utf-8")
    engine.handle_file_saved(str(doc))
    engine.tick()
    assert len(client.calls) == 1
    assert client.calls[0]["count"] == 3

    now[0] = 1200.0
    doc.write_text("Start text plus three words and two.", encoding="utf-8")
    engine.handle_file_saved(str(doc))
    engine.tick()
    assert len(client.calls) == 1

    totals, rem = engine.get_pending_summary()
    assert totals == {"word": 2}
    assert rem == 400

    now[0] = 1599.0
    assert engine.tick() == []
    assert len(client.calls) == 1

    now[0] = 1600.0
    flushed = engine.tick()
    assert flushed == ["42"]
    assert len(client.calls) == 2
    assert client.calls[1]["count"] == 2
    assert engine.get_pending_summary()[0] == {}


def test_h1_unreadable_file_preserves_baseline_and_pending(tmp_path: Path):
    now = [1000.0]
    client = FakeClient()
    engine = _make_engine(tmp_path, now, client)

    doc = tmp_path / "locked.tex"
    doc.write_text("One two three four five.", encoding="utf-8")
    engine.set_file_tracked(str(doc), True, baseline_now=True)

    with patch("tracker.engine.count_file_metrics", return_value=None):
        assert engine.handle_file_saved(str(doc)) is False

    assert engine.get_baseline(str(doc))["word"] == 5
    assert engine.get_pending_summary()[0] == {}
    assert client.calls == []


def test_h2_rebaseline_clears_pending_and_resume_rebaselines(tmp_path: Path):
    now = [1000.0]
    client = FakeClient()
    engine = _make_engine(tmp_path, now, client)

    doc = tmp_path / "paste.md"
    doc.write_text("Start.", encoding="utf-8")
    engine.set_file_tracked(str(doc), True, baseline_now=True)

    # First save logs immediately via tick so next save queues
    doc.write_text("Start one.", encoding="utf-8")
    engine.handle_file_saved(str(doc))
    engine.tick()
    assert len(client.calls) == 1

    # Paste 10 words inside throttle window -> pending
    now[0] = 1100.0
    doc.write_text("Start one " + "pasted " * 10, encoding="utf-8")
    engine.handle_file_saved(str(doc))
    assert engine.get_pending_summary()[0] == {"word": 10}

    # Re-baseline clears those pending pasted words
    engine.rebaseline_file(str(doc))
    assert engine.get_pending_summary()[0] == {}

    # Pause -> edit -> save -> resume should NOT log the pasted text
    engine.set_paused(True)
    now[0] = 2000.0
    doc.write_text("Start one " + "pasted " * 20, encoding="utf-8")
    engine.set_paused(False)
    assert engine.handle_file_saved(str(doc)) is False
    assert len(client.calls) == 1


def test_h3_read_timeout_verifies_before_resending(tmp_path: Path):
    now = [1000.0]
    client = FakeClient()
    engine = _make_engine(tmp_path, now, client)

    doc = tmp_path / "essay.tex"
    doc.write_text("Alpha beta.", encoding="utf-8")
    engine.set_file_tracked(str(doc), True, baseline_now=True)

    # Simulate TrackBear saving the tally, then dropping the reply (read timeout)
    def timeout_after_save(**kwargs):
        client.calls.append(kwargs)
        client.existing_tallies.append({"note": kwargs["note"]})
        raise TrackBearAPIError("Read timeout", is_read_timeout=True)

    client.create_tally = timeout_after_save
    doc.write_text("Alpha beta gamma delta.", encoding="utf-8")
    engine.handle_file_saved(str(doc))
    engine.tick()
    assert len(client.calls) == 1

    # Advance past retry backoff -> tick checks GET /tally, sees marker, does NOT resend!
    now[0] = 1100.0
    engine.tick()
    assert len(client.calls) == 1
    assert engine.get_pending_summary()[0] == {}


def test_h5_time_only_steady_saves_and_offline_cap(tmp_path: Path):
    now = [1000.0]
    client = FakeClient()
    engine = _make_engine(tmp_path, now, client)
    engine.config.enabled_measures = ["time"]
    engine.save_config()

    doc = tmp_path / "thesis.tex"
    doc.write_text("Hello world.", encoding="utf-8")
    engine.set_file_tracked(str(doc), True, baseline_now=True)

    # First save logs +1 min even with no word delta
    doc.write_text("Hello world.", encoding="utf-8")
    engine.handle_file_saved(str(doc))
    engine.tick()
    assert len(client.calls) == 1
    assert client.calls[0]["measure"] == "time"
    assert client.calls[0]["count"] == 1

    # Simulate 8-hour gap -> capped at interval_minutes (10 min), NOT 480 min!
    now[0] = 1000.0 + 8 * 3600
    doc.write_text("Hello world!", encoding="utf-8")
    engine.handle_file_saved(str(doc))
    engine.tick()
    assert len(client.calls) == 2
    assert client.calls[1]["count"] == 10


def test_h6_words_saved_without_project_send_once_assigned(tmp_path: Path):
    now = [1000.0]
    client = FakeClient()
    engine = _make_engine(tmp_path, now, client)
    engine.config.default_work_id = None
    engine.save_config()

    doc = tmp_path / "orphan.md"
    doc.write_text("One two.", encoding="utf-8")
    engine.set_file_tracked(str(doc), True, baseline_now=True)

    doc.write_text("One two three four five.", encoding="utf-8")
    engine.handle_file_saved(str(doc))
    assert client.calls == []
    assert engine.get_pending_summary()[0] == {"word": 3}

    # Assign project -> Log Now sends those previously orphaned words!
    engine.config.default_work_id = 99
    engine.save_config()
    engine.flush_all()
    assert len(client.calls) == 1
    assert client.calls[0]["work_id"] == 99
    assert client.calls[0]["count"] == 3


def test_m5_pending_words_keep_original_save_date(tmp_path: Path):
    now = [1000.0]
    day = ["2026-12-25"]
    client = FakeClient()
    engine = _make_engine(tmp_path, now, client, date_box=day)

    doc = tmp_path / "midnight.md"
    doc.write_text("Start.", encoding="utf-8")
    engine.set_file_tracked(str(doc), True, baseline_now=True)

    # First save establishes last_log_ts on Dec 25
    doc.write_text("Start one.", encoding="utf-8")
    engine.handle_file_saved(str(doc))
    engine.tick()

    # Queued save on Dec 25
    now[0] = 1200.0
    doc.write_text("Start one two three.", encoding="utf-8")
    engine.handle_file_saved(str(doc))

    # Clock crosses midnight -> flush happens on Dec 26, tally must still be dated Dec 25!
    day[0] = "2026-12-26"
    now[0] = 1600.0
    engine.tick()
    assert len(client.calls) == 2
    assert client.calls[1]["tally_date"] == "2026-12-25"
    assert client.calls[1]["count"] == 2


def test_m2_corrupt_config_is_backed_up_not_silently_lost(tmp_path: Path):
    store = ConfigStore(directory=tmp_path / "appdata")
    store.config_path.write_text("{ invalid json !!!", encoding="utf-8")
    cfg = store.load_config()
    assert cfg.interval_minutes == 10
    assert (tmp_path / "appdata" / "config.json.bad").exists()
    assert store.load_warning is not None

    # Valid config with UTF-8 BOM and stringified interval_minutes still loads cleanly
    store.config_path.write_text(
        json.dumps({"api_token": "abc", "interval_minutes": "15"}),
        encoding="utf-8-sig",
    )
    cfg2 = store.load_config()
    assert cfg2.api_token == "abc"
    assert cfg2.interval_minutes == 15


def test_m1_new_files_in_tracked_folder_are_auto_discovered(tmp_path: Path):
    now = [1000.0]
    client = FakeClient()
    engine = _make_engine(tmp_path, now, client)

    folder = tmp_path / "thesis"
    folder.mkdir()
    existing = folder / "ch1.tex"
    existing.write_text("Existing chapter text.", encoding="utf-8")

    engine.config.root_folders.append(str(folder))
    engine.set_folder_tracked(str(folder), True, [str(existing)])

    # Explicitly uncheck one file -> must stay excluded even after discovery
    ignored = folder / "scratch.md"
    ignored.write_text("Old scratch notes.", encoding="utf-8")
    engine.set_file_tracked(str(ignored), False)

    # Create a brand new chapter file -> R8 starts safely at current count and queues confirmation
    new_ch = folder / "ch2.tex"
    new_ch.write_text("New chapter start.", encoding="utf-8")

    added = engine.discover_new_files()
    assert added == 1
    assert engine.is_file_tracked(str(new_ch))
    assert engine.get_baseline(str(new_ch))["word"] == 3
    assert len(engine.newly_discovered) == 1
    assert not engine.is_file_tracked(str(ignored))

    # User chooses 'Yes' -> existing 3 words are queued to pending
    path, metrics = engine.newly_discovered.pop(0)
    engine.count_existing_for_new_file(path, metrics)
    assert engine.get_pending_summary()[0] == {"word": 3}


def test_r1_unticked_subfolder_stays_unticked_after_discovery(tmp_path: Path):
    now = [1000.0]
    client = FakeClient()
    engine = _make_engine(tmp_path, now, client)

    root = tmp_path / "thesis"
    sub = root / "references"
    sub.mkdir(parents=True)
    main_tex = root / "main.tex"
    main_tex.write_text("Main chapter.", encoding="utf-8")
    ref_md = sub / "pasted.md"
    ref_md.write_text("Pasted reference " * 20, encoding="utf-8")

    engine.config.root_folders.append(str(root))
    engine.set_folder_tracked(str(root), True, [str(main_tex), str(ref_md)])
    engine.set_folder_tracked(str(sub), False, [str(ref_md)])

    # Even if a brand-new file is added to the unticked subfolder, it must stay ignored
    another = sub / "another.md"
    another.write_text("More pasted words " * 20, encoding="utf-8")
    assert engine.discover_new_files() == 0
    assert not engine.is_file_tracked(str(ref_md))
    assert not engine.is_file_tracked(str(another))


def test_r2_failed_sends_do_not_multiply_on_repeated_saves(tmp_path: Path):
    now = [1000.0]
    attempts = [0]
    client = FakeClient()

    def always_fail(**kwargs):
        attempts[0] += 1
        raise TrackBearAPIError("Service unavailable", status_code=503, is_ambiguous=True)

    client.create_tally = always_fail
    engine = _make_engine(tmp_path, now, client)

    doc = tmp_path / "draft.md"
    doc.write_text("Start.", encoding="utf-8")
    engine.set_file_tracked(str(doc), True, baseline_now=True)

    # 10 saves over 20 seconds while sends fail should make only ONE request
    for i in range(1, 11):
        now[0] = 1000.0 + i * 2
        doc.write_text("Start " + ("word " * i), encoding="utf-8")
        engine.handle_file_saved(str(doc))
        engine.tick()

    assert attempts[0] == 1


def test_r3_sub_minute_saves_accumulate_seconds_accurately(tmp_path: Path):
    now = [1000.0]
    client = FakeClient()
    engine = _make_engine(tmp_path, now, client)
    engine.config.enabled_measures = ["time"]
    engine.save_config()

    doc = tmp_path / "fast.md"
    doc.write_text("Start.", encoding="utf-8")
    engine.set_file_tracked(str(doc), True, baseline_now=True)

    # 1 hour of saves every 30 seconds -> ~60 minutes total (1 initial + 60 elapsed)
    for i in range(120):
        now[0] = 1000.0 + i * 30
        doc.write_text(f"Start {i}.", encoding="utf-8")
        engine.handle_file_saved(str(doc))

    engine.flush_all()
    total_min = sum(c["count"] for c in client.calls if c["measure"] == "time")
    assert 59 <= total_min <= 62


def test_r4_dropped_connection_and_502_verify_before_retry(tmp_path: Path):
    for label, err in [
        ("dropped", TrackBearAPIError("Connection reset", is_ambiguous=True)),
        ("502", TrackBearAPIError("Bad Gateway", status_code=502, is_ambiguous=True)),
    ]:
        sub = tmp_path / label
        sub.mkdir()
        now = [1000.0]
        client = FakeClient()
        engine = _make_engine(sub, now, client)
        doc = sub / "chapter.tex"
        doc.write_text("One two.", encoding="utf-8")
        engine.set_file_tracked(str(doc), True, baseline_now=True)

        def fail_after_accept(**kwargs):
            client.calls.append(kwargs)
            client.existing_tallies.append({"note": kwargs["note"]})
            raise err

        client.create_tally = fail_after_accept
        doc.write_text("One two three four five.", encoding="utf-8")
        engine.handle_file_saved(str(doc))
        engine.tick()
        assert len(client.calls) == 1

        now[0] = 1200.0
        engine.tick()
        assert len(client.calls) == 1
        assert engine.get_pending_summary()[0] == {}


def test_r6_rebaseline_after_failed_send_removes_those_words(tmp_path: Path):
    now = [1000.0]
    client = FakeClient()
    client.next_error = TrackBearAPIError("Temp error", status_code=503, is_ambiguous=True)
    engine = _make_engine(tmp_path, now, client)

    doc = tmp_path / "pasted.tex"
    doc.write_text("Start.", encoding="utf-8")
    engine.set_file_tracked(str(doc), True, baseline_now=True)

    doc.write_text("Start " + ("pasted " * 50), encoding="utf-8")
    engine.handle_file_saved(str(doc))
    engine.tick()
    assert engine.get_pending_summary()[0] == {"word": 50}

    # Re-baseline clears those unsent words even though they were promoted to inflight
    engine.rebaseline_file(str(doc))
    assert engine.get_pending_summary()[0] == {}


def test_r7_rebaseline_all_keeps_pending_and_marks_unreadable(tmp_path: Path):
    now = [1000.0]
    client = FakeClient()
    engine = _make_engine(tmp_path, now, client)

    doc = tmp_path / "ch1.tex"
    doc.write_text("Alpha beta.", encoding="utf-8")
    engine.set_file_tracked(str(doc), True, baseline_now=True)

    # First save sends immediately via tick so next save queues as pending
    doc.write_text("Alpha beta gamma.", encoding="utf-8")
    engine.handle_file_saved(str(doc))
    engine.tick()

    now[0] = 1100.0
    doc.write_text("Alpha beta gamma delta epsilon.", encoding="utf-8")
    engine.handle_file_saved(str(doc))
    assert engine.get_pending_summary()[0] == {"word": 2}

    # Re-baseline all with default clear_pending=False preserves those 2 pending words
    with patch("tracker.engine.count_file_metrics", return_value=None):
        engine.rebaseline_all(silent=True)

    assert engine.get_pending_summary()[0] == {"word": 2}
    # Next readable save on the previously-offline file only resets its baseline (no false delta)
    doc.write_text("Alpha beta gamma delta epsilon zeta eta.", encoding="utf-8")
    assert engine.handle_file_saved(str(doc)) is False


def test_r11_paused_state_persists_across_restart(tmp_path: Path):
    now = [1000.0]
    client = FakeClient()
    engine1 = _make_engine(tmp_path, now, client)
    engine1.set_paused(True)
    assert engine1.paused is True

    engine2 = TrackerEngine(
        store=ConfigStore(directory=tmp_path / "appdata"),
        client_factory=lambda _cfg: client,
        clock=lambda: now[0],
    )
    assert engine2.paused is True


def test_legacy_v010_pending_state_migrates_cleanly(tmp_path: Path):
    store = ConfigStore(directory=tmp_path / "appdata")
    store.state_path.write_text(
        json.dumps(
            {
                "baselines": {},
                "last_log_ts": {},
                "pending": {
                    "42": {"work_id": 42, "counts": {"word": 120}, "files": ["ch1.tex"]}
                },
            }
        ),
        encoding="utf-8",
    )
    client = FakeClient()
    engine = TrackerEngine(store=store, client_factory=lambda _cfg: client)
    assert engine.get_pending_summary()[0] == {"word": 120}


def test_s3_damaged_config_and_empty_save_never_delete_keyring_key(tmp_path: Path, monkeypatch):
    stored = {"token": "REAL_SECRET_KEY"}
    monkeypatch.setattr("tracker.config.keyring_available", lambda: True)
    monkeypatch.setattr("tracker.config.load_token_from_keyring", lambda: stored["token"])
    monkeypatch.setattr("tracker.config.save_token_to_keyring", lambda tok: stored.__setitem__("token", tok) or True)
    monkeypatch.setattr("tracker.config.delete_token_from_keyring", lambda: stored.__setitem__("token", "") or True)

    store = ConfigStore(directory=tmp_path / "appdata")
    store.config_path.write_text("{ broken json", encoding="utf-8")
    cfg = store.load_config()
    assert cfg.api_token == "REAL_SECRET_KEY"

    # Saving an empty in-memory token without clear_token=True MUST NOT delete the keyring key
    cfg.api_token = ""
    store.save_config(cfg, clear_token=False)
    assert stored["token"] == "REAL_SECRET_KEY"

    # Explicit clear_token=True removes it
    store.save_config(cfg, clear_token=True)
    assert stored["token"] == ""


def test_s4_ticked_subfolder_inside_unticked_parent_discovers_new_files(tmp_path: Path):
    now = [1000.0]
    client = FakeClient()
    engine = _make_engine(tmp_path, now, client)

    root = tmp_path / "vault"
    sub = root / "thesis"
    sub.mkdir(parents=True)
    f_root = root / "random.md"
    f_root.write_text("Random.", encoding="utf-8")
    f_sub = sub / "ch1.tex"
    f_sub.write_text("Chapter one.", encoding="utf-8")

    engine.config.root_folders.append(str(root))
    engine.set_folder_tracked(str(root), False, [str(f_root), str(f_sub)])
    engine.set_folder_tracked(str(sub), True, [str(f_sub)])

    new_ch = sub / "ch2.tex"
    new_ch.write_text("Chapter two.", encoding="utf-8")
    assert engine.discover_new_files() == 1
    assert engine.is_file_tracked(str(new_ch))
    assert not engine.is_file_tracked(str(f_root))


def test_s6_rejected_key_returns_entries_to_pending_for_project_redirect(tmp_path: Path):
    now = [1000.0]
    client = FakeClient()
    client.next_error = TrackBearAPIError("Unauthorized", status_code=401)
    engine = _make_engine(tmp_path, now, client)

    doc = tmp_path / "redirect.md"
    doc.write_text("Start.", encoding="utf-8")
    engine.set_file_tracked(str(doc), True, baseline_now=True)

    doc.write_text("Start one two three.", encoding="utf-8")
    engine.handle_file_saved(str(doc))
    engine.tick()
    assert len(client.calls) == 0

    # User changes project and clicks Log Now -> words go to project #99, not old #42!
    engine.config.default_work_id = 99
    engine.flush_all()
    assert len(client.calls) == 1
    assert client.calls[0]["work_id"] == 99
    assert client.calls[0]["count"] == 3


def test_s8_hour_of_5xx_errors_backs_off_exponentially(tmp_path: Path):
    now = [1000.0]
    attempts = [0]
    client = FakeClient()

    def fail_503(**kwargs):
        attempts[0] += 1
        raise TrackBearAPIError("Unavailable", status_code=503, is_ambiguous=True)

    client.create_tally = fail_503
    engine = _make_engine(tmp_path, now, client)

    doc = tmp_path / "retry.md"
    doc.write_text("Start.", encoding="utf-8")
    engine.set_file_tracked(str(doc), True, baseline_now=True)
    doc.write_text("Start one two.", encoding="utf-8")
    engine.handle_file_saved(str(doc))

    # Simulate 1 hour of ticks every 30s -> exponential backoff keeps attempts small (<= 10)
    for step in range(120):
        now[0] = 1000.0 + step * 30
        engine.tick()

    assert attempts[0] <= 10


def test_s1_handle_file_saved_never_sends_synchronously(tmp_path: Path):
    now = [1000.0]
    client = FakeClient()
    engine = _make_engine(tmp_path, now, client)

    doc = tmp_path / "async.md"
    doc.write_text("Start.", encoding="utf-8")
    engine.set_file_tracked(str(doc), True, baseline_now=True)

    doc.write_text("Start one two three.", encoding="utf-8")
    assert engine.handle_file_saved(str(doc)) is True
    assert client.calls == []
    assert engine.get_pending_summary()[0] == {"word": 3}


def test_mostly_ticked_folder_auto_tracks_new_files_and_leaves_old_unticked(tmp_path: Path):
    now = [1000.0]
    client = FakeClient()
    engine = _make_engine(tmp_path, now, client)

    vault = tmp_path / "obsidian"
    notes = vault / "notes"
    refs = vault / "refs"
    notes.mkdir(parents=True)
    refs.mkdir(parents=True)

    # notes/: 2 of 3 ticked (67% -> mostly ticked); refs/: 1 of 3 ticked (33% -> mostly unticked)
    n1 = notes / "n1.md"
    n2 = notes / "n2.md"
    n3 = notes / "n3.md"
    r1 = refs / "r1.md"
    r2 = refs / "r2.md"
    r3 = refs / "r3.md"
    for f in (n1, n2, n3, r1, r2, r3):
        f.write_text("Existing text.", encoding="utf-8")

    engine.config.root_folders.append(str(vault))
    engine.seed_known_files([str(vault)])
    # Tick files individually (tracked_folders stays empty, just like legacy/partial setups)
    engine.set_file_tracked(str(n1), True)
    engine.set_file_tracked(str(n2), True)
    engine.set_file_tracked(str(r1), True)

    # Create two new notes in notes/ (one empty like Obsidian Ctrl+N, one in a brand-new subfolder)
    n_empty = notes / "Untitled.md"
    n_empty.write_text("", encoding="utf-8")
    sub = notes / "week2"
    sub.mkdir()
    n_sub = sub / "ideas.md"
    n_sub.write_text("Fresh thesis ideas.", encoding="utf-8")

    # Create a new file in mostly-unticked refs/ -> must NOT be auto-tracked
    r_new = refs / "paper_copy.md"
    r_new.write_text("Copied paper text.", encoding="utf-8")

    added = engine.discover_new_files()
    assert added == 2
    assert engine.is_file_tracked(str(n_empty))
    assert engine.is_file_tracked(str(n_sub))
    # Old unticked n3 stays unticked; mostly-unticked refs/ stays unticked
    assert not engine.is_file_tracked(str(n3))
    assert not engine.is_file_tracked(str(r_new))
    # Empty new Obsidian note triggers NO confirmation dialog, only the non-empty one does
    assert len(engine.newly_discovered) == 1
    assert Path(engine.newly_discovered[0][0]).name == "ideas.md"





