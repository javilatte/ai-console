# _web: AI Console (la web)

Una web pequeña para cuidar la carpeta: consultar, editar, ver el mapa de conocimiento y su deuda, aplicar propuestas y ver el estado de Git. **No lanza agentes, consolas, modelos ni órdenes**: solo lee y escribe archivos y usa Git. La carpeta es la única fuente de verdad y funciona sin la web (ADR `proyectos/ai-console/decisiones/0002-carpeta-primero-web-minima.md` en la carpeta del dueño).

## Arrancar
`python3 -I _web/server.py` → `http://127.0.0.1:4747/` (puerto fijo). Entras con **usuario, contraseña y un código TOTP** de tu app (o un código de recuperación), o con una **passkey** (Touch ID, PIN), que se registra desde **Ajustes** ya dentro, un dispositivo cada vez. No hay token en la dirección.

La primera vez, crea tu usuario en este equipo (tecleas tú la contraseña):
`python3 -I _tools/portal-user.py add <usuario>` → te da el secreto para la app de códigos y 8 códigos de recuperación, y no sigue hasta que escribes un código que funcione. Más órdenes: `passwd`, `reset-totp` (también borra las passkeys), `remove`, `list`, `log`.

Cada equipo tiene **sus propios usuarios** (`_local/portal/`, o `$OPTIMIA_PORTAL_DIR`), que nunca se sincronizan.

## Tres formas de usarlo (`--role`)
- **`both`** (por defecto): todo en un equipo, `localhost:4747`. Servicio opcional: `_sync/optimia-web.service`.
- **`portal`** (portal-host): el login y la página. **No** tiene la carpeta: cada llamada del editor la pide al ejecutor. `--link-listen 100.64.0.10:4749 --key-file …/runner.key`. Con Cloudflare: `--public-host ai.example.com --behind-proxy`. Servicio: `_sync/optimia-portal.service`.
- **`runner`** (runner-host): tiene la carpeta y su Git. **Se conecta él** al portal (`--portal 100.64.0.10:4749`) y no abre ningún puerto. Servicio: `_sync/optimia-runner.service`.

**El enlace** (`link.py`, `runner.py`): una conexión TCP que abre el ejecutor, con una clave compartida que creas tú una vez (`python3 -I _tools/runner-key.py`, nunca se imprime) y copias tú a portal-host. Se prueban la clave los dos lados (un portal falso tampoco puede dar órdenes), y cada mensaje lleva una firma HMAC con dirección y contador: nadie puede cambiarlo, repetirlo ni devolverlo. **No cifra**: va dentro de Tailscale, y el programa se niega a escuchar en una dirección pública (`--link-insecure` si lo aceptas).

**Qué puede pedir el portal**: solo `api` y `ping`, y dentro de `api` solo las rutas de `EDITOR_ROUTES` en `runner.py` (leer, buscar, el mapa, propuestas, estado y diff de Git, guardar, crear, borrar, aplicar o descartar propuestas, traer y subir). Cada una pasa por las mismas comprobaciones que en un solo equipo. No hay forma de pedir «ejecuta esto». Si runner-host está apagado, el portal lo dice (503) en vez de colgarse.

**Riesgo que queda:** quien tome portal-host y se salte el login podría editar los archivos que el editor permite (no código ni terceros), y un agente que los lea luego obedecería lo que pongan. Todo queda en el historial de Git y en el registro de auditoría.

## Git: cómo se sincroniza (`server.py`, sección Git)
- **Antes de editar** («Editar»), la web hace `fetch` y `rebase` sobre el remoto: editas lo último.
- **Al guardar**, crear, borrar o aplicar una propuesta: vuelve a traer, escribe, hace commit **solo de esas rutas** (antes pasa `scan-secrets`) con un mensaje Conventional Commit (`docs(<carpeta>): update <archivo>`) y sube. Sin red, el commit queda en el equipo y la web lo dice; «Subir» en el panel de Git lo intenta otra vez.
- **Si algo choca**, `rebase --abort` y un 409 con los archivos. **Nunca resuelve sola.** Tampoco trae cambios encima de cambios sin commit que dejó otra herramienta: lo dice y para.
- Si Git está a medio fusionar, la web no edita hasta que lo arregles a mano.
- Comparte el cerrojo (`${TMPDIR:-/tmp}/optimia-sync.lock`) con `_tools/sync.sh`, así nunca corren a la vez. Solo habla con remotos `https` o `ssh` (`GIT_ALLOW_PROTOCOL`). El remoto no se cambia desde la web.
- Tests: `test_gitsync.py` (un remoto desnudo y dos copias).

