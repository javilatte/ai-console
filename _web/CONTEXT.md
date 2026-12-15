# _web: AI Console (la web)

Una web local para editar esta carpeta. No lanza agentes ni modelos: solo lee y escribe archivos y usa Git.

## Arrancar
`python3 -I _web/server.py` → `http://127.0.0.1:4747/` (puerto fijo). Entras con **usuario, contraseña y un código TOTP** de tu app (o un código de recuperación). Con **passkey** (Touch ID, PIN) entras sin nada de eso: se registra una vez desde «+ Nuevo → Passkeys de acceso» ya dentro, un dispositivo cada vez; en los equipos donde no la registres sigue valiendo contraseña y código. No hay token en la dirección.

La primera vez, crea tu usuario en este equipo (tecleas tú la contraseña):
`python3 -I _tools/portal-user.py add <usuario>` → te da el secreto para la app de códigos y 8 códigos de recuperación, y no sigue hasta que escribes un código que funcione. Más órdenes: `passwd`, `reset-totp` (también borra las passkeys), `remove`, `list`, `log`.

Cada equipo tiene **sus propios usuarios** (`_local/portal/`, o `$OPTIMIA_PORTAL_DIR`), que nunca se sincronizan. Por eso casa y trabajo no comparten nada.

## Tres formas de usarlo (`--role`)
- **`both`** (por defecto; el trabajo): todo en un equipo, `localhost:4747`, con sus propios usuarios. Servicio opcional: `_sync/optimia-web.service`.
- **`portal`** (portal-host): el login y la página. **No** tiene las consolas, ni `claude`, ni cuentas, ni tus archivos: todo eso lo pide al ejecutor. `--link-listen 100.64.0.10:4749 --key-file …/runner.key`. Con Cloudflare: `--public-host ai.example.com --behind-proxy`. Servicio: `_sync/optimia-portal.service`.
- **`runner`** (runner-host): tiene Optimia, los repos, las cuentas, el sandbox y las consolas. **Se conecta él** al portal (`--portal 100.64.0.10:4749`) y no abre ningún puerto. Servicio: `_sync/optimia-runner.service`.

**El enlace** (`_web/link.py`, `_web/runner.py`): una conexión TCP que abre el ejecutor, con una clave compartida que creas tú una vez (`python3 -I _tools/runner-key.py`, nunca se imprime) y copias tú a portal-host. Se prueban la clave los dos lados (un portal falso tampoco puede dar órdenes), y cada mensaje lleva una firma HMAC con dirección y contador: nadie puede cambiarlo, repetirlo ni devolverlo. **No cifra**: va dentro de Tailscale, y el programa se niega a escuchar en una dirección pública (`--link-insecure` si lo aceptas). Una clave mala cuesta al que adivina más segundos cada vez.

**Qué puede pedir el portal** (lista cerrada en el ejecutor): ver opciones, listar, crear y cerrar consolas, crear cuentas, abrir el terminal de una consola y las llamadas del editor. Cada una pasa por las mismas comprobaciones que en un solo equipo: el proyecto tiene que estar en `_local/rutas.toml`, la cuenta existir, el sandbox estar, y el editor sigue sin tocar código ni terceros. No hay forma de pedir "ejecuta esto".

**Editor (opción b):** en el portal el editor trabaja sobre la única copia de Optimia, la de runner-host, a través del ejecutor. Portal-host no guarda tu forma de trabajar. Si runner-host está apagado, el portal lo dice (503) en vez de colgarse.

**Riesgo que queda:** quien tome portal-host y se salte el login podría editar los archivos de memoria que el editor permite (no código ni terceros), y un agente que los lea luego obedecería lo que pongan. Está en el historial de git y en el registro; conviene revisar `git log` si algo raro pasa. Los commits y `sync` también pasan por el ejecutor con sus mismas reglas.

## Consolas
Pestaña **Consolas**: abres varias sesiones de Claude Code, cada una en un proyecto de `_local/rutas.toml` (o en la propia carpeta Optimia). Si eliges un proyecto, Claude arranca con la orden de leer `AGENTS.md` y `proyectos/<slug>/PROYECTO.md`. Las consolas son sesiones de `tmux` (servidor propio, `tmux -L optimia`): **cerrar la pestaña no las mata**; las retomas desde otro navegador y se redibuja la pantalla. En el móvil hay una fila de teclas (Esc, Tab, Ctrl, flechas, ^C).

