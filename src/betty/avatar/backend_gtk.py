"""Renderizador PNGTuber em GTK3 (``python3 -m betty.avatar.backend_gtk``).

Backend preferido no Linux. Roda no Python do **sistema** (python3-gi,
presente no Pop!_OS/Ubuntu/Fedora com GNOME/COSMIC); o serviço escolhe o
interpretador sozinho (``renderer.choose_backend``), sem adicionar
dependência ao projeto.

- Transparência real por pixel (visual RGBA + cairo), com bordas suaves.
- Usa X11/XWayland (``GDK_BACKEND=x11``): no Wayland puro uma janela comum
  não pode escolher a posição nem ficar sempre por cima; via XWayland pode,
  em qualquer compositor (COSMIC, GNOME, KDE, wlroots), sem depender de um.
- Cliques nas áreas transparentes passam para baixo (região de entrada
  recortada pelo alfa da imagem).
- Janela "popup" (override-redirect): sem decoração, fora da barra de
  tarefas e sem roubar o foco.
"""

from __future__ import annotations

import os
import sys
from collections import OrderedDict

from .animacao import AvatarCore

CACHE_FRAMES = 16


class GtkAvatar(AvatarCore):
    backend = "gtk-x11-rgba"

    def __init__(self, gtk, gdk, glib, pixbuf, cairo, out=sys.stdout):
        self.Gtk, self.Gdk, self.GLib, self.Pixbuf, self.cairo = gtk, gdk, glib, pixbuf, cairo
        self.cache: OrderedDict = OrderedDict()
        self.pix = None
        win = gtk.Window(type=gtk.WindowType.POPUP)
        win.set_title("Betty")
        win.set_decorated(False)
        win.set_app_paintable(True)
        win.set_accept_focus(False)
        win.set_skip_taskbar_hint(True)
        win.set_skip_pager_hint(True)
        win.set_type_hint(gdk.WindowTypeHint.UTILITY)
        self.win = win
        super().__init__(out)
        screen = win.get_screen()
        visual = screen.get_rgba_visual()
        if visual is not None and screen.is_composited():
            win.set_visual(visual)
        else:
            self.backend = "gtk-x11-sem-compositor"
            self.problem = "sem compositor: o fundo transparente aparece preto"
        win.add_events(gdk.EventMask.BUTTON_PRESS_MASK | gdk.EventMask.BUTTON_RELEASE_MASK
                       | gdk.EventMask.POINTER_MOTION_MASK)
        win.connect("draw", self._draw)
        win.connect("button-press-event", self._press)
        win.connect("motion-notify-event", self._motion)
        win.connect("button-release-event", self._release)
        win.connect("realize", lambda *_: self._input_shape())
        self.menu = None

    # -- ganchos --
    def ui_after(self, ms, callback):
        return self.GLib.timeout_add(ms, callback)

    def ui_cancel(self, handle):
        self.GLib.source_remove(handle)

    def ui_move(self, x, y):
        self.win.move(int(x), int(y))

    def ui_show(self):
        self.win.show()
        self._input_shape()

    def ui_hide(self):
        self.win.hide()

    def ui_screen(self):
        screen = self.win.get_screen()
        display = screen.get_display()
        monitor = display.get_primary_monitor() or display.get_monitor(0)
        if monitor is not None:
            geometry = monitor.get_geometry()
            return geometry.x + geometry.width, geometry.y + geometry.height
        return 1920, 1080

    def ui_opacity(self, value):
        self.Gtk.Widget.set_opacity(self.win, float(value))

    def ui_topmost(self, on):
        self.win.set_keep_above(bool(on))

    def ui_raise(self):
        gdk_window = self.win.get_window()
        if gdk_window is not None:
            gdk_window.raise_()

    def ui_window_xy(self):
        return tuple(self.win.get_position())

    def ui_clear_cache(self):
        self.cache.clear()

    def ui_destroy(self):
        self.win.destroy()
        self.Gtk.main_quit()

    def ui_draw(self, path):
        pix, region = self._load(path)
        self.pix, self.region = pix, region
        w, h = pix.get_width(), pix.get_height()
        self.win.resize(w, h)
        self._input_shape()
        self.win.queue_draw()
        return w, h

    def ui_menu(self, items, x, y):
        self.menu = self._build_menu(items)
        self.menu.show_all()
        self.menu.popup_at_pointer(None)

    def _build_menu(self, items):
        menu = self.Gtk.Menu()
        for label, action in items:
            if label == "-":
                menu.append(self.Gtk.SeparatorMenuItem())
                continue
            item = self.Gtk.MenuItem(label=label)
            if isinstance(action, list):
                item.set_submenu(self._build_menu(action))
            else:
                item.connect("activate", lambda _i, a=action: a())
            menu.append(item)
        return menu

    # -- imagens --
    def _load(self, path):
        key = (str(path), self.config.scale)
        if key in self.cache:
            self.cache.move_to_end(key)
            return self.cache[key]
        pix = self.Pixbuf.Pixbuf.new_from_file(str(path))
        scale = self.config.scale
        if scale != 1.0:
            pix = pix.scale_simple(max(1, round(pix.get_width() * scale)),
                                   max(1, round(pix.get_height() * scale)),
                                   self.Pixbuf.InterpType.BILINEAR)
        surface = self.cairo.ImageSurface(self.cairo.FORMAT_ARGB32, pix.get_width(), pix.get_height())
        cr = self.cairo.Context(surface)
        self.Gdk.cairo_set_source_pixbuf(cr, pix, 0, 0)
        cr.paint()
        region = self.Gdk.cairo_region_create_from_surface(surface)  # pixels não transparentes
        frame = (pix, region)
        self.cache[key] = frame
        while len(self.cache) > CACHE_FRAMES:
            self.cache.popitem(last=False)
        return frame

    def _input_shape(self):
        region = getattr(self, "region", None)
        if region is not None and self.win.get_realized():
            self.win.input_shape_combine_region(region)

    def _draw(self, _widget, cr):
        cr.set_operator(self.cairo.OPERATOR_SOURCE)
        cr.set_source_rgba(0, 0, 0, 0)
        cr.paint()
        if self.pix is not None:
            cr.set_operator(self.cairo.OPERATOR_OVER)
            self.Gdk.cairo_set_source_pixbuf(cr, self.pix, 0, 0)
            cr.paint()
        return False

    # -- mouse --
    def _press(self, _w, event):
        if event.button == 1:
            self.drag_start(int(event.x_root), int(event.y_root))
        elif event.button == 3:
            self.open_menu(int(event.x_root), int(event.y_root))
        return True

    def _motion(self, _w, event):
        self.drag_move(int(event.x_root), int(event.y_root))
        return True

    def _release(self, _w, event):
        if event.button == 1:
            self.drag_end(int(event.x_root), int(event.y_root))
        return True

    # -- stdin --
    def listen(self, stream=sys.stdin) -> None:
        GLib = self.GLib

        fd = stream.fileno()

        def readable(_fd, condition):
            try:
                data = os.read(fd, 65536) if condition & GLib.IO_IN else b""
            except OSError:
                data = b""
            return self.feed(data)

        GLib.io_add_watch(fd, GLib.PRIORITY_DEFAULT,
                          GLib.IO_IN | GLib.IO_HUP | GLib.IO_ERR, readable)


def main() -> int:
    from . import protocolo

    # Posição e "sempre por cima" só via X11/XWayland (o Wayland puro não deixa).
    os.environ["GDK_BACKEND"] = "x11"
    try:
        import gi

        gi.require_version("Gtk", "3.0")
        gi.require_version("Gdk", "3.0")
        gi.require_version("GdkPixbuf", "2.0")
        import cairo
        from gi.repository import Gdk, GdkPixbuf, GLib, Gtk
    except (ImportError, ValueError) as error:
        print(protocolo.encode({"ev": "error", "message": f"GTK3 indisponível: {error}"}), end="",
              flush=True)
        return 1
    if not Gtk.init_check(sys.argv)[0]:
        print(protocolo.encode({"ev": "error", "message": "sem ambiente gráfico para o GTK"}), end="",
              flush=True)
        return 1
    GLib.set_prgname("betty-avatar")
    window = GtkAvatar(Gtk, Gdk, GLib, GdkPixbuf, cairo)
    window.listen()
    window.emit(window.ready_message())
    Gtk.main()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
