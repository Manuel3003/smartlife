import base64
import hashlib
import hmac
import json
import logging
import os
import secrets
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Tuple

from app.const import (
    KEYRING_SERVICE,
    SESSION_FILEPATH,
    SESSION_KEY_FILEPATH,
    SESSION_KEY_KEYRING_USER,
    SESSION_TTL_SECONDS,
)

logger = logging.getLogger(__name__)


class SessionInvalid(Exception):
    pass


class SessionExpired(Exception):
    pass


def _get_or_create_key() -> bytes:
    try:
        import keyring

        existing = keyring.get_password(
            KEYRING_SERVICE, SESSION_KEY_KEYRING_USER
        )
        if existing:
            return base64.urlsafe_b64decode(existing.encode())
        key = secrets.token_bytes(32)
        keyring.set_password(
            KEYRING_SERVICE,
            SESSION_KEY_KEYRING_USER,
            base64.urlsafe_b64encode(key).decode(),
        )
        return key
    except Exception as exc:
        logger.warning(
            "keyring unavailable for session key (%s); "
            "falling back to %s",
            exc,
            SESSION_KEY_FILEPATH,
        )
        return _get_or_create_key_file()


def _get_or_create_key_file() -> bytes:
    p = Path(SESSION_KEY_FILEPATH)
    if p.exists():
        return base64.urlsafe_b64decode(p.read_text().strip().encode())
    key = secrets.token_bytes(32)
    _secure_write_text(p, base64.urlsafe_b64encode(key).decode())
    return key


def _secure_write_text(path: Path, text: str) -> None:
    # open with 0o600 atomically — avoids the umask-default window between
    # write_text() and a subsequent chmod() during which a co-located process
    # could read the file.
    fd = os.open(
        str(path),
        os.O_WRONLY | os.O_CREAT | os.O_TRUNC,
        0o600,
    )
    with os.fdopen(fd, "w") as f:
        f.write(text)
    # if the file already existed with looser perms, tighten now
    try:
        os.chmod(path, 0o600)
    except OSError as exc:
        logger.warning("could not chmod %s to 600: %s", path, exc)


def _hmac_hex(key: bytes, data: bytes) -> str:
    return hmac.new(key, data, hashlib.sha256).hexdigest()


def save_session(session: Dict[str, Any], last_updated: datetime) -> None:
    key = _get_or_create_key()
    payload = json.dumps(
        {
            "session": session,
            "last_updated": last_updated.isoformat(),
        },
        sort_keys=True,
    ).encode()
    wrapper = {
        "v": 1,
        "data": base64.b64encode(payload).decode(),
        "sig": _hmac_hex(key, payload),
    }
    p = Path(SESSION_FILEPATH)
    _secure_write_text(p, json.dumps(wrapper))


def load_session() -> Tuple[Dict[str, Any], datetime]:
    p = Path(SESSION_FILEPATH)
    if not p.exists():
        raise FileNotFoundError(SESSION_FILEPATH)

    try:
        wrapper = json.loads(p.read_text())
    except json.JSONDecodeError as exc:
        raise SessionInvalid(f"session file is not valid JSON: {exc}")

    if wrapper.get("v") != 1:
        raise SessionInvalid("unsupported session file version")

    try:
        payload = base64.b64decode(wrapper["data"])
        expected_sig = wrapper["sig"]
    except (KeyError, ValueError) as exc:
        raise SessionInvalid(f"malformed session file: {exc}")

    key = _get_or_create_key()
    actual_sig = _hmac_hex(key, payload)
    if not hmac.compare_digest(expected_sig, actual_sig):
        raise SessionInvalid("session file signature mismatch")

    body = json.loads(payload)
    session = body["session"]
    last_updated = datetime.fromisoformat(body["last_updated"])

    if (datetime.now() - last_updated).total_seconds() > SESSION_TTL_SECONDS:
        raise SessionExpired(
            f"session older than {SESSION_TTL_SECONDS}s"
        )

    return session, last_updated
