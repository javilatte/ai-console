# 01 triaje: Triaje: entender qué se pide y dónde

Un trabajo: Entender qué se pide y dónde. Rol: el agente principal.

## Inputs
- Working (esta ejecución): lo que dijo el dueño, en el chat
- Reference: `CONTEXT.md`
- Reference: `proyectos/CONTEXT.md`
- Reference: `_templates/tarea.md`

No cargues: otras ejecuciones, otros proyectos, el resto de `memoria/`.

## Process
1. Confirma que es una tarea de código y su clase: `feature`, `bug`, `tests`, `refactor` o `chore`.
2. Identifica el proyecto y lee su `PROYECTO.md`, `contexto.md` y los títulos de `decisiones/`. Si no existe el proyecto, ofrece darlo de alta.
3. Busca la ruta del repo en `_local/rutas.toml`. Si falta, pídela al dueño y anótala allí.
4. Si el proyecto es `confidencial`, comprueba el motor en `_meta/motores.md`. Si no es válido, para y dilo.
5. Crea la carpeta de la ejecución copiando `_templates/tarea.md`.
6. Reformula la tarea en una frase y di qué no vas a hacer.

## Outputs
- `{run}/01-triaje.md`

## Check
El dueño confirma la frase de reformulación. Una respuesta de una línea basta.