### Aislamiento (bwrap)
Cada consola corre dentro de `bwrap` y ve **solo**:
| Dentro | Qué es |
|---|---|
| `/work/<proyecto>` | la carpeta del proyecto, escribible, salvo `.git/hooks` y `.git/config` (solo lectura: una trampa ahí se ejecutaría en tu equipo la próxima vez que uses git) |
| `/optimia` | esta carpeta, **solo lectura**, salvo `_propuestas/`. `_local/` (usuarios, secretos TOTP, cuentas) y `proyectos/empresa/` aparecen vacías |
| `/acct` | la carpeta de la cuenta de Claude (su sesión vive aquí) |
| `/acct/.credentials.json` | solo en la cuenta **Este equipo** (`equipo`): es el mismo archivo `~/.claude/.credentials.json` del ordenador, no una copia. Cambiar de cuenta en el ordenador (`/login`) cambia también las consolas nuevas; las demás cuentas no lo ven |
| `/usr`, `/etc` mínimo | herramientas del sistema, solo lectura |
| `/home/sandbox`, `/tmp` | vacíos, en memoria |

No ve tu home, `~/.ssh`, `~/.npmrc`, otros proyectos, otras cuentas, Docker ni los datos del portal. Además: procesos, IPC y usuarios propios; sin capacidades; no puede crear más espacios de usuario; sesión de terminal nueva; muere si muere el portal; entorno limpio (con tu nombre y correo de git para firmar commits, nada más). Sin tus claves SSH, **no puede hacer `git push`**: lo haces tú desde fuera.

**Lo que queda abierto, a propósito:** la red (Claude la necesita). Un programa dentro de la consola al que se le ordene sacar la sesión de la cuenta, puede hacerlo. Por eso en la consola no hay nada más secreto, y por eso conviene poder revocar la cuenta.

**Herramientas** (`_web/toolchains.py`): la consola no ve tu home, pero sí las herramientas que el proyecto necesita, que se detectan solas por lo que contiene y se montan en solo lectura en su misma ruta:

| El proyecto tiene | La consola recibe |
|---|---|
| `package.json`, `tsconfig.json`, `.nvmrc` (JavaScript, TypeScript, Vue, React, Next, Nuxt, Angular, Svelte, Vite…) | Node de `~/.nvm` (la versión de `.nvmrc`, o la más nueva), `npm`, `npx` y `corepack` (pnpm, yarn). Los binarios del proyecto (`node_modules/.bin`: `vite`, `tsc`, `eslint`…) y las instalaciones globales van en el `PATH`. Se muestra el framework detectado. |
| `deno.json`, `bun.lockb` | `~/.deno/bin`, `~/.bun/bin` |
| `build.gradle*`, `pom.xml`, `gradlew` (Java, Kotlin, Android) | JDK y, si no hay `gradlew`, Gradle; el SDK de Android si es un proyecto Android (`sdk.dir` de `local.properties`, o `~/Android/Sdk`) |
| `Makefile`, `CMakeLists.txt`, `meson.build`, `*.c`, `*.cpp` | `gcc`, `g++`, `make`, `gdb` del sistema; avisa si falta `cmake`, `meson` o `ninja` |
| `Cargo.toml`, `go.mod` | `~/.cargo/bin` y `~/.rustup`; Go |
| `pyproject.toml`, `requirements.txt` | Python del sistema, el `.venv` del proyecto y `pyenv` si hace falta |
| `Gemfile`, `composer.json`, `*.csproj` | Ruby (`rbenv`/`rvm`), PHP, .NET, si están instalados en el equipo |

