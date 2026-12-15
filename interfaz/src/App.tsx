import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { flushSync } from "react-dom";
import { api, type Arranque } from "./api";
import { Icono, Resguardo, SECCION_ICONO } from "./componentes";
import Convertir from "./secciones/Convertir";
import Inicio from "./secciones/Inicio";
import Mejorar from "./secciones/Mejorar";
import Recuperar from "./secciones/Recuperar";
import Sonido from "./secciones/Sonido";
import Reparar from "./secciones/Reparar";
import Tarjeta from "./secciones/Tarjeta";

const SECCIONES = [
  { id: "recuperar", nombre: "Recuperar tarjeta", corto: "Recuperar", Comp: Recuperar },
  { id: "reparar", nombre: "Reparar archivos", corto: "Reparar", Comp: Reparar },
  { id: "convertir", nombre: "Convertir", corto: "Convertir", Comp: Convertir },
  { id: "mejorar", nombre: "Mejorar", corto: "Mejorar", Comp: Mejorar },
  { id: "sonido", nombre: "Sonido", corto: "Sonido", Comp: Sonido },
  { id: "tarjeta", nombre: "Cuidar tarjeta", corto: "Cuidar", Comp: Tarjeta },
] as const;
type Id = "inicio" | (typeof SECCIONES)[number]["id"];
const IDS: string[] = ["inicio", ...SECCIONES.map((s) => s.id)];
type Tema = "claro" | "oscuro";
/** Animaciones: «sistema» sigue el ajuste de Windows; «si» y «no» los elige la persona en el riel. */
type Movimiento = "sistema" | "si" | "no";
const MENOS_MOVIMIENTO = "(prefers-reduced-motion: reduce)";

function temaInicial(guardado: unknown): Tema {
  if (guardado === "claro" || guardado === "oscuro") return guardado;
  return matchMedia("(prefers-color-scheme: dark)").matches ? "oscuro" : "claro";
}

