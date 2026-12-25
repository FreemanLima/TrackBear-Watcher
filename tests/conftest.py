"""Test configuration: prevent pytest from ever touching the real OS keyring (S2)."""

import pytest


@pytest.fixture(autouse=True)
def _no_real_keyring(monkeypatch):
    monkeypatch.setattr("tracker.config.keyring_available", lambda: False)
    monkeypatch.setattr("tracker.config.load_token_from_keyring", lambda: None)
    monkeypatch.setattr("tracker.config.save_token_to_keyring", lambda _token: False)
    monkeypatch.setattr("tracker.config.delete_token_from_keyring", lambda: False)