- **Cachés propias:** npm, Gradle, cargo, pip y go no usan los de tu home (pueden tener tokens). Cada proyecto tiene la suya en `_local/portal/cache/<proyecto>`, montada en `/cache`. El primer build descarga; los siguientes no.
- **Lo que no hay, a propósito:** claves de firma (`~/Android/keys`), `~/.npmrc`, `~/.gradle/gradle.properties`, `~/.cargo/credentials`. Una consola compila, prueba y hace builds de depuración, pero no firma una release: eso lo haces tú fuera.
- **Probado de verdad:** `./gradlew assembleDebug` de my-app termina con `BUILD SUCCESSFUL` dentro del sandbox (1 min 7 s con la caché vacía).
- **Al crear una consola** se ve qué herramientas recibirá el proyecto, y cuáles le faltan en este equipo.
- **Lo que no cubre:** Flutter (su SDK necesita escribir en su carpeta), Swift, el emulador de Android (necesita la GPU y `~/.android`), Docker y cualquier herramienta instalada en otra parte. Para esas, `_local/sandbox.toml`.

Ajustes por proyecto en `_local/sandbox.toml` (ejemplo: `_sync/sandbox.example.toml`): `ro`/`rw` para carpetas extra, `path` para añadir al `PATH`, `herramientas = false` para no montar nada, `sin = ["node"]` para saltarse una. Las carpetas con secretos se rechazan siempre, aunque las pongas.

**Sin `bwrap`**, o con `--no-sandbox`, las consolas corren como tú y solo se ofrecen en `localhost` sin proxy. Con sandbox se permiten también tras un proxy (`--behind-proxy`).

### Cuentas, modelo y motor
Al crear una consola eliges:
- **Motor:** *Claude Code* o *Modelo local* (`_tools/ia.py chat`; solo aparece si `[local] url` y `model` están en `_local/motores.toml`; allí se lee, no dentro de la consola, que no ve `_local/`). El modelo local conversa con memoria, lee y busca; escribir y ejecutar comandos solo si tú aceptas cada vez.
- **Cuenta de Claude:** cada cuenta es una carpeta en `_local/portal/cuentas/<nombre>` (`default` existe siempre). Se crea desde el mismo diálogo ("+ Nueva cuenta…"). La primera vez Claude pide iniciar sesión **dentro de la consola** y lo tecleas tú; el diálogo avisa de las cuentas "sin sesión" (solo mira si existe el archivo de sesión, nunca lo lee). Con sandbox, ninguna usa tu `~/.claude`; sin sandbox, `default` es el `~/.claude` del equipo y las demás usan su carpeta. Para quitar una cuenta, borra su carpeta.
- **Iniciar sesión desde la web:** en el diálogo, una cuenta sin sesión ofrece «Iniciar sesión aquí». El ejecutor abre una consola oculta (motor `claude-login`, solo `claude auth login --claudeai`) dentro del sandbox de esa cuenta. El servidor lee su pantalla con `tmux capture-pane -J` (une las líneas partidas, así la URL sale entera) y la web la muestra con **Abrir** y **Copiar**; el código que da la página se pega en un campo y se escribe en esa consola (`send-keys -l`). El código solo se acepta con forma de código (sin espacios ni caracteres de shell), solo en consolas de login, y nunca se guarda ni se anota (la auditoría registra «inicio de sesión» y «código enviado», sin el valor). La cuenta «Este equipo» no se inicia así. Operaciones del ejecutor: `login_start`, `login_state`, `login_code`.
- **Enlaces en el terminal:** cualquier `https://…` de una consola es pulsable aunque ocupe varias filas (tmux repinta cada fila; una fila llena seguida de otra que empieza con texto se lee como la misma línea).
- **Modelo:** el de la cuenta, o `opus`, `sonnet`, `haiku` (lista cerrada).

Se anotan en el registro de auditoría: motor, cuenta y modelo de cada consola, y la creación de cuentas.

### Otras medidas
Seguridad del WebSocket: sesión + ticket de un solo uso (30 s, ligado a esa consola y a tu usuario) + `Origin` igual al `Host`. Máximo 12 consolas. Se anota abrir y cerrar consolas en el registro de accesos, nunca lo que escribes. La política del navegador permite `<style>` en línea solo porque xterm.js lo necesita; los scripts siguen limitados a `'self'` y la página nunca inserta HTML de fuera.

