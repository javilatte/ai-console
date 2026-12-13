# Tarea de código

Flujo principal. Del «hay que hacer X» al cambio verificado, entendido y cerrado.

| # | Etapa | Rol | Acceso | Parada |
|---|---|---|---|---|
| 01 | `01_triaje/` | el agente principal | leer | el dueño confirma que se ha entendido |
| 02 | `02_plan/` | `planner` | leer | **el dueño aprueba el plan** |
| 03 | `03_briefing/` | `tutor` | leer | el dueño responde (o salta) |
| 04 | `04_implementar/` | `implementer` y `comment-sicko` | editar | el diff solo toca lo planeado |
| 05 | `05_tests/` | `test-writer` | editar | los tests fallan sin el cambio |
| 06 | `06_verificar/` | `verifier` | editar | la evidencia lo demuestra |
| 07 | `07_revision/` | `reviewer` (y `auditor` si toca seguridad) | leer | sin hallazgos graves abiertos |
| 08 | `08_comprension/` | `tutor` | leer | **el dueño lo explica** |
| 09 | `09_cierre/` | `committer`, `pr-writer`, `memoria-de-proyecto` | editar | el dueño decide commit y PR |

## Reglas del flujo
- Cada etapa empieza en una sesión limpia con solo su contrato. El verificador no hereda las excusas del implementador.
- Una etapa que falla vuelve a la anterior que la puede arreglar; no sigue.
- Una tarea de tipo `bug` sustituye la etapa 02 por el rol `debugger` (reproducir, causa raíz, arreglo mínimo) y mantiene el resto.
- Una tarea con clase `chore` pequeña puede unir 05, 06 y 07 en un solo paso si el dueño lo dice.
- Cada etapa escribe su archivo en la carpeta de la ejecución. Si la etapa falla, `check.md` con `fail: <por qué>`.
