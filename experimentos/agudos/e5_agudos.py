"""E5: cuánto agudo inventa `agudos.extender` en videos de cámara de 8 kHz, con voz y en las pausas.

Para cada video: decodifica el sonido con los filtros de «Limpiar el sonido» (los primeros 300 s),
lo pasa por la versión anterior (−12 dB/octava hasta 14 kHz, sin compuerta) y por la actual, y
mide la energía de 4-8 kHz y de 8-14 kHz respecto de 1-3.8 kHz (lo que sí se grabó), por separado
en los cuadros con voz (40 % más fuerte) y en las pausas (20 % más débil); y el siseo de las
pausas (4-8 kHz) respecto de la voz.

Los videos se leen en local; al CSV solo van números y un nombre genérico (video_1, video_2...).

    python e5_agudos.py VIDEO1.avi VIDEO2.avi --salida resultados/e5_niveles.csv
"""
from __future__ import annotations

import argparse
import csv
import subprocess
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from recuperador.core import agudos, mejorar as mj, reparar_video as rv  # noqa: E402

SR = 48000
FR = np.fft.rfftfreq(2048, 1 / SR)


def _espectro(s):
    return np.array([np.abs(np.fft.rfft(s[i:i + 2048] * np.hanning(2048))) ** 2 for i in range(0, len(s) - 2048, 1024)])


def _anterior(y, nyq):
    """La versión anterior: −12 dB/octava, hasta 14 kHz, sin compuerta."""
    guardado = agudos._CAIDA_OCT, agudos._CIERRA_DB
    agudos._CAIDA_OCT, agudos._CIERRA_DB = -12.0, 1e9
    try:
        return agudos.extender(y, SR, nyq, hasta=14000)
    finally:
        agudos._CAIDA_OCT, agudos._CIERRA_DB = guardado


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("videos", nargs="+")
    ap.add_argument("--salida", default="resultados/e5_niveles.csv")
    a = ap.parse_args()
    filas = []
    for i, f in enumerate(a.videos, 1):
        v = mj._examinar(Path(f), None)
        fa = mj.filtros_audio(v, mj.OpcionesMejora())
        y = np.frombuffer(subprocess.run([rv._ffmpeg(), "-v", "error", "-i", str(f), "-t", "300", "-map", "0:a:0",
                                          "-af", fa, "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"],
                                         capture_output=True).stdout, np.float32)
        ref = _espectro(y)[:, (FR > 1000) & (FR < 3800)].sum(1) + 1e-12
        voz, pausa = ref > np.percentile(ref, 60), ref < np.percentile(ref, 20)
        for nombre, out in (("anterior", _anterior(y, v.frecuencia / 2)),
                            ("actual", agudos.extender(y, SR, v.frecuencia / 2))):
            S = _espectro(out)
            b = lambda lo, hi: S[:, (FR > lo) & (FR < hi)].sum(1)        # noqa: E731
            db = lambda x, m: round(10 * np.log10(x[m].sum() / ref[m].sum() + 1e-15), 1)  # noqa: E731
            filas.append({"video": f"video_{i}", "frecuencia_hz": v.frecuencia, "version": nombre,
                          "voz_4_8k_db": db(b(4200, 8000), voz), "voz_8_14k_db": db(b(8000, 14000), voz),
                          "pausa_4_8k_db": db(b(4200, 8000), pausa), "pausa_8_14k_db": db(b(8000, 14000), pausa),
                          # el siseo de las pausas comparado con la voz (energía media por cuadro)
                          "pausa_4_8k_vs_voz_db": round(10 * np.log10(b(4200, 8000)[pausa].mean() / ref[voz].mean()), 1)})
            print(filas[-1], flush=True)
    Path(a.salida).parent.mkdir(parents=True, exist_ok=True)
    with open(a.salida, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(filas[0]))
        w.writeheader()
        w.writerows(filas)


if __name__ == "__main__":
    main()