## Qué hace
- Árbol de archivos (las carpetas se abren al pulsarlas), búsqueda de texto y vista previa de markdown.
- Edita `.md`, `.toml`, `.txt`, `.json`, `.yaml`. Crea y borra (el borrado va a `_local/papelera/`).
- Nuevo proyecto con su plantilla (`_tools/nuevo-proyecto.sh`).
- Cambios de Git con su diff, commit (solo Conventional Commits con ámbito y sin mencionar a ninguna IA; antes pasa `scan-secrets`) y sincronizar (`_tools/sync.sh`).
- Comprobar la carpeta (`_tools/check.py`) y actualizar `skills.lock` tras cambiar una skill propia.

## Qué no hace, a propósito
- No edita código (`.py`, `.sh`, servicios): lo que corre en tu equipo no se cambia desde una página.
- No edita lo que viene de terceros (carpetas con `SOURCE.md`): está fijado por hash.
- No edita lo que se genera solo.
- No sobrescribe un archivo que cambió en disco mientras lo tenías abierto (409): te ofrece cargar la versión del disco.

## Seguridad
Contraseña con `scrypt`; TOTP con códigos de un solo uso; 5 fallos y espera creciente (30 s, 1 min… hasta 1 h) por usuario y por dirección; sesión con cookie `HttpOnly` y `SameSite=Strict` (y `Secure` con proxy), caduca a las 2 h sin uso o a las 12 h; token CSRF en cada escritura; registro de accesos sin contraseñas ni códigos (`portal-user.py log`); cambiar la contraseña o el TOTP cierra las sesiones abiertas; comprobación del `Host` y del `Origin`, rutas que no pueden salir de la carpeta (ni por enlaces), contenido mostrado con `textContent` y CSP estricta. Cada regla tiene su prueba: `python3 -I -m unittest discover -s _web -p 'test_*.py'`.

## Crear proyectos desde la web (`projects.py`)
El ejecutor puede crear carpetas, y por eso está acotado: solo dentro de las **bases** que defines en `_local/rutas.toml` (`[bases]`, por defecto `~/Documents` y `~/Documents/GitHub`; nunca `/` ni tu home entero) y solo como hijo directo de una base. Nombres de carpeta sin `/`, `..` ni enlaces simbólicos, no pisa nada que ya exista, y deshace lo que haya creado si falla algo. Clonar solo acepta `https://…` o `git@host:ruta`, con `GIT_ALLOW_PROTOCOL=https:ssh` y sin submódulos. «Usar una carpeta que ya tengo» no toca su contenido ni la convierte en repositorio. La ruta se registra bajo `[rutas]` sin alterar el resto del archivo. Tests en `test_projects.py`.

## Publicar un proyecto (`deploy.py`)
Menú «⋯» de una consola → **Publicar en el servidor…**, solo para proyectos que el dueño ha preparado **a mano** en `_local/despliegue.toml` (por equipo, la web no lo edita): `origen` (carpeta del repo que se sube), `destino` (`usuario@equipo:ruta`), `clave` (una clave que solo ejecuta `rsync`, nunca un login) y, opcional, `cache_bust` (archivos cuyo hash sube el `?v=` en los HTML). Corre en el ejecutor, **nunca dentro de una consola**: el sandbox no ve la clave, y por eso Claude edita la carpeta pero publicar lo confirmas tú. Dos pasos: `GET /api/deploy?slug=` hace un `rsync -n` y devuelve qué cambiaría con un resumen (digest); `POST /api/deploy` solo sube si el resumen sigue siendo el mismo. Nunca usa `--delete`, no sigue enlaces y no sube `.git`, `.env`, `*.pem`, `*.key` ni `*.apk`. Se anota en la auditoría (proyecto y resultado). Ejemplo en `_templates/despliegue.toml`.

