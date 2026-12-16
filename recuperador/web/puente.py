"""Puente entre la ventana web (interfaz/) y Python.

La pagina llama a los metodos publicos de `Api` (window.pywebview.api.<metodo>); cada llamada
corre en su propio hilo y devuelve JSON. Los trabajos largos (recuperar, reparar, convertir,
mejorar, revisar) corren en un hilo aparte y avisan a la pagina con eventos:
window.__recuperador({trabajo, tipo: "progreso" | "resultado" | "elemento" | "fin" | "cancelado" | "fallo", ...}).

Las reglas de siempre no cambian: los trabajos son los mismos de recuperador.servicio.trabajos.
"""
from __future__ import annotations

import base64
import dataclasses
import io
import json
import os
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path
from typing import Any, Callable, Optional

from recuperador.core.seguridad import programa_de_windows
from recuperador.core.tipos import FALLO, Cancelado, Cancelador, Disco, ResultadoArchivo
from recuperador.servicio import energia, trabajos, utiles
from recuperador.web import aviso_windows

AJUSTES = Path(os.environ.get("APPDATA") or Path.home()) / "Recuperador" / "ajustes.json"   # carpeta del nombre anterior: así se conservan los ajustes

FILTROS_ARCHIVOS = {
    "video": ("Videos (*.avi;*.mp4;*.mov;*.mkv;*.mts;*.m2ts;*.3gp;*.mpg;*.mpeg;*.wmv;*.m4v)", "Todos los archivos (*.*)"),
    "foto": ("Fotos (*.jpg;*.jpeg;*.png;*.tif;*.tiff;*.heic;*.webp;*.bmp;*.nef;*.cr2;*.arw;*.dng)", "Todos los archivos (*.*)"),
    "todo": ("Fotos y videos (*.jpg;*.jpeg;*.png;*.tif;*.heic;*.webp;*.nef;*.cr2;*.avi;*.mp4;*.mov;*.mkv;*.mts;*.3gp)",
             "Todos los archivos (*.*)"),
    "imagen_disco": ("Copias de tarjeta (*.img;*.dd;*.bin;*.raw)", "Todos los archivos (*.*)"),
    "sonido": ("Videos y sonidos (*.avi;*.mp4;*.mov;*.mkv;*.mts;*.3gp;*.mpg;*.wmv;*.m4v;*.wav;*.mp3;*.m4a;*.aac;"
               "*.flac;*.ogg;*.wma)", "Todos los archivos (*.*)"),
}


def _a_json(x: Any) -> Any:
    if dataclasses.is_dataclass(x) and not isinstance(x, type):
        return {k: _a_json(v) for k, v in dataclasses.asdict(x).items()}
    if isinstance(x, Path):
        return str(x)
    if isinstance(x, dict):
        return {str(k): _a_json(v) for k, v in x.items()}
    if isinstance(x, (list, tuple, set)):
        return [_a_json(v) for v in x]
    if isinstance(x, (str, int, float, bool)) or x is None:
        return x
    return str(x)


def _miniatura_foto(ruta: Path, lado: int = 160) -> Optional[str]:
    try:
        from PIL import Image, ImageOps
        with Image.open(ruta) as im:
            im = ImageOps.exif_transpose(im)
            im.thumbnail((lado, lado))
            b = io.BytesIO()
            im.convert("RGB").save(b, "JPEG", quality=80)
        return "data:image/jpeg;base64," + base64.b64encode(b.getvalue()).decode("ascii")
    except Exception:       # noqa: BLE001 - sin miniatura no pasa nada
        return None


def resultado_a_json(res: ResultadoArchivo) -> dict:
    clase = utiles.clase_de(res.tipo)
    d = {"origen": res.origen, "salida": str(res.salida) if res.salida else None, "tipo": res.tipo,
         "clase": clase, "tipo_llano": utiles.tipo_llano(res.tipo), "estado": res.estado, "detalle": res.detalle,
         "tam": res.tam, "tam_legible": utiles.tam_legible(res.tam) if res.tam else "", "miniatura": None}
    if res.salida is not None and res.estado != FALLO and clase == "foto":
        d["miniatura"] = _miniatura_foto(Path(res.salida))
    return d


