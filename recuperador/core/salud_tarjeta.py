"""Revisar y reparar tarjetas SD, memorias USB y discos externos.

Es la UNICA parte de la aplicacion que escribe en una tarjeta, y solo despues de que
exista una copia .img completa de ESA tarjeta (o de que la propia aplicacion la haya
borrado ya antes, ver `_sello`). Lo que hace, de menos a mas invasivo:

  diagnosticar         solo lee: si Windows la ve en solo lectura, si el sistema de
                       archivos quedo «sucio» (la camara se apago a media escritura),
                       si las dos copias de la FAT difieren, sectores malos de la copia
                       y velocidad de lectura
  quitar_solo_lectura  borra el atributo de solo lectura de Windows (diskpart)
  corregir             chkdsk /f sobre sus unidades: arregla FAT/exFAT sin formatear
  probar               escribe toda la tarjeta (o una muestra) con un patron que lleva
                       dentro su propia posicion y luego lo lee: asi se ven las tarjetas
                       falsas (que dicen medir mas de lo que miden y repiten o pierden
                       lo escrito), las zonas que ya no aceptan escrituras y la
                       velocidad sostenida de escritura (la que necesita una camara al
                       grabar video). Lo mismo que hacen H2testw y F3. BORRA TODO.
  formatear            tabla MBR nueva, una particion alineada a 4 MiB y FAT32 (hasta
                       32 GB) o exFAT (mas grandes), como manda la norma SD; si la
                       tarjeta resulto falsa, la particion se deja del tamaño real.

Nunca se toca el disco de Windows ni un disco interno: solo USB, SD y MMC.

La escritura y la lectura van detras de un objeto «dispositivo» (tam, leer, escribir,
cerrar) que se puede inyectar: asi el motor se prueba con una tarjeta simulada.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import queue
import secrets
import struct
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import Callable, Optional

import numpy as np

from .seguridad import programa_de_windows
from .tipos import Cancelado, Cancelador, Disco, ProgresoCb, sin_progreso

SECTOR = 512
MIB = 1024 * 1024
BLOQUE = MIB                    # unidad de la prueba de escritura
_LIMITE_FAT32 = 32 * 1000 ** 3  # la norma SD: hasta 32 GB FAT32 (SDHC), mas grande exFAT (SDXC)
_ALINEAR_KB = 4096              # las tarjetas borran en bloques de 4 MiB
_LIMITE_ES_S = 30.0             # una escritura o lectura que tarda mas se da por colgada
_FALLOS_SEGUIDOS = 8            # escrituras fallidas seguidas: la tarjeta dejo de aceptar datos
_VENTANA_VELOCIDAD = 32 * MIB   # la velocidad sostenida se mide en tramos de este tamaño
_NO_VENTANA = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_MAGIA = b"SDRV"

# Bitrate aproximado que necesita una camara al grabar (MB/s). La norma SD define las clases
# de velocidad justo para esto: clase 4 = 4 MB/s, clase 10 = 10 MB/s, U3 = 30 MB/s sostenidos.
NECESIDAD_VIDEO = (("Video VGA o HD de cámara compacta", 2.0), ("Full HD", 6.0), ("4K", 30.0))


class TarjetaNoApta(RuntimeError):
    """La operacion no se puede hacer sobre ese disco (es de Windows, es interno...)."""


class SinCopia(RuntimeError):
    """Se pidio escribir en la tarjeta sin una copia completa y comprobada de ella."""


class CopiaConHuecos(SinCopia):
    """La copia esta terminada pero tiene zonas que no se pudieron leer: escribir en la tarjeta
    quita la ultima oportunidad de leerlas con otro lector. Hace falta un si aparte."""


# --------------------------------------------------------------------------
# Seguridad: a que disco se le puede escribir
# --------------------------------------------------------------------------

def comprobar_apta(disco: Disco) -> None:
    """Lanza TarjetaNoApta si `disco` no es una tarjeta o memoria externa."""
    if disco.sistema:
        raise TarjetaNoApta("Ese es el disco donde está Windows: no se toca.")
    if not disco.removible:
        raise TarjetaNoApta("Solo se reparan tarjetas, memorias USB y discos externos, "
                            "no los discos internos del equipo.")
    if disco.tam <= 0:
        raise TarjetaNoApta("Windows no da el tamaño de ese disco: no se puede reparar a ciegas.")


def _ruta_sello(copia: Path) -> Path:
    return Path(str(copia) + ".sdrevive.json")


_TOPE_METADATOS = 256 * MIB      # lo mas que se compara entero (las FAT de 32 GB son unos 8 MB)


def _vista(leer: Callable[[int, int], bytes], tam: int):
    """La tarjeta (o su copia) como si fueran bytes en memoria, para el lector de volumenes."""
    class _Vista:
        def __len__(self):
            return tam

        def __getitem__(self, s):
            a, b = max(0, s.start or 0), min(tam, s.stop if s.stop is not None else tam)
            if b <= a:
                return b""
            # un disco crudo solo deja leer sectores enteros
            a0, b0 = a // SECTOR * SECTOR, min(tam, -(-b // SECTOR) * SECTOR)
            return leer(a0, b0 - a0)[a - a0:b - a0]
    return _Vista()


def regiones_indice(leer: Callable[[int, int], bytes], tam: int) -> list[tuple[int, int]]:
    """Donde vive el indice de la tarjeta: el primer y el ultimo MiB (tablas y arranques) y, de
    cada volumen FAT/exFAT, el arranque, las FAT y la carpeta raiz (en exFAT, ademas, el mapa de
    clusteres ocupados). Una foto nueva, borrada o movida cambia algo de aqui, aunque sus datos
    caigan lejos de cualquier muestra. (pos, largo), alineado a sectores."""
    regiones = [(0, min(MIB, tam)), (max(0, tam - MIB), min(MIB, tam))]
    try:
        from . import sistema_archivos as sa
        vista = _vista(leer, tam)
        for parte in sa.localizar_particiones(vista)[:4]:
            p = sa._parametros(vista, parte.inicio, tam)
            if p is None:
                continue
            regiones.append((p["base"], p["inicio_datos"] - p["base"]))
            if p["cluster_raiz"] >= 2:
                raiz = p["inicio_datos"] + (p["cluster_raiz"] - 2) * p["tam_cluster"]
                regiones.append((raiz, p["tam_cluster"]))
                if p["tipo"] == "EXFAT" and raiz < tam:
                    bloque = leer(raiz, min(p["tam_cluster"], tam - raiz) // SECTOR * SECTOR)
                    for k in range(0, len(bloque) - 31, 32):
                        if bloque[k] == 0x81:          # mapa de bits de asignacion
                            c, largo = struct.unpack_from("<IQ", bloque, k + 20)
                            if c >= 2:
                                regiones.append((p["inicio_datos"] + (c - 2) * p["tam_cluster"], largo))
    except (OSError, ValueError, struct.error):
        pass
    limpias: list[tuple[int, int]] = []
    total = 0
    for a, n in regiones:
        a = max(0, a) // SECTOR * SECTOR
        fin = min(tam, -(-(a + max(0, n)) // SECTOR) * SECTOR)
        if fin > a and total + (fin - a) <= _TOPE_METADATOS and (a, fin - a) not in limpias:
            limpias.append((a, fin - a))
            total += fin - a
    return limpias


def _trozos(regiones: list[tuple[int, int]]):
    for a, n in regiones:
        for pos in range(a, a + n, MIB):
            yield pos, min(MIB, a + n - pos)


def _huella(leer: Callable[[int, int], bytes], tam: int) -> str:
    """Huella del indice de la tarjeta (`regiones_indice`). Si una lectura falla, la huella
    sale distinta: ante la duda, el sello no vale."""
    h = hashlib.sha256()
    for pos, n in _trozos(regiones_indice(leer, tam)):
        h.update(pos.to_bytes(8, "little"))
        try:
            h.update(leer(pos, n))
        except OSError:
            h.update(b"\x00ilegible" + secrets.token_bytes(8))
    return h.hexdigest()


def sellar(disco: Disco, copia: Path, leer: Callable[[int, int], bytes]) -> None:
    """Anota junto a la copia que la tarjeta ya fue escrita por esta aplicacion, con la huella
    de su indice tal como quedo. Sin esto, tras formatear ya no coincidiria con la copia y no se
    podria seguir reparando (probar y despues formatear, por ejemplo). Si despues se graba,
    borra o mueve cualquier archivo, el indice cambia y el sello deja de valer."""
    dato = {"tam": disco.tam, "nombre": disco.nombre, "huella": _huella(leer, disco.tam),
            "cuando": time.strftime("%Y-%m-%d %H:%M:%S")}
    _ruta_sello(copia).write_text(json.dumps(dato, ensure_ascii=False), encoding="utf-8")


def _sello_vale(disco: Disco, copia: Path, leer: Callable[[int, int], bytes]) -> bool:
    try:
        dato = json.loads(_ruta_sello(copia).read_text(encoding="utf-8"))
        return int(dato["tam"]) == disco.tam and dato["huella"] == _huella(leer, disco.tam)
    except (OSError, ValueError, KeyError, TypeError):
        return False


def bytes_sin_copiar(copia: Path) -> Optional[int]:
    """Cuanto de la tarjeta no se pudo leer al copiarla (segun su mapa). None si no hay mapa."""
    from . import discos
    try:
        mapa, _g = discos._Mapa.cargar(discos._ruta_mapa(Path(copia)))
    except (OSError, ValueError):
        return None
    return sum(b - a for a, b in mapa.zonas(discos.MALO))


def copia_completa(disco: Disco, copia: Path, leer: Callable[[int, int], bytes],
                   muestras: int = 128) -> bool:
    """¿`copia` es una copia TERMINADA de ESTA tarjeta, tal como esta AHORA? Mide lo mismo, su
    mapa dice que la copia acabo, el indice entero (`regiones_indice`: tablas, FAT, raiz) es
    identico y unos sectores repartidos (con contenido) coinciden con la tarjeta. Comparar el
    indice entero es lo que pilla una copia vieja de la misma tarjeta con fotos nuevas."""
    from . import discos
    copia = Path(copia)
    try:
        if not copia.is_file() or copia.stat().st_size != disco.tam:
            return False
        mapa, general = discos._Mapa.cargar(discos._ruta_mapa(copia))
    except (OSError, ValueError):
        return False
    if mapa.total != disco.tam or general != discos.HECHO:
        return False
    hechas = [(a, b) for a, b in mapa.zonas(discos.HECHO) if b - a >= SECTOR]
    if not hechas:
        return False
    puntos: list[int] = []
    for a, b in hechas:
        a = (a + SECTOR - 1) // SECTOR * SECTOR
        n = (b - a) // SECTOR
        if n > 0:
            puntos += [a + (k * (n - 1) // max(1, muestras - 1)) * SECTOR for k in range(muestras)]
    puntos = sorted(set(puntos))
    paso = max(1, len(puntos) // (4 * muestras))
    comparados = con_datos = 0
    with open(copia, "rb") as f:
        def igual(pos: int, n: int) -> Optional[bool]:
            try:
                del_disco = leer(pos, n)
            except OSError:
                return None
            f.seek(pos)
            return f.read(n) == del_disco
        for pos, n in _trozos(regiones_indice(leer, disco.tam)):
            if igual(pos, n) is False:
                return False
        for pos in puntos[::paso]:
            try:
                del_disco = leer(pos, SECTOR)
            except OSError:
                continue
            f.seek(pos)
            if f.read(SECTOR) != del_disco:
                return False
            comparados += 1
            con_datos += any(del_disco)
    return comparados > 0 and con_datos > 0


def _legible(n: int) -> str:
    for unidad, tam in (("GB", 1000 ** 3), ("MB", 1000 ** 2), ("KB", 1000)):
        if n >= tam:
            return f"{n / tam:.1f} {unidad}".replace(".0 ", " ")
    return f"{n} bytes"


def exigir_copia(disco: Disco, copia: Optional[Path], leer: Callable[[int, int], bytes],
                 aceptar_huecos: bool = False) -> None:
    """Lanza SinCopia salvo que haya copia completa de esta tarjeta o el sello de que ya
    la escribio esta aplicacion despues de copiarla. Si la copia tiene zonas que no se pudieron
    leer, lanza CopiaConHuecos salvo `aceptar_huecos` (la persona lo confirmo con la cifra)."""
    comprobar_apta(disco)
    if copia is None:
        raise SinCopia("Antes de reparar hay que copiar la tarjeta entera («Rescatar fotos»): "
                       "reparar escribe en ella y puede borrar lo que no se haya rescatado.")
    copia = Path(copia)
    if _sello_vale(disco, copia, leer):
        return
    if not copia_completa(disco, copia, leer):
        raise SinCopia(f"La copia {copia.name} no es una copia completa de esta tarjeta tal como "
                       "está ahora (no está terminada, es de otra tarjeta o la tarjeta cambió "
                       "después, por ejemplo con fotos nuevas). Cópiala otra vez en «Rescatar fotos».")
    faltan = bytes_sin_copiar(copia) or 0
    if faltan and not aceptar_huecos:
        raise CopiaConHuecos(f"A la copia {copia.name} le faltan {_legible(faltan)} que no se pudieron "
                             "leer. Si escribes en la tarjeta, ya no se podrán intentar con otro lector.")


# --------------------------------------------------------------------------
# Dispositivo real (\\.\PhysicalDriveN) con limite de tiempo
# --------------------------------------------------------------------------

class _Hilo:
    """Hace las E/S en otro hilo: una tarjeta que se cuelga no congela la aplicacion."""

    def __init__(self, f) -> None:
        self.f = f
        self.pedidos: queue.Queue = queue.Queue()
        self.respuestas: queue.Queue = queue.Queue()
        threading.Thread(target=self._bucle, daemon=True).start()

    def _bucle(self) -> None:
        while True:
            p = self.pedidos.get()
            if p is None:
                return
            op, pos, x = p
            try:
                self.f.seek(pos)
                if op == "r":
                    d = self.f.read(x)
                    if d is None or len(d) != x:
                        raise OSError(f"lectura corta en {pos}")
                    self.respuestas.put((True, d))
                else:
                    n = self.f.write(x)
                    if n != len(x):
                        raise OSError(f"escritura corta en {pos}")
                    self.respuestas.put((True, None))
            except OSError as e:
                self.respuestas.put((False, e))

    def hacer(self, op: str, pos: int, x, limite: float):
        self.pedidos.put((op, pos, x))
        try:
            bien, valor = self.respuestas.get(timeout=limite)
        except queue.Empty:
            raise OSError(f"la tarjeta no respondió en {limite:g} s") from None
        if not bien:
            raise valor
        return valor

    def cerrar(self) -> None:
        self.pedidos.put(None)
        try:
            self.f.close()
        except OSError:
            pass


class DispositivoDisco:
    """La tarjeta abierta para leer y escribir. Solo despues de `diskpart clean` (sin
    volumenes montados Windows deja escribir en todos sus sectores)."""

    def __init__(self, disco: Disco, escribir: bool = False) -> None:
        self.tam = disco.tam // SECTOR * SECTOR
        modo = "r+b" if escribir else "rb"
        try:
            f = open(rf"\\.\PhysicalDrive{disco.numero}", modo, buffering=0)
        except PermissionError as e:
            raise PermissionError("No hay permiso para usar la tarjeta. Abre el programa con "
                                  "clic derecho → «Ejecutar como administrador».") from e
        self._h = _Hilo(f)

    def leer(self, pos: int, n: int) -> bytes:
        return self._h.hacer("r", pos, n, _LIMITE_ES_S)

    def escribir(self, pos: int, datos: bytes) -> None:
        self._h.hacer("w", pos, datos, _LIMITE_ES_S)

    def cerrar(self) -> None:
        self._h.cerrar()


# --------------------------------------------------------------------------
# Herramientas de Windows
# --------------------------------------------------------------------------

def _ejecutar(args: list[str], entrada: Optional[str] = None, limite: float = 600) -> tuple[int, str]:
    args = [programa_de_windows(args[0]), *args[1:]]
    r = subprocess.run(args, input=entrada.encode("utf-8") if entrada else None, capture_output=True,
                       timeout=limite, creationflags=_NO_VENTANA, stdin=None if entrada else subprocess.DEVNULL)
    texto = (r.stdout or b"").decode("cp850", "replace") + (r.stderr or b"").decode("cp850", "replace")
    return r.returncode, texto


def _diskpart(lineas: list[str], limite: float = 600) -> str:
    """Las ordenes van por la entrada estandar, sin guion en %TEMP%: un archivo alli lo podria
    cambiar otro programa (sin permisos de administrador) antes de que diskpart lo lea."""
    codigo, texto = _ejecutar([programa_de_windows("diskpart")], entrada="\n".join(lineas) + "\nexit\n",
                              limite=limite)
    if codigo != 0:
        raise OSError("Windows (diskpart) no pudo terminar: " + texto.strip()[-400:])
    return texto


def estado_windows(disco: Disco) -> dict:
    """Lo que Windows sabe de la tarjeta: solo lectura y salud de sus volumenes."""
    if os.name != "nt":
        return {}
    from . import discos
    guion = (f"$d = Get-Disk -Number {disco.numero}; "
             f"$v = @(Get-Partition -DiskNumber {disco.numero} -ErrorAction SilentlyContinue | "
             "Get-Volume -ErrorAction SilentlyContinue | Select-Object DriveLetter,FileSystem,HealthStatus); "
             "[pscustomobject]@{SoloLectura=[bool]$d.IsReadOnly; Salud=[string]$d.HealthStatus; "
             "Volumenes=$v} | ConvertTo-Json -Depth 4 -Compress")
    filas = discos._powershell(guion)
    return filas[0] if filas else {}


def guion_formato(numero: int, tam: int, etiqueta: str = "SDREVIVE",
                  tam_particion: Optional[int] = None, sistema: str = "auto") -> list[str]:
    """Ordenes de diskpart para dejar la tarjeta como de fabrica (norma SD)."""
    if sistema == "auto":
        sistema = "fat32" if (tam_particion or tam) <= _LIMITE_FAT32 else "exfat"
    if sistema not in ("fat32", "exfat"):
        raise ValueError(f"sistema de archivos no admitido: {sistema}")
    etiqueta = "".join(c for c in etiqueta.upper() if c.isalnum() or c in "_-")[:11] or "SDREVIVE"
    crear = "create partition primary"
    if tam_particion:
        crear += f" size={max(1, tam_particion // MIB - _ALINEAR_KB // 1024)}"
    return [f"select disk {numero}", "attributes disk clear readonly", "clean",
            crear + f" align={_ALINEAR_KB}", f'format fs={sistema} quick label="{etiqueta}"', "assign"]


# --------------------------------------------------------------------------
# Diagnostico (solo lee)
# --------------------------------------------------------------------------

def revisar_sistema_archivos(leer: Callable[[int, int], bytes], tam: int) -> dict:
    """Mira el volumen FAT32/exFAT (en la tarjeta o en su copia, solo leyendo): tipo, si quedo
    «sucio» y, en FAT32, cuantos sectores difieren entre las dos copias de la FAT."""
    from . import sistema_archivos as sa

    vista = _vista(leer, tam)
    partes = sa.localizar_particiones(vista)
    if not partes:
        return {"tipo": None, "problemas": ["No se encontró ninguna partición ni sistema de archivos."]}
    p = sa._parametros(vista, partes[0].inicio, tam)
    if p is None:
        return {"tipo": None, "problemas": ["La partición no tiene un FAT32 ni exFAT que se pueda leer."]}
    info = {"tipo": p["tipo"], "sucio": False, "fats_distintas": 0, "problemas": []}
    base = partes[0].inicio
    if p["tipo"] == "exFAT":
        banderas = struct.unpack_from("<H", leer(base, SECTOR), 106)[0]
        info["sucio"] = bool(banderas & 0x0002)
    elif p["tipo"] == "FAT32":
        fat1 = struct.unpack_from("<I", leer(p["inicio_fat"], 8), 4)[0]
        info["sucio"] = not (fat1 & 0x08000000)
        if p["n_fats"] >= 2:
            paso = 64 * SECTOR
            for desp in range(0, p["tam_fat"], paso):
                n = min(paso, p["tam_fat"] - desp)
                a, b = leer(p["inicio_fat"] + desp, n), leer(p["inicio_fat"] + p["tam_fat"] + desp, n)
                if a != b:
                    info["fats_distintas"] += sum(a[i:i + SECTOR] != b[i:i + SECTOR] for i in range(0, n, SECTOR))
    if info["sucio"]:
        info["problemas"].append("El sistema de archivos quedó a medio escribir (la cámara se cortó "
                                 "mientras grababa). «Corregir» lo arregla.")
    if info["fats_distintas"]:
        info["problemas"].append(f"Las dos copias de la tabla de archivos no coinciden en "
                                 f"{info['fats_distintas']} sectores. «Corregir» lo arregla.")
    return info


def diagnosticar(disco: Disco, copia: Optional[Path] = None, *, dispositivo=None,
                 progreso: ProgresoCb = sin_progreso) -> dict:
    """Revision que SOLO LEE. Devuelve un dict con lo encontrado y `consejos` en español."""
    comprobar_apta(disco)
    propio = dispositivo is None
    win: dict = {}
    if propio:
        progreso(0.05, "Preguntando a Windows por la tarjeta…")
        try:
            win = estado_windows(disco)
        except OSError:
            win = {}
        dispositivo = DispositivoDisco(disco)
    r: dict = {"tam": disco.tam, "solo_lectura": bool(win.get("SoloLectura")), "consejos": []}
    try:
        progreso(0.2, "Midiendo la velocidad de lectura…")
        tam = dispositivo.tam
        trozo, total, t0 = 4 * MIB, min(64 * MIB, tam // 2), time.perf_counter()
        inicio = (tam // 2) // MIB * MIB
        leido = 0
        try:
            while leido < total:
                dispositivo.leer(inicio + leido, min(trozo, total - leido))
                leido += trozo
            r["lectura_mb_s"] = round(total / MIB / max(1e-6, time.perf_counter() - t0), 1)
        except OSError:
            r["lectura_mb_s"] = None
            r["consejos"].append("La tarjeta falla al leer en el medio: puede estar dañada.")
        progreso(0.5, "Revisando el sistema de archivos…")
        try:
            r["sistema_archivos"] = revisar_sistema_archivos(dispositivo.leer, tam)
        except OSError:
            r["sistema_archivos"] = {"tipo": None, "problemas": ["No se pudo leer el sistema de archivos."]}
    finally:
        if propio:
            dispositivo.cerrar()
    malos = None
    if copia is not None:
        from . import discos
        try:
            mapa, _g = discos._Mapa.cargar(discos._ruta_mapa(Path(copia)))
            malos = sum(b - a for a, b in mapa.zonas(discos.MALO))
        except (OSError, ValueError):
            malos = None
    r["bytes_ilegibles"] = malos
    if r["solo_lectura"]:
        r["consejos"].append("Windows la ve en solo lectura. Revisa la pestaña del lateral de la tarjeta "
                             "(debe estar hacia arriba). Si sigue así, «Quitar solo lectura». Si la "
                             "tarjeta se bloqueó por dentro, es que llegó al final de su vida: no tiene arreglo.")
    r["consejos"] += r["sistema_archivos"].get("problemas", [])
    if malos:
        r["consejos"].append(f"Al copiarla hubo {malos // SECTOR} sectores que no se pudieron leer: la tarjeta "
                             "se está estropeando. Úsala solo después de la prueba de escritura, o cámbiala.")
    if not r["consejos"]:
        r["consejos"].append("No se ve nada raro solo leyendo. Si la cámara se corta al grabar, la «Prueba de "
                             "escritura» dice si la tarjeta es falsa, si tiene zonas que ya no graban o si es "
                             "demasiado lenta para video.")
    progreso(1.0, "Revisión terminada")
    return r


# --------------------------------------------------------------------------
# Prueba de escritura (borra todo)
# --------------------------------------------------------------------------

def patron(indice: int, n: int = BLOQUE, sesion: int = 0) -> bytes:
    """Bloque `indice` de la prueba: cabecera con la marca, su propia posicion y la marca de
    esta prueba (`sesion`, al azar), y relleno que depende de ellas. Si la tarjeta devuelve el
    bloque de otra posicion, se nota; si al final se lee otra tarjeta, tambien."""
    sesion &= 0xFFFFFFFF
    k = np.arange(n // 8, dtype=np.uint64)
    with np.errstate(over="ignore"):
        x = (k * np.uint64(0x9E3779B97F4A7C15)) ^ (np.uint64(indice + 1) * np.uint64(0xD1B54A32D192ED03))
        x ^= np.uint64(sesion) * np.uint64(0x94D049BB133111EB)
        x ^= x >> np.uint64(29)
    datos = bytearray(x.tobytes())
    datos[:16] = _MAGIA + struct.pack("<QI", indice, sesion)
    return bytes(datos)


def _de_quien(datos: bytes) -> Optional[int]:
    """Si `datos` es un bloque de la prueba, de que posicion."""
    if datos[:4] != _MAGIA:
        return None
    return struct.unpack_from("<Q", datos, 4)[0]


def _es_de_la_sesion(datos: bytes, indice: Optional[int], sesion: int) -> bool:
    """¿`datos` es un bloque escrito por la prueba `sesion` (en la posicion `indice`, si se da)?"""
    if len(datos) < 16 or datos[:4] != _MAGIA or struct.unpack_from("<I", datos, 12)[0] != sesion & 0xFFFFFFFF:
        return False
    return indice is None or struct.unpack_from("<Q", datos, 4)[0] == indice


def _muestra(n: int) -> list[int]:
    """Bloques de la prueba rapida: los extremos, cada potencia de dos (donde las tarjetas
    falsas suelen dar la vuelta) y un reparto uniforme."""
    s = set(range(min(n, 16))) | set(range(max(0, n - 16), n))
    p = 1
    while p < n:
        s |= {p - 1, p, min(n - 1, p + 1)}
        p *= 2
    s |= {i * (n - 1) // 255 for i in range(256)} if n > 1 else set()
    return sorted(i for i in s if 0 <= i < n)


def probar_escritura(dispositivo, progreso: ProgresoCb = sin_progreso, cancel: Optional[Cancelador] = None,
                     completa: bool = True, sesion: int = 0) -> dict:
    """Escribe el patron en la tarjeta (entera o una muestra) y lo vuelve a leer.

    Devuelve: capacidad_real (bytes que guardan bien desde el principio), bloques probados,
    malos, que no aceptaron escritura y repetidos (la tarjeta devolvio otro bloque: falsa),
    donde dejo de aceptar escrituras (si paso), y velocidades de escritura y lectura
    (media y la minima sostenida, en MB/s)."""
    cancel = cancel or Cancelador()
    n = dispositivo.tam // BLOQUE
    if n == 0:
        raise ValueError("la tarjeta es demasiado pequeña para la prueba")
    indices = list(range(n)) if completa else _muestra(n)
    total = len(indices)
    sin_escribir: set[int] = set()
    dejo_en: Optional[int] = None
    seguidos = 0
    tiempos: list[tuple[int, float]] = []          # (bytes, segundos) por bloque escrito seguido
    t_total = time.perf_counter()
    for j, i in enumerate(indices):
        if cancel.cancelado:
            raise Cancelado()
        t0 = time.perf_counter()
        try:
            dispositivo.escribir(i * BLOQUE, patron(i, sesion=sesion))
            seguidos = 0
            tiempos.append((BLOQUE, time.perf_counter() - t0))
        except OSError:
            sin_escribir.add(i)
            seguidos += 1
            if seguidos >= _FALLOS_SEGUIDOS:
                dejo_en = indices[j - seguidos + 1] * BLOQUE
                sin_escribir.update(indices[j + 1:])
                break
        if j % 16 == 0:
            progreso(0.5 * (j + 1) / total, f"Escribiendo: {j + 1} de {total} MB")
    seg_escritura = time.perf_counter() - t_total

    malos: set[int] = set(sin_escribir)
    repetidos = 0
    periodo = 0                                    # cada cuanto se repite una falsa que da la vuelta
    leidos = 0
    t_lect = time.perf_counter()
    for j, i in enumerate(indices):
        if cancel.cancelado:
            raise Cancelado()
        if i in sin_escribir:
            continue
        try:
            datos = dispositivo.leer(i * BLOQUE, BLOQUE)
            leidos += 1
        except OSError:
            malos.add(i)
            continue
        if datos != patron(i, sesion=sesion):
            malos.add(i)
            otro = _de_quien(datos)
            if otro is not None and otro != i:
                repetidos += 1
                periodo = math.gcd(periodo, abs(otro - i))
        if j % 16 == 0:
            progreso(0.5 + 0.5 * (j + 1) / total, f"Comprobando: {j + 1} de {total} MB")
    seg_lectura = time.perf_counter() - t_lect

    # capacidad real: hasta el primer bloque probado que falla (en la prueba rapida, hasta el
    # ultimo bueno anterior: lo que hay entre los dos no se probo)
    capacidad = n * BLOQUE
    anterior_bueno = -1
    for i in indices:
        if i in malos:
            capacidad = (anterior_bueno + 1) * BLOQUE
            break
        anterior_bueno = i

    if periodo:
        # la que da la vuelta: lo escrito despues pisa el principio, que por eso se lee mal;
        # lo que de verdad guarda es lo que mide una vuelta
        capacidad = min(n, periodo) * BLOQUE
    despues = [i for i in indices if i * BLOQUE >= capacidad]
    todo_malo_despues = bool(despues) and all(i in malos for i in despues)

    escrito = sum(b for b, _s in tiempos)
    minima = None
    if completa and tiempos:
        acum_b = acum_s = 0.0
        for b, s in tiempos:
            acum_b += b
            acum_s += s
            if acum_b >= _VENTANA_VELOCIDAD:
                v = acum_b / MIB / max(1e-6, acum_s)
                minima = v if minima is None else min(minima, v)
                acum_b = acum_s = 0.0
    progreso(1.0, "Prueba terminada")
    return {
        "completa": completa, "tam": dispositivo.tam, "probados": total,
        "malos": len(malos), "sin_escribir": len(sin_escribir), "repetidos": repetidos,
        "capacidad_real": capacidad, "dejo_de_escribir_en": dejo_en,
        "todo_malo_despues": todo_malo_despues,
        "escritura_mb_s": round(escrito / MIB / max(1e-6, seg_escritura), 1) if escrito else None,
        "escritura_minima_mb_s": round(minima, 1) if minima is not None else None,
        "lectura_mb_s": round(leidos * BLOQUE / MIB / max(1e-6, seg_lectura), 1) if leidos else None,
    }


def veredicto(r: dict) -> tuple[str, list[str]]:
    """('sana' | 'lenta' | 'falsa' | 'dañada', explicaciones en español) de una prueba."""
    gb = lambda b: f"{b / 1000 ** 3:.1f} GB"   # noqa: E731
    textos: list[str] = []
    # falsa: devuelve bloques de otra posicion, o todo funciona hasta un punto y nada despues
    # (las que pierden lo escrito lo aceptan sin quejarse; una gastada da error al escribir)
    if r["repetidos"] or (r["todo_malo_despues"] and not r["sin_escribir"]
                          and 0 < r["capacidad_real"] < r["tam"] * 0.9):
        textos.append(f"La tarjeta es falsa: dice medir {gb(r['tam'])} pero solo guarda bien "
                      f"{gb(r['capacidad_real'])}. Lo que se graba después se pierde o pisa lo anterior. "
                      "Al formatear se puede dejar del tamaño real para usarla sin perder nada.")
        estado = "falsa"
    elif r["malos"]:
        donde = r["dejo_de_escribir_en"]
        textos.append(f"{r['malos']} MB de la tarjeta no guardan bien lo que se escribe"
                      + (f"; a partir de {gb(donde)} dejó de aceptar datos." if donde is not None else ".")
                      + " Por eso la cámara se corta al grabar. Lo seguro es cambiarla.")
        estado = "dañada"
    else:
        estado = "sana"
        textos.append("Todo lo escrito se leyó igual: la tarjeta guarda bien." if r["completa"] else
                      "La muestra se escribió y se leyó bien. La prueba completa revisa cada MB.")
    v = r.get("escritura_minima_mb_s") or r.get("escritura_mb_s")
    if v is not None:
        sirve = [nombre for nombre, mb in NECESIDAD_VIDEO if v >= mb]
        if estado == "sana" and v < NECESIDAD_VIDEO[0][1]:
            estado = "lenta"
        textos.append(f"Escribe a {v:g} MB/s sostenidos. "
                      + (f"Alcanza para: {', '.join(sirve)}." if sirve else
                         "Es demasiado lenta para grabar video: la cámara se cortará."))
    return estado, textos


# --------------------------------------------------------------------------
# Operaciones que escriben (todas piden la copia antes)
# --------------------------------------------------------------------------

def _leer_disco(disco: Disco) -> Callable[[int, int], bytes]:
    """Lector de solo lectura para la comprobacion de la copia y el sello."""
    from . import discos
    lector = discos._LectorDisco(disco)
    return lector.leer


def quitar_solo_lectura(disco: Disco, copia: Optional[Path], *, leer=None, diskpart=_diskpart,
                        estado=estado_windows, aceptar_huecos: bool = False) -> dict:
    """Quita el atributo de solo lectura de Windows. Si la tarjeta sigue bloqueada es que se
    bloqueo por dentro (fin de vida) o que tiene la pestaña puesta: eso no lo arregla nadie."""
    exigir_copia(disco, copia, leer or _leer_disco(disco), aceptar_huecos)
    diskpart([f"select disk {disco.numero}", "attributes disk clear readonly"])
    if copia is not None:
        sellar(disco, Path(copia), leer or _leer_disco(disco))
    sigue = bool((estado(disco) or {}).get("SoloLectura"))
    return {"quitado": not sigue,
            "texto": ("Ya no está en solo lectura." if not sigue else
                      "Sigue en solo lectura. Mira la pestaña del lateral de la tarjeta; si está bien puesta, "
                      "la tarjeta se bloqueó por dentro para proteger los datos: es el final de su vida. "
                      "Lo que tenía ya está en la copia; cámbiala.")}


def corregir(disco: Disco, copia: Optional[Path], *, leer=None, ejecutar=_ejecutar,
             aceptar_huecos: bool = False) -> dict:
    """chkdsk /f /x en cada unidad de la tarjeta: arregla FAT32/exFAT sin formatear."""
    leer = leer or _leer_disco(disco)
    exigir_copia(disco, copia, leer, aceptar_huecos)
    if not disco.letras:
        raise TarjetaNoApta("La tarjeta no tiene letra de unidad: Windows no reconoce su sistema de "
                            "archivos. Usa «Formatear» (lo que tenía ya está en la copia).")
    salida = []
    peor = 0
    for letra in disco.letras:
        codigo, texto = ejecutar([programa_de_windows("chkdsk"), letra.rstrip("\\"), "/f", "/x"])
        salida.append(texto)
        peor = max(peor, codigo)
    if copia is not None:
        sellar(disco, Path(copia), leer)      # chkdsk cambia la tabla: la tarjeta ya no es la copia
    textos = {0: "No había errores que corregir.", 1: "Se corrigieron los errores del sistema de archivos.",
              2: "Se hizo limpieza del sistema de archivos.",
              3: "Windows no pudo revisarla. Prueba «Formatear» (lo que tenía ya está en la copia)."}
    return {"codigo": peor, "texto": textos.get(peor, textos[3]), "detalle": "\n".join(salida)[-4000:]}


def formatear(disco: Disco, copia: Optional[Path], *, tam_particion: Optional[int] = None,
              etiqueta: str = "SDREVIVE", leer=None, diskpart=_diskpart, _comprobada: bool = False,
              aceptar_huecos: bool = False) -> dict:
    """Tabla nueva + una particion alineada + FAT32/exFAT. Con `tam_particion` (tarjeta falsa)
    se deja solo la parte que guarda bien."""
    leer = leer or _leer_disco(disco)
    if not _comprobada:
        exigir_copia(disco, copia, leer, aceptar_huecos)
    ordenes = guion_formato(disco.numero, disco.tam, etiqueta, tam_particion)
    diskpart(ordenes, limite=1800)
    if copia is not None:
        sellar(disco, Path(copia), leer)
    sistema = ordenes[4].split()[1].split("=")[1].upper()
    return {"sistema": "exFAT" if sistema == "EXFAT" else sistema,
            "tam_particion": tam_particion or disco.tam,
            "texto": f"Formateada en {'exFAT' if sistema == 'EXFAT' else sistema}"
                     + (f", dejando solo los {tam_particion / 1000 ** 3:.1f} GB que guardan bien." if tam_particion else ".")}


def _sigue_siendo_la_probada(leer: Callable[[int, int], bytes], r: dict, sesion: int) -> bool:
    """¿La tarjeta que hay ahora en el lector es la que se acaba de probar? Unos bloques que se
    escribieron bien tienen que llevar la marca de ESTA prueba."""
    n = max(0, r.get("capacidad_real", 0) // BLOQUE)
    if n == 0:
        return False
    for i in sorted({0, n // 3, n // 2, n - 1}):
        try:
            # una falsa que da la vuelta guarda alli otro bloque, pero tambien de esta prueba
            if not _es_de_la_sesion(leer(i * BLOQUE, SECTOR), None, sesion):
                return False
        except OSError:
            return False
    return True


def probar_y_dejar_lista(disco: Disco, copia: Optional[Path], progreso: ProgresoCb = sin_progreso,
                         cancel: Optional[Cancelador] = None, *, completa: bool = True, leer=None,
                         diskpart=_diskpart, abrir=None, aceptar_huecos: bool = False) -> dict:
    """Prueba de escritura entera y, al final, formato (del tamaño real si es falsa).

    Pasos: comprobar la copia → diskpart clean (sin volumenes Windows deja escribir en todo)
    → prueba → comprobar que sigue siendo la misma tarjeta → formato → sello. Si se cancela,
    la tarjeta queda sin formato: se avisa."""
    leer = leer or _leer_disco(disco)
    exigir_copia(disco, copia, leer, aceptar_huecos)
    sesion = secrets.randbits(32) | 1
    progreso(0.0, "Preparando la tarjeta (se borra todo)…")
    diskpart([f"select disk {disco.numero}", "attributes disk clear readonly", "clean"])
    dispositivo = (abrir or (lambda d: DispositivoDisco(d, escribir=True)))(disco)
    r: dict = {}
    try:
        r = probar_escritura(dispositivo, lambda f, m: progreso(0.02 + 0.93 * f, m), cancel, completa,
                             sesion=sesion)
    finally:
        dispositivo.cerrar()
        # ya esta borrada: aunque se cancele, despues se puede formatear sin la copia. Pero solo
        # si lo que hay en el lector es lo que escribio esta prueba (no otra tarjeta puesta a mitad)
        if copia is not None:
            primero = {"capacidad_real": BLOQUE}
            try:
                if _sigue_siendo_la_probada(leer, primero, sesion):
                    sellar(disco, Path(copia), leer)
            except OSError:
                pass
    if not _sigue_siendo_la_probada(leer, r, sesion):
        raise TarjetaNoApta("La tarjeta que hay ahora en el lector no es la que se acaba de probar "
                            "(¿se cambió a mitad?). No se formatea nada.")
    estado, textos = veredicto(r)
    r["estado"], r["textos"] = estado, textos
    if estado == "dañada" and r["capacidad_real"] < 64 * MIB:
        r["formato"] = None
        textos.append("No se formateó: casi nada de la tarjeta guarda bien.")
    else:
        progreso(0.96, "Formateando…")
        tam_part = r["capacidad_real"] if estado == "falsa" else None
        r["formato"] = formatear(disco, copia, tam_particion=tam_part, leer=leer, diskpart=diskpart,
                                _comprobada=True)
        textos.append(r["formato"]["texto"])
    progreso(1.0, "Listo")
    return r
