"""ffmpeg atorado: con un video muy dañado ffmpeg puede quedarse vivo sin avanzar nunca.

Se simula con un «ffmpeg» falso (un Python pequeño) que da una cifra de progreso y luego
se queda quieto. El limite (vigia.SIN_AVANCE_S) se baja a un segundo para no esperar
minutos. Sin la vigilancia, estas pruebas se quedan esperando y fallan por tiempo; con
ella, ffmpeg se mata y el archivo nunca sale OK.
"""
from __future__ import annotations

import subprocess
import sys
import threading
import time

import pytest

from recuperador.core import recuperacion as rec
from recuperador.core import reparar_video as rv
from recuperador.core import vigia
from recuperador.core.tipos import FALLO, OK, PARCIAL, Cancelado, Cancelador

FALSO = "ffmpeg-falso-atorado"
_POPEN_REAL = subprocess.Popen
_DUERME = 60          # lo que «dura» el ffmpeg atorado si nadie lo mata (s)
_ESPERA = 30          # lo que la prueba esta dispuesta a esperar (s)

# 'ffmpeg -i': describe un video de 10 s y termina (no decodifica nada)
_DESCRIBE = (
    "import sys\n"
    "sys.stderr.write('Input #0, mov,mp4, from x:\\n'\n"
    "                 '  Duration: 00:00:10.00, start: 0.000000, bitrate: 100 kb/s\\n'\n"
    "                 '    Stream #0:0(und): Video: h264 (High), yuv420p, 320x240, 25 fps, 25 tbr\\n'\n"
    "                 '    Stream #0:1(und): Audio: aac (LC), 48000 Hz, stereo, fltp\\n')\n"
    "sys.exit(1)\n"
)
# decodificando: dice que ya va por el final (10 s, 250 cuadros) y ahi se queda para siempre
_SE_ATORA = (
    "import sys, time\n"
    "sys.stdout.write('frame=250\\nout_time_us=10000000\\ntotal_size=0\\nprogress=continue\\n')\n"
    "sys.stdout.flush()\n"
    f"time.sleep({_DUERME})\n"
)
# igual, pero repitiendo sin parar el mismo progreso: repetir no es avanzar
_REPITE = (
    "import sys, time\n"
    f"fin = time.monotonic() + {_DUERME}\n"
    "while time.monotonic() < fin:\n"
    "    sys.stdout.write('frame=250\\nout_time_us=10000000\\ntotal_size=0\\nprogress=continue\\n')\n"
    "    sys.stdout.flush()\n"
    "    time.sleep(0.1)\n"
)


def _falso(guion_decodificar: str):
    def popen(orden, *args, **kw):
        if isinstance(orden, (list, tuple)) and orden and orden[0] == FALSO:
            guion = guion_decodificar if "-progress" in orden else _DESCRIBE
            orden = [sys.executable, "-c", guion]
        return _POPEN_REAL(orden, *args, **kw)
    return popen


@pytest.fixture
def ffmpeg_atorado(monkeypatch):
    monkeypatch.setattr(vigia, "SIN_AVANCE_S", 1.0)
    monkeypatch.setattr(rv, "_ffmpeg", lambda: FALSO)
    monkeypatch.setattr(rec, "_ffmpeg", lambda: FALSO)
    monkeypatch.setattr(subprocess, "Popen", _falso(_SE_ATORA))
    return monkeypatch


def _en_hilo(funcion, *args):
    """Corre `funcion` aparte y devuelve su resultado; falla si no acaba en _ESPERA s."""
    salida: dict = {}

    def correr():
        try:
            salida["valor"] = funcion(*args)
        except BaseException as e:      # noqa: BLE001
            salida["error"] = e

    hilo = threading.Thread(target=correr, daemon=True)
    t0 = time.monotonic()
    hilo.start()
    hilo.join(_ESPERA)
    assert not hilo.is_alive(), "ffmpeg atorado y nadie lo detuvo: se quedo esperando para siempre"
    if "error" in salida:
        raise salida["error"]
    return salida["valor"], time.monotonic() - t0