## Artifacts (`artifacts.py`, `published.py`; en construcción: pasos 1 a 5 de 6)
Páginas estáticas que se publicarán en `ai.jagoan.es/artifacts`. De momento solo existe el **almacén**, en el ejecutor: el original y sus versiones en `_local/artifacts/<slug>/v<n>/` y la lista en `_local/artifacts.json` (por equipo, sin sincronizar, invisible para las consolas). Visibilidad: `publico`, `login` o `enlace` (token largo en la URL; al dejar de ser de enlace el token se borra, así el enlace viejo no vuelve a valer). Cada carpeta se revisa antes de guardarse: tipos permitidos (html, css, js, json, imágenes, pdf, fuentes), nombres seguros, sin enlaces simbólicos, hasta 200 archivos, 10 MB por archivo y 50 MB en total, y `index.html` en la raíz. Se conservan las 10 últimas versiones y siempre la publicada. `republish` es el camino sin supervisión (una tarea programada): solo para un artifact que ya existe, está publicado y marcado como automático; no cambia su visibilidad ni crea ninguno. **Cómo llega al portal (paso 2): el portal pregunta, el ejecutor nunca escribe allí.** El ejecutor responde a tres lecturas nuevas de la lista cerrada (`art_state`, `art_files`, `art_read`), solo de lo **publicado** y en trozos de 600 KB. El portal (`published.py`) guarda su copia en `<datos del portal>/artifacts/<slug>/` (`meta.json` con título, visibilidad, token y versión; `site/` con los archivos) y la deja igual a lo publicado: al conectarse el ejecutor y cuando este avisa con un evento `artifacts` (`Runner.nudge_artifacts`). Todo lo recibido se vuelve a comprobar antes de guardarlo (nombres, tipos, tamaños, que pese lo anunciado, `index.html`), se escribe en una carpeta de prueba y se cambia de una vez; si algo falla se conserva la copia anterior. En un solo equipo el portal lee del almacén directamente. Si solo cambia el título, la visibilidad o el token, se reescribe `meta.json` sin volver a copiar los archivos. **Cómo se sirve (paso 3, `Handler._artifact`, solo GET, antes de pedir sesión):** `/artifacts/<slug>/…` si es `publico`; si es `login` y no hay sesión redirige a `/?next=/artifacts/<slug>/` (la web vuelve ahí tras entrar) y, con sesión, redirige a `/artifacts/s/<caducidad>.<firma>/<slug>/…`; `/artifacts/p/<token>/…` para `enlace`, que nunca abre por nombre (404 igual que un slug inexistente o sin publicar). **Por qué la dirección firmada:** cada artifact va en un `sandbox allow-scripts` **sin** `allow-same-origin`, así que su origen es opaco y sus peticiones (css, js, imágenes) no llevan la cookie; la firma (HMAC con una clave por arranque, atada al slug, 1 hora) es lo que autoriza esas cargas, y reiniciar el portal las invalida. Las páginas generadas por una IA no pueden leer la cookie ni llamar a `/api`, ni enviar formularios ni abrir ventanas; solo cargan archivos de su propia carpeta (`default-src 'none'`, `connect-src 'self'`). Cada archivo se localiza con los mismos nombres que acepta el almacén, dentro de `site/`, sin enlaces simbólicos. Los PDF van sin `sandbox` (el visor no funciona dentro de uno) y con `default-src 'none'`. `Access-Control-Allow-Origin: *` porque el origen opaco lo necesita; cada dirección es su propio permiso. Públicos: `max-age=60`; el resto `no-store`. **Pestaña Artifacts (paso 4, `static/artifacts.js`, rutas `/api/artifacts*` en `server.artifacts_route`, en el ejecutor):** crear, cambiar título/visibilidad/«republicar desde programadas», nuevo enlace (el anterior deja de valer), subir versión, publicar/despublicar y borrar. Se publica desde una carpeta que una consola prepara en `_propuestas/artifacts/<nombre>/` (con `index.html`); esa carpeta no cuenta como propuesta de cambios (`NOT_PROPOSALS`), `art_source` solo acepta un nombre simple, sin enlaces simbólicos, y `scan_folder` la revisa otra vez al guardarla; si la rechaza no queda un artifact vacío. Cada cambio avisa al portal (`ART_NUDGE`) para que sincronice y queda en el registro de auditoría (`artifact`). Hacer público pide confirmación. **Crear con Claude (paso 5):** el botón abre una consola con el guion fijo `artifact` (`asistentes/artifact.md`, sin proyecto): hace preguntas, prepara la carpeta en `_propuestas/artifacts/<nombre>/` (la única parte de Optimia que escribe) y explica las reglas de la página: estática, todo con rutas relativas y dentro de la carpeta, sin recursos externos (el aislamiento los bloquea), sin datos privados si va a ser público. No publica: eso lo hace el dueño con «Publicar carpeta». Falta: crearlos desde propuestas y la republicación desde las programadas.

