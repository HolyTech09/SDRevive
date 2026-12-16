"""Los trabajos (recuperar, reparar, convertir, mejorar...) sin ninguna ventana.

Cada funcion recibe un `ctx` con: progreso(f, texto), tramo(a, b, prefijo), emitir(x),
resultado(ResultadoArchivo), nota(texto) y cancel. La interfaz web (web/puente.py) da el
suyo (ContextoWeb). Los motores se cargan de forma perezosa.
"""
from __future__ import annotations

import importlib
import inspect
import time
from pathlib import Path
from typing import Any, Callable, Optional, Sequence, Union

from recuperador.core.tipos import (
    FALLO, Cancelado, Disco, ResultadoArchivo, ruta_unica,
)
from . import utiles


def _motor(nombre: str):
    """Carga perezosa de recuperador.core.<nombre>."""
    return importlib.import_module(f"recuperador.core.{nombre}")


def _acepta(funcion: Callable, nombre: str) -> bool:
    """True si `funcion` admite el argumento opcional `nombre` (los motores pueden
    ofrecer extras fuera del contrato minimo de docs/DISENO.md)."""
    try:
        parametros = inspect.signature(funcion).parameters
    except (TypeError, ValueError):
        return False
    return nombre in parametros or any(p.kind is p.VAR_KEYWORD for p in parametros.values())


# --------------------------------------------------------------------------
# Funciones de trabajo
# --------------------------------------------------------------------------

def tipos_para_filtro(filtro: str, disponibles: Sequence[str]) -> Optional[list[str]]:
    """'fotos' | 'videos' | 'todo' -> lista de tipos para recuperar() (None = todo)."""
    if filtro == "fotos":
        return [t for t in disponibles if t.upper() in utiles.TIPOS_FOTO]
    if filtro == "videos":
        return [t for t in disponibles if t.upper() in utiles.TIPOS_VIDEO]
    return None


def trabajo_listar_discos(ctx: Contexto) -> list[Disco]:
    discos = _motor("discos")
    return [d for d in discos.listar_discos() if not d.sistema]


def _plural(n: int, uno: str, varios: str) -> str:
    return uno if n == 1 else varios


# Para repartir la barra entre «copiar la tarjeta» y «buscar los archivos» segun lo que
# tarda cada cosa: buscar en la copia (que ya esta en el disco del equipo) va a este ritmo
# aproximado. Copiar una tarjeta dañada puede tardar cien veces mas que buscar en ella.
_RITMO_BUSQUEDA = 40 * 1024 * 1024      # bytes por segundo
_BUSQUEDA_MINIMA_S = 2.0


def _zonas(sectores: Sequence[int]) -> int:
    """Cuantos tramos seguidos forman esos sectores (una zona dañada = un tramo)."""
    orden = sorted(set(sectores))
    return sum(1 for i, s in enumerate(orden) if i == 0 or s != orden[i - 1] + 1)


def _copia_a_medias(discos, salida: Path, origen: Disco) -> Optional[Path]:
    """La copia de ESTA tarjeta que quedo a medias en `salida` (por una desconexion), o None."""
    pendiente = getattr(discos, "copia_pendiente", None)
    misma = getattr(discos, "misma_tarjeta", None)
    if pendiente is None or misma is None:
        return None
    try:
        candidatas = sorted(salida.glob("imagen_disco*.img"))
    except OSError:
        return None
    for ruta in candidatas:
        try:
            if pendiente(ruta, origen.tam) is not None and misma(origen, ruta):
                return ruta
        except Cancelado:
            raise
        except Exception:       # noqa: BLE001 - ante la duda se empieza una copia nueva
            continue
    return None


