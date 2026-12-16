# SDRevive

[Español](README.md) · **English**

(It used to be called «QuickRevive» and, before that, «Recuperador».)

A Windows desktop program that rescues photos and videos from a damaged card, repairs files that
won't open, converts them to other formats, takes their sound out, enhances old videos (up to 4K) and checks and repairs
the card or USB stick itself. Everything happens
on your computer: nothing is uploaded or downloaded.

![SDRevive rescuing a card: it is copied, the photos appear one by one and one opens large](docs/gif_rescate.gif)

## Documentation

How each part works and how it was tested: **[docs/en](docs/en/README.md)**.

| # | Article |
|---|---|
| 0 | [State of the art: 27 similar projects](docs/en/00_state_of_the_art.md) |
| 1 | [Card recovery](docs/en/01_card_recovery.md) |
| 2 | [JPEG repair](docs/en/02_jpeg_repair.md) |
| 3 | [MP4/MOV without "moov" and without a reference](docs/en/03_mp4_without_moov.md) |
| 4 | [Video and photo enhancement](docs/en/04_video_and_photo_enhancement.md) |
| 5 | [Treble for 8 kHz sound](docs/en/05_audio_bandwidth_extension.md) |
| 6 | [Application engineering](docs/en/06_application_engineering.md) |
| 7 | [Reassembling photos in pieces](docs/en/07_optimization_agenda.md) |
| 8 | [Photos in pieces without markers](docs/en/08_reassembly_without_markers.md) |
| 9 | [Card care](docs/en/09_card_care.md) |
| 10 | [Sound](docs/en/10_sound.md) |

The overall design is in [docs/en/DESIGN.md](docs/en/DESIGN.md).

## How to open it

**With the installer:** `build\SDRevive-1.1.0-instalador.exe` installs it with its shortcut;
Python is not needed. It uses Microsoft Edge WebView2, which already comes with Windows 10 and 11.

**From this folder:**
1. Install the requirements once: `python -m pip install -r requirements.txt`
   (the artificial intelligence models already come in `modelos/`).
2. Double-click `Recuperador.bat` (or `python app.py`).

The installed program **always opens as administrator** (Windows asks when you open it), because
reading a connected card requires it. That is why Windows does not allow dragging files from
Explorer onto its window: use the «Agregar archivos…» (Add files…) button.
From this folder (`Recuperador.bat`), to read a card you have to open it as administrator
manually (right-click → «Ejecutar como administrador» (Run as administrator)); for an `.img` copy,
repairing or converting, it is not needed.

## What each section does

The six sections are chosen in the bar on the left. In each one: what you are working on is in
the center, the settings on the right (with the main button at the bottom), and the progress in
the bottom strip. Files and folders can be dragged in from Explorer.

**Rescatar fotos (Rescue photos).** You choose the card (or an `.img` copy) and a folder on your
computer. It first copies the whole card to an `imagen_disco.img` file and then searches for the
photos and videos inside that copy, guided by their content, even if the card's index is wrecked.
You need at least the card's size free (twice that is better). The disk where Windows lives is
never offered. If no card is connected, nothing is chosen for you: internal fixed disks appear at
the end of the list, labelled as such, and before copying one the program asks you and tells you
how much space the copy will take.
If the card has parts that cannot be read, repeat the job with the same folder (better with
another reader): only what was missing is read again, not the whole card.
What turns up is shown in a gallery with thumbnails (videos too), which can be filtered by
photos, videos or incomplete. Double-clicking opens the large view (arrows to move through), with
«Abrir» (Open), «Mostrar en la carpeta» (Show in folder) and «Mejorar…» (Enhance…), which sends
it to the Mejorar section.
When it finishes, identical copies are set aside in the `repetidos` folder (nothing is deleted),
what was rescued is sorted into year and month folders by the camera's date, and an
`informe_rescate.html` report lists what came out complete, partial or lost («Ver informe», View
report). The first two can be switched off under «Al terminar» (At the end).

