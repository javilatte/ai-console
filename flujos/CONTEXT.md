# Flujos

Cada flujo es un `CONTEXT.md` corto: qué se hace, dónde para y qué deja. Los flujos no escriben notas de sesión; lo que dejan va al código, los tests, el glosario, los ADR o el mapa de deuda.

| Flujo | Cuándo | Etapas |
|---|---|---|
| `tarea-de-codigo/` | hay que hacer algo en un proyecto | entender, preguntar y planear, implementar con tests, verificar, comprensión, cerrar |
| `correccion/` | un error que se repite | corregir, verificar |
| `documentacion/` | hay que escribir o actualizar docs | investigar, redactar, revisar texto |

## Una parada del dueño y una deuda
1. **Aprobar el plan** (paso 2). Sin aprobación, no se escribe código.

Entender lo hecho (paso 5) **no es una parada**: se ofrece al terminar, pero la tarea se cierra igual. Lo que el dueño no haya entendido pasa a **deuda de conocimiento** (conceptos `nuevo` en `aprendizaje/mapa/`, visibles en `aprendizaje/deuda.md` y en el árbol de la web) y se salda cuando él quiera.

## Si Optimia es de solo lectura para el agente
Lo que deba escribir en `proyectos/`, `aprendizaje/` o `memoria/` (conceptos de deuda, ficha del proyecto, un ADR) se deja como propuesta en `_propuestas/<nombre>/<ruta final>` (ver `_propuestas/CONTEXT.md`); el dueño la aplica desde la web. El código del proyecto sí se edita en su repo.
