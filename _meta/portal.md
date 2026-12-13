# Portal: AI Console, las consolas de Claude en la web

Estado: **diseño, sin construir.** Decidido con el dueño; falta su visto bueno para empezar la fase 1.

## Qué es
La web de `_web/` (hoy un editor) gana consolas interactivas: varias a la vez, cada una dentro de un proyecto, con el contexto de Optimia cargado. Se accede con usuario, contraseña y TOTP. Dos instancias del mismo código:
- **Casa:** `ai.example.com`, para el móvil y cualquier sitio.
- **Trabajo:** en `localhost`, puerto fijo, otro equipo, con sus propios datos. No se sincroniza con casa; el código de la empresa no pasa por casa.

## Decisiones del dueño
| Tema | Decisión |
|---|---|
| Exposición | Cloudflare Tunnel + Cloudflare Access delante; después el login propio. Dos capas. |
| Aislamiento | Un contenedor por proyecto. En un equipo sin Docker, `bwrap` con los mismos montajes. |
| Motores | Claude Code con varias cuentas, y modelo local (`_tools/ia.py`). Gemini y shell normal quedan fuera. |
| Reparto en casa | **portal-host** es el servidor web (Cloudflare, login). **runner-host** ejecuta las consolas y el modelo local. Se hablan por Tailscale. |
| Trabajo | Misma aplicación, un solo equipo, en local (los dos papeles juntos). |

## Por qué importa tanto la seguridad
Una consola de Claude **es una shell**: lee, escribe y ejecuta con los permisos del usuario que la lanza. Quien entre en el portal controla ese usuario. Un fallo aquí no filtra datos: da el equipo. Por eso hay tres barreras independientes, de modo que fallar una no basta.

1. **Cloudflare Access** (antes de ver la página).
2. **Login propio** (usuario, contraseña, TOTP).
3. **Aislamiento** (aunque alguien entre, la consola solo ve un proyecto).

## Amenazas y respuesta
| Amenaza | Respuesta |
|---|---|
| Contraseña robada o adivinada | `scrypt`, límite de intentos con espera creciente, TOTP obligatorio, Access por delante |
| Passkey (WebAuthn) | Sustituye a contraseña y TOTP en los dispositivos donde la registras (Touch ID, PIN). Se exige verificación de usuario, origen exacto, desafío de un solo uso y contador que no retroceda; solo se guarda la clave pública. Solo funciona por https o localhost. `reset-totp` las borra todas |
| TOTP reutilizado o interceptado | Cada código vale una vez; ventana de ±1 paso; no se acepta el último usado |
| Robo de la cookie de sesión | `Secure`, `HttpOnly`, `SameSite=Strict`, caducidad por inactividad y absoluta, cierre de sesión que invalida en el servidor |
| Otra web que habla con tu portal (CSWSH) | Se comprueba `Origin` en el WebSocket y en cada escritura; el token no va en la URL |
| Prompt injection: un repo o una web manda ejecutar algo | Consola aislada; modo de permisos que pregunta antes de ejecutar; sin credenciales dentro |
| Dejar una trampa en el repo (p. ej. `.git/hooks`) que se ejecuta luego en el equipo | `.git/hooks` y la configuración de Git se montan de solo lectura en la consola |
| Salir de la consola al equipo | Contenedor sin `--privileged`, sin socket de Docker, usuario sin root, solo se montan la carpeta del proyecto y `_propuestas/` |
| Leer secretos del dueño (`~/.ssh`, `~/.npmrc`, otros proyectos) | No se montan: la consola nunca ve el home |
| Robo de sesiones de Claude | Cada cuenta en su carpeta (`CLAUDE_CONFIG_DIR`) fuera de la base de datos de la web; el login lo teclea el dueño en la consola. Se monta solo la cuenta elegida. Esa sesión sí queda al alcance de la consola: ver la fila de exfiltración |
| Exfiltración por red desde la consola | **Riesgo que queda, y el más serio.** Claude necesita internet y la carpeta de la cuenta (con su sesión) tiene que estar dentro de la consola. Una inyección de instrucciones podría intentar sacarla. Se mitiga con reglas de salida (solo los dominios que hacen falta) y con cuentas que puedas revocar, pero no se elimina. Aparte de esa sesión, dentro no hay ningún otro secreto |
| Pérdida del segundo factor | Códigos de recuperación de un solo uso, guardados con hash |
| Rastro | Registro de accesos y de consolas abiertas (quién, cuándo, proyecto, cuenta). Nunca de lo escrito en ellas |

