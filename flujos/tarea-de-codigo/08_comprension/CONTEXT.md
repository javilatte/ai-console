# 08 comprension: Comprensión: el dueño explica lo que se hizo

Un trabajo: El dueño explica lo que se hizo. Rol: tutor.

## Inputs
- Working (esta ejecución): `{run}/02-plan.md`
- Working (esta ejecución): `{run}/04-implementacion.md`
- Working (esta ejecución): `{run}/03-respuestas.md`
- Reference: `agentes/tutor.md`
- Reference: `aprendizaje/protocolo.md`
- Reference: `_templates/comprension.md`

No cargues: otras ejecuciones, otros proyectos, el resto de `memoria/`.

## Process
1. Si el nivel es `off`, escribe «saltado por nivel» y termina.
2. Resume el cambio en lenguaje llano (dos o tres frases).
3. Haz tres preguntas: qué hace y por qué; qué pasaría si cambia X; dónde mirar si falla. Una cada vez.
4. Pide al dueño que **lo explique con sus palabras** antes de corregirle (skill `in-your-own-words`).
5. Valora cada respuesta: sólido, parcial o falta. Si hay un «falta», explica un solo paso de razonamiento y vuelve a preguntar.
6. Actualiza el mapa: `python3 -I _tools/aprendizaje.py add <slug> "<afirmación>" --origen <tarea> [--premisas a,b]` para cada concepto nuevo que introdujo el cambio. Los que explicó bien, con `--estado comprendido`; los demás, con `--estado nuevo`: son su deuda.
7. Si dice `saltar`, o no puede ahora, no insistas ni se lo reproches: apunta igualmente esos conceptos como `nuevo`.
8. Termina con `python3 -I _tools/aprendizaje.py debt` para regenerar `aprendizaje/deuda.md`.

## Outputs
- `{run}/08-comprension.md`

## Check
**No bloquea.** Se ofrece siempre. Con dos de las tres respuestas explicadas con sus palabras y sin ayuda, `pass`; si no, `fail`; si dice `saltar`, `saltado`. En los tres casos la tarea puede cerrarse. Lo no entendido queda como concepto `nuevo` en el mapa.
