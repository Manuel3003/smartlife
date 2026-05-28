import base64
import json
import os
from datetime import datetime, timedelta
from unittest.mock import patch

import pytest

from app import session_store
from app.const import SESSION_TTL_SECONDS


@pytest.fixture
def in_tmp_cwd(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    # force the sidecar-file key path (no keyring available in tests)
    monkeypatch.setattr(
        session_store,
        "_get_or_create_key",
        session_store._get_or_create_key_file,
    )
    yield tmp_path


class TestSessionStore:
    def test_roundtrip_recovers_session_and_timestamp(self, in_tmp_cwd):
        now = datetime.now()
        session = {"accessToken": "abc", "expireTime": 9999}

        session_store.save_session(session, now)
        loaded_session, loaded_at = session_store.load_session()

        assert loaded_session == session
        assert loaded_at == now

    def test_tampered_file_is_rejected(self, in_tmp_cwd):
        session_store.save_session({"accessToken": "abc"}, datetime.now())

        # flip a byte in the signed payload — HMAC verification must fail
        wrapper = json.loads(open(".tuya_session.json").read())
        payload = bytearray(base64.b64decode(wrapper["data"]))
        payload[0] ^= 0xFF
        wrapper["data"] = base64.b64encode(bytes(payload)).decode()
        with open(".tuya_session.json", "w") as f:
            json.dump(wrapper, f)

        with pytest.raises(session_store.SessionInvalid):
            session_store.load_session()

    def test_attacker_payload_without_valid_signature_is_rejected(
        self, in_tmp_cwd
    ):
        # write a freshly-constructed file using a *different* HMAC key
        # to simulate an attacker who can write the file but not the key
        attacker_payload = json.dumps(
            {
                "session": {"accessToken": "evil"},
                "last_updated": datetime.now().isoformat(),
            },
            sort_keys=True,
        ).encode()
        import hashlib
        import hmac as _hmac

        bad_sig = _hmac.new(
            b"attacker-key", attacker_payload, hashlib.sha256
        ).hexdigest()
        wrapper = {
            "v": 1,
            "data": base64.b64encode(attacker_payload).decode(),
            "sig": bad_sig,
        }
        with open(".tuya_session.json", "w") as f:
            json.dump(wrapper, f)

        with pytest.raises(session_store.SessionInvalid):
            session_store.load_session()

    def test_expired_session_is_rejected(self, in_tmp_cwd):
        old = datetime.now() - timedelta(seconds=SESSION_TTL_SECONDS + 60)
        session_store.save_session({"accessToken": "abc"}, old)

        with pytest.raises(session_store.SessionExpired):
            session_store.load_session()

    def test_missing_file_raises_filenotfound(self, in_tmp_cwd):
        with pytest.raises(FileNotFoundError):
            session_store.load_session()

    def test_saved_files_are_chmod_600(self, in_tmp_cwd):
        session_store.save_session({"x": 1}, datetime.now())

        for name in (".tuya_session.json", ".tuya_session.key"):
            mode = os.stat(name).st_mode & 0o777
            assert mode == 0o600, f"{name} has perms {oct(mode)}"
