"""Sacar y arreglar el sonido (core/sonido.py), con videos sintéticos como los de una cámara vieja."""
from __future__ import annotations

import hashlib
import subprocess
from pathlib import Path

import imageio_ffmpeg
import numpy as np

from recuperador.core import reparar_video as rv
from recuperador.core import sonido as so
from recuperador.core.tipos import FALLO, OK, PARCIAL

FF = imageio_ffmpeg.get_ffmpeg_exe()


def _correr(args: list[str]) -> None:
    r = subprocess.run([FF, "-v", "error", "-y", *args], capture_output=True)
    assert r.returncode == 0, r.stderr.decode(errors="replace")


def _camara(ruta: Path, seg: int = 3, sonido_seg: float | None = None) -> Path:
    """AVI de cámara vieja: MJPEG 160x120 y sonido PCM de 8 bits sin signo a 8 kHz (tono + siseo)."""
    _correr(["-f", "lavfi", "-i", f"testsrc2=size=160x120:rate=15:d={seg}",
             "-f", "lavfi", "-i", f"sine=f=440:r=8000:d={sonido_seg or seg}",
             "-f", "lavfi", "-i", f"anoisesrc=c=white:r=8000:a=0.02:d={sonido_seg or seg}",
             "-filter_complex", "[1:a][2:a]amix=inputs=2:normalize=0[a]", "-map", "0:v", "-map", "[a]",
             "-c:v", "mjpeg", "-q:v", "5", "-c:a", "pcm_u8", "-ar", "8000", "-ac", "1", str(ruta)])
    return ruta


def _muestras(ruta: Path, fmt: str = "s16le") -> bytes:
    return subprocess.run([FF, "-v", "error", "-i", str(ruta), "-map", "0:a:0", "-f", fmt, "-"],
                          capture_output=True).stdout


def _md5(p: Path) -> str:
    return hashlib.md5(p.read_bytes()).hexdigest()


def test_wav_de_16_bits_con_las_mismas_muestras(tmp_path):
    src = _camara(tmp_path / "camara.avi")
    antes = _md5(src)
    r = so.procesar(src, tmp_path / "out", so.OpcionesSonido())
    assert r.estado == OK, r.detalle
    assert r.salida.name == "camara_sonido.wav" and r.tipo == "WAV"
    i = rv._info(r.salida)
    assert (i.acodec, i.frecuencia, i.canales) == ("pcm_s16le", 8000, 1)
    # cada muestra de 8 bits pasa a 16 bits exacta: (u8 - 128) * 256
    u8 = np.frombuffer(_muestras(src, "u8"), np.uint8).astype(np.int32)
    s16 = np.frombuffer(_muestras(r.salida), "<i2").astype(np.int32)
    assert len(u8) == len(s16) and np.array_equal((u8 - 128) * 256, s16)
    assert "8 bits" in r.detalle and "Comprobado" in r.detalle
    assert _md5(src) == antes                                       # el original no se toca
    assert [p.name for p in (tmp_path / "out").iterdir()] == ["camara_sonido.wav"]     # sin restos


def test_tal_cual_no_toca_una_muestra(tmp_path):
    src = _camara(tmp_path / "camara.avi")
    r = so.procesar(src, tmp_path / "out", so.OpcionesSonido(formato="ORIGINAL"))
    assert r.estado == OK, r.detalle
    assert r.salida.suffix == ".wav" and rv._info(r.salida).acodec == "pcm_u8"
    assert _muestras(r.salida, "u8") == _muestras(src, "u8")


