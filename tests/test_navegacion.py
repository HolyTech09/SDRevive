"""La ventana no sale de su interfaz: qué destinos se aceptan y que la guarda se pone al crearla."""
from __future__ import annotations

from pathlib import Path

import pytest

from recuperador.web import navegacion, puente
from recuperador.web.navegacion import navegacion_permitida

RAIZ = Path(__file__).resolve().parents[1]
INICIO = "http://127.0.0.1:52741/index.html"
ESTATICO = RAIZ / "recuperador" / "web" / "estatico"
INICIO_ARCHIVO = (ESTATICO / "index.html").as_uri()


@pytest.mark.parametrize("url", [
    INICIO,
    "http://127.0.0.1:52741/",
    "http://127.0.0.1:52741/index.html#/recuperar",
    "http://127.0.0.1:52741/assets/index-abc.js?v=1",
    "HTTP://127.0.0.1:52741/index.html",
])
def test_la_propia_interfaz_se_permite(url):
    assert navegacion_permitida(url, INICIO)


@pytest.mark.parametrize("url", [
    "https://example.com/",
    "http://example.com/",
    "https://127.0.0.1:52741/index.html",          # otro esquema
    "http://127.0.0.1:52742/index.html",           # otro puerto
    "http://127.0.0.1/index.html",                 # sin puerto
    "http://localhost:52741/index.html",           # otro nombre de equipo
    "http://127.0.0.1.example.com:52741/",
    "http://usuario:clave@127.0.0.1:52741/",
    "http://127.0.0.1:99999/",                     # puerto imposible
    "javascript:alert(1)",
    "data:text/html,<h1>hola</h1>",
    "blob:http://127.0.0.1:52741/abc",
    "about:blank",
    "file:///C:/Windows/win.ini",
    "ms-settings:privacy",
    "",
    "   ",
])
def test_lo_demas_se_niega(url):
    assert not navegacion_permitida(url, INICIO)


def test_un_inicio_que_no_es_local_no_abre_nada():
    """Aunque alguien cambiara la dirección de inicio, una web externa nunca es «la interfaz»."""
    assert not navegacion_permitida("https://example.com/a", "https://example.com/")
    assert not navegacion_permitida(INICIO, "")


def test_modo_desarrollo_solo_su_servidor():
    dev = "http://localhost:5173"
    assert navegacion_permitida("http://localhost:5173/src/main.tsx", dev)
    assert not navegacion_permitida("http://localhost:5174/", dev)
    assert not navegacion_permitida("https://example.com/", dev)


def test_inicio_archivo_solo_dentro_de_la_carpeta():
    assert navegacion_permitida(INICIO_ARCHIVO, INICIO_ARCHIVO)
    assert navegacion_permitida((ESTATICO / "assets" / "a.js").as_uri(), INICIO_ARCHIVO)
    assert not navegacion_permitida((ESTATICO.parent / "puente.py").as_uri(), INICIO_ARCHIVO)
    assert not navegacion_permitida(INICIO_ARCHIVO.replace("/index.html", "/../puente.py"), INICIO_ARCHIVO)
    assert not navegacion_permitida(INICIO_ARCHIVO.replace("/index.html", "/..%2Fpuente.py"), INICIO_ARCHIVO)
    assert not navegacion_permitida("file:///C:/Windows/win.ini", INICIO_ARCHIVO)
    assert not navegacion_permitida("file://servidor/compartido/x.html", INICIO_ARCHIVO)
    assert not navegacion_permitida("https://example.com/", INICIO_ARCHIVO)


class _Evento:
    def __init__(self):
        self.funciones = []

    def __iadd__(self, f):
        self.funciones.append(f)
        return self

    def __isub__(self, f):
        self.funciones.remove(f)
        return self

    def __call__(self, *a):
        for f in self.funciones:
            f(*a)


class _Args:
    def __init__(self, uri, id_=1):
        self.Uri, self.Cancel, self.Handled, self.NavigationId = uri, False, False, id_