export default function App() {
  const [arranque, setArranque] = useState<Arranque | null>(null);
  const [actual, setActual] = useState<Id>(() => {
    const h = location.hash.slice(1);
    return (IDS.includes(h) ? h : "inicio") as Id;
  });
  const [tema, setTema] = useState<Tema>("claro");
  const [movimiento, setMovimiento] = useState<Movimiento>("sistema");
  const [sistemaQuieto, setSistemaQuieto] = useState(() => matchMedia(MENOS_MOVIMIENTO).matches);
  const animar = movimiento === "si" || (movimiento === "sistema" && !sistemaQuieto);
  const [ocupadas, setOcupadas] = useState<Record<string, boolean>>({});
  useEffect(() => {
    api().then((a) => a.arranque()).then((a) => {
      setTema(temaInicial(a.ajustes["tema"]));
      const m = a.ajustes["movimiento"];
      if (m === "si" || m === "no") setMovimiento(m);
      setArranque(a);
    });
    const mq = matchMedia(MENOS_MOVIMIENTO);
    const cambio = () => setSistemaQuieto(mq.matches);
    mq.addEventListener("change", cambio);
    return () => mq.removeEventListener("change", cambio);
  }, []);
  useEffect(() => { document.documentElement.dataset.movimiento = animar ? "completo" : "reducido"; }, [animar]);
  const cambiarMovimiento = () => {
    const m: Movimiento = animar ? "no" : "si";
    setMovimiento(m);
    api().then((a) => a.guardar_ajuste("movimiento", m));
  };
  useEffect(() => {
    document.documentElement.dataset.tema = tema;
    if (arranque) api().then((a) => a.tema_ventana(tema === "oscuro"));
  }, [tema, arranque]);
  useEffect(() => { history.replaceState(null, "", `#${actual}`); }, [actual]);
  useEffect(() => {
    const ir = () => { const h = location.hash.slice(1); if (IDS.includes(h)) setActual(h as Id); };
    window.addEventListener("hashchange", ir);
    return () => window.removeEventListener("hashchange", ir);
  }, []);
  const marcar = useCallback((id: string) => (b: boolean) => setOcupadas((o) => (o[id] === b ? o : { ...o, [id]: b })), []);
  const [marcadores] = useState(() => Object.fromEntries(SECCIONES.map((s) => [s.id, marcar(s.id)])));
  const cambiarTema = (e: { currentTarget: EventTarget }) => {
    const t: Tema = tema === "claro" ? "oscuro" : "claro";
    api().then((a) => a.guardar_ajuste("tema", t));
    // el tema nuevo se abre en círculo desde el botón (si el navegador sabe hacerlo y no se pidió menos movimiento)
    const doc = document as Document & { startViewTransition?: (f: () => void) => unknown };
    if (!doc.startViewTransition || !animar) { setTema(t); return; }
    const r = (e.currentTarget as HTMLElement).getBoundingClientRect();
    const raiz = document.documentElement.style;
    raiz.setProperty("--tema-x", `${r.left + r.width / 2}px`);
    raiz.setProperty("--tema-y", `${r.top + r.height / 2}px`);
    doc.startViewTransition(() => {
      flushSync(() => setTema(t));
      document.documentElement.dataset.tema = t;
    });
  };

  // la ficha del riel se desliza hasta el botón de la sección elegida (vertical u
  // horizontal según el ancho de la ventana)
  const ficha = useRef<HTMLSpanElement>(null);
  useLayoutEffect(() => {
    const colocar = () => {
      const f = ficha.current;
      const b = f?.parentElement?.querySelector<HTMLElement>(`[data-seccion="${actual}"]`);
      if (!f || !b) return;
      f.style.transform = `translate(${b.offsetLeft - f.offsetLeft}px, ${b.offsetTop - f.offsetTop}px)`;
      f.style.width = `${b.offsetWidth}px`;
      f.style.height = `${b.offsetHeight}px`;
    };
    colocar();
    window.addEventListener("resize", colocar);
    return () => window.removeEventListener("resize", colocar);
  }, [actual]);

  const boton = (id: Id, corto: string, nombre: string) => (
    <button key={id} data-seccion={id} data-s={id} aria-current={actual === id ? "page" : undefined}
      aria-label={nombre} title={nombre} onClick={() => setActual(id)}>
      <Icono n={SECCION_ICONO[id]} t={20} />
      <span className="nombre">{corto}</span>
      {ocupadas[id] && <span className="punto" title="Trabajando" />}
    </button>
  );

  return (
    <div className="app">
      <div className="aurora" aria-hidden="true"><i /><i /><i /></div>
      <nav className="riel" aria-label="Secciones" data-s={actual}>
        <div className="marca" title="SDRevive"><img src="./sdrevive.png" alt="SDRevive" width={36} height={36} /></div>
        <span className="ficha" aria-hidden="true" ref={ficha} />
        {boton("inicio", "Inicio", "Inicio")}
        <span className="separador" aria-hidden="true" />
        {SECCIONES.map((s) => boton(s.id, s.corto, s.nombre))}
        <div className="abajo">
          <button className="tema" onClick={cambiarTema} aria-label={tema === "claro" ? "Usar el tema oscuro" : "Usar el tema claro"}
            title={tema === "claro" ? "Tema oscuro" : "Tema claro"}>
            <Icono key={tema} n={tema === "claro" ? "luna" : "sol"} t={18} />
          </button>
          <button className="tema" onClick={cambiarMovimiento} aria-pressed={animar}
            aria-label={animar ? "Quitar las animaciones" : "Activar las animaciones"} title={animar ? "Animaciones: activadas" : "Animaciones: desactivadas"}>
            <Icono key={String(animar)} n={animar ? "chispa" : "quieto"} t={18} />
          </button>
          <span className="escudo" title="Tus originales solo se leen: nunca se modifican ni se borran. Solo «Cuidar tarjeta» escribe en una tarjeta, y solo después de copiarla.">
            <Icono n="escudo" t={16} />
          </span>
        </div>
      </nav>
      {arranque ? <>
        <div style={{ display: actual === "inicio" ? "contents" : "none" }}>
          <Resguardo nombre="Inicio"><Inicio visible={actual === "inicio"} ir={(s) => setActual(s as Id)} ocupadas={ocupadas} /></Resguardo>
        </div>
        {SECCIONES.map(({ id, nombre, Comp }) => (
          <div key={id} data-s={id} style={{ display: actual === id ? "contents" : "none" }}>
            <Resguardo nombre={nombre}><Comp arranque={arranque} visible={actual === id} ocupada={marcadores[id]} /></Resguardo>
          </div>
        ))}
      </> : <div className="vacio"><div><span className="giro" /></div></div>}
    </div>
  );
}
