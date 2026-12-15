"""Sacar el sonido de un video (o de un archivo de sonido) y arreglarlo para editarlo.

Dos cosas:
  * "extraer": deja solo el sonido, en un archivo aparte. Formatos:
      - "WAV": PCM de 16 bits, el que lee cualquier editor (DaVinci, Premiere, Audacity).
      - "ORIGINAL": la pista tal cual, sin recomprimir ni tocar una muestra (.wav, .m4a, .mp3…
        segun lo que traiga el archivo).
      - "MP3", "M4A" (AAC), "FLAC" (sin perdidas).
  * "video": el mismo video con el sonido pasado a PCM de 16 bits. La imagen se copia tal cual
    (no se recomprime). Sirve cuando un editor oye mal el sonido de la camara: muchas camaras
    viejas graban en PCM de 8 bits «sin signo» (pcm_u8), un formato que VLC lee bien y algunos
    editores no.

Cambios opcionales (no con "ORIGINAL"): quitar ruido (chasquidos, zumbido grave y siseo),
volumen parejo y pasar a 48 kHz (la frecuencia de los videos).

Reglas de siempre: el original solo se lee, nunca se sobrescribe nada y el resultado solo es OK
si se decodifica entero, sin errores, con la duracion del sonido del original. Si el sonido del
original dura bastante menos que su imagen (indice roto: se oye solo un trozo), sale PARCIAL
con el aviso de repararlo primero.
"""
from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from .seguridad import SOLO_LOCAL
from . import reparar_video as rv
from . import seguridad
from .tipos import FALLO, OK, PARCIAL, Cancelador, ProgresoCb, ResultadoArchivo, ruta_unica, sin_progreso

MODOS = ("extraer", "video")
FORMATOS = ("WAV", "ORIGINAL", "MP3", "M4A", "FLAC")

# contenedor para copiar la pista tal cual, segun su codec
_TAL_CUAL = {"aac": ".m4a", "mp3": ".mp3", "flac": ".flac", "opus": ".opus", "vorbis": ".ogg",
             "ac3": ".ac3", "eac3": ".eac3", "alac": ".m4a", "amr_nb": ".amr", "amr_wb": ".amr"}
_CODIFICAR = {"WAV": (".wav", ["-c:a", "pcm_s16le"]),
              "MP3": (".mp3", ["-c:a", "libmp3lame", "-q:a", "2"]),
              "M4A": (".m4a", ["-c:a", "aac", "-b:a", "192k"]),
              "FLAC": (".flac", ["-c:a", "flac"])}
# contenedor del video arreglado: el mismo si admite PCM; si no (MP4, 3GP), MOV, que DaVinci abre
_CONTENEDOR_VIDEO = {".avi": ".avi", ".mov": ".mov", ".mkv": ".mkv"}
# cuanto mas corto que la imagen puede ser el sonido sin sospechar de un indice roto
_HUECO_MAX = 1.5


@dataclass
class OpcionesSonido:
    modo: str = "extraer"          # "extraer" | "video"
    formato: str = "WAV"           # solo al extraer
    limpiar: bool = False          # chasquidos, zumbido grave y siseo
    volumen: bool = False          # volumen parejo
    a_48k: bool = False            # pasar a 48 kHz

    @property
    def cambios(self) -> bool:
        return self.limpiar or self.volumen or self.a_48k


def filtros(op: OpcionesSonido) -> Optional[str]:
    partes = []
    if op.limpiar:
        partes += ["adeclick", "highpass=f=70", "afftdn=nr=14:nf=-35:tn=1"]
    if op.volumen:
        partes.append("dynaudnorm=f=300:g=15:p=0.92:m=12")
    if op.a_48k:
        partes.append("aresample=48000")
    return ",".join(partes) or None


def _medir_sonido(ruta: Path, cancel: Optional[Cancelador], progreso: ProgresoCb = sin_progreso,
                  duracion: Optional[float] = None, mensaje: str = "") -> tuple[float, list[str], int]:
    """Decodifica la primera pista de sonido entera: (segundos que dura, quejas de ffmpeg, codigo)."""
    c = rv._ejecutar(["-v", "error", *SOLO_LOCAL, "-i", str(ruta), "-map", "0:a:0", "-f", "null", "-"],
                     duracion=duracion, progreso=progreso, mensaje=mensaje, cancel=cancel)
    return c.tiempo, list(c.errores), c.codigo


