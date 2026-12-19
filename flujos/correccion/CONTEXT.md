# Corrección: que un error no vuelva

Cuando el dueño dice «no vuelvas a…», la respuesta no es una regla más escrita: es una comprobación que falla si el error vuelve.

## Inputs
- Working (esta ejecución): lo que dijo el dueño y el commit o el archivo donde ocurrió
- Reference: `agentes/corrector.md`
- Reference: `skills/correct/SKILL.md`
- Reference: `memoria/principios/encode-lessons-in-structure/SKILL.md`

## Process
1. Sigue la skill `correct`, limitada al error descrito. Jerarquía: arquitectura, tipos, lint con un mensaje que nombre el arreglo, test, documentación.
2. **Demuestra que la comprobación falla con el error real**: reintrodúcelo, o usa el commit donde ocurrió. Guarda el comando y su salida.
3. Mantén una tabla «regla, qué la hace cumplir» en el `AGENTS.md` o `CLAUDE.md` del repo.
4. Termina con una línea `NIVEL: arquitectura | tipos | lint | test | docs`.
5. Verifica como en el paso 4 de `flujos/tarea-de-codigo/CONTEXT.md`.

## Outputs
- La comprobación en el repo. El nivel y la prueba de que falla van en la respuesta y en el mensaje del commit.

## Check
Script: la comprobación falla sobre el error real y pasa sobre el código corregido. Sin esa salida, la corrección no vale.
