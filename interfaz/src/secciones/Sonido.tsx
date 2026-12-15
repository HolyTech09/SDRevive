import { useCallback, useEffect, useRef, useState } from "react";
import { api, type Arranque } from "../api";
import { Cabecera, Dialogo, Grupo, Icono, Interruptor, Opciones, SelectorCarpeta, TiraAvance, useAjuste, useSoltar, useTrabajo } from "../componentes";
import { TablaArchivos, type Fila } from "./ListaArchivos";

type Modo = "extraer" | "video";
type Formato = "WAV" | "ORIGINAL" | "MP3" | "M4A" | "FLAC";

const SONIDOS = /\.(wav|mp3|m4a|aac|flac|ogg|opus|wma|ac3|amr|mka)$/i;

const FORMATOS: { valor: Formato; titulo: string; detalle: string }[] = [
  { valor: "WAV", titulo: "WAV de 16 bits", detalle: "El que abre cualquier editor (DaVinci, Premiere, Audacity)" },
  { valor: "ORIGINAL", titulo: "Tal cual", detalle: "La pista sin tocar ni una muestra" },
  { valor: "MP3", titulo: "MP3", detalle: "Pequeño, para escuchar o compartir" },
  { valor: "M4A", titulo: "M4A (AAC)", detalle: "Pequeño, para el celular" },
  { valor: "FLAC", titulo: "FLAC", detalle: "Sin pérdida y más chico que el WAV" },
];

