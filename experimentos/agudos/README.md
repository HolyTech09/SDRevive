# E5: cuánto agudo inventa el sonido de 8 kHz

**Español** · [English](README.en.md)

Experimento E5 del [artículo 5](../../docs/articulos/05_extension_de_banda_de_audio.md): mide los
agudos que inventa `agudos.extender` en videos reales de cámara grabados a 8 kHz, con voz y en
las pausas, en la versión anterior y en la actual.

| Archivo | Qué hace |
|---|---|
| `e5_agudos.py` | Decodifica el sonido (primeros 300 s) con los filtros de «Limpiar el sonido», lo extiende con las dos versiones y mide 4-8 kHz y 8-14 kHz respecto de 1-3.8 kHz, en los cuadros con voz y en las pausas. |
| `resultados/e5_niveles.csv` | 3 videos de una Nikon (640×480, sonido de 8 kHz y 8 bits). |

```powershell
python e5_agudos.py VIDEO1.avi VIDEO2.avi VIDEO3.avi --salida resultados/e5_niveles.csv
```

**Privacidad.** Los videos se leen en local y no están en el repositorio. Al CSV solo van
números y nombres genéricos (`video_1`…).

## Resultados

dB respecto de 1-3.8 kHz (lo que sí se grabó); la última columna compara el siseo de las pausas
con la voz:

| Versión | 4-8 kHz con voz | 8-14 kHz con voz | 4-8 kHz en pausas | Siseo de pausas frente a la voz |
|---|---|---|---|---|
| Anterior (−12 dB/oct, hasta 14 kHz) | −11.3 a −12.0 | −20.1 a −21.0 | −11.3 a −12.9 | −22.0 a −32.0 |
| Actual (−24 dB/oct, hasta 10 kHz, compuerta) | −20.8 a −21.5 | −41.0 a −41.8 | −21.5 a −24.3 | −31.4 a −43.6 |

La versión anterior, escuchada en uno de estos videos, sonaba exagerada (un oyente: el dueño de
los videos). La actual baja unos 10 dB los agudos inventados con voz y el siseo de las pausas, y
no inventa nada sobre 10 kHz. La compuerta solo cierra en las pausas de verdad (30 dB o más por
debajo de la voz fuerte); en estos videos las pausas tienen ruido de ambiente y quedan casi
siempre por encima, así que lo que más baja el siseo es la caída de −24 dB. Que suene mejor no
está medido con oyentes; por eso en Mejorar va apagada salvo que se pida.
