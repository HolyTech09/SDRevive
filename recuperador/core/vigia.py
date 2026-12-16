"""Vigilancia de ffmpeg: si deja de avanzar, se le detiene.

Con un video muy dañado ffmpeg puede quedarse atorado: sigue vivo, no avanza y no
termina nunca (un demultiplexor que da vueltas sobre el mismo trozo, un decodificador
que no suelta un cuadro). Sin vigilancia, la recuperacion o la reparacion se quedan
esperando para siempre en ese archivo.

Aqui se mide el AVANCE, no el tiempo total: un video largo y sano puede tardar mucho,
pero sus cifras de progreso (cuadro, tiempo, bytes) siempre se mueven. Si en
SIN_AVANCE_S segundos no se mueve nada, el proceso se mata y quien llama tiene que
tratar el archivo como no comprobado entero (nunca OK: regla 3 de AGENTS.md).
"""
from __future__ import annotations

import contextlib
import threading
import time
from typing import Optional

# Segundos sin avanzar tras los que ffmpeg se da por atorado. Holgado: la primera lectura
# de un archivo grande y dañado (buscar los flujos) puede tardar, pero nunca minutos.
SIN_AVANCE_S = 120.0

# Tope total de las consultas cortas ('ffmpeg -i' para leer duracion y flujos): no
# decodifican nada, asi que no tienen progreso que vigilar.
TOPE_SONDEO_S = 120.0

# Tope de filtrar UNA foto con ffmpeg (quitar ruido a una foto de 24 Mpx puede llevar un rato).
TOPE_FOTO_S = 600.0

AVISO_ATORADO = ("La comprobación se quedó atorada en este archivo (dejó de avanzar) y se detuvo, "
                 "así que no se pudo revisar completo.")


class ProcesoAtorado(RuntimeError):
    """ffmpeg dejo de avanzar y se detuvo. El mensaje es para el usuario."""

    def __init__(self, mensaje: str = AVISO_ATORADO):
        super().__init__(mensaje)


def tope_sondeo() -> float:
    """Tope de las consultas cortas (se lee al llamar, para que las pruebas lo puedan bajar)."""
    return TOPE_SONDEO_S


class Vigia:
    """Lleva la cuenta de cuando avanzo un proceso por ultima vez.

    Dos maneras de usarlo:
    - Normal: el reloj corre siempre y cada `latido()` / `anotar()` con un valor nuevo lo
      reinicia.
    - `solo_en_espera=True`: el reloj solo corre dentro de `with vigia.esperando():`, es
      decir, mientras se espera a ffmpeg (leer de su salida, escribir en su entrada). Asi el
      tiempo que tarda nuestro propio calculo (la IA, por ejemplo) no cuenta como atasco.
    """

    def __init__(self, limite: Optional[float] = None, *, solo_en_espera: bool = False):
        self.limite = SIN_AVANCE_S if limite is None else float(limite)
        self.solo_en_espera = solo_en_espera
        self.atorado = False
        self._ultimo = time.monotonic()
        self._marcas: dict[str, str] = {}
        self._esperas = 0
        self._candado = threading.Lock()

    def latido(self) -> None:
        self._ultimo = time.monotonic()

    def anotar(self, clave: str, valor: str) -> None:
        """Una cifra de progreso de ffmpeg; solo cuenta como avance si cambio."""
        if self._marcas.get(clave) != valor:
            self._marcas[clave] = valor
            self.latido()

    @contextlib.contextmanager
    def esperando(self):
        with self._candado:
            if self._esperas == 0:
                self.latido()
            self._esperas += 1
        try:
            yield
        finally:
            with self._candado:
                self._esperas -= 1
            self.latido()

    def vencido(self) -> bool:
        """True (y queda marcado como atorado) si lleva mas de `limite` segundos sin avanzar."""
        if self.atorado:
            return True
        if self.solo_en_espera and self._esperas == 0:
            return False
        if time.monotonic() - self._ultimo > self.limite:
            self.atorado = True
        return self.atorado


def vigilar(vigia: Vigia, *procs, cada: float = 0.25) -> threading.Thread:
    """Hilo que mata todos los `procs` si `vigia` se vence. Termina solo cuando acaban
    todos los procesos. Para lecturas y escrituras que bloquean (tuberias de video)."""
    def bucle() -> None:
        while any(p is not None and p.poll() is None for p in procs):
            if vigia.vencido():
                for p in procs:
                    if p is not None and p.poll() is None:
                        try:
                            p.kill()
                        except OSError:
                            pass
                return
            time.sleep(cada)

    hilo = threading.Thread(target=bucle, daemon=True)
    hilo.start()
    return hilo
