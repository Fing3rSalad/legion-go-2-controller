"""Button identifiers and keyboard actions shared by Decky and the relay."""

BUTTON_SOURCES = {"desktop": "Keyboard", "page": "QuickAccess2"}
KEYS = {f"F{number}": f"KeyF{number}" for number in range(1, 13)}
KEYS.update({"Insert": "KeyInsert", "End": "KeyEnd", "Escape": "KeyEsc", "Tab": "KeyTab"})


def configured_keys(values):
    if not isinstance(values, dict):
        return {}
    return {button: key for button, key in values.items()
            if button in BUTTON_SOURCES and isinstance(key, str) and key in KEYS}
