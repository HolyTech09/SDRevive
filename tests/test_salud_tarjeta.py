"""Revisar y reparar tarjetas, con tarjetas simuladas (sanas, falsas, gastadas y lentas)."""
from __future__ import annotations

from pathlib import Path

import pytest

from recuperador.core import discos, salud_tarjeta as st
from recuperador.core.tipos import Cancelado, Cancelador, Disco
from test_imagen_fases import DiscoSimulado
from test_recuperacion import ImagenFat

MIB = st.MIB


class Reloj:
    """Reloj de mentira: la tarjeta simulada lo adelanta segun su velocidad."""

    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t


class TarjetaSim:
    """`real`: bytes que de verdad guarda (falsa). `da_la_vuelta`: escribir pasado `real` pisa
    el principio (las falsas mas comunes); si no, lo escrito se pierde y se leen ceros.
    `no_escribe_desde`: a partir de ahi cada escritura falla (gastada). `mb_s`: velocidad."""

    def __init__(self, tam: int, real: int | None = None, da_la_vuelta: bool = True,
                 no_escribe_desde: int | None = None, mb_s: float = 50.0, reloj: Reloj | None = None) -> None:
        self.tam, self.real = tam, real or tam
        self.mem = bytearray(self.real)
        self.vuelta, self.no_escribe = da_la_vuelta, no_escribe_desde
        self.mb_s, self.reloj = mb_s, reloj
        self.cerrada = False

    def _pasa(self, n: int) -> None:
        if self.reloj is not None:
            self.reloj.t += n / MIB / self.mb_s

    def escribir(self, pos: int, datos: bytes) -> None:
        if self.no_escribe is not None and pos + len(datos) > self.no_escribe:
            raise OSError("la tarjeta no acepta la escritura")
        self._pasa(len(datos))
        if pos >= self.real:
            if not self.vuelta:
                return
            pos %= self.real
        self.mem[pos:pos + len(datos)] = datos

    def leer(self, pos: int, n: int) -> bytes:
        self._pasa(n)
        if pos >= self.real:
            if not self.vuelta:
                return bytes(n)
            pos %= self.real
        return bytes(self.mem[pos:pos + n])

    def cerrar(self) -> None:
        self.cerrada = True


def _disco(tam: int, **kw) -> Disco:
    datos = dict(numero=7, nombre="Tarjeta de prueba", tam=tam, letras=["F:"], removible=True)
    datos.update(kw)
    return Disco(**datos)


@pytest.fixture
def reloj(monkeypatch):
    r = Reloj()
    monkeypatch.setattr(st.time, "perf_counter", r)
    return r


# ------------------------------------------------------------------ prueba de escritura

def test_tarjeta_sana(reloj):
    t = TarjetaSim(96 * MIB, mb_s=20, reloj=reloj)
    r = st.probar_escritura(t)
    assert r["malos"] == r["repetidos"] == r["sin_escribir"] == 0
    assert r["capacidad_real"] == 96 * MIB and r["probados"] == 96
    assert r["escritura_mb_s"] == pytest.approx(20, rel=0.01)
    assert r["escritura_minima_mb_s"] == pytest.approx(20, rel=0.01)
    estado, textos = st.veredicto(r)
    assert estado == "sana" and "Full HD" in textos[-1] and "4K" not in textos[-1]


@pytest.mark.parametrize("completa", [True, False])
def test_tarjeta_falsa_que_da_la_vuelta(reloj, completa):
    t = TarjetaSim(256 * MIB, real=64 * MIB, reloj=reloj)
    r = st.probar_escritura(t, completa=completa)
    assert r["repetidos"] > 0 and r["capacidad_real"] == 64 * MIB
    assert st.veredicto(r)[0] == "falsa"


def test_tarjeta_falsa_que_pierde_lo_escrito(reloj):
    t = TarjetaSim(128 * MIB, real=40 * MIB, da_la_vuelta=False, reloj=reloj)
    r = st.probar_escritura(t)
    assert r["repetidos"] == 0 and r["capacidad_real"] == 40 * MIB and r["todo_malo_despues"]
    estado, textos = st.veredicto(r)
    assert estado == "falsa" and "solo guarda bien" in textos[0]


def test_tarjeta_que_deja_de_aceptar_escrituras(reloj):
    """El caso de la camara que se corta al grabar: a partir de un punto nada se escribe."""
    t = TarjetaSim(128 * MIB, no_escribe_desde=100 * MIB, reloj=reloj)
    r = st.probar_escritura(t)
    assert r["dejo_de_escribir_en"] == 100 * MIB and r["sin_escribir"] == 28
    assert r["capacidad_real"] == 100 * MIB
    estado, textos = st.veredicto(r)
    assert estado == "dañada" and "dejó de aceptar" in textos[0]


def test_unos_bloques_malos_no_hacen_falsa_a_la_tarjeta(reloj):
    t = TarjetaSim(64 * MIB, reloj=reloj)
    original = t.leer

    def leer(pos, n):
        datos = original(pos, n)
        return bytes(n) if pos == 30 * MIB else datos
    t.leer = leer
    r = st.probar_escritura(t)
    assert r["malos"] == 1 and r["capacidad_real"] == 30 * MIB and not r["todo_malo_despues"]
    assert st.veredicto(r)[0] == "dañada"


