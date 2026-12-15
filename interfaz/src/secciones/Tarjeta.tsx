import { useCallback, useEffect, useState } from "react";
import { api, type Arranque, type Disco } from "../api";
import { Cabecera, Dialogo, Grupo, Icono, Opciones, Segmentado, TiraAvance, useTrabajo, type Opcion } from "../componentes";

type Accion = "diagnosticar" | "probar" | "corregir" | "solo_lectura" | "formatear";
type Informe = Record<string, unknown> & { accion: Accion };

// primero lo que no borra; lo que borra todo va aparte, en rojo
const ACCIONES: Opcion<Accion>[] = [
  { valor: "diagnosticar", titulo: "Revisar", detalle: "Solo lee. Dice qué le pasa.", dato: "no borra" },
  { valor: "corregir", titulo: "Corregir errores", detalle: "Arregla el índice sin formatear.", dato: "escribe", tono: "aviso" },
  { valor: "solo_lectura", titulo: "Quitar solo lectura", detalle: "Cuando no deja grabar ni borrar.", dato: "escribe", tono: "aviso" },
  { valor: "probar", titulo: "Prueba de escritura", detalle: "Ve si es falsa, si ya no graba o si es lenta para video. Al final la formatea.", dato: "borra todo", tono: "mal" },
  { valor: "formatear", titulo: "Formatear bien", detalle: "Como sale de fábrica.", dato: "borra todo", tono: "mal" },
];
const BORRAN = new Set<Accion>(["probar", "formatear"]);

const VER_COPIA = " Para ver tus fotos después, abre esa copia en «Rescatar fotos».";
const CONFIRMAR: Record<Exclude<Accion, "diagnosticar">, string> = {
  probar: "La prueba BORRA TODO lo que hay en la tarjeta y la deja formateada. Lo que tenía queda en la copia elegida." + VER_COPIA,
  corregir: "Se corrigen los errores del índice escribiendo en la tarjeta. Lo que tenía queda en la copia elegida." + VER_COPIA,
  solo_lectura: "Se quita el bloqueo de solo lectura de Windows. Lo que tenía queda en la copia elegida." + VER_COPIA,
  formatear: "El formato BORRA TODO lo que hay en la tarjeta. Lo que tenía queda en la copia elegida." + VER_COPIA,
};

const gb = (b: number) => `${(b / 1000 ** 3).toFixed(1)} GB`;
const ESTADO: Record<string, [string, string]> = {
  sana: ["Sana", "ok"], lenta: ["Lenta para video", "aviso"], falsa: ["Falsa", "mal"], "dañada": ["Dañada", "mal"],
};

function legible(n: number): string {
  for (const [u, t] of [["GB", 1e9], ["MB", 1e6], ["KB", 1e3]] as const)
    if (n >= t) return `${(n / t).toFixed(1).replace(/\.0$/, "")} ${u}`;
  return `${n} bytes`;
}

