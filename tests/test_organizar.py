"""Al terminar un rescate: apartar repetidos, ordenar por fecha y el informe HTML.

Todo con fotos sinteticas. Lo importante: nunca se borra nada, nunca se aparta una foto
distinta (aunque se parezca) y la interfaz se entera de cada archivo que cambia de sitio.
"""
from __future__ import annotations

import io
import random
import sys
from datetime import datetime
from pathlib import Path

import pytest
from PIL import Image

RAIZ = Path(__file__).resolve().parent.parent
for _p in (str(RAIZ), str(RAIZ / "tests")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from recuperador.core import organizar  # noqa: E402
from recuperador.core.tipos import FALLO, OK, PARCIAL, ResultadoArchivo  # noqa: E402
from recuperador.servicio import informe, trabajos  # noqa: E402
from recuperador.web import puente  # noqa: E402
from test_servicio import CtxSimple  # noqa: E402

HOY = datetime(2026, 12, 15)


def foto(semilla: int, fecha: datetime | None = None, lado: int = 480) -> bytes:
    """JPEG de ruido (no se comprime: pesa mas de 64 KiB) con la fecha EXIF de la camara."""
    rnd = random.Random(semilla)
    im = Image.frombytes("RGB", (lado, lado), bytes(rnd.getrandbits(8) for _ in range(lado * lado * 3)))
    b = io.BytesIO()
    if fecha is not None:
        ex = Image.Exif()
        ex.get_ifd(0x8769)[0x9003] = fecha.strftime("%Y:%m:%d %H:%M:%S")
        im.save(b, "JPEG", quality=90, exif=ex.tobytes())
    else:
        im.save(b, "JPEG", quality=90)
    return b.getvalue()


def poner(carpeta: Path, nombre: str, datos: bytes, estado: str = OK, origen: str | None = None,
          tipo: str = "JPG") -> ResultadoArchivo:
    carpeta.mkdir(parents=True, exist_ok=True)
    ruta = carpeta / nombre
    ruta.write_bytes(datos)
    return ResultadoArchivo(origen or f"offset {nombre}", ruta, tipo, estado, "Foto completa.", len(datos))


# ---------------------------------------------------------------- repetidos

def test_aparta_la_copia_identica_y_se_queda_la_completa(tmp_path):
    a = foto(1, datetime(2019, 7, 4, 10, 0, 0))
    r1 = poner(tmp_path, "REC_000001.JPG", a, PARCIAL)      # el mismo contenido, pero marcado peor
    r2 = poner(tmp_path, "REC_000002.JPG", a, OK)
    r3 = poner(tmp_path, "REC_000003.JPG", foto(2))
    rep = organizar.buscar_repetidos([r1, r2, r3])
    assert set(rep) == {id(r1)}
    assert rep[id(r1)][0] is r2


def test_una_foto_cortada_que_es_el_principio_de_otra_completa_es_repetida(tmp_path):
    entera = foto(3)
    r_ok = poner(tmp_path, "entera.JPG", entera, OK)
    r_cortada = poner(tmp_path, "cortada.JPG", entera[: len(entera) * 2 // 3], PARCIAL)
    otra = foto(4)
    r_otra = poner(tmp_path, "otra.JPG", otra[: len(otra) // 2], PARCIAL)   # cortada, pero de otra foto
    rep = organizar.buscar_repetidos([r_ok, r_cortada, r_otra])
    assert set(rep) == {id(r_cortada)}
    assert "entera.JPG" in rep[id(r_cortada)][1]


def test_fotos_parecidas_no_son_repetidas(tmp_path):
    # una rafaga: la misma escena con un pixel distinto. Son fotos distintas: no se aparta ninguna.
    im = Image.frombytes("RGB", (256, 256), random.Random(5).randbytes(256 * 256 * 3))
    b1, b2 = io.BytesIO(), io.BytesIO()
    im.save(b1, "JPEG", quality=95)
    im.putpixel((10, 10), (0, 0, 0))
    im.save(b2, "JPEG", quality=95)
    assert b1.getvalue() != b2.getvalue()
    r1 = poner(tmp_path, "a.JPG", b1.getvalue())
    r2 = poner(tmp_path, "b.JPG", b2.getvalue())
    assert organizar.buscar_repetidos([r1, r2]) == {}


def test_un_trozo_pequeno_no_basta_para_decir_que_es_repetido(tmp_path):
    entera = foto(6)
    r_ok = poner(tmp_path, "entera.JPG", entera, OK)
    r_corta = poner(tmp_path, "corta.JPG", entera[:4096], PARCIAL)    # menos de 64 KiB: no se afirma
    assert organizar.buscar_repetidos([r_ok, r_corta]) == {}


# ---------------------------------------------------------------- fechas

def test_fecha_de_la_camara_y_del_nombre(tmp_path):
    r = poner(tmp_path, "REC_000001.JPG", foto(7, datetime(2018, 3, 9, 8, 30, 0)))
    assert organizar.fecha_de(r, HOY) == datetime(2018, 3, 9, 8, 30, 0)
    r2 = poner(tmp_path, "2017-11-02_101500.JPG", foto(8))
    assert organizar.fecha_de(r2, HOY) == datetime(2017, 11, 2, 10, 15, 0)
    r3 = poner(tmp_path, "REC_000003.JPG", foto(9, datetime(1980, 1, 1)))   # reloj sin poner
    assert organizar.fecha_de(r3, HOY) is None
    r4 = poner(tmp_path, "REC_000004.JPG", foto(10, datetime(2031, 1, 1)))  # en el futuro
    assert organizar.fecha_de(r4, HOY) is None
    assert organizar.carpeta_de_fecha(datetime(2018, 3, 9)) == Path("2018") / "03-marzo"
    assert organizar.carpeta_de_fecha(None) == Path("sin fecha")


def test_organizar_mueve_sin_borrar_ni_pisar_y_avisa_cada_movimiento(tmp_path):
    sal = tmp_path / "sal"
    a = foto(11, datetime(2019, 7, 4, 10, 0, 0))
    r1 = poner(sal, "REC_000001.JPG", a)
    r2 = poner(sal, "REC_000002.JPG", a)                                    # repetida
    r3 = poner(sal, "REC_000003.JPG", foto(12, datetime(2020, 1, 31, 9, 0, 0)))
    vista = poner(sal, "REC_000003_vista.jpg", foto(13), PARCIAL, origen=r3.origen)   # su ayuda, sin EXIF
    r5 = poner(sal, "REC_000005.JPG", foto(14))                              # sin fecha
    falla = ResultadoArchivo("cluster 9", None, "JPG", FALLO, "No se pudo.", 0)
    # ya hay algo con el mismo nombre donde va a ir: no se pisa
    poner(sal / "2019" / "07-julio", "REC_000001.JPG", b"de antes")
    avisos = []
    hecho = organizar.organizar(sal, [r1, r2, r3, vista, r5, falla], hoy=HOY,
                                al_mover=lambda x, y: avisos.append((x, y)))
    assert hecho.repetidos == 1 and hecho.por_fecha == 3 and hecho.sin_fecha == 1
    assert r2.salida.parent == sal / "repetidos" and "repetidos" in r2.detalle
    assert r1.salida.parent == sal / "2019" / "07-julio" and r1.salida.name == "REC_000001_1.JPG"
    assert (sal / "2019" / "07-julio" / "REC_000001.JPG").read_bytes() == b"de antes"
    assert r3.salida.parent == vista.salida.parent == sal / "2020" / "01-enero"
    assert r5.salida.parent == sal / "sin fecha"
    assert falla.salida is None
    # nada se perdio: los cinco archivos siguen, con su contenido, donde dicen los resultados
    assert r1.salida.read_bytes() == r2.salida.read_bytes() == a
    assert not list(sal.glob("REC_*"))
    assert [(x, y) for x, y in avisos] == hecho.movidos and len(avisos) == 5


def test_no_toca_archivos_fuera_de_la_carpeta(tmp_path):
    fuera = poner(tmp_path / "otra", "X.JPG", foto(15, datetime(2019, 1, 1)))
    hecho = organizar.organizar(tmp_path / "sal", [fuera], hoy=HOY)
    assert hecho.movidos == [] and fuera.salida == tmp_path / "otra" / "X.JPG"


# ---------------------------------------------------------------- informe

def test_informe_escapa_los_nombres_y_no_tiene_scripts(tmp_path):
    malo = '<script>alert(1)</script>"x.JPG'
    r = ResultadoArchivo(f"cluster 5/{malo}", None, "JPG", FALLO, "No se pudo <b>salvar</b>.", 0)
    ok = poner(tmp_path / "2019" / "07-julio", "a b&c.JPG", foto(16))
    ruta = informe.escribir_informe(tmp_path, [ok, r], origen="Lector <SD>", notas=["nota & más"])
    texto = ruta.read_text(encoding="utf-8")
    assert ruta.name == "informe_rescate.html"
    assert "<script" not in texto.lower() and "&lt;script&gt;" in texto
    assert "Lector &lt;SD&gt;" in texto and "nota &amp; más" in texto
    assert 'href="2019/07-julio/a b&amp;c.JPG"' in texto      # enlace relativo, dentro de la carpeta
    assert "http://" not in texto and "https://" not in texto
    assert "default-src 'none'" in texto
    # un segundo informe no pisa el primero
    assert informe.escribir_informe(tmp_path, [ok]).name == "informe_rescate_1.html"


# ---------------------------------------------------------------- de punta a punta

def _imagen_con_fotos(tmp_path: Path) -> Path:
    """Copia de tarjeta sin sistema de archivos: dos fotos iguales y una distinta, alineadas."""
    a = foto(21, datetime(2019, 7, 4, 10, 0, 0))
    b = foto(22, datetime(2021, 5, 6, 7, 8, 9))
    datos = bytearray()
    for f in (a, a, b):
        datos += f
        datos += bytes(-len(datos) % 4096 + 4096)
    img = tmp_path / "copia.img"
    img.write_bytes(bytes(datos))
    return img


def test_rescate_ordena_aparta_e_informa(tmp_path):
    img = _imagen_con_fotos(tmp_path)
    sal = tmp_path / "sal"
    c = CtxSimple()
    valor = trabajos.trabajo_recuperar(c, img, sal, repetidos=True, por_fecha=True, informe_html=True)
    ok = [r for r in c.resultados if r.estado == OK]
    assert len(ok) == 3
    assert sorted(str(r.salida.relative_to(sal).parent).replace("\\", "/") for r in ok) == [
        "2019/07-julio", "2021/05-mayo", "repetidos"]
    movidos = [e["movido"] for e in c.elementos if isinstance(e, dict) and "movido" in e]
    assert len(movidos) == 3 and all(Path(b).is_file() and not Path(a).exists() for a, b in movidos)
    assert Path(valor["informe"]).is_file()
    notas = " ".join(c.notas)
    assert "repetidos" in notas and "año y mes" in notas and "informe_rescate.html" in notas
    assert img.read_bytes()        # la copia de la tarjeta sigue ahi, sin tocar


def test_sin_opciones_no_se_mueve_nada(tmp_path):
    img = _imagen_con_fotos(tmp_path)
    sal = tmp_path / "sal"
    c = CtxSimple()
    valor = trabajos.trabajo_recuperar(c, img, sal)
    assert all(r.salida.parent == sal for r in c.resultados if r.salida)
    assert valor == {"informe": None} and not list(sal.glob("*.html"))


def test_abrir_solo_el_informe_de_esta_sesion(tmp_path, monkeypatch):
    abiertos = []
    monkeypatch.setattr(puente.os, "startfile", lambda p: abiertos.append(p), raising=False)
    api = puente.Api()
    otro = tmp_path / "otro.html"
    otro.write_text("<p>hola</p>", encoding="utf-8")
    assert api.abrir(str(otro)) is False
    img = _imagen_con_fotos(tmp_path)
    funcion, _raiz = api._preparar("recuperar", {"origen": {"imagen": str(img)}, "salida": str(tmp_path / "sal"),
                                                 "repetidos": True, "por_fecha": True})
    valor = funcion(CtxSimple())
    assert api.abrir(valor["informe"]) is True
    assert api.abrir(str(otro)) is False
    assert len(abiertos) == 1


def test_fecha_de_un_video_es_la_de_grabacion(tmp_path):
    import subprocess
    from recuperador.core.seguridad import ruta_ffmpeg
    exe = ruta_ffmpeg()
    if not exe:
        pytest.skip("sin ffmpeg")
    ruta = tmp_path / "MVI_0001.MP4"
    subprocess.run([exe, "-v", "error", "-f", "lavfi", "-i", "testsrc=size=64x64:rate=5:duration=1",
                    "-metadata", "creation_time=2016-08-20T18:04:05Z", "-pix_fmt", "yuv420p", str(ruta)],
                   check=True, stdin=subprocess.DEVNULL)
    r = ResultadoArchivo("cluster 3", ruta, "MP4", OK, "Video completo.", ruta.stat().st_size)
    assert organizar.fecha_de(r, HOY) == datetime(2016, 8, 20, 18, 4, 5)