**Reparar archivos (Repair files).** You drag in damaged photos or videos (or folders). Each one is
checked and you are told what is wrong with it; when you press Reparar (Repair), a fixed copy is
saved in another folder. Those that are already healthy are not touched. The «archivo sano de la
misma cámara» (healthy file from the same camera) is optional and helps when the damaged file is
missing the part that says how to read it. An MP4/MOV video that the camera or phone did not
finish saving can be given a healthy one from the same camera (the result is exact and has
sound); without it, the program works out how it was recorded from the frames themselves. In
videos from photo cameras (AVI), damaged frames are counted one by one; when repairing, each
damaged frame is replaced with the previous one and the result is measured again.

**Convertir (Convert).** Converts photos to JPG, PNG, TIFF, WEBP or BMP, and videos to MP4, MKV,
AVI or MOV. It decides whether something is a photo or a video by looking at the content, not
the name.

![Mejorar (Enhance): the before/after curtain and the 100 % magnifier](docs/gif_mejorar.gif)

**Mejorar (Enhance).** For old videos and photos (photo cameras, camcorders, old phones, scanned
photos). You choose the final size (same, 1080p or 4K, without distorting the image and never
shrinking), how to upscale, and what to clean. The viewer in the center shows a frame before and
after, already at the final size and with the chosen method: drag the curtain to compare,
double-click to see it at 100 %, and pick the moment of the video on the timeline. With «Inicio»
(Start) and «Fin» (End) (or the I and O keys) you mark a segment: only that piece is enhanced, and
the file is named, for example, `video_mejorado_0m04-0m12.mp4`. With the video AI this saves
hours.
- *Clásico (rápido)* (Classic, fast): removes interlacing (the stripes from camcorders), noise
  and grain, upscales with a quality filter and restores sharpness. It does not invent detail.
- *Con IA* (With AI): a neural network (Real-ESRGAN) reconstructs the edges; since on its own it
  smooths out fine texture (fabric, skin, hair), the fine detail from the classic upscale is added
  back. Everything (network, texture and conversions) runs on the graphics card: a 640×480 video
  to 4K takes about 9 times its duration with a GTX 1650 (one minute of video ≈ 9 min); on the
  processor alone, several times longer.
- *IA de video (lenta)* (Video AI, slow): another network (RealBasicVSR) that, instead of looking
  at each frame alone, combines what is seen in neighbouring frames: it recovers features that are
  blurry in a single frame (signs, faces that move little). It takes about 100 times the video's
  duration with a GTX 1650 (one minute ≈ a good hour and a half); it is worth it for short,
  important clips.
- *Limpiar sonido* (Clean sound): removes hiss, clicks and hum, and evens out the volume.
- *Inventar agudos* (Invent treble; off unless asked for): if the camera recorded the sound at
  low quality (8 to 16 kHz, muffled like a telephone), it adds soft approximate treble by copying
  upwards the highest part that was actually recorded; it adds nothing in pauses. It is not the
  original treble, which was never recorded, and it says so. A first, stronger version sounded
  overdone on a real video; try it on a short stretch first.

The result comes out as MP4 (H.264, high-definition colours) with AAC sound at 48 kHz. If there
is an NVIDIA, AMD or Intel graphics card it is used for compression, which is much faster in 4K.
Photos come out as high-quality JPG with the camera data (or PNG if the original was PNG, TIFF or
BMP), rotated as they are viewed; with «IA de video» a photo uses the image AI.

While a job is running, Windows does not put the computer to sleep (the screen can still turn
off). If a job of more than 30 seconds finishes with the window in the background, Windows shows
a notification and the taskbar button flashes.

In all three, each result says **Completo** (Complete: whole and checked by opening it),
**Parcial** (Partial: part of it was saved) or **No se pudo** (Failed: nothing was saved, with the
reason). The «Tipo» (Type) column says whether it is a photo or a video (the format appears when
you hover the mouse over it). While it works you see the progress and, once it can be calculated,
roughly how much time is left.


