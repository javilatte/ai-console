# Glosario

Los términos que usamos igual el dueño y el agente. En el código, el nombre de la derecha.

| Término | Qué es | En el código |
|---|---|---|
| producto | Este repo: flujos, agentes, skills, plantillas, herramientas y la web. | `PRODUCT` (`_web/layers.py`) |
| carpeta del dueño | La carpeta Markdown con su forma de trabajar, sus proyectos y su aprendizaje. Es la fuente de verdad y se sincroniza con Git. Si tiene un archivo con el mismo nombre que uno del producto, gana el suyo. | `ROOT`, `AICONSOLE_HOME` |
| portal | La parte expuesta de la web: login y página. No guarda archivos. | `--role portal` |
| ejecutor | El proceso del ordenador de casa que guarda la carpeta y atiende al portal, solo con una lista cerrada de rutas. | `runner`, `EDITOR_ROUTES` |
| enlace | La conexión firmada (HMAC) que el ejecutor abre hacia el portal. | `link.py` |
| propuesta | Un cambio que un agente deja en `_propuestas/` para que el dueño lo aplique. | `proposals` |
| concepto | Una idea que el dueño debe entender, en `aprendizaje/mapa/`. Estados: `nuevo`, `visto`, `comprendido`, `dominado`. | `aprendizaje.py` |
| deuda de conocimiento | Los conceptos que el dueño aún no ha entendido (`nuevo` o `visto`). No bloquea una tarea. | `PENDING`, `deuda.md` |
| mapa | La vista de conceptos y deuda. | `knowledge` |
| ADR | Una decisión corta con fecha, decisión y motivo, en `proyectos/<slug>/decisiones/`. | |
| skill de orquestación | Una skill que solo invoca el dueño, como un comando. Puede llamar a skills de disciplina, nunca a otra de orquestación. | |
| skill de disciplina | Una skill que el agente puede usar solo cuando encaja con lo que se pide. | |