export default function Sonido({ arranque, visible, ocupada }:
  { arranque: Arranque; visible: boolean; ocupada: (b: boolean) => void }) {
  const g = arranque.ajustes;
  const [salida, setSalida] = useAjuste("sonido/salida", "", g);
  const [modo, setModo] = useAjuste<Modo>("sonido/modo", "extraer", g);
  const [formato, setFormato] = useAjuste<Formato>("sonido/formato", "WAV", g);
  const [limpiar, setLimpiar] = useAjuste("sonido/limpiar", false, g);
  const [volumen, setVolumen] = useAjuste("sonido/volumen", false, g);
  const [a48, setA48] = useAjuste("sonido/a_48k", false, g);
  const [filas, setFilas] = useState<Fila[]>([]);
  const [aviso, setAviso] = useState<string | null>(null);
  const pendientes = useRef<string[]>([]);

  const { trabajo, activo, empezar, cancelar } = useTrabajo((e) => {
    if (e.tipo === "resultado") {
      const ruta = pendientes.current.shift();
      setFilas((fs) => fs.map((f) => (f.ruta === ruta ? { ...f, resultado: e.resultado } : f)));
    }
  });
  useEffect(() => ocupada(activo), [activo, ocupada]);

  const agregar = useCallback(async (rutas: string[]) => {
    const nuevos = (await (await api()).expandir(rutas)).filter((x) => x.clase === "video" || SONIDOS.test(x.nombre));
    setFilas((fs) => {
      const ya = new Set(fs.map((f) => f.ruta));
      return [...fs, ...nuevos.filter((n) => !ya.has(n.ruta))];
    });
  }, []);
  const encima = useSoltar(!arranque.administrador && visible && !activo, agregar);

  const talCual = modo === "extraer" && formato === "ORIGINAL";
  const videos = filas.filter((f) => f.clase === "video");
  const usables = modo === "video" ? videos : filas;
  const lanzar = async () => {
    if (!salida) { setAviso("Elige primero la carpeta donde guardar el sonido."); return; }
    if (!usables.length) { setAviso("«Arreglar el sonido del video» necesita videos; en la lista solo hay sonidos."); return; }
    setFilas((fs) => fs.map((f) => ({ ...f, resultado: undefined })));
    pendientes.current = usables.map((f) => f.ruta);
    const e = await empezar("sonido", {
      rutas: pendientes.current, salida,
      opciones: { modo, formato, limpiar: !talCual && limpiar, volumen: !talCual && volumen, a_48k: !talCual && a48 },
    });
    if (e) setAviso(e);
  };
  const hechos = filas.filter((f) => f.resultado).length;
  const elegir = async () => agregar(await (await api()).elegir_archivos("sonido"));

  return (
    <div className="seccion">
      <Cabecera s="sonido" titulo="Sonido" sub="Saca el sonido de tus videos o déjalo listo para editar"
        datos={filas.length ? [[videos.length, videos.length === 1 ? "video" : "videos"],
          [filas.length - videos.length, filas.length - videos.length === 1 ? "sonido" : "sonidos"]] : []} />
      <div className={`trabajo-area${encima ? " soltando" : ""}`}>
        {filas.length ? (
          <TablaArchivos filas={filas} enCurso={activo ? filas.findIndex((f) => f.ruta === pendientes.current[0]) : undefined}
            quitar={activo ? undefined : (r) => setFilas((fs) => fs.filter((f) => f.ruta !== r))} />
        ) : (
          <div className="vacio"><div>
            <div className="marco-soltar"><Icono n="onda" t={28} /></div>
            <h3>{arranque.administrador ? "Agrega videos o sonidos" : "Arrastra aquí videos o sonidos"}</h3>
            <p>Saca el sonido de un video para guardarlo aparte, o arregla el sonido de un video para editarlo.</p>
            <button className="boton" onClick={elegir}><Icono n="mas" t={16} /> Agregar archivos…</button>
          </div></div>
        )}
      </div>
      <aside className="inspector">
        <fieldset className="cuerpo" disabled={activo}>
          <Grupo titulo="Archivos">
            <button className="boton" onClick={elegir} disabled={activo}><Icono n="mas" t={15} /> Agregar archivos…</button>
            {filas.length > 0 && !activo && <button className="boton chico" style={{ justifySelf: "start" }} onClick={() => setFilas([])}>Vaciar la lista</button>}
          </Grupo>
          <Grupo titulo="Qué hacer">
            <Opciones etiqueta="Qué hacer" valor={modo} cambiar={setModo} opciones={[
              { valor: "extraer", titulo: "Sacar el sonido", detalle: "Un archivo aparte, solo con el sonido" },
              { valor: "video", titulo: "Arreglar el sonido del video", detalle: "El mismo video, con el sonido en 16 bits para el editor; la imagen no se toca" },
            ]} />
          </Grupo>
          {modo === "extraer" && (
            <Grupo titulo="Formato">
              <Opciones etiqueta="Formato" valor={formato} cambiar={setFormato} opciones={FORMATOS} />
            </Grupo>
          )}
          <Grupo titulo="Cambios" nota={talCual ? "«Tal cual» deja el sonido sin tocar." : undefined}>
            {!talCual && <>
              <Interruptor titulo="Quitar ruido" detalle="Siseo, chasquidos y zumbido grave" activo={limpiar} cambiar={setLimpiar} />
              <Interruptor titulo="Volumen parejo" detalle="Sube lo que se oye bajito sin que lo fuerte truene" activo={volumen} cambiar={setVolumen} />
              <Interruptor titulo="Pasar a 48 kHz" detalle="La frecuencia de los videos" activo={a48} cambiar={setA48} />
            </>}
          </Grupo>
          <Grupo titulo="Guardar en">
            <SelectorCarpeta ruta={salida} cambiar={setSalida} vacio="Carpeta para el sonido" />
          </Grupo>
        </fieldset>
        <div className="pie">
          <div className="aviso"><Icono n="escudo" t={14} />Los originales solo se leen. Nada se sobrescribe.</div>
          {!salida && <div className="aviso"><Icono n="info" t={14} />Elige dónde guardar el sonido para poder empezar.</div>}
          <button className="boton principal" disabled={!filas.length || activo || !salida} onClick={lanzar}>
            {usables.length ? `${modo === "video" ? "Arreglar" : "Sacar"} ${usables.length} archivo${usables.length > 1 ? "s" : ""}` : modo === "video" ? "Arreglar" : "Sacar"}</button>
        </div>
      </aside>
      <footer className="franja">
        <TiraAvance t={trabajo} cancelar={cancelar}
          reposo={filas.length ? `${hechos} de ${usables.length} listos.` : "Agrega archivos, elige qué hacer y pulsa «Sacar»."}
          abrirCarpeta={salida ? async () => { (await api()).abrir(salida); } : undefined} />
      </footer>
      {aviso && <Dialogo titulo="Falta un paso" texto={aviso} cerrar={() => setAviso(null)} />}
    </div>
  );
}
