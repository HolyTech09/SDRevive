import { useCallback, useEffect, useState } from "react";
import { api, type Disco } from "../api";
import { Icono, Mosaico } from "../componentes";

/** Lo demás que hace la app: cada fila lleva a su sección. */
const OTRAS = [
  { s: "reparar", nombre: "Reparar archivos", texto: "Fotos y videos que no abren o se cortan." },
  { s: "mejorar", nombre: "Mejorar", texto: "Videos y fotos viejos hasta 4K, con la imagen y el sonido limpios." },
  { s: "convertir", nombre: "Convertir", texto: "A formatos que abre cualquier equipo." },
  { s: "sonido", nombre: "Sonido", texto: "Sácalo de tus videos o déjalo listo para editar." },
  { s: "tarjeta", nombre: "Revisar tarjeta", texto: "Por qué falla una tarjeta y cómo dejarla lista." },
] as const;

function saludo(): string {
  const h = new Date().getHours();
  return h >= 5 && h < 12 ? "Buenos días" : h >= 12 && h < 19 ? "Buenas tardes" : "Buenas noches";
}

const FORMA_SD = "M8 1H90L119 30V152Q119 159 112 159H8Q1 159 1 152V8Q1 1 8 1Z";

/** Una tarjeta SD dibujada: con la tarjeta conectada lleva su tamaño; sin ella, solo el contorno. */
function TarjetaSD({ cap, estado }: { cap?: string; estado: "lista" | "fantasma" | "leyendo" }) {
  return (
    <svg className={`sd ${estado}`} viewBox="0 0 120 160" aria-hidden="true">
      <defs>
        <linearGradient id="lectura-sd" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#fff" stopOpacity="0" />
          <stop offset=".5" stopColor="#fff" stopOpacity=".35" />
          <stop offset="1" stopColor="#fff" stopOpacity="0" />
        </linearGradient>
        <clipPath id="forma-sd"><path d={FORMA_SD} /></clipPath>
      </defs>
      <path className="cuerpo-sd" d={FORMA_SD} />
      {[0, 1, 2, 3, 4, 5, 6].map((i) => <rect key={i} className="contacto" x={12 + i * 10.5} y="9" width="6" height="20" rx="1.5" />)}
      <rect className="etiqueta" x="11" y="50" width="98" height="98" rx="5" />
      <text className="letras" x="22" y="92">SD</text>
      {cap && <text className="cap" x="23" y="134">{cap}</text>}
      <g clipPath="url(#forma-sd)"><rect className="lectura" x="0" y="0" width="120" height="70" /></g>
    </svg>
  );
}

export default function Inicio({ visible, ir, ocupadas }:
  { visible: boolean; ir: (s: string) => void; ocupadas: Record<string, boolean> }) {
  const [discos, setDiscos] = useState<Disco[] | null>(null);
  const buscar = useCallback(async () => {
    setDiscos(null);
    setDiscos(await (await api()).discos());
  }, []);
  useEffect(() => { if (visible) buscar(); }, [visible, buscar]);
  const tarjetas = (discos ?? []).filter((d) => d.removible && !d.sistema);
  const t = tarjetas[0];
  const rescatando = !!ocupadas.recuperar;

  return (
    <main className="panel">
      <header className="inicio-cab">
        <h1 className="saludo">Rescata tus fotos y videos</h1>
        <p>{saludo()}. Conecta la tarjeta y sigue los tres pasos.</p>
      </header>

      <section className="mesa" aria-label="Rescatar una tarjeta">
        <TarjetaSD key={t ? t.nombre : "sin"} cap={t?.tam_legible} estado={rescatando ? "leyendo" : t ? "lista" : "fantasma"} />
        <div className="mesa-texto">
          <div>
            {discos === null ? <h2><span className="giro" /> <span className="tenue">Buscando tarjetas…</span></h2>
              : t ? <>
                <h2>{rescatando ? "Rescatando…" : t.nombre}</h2>
                <p className="sub">{rescatando ? "Puedes seguir usando el resto de la app mientras tanto."
                  : <>{t.tam_legible}{tarjetas.length > 1 ? ` · y ${tarjetas.length - 1} más` : ""} · lista para rescatar</>}</p>
              </> : <>
                <h2>Conecta la tarjeta</h2>
                <p className="sub">Ponla en el lector de la computadora; aparece aquí sola. También sirve una copia de la tarjeta que ya hayas hecho con SDRevive.</p>
              </>}
          </div>
          <ol className="pasos">
            <li><span><b>Se copia la tarjeta entera,</b> solo leyendo.</span></li>
            <li><span><b>Se buscan las fotos y los videos</b> en la copia, aunque el índice esté dañado.</span></li>
            <li><span><b>Cada archivo se revisa:</b> sabrás si quedó completo, a medias o no se pudo.</span></li>
          </ol>
          <div className="mesa-acciones">
            <button className="boton principal" onClick={() => ir("recuperar")}>
              <Icono n="tarjeta" t={17} /> {rescatando ? "Ver el rescate" : t ? "Rescatar esta tarjeta" : "Ver cómo rescatar"}
            </button>
            <button className="enlace" onClick={buscar} disabled={discos === null}>Buscar de nuevo</button>
          </div>
        </div>
      </section>

      <nav className="herramientas" aria-label="Lo demás que hace SDRevive">
        <h2>También puedes</h2>
        {OTRAS.map((o) => (
          <button key={o.s} className="herramienta" onClick={() => ir(o.s)}>
            <Mosaico s={o.s} t={18} />
            <span><b>{o.nombre}</b><small>{o.texto}</small></span>
            {ocupadas[o.s]
              ? <span className="ir vivo"><span className="punto-vivo" /> Trabajando</span>
              : <span className="ir"><Icono n="adelante" t={16} /></span>}
          </button>
        ))}
      </nav>

      <footer className="promesa">
        <Icono n="escudo" t={16} />
        <span><b>Tus originales solo se leen.</b> Nada se modifica ni se borra, y nada sale de tu computadora. Solo
          «Revisar tarjeta» escribe en una tarjeta, y solo después de copiarla y de que tú lo confirmes.</span>
      </footer>
    </main>
  );
}
