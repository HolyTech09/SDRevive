import { useCallback, useEffect, useState } from "react";
import { api, type Disco } from "../api";
import { Icono, Mosaico } from "../componentes";

/** Lo demás que hace la app: cada mosaico lleva a su sección. */
const OTRAS = [
  { s: "reparar", nombre: "Reparar archivos", texto: "Fotos y videos que no abren o se cortan.", accion: "Reparar" },
  { s: "mejorar", nombre: "Mejorar", texto: "Videos y fotos viejos hasta 4K, con la imagen y el sonido limpios.", accion: "Mejorar" },
  { s: "convertir", nombre: "Convertir", texto: "A formatos que abre cualquier equipo.", accion: "Convertir" },
  { s: "sonido", nombre: "Sonido", texto: "Sácalo de tus videos o déjalo listo para editar.", accion: "Abrir" },
  { s: "tarjeta", nombre: "Cuidar tarjeta", texto: "Por qué falla una tarjeta y cómo dejarla lista.", accion: "Revisar" },
] as const;

function saludo(): string {
  const h = new Date().getHours();
  return h >= 5 && h < 12 ? "Buenos días" : h >= 12 && h < 19 ? "Buenas tardes" : "Buenas noches";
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
  const rescatando = !!ocupadas.recuperar;

  return (
    <main className="panel" data-s="inicio">
      <h1 className="saludo">{saludo()}</h1>
      <div className="bento">
        <section className="caja rescate" data-s="recuperar">
          <div className="caja-arriba">
            <span className="caja-titulo">Rescatar una tarjeta</span>
            <button className="enlace" onClick={buscar} disabled={discos === null}>Buscar de nuevo</button>
          </div>
          <div className="rescate-cifra">
            {discos === null ? <><span className="giro" /> <span className="tenue">Buscando tarjetas…</span></>
              : tarjetas.length ? <>
                <b>{tarjetas[0].nombre}</b>
                <span>{tarjetas[0].tam_legible}{tarjetas.length > 1 ? ` · y ${tarjetas.length - 1} más` : ""} · lista para rescatar</span>
              </> : <>
                <b>Conecta la tarjeta</b>
                <span>Ponla en el lector de la computadora; aparece aquí sola. También sirve una copia <span className="num">.img</span>.</span>
              </>}
          </div>
          <div className="rescate-pie">
            <button className={`redondo${rescatando ? " trabajando" : ""}`} onClick={() => ir("recuperar")}>
              {rescatando ? "Ver" : "Rescatar"}
            </button>
            <div className="rescate-texto">
              <b>{rescatando ? "Rescatando fotos y videos…" : "Primero se copia la tarjeta entera"}</b>
              <span>{rescatando ? "Puedes seguir usando el resto de la app mientras tanto."
                : "Solo leyendo. Después se buscan las fotos y los videos en la copia, aunque el índice esté dañado."}</span>
            </div>
          </div>
        </section>

        {OTRAS.map((o) => (
          <button key={o.s} className={`caja mosaico-caja caja-${o.s}`} data-s={o.s} onClick={() => ir(o.s)}>
            <div className="caja-arriba">
              <Mosaico s={o.s} t={20} />
              <span className="enlace">{ocupadas[o.s] ? <><span className="punto-vivo" /> Trabajando</> : o.accion}</span>
            </div>
            <div className="caja-abajo">
              <b>{o.nombre}</b>
              <span>{o.texto}</span>
            </div>
          </button>
        ))}

        <section className="caja promesa" data-s="inicio">
          <span className="promesa-icono"><Icono n="escudo" t={22} /></span>
          <div>
            <b>Tus originales solo se leen</b>
            <span>Nada se modifica ni se borra, y nada sale de tu computadora. Solo «Cuidar tarjeta» escribe
              en una tarjeta, y solo después de copiarla y de que tú lo confirmes.</span>
          </div>
        </section>
      </div>
    </main>
  );
}
