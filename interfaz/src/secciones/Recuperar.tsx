import { useCallback, useEffect, useState } from "react";
import { api, type Arranque, type Disco, type Resultado } from "../api";
import Galeria from "./Galeria";
import {
  Cabecera, Grupo, Icono, Interruptor, Segmentado, SelectorCarpeta, TiraAvance, tamLegible, useAjuste, useTrabajo,
} from "../componentes";

type Origen = { disco: Disco } | { imagen: string };

export default function Recuperar({ arranque, visible, ocupada }:
  { arranque: Arranque; visible: boolean; ocupada: (b: boolean) => void }) {
  const g = arranque.ajustes;
  const [filtro, setFiltro] = useAjuste<"todo" | "fotos" | "videos">("recuperar/filtro", "todo", g);
  const [salida, setSalida] = useAjuste("recuperar/salida", "", g);
  const [repetidos, setRepetidos] = useAjuste("recuperar/repetidos", true, g);
  const [porFecha, setPorFecha] = useAjuste("recuperar/por_fecha", true, g);
  const [informe, setInforme] = useState<string | null>(null);
  const [discos, setDiscos] = useState<Disco[] | null>(null);
  const [origen, setOrigen] = useState<Origen | null>(null);
  const [libre, setLibre] = useState<number | null>(null);
  const [halladas, setHalladas] = useState<Resultado[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [otros, setOtros] = useState(false);       // discos fijos: escondidos salvo que se pidan
  const [carpetaTrabajo, setCarpetaTrabajo] = useState("");   // la del trabajo lanzado (aunque luego se cambie)
  const { trabajo, activo, empezar, cancelar } = useTrabajo((e) => {
    if (e.tipo === "resultado") setHalladas((h) => [...h, e.resultado]);
    // al terminar se apartan los repetidos y se ordena por fecha: la galería sigue a cada archivo
    const movido = e.tipo === "elemento" ? (e.dato as { movido?: [string, string] } | null)?.movido : undefined;
    if (movido) setHalladas((h) => h.map((r) => (r.salida === movido[0] ? { ...r, salida: movido[1] } : r)));
    if (e.tipo === "fin") setInforme((e.valor as { informe?: string | null } | null)?.informe ?? null);
  });
  useEffect(() => ocupada(activo), [activo, ocupada]);

  const buscarDiscos = useCallback(async () => {
    setDiscos(null);
    const d = await (await api()).discos();
    setDiscos(d);
    const tarjeta = d.find((x) => x.removible && !x.sistema);
    setOrigen((o) => (o && "imagen" in o ? o : tarjeta ? { disco: tarjeta } : null));
  }, []);
  useEffect(() => { if (visible && discos === null) buscarDiscos(); }, [visible]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (salida) api().then((a) => a.espacio_libre(salida)).then(setLibre); }, [salida]);

  const tamOrigen = origen && "disco" in origen ? origen.disco.tam : 0;
  const necesita = tamOrigen * 2;   // la copia de la tarjeta + lo recuperado (en el peor caso)
  const falta = !!(origen && "disco" in origen && libre != null && libre < necesita);
  const listo = !!origen && !!salida && !falta && !activo;
  const esSistema = !!(origen && "disco" in origen && origen.disco.sistema);
  // por qué todavía no se puede empezar, dicho justo encima del botón
  const motivo = activo ? "" : !origen ? "Conecta la tarjeta o elige una copia para poder empezar."
    : esSistema ? "Ahí está Windows: elige la tarjeta de la cámara."
    : !salida ? "Elige dónde guardar las fotos para poder empezar." : falta ? "" : "";
  const nombreOrigen = origen ? ("disco" in origen ? origen.disco.nombre : "la copia elegida") : "";
  const tarjetas = discos?.filter((d) => d.removible && !d.sistema) ?? [];
  const fijos = discos?.filter((d) => !d.removible || d.sistema) ?? [];

  const lanzar = async () => {
    if (!listo || esSistema) return;
    setHalladas([]);
    setInforme(null);
    setCarpetaTrabajo(salida);
    const o = origen && "disco" in origen ? origen.disco : { imagen: (origen as { imagen: string }).imagen };
    const e = await empezar("recuperar", { origen: o, salida, filtro, repetidos, por_fecha: porFecha });
    if (e) setError(e);
  };
  const fotos = halladas.filter((h) => h.clase === "foto").length;
  const videos = halladas.filter((h) => h.clase === "video").length;

  return (
    <div className="seccion">
      <Cabecera s="recuperar" titulo="Rescatar fotos"
        sub="Rescata fotos y videos aunque la tarjeta aparezca dañada o con nombres ilegibles"
        datos={halladas.length ? [[fotos, fotos === 1 ? "foto encontrada" : "fotos encontradas"],
          [videos, videos === 1 ? "video encontrado" : "videos encontrados"]] : []} />
      <div className="trabajo-area">
        {halladas.length ? (
          <Galeria piezas={halladas} />
        ) : (
          <div className={activo ? "vacio buscando" : "vacio"}><div>
            <div className="marco-soltar"><Icono n="tarjeta" t={28} /></div>
            {activo ? <>
              <h3>Buscando…</h3>
              <p>Las fotos y videos aparecerán aquí en cuanto se guarden.</p>
            </> : !origen || esSistema ? <>
              <h3>Conecta la tarjeta de la cámara</h3>
              <p>Primero se copia la tarjeta entera (solo leyendo) y luego se buscan las fotos y videos en la copia, aunque la tarjeta parezca dañada.</p>
            </> : !salida ? <>
              <h3>Solo falta elegir dónde guardar las fotos</h3>
              <p>Elige una carpeta en tu computadora (no en la tarjeta). Ahí quedarán la copia y todo lo rescatado.</p>
              <SelectorCarpeta ruta={salida} cambiar={setSalida} vacio="Elegir carpeta…" />
            </> : <>
              <h3>Todo listo para rescatar {nombreOrigen}</h3>
              <p>Se guardará en {salida}. Puede tardar un rato: puedes dejarlo trabajando.</p>
              <button className="boton principal" disabled={!listo} onClick={lanzar}>Empezar el rescate</button>
            </>}
          </div></div>
        )}
      </div>
      <aside className="inspector">
        <fieldset className="cuerpo" disabled={activo}>
          <Grupo titulo="De dónde">
            <div className="origen" role="radiogroup" aria-label="De dónde">
              {discos === null && <span className="aviso"><span className="giro" />Buscando tarjetas…</span>}
              {[...tarjetas, ...(otros ? fijos : [])].map((d) => (
                <button key={d.numero} role="radio" className="origen-item" disabled={activo || d.sistema}
                  aria-checked={!!origen && "disco" in origen && origen.disco.numero === d.numero}
                  onClick={() => setOrigen({ disco: d })}>
                  <Icono n={d.removible ? "tarjeta" : "disco"} />
                  <span>{d.nombre}<small>{d.sistema ? "Aquí está Windows: no se puede copiar"
                    : `${d.tam_legible} · ${d.removible ? "tarjeta o memoria" : "disco de la computadora"}`}</small></span>
                </button>
              ))}
              {discos && tarjetas.length === 0 && <span className="aviso"><Icono n="info" t={14} />No se ve ninguna tarjeta. Conéctala y pulsa «Volver a buscar».</span>}
              <button role="radio" className="origen-item" aria-checked={!!origen && "imagen" in origen} disabled={activo}
                onClick={async () => { const r = await (await api()).elegir_archivos("imagen_disco", false); if (r[0]) setOrigen({ imagen: r[0] }); }}>
                <Icono n="archivo" />
                <span>{origen && "imagen" in origen ? origen.imagen.split(/[\\/]/).pop() : "Una copia que ya hiciste"}
                  <small>{origen && "imagen" in origen ? "copia de una tarjeta" : "si ya copiaste la tarjeta con SDRevive"}</small></span>
              </button>
            </div>
            <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
              <button className="boton chico" onClick={buscarDiscos} disabled={activo}>
                <Icono n="actualizar" t={14} /> Volver a buscar</button>
              {fijos.length > 0 && <button className="enlace" onClick={() => setOtros(!otros)} disabled={activo}>
                {otros ? "Ocultar otros discos" : "Mostrar otros discos"}</button>}
            </div>
          </Grupo>
          <Grupo titulo="Qué buscar">
            <Segmentado etiqueta="Qué buscar" valor={filtro} cambiar={(v) => !activo && setFiltro(v)}
              opciones={[["todo", "Todo"], ["fotos", "Fotos"], ["videos", "Videos"]]} />
          </Grupo>
          <Grupo titulo="Al terminar">
            <Interruptor titulo="Apartar repetidos" detalle="Las copias iguales van a la carpeta «repetidos»; no se borra nada"
              activo={repetidos} cambiar={setRepetidos} />
            <Interruptor titulo="Ordenar por fecha" detalle="En carpetas por año y mes, según la fecha de la cámara"
              activo={porFecha} cambiar={setPorFecha} />
          </Grupo>
          <Grupo titulo="Guardar en" nota={libre != null && salida ? (
            <span className="mono">libre {tamLegible(libre)}{necesita ? ` · se necesitan ${tamLegible(necesita)}` : ""}</span>) : undefined}>
            <SelectorCarpeta ruta={salida} cambiar={setSalida} vacio="Elegir carpeta…" desactivado={activo} />
            {falta && <div className="aviso mal" role="alert"><Icono n="aviso" t={14} />No cabe: libera espacio o elige otro disco.</div>}
          </Grupo>
        </fieldset>
        <div className="pie">
          <div className="aviso"><Icono n="escudo" t={14} />La tarjeta solo se lee: nunca se modifica ni se borra.</div>
          {motivo && <div className="aviso"><Icono n="info" t={14} />{motivo}</div>}
          <button className="boton principal" disabled={!listo || esSistema} onClick={lanzar}>Empezar el rescate</button>
        </div>
      </aside>
      <footer className="franja">
        <TiraAvance t={trabajo} cancelar={cancelar} reposo={error || "Elige la tarjeta y la carpeta, y pulsa «Empezar el rescate»."}
          reintentar={listo ? lanzar : undefined}
          abrirInforme={informe ? async () => { (await api()).abrir(informe); } : undefined}
          abrirCarpeta={carpetaTrabajo ? async () => { (await api()).abrir(carpetaTrabajo); } : undefined} />
      </footer>
    </div>
  );
}
