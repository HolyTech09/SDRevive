# 10. Sonido: sacarlo de los videos y dejarlo listo para editar

**Español** · [English](../en/10_sound.md)

## Problema

Un caso real: tres videos de una cámara Nikon compacta se oían bien en VLC, pero en DaVinci
Resolve el ruido de fondo sonaba amplificado y feo. Esa cámara graba el sonido en **PCM de 8 bits
sin signo** (`pcm_u8`) a 8 kHz. En ese formato el silencio es el valor 128, no el 0. VLC lo lee
bien; un editor que no lo entiende tal cual sirve el sonido con ruido. Al pasar las mismas
muestras a 16 bits con signo, el editor lo lee bien.

El mismo caso trajo un segundo problema. Uno de los videos venía de una recuperación sin reparar:
la imagen duraba 22 min 19 s y el sonido que daba su índice solo 5 min 29 s, y a partir del
segundo 153 saltaba a otra parte del video. La versión reparada (que rehace el índice con los
trozos en el orden del archivo) tenía el sonido completo, alineado con la imagen.

## Qué hace

Sección «Sonido» (`recuperador/core/sonido.py`, trabajo `trabajos.trabajo_sonido`). Acepta videos
y archivos de sonido.

**Sacar el sonido**, en uno de estos formatos:

| Formato | Qué es |
|---|---|
| WAV de 16 bits | PCM de 16 bits con la frecuencia del original; el que abre cualquier editor |
| Tal cual | La pista copiada sin tocar (`-c:a copy`): `.wav` si es PCM, `.m4a` si es AAC, `.mp3`, `.flac`…; `.mka` si no hay otro |
| MP3, M4A (AAC), FLAC | Recomprimido (FLAC, sin pérdida) |

**Arreglar el sonido del video**: el mismo video con la imagen copiada tal cual (`-c:v copy`) y
el sonido en PCM de 16 bits. Se queda en su contenedor si admite PCM (AVI, MOV, MKV); un MP4 o
3GP sale como MOV, que DaVinci abre.

Cambios opcionales, que no se pueden mezclar con «Tal cual»: quitar ruido (`adeclick`,
`highpass=70`, `afftdn`), volumen parejo (`dynaudnorm`) y pasar a 48 kHz. Son los mismos filtros
que usa «Mejorar», sin los agudos inventados.

## Cuándo es OK

Primero se decodifica entera la pista de sonido del original para saber cuánto dura de verdad
(el índice puede mentir). El resultado es **OK** solo si:

- su sonido se decodifica entero y sin quejas de ffmpeg,
- dura lo mismo que el del original (tolerancia `max(0.5 s, 3 %)`, la de todo el programa),
- y, al arreglar un video, la imagen se abre y dura lo que la del original, con el sonido en
  `pcm_s16le`.

Sale **PARCIAL** con aviso si falta algo de eso, y también si en el original el sonido dura bastante
menos que la imagen (más de `max(1.5 s, 2 %)`): es la señal de un índice roto, y se aconseja
reparar primero el video en «Reparar archivos» y sacar el sonido del reparado. Así, en el caso
real de arriba, la versión sin reparar no puede salir como OK.

El original solo se lee y nunca se sobrescribe: el resultado se escribe en una carpeta temporal y
se mueve a un nombre libre (`_sonido`, `_sonido_1`…).

## Verificación

`tests/test_sonido.py`, 13 pruebas con videos sintéticos de cámara vieja (MJPEG y sonido `pcm_u8`
a 8 kHz con tono y siseo):

| Prueba | Qué comprueba |
|---|---|
| `test_wav_de_16_bits_con_las_mismas_muestras` | cada muestra pasa exacta: `(u8 − 128) · 256`; el original no cambia; no quedan restos |
| `test_tal_cual_no_toca_una_muestra` | `pcm_u8` → `.wav` con las mismas muestras |
| `test_tal_cual_de_un_mp4_queda_en_m4a` | AAC copiado a `.m4a`, mismo sonido decodificado |
| `test_tal_cual_no_admite_cambios` | «Tal cual» con limpieza: no se hace |
| `test_mp3_m4a_flac_con_cambios` | los tres formatos, a 48 kHz, con los cambios dichos en el detalle |
| `test_quitar_ruido_baja_el_siseo` | el siseo de 1.5–3.8 kHz baja a menos de la mitad |
| `test_arreglar_el_video_copia_la_imagen` | AVI → AVI con `pcm_s16le` y la imagen idéntica byte a byte |
| `test_arreglar_un_mp4_lo_deja_en_mov` | MP4 → MOV con `pcm_s16le` |
| `test_sonido_mas_corto_que_la_imagen_sale_parcial` | 2 s de sonido en 6 s de imagen: PARCIAL con el aviso de reparar |
| `test_video_sin_sonido_y_archivo_que_no_es_video` | FALLO y sin archivos de salida |
| `test_de_un_archivo_de_sonido` | WAV → MP3; «arreglar el video» de un sonido: FALLO |
| `test_nunca_sobrescribe` | con `camara_sonido.wav` ya presente sale `camara_sonido_1.wav` |
| `test_el_trabajo_y_el_puente` | las opciones de la interfaz llegan al motor y sale un resultado |

## Lo que no se midió

- Que DaVinci Resolve lea mal `pcm_u8` es la explicación más probable del caso real, pero no se
  probó dentro de DaVinci: no hay DaVinci en las pruebas automáticas.
- La calidad de «Quitar ruido» y «Volumen parejo» no se midió con oyentes; la prueba solo
  comprueba que el siseo baja.
