"""Lo que se hace con lo rescatado al terminar: apartar repetidos, ordenar por fecha e informe.

Solo trabaja con archivos que SDRevive acaba de escribir en la carpeta de salida (nunca con la
tarjeta ni con su copia). No borra nada: un repetido se MUEVE a la carpeta «repetidos», donde la
persona puede revisarlo. Nada se sobrescribe (ruta_unica).

- Repetido seguro: mismo contenido byte a byte que otro archivo rescatado, o un archivo PARCIAL
  cuyo contenido entero es el principio de otro que salio completo (OK) del mismo tipo: la version
  cortada de la misma foto o video. No se comparan fotos «parecidas»: dos fotos en rafaga se
  parecen mucho y son distintas, y apartar una seria perder una foto.
- Fecha: la que apunto la camara (EXIF de la foto; en video, la hora de grabacion que guarda el
  archivo) o, si no hay, la que lleva el nombre que le puso el rescate (AAAA-MM-DD_HHMMSS). Sin
  fecha creible, a «sin fecha». Una foto y sus archivos de ayuda (vista previa, version
  arreglada) van juntos, a la carpeta de la foto.
"""
from __future__ import annotations

import hashlib
import os
import re
import subprocess
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable, Iterable, Optional

from .tipos import (CANDADO_PILLOW, FALLO, OK, PARCIAL, Cancelador, ProgresoCb, ResultadoArchivo,
                    ruta_unica, sin_progreso)

CARPETA_REPETIDOS = "repetidos"
CARPETA_SIN_FECHA = "sin fecha"
_MESES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre",
          "octubre", "noviembre", "diciembre")
_CABEZA = 64 * 1024          # para buscar rapido de que archivo OK puede ser el principio un PARCIAL
_BLOQUE = 1024 * 1024
_ANIO_MIN = 1990
_FOTOS = {"JPG", "JPEG", "PNG", "HEIC", "HEIF", "TIF", "TIFF", "WEBP", "GIF", "BMP", "CR2", "CR3",
          "NEF", "ARW", "DNG", "RW2", "ORF", "RAF", "PEF", "SRW"}
_FECHA_EN_NOMBRE = re.compile(r"(?<!\d)((?:19|20)\d{2})-(\d{2})-(\d{2})_(\d{2})(\d{2})(\d{2})(?!\d)")
_HORA_VIDEO = re.compile(r"creation_time\s*:\s*(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2}):(\d{2})")


@dataclass
class Organizado:
    """Lo que paso: movimientos (ruta antes -> ruta despues), en el orden en que se hicieron."""
    movidos: list[tuple[Path, Path]] = field(default_factory=list)
    repetidos: int = 0
    por_fecha: int = 0
    sin_fecha: int = 0


# --------------------------------------------------------------------------
# Repetidos
# --------------------------------------------------------------------------

def _huella(ruta: Path, hasta: Optional[int] = None) -> str:
    h = hashlib.sha256()
    falta = hasta
    with open(ruta, "rb") as f:
        while falta is None or falta > 0:
            trozo = f.read(_BLOQUE if falta is None else min(_BLOQUE, falta))
            if not trozo:
                break
            h.update(trozo)
            if falta is not None:
                falta -= len(trozo)
    return h.hexdigest()


def _tam(ruta: Path) -> int:
    try:
        return ruta.stat().st_size
    except OSError:
        return -1


def buscar_repetidos(resultados: Iterable[ResultadoArchivo],
                     cancel: Optional[Cancelador] = None) -> dict[int, tuple[ResultadoArchivo, str]]:
    """{id(resultado repetido): (el que se queda, motivo en espanol)}.

    Se queda el mejor de cada grupo: OK antes que PARCIAL y, a igualdad, el primero que salio."""
    vivos = [r for r in resultados if r.salida is not None and r.estado in (OK, PARCIAL)
             and _tam(Path(r.salida)) > 0]
    rango = {OK: 0, PARCIAL: 1}
    orden = {id(r): i for i, r in enumerate(vivos)}
    repetidos: dict[int, tuple[ResultadoArchivo, str]] = {}

    # 1) mismo contenido exacto: primero por tamano (barato), despues la huella entera
    por_tam: dict[int, list[ResultadoArchivo]] = defaultdict(list)
    for r in vivos:
        por_tam[_tam(Path(r.salida))].append(r)
    for grupo in por_tam.values():
        if len(grupo) < 2:
            continue
        por_huella: dict[str, list[ResultadoArchivo]] = defaultdict(list)
        for r in grupo:
            if cancel:
                cancel.comprobar()
            por_huella[_huella(Path(r.salida))].append(r)
        for iguales in por_huella.values():
            if len(iguales) < 2:
                continue
            iguales.sort(key=lambda r: (rango[r.estado], orden[id(r)]))
            for r in iguales[1:]:
                repetidos[id(r)] = (iguales[0], f"es idéntico a {Path(iguales[0].salida).name}.")

    # 2) un PARCIAL que es el principio exacto de un OK del mismo tipo (la misma foto, cortada)
    completos: dict[tuple[str, str], list[ResultadoArchivo]] = defaultdict(list)
    for r in vivos:
        if r.estado == OK and id(r) not in repetidos and _tam(Path(r.salida)) > _CABEZA:
            completos[(r.tipo, _huella(Path(r.salida), _CABEZA))].append(r)
    for r in vivos:
        if r.estado != PARCIAL or id(r) in repetidos:
            continue
        n = _tam(Path(r.salida))
        if n < _CABEZA:
            continue      # demasiado poco para afirmar que es la misma
        if cancel:
            cancel.comprobar()
        for ok in completos.get((r.tipo, _huella(Path(r.salida), _CABEZA)), []):
            if _tam(Path(ok.salida)) > n and _huella(Path(ok.salida), n) == _huella(Path(r.salida)):
                repetidos[id(r)] = (ok, f"es un trozo de {Path(ok.salida).name}, que salió completo.")
                break
    return repetidos


