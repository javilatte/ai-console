# 05 tests: Tests: demostrar el comportamiento pedido

Un trabajo: Demostrar el comportamiento pedido. Rol: test-writer.

## Inputs
- Working (esta ejecución): `{run}/02-plan.md`
- Working (esta ejecución): `{run}/04-implementacion.md`
- Reference: `agentes/test-writer.md`
- Reference: `skills/tdd/SKILL.md`

No cargues: otras ejecuciones, otros proyectos, el resto de `memoria/`.

## Process
1. Descubre el framework y las convenciones de tests del proyecto.
2. Escribe tests del comportamiento observable, incluidos los casos límite y de error.
3. Ejecútalos con el cambio y **sin** el cambio. Deben fallar sin el cambio y pasar con él.
4. Guarda los comandos y las salidas en `{run}/evidencia/`.

## Outputs
- Tests en el repo
- `{run}/05-tests.md`

## Check
Script: el comando de tests falla sin el cambio y pasa con él; ambas salidas están en `evidencia/`.
