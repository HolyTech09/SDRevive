"""E6: video AVCHD (.MTS/.M2TS, paquetes de 192 bytes) y MPEG-TS (.TS, 188 bytes) en tarjetas.

Genera clips con el ffmpeg de la aplicación (H.264 + AC-3 en M2TS, como las cámaras AVCHD;
H.264 + AAC en TS), los pone en tarjetas FAT32 sintéticas (clusters de 32 KB, el espacio
libre lleno de restos aleatorios) en varios escenarios y llama a `recuperacion.recuperar`.

Por cada clip se anota: si se encontró, el estado (OK/PARCIAL/FALLO), los bytes recuperados
frente a los originales, los cuadros decodificados frente a los originales (comparando la
huella MD5 de cada cuadro) y si un OK era falso (cuadros que faltan o que no son los del
original).

Los escenarios «_limpio(a)» cortan el clip justo en un punto en el que el principio se
decodifica entero sin una queja (el peor caso: el decodificador no puede notar que falta el
final). Aparte, `resultados/e6_cortes.csv` mide cuántos de los puntos de corte posibles
(bordes de sector o de cluster que caen entre dos paquetes) son así.

    python e6_mts.py                      # todo: ~2 min
    python e6_mts.py --formatos MTS --escenarios intacto fragmentado --muestra 0
    python e6_mts.py --sin-arreglos --muestra 0 --salida resultados/e6_antes.csv
"""
from __future__ import annotations

import argparse
import csv
import math
import random
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from recuperador.core import recuperacion  # noqa: E402
from recuperador.core.seguridad import ruta_ffmpeg  # noqa: E402
from recuperador.core.tipos import OK, Cancelador  # noqa: E402

CS = 32 * 1024                     # cluster de 32 KB, como una SD de 4-32 GB
CS_PEQUENO = 4 * 1024             # cluster de 4 KB (tarjetas pequeñas o formateadas a mano)
TAM_DATOS = 48 << 20               # 48 MB de datos
FPS = 25

FORMATOS = {
    # tipo: (extension, opciones de ffmpeg)
    "MTS": ("MTS", ["-c:v", "libx264", "-profile:v", "high", "-g", "12", "-bf", "2",
                    "-b:v", "3M", "-maxrate", "3M", "-bufsize", "2M",
                    "-c:a", "ac3", "-b:a", "192k", "-f", "mpegts", "-mpegts_m2ts_mode", "1"]),
    "TS": ("TS", ["-c:v", "libx264", "-profile:v", "main", "-g", "25", "-bf", "2",
                  "-b:v", "3M", "-maxrate", "3M", "-bufsize", "2M",
                  "-c:a", "aac", "-b:a", "128k", "-f", "mpegts"]),
}

ESCENARIOS = ["intacto", "borrado", "fragmentado", "fragmentado_borrado", "cola_ilegible",
              "sin_indice", "seguidos", "seguidos_sin_indice", "seguidos_justos",
              "seguidos_justos_sin_indice", "cola_ilegible_limpia", "fragmentado_limpio",
              "fragmentado_borrado_limpio", "fragmentado_sin_indice_limpio"]
# escenarios en los que el punto de corte importa: se repiten con `--cortes` puntos distintos
CON_CORTES = ("fragmentado", "fragmentado_borrado", "cola_ilegible", "cola_ilegible_limpia",
              "fragmentado_limpio", "fragmentado_borrado_limpio", "fragmentado_sin_indice_limpio")


# --------------------------------------------------------------------------
# Clips
# --------------------------------------------------------------------------

def crear_clip(ff: str, destino: Path, opciones: list[str], semilla: int, dur: float = 4) -> bytes:
    fuente = f"testsrc2=size=640x360:rate={FPS}" if semilla % 2 else f"mandelbrot=size=640x360:rate={FPS}"
    args = [ff, "-hide_banner", "-nostdin", "-v", "error", "-y",
            "-f", "lavfi", "-i", fuente,
            "-f", "lavfi", "-i", f"sine=frequency={300 + 110 * semilla}:sample_rate=48000",
            "-t", str(dur), "-pix_fmt", "yuv420p", "-threads", "1", *opciones, str(destino)]
    r = subprocess.run(args, capture_output=True)
    if r.returncode:
        raise RuntimeError(r.stderr.decode(errors="replace"))
    return destino.read_bytes()