## Documentos para documentar y propuestas
- **Subida** (`/api/documents/*`): por trozos de 512 KB (el enlace lleva 1 MiB por mensaje), hasta 25 MB por archivo, solo md, txt, csv, json, pdf, docx, odt, png y jpg. El nombre se reduce a letras, números y `._-`; nunca elige la carpeta; no sustituye un archivo que ya está. Caen en `documentos/entrada/` o `proyectos/<slug>/documentacion/entrada/`, que Git ignora (nada de esto se sincroniza, y menos lo de empresa). La consola los ve en solo lectura.
- **Propuestas** (`/api/proposals*`): lo que una consola deja en `_propuestas/<nombre>/` con la ruta final de cada archivo. Se aplica todo o nada, solo sobre lo que el editor ya puede escribir, nunca sobre `_local/`, `_propuestas/` ni `.git`, y la web marca lo que toca tus reglas.
- **Guiones** (`GUIDES` en `consoles.py`): el texto inicial de la consola sale del servidor y de `asistentes/`, nunca del navegador; el concepto o el proyecto que se pasa se valida antes.

## Lo que el editor no toca (auditoría de seguridad, 2026-12)
- **`_local/` está cerrada al editor:** ni leer, ni escribir, ni buscar, ni listar. Ahí viven las claves, usuarios, cuentas, `rutas.toml` y `sandbox.toml`, que deciden qué se ejecuta en este equipo. Se cambian a mano, fuera de la web.
- **El remoto de Git solo se puede cambiar a una dirección que tú hayas puesto, a mano, en `_local/rutas.toml`:**
  `[remoto]` / `permitidos = ["https://github.com/tu-usuario/", "git@github.com:tu-usuario/"]`. Sin esto, alguien con tu sesión podría apuntar `origin` a su servidor y que el siguiente `sync` trajera código a `_tools/`, que el ejecutor ejecuta.
- **Aplicar una propuesta** solo funciona sobre lo que viste (huella del conjunto): si la consola lo cambia después, se rechaza. Se leen los archivos sin seguir enlaces, y casi todo se marca «cambia reglas o instrucciones» (solo `aprendizaje/`, `documentos/` y `proyectos/` van sin aviso); no entran archivos ocultos ni `.mcp.json`.
- **`sdk.dir` de `local.properties`** solo vale si es el SDK de este equipo (`ANDROID_HOME` o `~/Android/Sdk`); el repo no puede pedir que se monte otra carpeta.
- **Git en el equipo, dentro de un proyecto,** va con `core.fsmonitor`, `core.hooksPath` y similares desactivados: una consola puede reescribir el `.git` del proyecto.
- **Login:** el bloqueo por usuario es suave (30 intentos, espera máxima de 5 min) para que un desconocido no te deje fuera; el estricto es por dirección. Los intentos se cuentan antes de la comprobación lenta y solo corren 4 a la vez. `/api/passkey/options` admite 20 por minuto y dirección. Las peticiones pierden el hilo a los 30 s, y la dirección del cliente solo se toma de `CF-Connecting-IP`.
- **Conocido y aceptado:** todas las consolas de una misma cuenta comparten su carpeta (`/acct`), así que un proyecto malicioso podría dejar ajustes que vea el siguiente; usa cuentas distintas para trabajo no fiable. La red de las consolas sigue abierta (`--share-net`).
- **Segunda pasada:** la dirección del remoto no admite `..`, `%`, `?` ni `#` (con ellos se saltaba el prefijo). Las consolas **ya no tienen confianza previa en la carpeta del proyecto**: la primera vez, Claude te pregunta si te fías (los hooks, variables y servidores MCP del `.claude/` de un repo ajeno solo corren si dices que sí; solo `/optimia` va pre-aceptada). `_propuestas/` ya no se sube a Git (ni el escáner de secretos la mira), y el commit de la web y `sync.sh` se niegan a hacer `git add` si `_local/` y `_propuestas/` dejan de estar en `.gitignore` (no se usan `:(exclude)`: con rutas ya ignoradas git 2.43 devuelve error 1 y la sincronización fallaba). Un FIFO plantado ya no cuelga la búsqueda, el escáner ni la detección de herramientas. El git del equipo no abre un proyecto cuyo `.git` no es una carpeta o cuya config define `filter`/`include`/`diff` (el diálogo de borrar avisa de que no lo miró). El bloqueo por usuario solo actúa sobre quien ya acertó la contraseña. El editor no escribe `.claude/` ni `.mcp.json`.