def _copia_con_huecos(discos, salida: Path, origen: Disco) -> Optional[Path]:
    """Una copia TERMINADA de esta tarjeta en `salida` a la que le faltan zonas sin leer (la de
    menos huecos), o None. Con ella basta volver a leer esas zonas, no la tarjeta entera."""
    terminada = getattr(discos, "copia_terminada", None)
    misma = getattr(discos, "misma_tarjeta", None)
    if terminada is None or misma is None or getattr(discos, "segunda_lectura", None) is None:
        return None
    try:
        candidatas = sorted(salida.glob("imagen_disco*.img"))
    except OSError:
        return None
    mejores = []
    for ruta in candidatas:
        info = terminada(ruta, origen.tam)
        if info and info["bytes_ilegibles"] > 0:
            mejores.append((info["bytes_ilegibles"], ruta))
    for _faltan, ruta in sorted(mejores):
        try:
            if misma(origen, ruta, terminada=True, muestras=32):
                return ruta
        except Cancelado:
            raise
        except Exception:       # noqa: BLE001 - ante la duda se hace una copia nueva entera
            continue
    return None


def trabajo_recuperar(ctx: Contexto, origen: Union[Disco, Path], salida: Path,
                      filtro: str = "todo", *, repetidos: bool = False, por_fecha: bool = False,
                      informe_html: bool = False) -> Optional[dict]:
    """Si `origen` es un Disco: copia a <salida>/imagen_disco.img y luego recupera.
    Si es una ruta: recupera directamente de ese archivo de imagen.

    Cada archivo se manda a la tabla en cuanto se guarda. Si el trabajo se cancela
    o falla a medias, el resumen dice cuantos archivos quedaron ya guardados.

    Al terminar bien (ver core/organizar): `repetidos` aparta a «repetidos» los archivos
    repetidos, `por_fecha` ordena lo rescatado en carpetas AAAA/MM-mes e `informe_html` deja
    informe_rescate.html. Cada archivo movido se avisa con ctx.emitir({"movido": [antes, despues]}).
    Devuelve {"informe": ruta o None}."""
    salida = Path(salida)
    salida.mkdir(parents=True, exist_ok=True)
    recuperacion = _motor("recuperacion")
    disponibles = list(getattr(recuperacion, "TIPOS_RECUPERABLES", [])) or sorted(
        utiles.TIPOS_FOTO | utiles.TIPOS_VIDEO)
    tipos = tipos_para_filtro(filtro, disponibles)

    inicio = 0.0
    sectores_malos = None
    if isinstance(origen, Disco):
        origen = _disco_de_windows(origen)
        if origen.sistema:
            raise RuntimeError("No se puede copiar el disco donde está Windows.")
        discos = _motor("discos")
        ctx.progreso(0.0, "Copiando la tarjeta (solo lectura)…")
        continuada = _copia_a_medias(discos, salida, origen)
        base = None if continuada else _copia_con_huecos(discos, salida, origen)
        imagen = continuada or ruta_unica(salida, "imagen_disco.img")

        # La barra se reparte por tiempo: a medida que la copia avanza se sabe cuanto va a
        # durar, y de ahi sale que parte de la barra le toca (el resto es para la busqueda).
        busqueda_s = _BUSQUEDA_MINIMA_S + max(0, origen.tam) / _RITMO_BUSQUEDA
        t_copia = time.monotonic()
        reparto = {"parte": 0.5, "max": 0.0}

        def avance_copia(f: float, m: str) -> None:
            try:
                f = min(1.0, max(0.0, float(f)))
            except (TypeError, ValueError):
                f = 0.0
            llevamos = time.monotonic() - t_copia
            if f >= 0.02 and llevamos >= 1.0:
                durara = llevamos / f
                reparto["parte"] = durara / (durara + busqueda_s)
            reparto["max"] = max(reparto["max"], reparto["parte"] * f * 0.999)
            ctx.progreso(reparto["max"], m)

        try:
            if base is not None:
                ctx.progreso(0.0, "Ya hay una copia de esta tarjeta: se vuelve a leer solo lo que faltó…")
                info = discos.segunda_lectura(origen, base, imagen, progreso=avance_copia, cancel=ctx.cancel)
            else:
                info = discos.crear_imagen(origen, imagen, progreso=avance_copia, cancel=ctx.cancel)
        except Cancelado:
            if imagen.exists():
                if continuada is not None or base is not None:
                    ctx.nota(f"La copia de la tarjeta sigue a medias en {imagen.name}: si repites el "
                             "trabajo con esta misma carpeta de salida, continuará donde se quedó.")
                else:
                    ctx.nota(f"La copia de la tarjeta quedó incompleta en {imagen}; puedes borrarla.")
            raise
        except OSError as e:
            if getattr(e, "imagen", None) is not None and imagen.exists():
                ctx.nota(f"La copia a medias quedó guardada en {imagen.name}. Para continuarla, vuelve a "
                         "conectar la tarjeta y pulsa «Empezar recuperación» con esta misma carpeta "
                         "de salida: seguirá donde se quedó, sin empezar de cero.")
            raise
        if continuada is not None:
            ctx.nota(f"Se continuó la copia que había quedado a medias ({imagen.name}) en vez de "
                     "empezar otra desde cero.")
        if base is not None:
            ahora = int((info or {}).get("bytes_recuperados_ahora") or 0)
            ctx.nota(f"Ya había una copia de esta tarjeta ({base.name}) con partes sin leer: en vez de "
                     f"copiarla entera otra vez, se volvió a leer solo eso y se guardó en {imagen.name} "
                     f"({base.name} no se tocó). "
                     + (f"Esta vez se rescataron {utiles.tam_legible(ahora)} más." if ahora
                        else "Esta vez tampoco se pudo leer nada más de esas partes."))
        sectores_malos = list((info or {}).get("sectores_malos") or [])
        malos = len(sectores_malos)
        if not malos:
            ctx.nota(f"Se guardó una copia completa de la tarjeta en {imagen.name}.")
        else:
            perdido = malos * 512
            zonas = _zonas(sectores_malos)
            parte = f", el {100.0 * perdido / origen.tam:.1f} %" if origen.tam > 0 else ""
            ctx.nota(f"Se guardó una copia de la tarjeta en {imagen.name}, pero no es una copia completa "
                     f"de la tarjeta: {zonas} zona{'s' if zonas != 1 else ''} de la tarjeta no se "
                     f"pud{'ieron' if zonas != 1 else 'o'} leer ({utiles.tam_legible(perdido)}"
                     f"{' en total' if zonas != 1 else ''}{parte}); "
                     "lo que había ahí se perdió.")
            if origen.tam > 0 and perdido * 100 >= origen.tam:
                ctx.nota("ATENCIÓN: falta una parte importante de la tarjeta, así que la recuperación "
                         "está incompleta. Prueba con otro lector de tarjetas y repite el trabajo con "
                         "esta misma carpeta: solo se volverá a leer lo que faltó.")
            else:
                ctx.nota("Si repites el trabajo con esta misma carpeta (mejor con otro lector de "
                         "tarjetas), solo se volverá a leer lo que faltó.")
        duro = time.monotonic() - t_copia
        inicio = max(reparto["max"], min(0.98, duro / (duro + busqueda_s)) if duro > 0 else 0.5)
    else:
        imagen = Path(origen)

    ctx.cancel.comprobar()
    ctx.progreso(inicio, "Buscando fotos y videos…")
    guardados: list[ResultadoArchivo] = []

    def al_resultado(res: ResultadoArchivo) -> None:
        guardados.append(res)
        ctx.resultado(res)

    extras: dict[str, Any] = {}
    informe: dict[str, Any] = {}
    al_momento = _acepta(recuperacion.recuperar, "al_resultado")
    if al_momento:
        extras["al_resultado"] = al_resultado
    if sectores_malos is not None and _acepta(recuperacion.recuperar, "sectores_malos"):
        extras["sectores_malos"] = sectores_malos
    if _acepta(recuperacion.recuperar, "informe"):
        extras["informe"] = informe
    try:
        resultados = recuperacion.recuperar(imagen, salida, progreso=ctx.tramo(inicio, 1.0 if al_momento else 0.95),
                                            cancel=ctx.cancel, tipos=tipos, **extras) or []
        if not al_momento:
            total = max(1, len(resultados))
            for i, res in enumerate(resultados):
                ctx.cancel.comprobar()
                ctx.progreso(0.95 + 0.05 * i / total, f"Preparando la lista ({i + 1} de {total})…")
                al_resultado(res)
    except BaseException:
        # cancelado o error a medias: lo ya escrito sigue en la carpeta y hay que decirlo
        salvados = sum(1 for r in guardados if r.salida is not None)
        if salvados:
            ctx.nota(f"{salvados} {_plural(salvados, 'archivo ya guardado se conserva', 'archivos ya guardados se conservan')} "
                     "en la carpeta, pero la recuperación quedó incompleta: puede faltar el resto.")
        raise
    omitidos = int(informe.get("omitidos") or 0)
    if omitidos and tipos is not None:
        cuales = ", ".join(sorted(informe.get("omitidos_por_tipo") or {}))
        que = {"fotos": "solo fotos", "videos": "solo videos"}.get(filtro, "solo algunos tipos")
        ctx.nota(f"Además se {_plural(omitidos, 'encontró', 'encontraron')} {omitidos} "
                 f"{_plural(omitidos, 'archivo', 'archivos')} de otros tipos"
                 f"{' (' + cuales + ')' if cuales else ''} que no se "
                 f"{_plural(omitidos, 'guardó', 'guardaron')} porque elegiste buscar {que}. "
                 "Para guardarlos, repite el trabajo con «Todo».")

    if repetidos or por_fecha:
        from recuperador.core import organizar
        ctx.cancel.comprobar()
        hecho = organizar.organizar(
            salida, guardados, repetidos=repetidos, por_fecha=por_fecha, cancel=ctx.cancel,
            progreso=ctx.tramo(0.999, 1.0, ""),
            al_mover=lambda a, b: ctx.emitir({"movido": [str(a), str(b)]}))
        if hecho.repetidos:
            ctx.nota(f"{hecho.repetidos} {_plural(hecho.repetidos, 'archivo repetido quedó apartado', 'archivos repetidos quedaron apartados')} "
                     f"en la carpeta «{organizar.CARPETA_REPETIDOS}» (no se borró nada).")
        if por_fecha and (hecho.por_fecha or hecho.sin_fecha):
            texto = "Lo rescatado quedó ordenado en carpetas por año y mes"
            if hecho.sin_fecha:
                texto += (f"; {hecho.sin_fecha} {_plural(hecho.sin_fecha, 'archivo no tiene', 'archivos no tienen')} "
                          f"fecha creíble y {_plural(hecho.sin_fecha, 'está', 'están')} en «{organizar.CARPETA_SIN_FECHA}»")
            ctx.nota(texto + ".")
    ruta_informe = None
    if informe_html and guardados:
        from . import informe
        nombre = origen.nombre if isinstance(origen, Disco) else Path(origen).name
        ruta_informe = informe.escribir_informe(salida, guardados, origen=nombre,
                                                notas=list(getattr(ctx, "notas", []) or []))
        ctx.nota(f"El informe del rescate quedó en {ruta_informe.name}.")
    return {"informe": str(ruta_informe) if ruta_informe else None}