@pytest.fixture
def video(tmp_path):
    ruta = tmp_path / "recuperado.mp4"
    ruta.write_bytes(b"\x00\x00\x00\x18ftypmp42" + bytes(4096))
    return ruta


def test_ejecutar_mata_a_ffmpeg_atorado(ffmpeg_atorado):
    corrida, segundos = _en_hilo(rv._ejecutar, ["-v", "error", "-i", "x", "-f", "null", "-"])
    assert corrida.atorado
    assert corrida.codigo != 0
    assert vigia.AVISO_ATORADO in corrida.errores
    assert corrida.cuadros == 250       # lo que alcanzo a decir antes de atorarse se conserva
    assert segundos < _DUERME


def test_repetir_el_mismo_progreso_no_es_avanzar(ffmpeg_atorado):
    ffmpeg_atorado.setattr(subprocess, "Popen", _falso(_REPITE))
    corrida, _ = _en_hilo(rv._ejecutar, ["-v", "error", "-i", "x", "-f", "null", "-"])
    assert corrida.atorado


def test_video_recuperado_atorado_no_sale_ok(ffmpeg_atorado, video):
    """El caso de la recuperacion: por sus cifras el video parece completo (250 cuadros,
    10 s de 10 s), pero ffmpeg nunca termino de leerlo. No puede salir OK."""
    (estado, detalle), _ = _en_hilo(rec._validar_medio, "MP4", video, True, Cancelador())
    assert estado == PARCIAL
    assert estado != OK
    assert vigia.AVISO_ATORADO in detalle


def test_sonido_recuperado_atorado_no_sale_ok(ffmpeg_atorado, tmp_path):
    """Via general (_probar_ffmpeg), la que usan sonidos y videos que no se pueden medir."""
    ruta = tmp_path / "recuperado.m4a"
    ruta.write_bytes(b"\x00\x00\x00\x18ftypM4A " + bytes(4096))
    (estado, detalle), _ = _en_hilo(rec._validar_medio, "M4A", ruta, True, Cancelador())
    assert estado == PARCIAL
    assert vigia.AVISO_ATORADO in detalle


def test_probar_ffmpeg_atorado(ffmpeg_atorado, video):
    (bien, errores, visto), _ = _en_hilo(rec._probar_ffmpeg, FALSO, video, [], [], Cancelador())
    assert not bien
    assert rec._atorado(errores)
    assert visto == pytest.approx(10.0)


def test_medir_dano_atorado_lo_dice(ffmpeg_atorado, video):
    dano, _ = _en_hilo(rv.medir_dano, video)
    assert dano.atorado
    estado, detalle = rv.describir_dano(dano)
    assert estado == PARCIAL
    assert vigia.AVISO_ATORADO in detalle


def test_describir_dano_atorado_nunca_ok():
    completo = dict(legible=True, cuadros_totales=250, fps=25.0, duracion=10.0, esperada=10.0)
    assert rv.describir_dano(rv.DanoVideo(**completo))[0] == OK
    estado, detalle = rv.describir_dano(rv.DanoVideo(**completo, atorado=True))
    assert estado == PARCIAL and vigia.AVISO_ATORADO in detalle
    assert rv.describir_dano(rv.DanoVideo(atorado=True))[0] == FALLO


def test_cancelar_detiene_aunque_no_se_atore(ffmpeg_atorado):
    ffmpeg_atorado.setattr(vigia, "SIN_AVANCE_S", 999.0)
    cancel = Cancelador()
    threading.Timer(0.5, cancel.cancelar).start()

    def correr():
        return rv._ejecutar(["-v", "error", "-i", "x", "-f", "null", "-"], cancel=cancel)

    with pytest.raises(Cancelado):
        _en_hilo(correr)


def test_vigia_en_espera_no_cuenta_el_calculo_propio():
    v = vigia.Vigia(0.2, solo_en_espera=True)
    time.sleep(0.4)                       # calculo propio (la IA): no es atasco
    assert not v.vencido()
    with v.esperando():
        time.sleep(0.4)                   # esperando a ffmpeg sin que de nada: atasco
        assert v.vencido()
    assert v.atorado
