# Portal: la web mínima

La carpeta es la fuente de verdad y funciona sin la web. La web es una cáscara fina para cuando no estás delante de tu ordenador: consultar, editar, ver el mapa de conocimiento y deuda, aplicar propuestas y ver el estado de Git. Nada más. No abre consolas, no ejecuta agentes ni modelos y no tiene tareas programadas (decisión del 17 dic de 2026, ADR 0002 del dueño).

## Las piezas
Un solo proceso en el ordenador que tiene la carpeta (`_web/server.py`): login con contraseña y TOTP o con passkey, sesiones, la página y el editor. En casa es el servidor siempre encendido, detrás de Cloudflare Access; en el trabajo, el propio equipo en `localhost`. Los demás ordenadores no llevan la web: tienen su copia de la carpeta y la sincronizan con Git. Puesta en marcha: `_sync/despliegue.md`.

Hasta el 19 dic de 2026 había un portal expuesto y un ejecutor en casa unidos por un enlace firmado. Sobraba en cuanto la web dejó de ejecutar cosas: ahora solo edita Markdown, y Git ya es la sincronización.

## Qué puede hacer quien entre
Leer, buscar, editar, crear y borrar archivos de texto, el mapa, las propuestas y Git (estado, diff, traer y subir). Solo archivos de texto de tipos conocidos, nunca código, nada fuera de la carpeta, nada de `_local/`. No puede ejecutar nada. Si alguien toma el servidor, tiene la carpeta y la clave de despliegue de ese único repo: se revoca en GitHub.

## Git
- Antes de editar, la web trae lo que guardaron otros ordenadores (`git fetch` + `rebase`).
- Al guardar, hace commit de ese archivo (y solo de ese) y push.
- Si llegan cambios que chocan, o hay cambios a medias sin commit, **se detiene y lo dice**. Nunca resuelve sola ni pisa un cambio.
- Comparte el cerrojo con `_tools/sync.sh`, así que la web y la sincronización periódica no se pisan.
