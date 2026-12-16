"""Lo que entra en el instalador: versiones exactas con huella y firma sin secretos en el repositorio."""
from __future__ import annotations

import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent


def _bloqueado() -> dict[str, tuple[str, list[str]]]:
    texto = (RAIZ / "requirements-bloqueado.txt").read_text(encoding="utf-8")
    paquetes: dict[str, tuple[str, list[str]]] = {}
    actual = None
    for linea in texto.splitlines():
        m = re.match(r"^([A-Za-z0-9_.\-]+)==([^\s\\;]+)", linea)
        if m:
            actual = m.group(1).lower()
            paquetes[actual] = (m.group(2), [])
        h = re.search(r"--hash=sha256:([0-9a-f]{64})", linea)
        if h and actual:
            paquetes[actual][1].append(h.group(1))
    return paquetes


def test_cada_paquete_tiene_version_exacta_y_huella():
    paquetes = _bloqueado()
    for nombre in ("pywebview", "pillow", "imageio-ffmpeg", "onnxruntime-directml", "pyinstaller"):
        assert nombre in paquetes, nombre
    sin_huella = [n for n, (_v, hs) in paquetes.items() if not hs]
    assert not sin_huella, sin_huella


def test_pillow_sin_los_fallos_conocidos_de_la_12():
    version = tuple(int(x) for x in _bloqueado()["pillow"][0].split(".")[:2])
    assert version >= (13, 0)
    req = (RAIZ / "requirements.txt").read_text(encoding="utf-8")
    assert re.search(r"^Pillow>=13\.0", req, re.M | re.I)


def test_la_firma_no_guarda_secretos():
    guion = (RAIZ / "empaquetado" / "construir.ps1").read_text(encoding="utf-8")
    assert "$env:SDREVIVE_FIRMA" in guion and '"/sha1"' in guion     # certificado del almacen de Windows
    assert not re.search(r"(?i)signtool[^\n]*\s/p\s", guion)       # nunca una clave en la linea de ordenes
    assert not re.search(r"(?i)\.pfx", guion)
    assert "--require-hashes" in guion


def test_la_version_es_la_misma_en_todos_lados():
    """Instalador, propiedades del .exe e interfaz dicen la misma versión."""
    import json

    iss = (RAIZ / "empaquetado" / "instalador.iss").read_text(encoding="utf-8-sig")
    version = re.search(r'#define Version "([\d.]+)"', iss).group(1)
    txt = (RAIZ / "empaquetado" / "version.txt").read_text(encoding="utf-8")
    numeros = ", ".join(version.split(".") + ["0"])
    assert txt.count(f"({numeros})") == 2
    assert txt.count(f"'{version}'") == 2
    paquete = json.loads((RAIZ / "interfaz" / "package.json").read_text(encoding="utf-8"))
    assert paquete["version"] == version
    for leeme in ("README.md", "README.en.md"):
        assert f"SDRevive-{version}-instalador.exe" in (RAIZ / leeme).read_text(encoding="utf-8")