export default function Tarjeta({ arranque, visible, ocupada }:
  { arranque: Arranque; visible: boolean; ocupada: (b: boolean) => void }) {
  const [discos, setDiscos] = useState<Disco[] | null>(null);
  const [disco, setDisco] = useState<Disco | null>(null);
  const [copia, setCopia] = useState("");
  const [accion, setAccion] = useState<Accion>("diagnosticar");
  const [completa, setCompleta] = useState<"si" | "no">("si");
  const [confirmar, setConfirmar] = useState(false);
  const [sinLeer, setSinLeer] = useState(0);        // bytes de la tarjeta que la copia no pudo leer
  const [informe, setInforme] = useState<Informe | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [pedida, setPedida] = useState<Accion>("diagnosticar");
  const { trabajo, activo, empezar, cancelar } = useTrabajo((e) => {
    if (e.tipo === "fin" && e.valor && typeof e.valor === "object") setInforme({ ...(e.valor as object), accion: pedida } as Informe);
  });
  useEffect(() => ocupada(activo), [activo, ocupada]);

  const buscar = useCallback(async () => {
    setDiscos(null);
    const d = (await (await api()).discos()).filter((x) => x.removible && !x.sistema);
    setDiscos(d);
    setDisco((o) => d.find((x) => x.numero === o?.numero && x.tam === o?.tam) ?? d[0] ?? null);
  }, []);
  useEffect(() => { if (visible && discos === null) buscar(); }, [visible]); // eslint-disable-line react-hooks/exhaustive-deps
  // la copia que dejó «Rescatar fotos» se propone sola (se comprueba antes de escribir que sea de esta tarjeta)
  useEffect(() => {
    const carpeta = String(arranque.ajustes["recuperar/salida"] ?? "");
    if (visible && !copia && carpeta) api().then((a) => a.copia_sugerida(carpeta)).then((r) => r && setCopia(r));
  }, [visible]); // eslint-disable-line react-hooks/exhaustive-deps

  const escribe = accion !== "diagnosticar";
  const listo = !!disco && !activo && (!escribe || !!copia);
  const lanzar = async () => {
    setConfirmar(false);
    setInforme(null);
    setPedida(accion);
    const e = await empezar("tarjeta", { accion, origen: disco, copia: copia || null, completa: completa === "si",
      aceptar_huecos: sinLeer > 0 });
    setError(e);
  };

  return (
    <div className="seccion">
      <Cabecera s="tarjeta" titulo="Revisar tarjeta" sub="Revisa por qué falla una tarjeta o memoria y déjala lista para volver a usarla" />
      <div className="trabajo-area">
        {informe ? <VerInforme i={informe} /> : (
          <div className={activo ? "vacio buscando" : "vacio"}><div>
            <div className="marco-soltar"><Icono n="tarjeta" t={28} /></div>
            <h3>{activo ? "Trabajando con la tarjeta…" : "¿La cámara dice que no puede grabar en la tarjeta?"}</h3>
            <p>{activo ? "No la desconectes hasta que termine."
              : "Primero rescata lo que tenga en «Rescatar fotos»: esa copia es la que se pide aquí antes de escribir en ella. «Revisar» solo lee y se puede usar siempre."}</p>
          </div></div>
        )}
      </div>
      <aside className="inspector">
        <fieldset className="cuerpo" disabled={activo}>
          <Grupo titulo="Tarjeta o memoria">
            <div className="origen" role="radiogroup" aria-label="Tarjeta o memoria">
              {discos === null && <span className="aviso"><span className="giro" />Buscando…</span>}
              {discos?.map((d) => (
                <button key={d.numero} role="radio" className="origen-item" aria-checked={disco?.numero === d.numero}
                  onClick={() => setDisco(d)}>
                  <Icono n="tarjeta" />
                  <span>{d.nombre}{d.letras.length ? ` (${d.letras.join(" ")})` : ""}<small>{d.tam_legible}</small></span>
                </button>
              ))}
              {discos?.length === 0 && <span className="aviso"><Icono n="info" t={14} />No se ve ninguna tarjeta ni memoria USB.</span>}
            </div>
            <button className="boton chico" style={{ justifySelf: "start" }} onClick={buscar} disabled={activo}>
              <Icono n="actualizar" t={14} /> Volver a buscar</button>
          </Grupo>
          <Grupo titulo="Qué hacer">
            <Opciones etiqueta="Qué hacer" valor={accion} cambiar={setAccion} opciones={ACCIONES.filter((a) => !BORRAN.has(a.valor))} />
            <span className="etiqueta-campo peligro"><Icono n="aviso" t={13} /> Estas borran todo lo de la tarjeta:</span>
            <Opciones etiqueta="Opciones que borran todo" valor={accion} cambiar={setAccion} opciones={ACCIONES.filter((a) => BORRAN.has(a.valor))} />
            {accion === "probar" && (
              <Segmentado etiqueta="Qué tanto probar" valor={completa} cambiar={setCompleta}
                opciones={[["si", "Completa"], ["no", "Rápida (muestra)"]]} />
            )}
          </Grupo>
          <Grupo titulo="Copia de esta tarjeta" nota={escribe ? "Se comprueba que la copia esté terminada y sea de esta tarjeta antes de escribir en ella." : "Opcional al revisar: dice qué partes no se pudieron leer."}>
            <button className="carpeta" title={copia || undefined} aria-label={copia ? `Copia: ${copia}. Pulsa para cambiarla` : "Elegir la copia de la tarjeta"}
              onClick={async () => {
                const r = await (await api()).elegir_archivos("imagen_disco", false);
                if (r[0]) setCopia(r[0]);
              }}>
              {copia ? <span>{copia.split(/[\\/]/).pop()}</span> : <span className="vacia">La copia que hizo «Rescatar fotos» (imagen_disco.img)</span>}
              <span className="ico"><Icono n="archivo" t={16} /></span>
            </button>
          </Grupo>
        </fieldset>
        <div className="pie">
          {escribe && !copia && <div className="aviso"><Icono n="info" t={14} />Para escribir en la tarjeta, primero elige su copia.</div>}
          {escribe
            ? <div className="aviso mal"><Icono n="aviso" t={14} />{BORRAN.has(accion) ? "Esto borra todo lo de la tarjeta." : "Esto escribe en la tarjeta."} Solo con la copia hecha.</div>
            : <div className="aviso"><Icono n="escudo" t={14} />Revisar solo lee: no cambia nada.</div>}
          <button className={`boton principal${escribe ? " peligro" : ""}`} disabled={!listo}
            onClick={async () => {
              if (!escribe) return lanzar();
              setSinLeer((await (await api()).copia_sin_leer(copia)) ?? 0);
              setConfirmar(true);
            }}>
            {ACCIONES.find((a) => a.valor === accion)!.titulo}</button>
        </div>
      </aside>
      <footer className="franja">
        <TiraAvance t={trabajo} cancelar={cancelar} reposo={error || (escribe && !copia
          ? "Elige la copia de esta tarjeta para poder escribir en ella."
          : "Elige la tarjeta y qué hacer.")} />
      </footer>
      {confirmar && escribe && disco && (
        <Dialogo titulo={`¿${ACCIONES.find((a) => a.valor === accion)!.titulo} en ${disco.nombre} (${disco.tam_legible})?`}
          texto={CONFIRMAR[accion]} cerrar={() => setConfirmar(false)} cerrarTexto="No, cancelar"
          acciones={<button className="boton principal peligro" onClick={lanzar}>
            {sinLeer > 0 ? `Sí, aunque falten ${legible(sinLeer)}`
              : BORRAN.has(accion) ? `Sí, borrar todo en ${disco.nombre}` : "Sí, escribir en la tarjeta"}</button>}>
          {sinLeer > 0 && (
            <p className="aviso-fuerte"><Icono n="aviso" t={16} /><span>A la copia le faltan <b>{legible(sinLeer)}</b> que
              no se pudieron leer de la tarjeta. Después de esto ya no se podrán intentar con otro lector: si te
              importan, prueba antes a copiarla otra vez en «Rescatar fotos» con otro lector.</span></p>
          )}
        </Dialogo>
      )}
    </div>
  );
}

