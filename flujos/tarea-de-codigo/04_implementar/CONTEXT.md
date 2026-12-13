# 04 implementar: Implementar: aplicar el plan aprobado

Un trabajo: Aplicar el plan aprobado. Rol: implementer.

## Inputs
- Working (esta ejecución): `{run}/02-plan.md`
- Reference: `agentes/implementer.md`
- Reference: `memoria/trabajo/codigo.md`
- Reference: `memoria/trabajo/ramas-y-prs.md`
- Reference: `agentes/_externos/comment-sicko.md`

No cargues: otras ejecuciones, otros proyectos, el resto de `memoria/`.

## Process
1. Comprueba que el plan está `aprobado`. Si no, para.
2. Trabaja en una rama (o worktree) que sale de `main`.
3. Aplica una unidad cada vez. No añadas nada que no esté en el plan.
4. Si un paso del plan es incorrecto, para, dilo y propón la corrección. No lo cambies en silencio.
5. Al terminar, pasa el agente `comment-sicko` sobre el diff para quitar comentarios que justifican apaños.
6. Escribe un resumen: archivos tocados y desviaciones del plan.

## Outputs
- Cambios en la rama del repo
- `{run}/04-implementacion.md`

## Check
Script o agente: la lista de archivos del diff (`git diff --name-only main`) coincide con la del plan, o cada diferencia está explicada en el resumen.
