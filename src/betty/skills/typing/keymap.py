"""Tradução de keycodes do kernel (evdev) para texto, sem xkbcommon.

Suporta os layouts ``br`` (ABNT2) e ``us``, com Shift, Caps Lock, AltGr e
teclas mortas (acento agudo, grave, til, circunflexo e trema).
"""

from __future__ import annotations

import os
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

# Códigos de linux/input-event-codes.h
KEY_ESC = 1
KEY_BACKSPACE = 14
KEY_TAB = 15
KEY_ENTER = 28
KEY_LEFTCTRL = 29
KEY_LEFTSHIFT = 42
KEY_RIGHTSHIFT = 54
KEY_KPASTERISK = 55
KEY_LEFTALT = 56
KEY_SPACE = 57
KEY_CAPSLOCK = 58
KEY_KPENTER = 96
KEY_RIGHTCTRL = 97
KEY_RIGHTALT = 100
KEY_HOME = 102
KEY_UP = 103
KEY_PAGEUP = 104
KEY_LEFT = 105
KEY_RIGHT = 106
KEY_END = 107
KEY_DOWN = 108
KEY_PAGEDOWN = 109
KEY_DELETE = 111
KEY_LEFTMETA = 125
KEY_RIGHTMETA = 126

DEAD_ACUTE = "dead_acute"
DEAD_GRAVE = "dead_grave"
DEAD_TILDE = "dead_tilde"
DEAD_CIRCUMFLEX = "dead_circumflex"
DEAD_DIAERESIS = "dead_diaeresis"

_DEAD_STANDALONE = {
    DEAD_ACUTE: "´",
    DEAD_GRAVE: "`",
    DEAD_TILDE: "~",
    DEAD_CIRCUMFLEX: "^",
    DEAD_DIAERESIS: "¨",
}

_DEAD_COMBINE = {
    DEAD_ACUTE: dict(zip("aeiouyAEIOUYcC", "áéíóúýÁÉÍÓÚÝćĆ")),
    DEAD_GRAVE: dict(zip("aeiouAEIOU", "àèìòùÀÈÌÒÙ")),
    DEAD_TILDE: dict(zip("aonAON", "ãõñÃÕÑ")),
    DEAD_CIRCUMFLEX: dict(zip("aeiouAEIOU", "âêîôûÂÊÎÔÛ")),
    DEAD_DIAERESIS: dict(zip("aeiouyAEIOUY", "äëïöüÿÄËÏÖÜŸ")),
}

_LETTER_ROWS = {
    16: "q", 17: "w", 18: "e", 19: "r", 20: "t", 21: "y", 22: "u", 23: "i", 24: "o", 25: "p",
    30: "a", 31: "s", 32: "d", 33: "f", 34: "g", 35: "h", 36: "j", 37: "k", 38: "l",
    44: "z", 45: "x", 46: "c", 47: "v", 48: "b", 49: "n", 50: "m",
}

_KEYPAD = {
    71: "7", 72: "8", 73: "9", 74: "-", 75: "4", 76: "5", 77: "6", 78: "+",
    79: "1", 80: "2", 81: "3", 82: "0", 83: ",", 98: "/", KEY_KPASTERISK: "*",
}

# keycode -> (normal, shift, altgr)
_US = {
    2: ("1", "!", None), 3: ("2", "@", None), 4: ("3", "#", None), 5: ("4", "$", None),
    6: ("5", "%", None), 7: ("6", "^", None), 8: ("7", "&", None), 9: ("8", "*", None),
    10: ("9", "(", None), 11: ("0", ")", None), 12: ("-", "_", None), 13: ("=", "+", None),
    26: ("[", "{", None), 27: ("]", "}", None), 39: (";", ":", None), 40: ("'", '"', None),
    41: ("`", "~", None), 43: ("\\", "|", None), 51: (",", "<", None), 52: (".", ">", None),
    53: ("/", "?", None), 86: ("\\", "|", None),
}

_BR = {
    2: ("1", "!", "¹"), 3: ("2", "@", "²"), 4: ("3", "#", "³"), 5: ("4", "$", "£"),
    6: ("5", "%", "¢"), 7: ("6", DEAD_DIAERESIS, "¬"), 8: ("7", "&", None),
    9: ("8", "*", None), 10: ("9", "(", None), 11: ("0", ")", None),
    12: ("-", "_", None), 13: ("=", "+", "§"),
    16: (None, None, "/"), 17: (None, None, "?"), 18: (None, None, "°"),
    26: (DEAD_ACUTE, DEAD_GRAVE, None), 27: ("[", "{", "ª"), 43: ("]", "}", "º"),
    39: ("ç", "Ç", None), 40: (DEAD_TILDE, DEAD_CIRCUMFLEX, None),
    41: ("'", '"', None), 51: (",", "<", None), 52: (".", ">", None),
    53: (";", ":", None), 86: ("\\", "|", None), 89: ("/", "?", "°"),
}

LAYOUTS = {"us": _US, "br": _BR}

_MODIFIERS = {
    KEY_LEFTSHIFT: "shift", KEY_RIGHTSHIFT: "shift",
    KEY_LEFTCTRL: "ctrl", KEY_RIGHTCTRL: "ctrl",
    KEY_LEFTALT: "alt", KEY_RIGHTALT: "altgr",
    KEY_LEFTMETA: "meta", KEY_RIGHTMETA: "meta",
}


