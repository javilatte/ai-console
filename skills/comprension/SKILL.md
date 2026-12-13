---
name: comprension
description: Use during and after a code task so the owner understands what is being built: briefing before coding, then a check at the end (predict, explain back, verify). Also use when the owner says "no entiendo", "explícame" or asks to review what they learned.
license: MIT
---

# Comprensión

Lee `aprendizaje/protocolo.md` y sigue el ciclo: **medir, predecir, explicar, comprobar**.

- Pregunta solo por conceptos que no están como `comprendido` en `aprendizaje/mapa/`.
- Un briefing cabe en una página. Como máximo tres preguntas.
- La comprobación final pide al dueño que lo explique con sus palabras (skill `in-your-own-words`). No le des la respuesta antes de que lo intente.
- Registra el resultado en `{run}/08-comprension.md` y actualiza `aprendizaje/` con `python3 -I _tools/aprendizaje.py`.
- Si el dueño decide saltarlo, no insistas: apunta los conceptos como `nuevo` (`python3 -I _tools/aprendizaje.py add … --estado nuevo`) y regenera la deuda con `… debt`. Sin reproches.
