from enum import Enum

CONFIG_FILEPATH = ".config.json"
SESSION_FILEPATH = ".tuya_session.json"
SESSION_KEY_FILEPATH = ".tuya_session.key"
LEGACY_PICKLED_SESSION_FILEPATH = ".tuya_session.dat"

KEYRING_SERVICE = "tuya-tray"
SESSION_KEY_KEYRING_USER = "__session_hmac_key__"

SESSION_TTL_SECONDS = 6 * 60 * 60

TEMPERATURE_UNIT = "°C"


class ExtraAbilities(Enum):
    CHANGE_COLOR = 1
    CLIMATE_CONTROL = 2
