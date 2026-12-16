"""La ventana nunca sale de su propia interfaz.

La política de contenido (interfaz/vite.config.ts) no frena una navegación de la página entera
(`location.href = "https://…"`, un enlace, `target=_blank`, `window.open`, soltar un enlace o un
archivo fuera de las zonas de soltar). Aquí se frena en WebView2, antes de que salga petición
alguna: NavigationStarting se cancela si el destino no es la propia interfaz, y las ventanas
nuevas se niegan sin abrir nada (ni dentro ni en el navegador del sistema).
"""
from __future__ import annotations

import logging
import os
from urllib.parse import urlsplit
from urllib.request import url2pathname

registro = logging.getLogger(__name__)

# El servidor local de pywebview (y el de Vite en modo desarrollo) solo escucha en el equipo
LOCALES = {"127.0.0.1", "localhost", "::1"}

# Ajustes de pywebview: nada se abre en el navegador del sistema, nada se descarga y las
# páginas file:// no leen otros archivos (la interfaz se sirve por http://127.0.0.1)
AJUSTES = {
    "OPEN_EXTERNAL_LINKS_IN_BROWSER": False,
    "ALLOW_DOWNLOADS": False,
    "ALLOW_FILE_URLS": False,
}


def _origen(partes) -> tuple[str, str, int | None] | None:
    try:
        return partes.scheme.lower(), (partes.hostname or "").lower(), partes.port
    except ValueError:          # puerto no numérico o fuera de rango
        return None


def _ruta_local(partes) -> str:
    """Ruta de un file:// (con equipo de red si lo trae), normalizada: sin «..» ni mayúsculas."""
    ruta = f"//{partes.netloc}{partes.path}" if partes.netloc else partes.path
    return os.path.normcase(os.path.abspath(url2pathname(ruta)))


def navegacion_permitida(url: str, inicio: str) -> bool:
    """¿Puede la ventana ir a `url`? Solo si es la propia interfaz, la de `inicio`:
    - inicio http(s) local: mismo esquema, equipo y puerto, y el equipo es este (127.0.0.1…);
    - inicio file://: un archivo dentro de la carpeta de la interfaz.
    Todo lo demás (otros sitios, https://, javascript:, data:, blob:, about:, file:// fuera de la
    carpeta, direcciones mal formadas) se niega. Ante la duda, se niega."""
    if not url or not inicio:
        return False
    try:
        destino, base = urlsplit(str(url).strip()), urlsplit(str(inicio).strip())
    except ValueError:
        return False
    esquema = destino.scheme.lower()
    if esquema in ("http", "https"):
        a, b = _origen(destino), _origen(base)
        return a is not None and a == b and a[1] in LOCALES and not destino.username and not destino.password
    if esquema == "file" and base.scheme.lower() == "file":
        carpeta = os.path.dirname(_ruta_local(base))
        ruta = _ruta_local(destino)
        try:
            return os.path.commonpath([carpeta, ruta]) == carpeta
        except ValueError:      # otra unidad
            return False
    return False


def aplicar_ajustes(webview) -> None:
    """Ajustes de pywebview que cierran salidas. Se cambian en el mismo objeto (el motor lo leyó
    al importarse), nunca se reemplaza."""
    for clave, valor in AJUSTES.items():
        webview.settings[clave] = valor


def _negar_ventana(_, args) -> None:
    """Ninguna ventana nueva: ni dentro de la app ni en el navegador del sistema."""
    args.Handled = True


def _enganchar_webview2(ventana, inicio: str) -> bool:
    """Engancha WebView2 (motor edgechromium). Corre en before_show, antes de que el motor esté
    listo y antes de la primera navegación. Devuelve False si no es ese motor."""
    navegador = getattr(getattr(ventana, "native", None), "browser", None)
    control = getattr(navegador, "webview", None)
    if navegador is None or control is None or not hasattr(control, "NavigationStarting"):
        return False

    canceladas: set = set()

    def revisar(args) -> bool:
        """Cancela si el destino no es la interfaz. Devuelve True si canceló."""
        try:
            uri = str(args.Uri)
            if navegacion_permitida(uri, inicio):
                return False
            registro.warning("Navegación bloqueada: %s", uri[:200])
        except Exception:       # noqa: BLE001 - ante cualquier fallo, no se navega
            pass
        args.Cancel = True
        return True

    def al_navegar(_, args) -> None:
        if revisar(args):
            try:
                canceladas.add(int(args.NavigationId))
            except Exception:   # noqa: BLE001
                pass

    control.NavigationStarting += al_navegar

    # Una navegación cancelada también termina en NavigationCompleted, y pywebview ahí vuelve a
    # inyectar su puente (se pierden las llamadas en curso) y repite «loaded». La página no
    # cambió: ese aviso se calla; los demás pasan tal cual a pywebview.
    original = navegador.on_navigation_completed

    def al_completar(sender, args) -> None:
        try:
            if int(args.NavigationId) in canceladas:
                canceladas.discard(int(args.NavigationId))
                return
        except Exception:       # noqa: BLE001
            pass
        original(sender, args)

    control.NavigationCompleted -= original
    control.NavigationCompleted += al_completar

    # pywebview conecta NewWindowRequested a este método cuando el motor queda listo: se
    # cambia por uno que solo la niega (sin abrir el navegador ni cargarla aquí)
    navegador.on_new_window_request = _negar_ventana

    def al_iniciar(sender, args) -> None:
        if getattr(args, "IsSuccess", False) and sender.CoreWebView2 is not None:
            # marcos (frame-src ya es 'none')
            sender.CoreWebView2.FrameNavigationStarting += lambda _, a: revisar(a)

    control.CoreWebView2InitializationCompleted += al_iniciar
    return True


def proteger(ventana) -> None:
    """Pone la guarda a una ventana recién creada (antes de webview.start)."""
    def antes_de_mostrar() -> None:
        inicio = getattr(ventana, "real_url", None)
        try:
            if inicio and _enganchar_webview2(ventana, inicio):
                return
        except Exception:       # noqa: BLE001
            registro.exception("No se pudo enganchar WebView2; queda la guarda de pywebview")
        registro.warning("Guarda de navegación solo a nivel de pywebview")

    def al_cargar() -> None:
        # Respaldo (otro motor o fallo al enganchar): si la página dejó la interfaz, se vuelve
        inicio = getattr(ventana, "real_url", None)
        actual = ventana.get_current_url()
        if inicio and actual and not navegacion_permitida(actual, inicio):
            registro.warning("La ventana salió de la interfaz (%s); se vuelve", str(actual)[:200])
            ventana.load_url(inicio)

    ventana.events.before_show += antes_de_mostrar
    ventana.events.loaded += al_cargar
