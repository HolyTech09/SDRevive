"""Comprobacion de la carpeta de salida: nunca se escribe en el medio que se rescata.

Regla del diseno: "todo sale a otra carpeta". Escribir archivos nuevos en la misma
tarjeta dañada puede pisar justo los datos borrados o perdidos que aun se podian
recuperar. Estas funciones solo consultan rutas; no abren ni modifican nada.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Iterable, Optional

_EXTRAIBLE = 2      # DRIVE_REMOVABLE de Windows


def unidad_de(ruta: Path) -> str:
    """Unidad ("E:") donde esta de verdad `ruta` (resolviendo enlaces), en mayusculas."""
    try:
        real = os.path.realpath(str(ruta))
    except OSError:
        real = os.path.abspath(str(ruta))
    return os.path.splitdrive(real)[0].upper()


def es_extraible(unidad: str) -> bool:
    """True si `unidad` ("E:") es un medio extraible (tarjeta, memoria USB)."""
    if os.name != "nt" or len(unidad) != 2 or unidad[1] != ":":
        return False
    try:
        import ctypes
        return ctypes.windll.kernel32.GetDriveTypeW(unidad + "\\") == _EXTRAIBLE
    except Exception:     # noqa: BLE001 - si no se puede saber, no se bloquea
        return False


def _misma_ruta(a: Path, b: Path) -> bool:
    try:
        return os.path.normcase(os.path.realpath(str(a))) == os.path.normcase(os.path.realpath(str(b)))
    except OSError:
        return False


def motivo_salida_insegura(origenes: Iterable[Path], salida: Path,
                           misma_carpeta: bool = True) -> Optional[str]:
    """Texto (para el usuario) de por que no conviene guardar en `salida`, o None.

    - Siempre: la salida esta en la misma tarjeta o memoria extraible que algun
      archivo de origen.
    - Si `misma_carpeta`: la salida es la carpeta donde esta algun origen.
    """
    salida = Path(salida)
    unidad_salida = unidad_de(salida)
    extraible: Optional[bool] = None
    for origen in origenes:
        origen = Path(origen)
        if unidad_salida and unidad_de(origen) == unidad_salida:
            if extraible is None:
                extraible = es_extraible(unidad_salida)
            if extraible:
                return (f"La carpeta de salida está en la misma tarjeta o memoria ({unidad_salida}) que los "
                        "archivos que quieres rescatar. Guardar ahí podría pisar datos que todavía se "
                        "pueden recuperar. Elige una carpeta de tu computadora.")
        if misma_carpeta and _misma_ruta(origen.parent, salida):
            return ("La carpeta de salida es la misma donde están los archivos originales. "
                    "Elige otra carpeta para que los resultados no se mezclen con los originales.")
    return None


# --------------------------------------------------------------------------
# Programas que se lanzan: siempre los de Windows y el ffmpeg propio
# --------------------------------------------------------------------------
# La aplicacion corre como administrador (necesita leer la tarjeta en crudo). Por eso nunca se
# busca un programa por su nombre (Windows miraria antes en la carpeta del programa y en el
# PATH) ni se hace caso a variables de entorno del usuario que digan que ejecutable usar:
# cualquier programa sin permisos podria poner ahi el suyo y correria como administrador.

def _carpeta_windows(sistema: bool) -> Path:
    if os.name == "nt":
        try:
            import ctypes
            buf = ctypes.create_unicode_buffer(260)
            f = ctypes.windll.kernel32.GetSystemDirectoryW if sistema else ctypes.windll.kernel32.GetWindowsDirectoryW
            if f(buf, 260):
                return Path(buf.value)
        except Exception:     # noqa: BLE001
            pass
    return Path(r"C:\Windows\System32" if sistema else r"C:\Windows")


_PROGRAMAS = {
    "diskpart": ("System32", "diskpart.exe"),
    "chkdsk": ("System32", "chkdsk.exe"),
    "powershell": ("System32", r"WindowsPowerShell\v1.0\powershell.exe"),
    "explorer": ("Windows", "explorer.exe"),
}


def programa_de_windows(nombre: str) -> str:
    """Ruta completa del programa de Windows `nombre` (diskpart, chkdsk, powershell, explorer).
    Si ya es una ruta completa, se deja como esta."""
    if Path(nombre).is_absolute():
        return nombre
    clave = Path(nombre).stem.lower()
    if clave not in _PROGRAMAS:
        raise ValueError(f"programa no permitido: {nombre}")
    donde, archivo = _PROGRAMAS[clave]
    return str(_carpeta_windows(donde == "System32") / archivo)


def entorno_powershell() -> dict:
    """Entorno para PowerShell como administrador: sus modulos (Get-Disk…) solo de la carpeta
    de Windows, no de Documentos del usuario, donde cualquiera podria dejar uno falso."""
    entorno = dict(os.environ)
    entorno["PSModulePath"] = str(_carpeta_windows(True) / r"WindowsPowerShell\v1.0\Modules")
    return entorno


def ruta_ffmpeg() -> Optional[str]:
    """El ffmpeg que viene con la aplicacion (imageio-ffmpeg), sin hacer caso a
    IMAGEIO_FFMPEG_EXE ni al PATH. Fuera del ejecutable empaquetado, si no esta, el que
    encuentre imageio-ffmpeg (solo para desarrollar)."""
    import sys
    try:
        from imageio_ffmpeg import _utils
        exe = Path(_utils._get_bin_dir()) / _utils.FNAME_PER_PLATFORM[_utils.get_platform()]
        if exe.is_file():
            return str(exe)
        if not getattr(sys, "frozen", False):
            return _utils._get_ffmpeg_exe()
    except Exception:     # noqa: BLE001
        pass
    return None


# ffmpeg solo puede abrir archivos de este equipo y las tuberias que le damos: un video hostil
# que en realidad sea una lista de reproduccion (HLS, concat…) no puede hacerle leer otros
# archivos ni conectarse a internet. Va delante de cada «-i».
SOLO_LOCAL = ("-protocol_whitelist", "file,pipe")
