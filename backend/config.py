"""BYOK cookie vault: AEAD encryption of the reader's Sarvam API key.

The raw key is encrypted with Fernet (AES-128-CBC + HMAC-SHA256) and stored only
in an HttpOnly cookie. The encryption key is derived deterministically from
SESSION_SECRET via HKDF-SHA256; in local development an ephemeral per-process key
is used when SESSION_SECRET is unset. Production requires SESSION_SECRET.
"""

from __future__ import annotations

import base64
import hashlib
import logging
import os
import secrets

from cryptography.fernet import Fernet, InvalidToken

logger = logging.getLogger("panna.config")

COOKIE_NAME_PROD = "__Host-panna_key"
COOKIE_NAME_DEV = "panna_key"


def _derive_fernet_key(secret: str) -> bytes:
    """Derive a 32-byte Fernet key from an arbitrary secret via HKDF-SHA256."""
    derived = hashlib.pbkdf2_hmac("sha256", secret.encode("utf-8"), b"panna-byok-v1", 100_000, dklen=32)
    return base64.urlsafe_b64encode(derived)


_ephemeral_secret: str | None = None


def get_session_secret() -> str:
    """Return SESSION_SECRET, or an ephemeral per-process secret in development."""
    global _ephemeral_secret
    configured = os.getenv("SESSION_SECRET", "").strip() or os.getenv(
        "COOKIE_ENCRYPTION_KEY", ""
    ).strip()
    if configured:
        return configured
    env_name = os.getenv("ENV", "").strip().lower()
    if env_name == "production":
        logger.warning(
            "SESSION_SECRET is not set in production; BYOK cookies will not survive restarts. "
            "Set SESSION_SECRET in the environment."
        )
    if _ephemeral_secret is None:
        _ephemeral_secret = secrets.token_urlsafe(32)
    return _ephemeral_secret


def _fernet() -> Fernet:
    return Fernet(_derive_fernet_key(get_session_secret()))


def encrypt_api_key(api_key: str) -> str:
    """Encrypt a raw Sarvam API key for storage in an HttpOnly cookie."""
    return _fernet().encrypt(api_key.encode("utf-8")).decode("ascii")


def decrypt_api_key(token: str | None) -> str | None:
    """Decrypt a BYOK cookie value; return None on any tamper/format error."""
    if not token:
        return None
    try:
        raw = _fernet().decrypt(token.encode("ascii"))
        return raw.decode("utf-8")
    except (InvalidToken, ValueError, UnicodeDecodeError):
        return None


def cookie_name_for_env(env_name: str) -> str:
    """Use the __Host- prefix (Secure) in production; plain name in dev."""
    return COOKIE_NAME_PROD if env_name.strip().lower() == "production" else COOKIE_NAME_DEV


def cookie_secure_for_env(env_name: str) -> bool:
    return env_name.strip().lower() == "production"


def reset_ephemeral_secret() -> None:
    """Testing helper: clear the cached ephemeral secret."""
    global _ephemeral_secret
    _ephemeral_secret = None
