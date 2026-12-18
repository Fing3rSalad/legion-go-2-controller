"""Validation and storage format for Steam app-specific controller settings."""

MODES = {"native", "left", "right"}
CONTROLLERS = {"", "xbox-elite", "ds5-edge", "deck-uhid"}
VIBRATION_FIELDS = {"vibrationIntensity": "intensity", "vibrationTouchpad": "touchpad"}

def gyro_mode(value):
    if value == "both":
        return "native"
    return value if isinstance(value, str) and value in MODES else None


def vibration_settings(value):
    if not isinstance(value, dict) or set(value) - set(VIBRATION_FIELDS.values()):
        return None
    if "intensity" in value and value["intensity"] not in ("off", "low", "medium", "high"):
        return None
    if "touchpad" in value and type(value["touchpad"]) is not bool:
        return None
    return value.copy()


def app_id(value):
    if type(value) is int and 0 < value <= 0xFFFFFFFF:
        return str(value)
    if isinstance(value, str) and value.isascii() and value.isdecimal() and len(value) <= 10:
        return app_id(int(value))
    return None


def profile(value, button_keys, cpu_validator=None):
    if not isinstance(value, dict):
        return None
    mode = gyro_mode(value.get("mode"))
    controller, buttons = (value.get(key) for key in ("controller", "buttons"))
    enabled = value.get("enabled", True)
    if mode is None:
        return None
    if not isinstance(controller, str) or controller not in CONTROLLERS:
        return None
    if not isinstance(buttons, dict) or type(enabled) is not bool:
        return None
    # Reset the retired beta screenshot action without discarding the game profile.
    buttons = {button: action for button, action in buttons.items()
               if button not in button_keys.BUTTON_SOURCES or action != "SteamScreenshot"}
    mappings = button_keys.configured_keys(buttons)
    if mappings != buttons:
        return None
    settings = {"mode": mode, "controller": controller, "buttons": mappings}
    vibration = vibration_settings(value.get("vibration", {}))
    if vibration is None:
        return None
    if vibration:
        settings["vibration"] = vibration
    if type(value.get("dsu")) is bool:
        settings["dsu"] = value["dsu"]
    cpu = cpu_validator(value.get("cpu")) if cpu_validator is not None else None
    if cpu is not None:
        settings["cpu"] = cpu
    if not enabled:
        settings["enabled"] = False
    return settings


def load(values, button_keys, cpu_validator=None):
    result = {}
    if isinstance(values, dict):
        for key, value in values.items():
            game, settings = app_id(key), profile(value, button_keys, cpu_validator)
            if game and settings:
                result[game] = settings
    return result
