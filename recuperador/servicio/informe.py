"""Informe del rescate: una pagina HTML suelta en la carpeta de salida, para guardarla o entregarla."""
from __future__ import annotations

import html
from datetime import datetime
from pathlib import Path
from typing import Iterable, Optional

from ..core.organizar import CARPETA_REPETIDOS, CARPETA_SIN_FECHA, Organizado
from ..core.tipos import FALLO, OK, PARCIAL, ResultadoArchivo, ruta_unica
from . import utiles


_ESTADO_LLANO = {OK: "Completo", PARCIAL: "Parcial", FALLO: "No se pudo"}
_CSS = """
body{font:15px/1.5 "Segoe UI",system-ui,sans-serif;margin:0;background:#f6f5f2;color:#1d1c1a}
main{max-width:1100px;margin:0 auto;padding:32px 24px 64px}
h1{font-size:26px;margin:0 0 4px}h2{font-size:18px;margin:32px 0 8px}
.sub{color:#6b6862;margin:0 0 24px}
.cifras{display:flex;gap:12px;flex-wrap:wrap}
.cifra{background:#fff;border:1px solid #e3e0da;border-radius:10px;padding:12px 16px;min-width:120px}
.cifra b{display:block;font-size:24px}
.notas li{margin:4px 0}
table{width:100%;border-collapse:collapse;background:#fff;border:1px solid #e3e0da;border-radius:10px;overflow:hidden}
th,td{text-align:left;padding:8px 10px;border-bottom:1px solid #eeebe6;vertical-align:top}
th{background:#efede8;font-weight:600}
td.mini{width:72px}td.mini img{width:64px;height:64px;object-fit:cover;border-radius:6px;display:block}
.OK{color:#1f7a3a;font-weight:600}.PARCIAL{color:#a26200;font-weight:600}.FALLO{color:#b3261e;font-weight:600}
.ruta{font-family:Consolas,monospace;font-size:13px;word-break:break-all}
footer{margin-top:32px;color:#6b6862;font-size:13px}
"""


def _rel(ruta: Path, carpeta: Path) -> str:
    try:
        return ruta.resolve().relative_to(carpeta.resolve()).as_posix()
    except (ValueError, OSError):
        return ""


def escribir_informe(carpeta: Path, resultados: list[ResultadoArchivo], *, origen: str = "",
                     notas: Iterable[str] = (), organizado: Optional[Organizado] = None,
                     cuando: Optional[datetime] = None) -> Path:
    """Escribe <carpeta>/informe_rescate.html (sin pisar uno anterior) y devuelve su ruta.

    Es una pagina suelta: sin scripts ni nada de fuera; todo el texto va escapado (los nombres
    salen de la tarjeta)."""
    carpeta = Path(carpeta)
    cuando = cuando or datetime.now()
    e = html.escape
    cuenta = {OK: 0, PARCIAL: 0, FALLO: 0}
    for r in resultados:
        cuenta[r.estado] = cuenta.get(r.estado, 0) + 1
    filas = []
    for r in resultados:
        rel = _rel(Path(r.salida), carpeta) if r.salida is not None else ""
        clase = utiles.clase_de(r.tipo)
        mini = (f'<img src="{e(rel, quote=True)}" alt="" loading="lazy">'
                if rel and clase == "foto" and r.estado != FALLO and r.tipo.upper() in ("JPG", "JPEG", "PNG", "GIF", "WEBP", "BMP")
                else "")
        enlace = f'<a class="ruta" href="{e(rel, quote=True)}">{e(rel)}</a>' if rel else '<span class="ruta">—</span>'
        filas.append(
            f'<tr><td class="mini">{mini}</td><td>{enlace}<br><small>{e(utiles.tipo_llano(r.tipo))}'
            f'{" · " + e(utiles.tam_legible(r.tam)) if r.tam else ""}</small></td>'
            f'<td class="{e(r.estado)}">{e(_ESTADO_LLANO.get(r.estado, r.estado))}</td>'
            f'<td>{e(r.detalle)}<br><small class="ruta">{e(r.origen)}</small></td></tr>')
    extra = []
    if organizado is not None:
        if organizado.repetidos:
            n = organizado.repetidos
            extra.append(f"{n} {'archivo repetido quedó apartado' if n == 1 else 'archivos repetidos quedaron apartados'} "
                         f"en la carpeta «{CARPETA_REPETIDOS}» (no se borró nada).")
        if organizado.por_fecha or organizado.sin_fecha:
            extra.append(f"Ordenados por año y mes: {organizado.por_fecha}; sin fecha creíble "
                         f"(en «{CARPETA_SIN_FECHA}»): {organizado.sin_fecha}.")
    lista_notas = "".join(f"<li>{e(n)}</li>" for n in [*notas, *extra])
    pagina = f"""<!DOCTYPE html>
<html lang="es"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src 'self' file:; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<meta name="generator" content="SDRevive">
<title>Informe del rescate · {e(cuando.strftime('%Y-%m-%d %H:%M'))}</title>
<style>{_CSS}</style></head><body><main>
<h1>Informe del rescate</h1>
<p class="sub">{e(cuando.strftime('%d/%m/%Y %H:%M'))}{' · ' + e(origen) if origen else ''}</p>
<div class="cifras">
<div class="cifra"><b>{len(resultados)}</b>archivos</div>
<div class="cifra"><b class="OK">{cuenta[OK]}</b>completos</div>
<div class="cifra"><b class="PARCIAL">{cuenta[PARCIAL]}</b>parciales</div>
<div class="cifra"><b class="FALLO">{cuenta[FALLO]}</b>no se pudieron</div>
</div>
{'<h2>Notas</h2><ul class="notas">' + lista_notas + '</ul>' if lista_notas else ''}
<h2>Archivos</h2>
<table><thead><tr><th></th><th>Archivo</th><th>Estado</th><th>Qué pasó</th></tr></thead>
<tbody>{''.join(filas)}</tbody></table>
<footer>«Completo»: se abrió entero y nada indica que esté mezclado con otro archivo. «Parcial»: se
salvó una parte; revisa que se vea bien. Hecho con SDRevive, sin conexión a internet.</footer>
</main></body></html>
"""
    destino = ruta_unica(carpeta, "informe_rescate.html")
    destino.write_text(pagina, encoding="utf-8")
    return destino
