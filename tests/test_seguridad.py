"""Pruebas de la auditoria de seguridad: lo que viene de una tarjeta hostil, del usuario sin
permisos o de la interfaz no puede llevar a un OK falso, a escribir fuera de su sitio ni a
ejecutar otro programa como administrador."""
from __future__ import annotations

import io
import os
import random
import re
import threading
from pathlib import Path

import pytest
from PIL import Image

from recuperador.core import recuperacion, reparar_imagen, seguridad, tipos
from recuperador.core.sistema_archivos import EntradaDir

RAIZ = Path(__file__).resolve().parent.parent


# ------------------------------------------------------------------ Pillow: un solo candado

def _png_cortado() -> bytes:
    rnd = random.Random(7)
    im = Image.frombytes("RGB", (96, 96), bytes(rnd.randrange(256) for _ in range(96 * 96 * 3)))
    b = io.BytesIO()
    im.save(b, "PNG")
    d = b.getvalue()
    return d[: int(len(d) * 0.6)]


def test_revisar_a_la_vez_no_hace_pasar_por_buena_una_foto_cortada():
    """«Revisar» (reparar_imagen) y «Rescatar» (recuperacion) cambian la misma opcion global de
    Pillow. Con candados distintos, una foto cortada se daba por entera (OK falso)."""
    cortado = _png_cortado()
    with pytest.raises(Exception):
        recuperacion._decodificar(io.BytesIO(cortado), False)
    parar = threading.Event()

    def revisar():
        while not parar.is_set():
            reparar_imagen._abrir(cortado, False)
    hilos = [threading.Thread(target=revisar, daemon=True) for _ in range(2)]
    for h in hilos:
        h.start()
    aceptadas = 0
    try:
        for _ in range(150):
            try:
                recuperacion._decodificar(io.BytesIO(cortado), False)
                aceptadas += 1
            except Exception:     # noqa: BLE001
                pass
    finally:
        parar.set()
        for h in hilos:
            h.join(5)
    assert aceptadas == 0


# ------------------------------------------------------------------ nombres que vienen de la tarjeta

@pytest.mark.parametrize("nombre", [
    "CON.JPG", "con.jpg", "CON.x.JPG", "NUL .JPG", "COM1.JPG", "LPT9.MP4", "COM¹.JPG", "LPT³.JPG",
    "CONIN$.JPG", "CONOUT$.JPG", "..\\..\\Windows\\x.JPG", "../x.JPG", "a:b.JPG", "x.JPG.", "x.JPG ",
    "\u202egpj.exe", "foto\u202eGPJ.JPG", "A" * 250 + ".JPG",
])
def test_nombres_peligrosos_de_una_tarjeta_no_se_usan(nombre):
    e = EntradaDir(nombre=nombre, cluster=3, tam=1000)
    assert not recuperacion._nombre_valido(e, "MP4" if nombre.endswith("MP4") else "JPG")


def test_nombres_normales_si():
    for nombre in ("DSC_0001.JPG", "Vacaciones 2019.jpg", "CONCIERTO.JPG", "COMIDA.MP4"):
        tipo = "MP4" if nombre.endswith("MP4") else "JPG"
        assert recuperacion._nombre_valido(EntradaDir(nombre=nombre, cluster=3, tam=1000), tipo), nombre


# ------------------------------------------------------------------ nunca se sigue un enlace al escribir

def test_ruta_unica_no_reutiliza_un_enlace_colgante(tmp_path):
    destino = tmp_path / "fuera.txt"
    enlace = tmp_path / "salida" / "foto.jpg"
    enlace.parent.mkdir()
    try:
        os.symlink(destino, enlace)
    except (OSError, NotImplementedError):
        pytest.skip("este Windows no deja crear enlaces sin permisos")
    r = tipos.ruta_unica(enlace.parent, "foto.jpg")
    assert r != enlace and not r.is_symlink()


# ------------------------------------------------------------------ programas que se lanzan

def test_ffmpeg_no_hace_caso_a_una_variable_del_usuario(monkeypatch):
    monkeypatch.setenv("IMAGEIO_FFMPEG_EXE", r"C:\Users\Public\malo.exe")
    exe = seguridad.ruta_ffmpeg()
    assert exe and "malo" not in exe and Path(exe).is_file()
    from recuperador.core import reparar_video
    assert reparar_video._ffmpeg() == exe


def test_los_programas_de_windows_van_con_ruta_completa():
    for nombre in ("diskpart", "chkdsk", "powershell", "explorer"):
        r = Path(seguridad.programa_de_windows(nombre))
        assert r.is_absolute() and r.name.lower() in ("diskpart.exe", "chkdsk.exe", "powershell.exe", "explorer.exe")
        if os.name == "nt":
            assert r.is_file(), r
    with pytest.raises(ValueError):
        seguridad.programa_de_windows("cmd")


def test_powershell_solo_carga_modulos_de_windows(monkeypatch):
    monkeypatch.setenv("PSModulePath", r"C:\Users\x\Documents\WindowsPowerShell\Modules;C:\Windows\System32\WindowsPowerShell\v1.0\Modules")
    entorno = seguridad.entorno_powershell()
    assert "Users" not in entorno["PSModulePath"] and entorno["PSModulePath"].endswith("Modules")


def test_ningun_subproceso_busca_programas_por_nombre_ni_usa_shell():
    """Revision del codigo: nada de shell=True, os.system, ni «diskpart»/«powershell» sueltos."""
    for p in (RAIZ / "recuperador").rglob("*.py"):
        texto = p.read_text(encoding="utf-8")
        assert "shell=True" not in texto and "os.system(" not in texto, p
        for prog in ("diskpart", "chkdsk", "powershell.exe", "explorer"):
            assert not re.search(rf'\[\s*"{re.escape(prog)}"', texto), (p, prog)