# --------------------------------------------------------------------------
# Fechas
# --------------------------------------------------------------------------

def _creible(f: Optional[datetime], hoy: Optional[datetime] = None) -> Optional[datetime]:
    if f is None:
        return None
    tope = (hoy or datetime.now()).year + 1
    return f if _ANIO_MIN <= f.year <= tope else None


def _fecha_foto(ruta: Path) -> Optional[datetime]:
    try:
        from PIL import Image
        from .recuperacion import _fecha_exif
        with CANDADO_PILLOW:
            with Image.open(ruta) as im:
                return _fecha_exif(im)
    except Exception:     # noqa: BLE001 - sin EXIF legible se prueba con el nombre
        return None


def _fecha_video(ruta: Path) -> Optional[datetime]:
    try:
        from .seguridad import SOLO_LOCAL, ruta_ffmpeg
        exe = ruta_ffmpeg()
        if not exe:
            return None
        r = subprocess.run([exe, "-hide_banner", "-nostdin", *SOLO_LOCAL, "-i", str(ruta)],
                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                           timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        m = _HORA_VIDEO.search(r.stderr.decode("utf-8", "replace"))
        if m:
            # 1904/1970 (reloj sin poner) los descarta _creible
            return datetime(*(int(x) for x in m.groups()))
    except Exception:     # noqa: BLE001
        pass
    return None


def _fecha_nombre(ruta: Path) -> Optional[datetime]:
    m = _FECHA_EN_NOMBRE.search(ruta.stem)
    if not m:
        return None
    try:
        return datetime(*(int(x) for x in m.groups()))
    except ValueError:
        return None


def fecha_de(r: ResultadoArchivo, hoy: Optional[datetime] = None) -> Optional[datetime]:
    """La fecha en que se tomo la foto o se grabo el video, o None si no hay una creible."""
    if r.salida is None:
        return None
    ruta = Path(r.salida)
    propia = _fecha_foto(ruta) if r.tipo.upper() in _FOTOS else _fecha_video(ruta)
    return _creible(propia, hoy) or _creible(_fecha_nombre(ruta), hoy)


def carpeta_de_fecha(f: Optional[datetime]) -> Path:
    if f is None:
        return Path(CARPETA_SIN_FECHA)
    return Path(f"{f.year:04d}") / f"{f.month:02d}-{_MESES[f.month - 1]}"


# --------------------------------------------------------------------------
# Todo junto
# --------------------------------------------------------------------------

def _mover(r: ResultadoArchivo, destino_dir: Path, hecho: Organizado,
           al_mover: Optional[Callable[[Path, Path], None]]) -> None:
    antes = Path(r.salida)
    if antes.parent.resolve() == destino_dir.resolve():
        return
    destino = ruta_unica(destino_dir, antes.name)
    os.rename(antes, destino)          # misma carpeta de salida: mismo disco, no se copia nada
    r.salida = destino
    hecho.movidos.append((antes, destino))
    if al_mover is not None:
        al_mover(antes, destino)


def organizar(carpeta: Path, resultados: list[ResultadoArchivo], *, repetidos: bool = True,
              por_fecha: bool = True, progreso: ProgresoCb = sin_progreso,
              cancel: Optional[Cancelador] = None,
              al_mover: Optional[Callable[[Path, Path], None]] = None,
              hoy: Optional[datetime] = None) -> Organizado:
    """Aparta repetidos y ordena por fecha lo rescatado en `carpeta`. Cambia `r.salida` de cada
    resultado que mueve y avisa con `al_mover(antes, despues)` en cuanto lo mueve, para que la
    interfaz no se quede con rutas viejas aunque algo falle a medias."""
    carpeta = Path(carpeta)
    hecho = Organizado()
    propios = [r for r in resultados if r.salida is not None and r.estado != FALLO
               and Path(r.salida).is_file() and _dentro(Path(r.salida), carpeta)]
    apartados: set[int] = set()
    if repetidos:
        progreso(0.0, "Buscando fotos y videos repetidos…")
        rep = buscar_repetidos(propios, cancel)
        for r in propios:
            if id(r) in rep:
                _queda, motivo = rep[id(r)]
                _mover(r, carpeta / CARPETA_REPETIDOS, hecho, al_mover)
                if motivo not in r.detalle:
                    r.detalle = f"{r.detalle} Apartado en «{CARPETA_REPETIDOS}»: {motivo}".strip()
                apartados.add(id(r))
                hecho.repetidos += 1
    if por_fecha:
        # una foto y sus archivos de ayuda comparten `origen`: van a la carpeta de la foto
        grupos: dict[str, list[ResultadoArchivo]] = defaultdict(list)
        for r in propios:
            if id(r) not in apartados:
                grupos[r.origen].append(r)
        total = max(1, len(grupos))
        for i, grupo in enumerate(grupos.values()):
            if cancel:
                cancel.comprobar()
            progreso(0.3 + 0.7 * i / total, f"Ordenando por fecha… {i + 1} de {len(grupos)}")
            f = fecha_de(grupo[0], hoy)
            destino = carpeta / carpeta_de_fecha(f)
            for r in grupo:
                _mover(r, destino, hecho, al_mover)
            if f is None:
                hecho.sin_fecha += len(grupo)
            else:
                hecho.por_fecha += len(grupo)
    progreso(1.0, "Listo.")
    return hecho


def _dentro(ruta: Path, carpeta: Path) -> bool:
    try:
        ruta.resolve().relative_to(carpeta.resolve())
        return True
    except (ValueError, OSError):
        return False
