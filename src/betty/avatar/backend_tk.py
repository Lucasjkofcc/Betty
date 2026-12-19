"""Renderizador PNGTuber em Tk (``python -m betty.avatar.backend_tk``).

Usado no **Windows** e como alternativa no Linux quando não há GTK3
(python3-gi) no sistema. Tk já vem com o Python, sem dependência nova.

Transparência:
- Windows: ``-transparentcolor`` com uma cor-chave: o fundo some e os
  cliques nas áreas transparentes passam para a janela de baixo. Com Pillow,
  as bordas semitransparentes são compostas sobre uma cor neutra antes.
- Linux/X11 sem compositor Wayland: máscara XShape (ctypes) recorta a janela.
- Linux sob XWayland (COSMIC, GNOME Wayland...): o compositor não respeita o
  recorte XShape e pinta o resto de cinza/preto; por isso no Linux o backend
  preferido é o GTK (``backend_gtk``). Aqui a janela fica retangular.
"""

from __future__ import annotations

import base64
import io
import os
import sys
from collections import OrderedDict

from .animacao import AvatarCore

KEY_COLOR = "#ff00fe"         # cor-chave do Windows (não aparece nas imagens)
MATTE = (40, 36, 58)          # cor sob as bordas semitransparentes no Windows
BACKGROUND = "#28243a"
CACHE_FRAMES = 16
_REVERSE = bytes(int(f"{i:08b}"[::-1], 2) for i in range(256))


def pack_mask(alpha_rows, width: int, threshold: int = 128) -> bytes:
    """Bitmap XBM (LSB primeiro, linhas completadas até o byte) a partir do alfa."""
    out = bytearray()
    for row in alpha_rows:
        byte, bit = 0, 0
        for x in range(width):
            if row[x] >= threshold:
                byte |= 1 << bit
            bit += 1
            if bit == 8:
                out.append(byte)
                byte, bit = 0, 0
        if bit:
            out.append(byte)
    return bytes(out)


def msb_to_lsb(data: bytes) -> bytes:
    """Bits de ``Image.convert('1').tobytes()`` (MSB) para a ordem do X (LSB)."""
    return data.translate(_REVERSE)


def under_xwayland(environ=None) -> bool:
    env = os.environ if environ is None else environ
    return bool(env.get("WAYLAND_DISPLAY")) or env.get("XDG_SESSION_TYPE") == "wayland"


class XShape:
    """Recorte da janela (desenho e cliques) com a extensão XShape do X11."""

    def __init__(self):
        import ctypes
        import ctypes.util

        x11 = ctypes.CDLL(ctypes.util.find_library("X11") or "libX11.so.6")
        xext = ctypes.CDLL(ctypes.util.find_library("Xext") or "libXext.so.6")
        x11.XOpenDisplay.restype = ctypes.c_void_p
        x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
        x11.XCreateBitmapFromData.restype = ctypes.c_ulong
        x11.XCreateBitmapFromData.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_char_p,
                                              ctypes.c_uint, ctypes.c_uint]
        x11.XFreePixmap.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        x11.XFlush.argtypes = [ctypes.c_void_p]
        x11.XCloseDisplay.argtypes = [ctypes.c_void_p]
        xext.XShapeQueryExtension.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_int),
                                              ctypes.POINTER(ctypes.c_int)]
        xext.XShapeCombineMask.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int,
                                           ctypes.c_int, ctypes.c_int, ctypes.c_ulong, ctypes.c_int]
        # Um erro do X (janela sumiu, etc.) não pode encerrar o processo.
        handler_type = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)
        self._handler = handler_type(lambda display, event: 0)
        x11.XSetErrorHandler(self._handler)
        self.x11, self.xext = x11, xext
        self.display = x11.XOpenDisplay(None)
        if not self.display:
            raise OSError("não consegui abrir o display X")
        event, error = ctypes.c_int(), ctypes.c_int()
        if not xext.XShapeQueryExtension(self.display, ctypes.byref(event), ctypes.byref(error)):
            raise OSError("o servidor X não tem a extensão XShape")

    def apply(self, window: int, width: int, height: int, bits: bytes) -> None:
        pixmap = self.x11.XCreateBitmapFromData(self.display, window, bits, width, height)
        try:
            for kind in (0, 2):  # ShapeBounding (desenho) e ShapeInput (cliques)
                self.xext.XShapeCombineMask(self.display, window, kind, 0, 0, pixmap, 0)
        finally:
            self.x11.XFreePixmap(self.display, pixmap)
            self.x11.XFlush(self.display)

    def close(self) -> None:
        if self.display:
            self.x11.XCloseDisplay(self.display)
            self.display = None


