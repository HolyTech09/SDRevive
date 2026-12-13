"""Videos AVI que quedaron sin cabecera: se arman con la de otro video de la misma tarjeta.

Cuando una camara se corta mientras graba (bateria, tarjeta que falla) no alcanza a
escribir el principio del archivo: en la tarjeta quedan los cuadros (`00dc`) y el
sonido (`01wb`) uno tras otro, pero sin `RIFF`/`hdrl` delante. Ninguna busqueda por
firma los ve, porque no hay firma.

Aqui se buscan esas rachas de trozos AVI en lo que la recuperacion no asigno a ningun
archivo y se les pone la cabecera de un AVI sano de la misma tarjeta (el «donante»),
solo si casa: los mismos flujos y, en MJPEG, cuadros del mismo tamaño. El archivo se
escribe con las cuentas y el indice rehechos (reparar_video._volcar_avi) y se comprueba
cuadro a cuadro. Nunca sale OK: la cabecera es prestada, asi que sale PARCIAL y lo dice.

Limites: hace falta al menos un AVI sano de la misma camara en la tarjeta, y solo se
arman rachas contiguas (si la grabacion quedo partida en trozos sueltos, cada trozo
largo sale aparte).
"""
from __future__ import annotations

import struct
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from . import reparar_video as rv
from .tipos import Cancelador

# trozo mas grande que se acepta (un cuadro MJPEG 4K ronda 2-3 MB)
_TOPE_TROZO = 32 << 20
# lo que se mira de un donante para hallar su cabecera
_CABECERA_MAX = 1 << 20
_VENTANA = 64 << 20


@dataclass
class Donante:
    """Cabecera de un AVI sano de la tarjeta, lista para prestarse."""
    offset: int
    avi: "rv._Avi"
    video: bytes                  # fourcc de los cuadros, p. ej. b"00dc"


@dataclass
class Racha:
    """Trozos AVI seguidos, sin cabecera, con el donante que casa con ellos."""
    inicio: int
    fin: int
    trozos: list[tuple[bytes, int, int]]   # (fourcc, posicion de los datos, tamaño)
    cuadros: int
    donante: Donante


def leer_donante(m, offset: int, fin: int) -> Optional[Donante]:
    """Cabecera del AVI que empieza en `offset`, o None si no sirve de donante."""
    cab = bytes(m[offset: min(fin, offset + _CABECERA_MAX)])
    if len(cab) < 12 or cab[:4] != b"RIFF" or cab[8:12] != b"AVI ":
        return None
    p = 12
    hdrl = None
    while p + 12 <= len(cab):
        cc = cab[p:p + 4]
        sz = struct.unpack_from("<I", cab, p + 4)[0]
        if cc == b"LIST" and cab[p + 8:p + 12] == b"hdrl":
            if p + 8 + sz > len(cab):
                return None
            hdrl = cab[p:p + 8 + sz]
            break
        if cc == b"LIST" and cab[p + 8:p + 12] == b"movi":
            break
        p += 8 + sz + (sz & 1)
    if hdrl is None:
        return None
    leido = rv._flujos_hdrl(hdrl)
    if leido is None:
        return None
    flujos, cuadros_cab, fps, _indx = leido
    avi = rv._Avi(hdrl, flujos, cuadros_cab, fps, 0, False, False)
    v = avi.video
    if v is None or v > 9:
        return None
    return Donante(offset, avi, f"{v:02d}dc".encode())


def _dimensiones_jpeg(datos: bytes) -> Optional[tuple[int, int]]:
    """(ancho, alto) del marcador SOF de un cuadro JPEG, o None."""
    if datos[:2] != b"\xff\xd8":
        return None
    p = 2
    while p + 9 <= len(datos):
        if datos[p] != 0xFF:
            return None
        marca = datos[p + 1]
        if marca == 0xFF:
            p += 1
            continue
        if 0xC0 <= marca <= 0xCF and marca not in (0xC4, 0xC8, 0xCC):
            alto, ancho = struct.unpack_from(">HH", datos, p + 5)
            return ancho, alto
        if marca in (0xD9, 0xDA):
            return None
        p += 2 + struct.unpack_from(">H", datos, p + 2)[0]
    return None


def _es_trozo(cc: bytes, nfl: int) -> bool:
    return (len(cc) == 4 and 48 <= cc[0] <= 57 and 48 <= cc[1] <= 57
            and cc[2:] in (b"dc", b"db", b"wb") and int(cc[:2]) < nfl)