def _es_video(ruta: Path, tipo: str = "") -> bool:
    clase = utiles.clase_de(tipo)
    if clase != "otro":
        return clase == "video"
    try:
        return bool(_motor("convertir").es_video(ruta))
    except Exception:
        return utiles.clase_de_ruta(ruta) == "video"


def _tipo_de(ruta: Path, tipo: str = "") -> str:
    return (tipo or ruta.suffix.lstrip(".") or "?").upper()


def trabajo_reparar(ctx: Contexto, entradas: Sequence[tuple[Path, str]], salida: Path,
                    formato_foto: Optional[str] = None, formato_video: Optional[str] = None,
                    referencia: Optional[Path] = None) -> None:
    """`entradas`: (ruta, tipo real segun el diagnostico o ''). Formato None = el mismo."""
    salida = Path(salida)
    salida.mkdir(parents=True, exist_ok=True)
    total = max(1, len(entradas))
    clase_ref = utiles.clase_de_ruta(referencia) if referencia else "otro"
    for i, (ruta, tipo) in enumerate(entradas):
        ctx.cancel.comprobar()
        ruta = Path(ruta)
        tramo = ctx.tramo(i / total, (i + 1) / total, f"{ruta.name} ({i + 1} de {total}): ")
        tramo(0.0, "reparando…")
        try:
            video = _es_video(ruta, tipo)
            # la referencia solo sirve si es del mismo genero (foto con foto, video con video)
            ref = referencia
            if ref is not None and clase_ref != "otro" and (clase_ref == "video") != video:
                ref = None
            if video:
                res = _motor("reparar_video").reparar_video(
                    ruta, salida, formato_salida=formato_video, referencia=ref,
                    progreso=tramo, cancel=ctx.cancel)
            else:
                res = _motor("reparar_imagen").reparar_imagen(
                    ruta, salida, formato_salida=formato_foto, referencia=ref)
        except Cancelado:
            raise
        except ImportError:
            raise
        except Exception as e:
            res = ResultadoArchivo(str(ruta), None, _tipo_de(ruta, tipo), FALLO,
                                   f"No se pudo reparar: {e}")
        ctx.resultado(res)


