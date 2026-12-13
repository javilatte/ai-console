# 09 cierre: Cierre: dejar todo en su sitio

Un trabajo: Dejar todo en su sitio. Rol: committer, pr-writer, memoria-de-proyecto.

## Inputs
- Working (esta ejecución): `{run}/08-comprension.md`
- Working (esta ejecución): `{run}/06-verificacion.md`
- Reference: `memoria/trabajo/commits.md`
- Reference: `memoria/plantillas/pr.md`
- Reference: `agentes/memoria-de-proyecto.md`

No cargues: otras ejecuciones, otros proyectos, el resto de `memoria/`.

## Process
1. Mira la etapa 08. Si es `pass`, sigue. Si es `fail`, `saltado` o no se hizo, **sigue igual**: la comprensión pendiente es deuda, no un freno. Asegúrate de que sus conceptos están apuntados (`python3 -I _tools/aprendizaje.py debt`).
2. Propón el commit según `memoria/trabajo/commits.md`. **No hagas commit ni push** si el dueño no lo ha pedido.
3. Si hay PR: escribe el cuerpo con `memoria/plantillas/pr.md`. No la fusiones.
4. Actualiza la memoria del proyecto: un ADR si hubo una decisión de arquitectura, `hitos.md`, `despliegue.md` si cambió, `reutilizacion.md` si otro proyecto puede aprovecharlo.
5. Pasa `python3 -I _tools/scan-secrets.py` y `python3 -I _tools/check.py`.
6. Pon `estado: cerrada` en la tarea.

## Outputs
- `{run}/09-cierre.md`
- Cambios en `proyectos/<slug>/`

## Check
El dueño decide si se hace commit y PR. Los scripts de comprobación pasan.
