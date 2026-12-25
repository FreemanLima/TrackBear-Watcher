"""Optional OS credential store wrapper (M4, S3).

Uses Windows Credential Manager / macOS Keychain / SecretService when `keyring`
is installed, and falls back gracefully to config.json otherwise.
"""

from __future__ import annotations

from typing import Optional

SERVICE_NAME = "TrackBearWatcher"
ACCOUNT_NAME = "api_token"


def keyring_available() -> bool:
    try:
        import keyring  # noqa: F401
        return True
    except ImportError:
        return False


def load_token_from_keyring() -> Optional[str]:
    if not keyring_available():
        return None
    try:
        import keyring

        val = keyring.get_password(SERVICE_NAME, ACCOUNT_NAME)
        return val if val else None
    except Exception:
        return None


def save_token_to_keyring(token: str) -> bool:
    """Save a non-empty token to the OS keyring. Never deletes when given empty text (S3)."""
    if not token or not keyring_available():
        return False
    try:
        import keyring

        keyring.set_password(SERVICE_NAME, ACCOUNT_NAME, token)
        return True
    except Exception:
        return False


def delete_token_from_keyring() -> bool:
    """Explicitly remove the stored token (only call when the user clears it and saves)."""
    if not keyring_available():
        return False
    try:
        import keyring

        try:
            keyring.delete_password(SERVICE_NAME, ACCOUNT_NAME)
        except Exception:
            pass
        return True
    except Exception:
        return False
