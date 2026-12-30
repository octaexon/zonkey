"""Linux input event codes used by gamepad mappings (from linux/input-event-codes.h).

Kept here so mappings can be checked on any machine, not just where python-evdev
is installed.
"""

EV_KEY = 0x01
EV_ABS = 0x03

ABS = {
    "ABS_X": 0x00,
    "ABS_Y": 0x01,
    "ABS_Z": 0x02,
    "ABS_RX": 0x03,
    "ABS_RY": 0x04,
    "ABS_RZ": 0x05,
    "ABS_HAT0X": 0x10,
    "ABS_HAT0Y": 0x11,
}

BTN = {
    "BTN_SOUTH": 0x130,
    "BTN_EAST": 0x131,
    "BTN_C": 0x132,
    "BTN_NORTH": 0x133,
    "BTN_WEST": 0x134,
    "BTN_Z": 0x135,
    "BTN_TL": 0x136,
    "BTN_TR": 0x137,
    "BTN_TL2": 0x138,
    "BTN_TR2": 0x139,
    "BTN_SELECT": 0x13A,
    "BTN_START": 0x13B,
    "BTN_MODE": 0x13C,
    "BTN_THUMBL": 0x13D,
    "BTN_THUMBR": 0x13E,
    "BTN_DPAD_UP": 0x220,
    "BTN_DPAD_DOWN": 0x221,
    "BTN_DPAD_LEFT": 0x222,
    "BTN_DPAD_RIGHT": 0x223,
}