def _recorrer(m, x: int, fin: int, nfl: int) -> tuple[list[tuple[bytes, int, int]], int]:
    """Trozos validos seguidos desde `x`. Devuelve (trozos, posicion donde acaba la racha)."""
    trozos: list[tuple[bytes, int, int]] = []
    p = x
    while p + 8 <= fin:
        cc = bytes(m[p:p + 4])
        sz = struct.unpack_from("<I", m, p + 4)[0]
        if cc == b"JUNK" or (cc[:2] == b"ix" and cc[2:].isdigit()):
            if sz > _TOPE_TROZO or p + 8 + sz > fin or not trozos:
                break
            p += 8 + sz + (sz & 1)
            continue
        if not _es_trozo(cc, nfl) or sz > _TOPE_TROZO or p + 8 + sz > fin:
            break
        trozos.append((cc, p + 8, sz))
        p += 8 + sz + (sz & 1)
    return trozos, p


def _casa(m, trozos: list[tuple[bytes, int, int]], d: Donante) -> bool:
    """Si la cabecera del donante describe de verdad estos trozos."""
    avi = d.avi
    for cc, _pos, sz in trozos:
        fl = avi.flujos[int(cc[:2])]
        if cc[2:] in (b"dc", b"db") and fl["tipo"] != b"vids":
            return False
        if cc[2:] == b"wb" and (fl["tipo"] != b"auds" or sz % fl["alineacion"]):
            return False
    if avi.mjpeg:
        v = avi.flujos[avi.video]
        cuadros = [(pos, sz) for cc, pos, sz in trozos if cc[2:] in (b"dc", b"db") and sz]
        # el primero, el del medio y el ultimo: todos JPEG del mismo tamaño que el donante
        for pos, sz in (cuadros[0], cuadros[len(cuadros) // 2], cuadros[-1]):
            dims = _dimensiones_jpeg(bytes(m[pos: pos + min(sz, 65536)]))
            if dims is None or dims != (v.get("ancho"), v.get("alto")):
                return False
    return True


def buscar(m, libres: list[tuple[int, int]], donantes: list[Donante],
           cancel: Optional[Cancelador] = None,
           avance: Callable[[float], None] = lambda _f: None) -> list[Racha]:
    """Rachas de trozos AVI sin cabecera dentro de los tramos `libres` [ini, fin).

    Solo cuenta una racha con al menos un segundo de cuadros (y nunca menos de 10)
    y que casa con algun donante; se prefiere el donante mas cercano que la precede.
    """
    if not donantes:
        return []
    claves = sorted({d.video for d in donantes})
    total = sum(b - a for a, b in libres) or 1
    hecho = 0
    rachas: list[Racha] = []
    for a, b in libres:
        q = a
        while q < b:
            if cancel is not None:
                cancel.comprobar()
            avance(min(1.0, (hecho + q - a) / total))
            tope = min(b, q + _VENTANA)
            x = min((p for p in (m.find(k, q, min(b, tope + 3)) for k in claves) if p >= 0), default=-1)
            if x < 0:
                q = tope
                continue
            # el sonido que la camara grabo justo antes del primer cuadro
            ini = x
            prev = _audio_previo(m, x, a)
            if prev is not None:
                ini = prev
            mejor: Optional[Racha] = None
            for d in sorted(donantes, key=lambda d: (d.offset > x, abs(d.offset - x))):
                trozos, fin_racha = _recorrer(m, ini, b, len(d.avi.flujos))
                cuadros = sum(1 for cc, _p, _s in trozos if cc[2:] in (b"dc", b"db"))
                if cuadros >= max(10, round(d.avi.fps)) and _casa(m, trozos, d):
                    mejor = Racha(ini, fin_racha, trozos, cuadros, d)
                    break
            if mejor is None:
                q = x + 1
                continue
            rachas.append(mejor)
            q = max(x + 1, mejor.fin)
        hecho += b - a
    return rachas


def _audio_previo(m, x: int, a: int) -> Optional[int]:
    """Inicio de un trozo de sonido `NNwb` que acaba justo donde empieza el cuadro `x`."""
    lo = max(a, x - (1 << 20))
    p = m.rfind(b"wb", lo, x)
    while p >= lo + 2:
        s = p - 2
        cc = bytes(m[s:s + 4])
        if 48 <= cc[0] <= 57 and 48 <= cc[1] <= 57:
            sz = struct.unpack_from("<I", m, s + 4)[0]
            if s + 8 + sz + (sz & 1) == x or s + 8 + sz == x:
                return s
        p = m.rfind(b"wb", lo, p)
    return None


def escribir(m, racha: Racha, destino: Path, cancel: Optional[Cancelador] = None) -> Optional[int]:
    """Escribe la racha como AVI completo (cabecera del donante, cuentas e indice rehechos).

    Devuelve los cuadros escritos o None. `destino` no debe existir: nunca se sobrescribe.
    """
    return rv._volcar_avi(m, racha.donante.avi, racha.trozos, destino, cancel)
