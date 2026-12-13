# 02 plan: Plan: decidir juntos qué se hace

Un trabajo: Decidir juntos qué se hace. Rol: planner.

## Inputs
- Working (esta ejecución): `{run}/01-triaje.md`
- Reference: `agentes/planner.md`
- Reference: `memoria/trabajo/codigo.md`
- Reference: `aprendizaje/mapa/CONTEXT.md`

No cargues: otras ejecuciones, otros proyectos, el resto de `memoria/`.

## Process
1. Haz al dueño las preguntas que cambian el plan: cinco como máximo, de una en una (skill `interrogate`).
2. Lee el código relevante sin modificarlo. Busca lo que ya existe y se puede reutilizar.
3. Divide el trabajo en unidades que se puedan verificar una a una. Para cada una: archivos, cambio, cómo se prueba.
4. Calcula el alcance del cambio (skill `blast-radius`) y lista los riesgos.
5. Lista los **conceptos nuevos**: los que el plan usa y no están como `comprendido` en `aprendizaje/mapa/`.
6. Escribe el plan con `estado: borrador` y pídele al dueño que lo apruebe o lo corrija.

## Outputs
- `{run}/02-plan.md` (con `estado: borrador`; pasa a `aprobado` cuando el dueño lo diga)

## Check
**Bloqueante.** El dueño lee el plan y cambia `estado` a `aprobado` (o te lo dice y tú lo cambias). Sin eso, la etapa 04 no empieza.
