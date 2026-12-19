# Portal: la web mínima

La carpeta es la fuente de verdad y funciona sin la web. La web es una cáscara fina para cuando no estás delante de tu ordenador: consultar, editar, ver el mapa de conocimiento y deuda, aplicar propuestas y ver el estado de Git. Nada más. No abre consolas, no ejecuta agentes ni modelos y no tiene tareas programadas (decisión del 17 dic de 2026, ADR 0002 del dueño).

## Las piezas
- **Portal** (expuesto, detrás de Cloudflare Access o Tailscale): login con contraseña y TOTP o con passkey, sesiones y la página. No guarda archivos.
- **Ejecutor** (en casa): guarda la carpeta y su copia de Git. Se conecta **hacia fuera** al portal (`_web/link.py`, mensajes firmados con una clave compartida) y no abre ningún puerto.
- **Un solo ordenador**: `--role both` hace las dos cosas en `localhost`.

## Qué puede pedir el portal
El ejecutor no se fía del portal. Solo atiende `ping` y las rutas de `EDITOR_ROUTES` (`_web/runner.py`): leer, buscar, editar, crear y borrar archivos de texto, el mapa, las propuestas y Git (estado, diff, pull y push). Las mismas reglas que en local: solo archivos de texto de tipos conocidos, nunca código, nada fuera de la carpeta, nada de `_local/`. Un portal tomado puede editar lo que tú podrías editar, y nada más: no puede ejecutar nada.

## Git
- Antes de editar, la web trae lo que guardaron otros ordenadores (`git fetch` + `rebase`).
- Al guardar, hace commit de ese archivo (y solo de ese) y push.
- Si llegan cambios que chocan, o hay cambios a medias sin commit, **se detiene y lo dice**. Nunca resuelve sola ni pisa un cambio.
- Comparte el cerrojo con `_tools/sync.sh`, así que la web y la sincronización periódica no se pisan.
