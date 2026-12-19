# Qué pasa con la web de Faradia

La propuesta del dueño: que Optimia use directamente Claude **en vez de lanzar el servidor web** que se había diseñado.

## Qué se traslada
| En Faradia | Aquí |
|---|---|
| Agentes (`server/agents/catalog.js`) | `agentes/*.md` |
| Etapas y tipos de tarea (`taskStages.js`) | `flujos/*/` |
| Skills (`vendor/skills`, `frontend-craft`) | `skills/` |
| Principios de pstack | `memoria/principios/` |
| Instrucciones por defecto (commits, sin firmas) | `memoria/trabajo/` |
| Corrección (pstack) | `flujos/correccion/` |
| Evidencias de verificación | paso 4 de `flujos/tarea-de-codigo/` (salida en la respuesta) |
| Sincronización cifrada de la configuración | `_meta/sincronizacion.md` (idea de la envoltura reutilizable) |

## Qué se pierde sin servidor
- Las tarjetas y el flujo visual de tareas.
- La salida en directo de cada agente.
- El visor de evidencias con miniaturas.
- Las notificaciones al terminar una etapa.
- El editor de agentes en Ajustes.
Todo eso son archivos aquí; se leen y se editan a mano.

## Qué se gana
- Nada que arrancar, ni puerto, ni dependencias.
- Funciona con cualquier IA y con un modelo local.
- El estado y el historial son archivos con Git.
- El aprendizaje y los proyectos son parte del mismo sistema.

## Recomendación
1. **Ahora:** usa Claude sobre esta carpeta. Prueba el flujo con una tarea real de mora o de Faradia.
2. **Después, si lo echas de menos:** Faradia se queda como un **visor opcional** que lee esta carpeta (tarjetas, evidencias, mapa de aprendizaje), sin ser imprescindible. El servidor deja de ser la fuente de verdad.
3. No tires el código de Faradia: lo que tiene de bueno (evidencias deterministas, correcciones) pasa a scripts de `_tools/`.

## Decisión (el dueño)
La web deja de ser una plataforma para lanzar agentes y pasa a ser **un editor de esta carpeta**: `_web/` (ver `_web/CONTEXT.md`). Vive dentro de la carpeta, sin dependencias, y viaja con la sincronización. El código del servidor de Faradia (repo `optimia`) no se ha tocado: queda como estaba hasta que el dueño decida archivarlo.