# ------------------------------------------------------------------ empaquetado

def test_el_instalador_no_deja_la_app_en_una_carpeta_que_el_usuario_pueda_cambiar():
    """El programa corre como administrador: si se instala en una carpeta del usuario,
    cualquier programa sin permisos podria cambiar sus archivos y correr como administrador."""
    iss = (RAIZ / "empaquetado" / "instalador.iss").read_text(encoding="utf-8")
    assert re.search(r"(?im)^PrivilegesRequired\s*=\s*admin\s*$", iss)
    assert not re.search(r"(?im)^PrivilegesRequiredOverridesAllowed", iss)
    assert re.search(r"(?im)^DefaultDirName\s*=\s*\{(autopf|commonpf)\}", iss)


# ------------------------------------------------------------------ ffmpeg: solo archivos locales

def test_cada_entrada_de_ffmpeg_lleva_la_lista_blanca():
    """Revision del codigo: todo «-i» que abre un archivo va precedido de SOLO_LOCAL (los que
    leen de una tuberia que llenamos nosotros o de lavfi no abren nada)."""
    for p in (RAIZ / "recuperador").rglob("*.py"):
        for n, linea in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
            for m in re.finditer(r'"-i",\s*([^,\])]+)', linea):
                if m.group(1).strip() in ('"pipe:0"', '"-"') or '"lavfi"' in linea:
                    continue
                assert "*SOLO_LOCAL" in linea[:m.start()], f"{p.name}:{n}"


def test_ffmpeg_con_la_lista_blanca_no_sale_a_la_red(tmp_path):
    import subprocess
    exe = seguridad.ruta_ffmpeg()
    r = subprocess.run([exe, "-hide_banner", "-nostdin", *seguridad.SOLO_LOCAL, "-i", "http://127.0.0.1:9/x.mp4",
                        "-f", "null", "-"], capture_output=True, timeout=60)
    assert r.returncode != 0 and b"whitelist" in r.stderr.lower()


# ------------------------------------------------------------------ fuzzing: tarjetas rotas al azar

@pytest.mark.parametrize("semilla", range(16))
def test_tarjetas_corrompidas_al_azar(tmp_path, semilla):
    """Tarjetas sinteticas danadas al azar (bytes cambiados, sectores a cero o repetidos en
    otro sitio, tambien en el arranque, las FAT y los directorios). Nada puede: romper la
    busqueda, colgarse, escribir en la copia ni dar por buena (OK) una foto que no se abre
    entera."""
    import hashlib
    import time
    from recuperador.core.tipos import OK
    from test_recuperacion import ImagenFat, hacer_jpeg, hacer_png
    rnd = random.Random(semilla)
    im = ImagenFat(rnd.choice(["FAT16", "FAT32"]), 1800)
    for k in range(5):
        if k % 2:
            im.archivo(f"IMG{k:05d}.PNG", hacer_png(semilla * 10 + k, 64, 48))
        else:
            im.archivo(f"DSC{k:05d}.JPG", hacer_jpeg(semilla * 10 + k, 160, 120))
    datos = bytearray(im.bytes())
    zona_indice = (im.res + 2 * im.fatsz) * 512 + 64 * 512     # arranque, FAT y algo de directorio
    for _ in range(rnd.randint(1, 60)):
        pos = rnd.randrange(zona_indice if rnd.random() < 0.5 else len(datos))
        modo = rnd.random()
        if modo < 0.5:
            datos[pos] = rnd.randrange(256)
        elif modo < 0.75:
            s = pos // 512 * 512
            datos[s:s + 512] = bytes(512)
        else:
            s, o = pos // 512 * 512, rnd.randrange(len(datos) // 512) * 512
            datos[s:s + 512] = datos[o:o + 512]
    ruta = tmp_path / "tarjeta.img"
    ruta.write_bytes(bytes(datos))
    antes = hashlib.sha256(ruta.read_bytes()).hexdigest()
    t0 = time.monotonic()
    resultados = recuperacion.recuperar(ruta, tmp_path / "salida")
    assert time.monotonic() - t0 < 90
    assert hashlib.sha256(ruta.read_bytes()).hexdigest() == antes          # la copia no se toca
    for r in resultados:
        if r.estado == OK and r.tipo in ("JPG", "PNG"):
            with Image.open(r.salida) as f:                                   # se abre entera, sin trampas
                f.load()


def _png_con_datos_rotos() -> bytes:
    """PNG con todos sus bloques y sumas bien, pero los datos de la imagen (zlib) rotos."""
    import struct
    import zlib
    rnd = random.Random(3)
    im = Image.frombytes("RGB", (64, 48), bytes(rnd.randrange(256) for _ in range(64 * 48 * 3)))
    b = io.BytesIO()
    im.save(b, "PNG")
    d = bytearray(b.getvalue())
    i = d.index(b"IDAT")
    largo = struct.unpack(">I", d[i - 4:i])[0]
    for k in range(largo // 2, largo // 2 + 40):
        d[i + 4 + k] ^= 0x5A
    d[i + 4 + largo:i + 8 + largo] = struct.pack(">I", zlib.crc32(bytes(d[i:i + 4 + largo])))
    return bytes(d)


def test_png_con_datos_rotos_no_sale_ok(tmp_path):
    """Leer la fecha (getexif) de un PNG lo carga por dentro y se traga el error: la carga de
    despues ya no comprobaba nada y la foto rota salia como «Foto completa»."""
    ruta = tmp_path / "rota.png"
    ruta.write_bytes(_png_con_datos_rotos())
    with pytest.raises(Exception):
        recuperacion._decodificar(ruta, False)
    estado, _texto, _fecha = recuperacion._validar_foto(ruta, "PNG")
    assert estado != "OK"