def test_tal_cual_de_un_mp4_queda_en_m4a(tmp_path):
    src = tmp_path / "cel.mp4"
    _correr(["-f", "lavfi", "-i", "testsrc2=size=160x120:rate=15:d=2", "-f", "lavfi", "-i", "sine=f=330:r=44100:d=2",
             "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(src)])
    r = so.procesar(src, tmp_path / "out", so.OpcionesSonido(formato="ORIGINAL"))
    assert r.estado == OK, r.detalle
    assert r.salida.suffix == ".m4a" and rv._info(r.salida).acodec == "aac"
    assert _muestras(r.salida) == _muestras(src)


def test_tal_cual_no_admite_cambios(tmp_path):
    src = _camara(tmp_path / "camara.avi")
    r = so.procesar(src, tmp_path / "out", so.OpcionesSonido(formato="ORIGINAL", limpiar=True))
    assert r.estado == FALLO and "Tal cual" in r.detalle


def test_mp3_m4a_flac_con_cambios(tmp_path):
    src = _camara(tmp_path / "camara.avi")
    for fmt, codec in (("MP3", "mp3"), ("M4A", "aac"), ("FLAC", "flac")):
        r = so.procesar(src, tmp_path / "out", so.OpcionesSonido(formato=fmt, limpiar=True, volumen=True, a_48k=True))
        assert r.estado == OK, (fmt, r.detalle)
        i = rv._info(r.salida)
        assert i.acodec == codec and i.frecuencia == 48000
        assert "se quitó el ruido" in r.detalle.lower() and "48 kHz" in r.detalle


def test_quitar_ruido_baja_el_siseo(tmp_path):
    src = _camara(tmp_path / "camara.avi", seg=4)
    sin = so.procesar(src, tmp_path / "sin", so.OpcionesSonido())
    con = so.procesar(src, tmp_path / "con", so.OpcionesSonido(limpiar=True))
    assert sin.estado == OK and con.estado == OK

    def siseo(p: Path) -> float:
        x = np.frombuffer(_muestras(p), "<i2").astype(np.float64)[8000:]       # sin el arranque del filtro
        X = np.abs(np.fft.rfft(x)) ** 2
        f = np.fft.rfftfreq(len(x), 1 / 8000)
        return X[(f > 1500) & (f < 3800)].sum()         # lejos del tono de 440 Hz: solo siseo

    assert siseo(con.salida) < 0.5 * siseo(sin.salida)


def test_arreglar_el_video_copia_la_imagen(tmp_path):
    src = _camara(tmp_path / "camara.avi")
    r = so.procesar(src, tmp_path / "out", so.OpcionesSonido(modo="video"))
    assert r.estado == OK, r.detalle
    assert r.salida.name == "camara_sonido_arreglado.avi"
    i = rv._info(r.salida)
    assert (i.vcodec, i.acodec, i.frecuencia) == ("mjpeg", "pcm_s16le", 8000)
    # la imagen es la misma, bit a bit
    imagen = lambda p: subprocess.run([FF, "-v", "error", "-i", str(p), "-map", "0:v:0", "-c", "copy", "-f", "rawvideo", "-"],  # noqa: E731
                                      capture_output=True).stdout
    assert imagen(r.salida) == imagen(src)


def test_arreglar_un_mp4_lo_deja_en_mov(tmp_path):
    src = tmp_path / "cel.mp4"
    _correr(["-f", "lavfi", "-i", "testsrc2=size=160x120:rate=15:d=2", "-f", "lavfi", "-i", "sine=f=330:r=44100:d=2",
             "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(src)])
    r = so.procesar(src, tmp_path / "out", so.OpcionesSonido(modo="video"))
    assert r.estado == OK, r.detalle
    assert r.salida.suffix == ".mov" and rv._info(r.salida).acodec == "pcm_s16le" and "MOV" in r.detalle


def test_sonido_mas_corto_que_la_imagen_sale_parcial(tmp_path):
    """Como un AVI recuperado con el índice roto: se oye solo un trozo. No puede salir OK."""
    src = _camara(tmp_path / "roto.avi", seg=6, sonido_seg=2)
    r = so.procesar(src, tmp_path / "out", so.OpcionesSonido())
    assert r.estado == PARCIAL, r.detalle
    assert "Reparar archivos" in r.detalle and r.salida.exists()


def test_video_sin_sonido_y_archivo_que_no_es_video(tmp_path):
    mudo = tmp_path / "mudo.avi"
    _correr(["-f", "lavfi", "-i", "testsrc2=size=160x120:rate=15:d=1", "-c:v", "mjpeg", str(mudo)])
    r = so.procesar(mudo, tmp_path / "out", so.OpcionesSonido())
    assert r.estado == FALLO and "no tiene sonido" in r.detalle
    basura = tmp_path / "nota.txt"
    basura.write_text("hola")
    assert so.procesar(basura, tmp_path / "out", so.OpcionesSonido()).estado == FALLO
    assert not (tmp_path / "out").exists() or not any((tmp_path / "out").iterdir())


def test_de_un_archivo_de_sonido(tmp_path):
    wav = tmp_path / "voz.wav"
    _correr(["-f", "lavfi", "-i", "sine=f=500:r=22050:d=2", "-c:a", "pcm_s16le", str(wav)])
    r = so.procesar(wav, tmp_path / "out", so.OpcionesSonido(formato="MP3"))
    assert r.estado == OK and r.salida.suffix == ".mp3", r.detalle
    # pero no se puede «arreglar el video» de algo que no es video
    assert so.procesar(wav, tmp_path / "out", so.OpcionesSonido(modo="video")).estado == FALLO


def test_nunca_sobrescribe(tmp_path):
    src = _camara(tmp_path / "camara.avi")
    out = tmp_path / "out"
    out.mkdir()
    (out / "camara_sonido.wav").write_bytes(b"de antes")
    r = so.procesar(src, out, so.OpcionesSonido())
    assert r.estado == OK and r.salida.name == "camara_sonido_1.wav"
    assert (out / "camara_sonido.wav").read_bytes() == b"de antes"


def test_el_trabajo_y_el_puente(tmp_path):
    """La interfaz manda {modo, formato, ...}: el puente arma las opciones y el trabajo da un resultado por archivo."""
    from recuperador.web.puente import Api
    src = _camara(tmp_path / "camara.avi")
    fn, raiz = Api._preparar(Api.__new__(Api), "sonido", {
        "rutas": [str(src)], "salida": str(tmp_path / "out"),
        "opciones": {"modo": "extraer", "formato": "FLAC", "volumen": True}})
    assert raiz == "procesad"

    class Ctx:
        resultados = []

        class cancel:
            cancelado = False

            @staticmethod
            def comprobar():
                pass

        def tramo(self, a, b, prefijo):
            return lambda f, m: None

        def resultado(self, r):
            self.resultados.append(r)

    c = Ctx()
    fn(c)
    assert len(c.resultados) == 1 and c.resultados[0].estado == OK and c.resultados[0].salida.suffix == ".flac"
