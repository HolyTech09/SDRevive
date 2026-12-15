"""Dibuja el icono de SDRevive, «chispa»: una tarjeta SD índigo (con su esquina cortada) que lleva
una foto dentro y una chispa amarilla de arreglo. Usa la paleta de la interfaz. Deja
empaquetado/sdrevive.ico (16-256 px), sdrevive.png y una copia para la interfaz
(interfaz/public/sdrevive.png).

    python empaquetado/hacer_icono.py
"""
from pathlib import Path

from PIL import Image, ImageDraw

AQUI = Path(__file__).resolve().parent
CUERPO = ((0x2e, 0x23, 0x5e), (0x1c, 0x15, 0x3c))   # índigo, más claro arriba (= --riel)
FOTO = (0x9b, 0x8a, 0xfb, 255)                        # = --acento del tema oscuro
CHISPA = (0xff, 0xd1, 0x66, 255)                      # = --riel-acento


def forma_sd(T: float) -> list[tuple[float, float]]:
    """Contorno de la tarjeta (sin redondear): rectángulo con la esquina superior derecha cortada."""
    x0, x1, y0, y1, corte = 0.13 * T, 0.87 * T, 0.04 * T, 0.96 * T, 0.22 * T
    return [(x0, y0), (x1 - corte, y0), (x1, y0 + corte), (x1, y1), (x0, y1)]


def estrella(cx: float, cy: float, r: float) -> list[tuple[float, float]]:
    """Chispa de cuatro puntas."""
    k = r * 0.28
    return [(cx, cy - r), (cx + k, cy - k), (cx + r, cy), (cx + k, cy + k),
            (cx, cy + r), (cx - k, cy + k), (cx - r, cy), (cx - k, cy - k)]


def dibujar(t: int) -> Image.Image:
    T = max(t * 4, 512)                     # se dibuja grande y se reduce: bordes suaves
    chico = t <= 24                          # en 16-24 px: sin contactos ni marco, trazos más gruesos
    # cuerpo: degradado vertical recortado con la forma de la SD (esquinas suavizadas con un trazo)
    a, b = CUERPO
    degradado = Image.new("RGB", (T, T))
    d0 = ImageDraw.Draw(degradado)
    for y in range(T):
        k = y / T
        d0.line([(0, y), (T, y)], fill=tuple(int(a[i] + (b[i] - a[i]) * k) for i in range(3)))
    mascara = Image.new("L", (T, T), 0)
    dm = ImageDraw.Draw(mascara)
    contorno = forma_sd(T)
    dm.polygon(contorno, fill=255)
    dm.line(contorno + [contorno[0]], fill=255, width=int(T * 0.04), joint="curve")
    im = Image.new("RGBA", (T, T), (0, 0, 0, 0))
    im.paste(degradado, mask=mascara)
    d = ImageDraw.Draw(im)
    if not chico:                            # contactos de la tarjeta
        for i in range(4):
            x = T * (0.22 + i * 0.1)
            d.rounded_rectangle((x, T * 0.10, x + T * 0.055, T * 0.24), radius=int(T * 0.012),
                                fill=(0x4a, 0x3f, 0x8a, 255))
    # la foto: marco con una montaña y un sol
    fx0, fy0, fx1, fy1 = T * 0.25, T * 0.40, T * 0.75, T * 0.82
    if not chico:
        d.rounded_rectangle((fx0, fy0, fx1, fy1), radius=int(T * 0.05), outline=FOTO, width=int(T * 0.04))
        m = T * 0.04
        d.polygon([(fx0 + m, fy1 - m), (T * 0.43, T * 0.58), (T * 0.53, T * 0.68), (T * 0.60, T * 0.62),
                   (fx1 - m, fy1 - m)], fill=FOTO)
        d.ellipse((T * 0.58, T * 0.47, T * 0.66, T * 0.55), fill=FOTO)
    else:
        d.polygon([(fx0, fy1), (T * 0.43, T * 0.52), (T * 0.56, T * 0.66), (T * 0.63, T * 0.58),
                   (fx1, fy1)], fill=FOTO)
    # la chispa, junto a la esquina cortada
    d.polygon(estrella(T * 0.68, T * 0.22, T * (0.17 if chico else 0.13)), fill=CHISPA)
    return im.resize((t, t), Image.LANCZOS)


if __name__ == "__main__":
    tam = [16, 20, 24, 32, 40, 48, 64, 128, 256]
    grande = dibujar(256)
    grande.save(AQUI / "sdrevive.ico", sizes=[(t, t) for t in tam],
                append_images=[dibujar(t) for t in tam[:-1]])
    grande.save(AQUI / "sdrevive.png")
    dibujar(64).save(AQUI.parent / "interfaz" / "public" / "sdrevive.png")
    print("listo")
