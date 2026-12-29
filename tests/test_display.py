"""Unit tests for USB/Wi-Fi desk display helpers (U1, U6, HTTP /stats)."""

import json
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from tracker.config import ConfigStore
from tracker.engine import TrackerEngine
from tracker.http_display import HttpDisplayServer
from tracker.serial_display import build_display_payload, pyserial_available


class FakeClient:
    def create_tally(self, **kwargs):
        return {"ok": True}

    def list_tallies(self, **kwargs):
        return []


def test_u1_pyserial_is_importable():
    assert pyserial_available() is True


def test_u6_daily_total_includes_auto_and_quick_log_and_resets_at_midnight(tmp_path: Path):
    now = [1000.0]
    day = ["2026-12-26"]
    store = ConfigStore(directory=tmp_path / "appdata")
    engine = TrackerEngine(
        store=store,
        client_factory=lambda _cfg: FakeClient(),
        clock=lambda: now[0],
        today_fn=lambda: day[0],
    )
    engine.config.api_token = "tok"
    engine.config.default_work_id = 1
    engine.config.enabled_measures = ["word"]
    engine.save_config()

    doc = tmp_path / "ch1.tex"
    doc.write_text("Start.", encoding="utf-8")
    engine.set_file_tracked(str(doc), True, baseline_now=True)

    # Automatic words saved + flushed
    doc.write_text("Start one two three.", encoding="utf-8")
    engine.handle_file_saved(str(doc))
    engine.tick()
    assert engine.get_today_word_counts() == (3, 0)

    # Quick Log words added to same day
    engine.record_logged_words("2026-12-26", 500)
    assert engine.get_today_word_counts() == (503, 0)

    # Midnight rollover resets today's display count cleanly
    day[0] = "2026-12-27"
    assert engine.get_today_word_counts() == (0, 0)


def test_http_stats_exposes_only_four_keys_and_404s_other_paths():
    srv = HttpDisplayServer(lambda: {"today": 120, "pending": 15, "goal": 350, "paused": False})
    ok, _ = srv.start(0)
    assert ok
    port = srv.port
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/stats", timeout=3) as resp:
            assert resp.status == 200
            data = json.loads(resp.read().decode("utf-8"))
        assert set(data.keys()) == {"today", "pending", "goal", "paused"}
        assert data == {"today": 120, "pending": 15, "goal": 350, "paused": False}

        with pytest.raises(urllib.error.HTTPError) as exc_info:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/secret", timeout=3)
        assert exc_info.value.code == 404
    finally:
        srv.stop()


def test_serial_payload_format():
    from datetime import datetime

    dt = datetime(2026, 12, 29, 22, 30, 15)
    line = build_display_payload(
        today_words=420,
        pending_words=35,
        daily_goal=500,
        paused=False,
        screen_on=True,
        brightness_pct=80,
        mode="clock",
        celebrate=True,
        now_dt=dt,
    )
    assert line.endswith("\n")
    data = json.loads(line)
    assert data == {
        "today": 420,
        "pending": 35,
        "goal": 500,
        "paused": False,
        "screen": True,
        "bright": 204,
        "mode": "clock",
        "time": "22:30",
        "date": "29 Dec",
        "sec": 22 * 3600 + 30 * 60 + 15,
        "celebrate": True,
    }


def test_idle_clock_transition_and_once_per_day_goal_celebration(tmp_path: Path):
    now = [1000.0]
    day = ["2026-12-29"]
    store = ConfigStore(directory=tmp_path / "appdata")
    engine = TrackerEngine(
        store=store,
        client_factory=lambda _cfg: FakeClient(),
        clock=lambda: now[0],
        today_fn=lambda: day[0],
    )
    engine.config.api_token = "tok"
    engine.config.default_work_id = 1
    engine.config.daily_word_goal = 5
    engine.config.display_idle_minutes = 15
    engine.save_config()

    doc = tmp_path / "ch1.tex"
    doc.write_text("Start.", encoding="utf-8")
    engine.set_file_tracked(str(doc), True, baseline_now=True)

    # Active right after startup
    assert engine.get_display_mode() == "stats"
    assert engine.consume_goal_celebration() is False

    # 15 minutes pass with no writing -> switches to clock mode
    now[0] = 1000.0 + 15 * 60
    assert engine.get_display_mode() == "clock"

    # Writing 5 words wakes back to stats mode and triggers celebration ONCE today
    doc.write_text("Start one two three four five.", encoding="utf-8")
    engine.handle_file_saved(str(doc))
    assert engine.get_display_mode() == "stats"
    assert engine.consume_goal_celebration() is True
    assert engine.consume_goal_celebration() is False

    # Next day resets celebration eligibility
    day[0] = "2026-12-30"
    engine.record_logged_words("2026-12-30", 5)
    assert engine.consume_goal_celebration() is True

    # Manual mode override takes precedence over Auto
    engine.config.display_mode_override = "clock"
    assert engine.get_display_mode() == "clock"
    engine.config.display_mode_override = "stats"
    assert engine.get_display_mode() == "stats"
    engine.config.display_mode_override = "auto"
    assert engine.get_display_mode() == "stats"