def trabajo_convertir(ctx: Contexto, rutas: Sequence[Path], salida: Path, formato: str) -> None:
    salida = Path(salida)
    salida.mkdir(parents=True, exist_ok=True)
    convertir = _motor("convertir")
    total = max(1, len(rutas))
    for i, ruta in enumerate(rutas):
        ctx.cancel.comprobar()
        ruta = Path(ruta)
        tramo = ctx.tramo(i / total, (i + 1) / total, f"{ruta.name} ({i + 1} de {total}): ")
        tramo(0.0, "convirtiendo…")
        try:
            res = convertir.convertir(ruta, salida, formato, progreso=tramo, cancel=ctx.cancel)
        except Cancelado:
            raise
        except Exception as e:
            res = ResultadoArchivo(str(ruta), None, _tipo_de(ruta), FALLO,
                                   f"No se pudo convertir: {e}")
        ctx.resultado(res)


def trabajo_sonido(ctx: Contexto, rutas: Sequence[Path], salida: Path, opciones) -> None:
    """Saca o arregla el sonido de cada archivo (core/sonido.py)."""
    salida = Path(salida)
    salida.mkdir(parents=True, exist_ok=True)
    sonido = _motor("sonido")
    total = max(1, len(rutas))
    for i, ruta in enumerate(rutas):
        ctx.cancel.comprobar()
        ruta = Path(ruta)
        tramo = ctx.tramo(i / total, (i + 1) / total, f"{ruta.name} ({i + 1} de {total}): ")
        try:
            res = sonido.procesar(ruta, salida, opciones, progreso=tramo, cancel=ctx.cancel)
        except Cancelado:
            raise
        except Exception as e:
            res = ResultadoArchivo(str(ruta), None, _tipo_de(ruta), FALLO, f"No se pudo sacar el sonido: {e}")
        ctx.resultado(res)