def procesar(ruta: Path, carpeta_salida: Path, opciones: Optional[OpcionesSonido] = None,
             progreso: ProgresoCb = sin_progreso, cancel: Optional[Cancelador] = None) -> ResultadoArchivo:
    """Saca o arregla el sonido de `ruta` y deja el resultado, comprobado, en `carpeta_salida`."""
    op = opciones or OpcionesSonido()
    ruta, carpeta_salida = Path(ruta), Path(carpeta_salida)
    formato = str(op.formato or "WAV").upper()

    def fallo(motivo: str, tipo: str = "DESCONOCIDO") -> ResultadoArchivo:
        return ResultadoArchivo(str(ruta), None, tipo, FALLO, motivo)

    if not ruta.is_file() or ruta.stat().st_size == 0:
        return fallo("El archivo no existe o está vacío.")
    if op.modo not in MODOS or (op.modo == "extraer" and formato not in FORMATOS):
        return fallo("Opciones de sonido no válidas.")
    if op.modo == "extraer" and formato == "ORIGINAL" and op.cambios:
        return fallo("«Tal cual» deja el sonido sin tocar: no se puede limpiar ni cambiar a la vez.")
    inseguro = seguridad.motivo_salida_insegura([ruta], carpeta_salida, misma_carpeta=False)
    if inseguro:
        return fallo(inseguro)
    rv._comprobar(cancel)
    progreso(0.0, "Analizando el sonido")
    info = rv._info(ruta)
    if not info.acodec:
        if info.duracion is None and not info.vcodec:
            return fallo("No se puede abrir el archivo (no es un video ni un sonido, o está muy dañado).")
        return fallo("El archivo no tiene sonido.", "VIDEO" if info.vcodec else "DESCONOCIDO")
    if op.modo == "video" and not info.vcodec:
        return fallo("Es solo sonido, no un video: usa «Sacar el sonido».", "SONIDO")

    # lo que de verdad dura el sonido del original (puede ser menos que su imagen)
    dur_orig, quejas_orig, _ = _medir_sonido(ruta, cancel, rv._sub(progreso, 0.0, 0.25), info.duracion,
                                             "Leyendo el sonido del original")
    if dur_orig <= 0:
        return fallo("No se pudo leer el sonido del archivo.", "SONIDO")
    corto = bool(info.vcodec and info.duracion and dur_orig < info.duracion - max(_HUECO_MAX, 0.02 * info.duracion))

    af = filtros(op)
    tmp = rv._carpeta_temporal(carpeta_salida)
    try:
        if op.modo == "extraer":
            if formato == "ORIGINAL":
                ext = (".wav" if info.acodec.startswith("pcm_") else _TAL_CUAL.get(info.acodec, ".mka"))
                codec = ["-c:a", "copy"]
            else:
                ext, codec = _CODIFICAR[formato]
            salida = tmp / f"sonido{ext}"
            args = ["-v", "error", *SOLO_LOCAL, "-i", str(ruta), "-map", "0:a:0", "-vn", "-sn", "-dn",
                    *(["-af", af] if af else []), *codec, "-map_metadata", "0", str(salida)]
            tipo = ext.lstrip(".").upper()
            nombre = f"{ruta.stem}_sonido{ext}"
        else:
            ext = _CONTENEDOR_VIDEO.get(ruta.suffix.lower(), ".mov")
            salida = tmp / f"video{ext}"
            args = ["-v", "error", *SOLO_LOCAL, "-i", str(ruta), "-map", "0:v:0", "-map", "0:a:0", "-c:v", "copy",
                    *(["-af", af] if af else []), "-c:a", "pcm_s16le", "-sn", "-dn", "-map_metadata", "0",
                    str(salida)]
            tipo = ext.lstrip(".").upper()
            nombre = f"{ruta.stem}_sonido_arreglado{ext}"
        c = rv._ejecutar(args, duracion=dur_orig, progreso=rv._sub(progreso, 0.25, 0.7),
                         mensaje="Sacando el sonido" if op.modo == "extraer" else "Arreglando el sonido",
                         cancel=cancel, parciales=(salida,))
        if not salida.exists() or salida.stat().st_size == 0:
            detalle = (c.errores[-1] if c.errores else "")[:200]
            return fallo("No se pudo sacar el sonido." + (f" (ffmpeg: {detalle})" if detalle else ""), tipo)

        # comprobar: el sonido del resultado se decodifica entero y dura lo mismo
        dur_res, quejas, codigo = _medir_sonido(salida, cancel, rv._sub(progreso, 0.7, 0.9), dur_orig,
                                                "Comprobando el resultado")
        problemas = []
        if codigo != 0 or quejas:
            problemas.append("Al comprobarlo aparecieron fallos en el sonido.")
        if dur_res < dur_orig - rv._tolerancia(dur_orig):
            problemas.append(f"Solo salieron {rv._dur(dur_res)} de sonido de {rv._dur(dur_orig)}.")
        if op.modo == "video":
            val = rv._validar(salida, rv._sub(progreso, 0.9, 1.0), cancel, "Comprobando la imagen")
            if val.cuadros <= 0 or val.info.acodec != "pcm_s16le":
                problemas.append("El video resultante no se pudo abrir bien.")
            elif info.duracion and val.duracion < info.duracion - rv._tolerancia(info.duracion):
                problemas.append(f"La imagen quedó de {rv._dur(val.duracion)} y el original dura "
                                 f"{rv._dur(info.duracion)}.")
        if dur_res <= 0:
            return fallo("El resultado no se pudo abrir; no se guardó.", tipo)

        partes = []
        if op.modo == "extraer":
            partes.append({"WAV": "Sonido en WAV de 16 bits, el que abre cualquier editor.",
                           "ORIGINAL": f"Sonido tal cual, sin tocar ({info.acodec}).",
                           "MP3": "Sonido en MP3.", "M4A": "Sonido en M4A (AAC).",
                           "FLAC": "Sonido en FLAC, sin pérdida."}[formato])
        else:
            partes.append("La imagen se copió tal cual; el sonido pasó a PCM de 16 bits."
                          + (" Se guardó como MOV porque el MP4 no admite ese sonido." if ext == ".mov"
                             and ruta.suffix.lower() != ".mov" else ""))
        if info.acodec == "pcm_u8" and (op.modo == "video" or formato == "WAV"):
            partes.append("El original estaba en 8 bits «sin signo», un formato que algunos editores (como "
                          "DaVinci Resolve) leen mal y oyen con mucho ruido; ahora está en 16 bits.")
        hechos = [t for t, si in (("se quitó el ruido", op.limpiar), ("se igualó el volumen", op.volumen),
                                  ("se pasó a 48 kHz", op.a_48k)) if si and not (op.modo == "extraer" and formato == "ORIGINAL")]
        if hechos:
            partes.append(hechos[0][0].upper() + ", ".join(hechos)[1:] + ".")
        if corto:
            problemas.append(f"Ojo: en el original el sonido dura {rv._dur(dur_orig)} y la imagen "
                             f"{rv._dur(info.duracion or 0)}: el archivo parece dañado (índice roto) y se oye "
                             "solo una parte. Repáralo primero en «Reparar archivos» y saca el sonido del reparado.")
        if quejas_orig and not problemas:
            problemas.append("Al leer el original aparecieron fallos: puede tener tramos dañados.")
        estado = PARCIAL if problemas else OK
        if estado == OK:
            partes.append(f"Comprobado: se reproduce entero ({rv._dur(dur_res)}).")
        partes += problemas
        final = _entregar(salida, carpeta_salida, nombre)
        progreso(1.0, "Listo")
        return ResultadoArchivo(str(ruta), final, tipo, estado, " ".join(partes), final.stat().st_size)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _entregar(salida: Path, carpeta: Path, nombre: str) -> Path:
    import os
    for _ in range(20):
        destino = ruta_unica(carpeta, nombre)
        try:
            os.rename(salida, destino)        # en Windows falla si ya existe: nunca sobrescribe
            return destino
        except FileExistsError:
            continue
    raise OSError("No se pudo dar nombre al archivo de salida.")