def test_tarjeta_demasiado_lenta_para_video(reloj):
    t = TarjetaSim(64 * MIB, mb_s=1.2, reloj=reloj)
    estado, textos = st.veredicto(st.probar_escritura(t))
    assert estado == "lenta" and "demasiado lenta" in textos[-1]


def test_la_prueba_se_puede_cancelar(reloj):
    c = Cancelador()
    c.cancelar()
    with pytest.raises(Cancelado):
        st.probar_escritura(TarjetaSim(8 * MIB, reloj=reloj), cancel=c)


def test_patron_lleva_su_posicion():
    a, b = st.patron(5), st.patron(6)
    assert len(a) == MIB and a != b and st._de_quien(a) == 5 and st._de_quien(b) == 6
    assert st._de_quien(bytes(MIB)) is None


def test_muestra_rapida_incluye_extremos_y_potencias_de_dos():
    m = st._muestra(8192)
    assert m[0] == 0 and m[-1] == 8191 and {1023, 1024, 4095, 4096} <= set(m) and len(m) < 400


# ------------------------------------------------------------------ seguridad

def test_no_toca_windows_ni_discos_internos():
    with pytest.raises(st.TarjetaNoApta):
        st.comprobar_apta(_disco(MIB, sistema=True))
    with pytest.raises(st.TarjetaNoApta):
        st.comprobar_apta(_disco(MIB, removible=False))
    st.comprobar_apta(_disco(MIB))


def _copia(tmp_path: Path, datos: bytes) -> Path:
    destino = tmp_path / "copia.img"
    discos.crear_imagen(_disco(len(datos)), destino, lector=DiscoSimulado(datos))
    return destino


