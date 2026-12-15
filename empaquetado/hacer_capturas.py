"""Capturas y GIF del README, sacados de la interfaz con datos de ejemplo (nada de una tarjeta real).

Necesita el servidor de desarrollo de la interfaz y Microsoft Edge:

    npm --prefix interfaz run dev            (en otra terminal)
    python empaquetado/hacer_muestras.py      (fotos de ejemplo: fractales)
    python empaquetado/hacer_capturas.py      ->  docs/captura_*.png y docs/gif_*.gif

Maneja Edge sin ventana por su protocolo de depuración (solo en esta computadora: 127.0.0.1).
"""
from __future__ import annotations

import asyncio
import base64
import io
import json
import shutil
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path

import websockets
from PIL import Image

RAIZ = Path(__file__).resolve().parents[1]
DOCS = RAIZ / "docs"
URL = "http://localhost:5173"
EDGE = [Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
        Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe")]
ANCHO, ALTO = 1360, 860
PUERTO = 9333

# un puntero dibujado que sigue al ratón (sin ventana no hay puntero real)
PUNTERO = """
(() => { if (document.getElementById('__puntero')) return;
  const d = document.createElement('div'); d.id = '__puntero';
  d.innerHTML = '<svg width="22" height="22" viewBox="0 0 22 22"><path d="M3 2l14 8-6 1.6L8 18z" fill="#fff" stroke="#231b16" stroke-width="1.6" stroke-linejoin="round"/></svg>';
  d.style.cssText = 'position:fixed;left:-40px;top:-40px;z-index:99999;pointer-events:none;transition:transform 90ms;filter:drop-shadow(0 2px 3px rgba(0,0,0,.35))';
  document.body.appendChild(d);
  addEventListener('mousemove', e => { d.style.left = e.clientX - 3 + 'px'; d.style.top = e.clientY - 2 + 'px'; }, true);
  addEventListener('mousedown', () => d.style.transform = 'scale(.85)', true);
  addEventListener('mouseup', () => d.style.transform = '', true);
})()"""


class Edge:
    def __init__(self, ws):
        self.ws, self.n, self.raton = ws, 0, (ANCHO // 2, ALTO // 2)

    async def cdp(self, metodo: str, **params):
        self.n += 1
        mio = self.n
        await self.ws.send(json.dumps({"id": mio, "method": metodo, "params": params}))
        while True:
            m = json.loads(await self.ws.recv())
            if m.get("id") == mio:
                if "error" in m:
                    raise RuntimeError(f"{metodo}: {m['error']}")
                return m.get("result", {})

    async def js(self, codigo: str):
        r = await self.cdp("Runtime.evaluate", expression=codigo, awaitPromise=True, returnByValue=True)
        return r.get("result", {}).get("value")

    async def ir(self, hash_: str, tema: str = "light"):
        await self.cdp("Emulation.setEmulatedMedia", features=[{"name": "prefers-color-scheme", "value": tema},
                                                                 {"name": "prefers-reduced-motion", "value": "no-preference"}])
        await self.cdp("Page.navigate", url=f"{URL}/?{time.time()}#{hash_}")
        await asyncio.sleep(2.0)
        await self.js(PUNTERO)
        await self.mover(*self.raton, pasos=1)

    async def foto(self) -> Image.Image:
        r = await self.cdp("Page.captureScreenshot", format="png")
        return Image.open(io.BytesIO(base64.b64decode(r["data"]))).convert("RGB")

    async def centro(self, selector: str) -> tuple[int, int]:
        r = await self.js(f"(() => {{ const e = document.querySelector({json.dumps(selector)}); if (!e) return null; const b = e.getBoundingClientRect();"
                          f" return [b.left + b.width / 2, b.top + b.height / 2]; }})()")
        if r is None:
            (await self.foto()).save(Path(tempfile.gettempdir()) / "sdrevive_captura_fallo.png")
            raise SystemExit(f"No está en pantalla: {selector} (ver sdrevive_captura_fallo.png en la carpeta temporal)")
        return int(r[0]), int(r[1])

    async def mover(self, x: int, y: int, pasos: int = 12, boton: str = "none", grabar=None):
        x0, y0 = self.raton
        for i in range(1, pasos + 1):
            t = i / pasos
            t = 1 - (1 - t) ** 3                      # frena al llegar, como una mano
            await self.cdp("Input.dispatchMouseEvent", type="mouseMoved", x=x0 + (x - x0) * t, y=y0 + (y - y0) * t,
                           button=boton, buttons=1 if boton == "left" else 0)
            if grabar:
                await grabar.cuadro()
        self.raton = (x, y)

    async def clic(self, selector: str, grabar=None, veces: int = 1):
        x, y = await self.centro(selector)
        await self.mover(x, y, grabar=grabar)
        for n in range(1, veces + 1):
            for tipo in ("mousePressed", "mouseReleased"):
                await self.cdp("Input.dispatchMouseEvent", type=tipo, x=x, y=y, button="left", clickCount=n)


class Grabacion:
    def __init__(self, edge: Edge, escala: float = 0.66):
        self.edge, self.escala, self.cuadros = edge, escala, []

    async def cuadro(self):
        im = await self.edge.foto()
        self.cuadros.append(im.resize((round(im.width * self.escala), round(im.height * self.escala)), Image.LANCZOS))

    async def durante(self, segundos: float, cada: float = 0.12):
        fin = time.time() + segundos
        while time.time() < fin:
            await self.cuadro()
            await asyncio.sleep(cada)

    def guardar(self, ruta: Path, ms: int = 110):
        # una sola paleta para todo el GIF: sin parpadeo de colores entre cuadros
        muestra = Image.new("RGB", (self.cuadros[0].width, self.cuadros[0].height * 3))
        for i, k in enumerate((0, len(self.cuadros) // 2, -1)):
            muestra.paste(self.cuadros[k], (0, i * self.cuadros[0].height))
        paleta = muestra.quantize(255, method=Image.Quantize.MEDIANCUT)
        cuadros = [c.quantize(palette=paleta, dither=Image.Dither.NONE) for c in self.cuadros]
        duraciones = [ms] * len(cuadros)
        duraciones[-1] = 2600                         # se queda en el final antes de repetir
        cuadros[0].save(ruta, save_all=True, append_images=cuadros[1:], duration=duraciones, loop=0, optimize=True)
        print(f"{ruta.name}: {len(cuadros)} cuadros, {ruta.stat().st_size / 1e6:.1f} MB")


async def foto_fija(e: Edge, ruta: Path):
    """Captura sin el puntero, en 256 colores (el grano del papel no necesita más)."""
    await e.js("document.getElementById('__puntero')?.style.setProperty('display', 'none')")
    im = await e.foto()
    im.quantize(256, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE).save(ruta, optimize=True)
    await e.js("document.getElementById('__puntero')?.style.removeProperty('display')")
    print(f"{ruta.name}: {ruta.stat().st_size / 1e3:.0f} kB")


async def rescate(e: Edge):
    """Inicio → «Rescatar esta tarjeta» → elegir carpeta → empezar → van apareciendo las fotos → una en grande."""
    await e.ir("inicio")
    g = Grabacion(e)
    await g.durante(1.4)
    await e.clic(".mesa .boton.principal", g)
    await g.durante(0.8)
    await e.clic(".inspector .carpeta button", g)
    await g.durante(0.5)
    await e.clic(".inspector .pie .boton.principal", g)
    await g.durante(7.5)
    await e.clic(".galeria .pieza:nth-child(3)", g, veces=2)
    await g.durante(1.6)
    await e.clic(".grande-imagen .flecha.der", g)
    await g.durante(1.2)
    g.guardar(DOCS / "gif_rescate.gif")


async def mejorar(e: Edge):
    """Mejorar: llegan los videos, se arrastra la cortina antes / después."""
    await e.ir("mejorar")
    rutas = [r"E:\DCIM\100NIKON\nikon_original.avi", r"E:\DCIM\100NIKON\DSCN4037.AVI", r"E:\DCIM\100NIKON\DSCN4040.JPG"]
    await e.js(f"dispatchEvent(new CustomEvent('recuperador:mejorar', {{ detail: {json.dumps(rutas)} }}))")
    await asyncio.sleep(2.5)
    await foto_fija(e, DOCS / "captura_mejorar_web.png")
    g = Grabacion(e)
    await g.durante(0.6)
    cx, cy = await e.centro(".lienzo")
    izq, der = await e.js("(() => { const b = document.querySelector('.lienzo').getBoundingClientRect(); return [b.left, b.right]; })()")
    await e.mover(cx, cy, grabar=g)
    await e.cdp("Input.dispatchMouseEvent", type="mousePressed", x=cx, y=cy, button="left", clickCount=1)
    for x in (izq + 60, der - 60, cx + 40):
        await e.mover(int(x), cy, pasos=16, boton="left", grabar=g)
    await e.cdp("Input.dispatchMouseEvent", type="mouseReleased", x=cx + 40, y=cy, button="left", clickCount=1)
    await g.durante(0.8)
    await e.clic(".cola .clip:nth-child(2)", g)
    await g.durante(2.2)
    g.guardar(DOCS / "gif_mejorar.gif")


async def principal():
    edge = next((p for p in EDGE if p.is_file()), None)
    if edge is None:
        raise SystemExit("No encontré Microsoft Edge.")
    try:
        urllib.request.urlopen(URL, timeout=3)
    except OSError:
        raise SystemExit(f"No responde {URL}: arranca antes `npm --prefix interfaz run dev`.")
    perfil = tempfile.mkdtemp(prefix="sdrevive_capturas_")
    proc = subprocess.Popen([str(edge), "--headless=new", "--disable-gpu", "--hide-scrollbars", "--force-device-scale-factor=1",
                             f"--window-size={ANCHO},{ALTO}", f"--remote-debugging-port={PUERTO}", "--remote-debugging-address=127.0.0.1",
                             f"--user-data-dir={perfil}", "--no-first-run", "about:blank"])
    try:
        for _ in range(50):
            try:
                paginas = json.load(urllib.request.urlopen(f"http://127.0.0.1:{PUERTO}/json", timeout=1))
                ws_url = next(p["webSocketDebuggerUrl"] for p in paginas if p["type"] == "page")
                break
            except (OSError, StopIteration):
                time.sleep(0.2)
        else:
            raise SystemExit("Edge no abrió el puerto de depuración.")
        async with websockets.connect(ws_url, max_size=64 * 1024 * 1024) as ws:
            e = Edge(ws)
            await e.cdp("Emulation.setDeviceMetricsOverride", width=ANCHO, height=ALTO, deviceScaleFactor=1, mobile=False)
            await rescate(e)
            await mejorar(e)
            await e.ir("inicio")
            await foto_fija(e, DOCS / "captura_inicio_web.png")
    finally:
        proc.terminate()
        shutil.rmtree(perfil, ignore_errors=True)


if __name__ == "__main__":
    asyncio.run(principal())
