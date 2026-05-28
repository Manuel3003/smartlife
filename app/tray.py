import logging
import os
from datetime import datetime, timedelta
from typing import Any, Dict, List

import tuyapy
from PyQt6.QtCore import QCoreApplication, QObject
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import QMenu, QSystemTrayIcon
from tuyapy import TuyaApi
from tuyapy.devices import base

from app import session_store
from app.config import Config
from app.const import (
    LEGACY_PICKLED_SESSION_FILEPATH,
    TEMPERATURE_UNIT,
    ExtraAbilities,
)
from app.devices import (
    TuyaClimateExtended,
    TuyaLightExtended,
    TuyaSceneExtended,
    TuyaSwitchExtended,
)
from app.exceptions import DeviceAbilityNotFound
from app.helpers import pretty_date

logger = logging.getLogger(__name__)

REFRESH_DEBOUNCE = timedelta(seconds=60)


class TuyaTray(QSystemTrayIcon):
    def __init__(
        self,
        parent: QObject,
    ) -> None:
        super().__init__(parent=parent)

        self.tuya_api: TuyaApi = TuyaApi()
        self.devices: List[Any] = []

        self.lights: Dict = dict()
        self.switches: Dict = dict()
        self.scenes: Dict = dict()
        self.scene_groups: Dict = {"other": {}}
        self.climates: Dict = dict()

        self.menu: QMenu = QMenu()
        self.lights_menu: QMenu | None = None
        self.switches_menu: QMenu | None = None
        self.climate_menu: QMenu | None = None

        self.last_updated: datetime | None = None
        self._last_refresh_attempt: datetime | None = None

        self._remove_legacy_pickle()
        self._load_session()
        self._init_ui()

        # show the Tray App
        self.setIcon(QIcon("app/img/icon-rounded.png"))
        self.setToolTip("TuyaTray")
        self.setContextMenu(self.menu)

    @staticmethod
    def _remove_legacy_pickle() -> None:
        if os.path.exists(LEGACY_PICKLED_SESSION_FILEPATH):
            logger.warning(
                "removing legacy pickle session file %s "
                "(unsafe format superseded by HMAC-verified JSON store)",
                LEGACY_PICKLED_SESSION_FILEPATH,
            )
            try:
                os.remove(LEGACY_PICKLED_SESSION_FILEPATH)
            except OSError as exc:
                logger.warning("could not remove legacy session file: %s", exc)

    def _load_session(self, force_refresh: bool = False) -> None:
        config = Config()

        if not force_refresh:
            try:
                session, last_updated = session_store.load_session()
                tuyapy.tuyaapi.SESSION = session
                self.last_updated = last_updated
                logger.info("loaded stored tuya session")
            except FileNotFoundError:
                logger.info("no stored session; authenticating")
                self._authenticate(config)
            except (
                session_store.SessionInvalid,
                session_store.SessionExpired,
            ) as exc:
                logger.warning(
                    "stored session unusable (%s); re-authenticating", exc
                )
                self._authenticate(config)
        else:
            if not self._refresh_devices_only():
                logger.info(
                    "refresh failed using cached session; re-authenticating"
                )
                self._authenticate(config)

        self._collect_scene_groups(config)
        self._discover_devices_and_classify()

    def _authenticate(self, config: Config) -> None:
        try:
            self.tuya_api.init(
                username=config.username,
                password=config.password,
                countryCode=config.country_code,
                bizType=config.application,
            )
        except Exception as exc:
            logger.error("tuya authentication failed: %s", exc)
            self._notify_auth_failure(str(exc))
            raise

        self.last_updated = datetime.now()
        try:
            session_store.save_session(
                tuyapy.tuyaapi.SESSION, self.last_updated
            )
            logger.info("stored new tuya api session")
        except (TypeError, ValueError) as exc:
            logger.warning(
                "could not persist session (%s); will re-auth next launch",
                exc,
            )

    def _refresh_devices_only(self) -> bool:
        try:
            response_payload = self.tuya_api.discover_devices()
        except Exception as exc:
            logger.warning("device refresh failed: %s", exc)
            return False
        if not response_payload:
            return False
        self.last_updated = datetime.now()
        try:
            session_store.save_session(
                tuyapy.tuyaapi.SESSION, self.last_updated
            )
        except (TypeError, ValueError) as exc:
            logger.warning("could not persist refreshed session: %s", exc)
        return True

    def _collect_scene_groups(self, config: Config) -> None:
        for scene_group_name in config.scene_group_names:
            self.scene_groups.update({scene_group_name.lower(): {}})

    def _discover_devices_and_classify(self) -> None:
        self.devices = self.tuya_api.get_all_devices()

        self.lights.clear()
        self.switches.clear()
        self.scenes.clear()
        for group in self.scene_groups.values():
            group.clear()
        self.climates.clear()

        device: base.TuyaDevice
        for device in self.devices:
            device_extended = device
            match device.object_type():
                case "switch":
                    device_extended.__class__ = TuyaSwitchExtended
                    self.switches.update({device.name(): device_extended})
                case "light":
                    device_extended.__class__ = TuyaLightExtended
                    self.lights.update({device.name(): device_extended})
                case "scene":
                    device_extended.__class__ = TuyaSceneExtended
                    self.scenes.update({device.name(): device_extended})
                    found_scene = False
                    for scene_name in self.scene_groups.keys():
                        if scene_name in device.name().lower():
                            found_scene = True
                            self.scene_groups[scene_name].update(
                                {device.name(): device_extended}
                            )
                    if found_scene is False:
                        self.scene_groups["other"].update(
                            {device.name(): device_extended}
                        )
                case "climate":
                    device_extended.__class__ = TuyaClimateExtended
                    self.climates.update({device.name(): device_extended})

        logger.debug("found %d switches", len(self.switches))
        logger.debug("found %d lights", len(self.lights))
        logger.debug("found %d scenes", len(self.scenes))
        logger.debug("found %d scene_groups", len(self.scene_groups))
        logger.debug("found %d climate controllers", len(self.climates))

    def _notify_auth_failure(self, detail: str) -> None:
        try:
            self.showMessage(
                "TuyaTray", f"Authentication failed: {detail}"
            )
        except Exception:
            pass

    @staticmethod
    def _add_device_to_menu(
        root_menu: QMenu,
        device: TuyaClimateExtended | TuyaLightExtended | TuyaSwitchExtended,
        device_name: str,
        extra_abilities: List | None = None,
    ) -> None:
        if extra_abilities is None:
            extra_abilities = []
        device_menu = root_menu.addMenu(device_name)
        device_state = device_menu.addAction(
            f"State: {'On' if device.state() else 'Off'}"
        )
        device_state.setDisabled(True)
        device_on = device_menu.addAction("On")
        device_on.triggered.connect(  # type: ignore[attr-defined]
            device.turn_on,
        )
        device_off = device_menu.addAction("Off")
        device_off.triggered.connect(  # type: ignore[attr-defined]
            device.turn_off,
        )

        for extra_ability in extra_abilities:
            match extra_ability:
                case ExtraAbilities.CHANGE_COLOR:
                    cc = device_menu.addAction("Light Color")
                    cc.triggered.connect(  # type: ignore[attr-defined]
                        device.change_colour,
                    )
                case ExtraAbilities.CLIMATE_CONTROL:
                    target_temp = device_menu.addAction(
                        f"Target: {device.target_temperature()}"
                        f"{TEMPERATURE_UNIT}"
                    )
                    target_temp.setDisabled(True)
                    current_temp = device_menu.addAction(
                        f"Current: {device.current_temperature()}"
                        f"{TEMPERATURE_UNIT}"
                    )
                    current_temp.setDisabled(True)

                    incr_temp = device_menu.addAction(f"+ 1{TEMPERATURE_UNIT}")
                    incr_temp.triggered.connect(  # type: ignore[attr-defined]
                        device.incr_temp,
                    )
                    decr_temp = device_menu.addAction(f"- 1{TEMPERATURE_UNIT}")
                    decr_temp.triggered.connect(  # type: ignore[attr-defined]
                        device.decr_temp,
                    )
                case _:
                    raise DeviceAbilityNotFound(
                        f"{extra_ability} is not implemented"
                    )

    def _handle_tray_icon_clicked(
        self,
        reason: QSystemTrayIcon.ActivationReason,
    ) -> None:
        # only refresh on an explicit primary-button click; ignore right-clicks
        # (which open the context menu) and other reasons to avoid hammering
        # the Tuya cloud and tripping rate limits.
        if reason != QSystemTrayIcon.ActivationReason.Trigger:
            return

        now = datetime.now()
        if (
            self._last_refresh_attempt is not None
            and now - self._last_refresh_attempt < REFRESH_DEBOUNCE
        ):
            logger.debug("refresh debounced")
            return
        self._last_refresh_attempt = now

        logger.info("handling tray icon click; refreshing session")
        try:
            self._load_session(force_refresh=True)
        except Exception as exc:
            logger.error("refresh failed: %s", exc)
            return

        self._init_ui()
        self.last_updated_action.setText(self._get_time_since_update())

    def _get_time_since_update(self) -> str:
        if self.last_updated is None:
            return "updated ∞ ago"
        return "updated " + pretty_date(datetime.now() - self.last_updated)

    def _init_ui(self) -> None:
        self.menu.clear()

        for _, scene_group_devices in self.scene_groups.items():
            for scene_name, scene in scene_group_devices.items():
                activate = self.menu.addAction(scene_name)
                activate.triggered.connect(scene.activate_scene)
            self.menu.addSeparator()

        self.lights_menu = self.menu.addMenu("Lights")
        self.switches_menu = self.menu.addMenu("Switches")
        self.climate_menu = self.menu.addMenu("Climate Controllers")

        for device_name, device in self.lights.items():
            self._add_device_to_menu(
                root_menu=self.lights_menu,
                device=device,
                device_name=device_name,
                extra_abilities=[ExtraAbilities.CHANGE_COLOR],
            )

        for device_name, device in self.switches.items():
            self._add_device_to_menu(
                root_menu=self.switches_menu,
                device=device,
                device_name=device_name,
            )

        for device_name, device in self.climates.items():
            self._add_device_to_menu(
                root_menu=self.climate_menu,
                device=device,
                device_name=device_name,
                extra_abilities=[ExtraAbilities.CLIMATE_CONTROL],
            )

        self.menu.addSeparator()
        self.last_updated_action = self.menu.addAction(
            self._get_time_since_update()
        )
        self.last_updated_action.setDisabled(True)
        exit_action = self.menu.addAction("Exit")
        exit_action.triggered.connect(  # type: ignore[attr-defined]
            QCoreApplication.quit,
        )

        try:
            self.activated.disconnect(self._handle_tray_icon_clicked)  # type: ignore[attr-defined]
        except TypeError:
            pass
        self.activated.connect(self._handle_tray_icon_clicked)  # type: ignore[attr-defined]