Reglas que no cambian: el dueño teclea sus contraseñas y tokens; el portal no pide ni guarda credenciales de Claude; los commits siguen sin ninguna firma de IA.

## El propio portal también es una barrera
El proceso del portal (login, editor, lanzador de consolas) **no** está dentro de ningún sandbox. Si tuviera un fallo, se saltaría la tercera barrera. Por eso: corre con un usuario de Linux sin privilegios y sin acceso a tu home; solo ese usuario puede hablar con Docker o `bwrap`; y el editor sigue sin escribir código ni terceros. El token en la dirección (`#t=…`) que tenía el editor desapareció en la fase 1: lo reemplaza el login.

## Reparto: portal en portal-host, ejecutor en runner-host
Un mismo código con dos papeles (`--role portal`, `--role runner`, o `--role both` en el equipo del trabajo):
- **Portal (portal-host):** Cloudflare Tunnel, login, TOTP, sesiones, la interfaz y el editor. **No ejecuta nada de las consolas y no tiene `claude`, ni cuentas, ni los repos.** Si lo comprometen, no hay sesiones de Claude que robar.
- **Ejecutor (runner-host):** tiene `claude`, `tmux`, el modelo local, las carpetas de cuentas, los repos y Optimia. Lanza las consolas aisladas y devuelve su terminal.

Cómo se hablan:
- **Runner-host se conecta hacia portal-host** (conexión de salida por la red Tailscale). Runner-host no abre ningún puerto para nadie. Si portal-host cae o lo roban, no hay nada en runner-host que se pueda llamar desde fuera.
- La conexión se autentica con una clave propia del ejecutor, fijada en el portal, y va por Tailscale (cifrada además por TLS interno).
- **El ejecutor no se fía del portal.** Solo lanza lo que su propia lista permite (proyectos, cuentas y motores de `_local/`), aunque el portal le pida otra cosa. Lo más que gana quien rompa portal-host es abrir las consolas que tú ya podrías abrir, dentro del sandbox; no gana el equipo de runner-host.
- Las contraseñas, los TOTP y la sesión de la web viven solo en portal-host. Las sesiones de Claude solo en runner-host.

Consecuencia sobre el riesgo de exfiltración: sigue en pie (la consola necesita la sesión de la cuenta y salida a internet), pero ahora está en runner-host, en casa y sin exposición pública directa.

Sandbox en runner-host: hoy hay `bwrap` y no hay Docker ni Podman. Se puede empezar con `bwrap` y pasar a Podman sin root si se quiere más aislamiento (`apt install podman`). Es una decisión de la fase 3.

Caso del trabajo: portal y ejecutor en el mismo equipo, `localhost:4747`, con sus propios datos.

## Piezas
```
navegador (xterm.js) ── Cloudflare Access ── cloudflared ── PORTAL en portal-host
                                                              ├─ auth: scrypt + TOTP + sesiones
                                                              ├─ interfaz y editor de archivos
                                                              └─ pasarela de consolas
                                                                       ▲ conexión de salida, por Tailscale
                                                                       │
                                                             EJECUTOR en runner-host ── pty ↔ tmux ↔ sandbox
                                                                       └─ claude | ia.py   (cuenta elegida)
```
- **WebSocket** a mano con la biblioteca estándar (apretón, tramas, máscara). Pequeño y con pruebas. Alternativa: reutilizar `node-pty` y `xterm` de Faradia, a costa de Node y npm; no recomendada para algo que ya es de Python.
- **tmux dentro del sandbox:** la consola sobrevive a un corte del móvil y se retoma.
- **xterm.js** (MIT) en `_web/static/vendor/`, fijado por hash como las skills.
- **Sandbox:** dos implementaciones con la misma interfaz. `docker` (casa) y `bwrap` (cualquier Linux, trabajo). Montajes: `proyecto` lectura y escritura, Optimia solo lectura excepto `_propuestas/`, carpeta de la cuenta, y nada más. Sin home, sin `/etc` completo.
- **Contexto del proyecto:** al abrir una consola en el proyecto X, el directorio de trabajo es su repo (de `_local/rutas.toml`) y el primer mensaje le dice qué proyecto es y que lea `AGENTS.md` y `proyectos/X/PROYECTO.md`.
- **Cuentas:** cada una es una carpeta `CLAUDE_CONFIG_DIR`. Cambiar de cuenta es elegir otra al abrir la consola. Una cuenta por consola; no se cambia en caliente.
- **Motores:** `claude` (con su cuenta) o `ia.py agente|comando` con el modelo local de `_local/motores.toml`.
- **Usuarios:** se crean con `_tools/portal-user.py` en el equipo, tecleando tú la contraseña. No hay registro por web.
- **Puerto fijo:** 4747 en local (el del editor). Escucha solo en `127.0.0.1`; delante, `cloudflared`.