## Qué hace
- Árbol de archivos, búsqueda de texto y lectura de markdown.
- Edita `.md`, `.toml`, `.txt`, `.json`, `.yaml`. Crea y borra (el borrado guarda una copia en `_local/papelera/` de ese equipo).
- Mapa de conocimiento: deuda, conceptos por nivel, lo que toca repasar (`_tools/aprendizaje.py`).
- Propuestas de `_propuestas/<nombre>/`: aplicar o descartar.
- Estado de Git: rama, por subir, por traer, cambios sin commit; traer y subir.

## Qué no hace, a propósito
- No edita código (`.py`, `.sh`, servicios): lo que corre en tu equipo no se cambia desde una página.
- No edita lo que viene de terceros (carpetas con `SOURCE.md`, fijado por hash) ni lo que se genera solo.
- No sobrescribe un archivo que cambió mientras lo editabas (409): tu texto sigue en el editor.
- No lee, escribe, busca ni lista `_local/`: ahí viven claves, usuarios y rutas del equipo. Se cambia a mano.

## Propuestas
Lo que un agente deja en `_propuestas/<nombre>/` con la ruta final de cada archivo. Se aplica todo o nada, solo sobre lo que el editor ya puede escribir, nunca sobre `_local/`, `_propuestas/`, `.git`, `.claude/` ni `.mcp.json`, ni archivos ocultos. Aplicar solo funciona sobre lo que viste (huella del conjunto): si cambia después, se rechaza. Casi todo se marca «cambia reglas o instrucciones» (solo `aprendizaje/`, `documentos/` y `proyectos/` van sin aviso). Si un conjunto trae archivos rechazados, el botón pasa a «Aplicar n y dejar m fuera».

## Seguridad
Contraseña con `scrypt`; TOTP con códigos de un solo uso; fallos con espera creciente por usuario (suave: 30 intentos, máximo 5 min, solo tras acertar la contraseña) y por dirección (estricta); sesión con cookie `HttpOnly` y `SameSite=Strict` (y `Secure` con proxy), caduca a las 2 h sin uso o a las 12 h; token CSRF en cada escritura; registro de accesos y de ediciones sin contraseñas ni códigos (`portal-user.py log`); cambiar la contraseña o el TOTP cierra las sesiones; comprobación del `Host` y del `Origin`; rutas que no pueden salir de la carpeta (ni por enlaces); la dirección del cliente solo se toma de `CF-Connecting-IP`. CSP estricta: solo scripts, estilos, fuentes y datos de este mismo servidor, sin nada en línea. El markdown se muestra sin su HTML. Cada regla tiene su prueba: `python3 -I -m unittest discover -s _web -p 'test_*.py'`.

## La interfaz (`ui/` → `static/`)
React, Tailwind y componentes de [Spell UI](https://spell.sh) copiados a `ui/src/components/spell/` (con su origen en la cabecera; se cambian ahí como código propio). Geist Serif en titulares, Geist Sans en la interfaz y Geist Mono en el editor, servidas por el propio servidor (licencia en `ui/LICENSES/`). Lo compilado va en `static/` y se sube a Git: el servidor sigue siendo Python sin dependencias y ningún equipo que la sirve necesita Node. Para cambiarla: `cd _web/ui && npm ci && npm run build` (Node no está en el `PATH`: `~/.nvm/versions/node/<versión>/bin`).

## Dos carpetas: el producto y la del dueño (`layers.py`)
Por defecto son la misma carpeta (la de arriba de `_web/`). Con `AICONSOLE_HOME=<carpeta>` el dueño guarda lo suyo (memoria, proyectos, `_local/`, `_propuestas/`) aparte, y esta carpeta pasa a ser solo **el producto**: flujos, agentes, skills, asistentes, plantillas y `_tools/`. Si el dueño tiene su propio archivo con el mismo nombre, manda el suyo (`layers.find`). Las herramientas (`aprendizaje.py`, `scan-secrets.py`, `check.py`, `portal-user.py`, `runner-key.py`, `sync.sh`) trabajan sobre la carpeta del dueño.
