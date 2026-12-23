# Glosario

Los términos que usamos igual el dueño y el agente. En el código, el nombre de la derecha.

| Término | Qué es | En el código |
|---|---|---|
| producto | Este repo: flujos, agentes, skills, plantillas, herramientas y la web. | `PRODUCT` (`_web/layers.py`) |
| carpeta del dueño | La carpeta Markdown con su forma de trabajar, sus proyectos y su aprendizaje. Es la fuente de verdad y se sincroniza con Git. Si tiene un archivo con el mismo nombre que uno del producto, gana el suyo. | `ROOT`, `AICONSOLE_HOME` |
| la web | Login, página y editor, en el ordenador que tiene la carpeta. Solo lee y escribe archivos de texto y usa Git. | `_web/server.py` |
| servidor | El ordenador siempre encendido que sirve la web por Cloudflare, con su propia copia de la carpeta. | `--public-host`, `--behind-proxy` |
| propuesta | Un cambio que un agente deja en `_propuestas/` para que el dueño lo aplique. | `proposals` |
| concepto | Una idea que el dueño debe entender, en `aprendizaje/mapa/`. Estados: `nuevo`, `visto`, `comprendido`, `dominado`. | `aprendizaje.py` |
| deuda de conocimiento | Los conceptos que el dueño aún no ha entendido (`nuevo` o `visto`). No bloquea una tarea. | `PENDING`, `deuda.md` |
| mapa | La vista de conceptos y deuda. | `knowledge` |
| ADR | Una decisión corta con fecha, decisión y motivo, en `proyectos/<slug>/decisiones/`. | |
| skill de orquestación | Una skill que solo invoca el dueño, como un comando. Puede llamar a skills de disciplina, nunca a otra de orquestación. | |
| skill de disciplina | Una skill que el agente puede usar solo cuando encaja con lo que se pide. | |
| ámbito | A quién puede viajar un archivo al sincronizar: `comun` y `personal` (el equipo de empresa los lee, no los escribe) o `empresa` (nunca sale del equipo de trabajo). Lo decide el proyecto y el dispositivo, con la ruta como red de seguridad. | `scope_of` (`_web/sync.py`) |
| dispositivo | Un equipo dado de alta para sincronizar, con perfil obligatorio ligado a su token revocable: propio, empresa o ideas (un asistente de fuera, como Muse, que no lee nada y solo propone ideas). | `Devices` (`_web/sync.py`) |
| catálogo de skills | Una línea por skill (nombre, qué hace, cuándo conviene) para que la IA sepa qué hay y pueda recomendarla sin cargarla; la skill entera solo se baja cuando el dueño lo dice. | `skill_catalog` (`_web/sync.py`) |
| idea | Algo que el dueño pasa en conversación («añade esto a ideas») y puede acabar en el plan de un proyecto, solo como propuesta revisable. | `ideas/` |
| cliente | El script sin dependencias que sincroniza la carpeta de un equipo con la consola por HTTPS. Ningún cliente hace Git. | `_tools/cliente.py` |
