import { Fragment, useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { flushSync } from "react-dom";
import { api, escuchar, type Arranque } from "./api";
import { Dialogo, Icono, Interruptor, Resguardo, SECCION_ICONO, Segmentado } from "./componentes";
import Convertir from "./secciones/Convertir";
import Inicio from "./secciones/Inicio";
import Mejorar from "./secciones/Mejorar";
import Recuperar from "./secciones/Recuperar";
import Sonido from "./secciones/Sonido";
import Reparar from "./secciones/Reparar";
import Tarjeta from "./secciones/Tarjeta";

// en el riel van en tres grupos: rescatar | arreglar y transformar archivos | la tarjeta misma
const SECCIONES = [
  { id: "recuperar", nombre: "Rescatar fotos", corto: "Rescatar", Comp: Recuperar },
  { id: "reparar", nombre: "Reparar archivos", corto: "Reparar", Comp: Reparar },
  { id: "mejorar", nombre: "Mejorar", corto: "Mejorar", Comp: Mejorar },
  { id: "convertir", nombre: "Convertir", corto: "Convertir", Comp: Convertir },
  { id: "sonido", nombre: "Sonido", corto: "Sonido", Comp: Sonido },
  { id: "tarjeta", nombre: "Revisar tarjeta", corto: "Tarjeta", Comp: Tarjeta },
] as const;
const SEPARAR_ANTES = new Set(["reparar", "tarjeta"]);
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
  const [letraGrande, setLetraGrande] = useState(false);
  const [ventana, setVentana] = useState<"" | "ajustes" | "promesa" | "cerrar">("");
  const [tarda, setTarda] = useState(false);
  const [sistemaQuieto, setSistemaQuieto] = useState(() => matchMedia(MENOS_MOVIMIENTO).matches);
  const animar = movimiento === "si" || (movimiento === "sistema" && !sistemaQuieto);
  const [ocupadas, setOcupadas] = useState<Record<string, boolean>>({});
  useEffect(() => {
    api().then((a) => a.arranque()).then((a) => {
      setTema(temaInicial(a.ajustes["tema"]));
      const m = a.ajustes["movimiento"];
      if (m === "si" || m === "no") setMovimiento(m);
      setLetraGrande(a.ajustes["letra"] === "grande");
      setArranque(a);
    });
    const reloj = setTimeout(() => setTarda(true), 15000);
    const fuera = escuchar((e) => { if (e.tipo === "cerrar") setVentana("cerrar"); });
    const mq = matchMedia(MENOS_MOVIMIENTO);
    const cambio = () => setSistemaQuieto(mq.matches);
    mq.addEventListener("change", cambio);
    return () => { mq.removeEventListener("change", cambio); clearTimeout(reloj); fuera(); };
  }, []);
  useEffect(() => { document.documentElement.dataset.letra = letraGrande ? "grande" : "normal"; }, [letraGrande]);
  const cambiarLetra = (g: boolean) => { setLetraGrande(g); api().then((a) => a.guardar_ajuste("letra", g ? "grande" : "normal")); };
  useEffect(() => { document.documentElement.dataset.movimiento = animar ? "completo" : "reducido"; }, [animar]);
  const cambiarMovimiento = (si: boolean) => {
    const m: Movimiento = si ? "si" : "no";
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
  const cambiarTema = (t: Tema, desde?: Element | null) => {
    if (t === tema) return;
    api().then((a) => a.guardar_ajuste("tema", t));
    // el tema nuevo se abre en círculo desde el botón (si el navegador sabe hacerlo y no se pidió menos movimiento)
    const doc = document as Document & { startViewTransition?: (f: () => void) => unknown };
    if (!doc.startViewTransition || !animar) { setTema(t); return; }
    const r = desde?.getBoundingClientRect() ?? new DOMRect(innerWidth / 2, innerHeight / 2, 0, 0);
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
      aria-label={`${nombre}${ocupadas[id] ? " (trabajando)" : ""}`} title={nombre} onClick={() => setActual(id)}>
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
        {SECCIONES.map((s) => <Fragment key={s.id}>
          {SEPARAR_ANTES.has(s.id) && <span className="separador" aria-hidden="true" />}
          {boton(s.id, s.corto, s.nombre)}
        </Fragment>)}
        <div className="abajo">
          <button className="tema" onClick={() => setVentana("ajustes")} aria-label="Ajustes: tema, animaciones y tamaño de letra" title="Ajustes">
            <Icono n="ajustes" t={19} />
          </button>
          <button className="tema escudo" onClick={() => setVentana("promesa")} aria-label="Tus originales están a salvo" title="Tus originales están a salvo">
            <Icono n="escudo" t={17} />
          </button>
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
      </> : <div className="vacio"><div><span className="giro" />
        <b>Abriendo SDRevive…</b>
        {tarda && <p>SDRevive no terminó de abrir. Ciérralo y vuelve a abrirlo; si pasa otra vez, reinicia la computadora.</p>}
      </div></div>}
      {ventana === "ajustes" && <Dialogo titulo="Ajustes" cerrar={() => setVentana("")}>
        <div className="ajustes">
          <div className="grupo"><h2>Tema</h2>
            <Segmentado etiqueta="Tema" valor={tema} opciones={[["claro", "Claro"], ["oscuro", "Oscuro"]]}
              cambiar={(t) => cambiarTema(t, document.activeElement)} /></div>
          <Interruptor activo={animar} cambiar={cambiarMovimiento} titulo="Animaciones"
            detalle="Movimientos suaves al cambiar de sección y al terminar un trabajo. Apágalas si te marean." />
          <Interruptor activo={letraGrande} cambiar={cambiarLetra} titulo="Letra grande"
            detalle="Agranda todo. También puedes usar Ctrl y la rueda del ratón." />
        </div>
      </Dialogo>}
      {ventana === "promesa" && <Dialogo titulo="Tus originales están a salvo" cerrar={() => setVentana("")} cerrarTexto="Entendido"
        texto={"SDRevive solo lee tu tarjeta y tus archivos: nunca los cambia ni los borra. Todo lo que rescata, repara o mejora lo guarda aparte, en la carpeta que tú eliges.\n\nLa única excepción es «Revisar tarjeta», que puede escribir en la tarjeta solo después de copiarla entera y de que tú lo confirmes.\n\nNada sale de tu computadora: la app no usa internet."} />}
      {ventana === "cerrar" && <Dialogo titulo="¿Cerrar SDRevive?" cerrar={() => setVentana("")} cerrarTexto="Seguir trabajando"
        texto={ocupadas["tarjeta"]
          ? "Se está trabajando en la tarjeta. Si cierras ahora, se detiene a medias y la tarjeta podría quedar sin servir hasta formatearla otra vez."
          : "Hay un trabajo en curso. Si cierras ahora, se detiene; lo que ya terminó se queda guardado."}
        acciones={<button className="boton peligro" onClick={() => api().then((a) => a.cerrar_ventana())}>Cerrar y detener</button>} />}
    </div>
  );
}