class ContextoWeb:
    """El `ctx` que reciben las funciones de recuperador.servicio.trabajos."""

    INTERVALO = 0.08

    def __init__(self, ident: str, avisar: Callable[[dict], None]) -> None:
        self.ident = ident
        self._avisar = avisar
        self.cancel = Cancelador()
        self.notas: list[str] = []
        self.resultados: list[ResultadoArchivo] = []
        self._ultimo = 0.0
        self.inicio = time.monotonic()

    def _evento(self, tipo: str, **datos) -> None:
        evento = {"trabajo": self.ident, "tipo": tipo, **datos}
        if tipo in ("fin", "fallo", "cancelado"):
            self.final = evento
        self._avisar(evento)

    def progreso(self, fraccion: float, mensaje: str) -> None:
        ahora = time.monotonic()
        try:
            f = min(1.0, max(0.0, float(fraccion)))
        except (TypeError, ValueError):
            f = 0.0
        if f >= 1.0 or ahora - self._ultimo >= self.INTERVALO:
            self._ultimo = ahora
            self._evento("progreso", fraccion=f, texto=str(mensaje), segundos=ahora - self.inicio)

    def tramo(self, inicio: float, fin: float, prefijo: str = ""):
        def cb(f: float, m: str) -> None:
            try:
                f = min(1.0, max(0.0, float(f)))
            except (TypeError, ValueError):
                f = 0.0
            self.progreso(inicio + (fin - inicio) * f * 0.999, f"{prefijo}{m}")
        return cb

    def emitir(self, objeto: Any) -> None:
        self._evento("elemento", dato=_a_json(objeto))

    def resultado(self, res: ResultadoArchivo) -> None:
        self.resultados.append(res)
        self._evento("resultado", resultado=resultado_a_json(res))

    def nota(self, texto: str) -> None:
        self.notas.append(texto)


def es_administrador() -> bool:
    """Abierto como administrador: Windows no deja soltar archivos desde el Explorador (que
    corre sin elevar) en esta ventana, así que la interfaz no lo ofrece."""
    try:
        import ctypes
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:       # noqa: BLE001 - fuera de Windows
        return False



def _ruta_local(ruta) -> Optional[Path]:
    """`ruta` como ruta completa de este equipo, o None si es de red (una ruta UNC) o rara."""
    texto = str(ruta or "").strip()
    if not texto or texto.startswith(("\\\\", "//")) or "\x00" in texto:
        return None
    p = Path(texto)
    if not p.is_absolute():
        return None
    try:
        p = p.resolve()
    except (OSError, RuntimeError):
        return None
    return None if str(p).startswith(("\\\\", "//")) else p


def _es_medio(p: Path) -> bool:
    t = p.suffix.upper().lstrip(".")
    return t in utiles.TIPOS_FOTO or t in utiles.TIPOS_VIDEO or t in utiles.TIPOS_SONIDO

