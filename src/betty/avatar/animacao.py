"""Núcleo dos renderizadores PNGTuber: estado, animações, timers, arrastar e menu.

Independe do toolkit. Cada backend (``backend_gtk``, ``backend_tk``) só
implementa os ganchos ``ui_*`` (timer, mover, mostrar, desenhar, menu). Um
backend Live2D pode reaproveitar este núcleo ou falar ``protocolo`` direto.

Custo: oculto = nenhum timer. Visível e parado = piscada a cada poucos
segundos e a flutuação (a janela só se move quando o deslocamento inteiro
muda). Falando = troca de boca ~8 vezes por segundo. O FPS máximo da
configuração limita tudo. Modo silencioso = imagem parada.
"""

from __future__ import annotations

import math
import random
import re
import subprocess
import sys
import time

from . import protocolo
from .assets import AssetSet, list_sets
from .config import POSITIONS, AvatarConfig, parse_xy

MARGIN = 24


# --- funções puras (testadas sem tela) ---------------------------------------

def parse_xrandr(text: str) -> list[tuple[int, int, int, int, bool]]:
    """Monitores (x, y, largura, altura, principal) do ``xrandr --listmonitors``."""
    monitors = []
    for match in re.finditer(r"\d+:\s+\+(\*?)\S+\s+(\d+)/\d+x(\d+)/\d+\+(-?\d+)\+(-?\d+)", text):
        primary, w, h, x, y = match.groups()
        monitors.append((int(x), int(y), int(w), int(h), primary == "*"))
    return monitors