## Skills dentro de las consolas
El sandbox monta `/acct/skills` (solo lectura) con enlaces a `skills/` y a las de `skills/ecc/ACTIVAS` (`Sandbox.skills_view`), así Claude las carga como en el equipo. Al ser solo lectura, una consola no puede plantar una skill para la siguiente. Hay que abrir una consola nueva para que las vea.

## Programadas (schedules)
- `schedules.py` corre donde corren las consolas (el ejecutor, o el equipo si es uno solo). La lista está en `_local/programadas.json` (por equipo, no se sincroniza). Cada 15 s mira si toca: a su hora y en sus días abre una consola de Claude **sin supervisión** dentro del sandbox (`--permission-mode acceptEdits` y solo `WebSearch, WebFetch, Read, Write, Edit, Glob, Grep, Bash`; `Bash` va permitido porque la frontera es el sandbox, que solo escribe en `_propuestas/` y en el proyecto elegido). Lleva tu prompt más una instrucción fija: entregar **los archivos que el encargo pida (cualquier formato)** en `_propuestas/programadas/<id>/<fecha>/` y crear `listo.txt` el último.
- La ejecución acaba cuando aparece `listo.txt` (y los archivos llevan 3 s quietos) o, sin marcador, cuando nada cambia en 2 min. Si la programación pide PDF, **el ejecutor** (fuera del sandbox) convierte `informe.html` con Chrome sin pantalla: se le quitan `<script>` y `on*=`, la red va cortada (`--host-resolver-rules`) y el perfil es temporal. Luego cierra la consola. Sin archivos en 25 min, la da por fallida. Si el equipo estaba apagado más de 3 h a su hora, se salta ese día; una programación creada después de su hora empieza al día siguiente.
- **Caducidad:** cada programación tiene `keep` días (por defecto 7; 1, 7, 30 o «siempre» = 0). Cada hora se borran las carpetas de ejecución más viejas (por el nombre de la fecha, nunca la que está en marcha); las de una programación ya borrada caducan a los 7 días.
- Rutas `/api/schedules*` (en el editor, así pasan por el enlace del ejecutor). El prompt lo escribe el dueño en la web (con sesión y CSRF) y se guarda en el ejecutor; un portal tomado podría programar un prompt, igual que ya podría escribir en una consola. La descarga va por trozos de 600 KB en base64: solo archivos regulares de esa carpeta, con nombre simple, nunca enlaces simbólicos.
- **Abrir lo que Claude escribió:** PDF, PNG, JPG, GIF, WebP y texto se abren en una pestaña; **HTML y SVG, en un iframe con `sandbox=""`** (sin scripts, origen opaco; la CSP añade `frame-src blob:`), porque un blob abierto a pantalla completa correría con la sesión de la web. Ese visor hereda la CSP, así que no muestra `style="…"` en línea ni imágenes `data:` (sí `<style>`). Todo lo demás se descarga como binario.
- La hora que se muestra y la que decide es la del equipo del ejecutor, no la del móvil.
- Una consola que pregunta algo se marca «Te espera» en la lista (`WAITING_RE` en `consoles.py`): también sirve para una programada que se quedó parada.

## Consola en el móvil: rejilla fija
En pantallas estrechas (<760 px) la consola tiene **siempre 60 columnas × 36 filas** (`FIXED` en `consoles.js`) y nunca se redimensiona: la fuente se calcula una vez para que 60 columnas llenen el ancho, y el teclado o las barras del navegador solo cambian cuánto se ve (el visor sigue al cursor). Antes la rejilla cambiaba con cada cambio de ventana y el programa de dentro (Claude Code) repintaba a medias, dejando texto pisado. En escritorio se sigue ajustando la rejilla a la ventana. Si abres desde el móvil una consola creada en escritorio, tmux pasa a 60×36 (`window-size latest`).