class Api:
    """Lo que la pagina puede pedir. Los nombres son los de window.pywebview.api.*"""

    def __init__(self) -> None:
        self._ventana = None
        self._trabajos: dict[str, ContextoWeb] = {}
        self._cuenta = 0
        self._cerrojo = threading.Lock()
        self._cerrar_ya = False         # la persona confirmó cerrar aunque hubiera un trabajo
        self._informes: set[str] = set()   # informes HTML que escribio un rescate: los unicos .html que se abren

    # ------------------------------------------------------------ interno (no expuesto)
    def _poner_ventana(self, ventana) -> None:
        self._ventana = ventana

    def _avisar(self, evento: dict) -> None:
        v = self._ventana
        if v is None:
            return
        try:
            v.evaluate_js(f"window.__recuperador && window.__recuperador({json.dumps(evento, ensure_ascii=False)})")
        except Exception:       # noqa: BLE001 - la ventana pudo cerrarse
            pass

    def _leer_ajustes(self) -> dict:
        try:
            return json.loads(AJUSTES.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    # ------------------------------------------------------------ arranque y ajustes
    def arranque(self) -> dict:
        from recuperador.core import mejorar_ia, mejorar_vsr
        return {"ia": mejorar_ia.motivo_no_disponible(), "ia_video": mejorar_vsr.motivo_no_disponible(),
                "tarjeta_grafica": mejorar_ia.usa_tarjeta_grafica(),
                "formatos_imagen": utiles.FORMATOS_IMAGEN, "formatos_video": utiles.FORMATOS_VIDEO,
                "ajustes": self._leer_ajustes(), "administrador": es_administrador()}

    def tema_ventana(self, oscuro: bool) -> bool:
        """La interfaz cambió de tema (o lo tomó del sistema): la barra de título lo sigue."""
        from .app import barra_titulo
        barra_titulo(bool(oscuro))
        return True

    def guardar_ajuste(self, clave: str, valor: Any) -> bool:
        with self._cerrojo:
            a = self._leer_ajustes()
            a[str(clave)] = valor
            try:
                AJUSTES.parent.mkdir(parents=True, exist_ok=True)
                tmp = AJUSTES.with_suffix(".tmp")
                tmp.write_text(json.dumps(a, ensure_ascii=False, indent=1), encoding="utf-8")
                tmp.replace(AJUSTES)
                return True
            except OSError:
                return False

    # ------------------------------------------------------------ archivos y carpetas
    def elegir_carpeta(self, inicial: str = "") -> Optional[str]:
        import webview
        r = self._ventana.create_file_dialog(webview.FileDialog.FOLDER, directory=inicial or "")
        return str(r[0]) if r else None

    def elegir_archivos(self, clase: str = "todo", varios: bool = True) -> list[str]:
        import webview
        r = self._ventana.create_file_dialog(webview.FileDialog.OPEN, allow_multiple=bool(varios),
                                             file_types=FILTROS_ARCHIVOS.get(clase, FILTROS_ARCHIVOS["todo"]))
        return [str(x) for x in (r or [])]

    def expandir(self, rutas: list[str]) -> list[dict]:
        """Archivos sueltos y carpetas -> lista de archivos con tamaño y clase (foto/video/otro)."""
        salida = []
        for ruta in utiles.expandir_rutas([Path(r) for r in rutas]):
            try:
                tam = ruta.stat().st_size
            except OSError:
                tam = 0
            salida.append({"ruta": str(ruta), "nombre": ruta.name, "tam": tam,
                           "tam_legible": utiles.tam_legible(tam), "clase": utiles.clase_de_ruta(ruta)})
        return salida

    def copia_sugerida(self, carpeta: str) -> Optional[str]:
        """La copia de la tarjeta que dejó «Rescatar fotos» en esa carpeta (la más reciente), para
        no pedirle a la persona que la busque. Solo mira nombres: «Revisar tarjeta» comprueba después
        que sea una copia terminada de esa misma tarjeta antes de escribir nada."""
        try:
            d = Path(carpeta)
            copias = [p for p in d.glob("imagen_disco*.img") if p.is_file()] if carpeta and d.is_dir() else []
        except OSError:
            return None
        return str(max(copias, key=lambda p: p.stat().st_mtime)) if copias else None

    def espacio_libre(self, carpeta: str) -> int:
        return int(utiles.espacio_libre(Path(carpeta)))

    def abrir(self, ruta: str) -> bool:
        """Abre un resultado con su programa de Windows. Solo carpetas y fotos, videos o sonidos
        que existan en este equipo: nunca un programa, un acceso directo ni una ruta de red, por
        mucho que lo pida la interfaz (la aplicacion corre como administrador). Ademas, el informe
        HTML que acaba de escribir un rescate de esta sesion (y ningun otro .html)."""
        p = _ruta_local(ruta)
        informe = p is not None and p.is_file() and os.path.normcase(str(p)) in self._informes
        if p is None or not (p.is_dir() or (p.is_file() and _es_medio(p)) or informe):
            return False
        try:
            os.startfile(str(p))          # noqa: S606 - abrir con el programa de Windows
            return True
        except OSError:
            return False

    def mostrar_en_carpeta(self, ruta: str) -> bool:
        p = _ruta_local(ruta)
        if p is None:
            return False
        try:
            subprocess.Popen([programa_de_windows("explorer"), "/select,", str(p)])
            return True
        except OSError:
            return False

    def copia_sin_leer(self, copia: str) -> Optional[int]:
        """Bytes de la tarjeta que no se pudieron leer al hacer esa copia (para avisar antes de
        escribir en ella). None si no se sabe."""
        from recuperador.core import salud_tarjeta
        return salud_tarjeta.bytes_sin_copiar(Path(copia)) if copia else None

    # ------------------------------------------------------------ discos y videos
    def discos(self) -> list[dict]:
        return [{**_a_json(d), "tam_legible": utiles.tam_legible(d.tam)}
                for d in trabajos.trabajo_listar_discos(None)]

    def info_video(self, ruta: str) -> Optional[dict]:
        from recuperador.core import vista_previa
        return vista_previa.informacion(Path(ruta))

    def miniatura(self, ruta: str, segundo: float = 0.0, ancho: int = 320) -> Optional[str]:
        from recuperador.core import vista_previa
        p = Path(ruta)
        if utiles.clase_de_ruta(p) == "foto":
            return _miniatura_foto(p, ancho)
        return vista_previa.fotograma(p, float(segundo or 0), int(ancho))

    def vista_previa(self, ruta: str, opciones: dict, segundo: Optional[float] = None) -> dict:
        from recuperador.core import mejorar, vista_previa
        try:
            if utiles.clase_de_ruta(Path(ruta)) == "foto":
                return {"ok": True, **vista_previa.vista_previa_foto(Path(ruta), self._opciones_mejora(opciones))}
            return {"ok": True, **vista_previa.vista_previa(Path(ruta), self._opciones_mejora(opciones),
                                                            None if segundo is None else float(segundo))}
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "mensaje": utiles.mensaje_llano(e) if not isinstance(e, ValueError) else str(e)}

    @staticmethod
    def _opciones_mejora(o: dict):
        from recuperador.core.mejorar import OpcionesMejora
        o = o or {}
        return OpcionesMejora(resolucion=str(o.get("resolucion", "4K")), metodo=str(o.get("metodo", "clasico")),
                              limpiar_imagen=bool(o.get("limpiar_imagen", True)),
                              limpiar_sonido=bool(o.get("limpiar_sonido", True)),
                              agudos=bool(o.get("agudos", False)), formato=str(o.get("formato", "MP4")))

    # ------------------------------------------------------------ trabajos
    def ocupado(self) -> bool:
        with self._cerrojo:
            return self._ocupado()

    def _ocupado(self) -> bool:
        """Con el cerrojo ya tomado."""
        return any(not c.cancel.cancelado and getattr(c, "principal", True) and getattr(c, "vivo", False)
                   for c in self._trabajos.values())

    def empezar(self, clase: str, datos: dict) -> dict:
        """clase: recuperar | reparar | convertir | mejorar | sonido | tarjeta | revisar. Devuelve {ok, trabajo} o {ok: False, mensaje}."""
        datos = datos or {}
        principal = clase != "revisar"
        en_curso = {"ok": False, "mensaje": "Ya hay un trabajo en curso. Espera a que termine o cancélalo."}
        if principal and self.ocupado():
            return en_curso
        funcion, raiz = self._preparar(clase, datos)
        # comprobar y apuntar en un solo paso: dos clics casi a la vez no lanzan dos trabajos
        with self._cerrojo:
            if principal and self._ocupado():
                return en_curso
            self._cuenta += 1
            ident = f"{clase}-{self._cuenta}"
            ctx = ContextoWeb(ident, self._avisar)
            ctx.principal = principal
            ctx.vivo = True
            self._trabajos[ident] = ctx

        def correr() -> None:
            try:
                if principal:
                    with energia.sin_suspender():
                        valor = funcion(ctx)
                else:
                    valor = funcion(ctx)
            except Cancelado:
                ctx._evento("cancelado", notas=ctx.notas, resumen=self._resumen(ctx, raiz))
            except BaseException as e:  # noqa: BLE001 - nunca debe tumbar la aplicacion
                ctx._evento("fallo", mensaje=utiles.mensaje_llano(e), detalle=traceback.format_exc(),
                            notas=ctx.notas, resumen=self._resumen(ctx, raiz))
            else:
                ctx._evento("fin", valor=_a_json(valor), notas=ctx.notas, resumen=self._resumen(ctx, raiz),
                            segundos=time.monotonic() - ctx.inicio)
            finally:
                with self._cerrojo:
                    ctx.vivo = False
                    self._trabajos.pop(ident, None)     # terminado: ya no hay nada que cancelar
                if principal and getattr(ctx, "final", None):
                    try:      # trabajo largo y ventana en segundo plano: aviso de Windows
                        aviso_windows.al_terminar(clase, ctx.final, time.monotonic() - ctx.inicio)
                    except Exception:   # noqa: BLE001 - es solo un aviso
                        pass

        threading.Thread(target=correr, name=f"trabajo {ident}", daemon=True).start()
        return {"ok": True, "trabajo": ident}

    @staticmethod
    def _resumen(ctx: ContextoWeb, raiz: Optional[str]) -> str:
        return utiles.resumen(ctx.resultados, raiz) if raiz and ctx.resultados else ""

    def _preparar(self, clase: str, d: dict):
        salida = Path(d["salida"]) if d.get("salida") else None
        if clase == "recuperar":
            origen = d.get("origen") or {}
            if origen.get("imagen"):
                o: Any = Path(origen["imagen"])
            else:
                o = Disco(int(origen["numero"]), str(origen.get("nombre", "")), int(origen.get("tam", 0)),
                          list(origen.get("letras") or []), bool(origen.get("removible", True)),
                          bool(origen.get("sistema", False)))
            def recuperar(c):
                valor = trabajos.trabajo_recuperar(c, o, salida, d.get("filtro", "todo"),
                                                   repetidos=d.get("repetidos") is True,
                                                   por_fecha=d.get("por_fecha") is True, informe_html=True)
                if valor and valor.get("informe"):
                    self._informes.add(os.path.normcase(str(Path(valor["informe"]).resolve())))
                return valor
            return recuperar, "recuperad"
        if clase == "reparar":
            entradas = [(Path(e["ruta"]), e.get("tipo", "")) for e in d.get("entradas", [])]
            ref = Path(d["referencia"]) if d.get("referencia") else None
            return (lambda c: trabajos.trabajo_reparar(c, entradas, salida, d.get("formato_foto"),
                                                       d.get("formato_video"), ref)), "reparad"
        if clase == "convertir":
            rutas = [Path(r) for r in d.get("rutas", [])]
            return (lambda c: trabajos.trabajo_convertir(c, rutas, salida, d["formato"])), "convertid"
        if clase == "mejorar":
            rutas = [Path(r) for r in d.get("rutas", [])]
            op = self._opciones_mejora(d.get("opciones") or {})
            tramos = {str(r): (float(t[0]), float(t[1])) for r, t in (d.get("tramos") or {}).items() if t}
            return (lambda c: trabajos.trabajo_mejorar(c, rutas, salida, op, tramos)), "mejorad"
        if clase == "sonido":
            from recuperador.core.sonido import OpcionesSonido
            rutas = [Path(r) for r in d.get("rutas", [])]
            o = d.get("opciones") or {}
            op = OpcionesSonido(modo=str(o.get("modo", "extraer")), formato=str(o.get("formato", "WAV")),
                                limpiar=bool(o.get("limpiar", False)), volumen=bool(o.get("volumen", False)),
                                a_48k=bool(o.get("a_48k", False)))
            return (lambda c: trabajos.trabajo_sonido(c, rutas, salida, op)), "procesad"
        if clase == "tarjeta":
            o = d.get("origen") or {}
            disco = Disco(int(o["numero"]), str(o.get("nombre", "")), int(o.get("tam", 0)),
                          list(o.get("letras") or []), bool(o.get("removible", False)), bool(o.get("sistema", False)))
            copia = Path(d["copia"]) if d.get("copia") else None
            return (lambda c: trabajos.trabajo_tarjeta(c, str(d.get("accion", "")), disco, copia,
                                                       bool(d.get("completa", True)),
                                                       aceptar_huecos=d.get("aceptar_huecos") is True)), None
        if clase == "revisar":
            rutas = [Path(r) for r in d.get("rutas", [])]
            return (lambda c: trabajos.trabajo_diagnosticar(c, rutas)), None
        raise ValueError(f"trabajo desconocido: {clase}")

    def cerrar_ventana(self) -> bool:
        """La persona confirmó cerrar con un trabajo en curso: se cancela y se cierra."""
        self._cerrar_ya = True
        self.cancelar()
        if self._ventana is not None:
            threading.Thread(target=self._ventana.destroy, daemon=True).start()
        return True

    def cancelar(self, ident: str = "") -> bool:
        hechos = False
        with self._cerrojo:
            lista = list(self._trabajos.items())     # otro hilo puede apuntar o quitar uno a la vez
        for k, c in lista:
            if not ident or k == ident:
                c.cancel.cancelar()
                hechos = True
        return hechos