def _datos(n: int = 4 * MIB) -> bytes:
    return bytes((i * 7 + i // 512) % 251 for i in range(n))


def test_sin_copia_no_se_escribe(tmp_path):
    datos = _datos()
    leer = DiscoSimulado(datos).leer
    with pytest.raises(st.SinCopia):
        st.exigir_copia(_disco(len(datos)), None, leer)
    with pytest.raises(st.SinCopia):
        st.exigir_copia(_disco(len(datos)), tmp_path / "no_existe.img", leer)


def test_copia_completa_de_esta_tarjeta(tmp_path):
    datos = _datos()
    copia = _copia(tmp_path, datos)
    st.exigir_copia(_disco(len(datos)), copia, DiscoSimulado(datos).leer)
    otra = bytes(b ^ 0x5A for b in datos)       # otra tarjeta del mismo tamaño
    with pytest.raises(st.SinCopia):
        st.exigir_copia(_disco(len(datos)), copia, DiscoSimulado(otra).leer)


def test_copia_a_medias_no_vale(tmp_path):
    datos = _datos()
    copia = _copia(tmp_path, datos)
    mapa = discos._ruta_mapa(copia)
    texto = mapa.read_text(encoding="utf-8").replace("+               1", "?               1")
    lineas = [l for l in texto.splitlines() if not l.startswith("0x00000000  0x")]
    lineas.append(f"0x00000000  0x{len(datos):08X}  ?")
    mapa.write_text("\n".join(lineas) + "\n", encoding="utf-8")
    assert not st.copia_completa(_disco(len(datos)), copia, DiscoSimulado(datos).leer)


def test_formatear_sella_y_deja_seguir(tmp_path):
    datos = _datos()
    copia = _copia(tmp_path, datos)
    tarjeta = bytearray(datos)
    ordenes = []

    def diskpart(lineas, limite=0):
        ordenes.append(lineas)
        tarjeta[:MIB] = b"\x00" * MIB             # el formato cambia el principio
    leer = lambda p, n: bytes(tarjeta[p:p + n])  # noqa: E731
    d = _disco(len(datos))
    r = st.formatear(d, copia, leer=leer, diskpart=diskpart)
    assert r["sistema"] == "FAT32" and ordenes[0][2] == "clean"
    st.exigir_copia(d, copia, leer)               # ya no coincide con la copia, pero hay sello
    tarjeta[-1] ^= 0xFF                            # alguien la cambio despues: el sello no vale
    with pytest.raises(st.SinCopia):
        st.exigir_copia(d, copia, leer)


def test_guion_de_formato_sigue_la_norma_sd():
    g = st.guion_formato(3, 16 * 1000 ** 3)
    assert g[0] == "select disk 3" and "fs=fat32" in g[4] and "align=4096" in g[3]
    assert "fs=exfat" in st.guion_formato(3, 64 * 1000 ** 3)[4]
    falsa = st.guion_formato(3, 64 * 1000 ** 3, tam_particion=8 * 1024 ** 3)
    assert "size=8188" in falsa[3] and "fs=fat32" in falsa[4]
    assert 'label="MI_CAMARA"' in st.guion_formato(3, MIB, etiqueta="mi_camara!")[4]
    with pytest.raises(ValueError):
        st.guion_formato(3, MIB, sistema="ntfs")


def test_probar_y_dejar_lista_una_falsa(tmp_path, reloj):
    datos = _datos()
    copia = _copia(tmp_path, datos)
    t = TarjetaSim(256 * MIB, real=64 * MIB, reloj=reloj)
    t.mem[:len(datos)] = datos
    d = _disco(len(datos))
    ordenes = []
    r = st.probar_y_dejar_lista(d, copia, leer=lambda p, n: bytes(t.mem[p:p + n]),
                                diskpart=lambda l, limite=0: ordenes.append(l), abrir=lambda _d: t)
    assert r["estado"] == "falsa" and t.cerrada
    assert ordenes[0][-1] == "clean" and "size=60" in ordenes[1][3]
    assert "solo los 0.1 GB" in r["textos"][-1]


def test_corregir_usa_chkdsk_en_cada_letra(tmp_path):
    datos = _datos()
    copia = _copia(tmp_path, datos)
    llamadas = []
    r = st.corregir(_disco(len(datos), letras=["F:", "G:"]), copia, leer=DiscoSimulado(datos).leer,
                    ejecutar=lambda a: (llamadas.append(a), (1, "corregido"))[1])
    assert [a[1] for a in llamadas] == ["F:", "G:"] and all(a[2:] == ["/f", "/x"] for a in llamadas)
    assert r["codigo"] == 1 and "corrigieron" in r["texto"]


def test_quitar_solo_lectura_avisa_si_sigue_bloqueada(tmp_path):
    datos = _datos()
    copia = _copia(tmp_path, datos)
    r = st.quitar_solo_lectura(_disco(len(datos)), copia, leer=DiscoSimulado(datos).leer,
                               diskpart=lambda l, limite=0: None, estado=lambda d: {"SoloLectura": True})
    assert not r["quitado"] and "final de su vida" in r["texto"]


# ------------------------------------------------------------------ diagnostico (solo lee)

def _fat32(sucia: bool = False, fats_distintas: bool = False) -> bytes:
    im = ImagenFat("FAT32", 600)
    im.archivo("DSCN0001.AVI", b"RIFF" + bytes(3000))
    if sucia:
        im.fat[1] &= ~0x08000000
    datos = bytearray(im.bytes())
    if fats_distintas:
        inicio = im.res * 512
        datos[inicio + im.fatsz * 512 + 40] ^= 0xFF        # la segunda copia de la FAT
    return bytes(datos)


def test_revisar_fat32_sana_sucia_y_con_fats_distintas():
    for sucia, distintas in ((False, False), (True, False), (False, True)):
        datos = _fat32(sucia, distintas)
        r = st.revisar_sistema_archivos(lambda p, n: datos[p:p + n], len(datos))
        assert r["tipo"] == "FAT32" and r["sucio"] == sucia and bool(r["fats_distintas"]) == distintas
        assert bool(r["problemas"]) == (sucia or distintas)


def test_diagnosticar_no_escribe(tmp_path):
    datos = _fat32(sucia=True)
    sim = TarjetaSim(len(datos))
    sim.mem[:] = datos
    escrito = []
    sim.escribir = lambda *a: escrito.append(a)
    sim.tam = len(datos) // 512 * 512
    r = st.diagnosticar(_disco(len(datos)), dispositivo=sim)
    assert not escrito and r["sistema_archivos"]["sucio"] and any("medio escribir" in c for c in r["consejos"])


# ------------------------------------------------------------------ trabajo

class _Ctx:
    def __init__(self):
        self.cancel = Cancelador()
        self.textos = []

    def progreso(self, f, m):
        self.textos.append(m)


def test_el_trabajo_vuelve_a_pedir_el_disco_a_windows(monkeypatch):
    """La interfaz podria mandar removible=True para el disco de Windows: no se le cree."""
    from recuperador.servicio import trabajos
    windows = _disco(64 * MIB, numero=0, removible=False, sistema=True)
    monkeypatch.setattr(discos, "listar_discos", lambda: [windows])
    disfrazado = _disco(64 * MIB, numero=0, removible=True, sistema=False)
    with pytest.raises(st.TarjetaNoApta):
        trabajos.trabajo_tarjeta(_Ctx(), "formatear", disfrazado, None)
    with pytest.raises(RuntimeError, match="ya no está conectada"):
        trabajos.trabajo_tarjeta(_Ctx(), "formatear", _disco(32 * MIB, numero=0), None)


def test_el_trabajo_sin_copia_no_escribe(monkeypatch):
    from recuperador.servicio import trabajos
    tarjeta = _disco(64 * MIB)
    monkeypatch.setattr(discos, "listar_discos", lambda: [tarjeta])
    monkeypatch.setattr(st, "_leer_disco", lambda d: (lambda p, n: bytes(n)))
    monkeypatch.setattr(st, "_diskpart", lambda *a, **k: pytest.fail("no debía escribir"))
    with pytest.raises(st.SinCopia):
        trabajos.trabajo_tarjeta(_Ctx(), "formatear", tarjeta, None)