**Sonido (Sound).** Takes the sound out of your videos into a separate file: 16-bit WAV (the one
any editor opens), as is (not a single sample touched), MP3, M4A or FLAC. Or it leaves the same
video with the sound in 16 bits and the picture untouched: useful when it sounds fine in VLC but
noisy in an editor such as DaVinci, typical of old cameras' 8-bit sound. If you want, it removes
noise, evens out the volume or converts to 48 kHz. If the video's sound is much shorter than the
picture, it warns you: the video is damaged and should be repaired first.

**Revisar tarjeta (Check card).** For when the camera says it cannot write to the card or stops
while recording. *Revisar* (Check) only reads: it tells whether Windows sees the card as
read-only, whether the file system was left half-written, whether its two file tables disagree,
how many sectors could not be read when copying it and how fast it reads. Everything else writes
to the card, so it is only allowed with the finished `.img` copy from «Rescatar fotos» (it checks that
the copy is of that card) and after confirming:
- *Write test*: writes the whole card (or a sample) with data that carries its own position and
  reads it back, like H2testw or F3. This exposes fake cards (they claim more than they store),
  areas that no longer accept data, and whether it writes fast enough to record video. At the end
  it leaves the card formatted; if it is fake, only with the part that really stores data.
- *Fix errors*: chkdsk on its drives, without formatting.
- *Remove read-only*: Windows' lock. If it stays locked, the card protected itself at the end of
  its life and cannot be fixed.
- *Format properly*: new table, partition aligned to 4 MiB and FAT32 up to 32 GB or exFAT if
  larger, as the SD standard asks.

Only cards, USB sticks and external drives are listed; never the Windows disk or an internal one.

## Rules it always follows

- The card and the original files are only read; they are never modified. The one exception is
  «Revisar tarjeta», which writes to the card only with its finished `.img` copy and after you confirm.
- It never overwrites: if the name already exists, it saves with `_1`, `_2`…
- It does not say «Completo» without having opened and checked the result. A repaired video that
  only needed a few frames replaced comes out complete, and it says how many.

## What it can recover

- JPG, PNG, GIF, BMP, TIFF, WEBP, HEIC photos and camera RAW (NEF, CR2, CR3, ARW, DNG).
- AVI, MP4, MOV, 3GP, MKV, WEBM, MTS/TS videos and WAV and M4A sound.
- Cards formatted as FAT12/16/32 or exFAT, or with no recognizable format.
- Cards with a corrupt index when the data is still there (real case it was tested with: a 3.9 GB
  Nikon card, 116 photos and 7 videos recovered).
- Truncated photos (it saves the part that remains), with garbage in front, or with a broken
  start.
- Truncated AVI videos or AVIs without an index, and those left without a start because the
  camera cut out while recording: they are put together with the header of another healthy video
  from the same card and come out as «Parcial», with no date of their own.
- MP4/MOV that the camera or phone did not finish saving (missing the end, even if it was also cut
  off halfway). With another healthy video from the same camera, the result is exact and has
  sound. Without it, if the video is H.264 (the norm in phones and cameras), the program works out
  how it was recorded (image size and compression settings) by testing against the frames
  themselves: the brightness of the image comes out identical to the original, at an assumed rate
  of 30 frames per second and, with some encoders, with a slight colour tint (you are warned). The
  sound is also rescued if it is AAC (the norm): it works out whether it is mono or stereo and its
  sample rate; if it sounded higher or lower pitched, with a healthy reference video it comes out
  exact. That is why it always comes out as «Parcial».

## What it CANNOT recover

- Data that has already been overwritten (for example, if recording continued on the card after
  deleting), nor cards that Windows no longer detects or that have physical damage.
- Files split into separate pieces when the index is also broken: they come out partial or not
  at all. The exception is JPG photos, which it tries to reassemble by their content. If the
  camera writes restart markers, the reassembled and checked photo comes out as complete. Without
  them it is reassembled piece by piece, but it comes out as «Parcial» with a warning: two
  consecutive photos of the same scene can be confused and there is no way to confirm it. With
  many pieces, or with pieces very far apart on the card, it may be left half-done.
