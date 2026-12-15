"""Fotos de ejemplo para la interfaz simulada (navegador sin Python) y para las capturas y GIF
del README: fractales con ruido, nunca fotos de personas.

    python empaquetado/hacer_muestras.py      ->  interfaz/public/muestra/f01.jpg … f12.jpg
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image

SALIDA = Path(__file__).resolve().parents[1] / "interfaz" / "public" / "muestra"
# (centro, ancho visible, desfase de color, Julia c o None para Mandelbrot)
VISTAS = [
    (-0.745 + 0.113j, 0.03, 0.0, None), (-0.16 + 1.04j, 0.05, 0.35, None), (0.285 + 0.01j, 0.2, 0.6, None),
    (-1.25 + 0.02j, 0.12, 0.15, None), (0, 3.0, 0.5, -0.8 + 0.156j), (0, 2.8, 0.8, 0.285 + 0.01j),
    (-0.7436 + 0.1318j, 0.004, 0.25, None), (0, 3.2, 0.05, -0.4 + 0.6j), (-0.088 + 0.654j, 0.02, 0.7, None),
    (0.3 - 0.02j, 0.08, 0.45, None), (0, 2.6, 0.9, -0.70176 - 0.3842j), (-1.768 + 0.0j, 0.03, 0.2, None),
]


def fractal(centro: complex, ancho: float, tono: float, c: complex | None, w: int = 400, h: int = 300) -> Image.Image:
    xs = np.linspace(centro.real - ancho / 2, centro.real + ancho / 2, w)
    ys = np.linspace(centro.imag - ancho * h / w / 2, centro.imag + ancho * h / w / 2, h)
    z = xs[None, :] + 1j * ys[:, None]
    k = z.copy() if c is None else np.full_like(z, c)
    n = np.zeros(z.shape)
    for i in range(160):
        vivo = np.abs(z) < 4
        z[vivo] = z[vivo] ** 2 + k[vivo]
        n[vivo] += 1
    t = (np.sqrt(n / 160) + tono) % 1.0
    rgb = np.stack([0.5 + 0.5 * np.cos(2 * np.pi * (t + d)) for d in (0.0, 0.33, 0.67)], -1)
    rgb[n >= 160] *= 0.25
    rgb += np.random.default_rng(int(tono * 100)).normal(0, 0.03, rgb.shape)   # ruido de cámara
    return Image.fromarray((np.clip(rgb, 0, 1) * 255).astype(np.uint8))


if __name__ == "__main__":
    SALIDA.mkdir(parents=True, exist_ok=True)
    for i, v in enumerate(VISTAS, 1):
        fractal(*v).save(SALIDA / f"f{i:02d}.jpg", quality=82)
    print(f"{len(VISTAS)} fotos en {SALIDA}")