def trabajo_diagnosticar(ctx: Contexto, rutas: Sequence[Path]) -> int:
    """Emite (ruta, Diagnostico | None, error | None) por cada archivo.

    Revisar un video lo decodifica entero: se pasa el cancelador al motor (para
    poder detener la revision) y se muestra el avance dentro de cada archivo."""
    diagnostico = _motor("diagnostico")
    con_avance = _acepta(diagnostico.diagnosticar, "cancel") and _acepta(diagnostico.diagnosticar, "progreso")
    archivos = list(utiles.expandir_rutas(rutas, ctx.cancel))
    total = max(1, len(archivos))
    for i, ruta in enumerate(archivos):
        ctx.cancel.comprobar()
        ctx.progreso(i / total, f"Revisando {ruta.name} ({i + 1} de {total})…")

        def avance(f: float, _m: str, _i=i, _ruta=ruta) -> None:
            try:
                f = min(1.0, max(0.0, float(f)))
            except (TypeError, ValueError):
                f = 0.0
            ctx.progreso((_i + f * 0.999) / total,
                         f"Revisando {_ruta.name} ({_i + 1} de {total}): {int(f * 100)} %…")

        try:
            if con_avance:
                diag = diagnostico.diagnosticar(ruta, progreso=avance, cancel=ctx.cancel)
            else:
                diag = diagnostico.diagnosticar(ruta)
            ctx.emitir((ruta, diag, None))
        except Cancelado:
            raise
        except Exception as e:
            ctx.emitir((ruta, None, str(e) or type(e).__name__))
    return len(archivos)


def trabajo_expandir(ctx: Contexto, rutas: Sequence[Path]) -> int:
    """Emite cada archivo de `rutas` (recorriendo carpetas) junto con su tamano."""
    n = 0
    for ruta in utiles.expandir_rutas(rutas, ctx.cancel):
        try:
            tam = ruta.stat().st_size
        except OSError:
            tam = 0
        ctx.emitir((ruta, tam))
        n += 1
    return n