@dataclass(frozen=True)
class KeyAction:
    """Resultado de uma tecla: texto inserido ou uma ação de edição."""

    kind: str  # "text", "backspace", "delete_word", "delete", "left", "right",
    #            "home", "end", "submit", "field_change", "focus_change", "none"
    text: str = ""


NONE = KeyAction("none")


@dataclass
class KeyTranslator:
    layout: str = "br"
    pressed: set[str] = field(default_factory=set)
    caps_lock: bool = False
    pending_dead: str | None = None

    def __post_init__(self) -> None:
        if self.layout not in LAYOUTS:
            self.layout = "br"

    def reset(self) -> None:
        self.pending_dead = None

    def feed(self, code: int, value: int) -> KeyAction:
        """Processa um evento EV_KEY (value 1=pressionada, 2=repetição, 0=solta)."""
        modifier = _MODIFIERS.get(code)
        if modifier is not None:
            if value == 0:
                self.pressed.discard(modifier)
            else:
                self.pressed.add(modifier)
            return NONE
        if value == 0:
            return NONE
        if code == KEY_CAPSLOCK:
            if value == 1:
                self.caps_lock = not self.caps_lock
            return NONE

        ctrl = "ctrl" in self.pressed
        if "meta" in self.pressed or "alt" in self.pressed:
            self.pending_dead = None
            return KeyAction("focus_change")  # Alt+Tab, Super, atalhos do compositor
        if ctrl:
            self.pending_dead = None
            if code == KEY_BACKSPACE:
                return KeyAction("delete_word")
            # Ctrl+C/V/A/Z etc. mudam o texto de forma imprevisível.
            return KeyAction("field_change")

        navigation = {
            KEY_BACKSPACE: "backspace", KEY_DELETE: "delete", KEY_LEFT: "left",
            KEY_RIGHT: "right", KEY_HOME: "home", KEY_END: "end",
        }
        if code in navigation:
            self.pending_dead = None
            return KeyAction(navigation[code])
        if code in (KEY_ENTER, KEY_KPENTER):
            self.pending_dead = None
            return KeyAction("submit")
        if code in (KEY_TAB, KEY_ESC, KEY_UP, KEY_DOWN, KEY_PAGEUP, KEY_PAGEDOWN):
            self.pending_dead = None
            return KeyAction("field_change")
        if code == KEY_SPACE:
            return self._emit(" ")

        symbol = self._symbol(code)
        if symbol is None:
            return NONE
        return self._emit(symbol)

    def _symbol(self, code: int) -> str | None:
        shift = "shift" in self.pressed
        altgr = "altgr" in self.pressed
        if code in _KEYPAD:
            return _KEYPAD[code]
        if code in _LETTER_ROWS:
            table = LAYOUTS[self.layout].get(code)
            if altgr and table and table[2]:
                return table[2]
            letter = _LETTER_ROWS[code]
            return letter.upper() if shift != self.caps_lock else letter
        entry = LAYOUTS[self.layout].get(code)
        if entry is None:
            return None
        normal, shifted, alt = entry
        if altgr:
            return alt
        return shifted if shift else normal

    def _emit(self, symbol: str) -> KeyAction:
        if symbol in _DEAD_STANDALONE:
            if self.pending_dead is not None:
                previous = self.pending_dead
                self.pending_dead = None
                if previous == symbol:
                    return KeyAction("text", _DEAD_STANDALONE[symbol])
                return KeyAction("text", _DEAD_STANDALONE[previous] + _DEAD_STANDALONE[symbol])
            self.pending_dead = symbol
            return NONE
        if self.pending_dead is not None:
            dead = self.pending_dead
            self.pending_dead = None
            if symbol == " ":
                return KeyAction("text", _DEAD_STANDALONE[dead])
            combined = _DEAD_COMBINE[dead].get(symbol)
            if combined is not None:
                return KeyAction("text", combined)
            return KeyAction("text", _DEAD_STANDALONE[dead] + symbol)
        return KeyAction("text", symbol)


def detect_layout() -> str:
    """Descobre o layout: BETTY_KEYBOARD_LAYOUT, COSMIC, localectl; padrão ``br``."""
    configured = os.environ.get("BETTY_KEYBOARD_LAYOUT", "").strip().lower()
    if configured:
        return configured if configured in LAYOUTS else "br"
    cosmic = Path.home() / ".config/cosmic/com.system76.CosmicComp/v1/xkb_config"
    try:
        match = re.search(r'layout:\s*"([^"]+)"', cosmic.read_text(encoding="utf-8"))
        if match:
            first = match.group(1).split(",")[0].strip().lower()
            if first in LAYOUTS:
                return first
    except OSError:
        pass
    try:
        output = subprocess.run(
            ["localectl", "status"], capture_output=True, text=True, timeout=3
        ).stdout
        match = re.search(r"X11 Layout:\s*(\S+)", output)
        if match:
            first = match.group(1).split(",")[0].lower()
            if first in LAYOUTS:
                return first
    except (OSError, subprocess.SubprocessError):
        pass
    return "br"
