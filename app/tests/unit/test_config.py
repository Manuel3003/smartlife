import json
from unittest.mock import patch

import pytest
from parameterized import parameterized

from app.config import BadConfigException, Config


class TestConfig:
    def test__load_config_from_file_pulls_password_from_keyring(self, tmp_path):
        # password is no longer stored in the file; it must come from keyring
        with patch("keyring.get_password", return_value="my_password_123"):
            c = Config(
                config_filename="app/tests/fixtures/sample_config.json"
            )

        assert c.username == "user@test.com"
        assert c.password == "my_password_123"
        assert c.country_code == "44"
        assert c.application == "smart_life"

    def test_legacy_plaintext_password_is_migrated_to_keyring(self, tmp_path):
        legacy = tmp_path / ".config.json"
        legacy.write_text(
            json.dumps(
                {
                    "username": "user@test.com",
                    "password": "legacy_pw",
                    "country_code": "44",
                    "application": "smart_life",
                }
            )
        )

        with patch("keyring.set_password") as set_pw, patch(
            "keyring.get_password", return_value="legacy_pw"
        ):
            c = Config(config_filename=str(legacy))

        assert c.password == "legacy_pw"
        set_pw.assert_called_once_with(
            "tuya-tray", "user@test.com", "legacy_pw"
        )
        on_disk = json.loads(legacy.read_text())
        assert "password" not in on_disk

    @parameterized.expand(
        [
            [
                "valid config",
                {
                    "username": "abc@me.com",
                    "password": "defabc",
                    "country_code": "44",
                    "application": "smart_life",
                },
                None,
            ],
            [
                "bad username",
                {
                    "username": "",
                    "password": "def",
                    "country_code": "00",
                    "application": "smart_life",
                },
                "missing username",
            ],
            [
                "bad password",
                {
                    "username": "abc",
                    "password": "",
                    "country_code": "00",
                    "application": "smart_life",
                },
                "missing password",
            ],
            [
                "bad country code",
                {
                    "username": "abc",
                    "password": "def",
                    "country_code": "",
                    "application": "smart_life",
                },
                "missing country code",
            ],
            [
                "bad application",
                {
                    "username": "abc",
                    "password": "def",
                    "country_code": "00",
                    "application": "toyota",
                },
                (
                    "application type 'toyota' is not valid. "
                    "must be one of smart_life, tuya"
                ),
            ],
        ]
    )
    def test_verify(
        self, test_name: str, test_config: dict, expected_exception_str: str
    ):
        c = Config(config_filename=None)
        c.username = test_config["username"]
        c.password = test_config["password"]
        c.country_code = test_config["country_code"]
        c.application = test_config["application"]

        if expected_exception_str:
            with pytest.raises(
                expected_exception=BadConfigException,
                match=expected_exception_str,
            ):
                c._verify()
        else:
            c._verify()