def trabajo_mejorar(ctx: Contexto, rutas: Sequence[Path], salida: Path, opciones, tramos=None) -> None:
    """tramos: {ruta: (inicio, fin)} en segundos para mejorar solo ese pedazo de un video."""
    import dataclasses
    tramos = {str(Path(r)): t for r, t in (tramos or {}).items()}
    salida = Path(salida)
    salida.mkdir(parents=True, exist_ok=True)
    mejorar = _motor("mejorar")
    total = max(1, len(rutas))
    for i, ruta in enumerate(rutas):
        ctx.cancel.comprobar()
        ruta = Path(ruta)
        tramo = ctx.tramo(i / total, (i + 1) / total, f"{ruta.name} ({i + 1} de {total}): ")
        tramo(0.0, "mejorando…")
        try:
            op = opciones
            if str(ruta) in tramos and tramos[str(ruta)]:
                ini, fin = tramos[str(ruta)]
                op = dataclasses.replace(opciones, inicio=ini, fin=fin)
            if utiles.clase_de_ruta(ruta) == "foto":
                from recuperador.core.mejorar_foto import mejorar_foto
                res = mejorar_foto(ruta, salida, op, progreso=tramo, cancel=ctx.cancel)
            else:
                res = mejorar.mejorar_video(ruta, salida, op, progreso=tramo, cancel=ctx.cancel)
        except Cancelado:
            raise
        except Exception as e:
            res = ResultadoArchivo(str(ruta), None, _tipo_de(ruta), FALLO, f"No se pudo mejorar: {e}")
        ctx.resultado(res)


def _disco_de_windows(disco: Disco) -> Disco:
    """Lo que diga la interfaz no basta: el disco se vuelve a pedir a Windows por su numero (si
    entretanto se cambio de tarjeta, no mide lo mismo y no se toca). Lo que vale despues (si es
    el de Windows, si es extraible, sus letras) es lo que dice Windows, no la interfaz."""
    real = next((d for d in _motor("discos").listar_discos() if d.numero == disco.numero), None)
    if real is None or real.tam != disco.tam:
        raise RuntimeError("La tarjeta ya no está conectada (o se cambió por otra). Pulsa «Volver a buscar».")
    return real


def trabajo_tarjeta(ctx: Contexto, accion: str, disco: Disco, copia: Optional[Path] = None,
                    completa: bool = True, aceptar_huecos: bool = False) -> dict:
    """Revisar o reparar una tarjeta (recuperador.core.salud_tarjeta).

    accion: diagnosticar (solo lee) | solo_lectura | corregir | probar | formatear.
    Todas menos diagnosticar escriben en la tarjeta y exigen la copia completa de ella."""
    st = _motor("salud_tarjeta")
    # lo que diga la interfaz no basta: el disco se vuelve a pedir a Windows por su numero
    # (si entretanto se cambio de tarjeta, no mide lo mismo y no se toca)
    disco = _disco_de_windows(disco)
    if accion == "diagnosticar":
        return st.diagnosticar(disco, copia, progreso=ctx.progreso)
    ctx.progreso(0.0, "Comprobando que la copia de la tarjeta está completa…")
    if accion == "solo_lectura":
        r = st.quitar_solo_lectura(disco, copia, aceptar_huecos=aceptar_huecos)
    elif accion == "corregir":
        ctx.progreso(0.2, "Corrigiendo el sistema de archivos (chkdsk)…")
        r = st.corregir(disco, copia, aceptar_huecos=aceptar_huecos)
    elif accion == "formatear":
        ctx.progreso(0.2, "Formateando…")
        r = st.formatear(disco, copia, aceptar_huecos=aceptar_huecos)
    elif accion == "probar":
        r = st.probar_y_dejar_lista(disco, copia, ctx.progreso, ctx.cancel, completa=completa,
                                    aceptar_huecos=aceptar_huecos)
    else:
        raise ValueError(f"acción desconocida: {accion}")
    ctx.progreso(1.0, "Listo")
    return r
