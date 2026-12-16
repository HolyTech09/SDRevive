"""Video AVCHD (.MTS, paquetes de 192 bytes) y MPEG-TS (.TS, 188 bytes) en tarjetas.

Los clips se hacen aqui con el ffmpeg de la aplicacion (H.264 + AC-3, como las camaras
AVCHD). Ver experimentos/avchd/e6_mts.py para la medida completa por escenarios.
"""
from __future__ import annotations

import math
import subprocess
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
for p in (RAIZ, RAIZ / "tests"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from recuperador.core import recuperacion  # noqa: E402
from recuperador.core.firmas import medir  # noqa: E402
from recuperador.core.tipos import OK  # noqa: E402
from test_recuperacion import ImagenFat, _ffmpeg, guardar  # noqa: E402

PAQUETE = {"MTS": 192, "TS": 188}


def hacer_clip(carpeta: Path, nombre: str, tipo: str, semilla: int, dur: float = 2) -> bytes:
    exe = _ffmpeg()
    if exe is None:
        pytest.skip("no hay ffmpeg")
    ruta = carpeta / nombre
    m2ts = ["-mpegts_m2ts_mode", "1"] if tipo == "MTS" else []
    r = subprocess.run([exe, "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc=d={dur}:s=320x240:r=25",
                        "-f", "lavfi", "-i", f"sine=frequency={300 + 100 * semilla}:d={dur}",
                        "-c:v", "libx264", "-g", "12", "-b:v", "2M", "-minrate", "2M", "-maxrate", "2M",
                        "-bufsize", "1M", "-x264-params", "nal-hrd=cbr", "-c:a", "ac3",
                        "-f", "mpegts", *m2ts, str(ruta)], capture_output=True)
    if r.returncode != 0:
        pytest.skip("ffmpeg no pudo crear el clip: " + r.stderr.decode(errors="replace")[:200])
    return ruta.read_bytes()


def rellenar(clip: bytes, tipo: str, cluster: int) -> bytes:
    """Paquetes nulos al final (como hacen las camaras) hasta acabar justo en un borde de
    cluster: el clip siguiente empieza pegado, sin un byte de separacion."""
    paquete = PAQUETE[tipo]
    nulo = b"\x47\x1f\xff\x10" + b"\xff" * 184
    if paquete == 192:
        nulo = clip[-192:-188] + nulo
    multiplo = cluster * paquete // math.gcd(cluster, paquete)
    return clip + nulo * ((-len(clip) % multiplo) // paquete)


def cuadros(ruta: Path) -> list[str]:
    r = subprocess.run([_ffmpeg(), "-v", "quiet", "-i", str(ruta), "-map", "0:v:0", "-f", "framemd5", "-"],
                       capture_output=True)
    return [x for x in r.stdout.decode(errors="replace").splitlines() if x and not x.startswith("#")]


@pytest.mark.parametrize("tipo", ["MTS", "TS"])
def test_clips_pegados_no_se_miden_como_uno(tmp_path, tipo):
    """Dos grabaciones seguidas, la primera acabando justo en un borde de cluster: los
    paquetes no se interrumpen, pero es otro archivo (los contadores de continuidad saltan)."""
    cs = 2048
    a = rellenar(hacer_clip(tmp_path, "a", tipo, 1), tipo, cs)
    b = hacer_clip(tmp_path, "b", tipo, 2)
    m = medir(tipo, a + b + bytes(4096))
    assert m is not None and m.fiable and m.tam == len(a), (m, len(a))
    m = medir(tipo, b + bytes(4096))
    assert m is not None and m.tam == len(b)


@pytest.mark.parametrize("tipo", ["MTS", "TS"])
@pytest.mark.parametrize("con_indice", [True, False])
def test_recuperar_clips_pegados(tmp_path, tipo, con_indice):
    """Antes salia un solo archivo OK con los tres clips dentro y los otros dos no se
    encontraban (un OK falso y dos videos perdidos)."""
    cs = 2048
    ext = "MTS" if tipo == "MTS" else "TS"
    clips = [rellenar(hacer_clip(tmp_path, f"c{k}", tipo, k), tipo, cs) for k in range(3)]
    clips[-1] = hacer_clip(tmp_path, "c2", tipo, 2)       # el ultimo acaba donde quiera
    v = ImagenFat("FAT16", 5000, spc=cs // 512)
    iniciales = []
    for k, c in enumerate(clips):
        if con_indice:
            iniciales.append(v.archivo(f"{k:05d}.{ext}", c)[0])
        else:
            iniciales.append(v.poner(c)[0])
    res = recuperacion.recuperar(guardar(tmp_path, v.bytes()), tmp_path / "salida")
    por_origen = {r.origen: r for r in res}
    for c0, clip, k in zip(iniciales, clips, range(3)):
        r = por_origen.get(f"cluster {c0}")
        assert r is not None, f"clip {k} no encontrado: {[(x.origen, x.tam) for x in res]}"
        assert r.tipo == tipo and r.estado == OK, (k, r)
        assert r.tam == len(clip) and r.salida.read_bytes() == clip, (k, r.tam, len(clip))
    assert len(res) == 3
    original = tmp_path / "orig.ts"
    original.write_bytes(clips[0])
    assert cuadros(por_origen[f"cluster {iniciales[0]}"].salida) == cuadros(original)


def corte_limpio(carpeta: Path, clip: bytes, tipo: str) -> int:
    """Un punto del clip (borde de sector y de paquete) en el que, cortado ahi, el principio se
    decodifica entero sin una queja: el decodificador no puede saber que falta el final."""
    from recuperador.core.tipos import Cancelador
    paquete = PAQUETE[tipo]
    desfase = paquete - 188
    paso = paquete * 512 // math.gcd(paquete, 512)
    for c in range(paso, len(clip) - paso, paso):
        if c < max(len(clip) * 0.3, 300 * paquete) or not clip[c + desfase + 1] & 0x40:
            continue               # solo donde empieza un paquete de datos nuevo (PES/PSI)
        ruta = carpeta / f"corte_{c}.{tipo}"
        ruta.write_bytes(clip[:c])
        if recuperacion._validar_medio(tipo, ruta, True, Cancelador())[0] == OK:
            return c
    pytest.skip("ningun corte del clip se decodifica limpio")


def test_cola_en_zona_ilegible_no_sale_ok(tmp_path):
    """El flujo deja de verse justo donde empieza una zona que no se pudo leer: lo guardado
    es solo el principio, aunque se reproduzca sin un fallo."""
    clip = hacer_clip(tmp_path, "c", "MTS", 1)
    c = corte_limpio(tmp_path, clip, "MTS")
    v = ImagenFat("FAT16", 5000, spc=1)
    c0 = v.poner(clip)[0]                              # sin entrada en el directorio
    img = bytearray(v.bytes())
    ini = len(img) - len(v.datos) + v.off(c0)
    fin = ini + -(-len(clip) // 512) * 512
    img[ini + c: fin] = bytes(fin - ini - c)           # la copia rellena con ceros lo ilegible
    malos = range((ini + c) // 512, fin // 512)
    res = recuperacion.recuperar(guardar(tmp_path, bytes(img)), tmp_path / "salida", sectores_malos=malos)
    r = {x.origen: x for x in res}[f"cluster {c0}"]
    assert r.tam == c
    assert r.estado != OK, r


def test_indice_dice_que_era_mas_largo(tmp_path):
    """Clip en dos trozos con la entrada viva: el primer trozo se reproduce limpio, pero el
    indice dice que el archivo es mas largo; hay que seguir la cadena y sacarlo entero."""
    clip = hacer_clip(tmp_path, "c", "MTS", 1)
    c = corte_limpio(tmp_path, clip, "MTS")
    v = ImagenFat("FAT16", 5000, spc=1)
    n = -(-len(clip) // 512)
    k = c // 512
    cadena = list(range(2, 2 + k)) + list(range(2 + k + 40, 2 + k + 40 + n - k))
    c0 = v.archivo("00000.MTS", clip, clusters=cadena)[0]
    res = recuperacion.recuperar(guardar(tmp_path, v.bytes()), tmp_path / "salida")
    r = {x.origen: x for x in res}[f"cluster {c0}"]
    assert r.estado == OK and r.tam == len(clip) and r.salida.read_bytes() == clip, r


def test_entrada_borrada_dice_que_era_mas_largo(tmp_path):
    """Igual, pero borrado (sin cadena): el primer trozo no puede salir OK."""
    clip = hacer_clip(tmp_path, "c", "MTS", 1)
    c = corte_limpio(tmp_path, clip, "MTS")
    v = ImagenFat("FAT16", 5000, spc=1)
    n = -(-len(clip) // 512)
    k = c // 512
    cadena = list(range(2, 2 + k)) + list(range(2 + k + 40, 2 + k + 40 + n - k))
    c0 = v.archivo("00000.MTS", clip, clusters=cadena)[0]
    v.raiz[-32] = 0xE5                                  # entrada borrada
    for x in cadena:
        v.fat[x] = 0                                    # y su cadena, liberada
    res = recuperacion.recuperar(guardar(tmp_path, v.bytes()), tmp_path / "salida")
    r = {x.origen: x for x in res}[f"cluster {c0}"]
    assert r.tam == c
    assert r.estado != OK, r
