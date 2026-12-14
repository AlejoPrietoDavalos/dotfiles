#!/usr/bin/env python3
"""Baja la barra eww para que las ventanas en fullscreen la tapen.

bspwm no administra las ventanas `dock`, así que la barra queda arriba de todo, incluso de
un video en fullscreen. Acá se la apila justo ENCIMA de las ventanas root de bspwm y debajo
de todas las demás. Es lo mismo que hace `wm-restack = bspwm` en polybar; eww no lo trae.

No alcanza con mandarla al fondo: las root de bspwm (una por monitor) son invisibles pero
reciben input, y se comerían los clicks de la barra.

Usa libX11 por ctypes para no sumar dependencias (`xdo`, `python-xlib`).

Uso: restack_bar.py [cantidad de barras a esperar]
"""

import ctypes as c
import sys
import time

TIMEOUT_S = 10.0
POLL_S = 0.1
CW_SIBLING, CW_STACK_MODE, ABOVE = 1 << 5, 1 << 6, 0

Window = c.c_ulong


class ClassHint(c.Structure):
    # void* y no char*: hay que conservar el puntero original para XFree.
    _fields_ = [("name", c.c_void_p), ("cls", c.c_void_p)]


class WindowChanges(c.Structure):
    _fields_ = [
        ("x", c.c_int),
        ("y", c.c_int),
        ("width", c.c_int),
        ("height", c.c_int),
        ("border_width", c.c_int),
        ("sibling", Window),
        ("stack_mode", c.c_int),
    ]


ErrorHandler = c.CFUNCTYPE(c.c_int, c.c_void_p, c.c_void_p)


@ErrorHandler
def ignore_error(_display, _event):
    """Una ventana puede cerrarse mientras se la consulta; por default Xlib aborta."""
    return 0


x11 = c.CDLL("libX11.so.6")
x11.XOpenDisplay.argtypes = [c.c_char_p]
x11.XOpenDisplay.restype = c.c_void_p
x11.XDefaultRootWindow.argtypes = [c.c_void_p]
x11.XDefaultRootWindow.restype = Window
x11.XSetErrorHandler.argtypes = [ErrorHandler]
x11.XSetErrorHandler.restype = c.c_void_p
x11.XFree.argtypes = [c.c_void_p]
x11.XSync.argtypes = [c.c_void_p, c.c_int]
x11.XCloseDisplay.argtypes = [c.c_void_p]
x11.XFetchName.argtypes = [c.c_void_p, Window, c.POINTER(c.c_void_p)]
x11.XGetClassHint.argtypes = [c.c_void_p, Window, c.POINTER(ClassHint)]
x11.XConfigureWindow.argtypes = [c.c_void_p, Window, c.c_uint, c.POINTER(WindowChanges)]
x11.XQueryTree.argtypes = [
    c.c_void_p,
    Window,
    c.POINTER(Window),
    c.POINTER(Window),
    c.POINTER(c.POINTER(Window)),
    c.POINTER(c.c_uint),
]


def stacking(display) -> list[int]:
    """Ventanas de primer nivel, de abajo hacia arriba."""
    root, parent = Window(), Window()
    children, count = c.POINTER(Window)(), c.c_uint()
    x11.XQueryTree(
        display,
        x11.XDefaultRootWindow(display),
        c.byref(root),
        c.byref(parent),
        c.byref(children),
        c.byref(count),
    )
    windows = [children[i] for i in range(count.value)]
    if children:
        x11.XFree(children)
    return windows


def wm_class(display, window: int) -> tuple[str, str]:
    hint = ClassHint()
    if not x11.XGetClassHint(display, window, c.byref(hint)):
        return "", ""
    values = []
    for pointer in (hint.name, hint.cls):
        values.append(c.string_at(pointer).decode(errors="replace") if pointer else "")
        if pointer:
            x11.XFree(pointer)
    return values[0], values[1]


def wm_name(display, window: int) -> str:
    pointer = c.c_void_p()
    if not x11.XFetchName(display, window, c.byref(pointer)) or not pointer:
        return ""
    value = c.string_at(pointer).decode(errors="replace")
    x11.XFree(pointer)
    return value


def find(display) -> tuple[list[int], list[int]]:
    """(roots de bspwm, barras eww), de abajo hacia arriba."""
    roots, bars = [], []
    for window in stacking(display):
        name, cls = wm_class(display, window)
        if cls == "Bspwm" and name == "root":
            roots.append(window)
        # GTK crea además una ventana auxiliar "eww" que no es una barra.
        elif cls == "Eww" and wm_name(display, window).startswith("Eww - "):
            bars.append(window)
    return roots, bars


def main() -> int:
    expected = int(sys.argv[1]) if len(sys.argv) > 1 else 1
    display = x11.XOpenDisplay(None)
    if not display:
        print("restack_bar: no se pudo abrir el display", file=sys.stderr)
        return 1
    x11.XSetErrorHandler(ignore_error)

    # `eww open` puede volver antes de que la ventana esté creada.
    deadline = time.monotonic() + TIMEOUT_S
    roots, bars = find(display)
    while len(bars) < expected and time.monotonic() < deadline:
        time.sleep(POLL_S)
        roots, bars = find(display)

    if roots:
        for bar in bars:
            changes = WindowChanges(sibling=roots[-1], stack_mode=ABOVE)
            x11.XConfigureWindow(display, bar, CW_SIBLING | CW_STACK_MODE, c.byref(changes))
        x11.XSync(display, 0)
    x11.XCloseDisplay(display)

    if not roots or len(bars) < expected:
        print(
            f"restack_bar: {len(roots)} roots de bspwm, {len(bars)}/{expected} barras",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
