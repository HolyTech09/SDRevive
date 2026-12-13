"""Videos AVI que quedaron sin cabecera (la camara se corto grabando).

Se hacen dos AVI MJPEG con ffmpeg, como los de una camara de fotos. En la tarjeta
falsa el primero queda entero y del segundo solo quedan los trozos de su 'movi'
(cuadros y sonido), sin RIFF ni hdrl delante.
"""
from __future__ import annotations

import struct
import subprocess
from pathlib import Path

import imageio_ffmpeg
import pytest

from recuperador.core import avi_sin_cabecera as asc
from recuperador.core import reparar_video as rv
from recuperador.core.recuperacion import recuperar
from recuperador.core.tipos import OK, PARCIAL

FF = imageio_ffmpeg.get_ffmpeg_exe()


def _avi(salida: Path, segundos: float, tam: str = "160x120", fuente: str = "testsrc") -> bytes:
    r = subprocess.run([FF, "-hide_banner", "-nostdin", "-y", "-v", "error",
                        "-f", "lavfi", "-i", f"{fuente}=size={tam}:rate=10",
                        "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=8000",
                        "-t", str(segundos), "-c:v", "mjpeg", "-q:v", "5",
                        "-c:a", "pcm_u8", str(salida)], capture_output=True)
    assert r.returncode == 0, r.stderr.decode(errors="replace")
    return salida.read_bytes()


def _movi(avi: bytes) -> bytes:
    """Solo los trozos de datos del 'movi' (lo que queda de una grabacion sin cerrar)."""
    p = 12
    while p + 12 <= len(avi):
        cc = avi[p:p + 4]
        sz = struct.unpack_from("<I", avi, p + 4)[0]
        if cc == b"LIST" and avi[p + 8:p + 12] == b"movi":
            datos = avi[p + 12: p + 8 + sz]
            # sin los indices ix## que ffmpeg mete al final del movi
            q, fin = 0, 0
            while q + 8 <= len(datos):
                c2 = datos[q:q + 4]
                s2 = struct.unpack_from("<I", datos, q + 4)[0]
                if c2[2:] not in (b"dc", b"wb"):
                    break
                q += 8 + s2 + (s2 & 1)
                fin = q
            return datos[:fin]
        p += 8 + sz + (sz & 1)
    raise AssertionError("sin movi")


def _cuadros(avi: bytes) -> int:
    return _movi(avi).count(b"00dc")


def _tarjeta(tmp_path: Path, sano: bytes, sin_cabecera: bytes) -> Path:
    img = tmp_path / "tarjeta.img"
    hueco = b"\0" * 65536
    img.write_bytes(hueco + sano + hueco + sin_cabecera + hueco)
    return img


@pytest.fixture(scope="module")
def avis(tmp_path_factory):
    d = tmp_path_factory.mktemp("avis")
    return {"sano": _avi(d / "a.avi", 3), "cortado": _avi(d / "b.avi", 4, fuente="smptebars"),
            "grande": _avi(d / "c.avi", 4, tam="320x240", fuente="smptebars")}


def test_arma_el_video_que_quedo_sin_cabecera(avis, tmp_path):
    img = _tarjeta(tmp_path, avis["sano"], _movi(avis["cortado"]))
    informe: dict = {}
    res = recuperar(img, tmp_path / "salida", informe=informe)
    avi = [r for r in res if r.tipo == "AVI"]
    assert len(avi) == 2, [(r.salida, r.estado, r.detalle) for r in res]
    sano, armado = avi
    assert sano.estado == OK
    # nunca OK: la cabecera es prestada, y lo dice
    assert armado.estado == PARCIAL
    assert "sin_cabecera" in armado.salida.name
    assert "cabecera" in armado.detalle and sano.salida.name in armado.detalle
    assert informe["videos_sin_cabecera"] == 1
    assert ".." not in armado.detalle
    # se reproduce entero: todos sus cuadros, sin uno solo dañado
    dano = rv.medir_dano(armado.salida)
    assert dano.cuadros_totales == _cuadros(avis["cortado"])
    assert dano.cuadros_danados == 0
    assert abs(dano.duracion - 4.0) < 0.3


def test_sin_video_sano_que_preste_cabecera_no_inventa(avis, tmp_path):
    img = tmp_path / "tarjeta.img"
    img.write_bytes(b"\0" * 65536 + _movi(avis["cortado"]) + b"\0" * 65536)
    res = recuperar(img, tmp_path / "salida")
    assert not [r for r in res if r.tipo == "AVI"]


def test_no_presta_la_cabecera_de_otra_resolucion(avis, tmp_path):
    # los cuadros son de 320x240 y el unico donante de 160x120: no casa
    img = _tarjeta(tmp_path, avis["sano"], _movi(avis["grande"]))
    res = recuperar(img, tmp_path / "salida")
    assert [r.estado for r in res if r.tipo == "AVI"] == [OK]


def test_no_toma_trozos_sueltos_como_video(avis):
    d = asc.leer_donante(avis["sano"], 0, len(avis["sano"]))
    assert d is not None and d.video == b"00dc"
    # unos pocos cuadros sueltos no bastan (menos de un segundo)
    poco = b"\0" * 4096 + _movi(avis["cortado"])[:3000] + b"\0" * 4096
    assert asc.buscar(poco, [(0, len(poco))], [d]) == []
