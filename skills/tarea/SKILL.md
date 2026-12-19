---
name: tarea
description: Use when the owner describes work to do on a code project ("hay que hacer", "implementa", "añade", "arregla", "refactoriza", "mejora X en <proyecto>"). Recognises it as a code task, finds the project and runs the planning flow with the owner before any code is written.
license: MIT
---

# Tarea de código

1. Lee `AGENTS.md` y `CONTEXT.md` en la raíz del workspace (`$OPTIMIA_HOME`; por defecto `~/Documents/Optimia`).
2. Identifica el proyecto. Lee `proyectos/<slug>/PROYECTO.md`. Si no existe, ofrece darlo de alta con la skill `nuevo-proyecto`.
3. Abre `flujos/tarea-de-codigo/CONTEXT.md` y sigue sus pasos en orden, en la conversación. No escribas archivos de notas.
4. **No escribas código** hasta que el dueño apruebe el plan (paso 2).
5. Ofrece la comprensión (paso 5) antes de cerrar, pero no bloquees la tarea si el dueño no quiere o no puede: lo pendiente queda como deuda de conocimiento (`aprendizaje/`).
6. Los commits siguen `memoria/trabajo/commits.md`: sin atribución a una IA.
