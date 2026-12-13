# 10. Sound: taking it out of videos and getting it ready to edit

[Español](../articulos/10_sonido.md) · **English**

## Problem

A real case: three videos from a compact Nikon camera sounded fine in VLC, but in DaVinci Resolve
the background noise sounded amplified and ugly. That camera records sound as **unsigned 8-bit
PCM** (`pcm_u8`) at 8 kHz. In that format silence is the value 128, not 0. VLC reads it fine; an
editor that does not understand it as is serves the sound with noise. With the same samples moved
to signed 16 bits, the editor reads it fine.

The same case brought a second problem. One of the videos came from a recovery that had not been
repaired: the picture lasted 22 min 19 s and the sound its index gave only 5 min 29 s, and from
second 153 on it jumped to another part of the video. The repaired version (which rebuilds the
index from the chunks in file order) had the full sound, aligned with the picture.

## What it does

The «Sonido» (Sound) section (`recuperador/core/sonido.py`, job `trabajos.trabajo_sonido`). It
takes videos and sound files.

**Sacar el sonido** (Take the sound out), in one of these formats:

| Format | What it is |
|---|---|
| 16-bit WAV | 16-bit PCM at the original sample rate; the one any editor opens |
| Tal cual (As is) | The track copied untouched (`-c:a copy`): `.wav` if PCM, `.m4a` if AAC, `.mp3`, `.flac`…; `.mka` otherwise |
| MP3, M4A (AAC), FLAC | Re-encoded (FLAC is lossless) |

**Arreglar el sonido del video** (Fix the video's sound): the same video with the picture copied
as is (`-c:v copy`) and the sound as 16-bit PCM. It stays in its container if that allows PCM
(AVI, MOV, MKV); an MP4 or 3GP comes out as MOV, which DaVinci opens.

Optional changes, which cannot be combined with «Tal cual»: remove noise (`adeclick`,
`highpass=70`, `afftdn`), even volume (`dynaudnorm`) and convert to 48 kHz. They are the same
filters «Mejorar» uses, without the invented treble.

## When it is OK

First the original's sound track is decoded in full to learn how long it really lasts (the index
can lie). The result is **OK** only if:

- its sound decodes in full with no complaints from ffmpeg,
- it lasts as long as the original's (tolerance `max(0.5 s, 3 %)`, the program-wide one),
- and, when fixing a video, the picture opens and lasts as long as the original's, with the
  sound in `pcm_s16le`.

It comes out **PARTIAL** with a warning if any of that fails, and also if in the original the
sound is much shorter than the picture (by more than `max(1.5 s, 2 %)`): that is the sign of a
broken index, and it advises repairing the video first in «Reparar archivos» and taking the sound
from the repaired one. So, in the real case above, the unrepaired version cannot come out OK.

The original is only read and never overwritten: the result is written to a temporary folder and
moved to a free name (`_sonido`, `_sonido_1`…).

## Verification

`tests/test_sonido.py`, 13 tests with synthetic old-camera videos (MJPEG and `pcm_u8` sound at
8 kHz with a tone and hiss):

| Test | What it checks |
|---|---|
| `test_wav_de_16_bits_con_las_mismas_muestras` | every sample maps exactly: `(u8 − 128) · 256`; the original is unchanged; no leftovers |
| `test_tal_cual_no_toca_una_muestra` | `pcm_u8` → `.wav` with the same samples |
| `test_tal_cual_de_un_mp4_queda_en_m4a` | AAC copied to `.m4a`, same decoded sound |
| `test_tal_cual_no_admite_cambios` | «Tal cual» with cleaning: refused |
| `test_mp3_m4a_flac_con_cambios` | the three formats, at 48 kHz, with the changes stated in the detail |
| `test_quitar_ruido_baja_el_siseo` | hiss in 1.5–3.8 kHz drops below half |
| `test_arreglar_el_video_copia_la_imagen` | AVI → AVI with `pcm_s16le` and the picture identical byte for byte |
| `test_arreglar_un_mp4_lo_deja_en_mov` | MP4 → MOV with `pcm_s16le` |
| `test_sonido_mas_corto_que_la_imagen_sale_parcial` | 2 s of sound in 6 s of picture: PARTIAL with the repair warning |
| `test_video_sin_sonido_y_archivo_que_no_es_video` | FAILED and no output files |
| `test_de_un_archivo_de_sonido` | WAV → MP3; «fix the video» of a sound file: FAILED |
| `test_nunca_sobrescribe` | with `camara_sonido.wav` already there, `camara_sonido_1.wav` comes out |
| `test_el_trabajo_y_el_puente` | the UI options reach the engine and a result comes out |

## What was not measured

- That DaVinci Resolve misreads `pcm_u8` is the most likely explanation of the real case, but it
  was not tested inside DaVinci: there is no DaVinci in the automated tests.
- The quality of «Quitar ruido» and «Volumen parejo» was not measured with listeners; the test only
  checks that the hiss goes down.
