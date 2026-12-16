"""Ventana de escritorio de SDRevive: la interfaz web (recuperador/web/estatico) dentro de
una ventana nativa de Windows (pywebview + WebView2). La lógica es la de siempre, en Python.

    python -m recuperador.web.app            la app
    RECUPERADOR_DEV=1 ...                    usa el servidor de desarrollo de interfaz/ (npm run dev)
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

from . import navegacion
from .puente import Api

ESTATICO = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[2])) / "recuperador" / "web" / "estatico" \
    if getattr(sys, "frozen", False) else Path(__file__).resolve().parent / "estatico"
FONDO = {"claro": "#f3f2f8", "oscuro": "#12101f"}   # = --fondo de la interfaz


def _registrar_soltar(ventana, api: Api) -> None:
    """Archivos soltados desde el Explorador: el navegador no da la ruta completa, pywebview sí."""
    from webview.dom import DOMEventHandler

    def al_soltar(e) -> None:
        archivos = (e.get("dataTransfer") or {}).get("files") or []
        rutas = [f.get("pywebviewFullPath") for f in archivos if f.get("pywebviewFullPath")]
        if rutas:
            api._avisar({"trabajo": "", "tipo": "soltar", "rutas": rutas})

    ventana.dom.document.events.drop += DOMEventHandler(al_soltar, prevent_default=True, stop_propagation=True)


def barra_titulo(oscura: bool, titulo: str = "SDRevive") -> None:
    """Barra de título clara u oscura (Windows 10 2004+ / 11), a juego con el tema de la interfaz."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        hwnd = ctypes.windll.user32.FindWindowW(None, titulo)
        si = ctypes.c_int(1 if oscura else 0)
        for atributo in (20, 19):       # DWMWA_USE_IMMERSIVE_DARK_MODE (y su número viejo)
            if ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, atributo, ctypes.byref(si), ctypes.sizeof(si)) == 0:
                break
        # DWMWA_CAPTION_COLOR (0x00BBGGRR, Windows 11): el fondo de la interfaz
        color = ctypes.c_int(0x001F1012 if oscura else 0x00F8F2F3)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(color), ctypes.sizeof(color))
    except Exception:           # noqa: BLE001 - es solo estética
        pass


def al_cerrar(api: Api) -> bool:
    """Al pulsar la X. Con un trabajo en curso no se cierra a ciegas: la interfaz pregunta primero
    (un rescate de horas o un formateo no se cortan por un clic). Devuelve False para no cerrar."""
    if api.ocupado() and not api._cerrar_ya:
        api._avisar({"trabajo": "", "tipo": "cerrar"})
        return False
    api.cancelar()              # que ningún trabajo quede escribiendo a medias
    return True


def modo_desarrollo() -> bool:
    """Interfaz desde el servidor de Vite y herramientas de desarrollo. Nunca en el ejecutable:
    la variable la puede poner cualquier programa del usuario, y la app corre como administrador."""
    return os.environ.get("RECUPERADOR_DEV") == "1" and not getattr(sys, "frozen", False)


def crear(prueba=None):
    """Crea la ventana. `prueba(ventana)` corre al cargar (lo usan las pruebas automáticas)."""
    import webview
    api = Api()
    dev = modo_desarrollo()
    url = "http://localhost:5173" if dev else str(ESTATICO / "index.html")
    if not dev and not (ESTATICO / "index.html").is_file():
        raise FileNotFoundError(f"Falta la interfaz compilada en {ESTATICO}. Compílala con: npm --prefix interfaz run build")
    tema = "oscuro" if api._leer_ajustes().get("tema") == "oscuro" else "claro"
    navegacion.aplicar_ajustes(webview)       # ni navegador del sistema, ni descargas
    ventana = webview.create_window("SDRevive", url, js_api=api, width=1360, height=860, min_size=(1100, 700),
                                    background_color=FONDO[tema], text_select=False, zoomable=True)
    api._poner_ventana(ventana)
    navegacion.proteger(ventana)              # la ventana no sale de la interfaz ni abre otras

    def al_cargar() -> None:
        barra_titulo(tema == "oscuro")
        try:
            _registrar_soltar(ventana, api)
        except Exception:       # noqa: BLE001 - sin soltar archivos la app sigue sirviendo
            pass
        if prueba is not None:
            prueba(ventana)

    ventana.events.loaded += al_cargar

    ventana.events.closing += lambda: al_cerrar(api)
    return ventana


def main() -> int:
    import webview
    crear()
    webview.start(gui="edgechromium", debug=modo_desarrollo(),
                  private_mode=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
