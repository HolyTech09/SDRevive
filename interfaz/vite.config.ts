import { rmSync } from "node:fs";
import { resolve } from "node:path";
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

const SALIDA = resolve(__dirname, "../recuperador/web/estatico");

// Política de contenido de la app compilada: solo sus propios archivos, imágenes data: (las
// miniaturas que manda Python) y ninguna conexión, marco, formulario ni plugin. Aunque se colara
// código en la interfaz, no podría cargar nada de fuera ni mandar nada a ningún sitio.
// Los estilos en línea sí se dejan: pywebview mete los suyos (sin esto, la ventana no deja
// desactivar la selección de texto) y un estilo no puede conectarse a nada con lo demás cerrado.
// En `npm run dev` no va (Vite necesita su script en línea y su conexión de recarga).
const CSP = [
  "default-src 'self'", "script-src 'self'", "style-src 'self' 'unsafe-inline'", "img-src 'self' data: blob:",
  "media-src 'self' data: blob:", "font-src 'self' data:", "connect-src 'none'", "object-src 'none'",
  "frame-src 'none'", "worker-src 'none'", "base-uri 'none'", "form-action 'none'",
].join("; ");

// La compilación va directo a la carpeta que sirve la ventana de Python.
// public/muestra solo alimenta al simulado de `npm run dev`: no va en la app.
export default defineConfig({
  plugins: [react(), {
    name: "politica-de-contenido", apply: "build",
    transformIndexHtml: (html) => html.replace("<head>", `<head>\n    <meta http-equiv="Content-Security-Policy" content="${CSP}" />`),
  }, { name: "sin-muestras", apply: "build", closeBundle() { rmSync(resolve(SALIDA, "muestra"), { recursive: true, force: true }); } }],
  base: "./",
  build: { outDir: SALIDA, emptyOutDir: true, assetsInlineLimit: 0 },
  server: { port: 5173, strictPort: true },
});