def place(position: str, size: tuple[int, int], monitor: tuple[int, int, int, int]) -> tuple[int, int]:
    """Coordenadas da janela para um canto do monitor ou "x,y" (mantida visível)."""
    w, h = size
    mx, my, mw, mh = monitor
    xy = parse_xy(position)
    if xy is not None:
        x, y = xy
    else:
        corners = {
            "inferior-direito": (mx + mw - w - MARGIN, my + mh - h - MARGIN * 2),
            "inferior-esquerdo": (mx + MARGIN, my + mh - h - MARGIN * 2),
            "superior-direito": (mx + mw - w - MARGIN, my + MARGIN * 2),
            "superior-esquerdo": (mx + MARGIN, my + MARGIN * 2),
            "centro": (mx + (mw - w) // 2, my + (mh - h) // 2),
        }
        x, y = corners.get(position, corners["inferior-direito"])
    # Nunca totalmente fora da tela (monitor removido, resolução mudou).
    x = min(max(x, mx - w // 2), mx + mw - w // 2)
    y = min(max(y, my), my + mh - h // 2)
    return x, y


def float_offset(t: float, breathing: bool, floating: bool) -> int:
    """Deslocamento vertical discreto: respiração (1 px, 4 s) + flutuação (3 px, 6,5 s)."""
    value = 0.0
    if breathing:
        value += 1.2 * math.sin(2 * math.pi * t / 4.0)
    if floating:
        value += 3.0 * math.sin(2 * math.pi * t / 6.5)
    return round(value)


def detect_monitors() -> list[tuple[int, int, int, int, bool]]:
    if sys.platform.startswith("win"):
        return []
    try:
        text = subprocess.run(["xrandr", "--listmonitors"], capture_output=True, text=True,
                              timeout=3).stdout
        return parse_xrandr(text)
    except (OSError, subprocess.SubprocessError):
        return []


# --- núcleo ------------------------------------------------------------------

class AvatarCore:
    backend = "base"

    def __init__(self, out=sys.stdout):
        self.out = out
        self.config = AvatarConfig()
        self.assets: AssetSet | None = None
        self.expression = "idle"
        self.talking = False
        self.mouth_open = False
        self.blinking = False
        self.visible = False
        self.base_xy = (0, 0)
        self.offset = 0
        self.size = (200, 220)
        self.timers: dict[str, object] = {}
        self.drag = None
        self.started = time.monotonic()
        self.current_key = None
        self.last_status = None
        self.available_sets: list[str] = []
        self.monitors = detect_monitors()
        self.closed = False
        self.problem = ""  # limitação do ambiente (vai no status)

    # -- ganchos do toolkit (os backends sobrescrevem) --
    def ui_after(self, ms: int, callback):
        raise NotImplementedError

    def ui_cancel(self, handle) -> None:
        raise NotImplementedError

    def ui_move(self, x: int, y: int) -> None:
        raise NotImplementedError

    def ui_show(self) -> None:
        raise NotImplementedError

    def ui_hide(self) -> None:
        raise NotImplementedError

    def ui_draw(self, path) -> tuple[int, int]:
        """Mostra a imagem (com a escala atual) e devolve o tamanho."""
        raise NotImplementedError

    def ui_clear_cache(self) -> None:
        pass

    def ui_screen(self) -> tuple[int, int]:
        return 1920, 1080

    def ui_opacity(self, value: float) -> None:
        pass

    def ui_topmost(self, on: bool) -> None:
        pass

    def ui_raise(self) -> None:
        pass

    def ui_window_xy(self) -> tuple[int, int]:
        return self.base_xy

    def ui_menu(self, items: list, x: int, y: int) -> None:
        pass

    def ui_destroy(self) -> None:
        pass

    # -- comunicação --
    def emit(self, message: dict) -> None:
        try:
            self.out.write(protocolo.encode(message))
            self.out.flush()
        except (OSError, ValueError):
            self.quit()

    def handle(self, message: dict) -> None:
        cmd = message.get("cmd")
        try:
            if cmd == "config":
                self.apply_config(message)
            elif cmd == "state":
                self.apply_state(message)
            elif cmd == "show":
                self.show()
            elif cmd == "hide":
                self.hide()
            elif cmd == "react":
                self.hop(6)
            elif cmd == "quit":
                self.quit()
        except Exception as error:  # uma mensagem ruim não derruba o renderizador
            self.emit({"ev": "error", "message": f"{cmd}: {type(error).__name__}: {error}"[:300]})

    def feed(self, data: bytes) -> bool:
        """Bytes lidos do stdin (``os.read``); b"" = canal fechado. False para parar.

        Ler o fd direto (e não ``readline``) evita linhas presas no buffer do
        Python enquanto o laço de eventos espera o fd ficar legível de novo.
        """
        if not data:
            self.quit()
            return False
        self._inbuf = getattr(self, "_inbuf", b"") + data
        *lines, self._inbuf = self._inbuf.split(b"\n")
        if len(self._inbuf) > protocolo.MAX_LINE:
            self._inbuf = b""
        for raw in lines:
            if raw.strip() and not self.handle_line(raw.decode("utf-8", "replace") + "\n"):
                return False
        return not self.closed

    def handle_line(self, line: str) -> bool:
        """Processa uma linha do stdin; False quando o canal fechou."""
        if not line:
            self.quit()
            return False
        message = protocolo.decode(line)
        if message is not None:
            self.handle(message)
        return not self.closed

    # -- configuração e estado --
    def apply_config(self, message: dict) -> None:
        fields = {k: v for k, v in message.items() if k in AvatarConfig.__dataclass_fields__}
        new = AvatarConfig(**{**self.config.__dict__, **fields}).normalized()
        self.available_sets = message.get("available_sets") or list_sets()
        reload_assets = self.assets is None or new.assets != self.config.assets
        rescale = new.scale != self.config.scale
        moved = new.position != self.config.position
        self.config = new
        if reload_assets:
            self.assets = AssetSet.load(new.assets)
            if not self.assets.usable:
                self.emit({"ev": "error", "message": "; ".join(self.assets.errors[:3])
                           or f"conjunto '{new.assets}' sem imagens"})
                self.assets = AssetSet.load("placeholder")
        if reload_assets or rescale:
            self.ui_clear_cache()
            self.current_key = None
        self.ui_opacity(new.opacity)
        self.ui_topmost(bool(new.always_on_top))
        self.render()
        if moved or reload_assets or rescale:
            self.position_window()
        self.reschedule()

    def apply_state(self, message: dict) -> None:
        expression = str(message.get("expression") or "idle")
        changed = expression != self.expression
        self.expression = expression
        self.talking = bool(message.get("talking"))
        if not self.talking:
            self.mouth_open = False
        if changed and self.config.animations:
            self.hop(3)
        self.render()
        self.reschedule()

    def render(self) -> None:
        if self.assets is None:
            return
        animate = not self.config.quiet
        mouth = self.mouth_open and animate and self.config.talk_animation
        blink = self.blinking and animate and not self.talking
        path = self.assets.frame(self.expression, mouth_open=mouth, blink=blink)
        if path is None:
            return
        key = (str(path), self.config.scale)
        if key == self.current_key:
            return
        try:
            size = self.ui_draw(path)
        except Exception as error:  # imagem quebrada não derruba o avatar
            self.emit({"ev": "error", "message": f"imagem {path.name}: {error}"[:300]})
            return
        self.current_key = key
        if size and size != self.size:
            self.size = size
            if self.visible:
                self.position_window()
        self.send_status()

    # -- janela --
    def monitor_for(self, x: int | None = None, y: int | None = None):
        if self.monitors:
            if x is not None:
                for mx, my, mw, mh, _ in self.monitors:
                    if mx <= x < mx + mw and my <= y < my + mh:
                        return mx, my, mw, mh
            primary = next((m for m in self.monitors if m[4]), self.monitors[0])
            return primary[:4]
        w, h = self.ui_screen()
        return 0, 0, w, h

    def position_window(self) -> None:
        xy = parse_xy(self.config.position)
        monitor = self.monitor_for(*xy) if xy else self.monitor_for()
        self.base_xy = place(self.config.position, self.size, monitor)
        self.move()

    def move(self) -> None:
        x, y = self.base_xy
        self.ui_move(x, y + self.offset)

    def show(self) -> None:
        if not self.visible:
            self.visible = True
            self.position_window()
            self.ui_show()
            self.current_key = None
            self.render()
        self.reschedule()
        self.send_status()

    def hide(self) -> None:
        self.visible = False
        self.ui_hide()
        self.cancel_all()
        self.send_status()

    def send_status(self) -> None:
        status = {"ev": "status", "visible": self.visible, "expression": self.expression,
                  "talking": self.talking, "animating": bool(self.timers),
                  "backend": self.backend, "problem": self.problem}
        if status != self.last_status:
            self.last_status = status
            self.emit(status)

    # -- timers --
    def after(self, name: str, ms: float, callback) -> None:
        self.cancel(name)

        def fire():
            self.timers.pop(name, None)
            if not self.closed:
                callback()
            return False  # GLib: não repetir

        self.timers[name] = self.ui_after(max(1, int(ms)), fire)

    def cancel(self, name: str) -> None:
        handle = self.timers.pop(name, None)
        if handle is not None:
            try:
                self.ui_cancel(handle)
            except Exception:
                pass

    def cancel_all(self) -> None:
        for name in list(self.timers):
            self.cancel(name)

    def frame_ms(self) -> int:
        return int(1000 / max(2, self.config.max_fps))

    def reschedule(self) -> None:
        """Liga só os timers necessários para o estado atual."""
        animate = self.visible and not self.config.quiet
        if animate and self.talking and self.config.talk_animation:
            if "mouth" not in self.timers:
                self.after("mouth", max(self.frame_ms(), 90), self._mouth_tick)
        else:
            self.cancel("mouth")
            if self.mouth_open:
                self.mouth_open = False
                self.render()
        if animate and self.config.blink:
            if "blink" not in self.timers:
                self.after("blink", random.uniform(2500, 6000), self._blink)
        else:
            self.cancel("blink")
        if animate and self.config.animations:
            if "float" not in self.timers:
                self.after("float", self.frame_ms(), self._float_tick)
        else:
            self.cancel("float")
            if self.offset and "hop" not in self.timers:
                self.offset = 0
                self.move()
        if self.visible and self.config.always_on_top:
            if "raise" not in self.timers:
                self.after("raise", 5000, self._raise)
        else:
            self.cancel("raise")
        self.send_status()

    def _mouth_tick(self) -> None:
        self.mouth_open = not self.mouth_open
        self.render()
        interval = random.uniform(90, 160) if self.mouth_open else random.uniform(70, 130)
        self.after("mouth", max(self.frame_ms(), interval), self._mouth_tick)

    def _blink(self) -> None:
        if not self.talking:
            self.blinking = True
            self.render()
            self.after("unblink", 130, self._unblink)
        self.after("blink", random.uniform(2500, 6000), self._blink)

    def _unblink(self) -> None:
        self.blinking = False
        self.render()

    def _float_tick(self) -> None:
        if "hop" not in self.timers and self.drag is None:
            offset = float_offset(time.monotonic() - self.started, True, True)
            if offset != self.offset:
                self.offset = offset
                self.move()
        # 3 px de amplitude: mais que ~10 quadros por segundo não muda nada na tela.
        self.after("float", max(self.frame_ms(), 100), self._float_tick)

    def _raise(self) -> None:
        self.ui_raise()
        self.after("raise", 5000, self._raise)

    def hop(self, height: int) -> None:
        """Pulinho de reação/transição (sobe e volta em ~200 ms)."""
        if not self.visible or self.config.quiet or self.drag is not None:
            return
        steps = [-height, -height // 2, 0]

        def step(index=0):
            self.offset = steps[index]
            self.move()
            if index + 1 < len(steps):
                self.after("hop", 70, lambda: step(index + 1))

        step()

    # -- interação --
    def drag_start(self, x_root: int, y_root: int) -> None:
        wx, wy = self.ui_window_xy()
        self.drag = (x_root - wx, y_root - wy)

    def drag_move(self, x_root: int, y_root: int) -> None:
        if self.drag:
            self.ui_move(x_root - self.drag[0], y_root - self.drag[1])

    def drag_end(self, x_root: int, y_root: int) -> None:
        if self.drag:
            x, y = x_root - self.drag[0], y_root - self.drag[1] - self.offset
            self.drag = None
            self.base_xy = (x, y)
            self.config.position = f"{x},{y}"
            self.emit({"ev": "moved", "x": x, "y": y})

    def set_option(self, **changes) -> None:
        self.emit({"ev": "set", "changes": changes})

    def menu_items(self) -> list:
        """Menu discreto do botão direito: (rótulo, ação) | ("-", None) | (rótulo, [itens])."""
        items = [("Ocultar avatar", lambda: self.emit({"ev": "hide"}))]
        items.append(("Tamanho", [(f"{p}%", lambda p=p: self.set_option(scale=p / 100))
                                  for p in (50, 75, 100, 125, 150, 200)]))
        items.append(("Opacidade", [(f"{p}%", lambda p=p: self.set_option(opacity=p / 100))
                                    for p in (100, 85, 70, 50)]))
        items.append(("Posição", [(n.replace("-", " "), lambda n=n: self.set_option(position=n))
                                  for n in POSITIONS]))
        items.append(("Imagens", [(("• " if n == self.config.assets else "   ") + n,
                                   lambda n=n: self.set_option(assets=n))
                                  for n in (self.available_sets or ["placeholder"])]))
        items.append(("-", None))
        for label, key in (("Animações", "animations"), ("Piscar", "blink"),
                           ("Animar a fala", "talk_animation"), ("Sempre visível", "always_on_top"),
                           ("Modo silencioso", "quiet")):
            value = bool(getattr(self.config, key))
            items.append((("✓ " if value else "   ") + label,
                          lambda k=key, v=value: self.set_option(**{k: not v})))
        items.append(("-", None))
        items.append(("Desativar avatar", lambda: self.emit({"ev": "disable"})))
        return items

    def open_menu(self, x_root: int, y_root: int) -> None:
        self.ui_menu(self.menu_items(), x_root, y_root)

    # -- ciclo de vida --
    def quit(self) -> None:
        if self.closed:
            return
        self.closed = True
        self.cancel_all()
        try:
            self.ui_destroy()
        except Exception:
            pass

    def ready_message(self) -> dict:
        w, h = self.ui_screen()
        return {"ev": "ready", "backend": self.backend, "screen": [w, h], "problem": self.problem}
