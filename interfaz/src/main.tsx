import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import App from "./App";
import "./estilos.css";

// Lo que la política de contenido (CSP) bloquee queda anotado: una prueba comprueba que, con la
// app funcionando normalmente, no se bloquea nada (si algo legítimo choca con ella, se nota).
const bloqueos: string[] = [];
(window as unknown as { __bloqueos: string[] }).__bloqueos = bloqueos;
document.addEventListener("securitypolicyviolation", (e) => {
  bloqueos.push(`${e.violatedDirective} ${e.blockedURI}`);
  console.warn("Bloqueado por la política de contenido:", e.violatedDirective, e.blockedURI);
});

createRoot(document.getElementById("raiz")!).render(<StrictMode><App /></StrictMode>);