function VerInforme({ i }: { i: Informe }) {
  if (i.accion === "diagnosticar") {
    const fs = (i.sistema_archivos ?? {}) as { tipo?: string | null; sucio?: boolean; fats_distintas?: number };
    const filas: [string, string, boolean][] = [
      ["Solo lectura", i.solo_lectura ? "Sí" : "No", !!i.solo_lectura],
      ["Formato", fs.tipo ?? "No se reconoce", !fs.tipo],
      ["Quedó a medio escribir", fs.sucio ? "Sí" : "No", !!fs.sucio],
      ["Índice de la tarjeta", fs.fats_distintas ? "Dañado" : "Bien", !!fs.fats_distintas],
      ["Velocidad de lectura", i.lectura_mb_s != null ? `${i.lectura_mb_s} MB/s` : "Falla", i.lectura_mb_s == null],
      ["Partes que no se pudieron leer", i.bytes_ilegibles == null ? "Sin copia"
        : Number(i.bytes_ilegibles) ? `${(Number(i.bytes_ilegibles) / 1024 ** 2).toFixed(1)} MB` : "Ninguna", !!i.bytes_ilegibles],
    ];
    return (
      <div className="informe">
        <h2>Revisión (solo lectura)</h2>
        <dl>{filas.map(([k, v, mal]) => <div key={k} className={mal ? "mal" : ""}><dt>{k}</dt>
          <dd className="mono">{mal && <><Icono n="aviso" t={14} /><span className="solo-lector">problema: </span></>}{v}</dd></div>)}</dl>
        <ul>{(i.consejos as string[]).map((c, k) => <li key={k}>{c}</li>)}</ul>
      </div>
    );
  }
  if (i.accion === "probar") {
    const [nombre, tono] = ESTADO[String(i.estado)] ?? [String(i.estado), ""];
    return (
      <div className="informe">
        <h2>Prueba de escritura <span className={`sello ${tono}`}>{nombre}</span></h2>
        <dl>
          <div><dt>Dice medir</dt><dd className="mono">{gb(Number(i.tam))}</dd></div>
          <div className={Number(i.capacidad_real) < Number(i.tam) ? "mal" : ""}><dt>Guarda bien</dt><dd className="mono">{gb(Number(i.capacidad_real))}</dd></div>
          <div className={i.malos ? "mal" : ""}><dt>MB que fallan</dt><dd className="mono">{String(i.malos)} de {String(i.probados)}</dd></div>
          <div><dt>Escritura</dt><dd className="mono">{String(i.escritura_minima_mb_s ?? i.escritura_mb_s ?? "—")} MB/s</dd></div>
          <div><dt>Lectura</dt><dd className="mono">{String(i.lectura_mb_s ?? "—")} MB/s</dd></div>
        </dl>
        <ul>{(i.textos as string[]).map((c, k) => <li key={k}>{c}</li>)}</ul>
      </div>
    );
  }
  return (
    <div className="informe">
      <h2>{ACCIONES.find((a) => a.valor === i.accion)?.titulo}</h2>
      <ul><li>{String(i.texto ?? "Listo.")}</li></ul>
    </div>
  );
}
