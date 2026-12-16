# E6: video AVCHD (.MTS) y MPEG-TS (.TS) en tarjetas

**Español** · [English](README.en.md)

Mide cómo recupera la aplicación (`recuperador/core/recuperacion.py`, con la medida de
`firmas._tam_ts`) los videos de cámaras AVCHD (paquetes de 192 bytes) y los MPEG-TS de
188 bytes.

| Archivo | Qué hace |
|---|---|
| `e6_mts.py` | Genera clips de 4 s con el ffmpeg de la aplicación (H.264 + AC-3 en M2TS; H.264 + AAC en TS), los pone en tarjetas FAT32 sintéticas (espacio libre con restos aleatorios) y llama a `recuperar`. |
| `resultados/e6.csv` | Una fila por clip y escenario: estado, bytes y cuadros recuperados (huella MD5 de cada cuadro) y si un OK era falso. |
| `resultados/e6_antes.csv` | Lo mismo con los dos arreglos desactivados (`--sin-arreglos`), para comparar. |
| `resultados/e6_cortes.csv` | De los puntos donde un clip puede quedar cortado (borde de sector o de cluster entre dos paquetes), cuántos se decodifican enteros sin una queja. |

```powershell
python e6_mts.py            # ~2 min
python e6_mts.py --sin-arreglos --muestra 0 --salida resultados/e6_antes.csv
```

Escenarios: intacto; borrado; en tres trozos (vivo y borrado); con el final en una zona
ilegible; con la FAT y el directorio borrados; tres clips seguidos; tres clips seguidos que
acaban justo en un borde de cluster (`seguidos_justos`). Los `_limpio(a)` cortan el clip en
un punto en el que el principio se decodifica sin una queja: el peor caso.

## Resultados (con los dos arreglos)

| Escenario | MTS: OK / PARCIAL | TS: OK / PARCIAL | OK falsos |
|---|---|---|---|
| intacto, borrado, sin índice | 3 / 0 | 3 / 0 | 0 |
| en trozos, vivo (8 cortes) | 8 / 0 | 8 / 0 | 0 |
| en trozos, borrado (8 cortes) | 0 / 8 | 0 / 8 | 0 |
| final ilegible (8 cortes) | 0 / 8 | 0 / 8 | 0 |
| tres seguidos (con y sin índice) | 6 / 0 | 6 / 0 | 0 |
| tres seguidos y justos (con y sin índice) | 6 / 0 | 6 / 0 | 0 |
| final ilegible, corte limpio | 0 / 8 | 0 / 2 | 0 |
| en trozos vivo, corte limpio (4 KB) | 3 / 0 | — | 0 |
| en trozos borrado, corte limpio (4 KB) | 0 / 3 | — | 0 |
| en trozos sin índice, corte limpio (4 KB) | 3 / 0 | — | **3** |

Antes de los arreglos (`e6_antes.csv`): 23 OK falsos de 97 clips y 8 sin encontrar. Los tres clips «seguidos y justos» salían como **un** archivo OK con
los 300 cuadros y los otros dos no se encontraban; y los 16 casos de corte limpio con
índice o con zona ilegible salían OK (falsos).

Cortes limpios (`e6_cortes.csv`): 2 de 60 bordes de sector en MTS (3,3 %), 2 de 58 en TS
(3,4 %), 2 de 60 bordes de cluster de 4 KB en MTS; 0 de 15 bordes de 32 KB en MTS.

**Lectura.**

- Un flujo TS no dice cuánto mide. Si dos clips quedan pegados sin un byte de separación,
  ahora se separan donde saltan los contadores de continuidad (PAT y al menos otro flujo, en
  borde de sector).
- Cortado justo entre dos paquetes, el principio de un clip se reproduce sin un fallo. Ahora
  no sale OK si justo después empieza una zona ilegible o si el índice de la tarjeta (aunque
  la entrada esté borrada) dice que el archivo era más largo; con la cadena viva, se sigue la
  cadena y sale entero.
- Límite: sin índice y sin zona ilegible no hay de dónde saber que falta el final; pasa en
  unos 3 de cada 100 cortes.