def paquete_de(formato: str) -> int:
    return 192 if formato == "MTS" else 188


def corta_limpio(formato: str, clip: bytes, c: int, tmp: Path) -> bool:
    """¿El clip cortado en `c` se da por bueno al comprobarlo, como si estuviera entero?"""
    ruta = tmp / f"corte_{formato}_{c}.{formato}"
    ruta.write_bytes(clip[:c])
    try:
        return recuperacion._validar_medio(formato, ruta, True, Cancelador())[0] == OK
    finally:
        ruta.unlink()


_LIMPIOS: dict = {}


def cortes_limpios(formato: str, clip: bytes, alineado: int, tmp: Path) -> list[int]:
    """Puntos de corte (multiplos de `alineado` y del paquete, donde empieza un paquete con
    datos nuevos) en los que el principio del clip se decodifica entero sin una queja."""
    clave = (formato, len(clip), alineado)
    if clave not in _LIMPIOS:
        p = paquete_de(formato)
        paso = alineado * p // math.gcd(alineado, p)
        _LIMPIOS[clave] = [c for c in range(paso, len(clip) - paso, paso)
                           if c >= 300 * p and clip[c + p - 188 + 1] & 0x40
                           and corta_limpio(formato, clip, c, tmp)]
    return _LIMPIOS[clave]


def huellas(ff: str, ruta: Path) -> list[str]:
    """MD5 de cada cuadro de video decodificado (lista vacia si no decodifica nada)."""
    r = subprocess.run([ff, "-hide_banner", "-nostdin", "-v", "quiet", "-i", str(ruta),
                        "-map", "0:v:0", "-f", "framemd5", "-"], capture_output=True)
    return [linea.rsplit(",", 1)[1].strip() for linea in r.stdout.decode(errors="replace").splitlines()
            if linea and not linea.startswith("#")]


# --------------------------------------------------------------------------
# Tarjeta FAT32 sintetica
# --------------------------------------------------------------------------

