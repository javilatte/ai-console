# Tarea de código

Del «hay que hacer X» al cambio verificado y entendido. Todo pasa en la conversación: **ninguna etapa escribe archivos de notas**. Solo queda rastro en el código y los tests, en `GLOSSARY.md` del repo, en los ADR de `proyectos/<slug>/decisiones/` y en el mapa de deuda (`aprendizaje/mapa/`).

## 1. Entender
- Identifica el proyecto, lee su `PROYECTO.md` y los títulos de `decisiones/`. La ruta del repo está en `_local/rutas.toml`.
- Si el proyecto es `confidencial`, comprueba el motor en `_meta/motores.md`. Si no es válido, para y dilo.
- Reformula la tarea en una frase y di qué no vas a hacer.

## 2. Preguntar y planear (parada)
- Haz las preguntas que cambian el plan, de una en una, cinco como mucho (skill `interrogate`). Usa los términos de `GLOSSARY.md`. Si un término es nuevo o ambiguo, acordadlo y añádelo al glosario.
- Si sale una decisión difícil de explicar después, propón un ADR corto (fecha, decisión, motivo) con `memoria/plantillas/adr.md`.
- Da el plan en la respuesta: unidades verificables, archivos, cómo se prueba cada una, riesgos y conceptos nuevos.
- **No escribas código hasta que el dueño apruebe el plan.** El plan no se guarda en un archivo.

## 3. Implementar con tests
- Solo lo planeado. Los nombres salen del glosario.
- Cada cambio de comportamiento tiene un test que falla sin el cambio.
- Lo que se pueda decir con nombres, estructura, tipos o tests, se dice ahí y no en un comentario ni en un Markdown.

## 4. Verificar y revisar
- Ejecuta los tests, el lint y la compilación que tenga el proyecto. Enseña la salida en la respuesta.
- Si el cambio es grande o toca seguridad, pide una revisión en una sesión limpia (`agentes/reviewer.md`, `agentes/auditor.md`).

## 5. Comprensión (no bloquea)
- Si el nivel de `aprendizaje` no es `off`, resume el cambio en dos o tres frases y haz tres preguntas, una cada vez (skill `in-your-own-words`).
- Cada concepto nuevo va al mapa: `python3 -I _tools/aprendizaje.py add <slug> "<afirmación>" --origen <proyecto> [--estado comprendido|nuevo]`. Lo que no explicó bien queda como `nuevo`: es deuda, no un freno.

## 6. Cerrar
- Propón el commit según `memoria/trabajo/commits.md`. No hagas commit ni push si el dueño no lo pide.
- Si hay PR, el cuerpo sale de `memoria/plantillas/pr.md`. No la fusiones.

## Variantes
- `bug`: en el paso 2, primero reproduce el fallo con un test y busca la causa raíz (`agentes/debugger.md`).
- `chore` pequeño: los pasos 3 y 4 en uno si el dueño lo dice.