class _Control:
    """El WebView2 de WinForms, lo justo: sus eventos."""
    def __init__(self):
        self.NavigationStarting = _Evento()
        self.NavigationCompleted = _Evento()
        self.CoreWebView2InitializationCompleted = _Evento()
        self.CoreWebView2 = None


class _Navegador:
    def __init__(self):
        self.webview = _Control()
        self.completadas = []
        self.webview.NavigationCompleted += self.on_navigation_completed

    def on_navigation_completed(self, sender, args):    # pywebview: reinyecta y avisa «loaded»
        self.completadas.append(args.NavigationId)

    def on_new_window_request(self, sender, args):      # lo que hace pywebview: abrir fuera
        raise AssertionError("pywebview iba a abrir la ventana nueva")


class _Ventana:
    def __init__(self):
        class events:
            loaded, closing, before_show = _Evento(), _Evento(), _Evento()
        self.events = events
        self.native = type("Form", (), {"browser": _Navegador()})()
        self.real_url = INICIO
        self.actual = INICIO
        self.cargadas = []

    def get_current_url(self):
        return self.actual

    def load_url(self, url):
        self.cargadas.append(url)


def test_al_crear_la_ventana_se_aplica_la_guarda(tmp_path, monkeypatch):
    import webview
    from recuperador.web import app
    monkeypatch.setattr(puente, "AJUSTES", tmp_path / "ajustes.json")
    monkeypatch.setattr(app, "ESTATICO", ESTATICO)
    for clave in navegacion.AJUSTES:                    # se restauran al terminar
        monkeypatch.setitem(webview.settings, clave, not navegacion.AJUSTES[clave])
    hechas = []
    monkeypatch.setattr(webview, "create_window", lambda *a, **k: hechas.append(_Ventana()) or hechas[-1])
    monkeypatch.setattr(webview, "start", lambda *a, **k: hechas[-1].events.before_show())

    assert app.main() == 0
    assert webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] is False
    assert webview.settings["ALLOW_DOWNLOADS"] is False and webview.settings["ALLOW_FILE_URLS"] is False

    v = hechas[-1]
    control = v.native.browser.webview
    assert control.NavigationStarting.funciones, "no se enganchó NavigationStarting"
    fuera, propia = _Args("https://example.com/", 7), _Args(INICIO + "#/tarjeta", 8)
    control.NavigationStarting(control, fuera)
    control.NavigationStarting(control, propia)
    assert fuera.Cancel is True and propia.Cancel is False
    # la cancelada no vuelve a avisar a pywebview (no reinyecta el puente); la propia sí, una vez
    control.NavigationCompleted(control, fuera)
    control.NavigationCompleted(control, propia)
    assert v.native.browser.completadas == [8]

    # ventana nueva (window.open, target=_blank): se niega y no se abre nada
    nueva = _Args("https://example.com/")
    v.native.browser.on_new_window_request(None, nueva)
    assert nueva.Handled is True

    # los marcos también pasan por la guarda cuando el motor queda listo
    core = type("Core", (), {"FrameNavigationStarting": _Evento()})()
    control.CoreWebView2 = core
    control.CoreWebView2InitializationCompleted(control, type("A", (), {"IsSuccess": True})())
    marco = _Args("https://example.com/")
    core.FrameNavigationStarting(core, marco)
    assert marco.Cancel is True


def test_un_fallo_en_la_guarda_cancela(monkeypatch):
    v = _Ventana()
    navegacion.proteger(v)
    v.events.before_show()
    monkeypatch.setattr(navegacion, "navegacion_permitida", lambda *a: 1 / 0)
    args = _Args(INICIO)
    v.native.browser.webview.NavigationStarting(None, args)
    assert args.Cancel is True


def test_respaldo_sin_webview2_vuelve_a_la_interfaz():
    """Otro motor (sin NavigationStarting): si la página salió, al cargar se vuelve al inicio."""
    v = _Ventana()
    v.native = None
    navegacion.proteger(v)
    v.events.before_show()
    v.events.loaded()
    assert v.cargadas == []
    v.actual = "https://example.com/"
    v.events.loaded()
    assert v.cargadas == [INICIO]
