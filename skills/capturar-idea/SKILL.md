---
name: capturar-idea
description: Saves an idea the owner dictates, through the sync client. Only when the owner invokes it; never on a guess.
disable-model-invocation: true
license: MIT
---

# Capturar idea

1. Resume la idea con sus palabras: un título corto y de dos a cinco frases. Enséñasela y espera su visto bueno.
2. Si es de un proyecto, usa su slug de `proyectos/`. Si no está claro, pregunta; no lo adivines.
3. Guárdala: `python3 -I cliente.py idea add --titulo "…" --texto "…" [--proyecto <slug>]`.
4. Di qué ha pasado, con la salida del cliente:
   - Equipo propio: queda en `ideas/` como «nueva», o el cliente pregunta de quién es un proyecto nuevo.
   - Equipo de empresa con proyecto: se queda en este equipo y no sube.
   - Equipo de empresa sin proyecto: queda como candidata. Solo cruza si el dueño la aprueba él mismo con `cliente.py approve`. Nunca ejecutes approve tú.
5. Nunca metas en una idea secretos, datos de clientes ni detalle interno de la empresa.
