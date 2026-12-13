# Flujos

Cada flujo es una secuencia de etapas. Cada etapa tiene su carpeta con un `CONTEXT.md`: entradas exactas, qué hace, qué produce y cómo se comprueba. Una etapa carga solo su contrato, sus referencias y sus entradas, no todo el workspace (unos 8.000 tokens como mucho).

| Flujo | Cuándo | Etapas |
|---|---|---|
| `tarea-de-codigo/` | hay que hacer algo en un proyecto | triaje, plan, briefing, implementar, tests, verificar, revisión, comprensión, cierre |
| `correccion/` | un error que se repite | corregir, verificar |
| `documentacion/` | hay que escribir o actualizar docs | investigar, redactar, revisar texto |

## Dónde viven las ejecuciones
Una ejecución es una carpeta `proyectos/<slug>/tareas/<AAAA-MM-DD>-<tarea>/` copiada de `_templates/tarea.md`. Ahí van los archivos de cada etapa (`01-triaje.md`, `02-plan.md`…). El estado de una tarea se lee de lo que existe en esa carpeta.

## Cómo se ejecutan las etapas
- **Con Claude Code:** `python3 -I _tools/render-agents.py --target claude` crea los subagentes. Cada etapa se lanza como su subagente, en una sesión limpia.
- **Con otro motor o uno local:** la misma IA recorre las etapas una a una. Antes de cada una lee su contrato y el rol. Por eso cada contrato es corto.

## Una parada del dueño y una deuda
1. **Aprobar el plan** (etapa 02). Sin «aprobado», no se escribe código.

Entender lo hecho (etapa 08) **no es una parada**: se ofrece al terminar, pero la tarea se cierra igual. Lo que el dueño no haya entendido pasa a **deuda de conocimiento** (conceptos `nuevo` en `aprendizaje/mapa/`, visibles en `aprendizaje/deuda.md` y en el árbol de la web) y se salda cuando él quiera.

## Desde la web (consolas)
La consola ve Optimia en solo lectura. Lo que una etapa deba escribir en `proyectos/`, `aprendizaje/` o `memoria/` (ficha de la tarea, conceptos de deuda, ficha del proyecto) se deja como propuesta en `_propuestas/<nombre>/<ruta final>` (ver `_propuestas/CONTEXT.md`); el código del proyecto sí se edita en su carpeta.