class TkAvatar(AvatarCore):
    def __init__(self, tk_module, out=sys.stdout):
        self.tk = tk_module
        self.windows = sys.platform.startswith("win")
        self.root = tk_module.Tk(className="BettyAvatar")
        self.root.withdraw()
        self.root.title("Betty")
        self.root.overrideredirect(True)
        if self.windows:
            self.root.attributes("-transparentcolor", KEY_COLOR)
            try:
                self.root.attributes("-toolwindow", True)  # fora da barra de tarefas
            except tk_module.TclError:
                pass
        self.canvas = tk_module.Canvas(self.root, highlightthickness=0, bd=0, takefocus=0,
                                       bg=KEY_COLOR if self.windows else BACKGROUND)
        self.canvas.pack()
        self.root.configure(bg=KEY_COLOR if self.windows else BACKGROUND)
        self.image_item = self.canvas.create_image(0, 0, anchor="nw")
        self.shape = None
        self.cache: OrderedDict = OrderedDict()
        self.bits = None
        self.applied_shape = None
        try:
            from PIL import Image  # opcional: escala suave, bordas e máscara rápida

            self.pil = Image
        except ImportError:
            self.pil = None
        super().__init__(out)
        if self.windows:
            self.backend = "tk-windows"
        else:
            try:
                self.shape = XShape()
            except (OSError, AttributeError) as error:
                self.problem = f"sem recorte da janela: {error}"
            if under_xwayland():
                self.problem = ("sessão Wayland: sem GTK3 (python3-gi) a janela fica retangular; "
                                "instale python3-gi para transparência real")
            self.backend = "tk-x11-shape" if self.shape and not under_xwayland() else "tk-x11-retangulo"
        self.root.bind("<ButtonPress-1>", lambda e: self.drag_start(e.x_root, e.y_root))
        self.root.bind("<B1-Motion>", lambda e: self.drag_move(e.x_root, e.y_root))
        self.root.bind("<ButtonRelease-1>", lambda e: self.drag_end(e.x_root, e.y_root))
        self.root.bind("<Button-3>", lambda e: self.open_menu(e.x_root, e.y_root))
        self.root.bind("<Map>", lambda _e: self._reshape())

    # -- ganchos --
    def ui_after(self, ms, callback):
        return self.root.after(ms, callback)

    def ui_cancel(self, handle):
        self.root.after_cancel(handle)

    def ui_move(self, x, y):
        self.root.geometry(f"+{int(x)}+{int(y)}")

    def ui_show(self):
        self.root.deiconify()

    def ui_hide(self):
        self.root.withdraw()

    def ui_screen(self):
        return self.root.winfo_screenwidth(), self.root.winfo_screenheight()

    def ui_opacity(self, value):
        try:
            self.root.attributes("-alpha", value)
        except self.tk.TclError:
            pass

    def ui_topmost(self, on):
        try:
            self.root.attributes("-topmost", bool(on))
        except self.tk.TclError:
            pass

    def ui_raise(self):
        self.root.lift()

    def ui_window_xy(self):
        return self.root.winfo_x(), self.root.winfo_y()

    def ui_clear_cache(self):
        self.cache.clear()

    def ui_menu(self, items, x, y):
        menu = self._build_menu(self.root, items)
        try:
            menu.tk_popup(x, y)
        finally:
            menu.grab_release()

    def _build_menu(self, parent, items):
        menu = self.tk.Menu(parent, tearoff=0)
        for label, action in items:
            if label == "-":
                menu.add_separator()
            elif isinstance(action, list):
                menu.add_cascade(label=label, menu=self._build_menu(menu, action))
            else:
                menu.add_command(label=label, command=action)
        return menu

    def ui_destroy(self):
        if self.shape is not None:
            self.shape.close()
            self.shape = None
        try:
            self.root.destroy()
        except self.tk.TclError:
            pass

    def ui_draw(self, path):
        photo, bits, w, h = self._load(path)
        self.canvas.configure(width=w, height=h)
        self.canvas.itemconfigure(self.image_item, image=photo)
        self.bits = bits
        self._reshape()
        return w, h

    # -- imagens --
    def _load(self, path):
        key = (str(path), self.config.scale)
        if key in self.cache:
            self.cache.move_to_end(key)
            return self.cache[key]
        scale = self.config.scale
        if self.pil is not None:
            image = self.pil.open(path).convert("RGBA")
            if scale != 1.0:
                image = image.resize((max(1, round(image.width * scale)),
                                      max(1, round(image.height * scale))), self.pil.LANCZOS)
            mask = image.getchannel("A").point(lambda a: 255 if a >= 128 else 0).convert("1")
            bits = msb_to_lsb(mask.tobytes())
            if self.windows:  # bordas sobre cor neutra; o resto vira a cor-chave
                matte = self.pil.new("RGBA", image.size, MATTE + (255,))
                image = self.pil.alpha_composite(matte, image)
                base = self.pil.new("RGBA", image.size, KEY_COLOR)
                base.paste(image, mask=mask)
                image = base
            buffer = io.BytesIO()
            image.convert("RGB" if self.windows else "RGBA").save(buffer, "PNG", compress_level=1)
            photo = self.tk.PhotoImage(data=base64.b64encode(buffer.getvalue()))
            frame = (photo, bits, image.width, image.height)
        else:
            photo = self.tk.PhotoImage(file=str(path))
            if scale >= 1.5:
                photo = photo.zoom(round(scale))
            elif scale <= 0.75:
                photo = photo.subsample(round(1 / scale))
            w, h = photo.width(), photo.height()
            bits = None
            if self.shape is not None:
                rows = ([0 if photo.transparency_get(x, y) else 255 for x in range(w)] for y in range(h))
                bits = pack_mask(rows, w)
            frame = (photo, bits, w, h)
        self.cache[key] = frame
        while len(self.cache) > CACHE_FRAMES:
            self.cache.popitem(last=False)
        return frame

    def _reshape(self) -> None:
        """Recorte XShape (só X11; usa a janela interna, ``wm_frame()`` pode vir 0)."""
        if self.shape is None or self.bits is None or under_xwayland():
            return
        key = (self.size, self.bits)
        if key == self.applied_shape and self.root.winfo_ismapped():
            return
        try:
            self.root.update_idletasks()
            w = self.canvas.winfo_reqwidth()
            h = self.canvas.winfo_reqheight()
            self.shape.apply(int(self.root.winfo_id()), w, h, self.bits)
            self.applied_shape = key
        except (OSError, ValueError, self.tk.TclError):
            pass

    # -- stdin --
    def listen(self, stream=sys.stdin) -> None:
        if os.name == "posix":
            fd = stream.fileno()

            def readable(*_):
                try:
                    data = os.read(fd, 65536)
                except OSError:
                    data = b""
                if not self.feed(data):
                    try:
                        self.root.tk.deletefilehandler(stream)
                    except Exception:
                        pass

            self.root.tk.createfilehandler(stream, self.tk.READABLE, readable)
            return
        # Windows: sem createfilehandler; leitura numa thread + fila consultada pelo Tk.
        import queue
        import threading

        inbox: queue.Queue = queue.Queue()

        def reader():
            for line in stream:
                inbox.put(line)
            inbox.put("")

        threading.Thread(target=reader, daemon=True).start()

        def poll():
            while True:
                try:
                    line = inbox.get_nowait()
                except queue.Empty:
                    break
                if not self.handle_line(line):
                    return
            # mais devagar quando oculto e parado: nada para responder com pressa
            self.root.after(60 if self.visible else 200, poll)

        poll()


def main() -> int:
    from . import protocolo

    try:
        import tkinter
    except ImportError as error:
        print(protocolo.encode({"ev": "error", "message": f"Tkinter indisponível: {error}"}), end="",
              flush=True)
        return 1
    try:
        window = TkAvatar(tkinter)
    except tkinter.TclError as error:
        print(protocolo.encode({"ev": "error", "message": f"sem ambiente gráfico: {error}"}), end="",
              flush=True)
        return 1
    window.listen()
    window.emit(window.ready_message())
    window.root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
