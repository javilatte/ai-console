---
name: nuevo-proyecto
description: Use when the owner adds a project to Optimia ("nuevo proyecto", "añade este repo"). Creates the project folder with its memory, records the remote of the repo and keeps the local path out of the synced files.
license: MIT
---

# Nuevo proyecto

1. Pregunta lo mínimo: nombre, si es personal o de empresa, dónde está el repo (URL del remoto y ruta local).
2. Ejecuta `bash _tools/nuevo-proyecto.sh <slug>` desde la raíz del workspace. Copia `proyectos/_plantilla/`.
3. Rellena `PROYECTO.md` con lo que sepas. Lo que no sepas queda como `pendiente`; no lo inventes.
4. Añade la ruta local en `_local/rutas.toml`. Esa ruta no se sincroniza.
5. Si es de empresa y confidencial, aplica `_meta/seguridad.md` (apartado «Proyectos de empresa») antes de guardar nada más.
6. Ejecuta `python3 -I _tools/check.py`.
