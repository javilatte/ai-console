# AI Console

Una consola web para trabajar con tu IA (Claude, Gemini o un modelo local) desde cualquier dispositivo, y una carpeta de trabajo que le enseña **cómo trabajas tú**: flujos, agentes, skills, memoria, proyectos y aprendizaje. Son carpetas y markdown, más una pequeña web en Python sin dependencias.

## Qué hay
- `_web/`: la consola web (terminales de tmux en el navegador, editor, programadas, notificaciones). Ver `_web/CONTEXT.md`.
- `flujos/`, `agentes/`, `asistentes/`, `skills/`, `comandos/`, `aprendizaje/`: lo que la IA sigue. De serie; los tuyos mandan.
- `memoria/`: valores de serie de cómo se trabaja. Tu propia memoria vive en tu carpeta personal.
- `_tools/`: scripts sin dependencias (`python3`, `bash`).
- `_sync/`: plantillas de despliegue (servicios `systemd`, ejemplos de configuración).
- `_meta/`: diseño, seguridad, sincronización y motores de IA.

## Dos carpetas
AI Console es el producto. Lo tuyo (memoria, proyectos, ajustes locales) va en **otra carpeta, tuya**, que le indicas con `AICONSOLE_HOME`. Si tienes un archivo propio con el mismo nombre que uno de serie, usa el tuyo.

## Probar
```sh
python3 -I _tools/check.py                 # comprobaciones del repo
cd _web && python3 -m unittest discover    # tests
```

## Licencia
MIT. Las skills, agentes y recursos de terceros conservan sus licencias (ver cada `LICENSE` y `SOURCE.md`).