## Avisos (Web Push) y app instalable
- **Qué avisa:** una consola que se queda esperando algo (`watch.Attention`, mira `Consoles.list()` cada 8 s y avisa solo al pasar de «no espera» a «espera»; lo que ya esperaba al arrancar no es noticia) y una tarea programada que empieza, acaba o falla. Cada dispositivo elige qué avisos quiere.
- **Camino:** el ejecutor (o el equipo único) detecta → evento por el enlace (`{"k":"event"}`) → el **portal** valida el evento (tipo cerrado, texto cortado, dirección interna comprobada con `EVENT_URL_RE`) → `push.py` cifra (RFC 8291) y firma con VAPID (RFC 8292) y envía al servicio de notificaciones del navegador. Las suscripciones y la clave VAPID viven en la carpeta del portal (`push.json`, `vapid.json`, modo 600). Un portal nunca ejecuta nada por esto: solo envía avisos.
- **Dependencia opcional:** `python3-cryptography` (paquete del sistema). Sin él las notificaciones se declaran no disponibles y nada más cambia.
- **Qué ve el servicio de notificaciones:** que se envió algo, no el texto (va cifrado para el navegador). El endpoint de una suscripción solo se acepta si es `https` de Google, Mozilla, Apple o Windows, para que nadie use el portal para llamar a otras direcciones. `--generic-notifications` (lo usa el equipo del trabajo) cambia el texto por uno genérico.
- **Instalable:** `manifest.webmanifest` (con `crossorigin="use-credentials"`: detrás de Cloudflare Access el manifiesto exige la cookie), iconos 192/512/maskable y `sw.js`. El service worker solo recibe pushes y toques; no cachea nada ni toca peticiones. Si la app está a la vista no saca banner: la página se refresca sola. Tocar un aviso abre la consola o la lista de Programadas (`/?open=cons:<id>` o `sched`).
- **Una sola máquina (trabajo):** `_tools/install-service.sh` deja `optimia-web.service` (`--role both`, `127.0.0.1`). Ver `_sync/despliegue.md`, paso 7.

## Etiqueta de la cuenta
`static/badge.js`: una etiqueta de 3 caracteres (A–Z, 0–9) y un color (9 a elegir) que sale en la barra de cada pantalla, junto al nombre en el panel y como prefijo del título de la pestaña. Sirve para distinguir ventanas (el servidor para lo personal, el local para el trabajo). Se configura en «+ Nuevo → Etiqueta de esta cuenta» o tocando la etiqueta. Se guarda solo en el navegador (`localStorage`, clave `idtag`): cada instancia tiene su dirección y por tanto la suya. Un valor manipulado se ignora. Los colores son clases (`data-c`), porque la política de seguridad no admite estilos en línea. La letra es Inter, servida desde `static/vendor/inter/` (familia «Inter Variable», solo la pide la etiqueta; ver su `SOURCE.md`).

## Dos carpetas: el producto y la del dueño (`layers.py`)
Por defecto son la misma carpeta (la de arriba de `_web/`). Con `AICONSOLE_HOME=<carpeta>` el dueño guarda lo suyo (memoria, proyectos, `_local/`, `_propuestas/`) aparte, y esta carpeta pasa a ser solo **el producto**: flujos, agentes, skills, asistentes, plantillas y `_tools/`.
- **Manda lo del dueño:** si tiene su propio `asistentes/x.md`, `agentes/x.md`, skill o plantilla de proyecto, se usa; si no, la de serie (`layers.find`).
- **En la consola:** `/optimia` es la carpeta del dueño y `/aiconsole` el producto, ambas de solo lectura (`_local/` y `proyectos/empresa/` del producto, ocultas). Las skills de las dos se enlazan y la del dueño sustituye a la del mismo nombre. El texto inicial de Claude lo cuenta.
- **Herramientas:** el servidor las ejecuta desde el producto con `AICONSOLE_HOME` puesto; `aprendizaje.py`, `scan-secrets.py`, `check.py`, `ia.py`, `portal-user.py`, `runner-key.py` y `sync.sh` trabajan sobre la carpeta del dueño.
- Sin la variable nada cambia: `Sandbox` y `Consoles` reciben `product=` solo desde `server.py`.