## Fases
1. **Acceso.** ✅ Hecha. Usuarios, scrypt, TOTP, sesiones, límites, recuperación, registro y pruebas. El editor ya está detrás del login. Funciona en un equipo local o detrás de un proxy HTTPS (`--behind-proxy`).
2. **Consolas.** ✅ Hecha (sin sandbox, solo localhost; la API se niega a servirlas detrás de un proxy). WebSocket escrito a mano, pty, tmux con servidor propio, xterm.js incluido en `_web/static/vendor/`, varias consolas, reconexión, teclas para el móvil. Probada con un Chrome real y con `claude` de verdad.
3. **Aislamiento.** ✅ Hecha con `bwrap` (`_web/sandbox.py`), probada contra `bwrap` real: no se ve el home, ni otros proyectos, ni `_local/`, ni `proyectos/empresa/`; Optimia en solo lectura salvo `_propuestas/`; `.git/hooks` y `.git/config` en solo lectura; entorno limpio; sin nuevos espacios de usuario. La red sigue abierta (riesgo aceptado). Podman queda como mejora futura.
4. **Ejecutor.** ✅ Hecha. `--role portal|runner|both` (`_web/link.py`, `_web/runner.py`): enlace con clave compartida y mensajes firmados, el ejecutor conecta hacia fuera, lista cerrada de operaciones, el editor edita la copia de runner-host (opción b). Probada con dos procesos reales y `claude` dentro del sandbox. Las consolas ya traen las herramientas del proyecto (node, JDK/Android, C, python…).
5. **Cuentas y motores.** ✅ Hecha. Varias cuentas de Claude con selector, modelo (`opus|sonnet|haiku`), modelo local como motor (`ia.py chat`), contexto del proyecto al abrir.
6. **Puesta en marcha.** Servicios de usuario en portal-host y runner-host, `cloudflared`, política de Access (la configura el dueño), instalación en el equipo de trabajo.

La fase 2 no se publica nunca fuera de `localhost` sin la 1 y la 3 hechas.

## Lo que hace el dueño
- Crear el túnel y la política de Cloudflare Access (cuenta suya).
- Elegir y teclear su contraseña; escanear el TOTP.
- Iniciar sesión de cada cuenta de Claude, dentro de una consola.
- En runner-host: tener `claude`, `tmux` y Optimia al día. En portal-host: Python y el túnel. El editor de portal-host necesita su copia de Optimia o el acceso al ejecutor: ver la pregunta abierta.

## Límites que hay que aceptar
- No existe un portal que dé una shell y sea «seguro del todo». Es seguro **en la medida en que las tres barreras aguanten a la vez**, y la red de salida de la consola sigue abierta.
- Un modo de permisos que pregunta es incómodo desde el móvil. Es el precio de no ejecutar sin mirar.
- Las cuentas de Claude se usan desde un cliente oficial (`claude`) en una terminal, no desde un cliente propio que extraiga sus tokens. Mantenlo así.

## Pregunta abierta
El editor de archivos (`_web/`) escribe en la carpeta Optimia. Si el portal está en portal-host, ¿qué copia edita? Opciones: (a) la de portal-host, sincronizada por Git con la de runner-host; (b) la de runner-host, a través del ejecutor, sin copia en portal-host. Recomiendo (b): una sola copia, y portal-host sigue sin guardar tu forma de trabajar ni tus proyectos.
