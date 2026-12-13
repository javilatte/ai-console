# Entrada: qué me piden y a dónde voy

Primer filtro. Decide el flujo y deja que ese flujo cargue lo demás; no leas más de lo que pida.

## Reconocer la petición
| Si el dueño dice algo como… | Es | Voy a |
|---|---|---|
| «hay que hacer», «implementa», «añade», «arregla», «refactoriza», «mejora» sobre un proyecto | tarea de código | `flujos/tarea-de-codigo/CONTEXT.md` |
| «no vuelvas a…», «siempre…», «nunca…» sobre un error que se repite | corrección | `flujos/correccion/CONTEXT.md` |
| «documenta», «escribe el README», «redacta la guía» | documentación | `flujos/documentacion/CONTEXT.md` |
| «simplifica este texto», «hazlo más claro», «STE» | texto | skill `simplificar-texto` y `memoria/escritura/ste.md` |
| «no entiendo», «explícame», «quiero aprender», «repasemos» | aprendizaje | `aprendizaje/CONTEXT.md` |
| «nuevo proyecto», «añade este repo» | alta de proyecto | skill `nuevo-proyecto` |
| «recuerda que…», «a partir de ahora…» | memoria | `memoria/CONTEXT.md` (propón el cambio en `_propuestas/`) |

Si encaja en dos filas o en ninguna, haz una sola pregunta corta antes de seguir.

## Reglas del triaje
- Si nombran un proyecto, empieza por `proyectos/<slug>/PROYECTO.md`. Si no lo hay, ofrece darlo de alta.
- Si el proyecto es `confidencial`, comprueba el motor: `_meta/motores.md`.
- Una tarea de código nunca salta la aprobación del plan.
