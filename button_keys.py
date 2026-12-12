"""Button sources and actions shared by Decky and the InputPlumber profile."""

BUTTON_SOURCES = {
    "desktop": "Keyboard", "page": "QuickAccess2",
    "m1": "LeftStickTouch", "m2": "RightStickTouch",
}
KEYS = {f"F{number}": f"KeyF{number}" for number in range(1, 13)}
KEYS.update({"Insert": "KeyInsert", "End": "KeyEnd", "Escape": "KeyEsc", "Tab": "KeyTab",
             "Enter": "KeyEnter"})
ACTIONS = {action: (("keyboard", key),) for action, key in KEYS.items()}
ACTIONS.update({
    "MouseLeft": (("mouse", "Left"),),
    "MouseRight": (("mouse", "Right"),),
    "MouseMiddle": (("mouse", "Middle"),),
    # The button worker watches this key on InputPlumber's virtual keyboard.
    "SteamKeyboard": (("keyboard", "KeyF24"),),
})


def target_events(action):
    return [{kind: control if kind == "keyboard" else {"button": control}}
            for kind, control in ACTIONS[action]]


def configured_keys(values):
    if not isinstance(values, dict):
        return {}
    return {button: key for button, key in values.items()
            if button in BUTTON_SOURCES and isinstance(key, str) and key in ACTIONS}
