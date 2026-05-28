import json
import logging
import os
from pathlib import Path
from typing import List

from app.const import CONFIG_FILEPATH, KEYRING_SERVICE
from app.exceptions import BadConfigException

logger = logging.getLogger(__name__)


class Config:
    def __init__(self, config_filename: str | None = CONFIG_FILEPATH) -> None:
        self.username: str | None = None
        self.password: str | None = None
        self.country_code: str | None = None
        self.application: str | None = None
        self.scene_group_names: List[str] = []

        if config_filename is not None:
            self._load_from_file(config_filename=config_filename)
            self._load_password_from_keyring()
            self._verify()

    def _load_from_file(self, config_filename: str) -> None:
        with open(config_filename) as config_file:
            config_data = json.load(config_file)

        self.username = config_data.get("username")
        self.country_code = config_data.get("country_code")
        self.application = config_data.get("application")
        self.scene_group_names = config_data.get("scene_group_names", [])

        legacy_password = config_data.get("password")
        if legacy_password and self.username:
            self._migrate_legacy_password(
                config_filename=config_filename,
                config_data=config_data,
                legacy_password=legacy_password,
            )

        self._chmod_600(config_filename)

    def _migrate_legacy_password(
        self,
        config_filename: str,
        config_data: dict,
        legacy_password: str,
    ) -> None:
        try:
            import keyring

            keyring.set_password(
                KEYRING_SERVICE, self.username, legacy_password
            )
            self.password = legacy_password
            config_data.pop("password", None)
            # open atomically with 0o600 so the rewritten file never has
            # a default-umask window where another process could read it
            fd = os.open(
                config_filename,
                os.O_WRONLY | os.O_CREAT | os.O_TRUNC,
                0o600,
            )
            with os.fdopen(fd, "w") as config_file:
                json.dump(config_data, config_file, indent=4)
            logger.info(
                "migrated password from %s to system keyring; "
                "plaintext removed from file",
                config_filename,
            )
        except Exception as exc:
            logger.warning(
                "keyring unavailable; password remains in %s (error: %s)",
                config_filename,
                exc,
            )
            self.password = legacy_password

    def _load_password_from_keyring(self) -> None:
        if self.password or not self.username:
            return
        try:
            import keyring

            self.password = keyring.get_password(
                KEYRING_SERVICE, self.username
            )
        except Exception as exc:
            logger.warning("keyring lookup failed: %s", exc)

    @staticmethod
    def _chmod_600(path: str) -> None:
        try:
            os.chmod(Path(path), 0o600)
        except OSError as exc:
            logger.warning("could not chmod %s to 600: %s", path, exc)

    def _verify(self) -> None:
        applications_allowed = sorted({"smart_life", "tuya"})

        issues = []
        if not self.username:
            issues.append("missing username")
        if not self.password:
            issues.append("missing password")
        if not self.country_code:
            issues.append("missing country code")
        if self.application not in applications_allowed:
            issues.append(
                f"application type '{self.application}' is not valid. "
                f"must be one of {', '.join(applications_allowed)}"
            )

        if issues:
            raise BadConfigException(", ".join(issues))