class Tarjeta:
    def __init__(self, semilla: int, cs: int | None = None) -> None:
        self.cs = cs = cs or CS
        self.nc = TAM_DATOS // cs
        self.spc = self.cs // 512
        self.res = 32
        self.fatsz = -(-((self.nc + 2) * 4) // 512)
        self.fat = [0] * (self.nc + 2)
        self.fat[0], self.fat[1], self.fat[2] = 0x0FFFFFF8, 0x0FFFFFFF, 0x0FFFFFFF   # raiz: cluster 2
        # el espacio libre tiene restos de lo que hubo antes
        self.datos = bytearray(random.Random(semilla).randbytes(self.nc * self.cs))
        self.datos[0:self.cs] = bytes(self.cs)
        self.raiz = bytearray()
        self.libre = 3

    def off(self, c: int) -> int:
        return (c - 2) * self.cs

    def poner(self, nombre83: str, contenido: bytes, clusters: list[int] | None = None,
              borrado: bool = False) -> list[int]:
        n = -(-len(contenido) // self.cs)
        if clusters is None:
            clusters = list(range(self.libre, self.libre + n))
        assert len(clusters) == n
        for i, c in enumerate(clusters):
            assert self.fat[c] == 0
            trozo = contenido[i * self.cs: (i + 1) * self.cs]
            self.datos[self.off(c): self.off(c) + len(trozo)] = trozo
            if not borrado:
                self.fat[c] = clusters[i + 1] if i + 1 < n else 0x0FFFFFFF
        self.libre = max(self.libre, max(clusters) + 1)
        base, _, ext = nombre83.partition(".")
        e = bytearray(32)
        e[0:11] = base.ljust(8).encode() + ext.ljust(3).encode()
        if borrado:
            e[0] = 0xE5
        e[11] = 0x20
        struct.pack_into("<HI", e, 26, clusters[0] & 0xFFFF, len(contenido))
        struct.pack_into("<H", e, 20, clusters[0] >> 16)
        self.raiz += e
        return clusters

    def bytes(self, sin_indice: bool = False) -> bytes:
        b = bytearray(512)
        b[0:3] = b"\xeb\x58\x90"
        b[3:11] = b"MSDOS5.0"
        struct.pack_into("<HBHBH", b, 11, 512, self.spc, self.res, 2, 0)
        b[21] = 0xF8
        total = self.res + 2 * self.fatsz + self.nc * self.spc
        struct.pack_into("<I", b, 32, total)
        struct.pack_into("<IHHIHH", b, 36, self.fatsz, 0, 0, 2, 1, 6)
        b[510:512] = b"\x55\xaa"
        reservados = bytearray((self.res - 1) * 512)
        reservados[5 * 512: 6 * 512] = b          # copia del arranque en el sector 6
        fat = struct.pack(f"<{len(self.fat)}I", *self.fat).ljust(self.fatsz * 512, b"\x00")
        datos = bytearray(self.datos)
        datos[0:len(self.raiz)] = self.raiz
        if sin_indice:                            # FAT y directorio borrados (formateo rapido)
            fat = struct.pack("<3I", 0x0FFFFFF8, 0x0FFFFFFF, 0x0FFFFFFF).ljust(len(fat), b"\x00")
            datos[0:self.cs] = bytes(self.cs)
        return bytes(b) + bytes(reservados) + fat + fat + bytes(datos)

    def inicio_datos(self) -> int:
        return (self.res + 2 * self.fatsz) * 512


# --------------------------------------------------------------------------
# Escenarios
# --------------------------------------------------------------------------

def rellenar(clip: bytes, paquete: int) -> bytes:
    """Alarga el clip con paquetes nulos (PID 0x1FFF), como hacen las camaras, hasta que mida
    un multiplo exacto del cluster y del paquete: termina justo donde empieza el siguiente."""
    nulo = b"\x47\x1f\xff\x10" + b"\xff" * 184
    if paquete == 192:
        nulo = clip[-192:-188] + nulo          # misma marca de llegada que el ultimo paquete
    multiplo = CS * paquete // math.gcd(CS, paquete)
    falta = -len(clip) % multiplo
    return clip + nulo * (falta // paquete)


def montar(escenario: str, clips: list[bytes], ext: str, semilla: int, corte: int,
           limpio: int | None = None):
    """(bytes de la tarjeta, sectores ilegibles, [(nombre, cluster inicial, clip)], tarjeta)."""
    cs = CS_PEQUENO if escenario.startswith("fragmentado") and limpio is not None else CS
    t = Tarjeta(semilla, cs)
    malos: list[int] = []
    rnd = random.Random(1000 * semilla + corte)
    if escenario.startswith("seguidos"):
        puestos = []
        for k, clip in enumerate(clips):
            nombre = f"{k:05d}.{ext}"
            puestos.append((nombre, t.poner(nombre, clip)[0], clip))
        return t.bytes(sin_indice=escenario.endswith("sin_indice")), malos, puestos, t
    clip = clips[0]
    nombre = f"00000.{ext}"
    n = -(-len(clip) // cs)
    if escenario.startswith("fragmentado"):
        # tres trozos: el segundo y el tercero, mas adelante y en orden cambiado; los
        # puntos de corte cambian con `corte` (en los «limpios», el primer trozo acaba en
        # un punto en el que el principio se decodifica sin una queja)
        a = limpio // cs if limpio is not None else rnd.randint(n // 5, n // 2)
        b = rnd.randint(a + 1, n - 1)
        base = 3
        trozo1 = list(range(base, base + a))
        trozo3 = list(range(base + a + 7, base + a + 7 + (n - b)))
        trozo2 = list(range(trozo3[-1] + 1 + 5, trozo3[-1] + 1 + 5 + (b - a)))
        cl = t.poner(nombre, clip, trozo1 + trozo2 + trozo3, borrado="borrado" in escenario)
    else:
        cl = t.poner(nombre, clip, borrado=escenario == "borrado")
    img = t.bytes(sin_indice="sin_indice" in escenario)
    if escenario.startswith("cola_ilegible"):
        # desde un punto del clip (30-90 %) hasta el final de su ultimo cluster no se pudo leer
        # nada: la copia de la tarjeta trae ceros ahi
        img = bytearray(img)
        c = limpio if limpio is not None else int(len(clip) * rnd.uniform(0.3, 0.9)) // 512 * 512
        desde = t.inicio_datos() + t.off(cl[0]) + c
        hasta = t.inicio_datos() + t.off(cl[-1]) + cs
        img[desde:hasta] = bytes(hasta - desde)
        malos = list(range(desde // 512, hasta // 512))
        img = bytes(img)
    return img, malos, [(nombre, cl[0], clip)], t


def correr(ff: str, formato: str, escenario: str, semilla: int, corte: int, tmp: Path) -> list[dict]:
    ext, opciones = FORMATOS[formato]
    cuantos = 3 if escenario.startswith("seguidos") else 1
    origs = []
    for k in range(cuantos):
        ruta = tmp / f"orig_{formato}_{semilla}_{k}.{ext}"
        if not ruta.exists():
            crear_clip(ff, ruta, opciones, semilla + k)
        origs.append(ruta)
    datos = [p.read_bytes() for p in origs]
    if escenario.startswith("seguidos_justos"):
        paquete = 192 if formato == "MTS" else 188
        datos = [rellenar(d, paquete) for d in datos]
        origs = []
        for k, d in enumerate(datos):
            ruta = tmp / f"justo_{formato}_{semilla}_{k}.{ext}"
            ruta.write_bytes(d)
            origs.append(ruta)
    limpio = None
    if escenario.endswith("limpio") or escenario.endswith("limpia"):
        alineado = 512 if escenario.startswith("cola") else CS_PEQUENO
        limpios = cortes_limpios(formato, datos[0], alineado, tmp)
        if corte >= len(limpios):
            return []               # no hay (mas) puntos de corte limpios con esa alineacion
        limpio = limpios[corte]
    img, malos, puestos, t = montar(escenario, datos, ext, semilla, corte, limpio)
    ruta_img = tmp / f"tarjeta_{formato}_{escenario}_{semilla}_{corte}.img"
    ruta_img.write_bytes(img)
    salida = tmp / f"rec_{formato}_{escenario}_{semilla}_{corte}"
    salida.mkdir()
    t0 = time.perf_counter()
    res = recuperacion.recuperar(ruta_img, salida, sectores_malos=malos)
    seg = time.perf_counter() - t0
    filas = []
    usados = set()
    for (nombre, c0, clip), orig in zip(puestos, origs):
        off = t.inicio_datos() + t.off(c0)
        claves = {f"cluster {c0}", f"offset 0x{off:X}"}
        r = next((x for x in res if x.origen in claves), None)
        if r is not None:
            usados.add(id(r))
        h_orig = huellas(ff, orig)
        h_rec = huellas(ff, r.salida) if r is not None and r.salida is not None else []
        iguales = sum(1 for a, b in zip(h_orig, h_rec) if a == b)
        identico = r is not None and r.salida is not None and r.salida.read_bytes() == clip
        estado = r.estado if r is not None else "NO_HALLADO"
        filas.append(dict(
            formato=formato, escenario=escenario, semilla=semilla, corte=corte, cluster_kb=t.cs // 1024,
            punto_corte=limpio if limpio is not None else "", clip=nombre,
            hallado=r is not None, estado=estado, tipo=r.tipo if r is not None else "",
            nombre_salida=r.salida.name if r is not None and r.salida is not None else "",
            bytes_orig=len(clip), bytes_rec=r.tam if r is not None else 0, bytes_identicos=identico,
            cuadros_orig=len(h_orig), cuadros_rec=len(h_rec), cuadros_iguales=iguales,
            seg_orig=round(len(h_orig) / FPS, 2), seg_rec=round(len(h_rec) / FPS, 2),
            ok_falso=estado == OK and not (iguales == len(h_orig) == len(h_rec)),
            otros_resultados=0, otros_ok=0, seg=round(seg, 1),
            detalle=(r.detalle if r is not None else "")[:160],
        ))
    otros = [x for x in res if id(x) not in usados]
    for f in filas:
        f["otros_resultados"] = len(otros)
        f["otros_ok"] = sum(1 for x in otros if x.estado == OK)
    return filas


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--formatos", nargs="+", default=list(FORMATOS))
    ap.add_argument("--escenarios", nargs="+", default=ESCENARIOS)
    ap.add_argument("--semillas", nargs="+", type=int, default=[1])
    ap.add_argument("--cortes", type=int, default=8)
    ap.add_argument("--muestra", type=int, default=60,
                    help="puntos de corte de borde de sector que se prueban para la tasa de cortes limpios")
    ap.add_argument("--salida", default=str(Path(__file__).parent / "resultados" / "e6.csv"))
    ap.add_argument("--sin-arreglos", action="store_true",
                    help="desactiva los dos arreglos de E6 (separar clips pegados y no dar por "
                         "entero un flujo cortado) para comparar con lo de antes")
    a = ap.parse_args()
    if a.sin_arreglos:
        from recuperador.core import firmas
        firmas._otro_clip = lambda *_a, **_k: None
        recuperacion._flujo_cortado = lambda *_a, **_k: False
    ff = ruta_ffmpeg()
    if ff is None:
        sys.exit("No hay ffmpeg (imageio-ffmpeg).")
    filas = []
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        casos = [(fo, se, es, c) for fo in a.formatos for se in a.semillas for es in a.escenarios
                 for c in range(a.cortes if es in CON_CORTES else 1)]
        for formato, semilla, esc, corte in casos:
            for f in correr(ff, formato, esc, semilla, corte, tmp):
                filas.append(f)
                print(f"{f['formato']:4} {f['escenario']:27} {corte} {f['clip']:10} {f['estado']:10} "
                      f"bytes {f['bytes_rec']}/{f['bytes_orig']} cuadros {f['cuadros_iguales']}/"
                      f"{f['cuadros_rec']}/{f['cuadros_orig']} ok_falso={f['ok_falso']} "
                      f"otros={f['otros_resultados']}/{f['otros_ok']} | {f['detalle'][:80]}", flush=True)
        tasa = tasa_cortes(ff, a.formatos, a.semillas[0], a.muestra, tmp) if a.muestra else []
    Path(a.salida).parent.mkdir(parents=True, exist_ok=True)
    with open(a.salida, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(filas[0]))
        w.writeheader()
        w.writerows(filas)
    print("->", a.salida)
    if tasa:
        salida = Path(a.salida).with_name(Path(a.salida).stem + "_cortes.csv")
        with open(salida, "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=list(tasa[0]))
            w.writeheader()
            w.writerows(tasa)
        print("->", salida)


def tasa_cortes(ff: str, formatos: list[str], semilla: int, muestra: int, tmp: Path) -> list[dict]:
    """De los puntos donde un clip puede quedar cortado (borde de sector o de cluster que cae
    entre dos paquetes), ¿en cuantos el principio se decodifica entero sin una queja?"""
    filas = []
    for formato in formatos:
        ext, opciones = FORMATOS[formato]
        ruta = tmp / f"orig_{formato}_{semilla}_0.{ext}"
        if not ruta.exists():
            crear_clip(ff, ruta, opciones, semilla)
        clip = ruta.read_bytes()
        p = paquete_de(formato)
        for nombre, alineado in (("sector 512 B", 512), ("cluster 4 KB", CS_PEQUENO), ("cluster 32 KB", CS)):
            paso = alineado * p // math.gcd(alineado, p)
            puntos = [c for c in range(paso, len(clip) - paso, paso) if c >= 300 * p]
            if len(puntos) > muestra:
                puntos = sorted(random.Random(semilla).sample(puntos, muestra))
            limpios = [c for c in puntos if corta_limpio(formato, clip, c, tmp)]
            filas.append(dict(formato=formato, alineacion=nombre, bytes_clip=len(clip),
                              puntos_probados=len(puntos), limpios=len(limpios),
                              limpios_pct=round(100 * len(limpios) / len(puntos), 1) if puntos else ""))
            print(filas[-1], flush=True)
    return filas


if __name__ == "__main__":
    main()