- Damage inside a JPG photo that still has the form of a valid JPG: it may come out complete with
  a bad band. The same can happen, rarely, on a formatted card when the start of a photo was
  followed by a piece of another photo from the same camera: it may come out complete and mixed
  (5 of 720 in the tests). In long videos, only the start and the end are checked when recovering from a card.
- RAW files are not developed: they are copied as they are, or their preview is rescued. HEIC,
  AVIF and CR3 are recovered from the card, but cannot be repaired or converted.
- MP4/MOV without their final part and without a reference video when they are recorded in H.265
  (HEVC, the one used by iPhones and many recent phones in "high efficiency" mode) or when the
  camera uses its own quantization matrices. Without a reference the exact frame rate is not known
  either, and sound is only rescued if it is AAC (the one used by almost all cameras and phones).
- NTFS or Linux partitions: files are searched by content, without names.
- Documents, MP3 music or other types that are not photo or video.

## Building the installer

All at once: `powershell -ExecutionPolicy Bypass -File empaquetado\construir.ps1` (with
`-Dependencias` it first installs the exact versions in `requirements-bloqueado.txt`, checking each
package's hash; with `-Auditar` it checks them with `pip-audit`; if you set `SDREVIVE_FIRMA` to your
code-signing certificate's thumbprint, it signs the program and the installer). Step by step:

1. `npm --prefix interfaz install` (once) and `npm --prefix interfaz run build`: builds the
   interface into `recuperador/web/estatico`.
2. `python -m PyInstaller --noconfirm --distpath build/dist --workpath build/obra empaquetado/Recuperador.spec`:
   leaves the program in `build/dist/SDRevive/` (`SDRevive.exe` and what it needs).
3. With Inno Setup 6 (installed in `%LOCALAPPDATA%\Programs\Inno Setup 6`):
   `& "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe" empaquetado\instalador.iss`
   produces `build\SDRevive-1.1.0-instalador.exe` (~97 MB; asks for permissions and installs in
   «Program Files», with a shortcut in the Start menu and, if you want, on the desktop; it is
   uninstalled from Windows).

To check an executable without opening the window: `SDRevive.exe --autoprueba informe.json [video]`
writes whether it found ffmpeg, the models, the graphics card and the interface (and, with a video,
makes an AI preview).

To work on the interface: `npm --prefix interfaz run dev` opens it in the browser with sample data
(no Python), and `RECUPERADOR_DEV=1` + `python app.py` opens it in the real window.

## Tests

`python -m pytest tests -q` (the test against `imagen\sd_nikon.img` is skipped if that file does
not exist). The design is in `docs/DISENO.md`.

Window screenshots and GIFs (`docs/captura_*.png`, `docs/gif_*.gif`): taken from the interface with sample data, with `python empaquetado/hacer_muestras.py` and `python empaquetado/hacer_capturas.py` (needs `npm --prefix interfaz run dev` and Microsoft Edge). All the images in the repository come from synthetic videos (a fractal with noise), never from photos of people.

## Third-party credits

- **Real-ESRGAN** (`modelos/realesr-general-x4v3*.onnx`): Xintao Wang et al., BSD-3-Clause license,
  <https://github.com/xinntao/Real-ESRGAN>. Converted to ONNX with `herramientas/`.
- **RealBasicVSR** (`modelos/realbasicvsr/*.onnx`): Kelvin C.K. Chan et al., Apache-2.0 license,
  <https://github.com/ckkelvinchan/RealBasicVSR>. Split into 5 ONNX graphs with `herramientas/convertir_realbasicvsr.py`.
- **FFmpeg** (via `imageio-ffmpeg`): not included in this repository; the installer carries that
  package's binary, with its license (LGPL/GPL depending on the build).
- **pywebview**, **ONNX Runtime (DirectML)**, **React** and **Vite**: see their licenses in
  `requirements.txt` and `interfaz/package.json`.

## License

SDRevive's code is released under the [MIT](LICENSE) license. The included models keep their original licenses (see "Third-party credits").
