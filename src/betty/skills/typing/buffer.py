"""Buffer em memória do trecho que está sendo digitado.

Nunca é gravado em disco. ``wipe()`` sobrescreve a lista de caracteres antes de
descartar, mas isso é só uma redução de exposição: cópias em ``str`` (por
exemplo, ``text``) são imutáveis e ficam na RAM até o coletor de lixo liberar.
"""

from __future__ import annotations

from .keymap import KeyAction

MAX_LENGTH = 2000


class TypingBuffer:
    def __init__(self) -> None:
        self._chars: list[str] = []
        self._cursor = 0
        self.uncertain = False  # cursor pode não refletir a realidade

    @property
    def text(self) -> str:
        return "".join(self._chars)

    @property
    def cursor(self) -> int:
        return self._cursor

    def __len__(self) -> int:
        return len(self._chars)

    def wipe(self) -> None:
        for index in range(len(self._chars)):
            self._chars[index] = "\0"
        self._chars.clear()
        self._cursor = 0
        self.uncertain = False

    def apply(self, action: KeyAction) -> None:
        kind = action.kind
        if kind == "text":
            for char in action.text:
                if len(self._chars) >= MAX_LENGTH:
                    self._chars.pop(0)
                    self._cursor = max(0, self._cursor - 1)
                self._chars.insert(self._cursor, char)
                self._cursor += 1
        elif kind == "backspace":
            if self._cursor > 0:
                self._cursor -= 1
                self._chars.pop(self._cursor)
            else:
                self.uncertain = True  # apagou algo anterior ao que vimos
        elif kind == "delete":
            if self._cursor < len(self._chars):
                self._chars.pop(self._cursor)
            else:
                self.uncertain = True
        elif kind == "delete_word":
            start = self._cursor
            while start > 0 and self._chars[start - 1].isspace():
                start -= 1
            while start > 0 and not self._chars[start - 1].isspace():
                start -= 1
            if start == 0 and self._cursor == 0:
                self.uncertain = True
            del self._chars[start:self._cursor]
            self._cursor = start
        elif kind == "left":
            if self._cursor > 0:
                self._cursor -= 1
            else:
                self.uncertain = True
        elif kind == "right":
            if self._cursor < len(self._chars):
                self._cursor += 1
            else:
                self.uncertain = True
        elif kind == "home":
            self._cursor = 0
            self.uncertain = True
        elif kind == "end":
            self._cursor = len(self._chars)
