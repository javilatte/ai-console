<p align="center">
  <img src="_web/static/icon.svg" width="96" height="96" alt="AI Console">
</p>

<h1 align="center">AI Console</h1>

<p align="center">
  Trabaja con tu IA desde cualquier dispositivo, y enséñale cómo trabajas tú.<br>
  <sub>A self-hosted web console for AI coding agents (Claude Code or a local model), plus a plain-markdown folder of flows, agents and skills that tells them how you work.</sub>
</p>

---

## Qué es

Dos cosas que funcionan juntas:

1. **Una consola web.** Abres sesiones de tu IA (Claude Code o un modelo local) en el navegador, también desde el móvil, y siguen vivas cuando cierras la pestaña.
2. **Una carpeta que le enseña a trabajar como tú.** Flujos (cómo se hace una tarea de código, con parada de aprobación y de comprensión), agentes (planificador, implementador, verificador…), skills, asistentes y un mapa de lo que vas aprendiendo. Son archivos `markdown`: sirven a cualquier IA que lea archivos.

Sin dependencias que instalar: el servidor es Python estándar y la interfaz, JavaScript sin paso de compilación.

## Qué puedes hacer

- **Consolas persistentes.** Cada una es una sesión de `tmux`; la retomas desde otro navegador o dispositivo. En el móvil hay una fila de teclas (Esc, Tab, Ctrl, flechas) y un aviso de «te espera» cuando la IA te pregunta algo.
- **Aisladas por defecto.** Cada consola corre dentro de `bwrap` y solo ve su proyecto, tu carpeta de trabajo en solo lectura y su cuenta. No ve tu `~/.ssh`, otros proyectos ni los secretos del portal.
- **Varias cuentas y motores.** Claude Code o un modelo local compatible con la API de OpenAI (LM Studio, Ollama…). Cada ventana puede llevar una etiqueta de 3 letras y un color para distinguir la cuenta.
- **Proyectos desde la web.** Asistente para crear uno de cero, usar una carpeta o clonar una URL, y abrir una consola dentro.
- **Tareas programadas** que lanzan una consola sin supervisión y te dejan los archivos para revisar.
- **Notificaciones push** cuando una consola acaba o necesita una respuesta.
- **Editor de la carpeta de trabajo**, con sincronización por Git y propuestas que la IA deja para que tú las apliques.
- **Conocimiento.** Un mapa de conceptos con su deuda («esto lo hizo la IA y aún no lo entiendes») y repasos, para que acelerar no signifique perder el control.
- **Acceso:** usuario, contraseña y código TOTP, o passkey. Tema claro, oscuro o automático.

## Cómo encaja

```
   tu móvil / navegador                       tu equipo (con tmux, bwrap y tu IA)
   ────────────────────                       ─────────────────────────────────
          HTTPS                                 ┌───────────────────────────┐
   ┌──────────────┐   enlace firmado (HMAC)     │  ejecutor (runner)        │
   │   portal     │ ◄────────────────────────── │  consolas · cuentas ·     │
   │ login + web  │   lo abre el ejecutor        │  sandbox · tus archivos   │
   └──────────────┘                             └───────────────────────────┘
```

- **Un solo equipo:** `--role both` (por defecto) y entras por `localhost`.
- **Portal y ejecutor separados:** el portal (login y página) puede estar en un servidor expuesto; el ejecutor, en casa, **se conecta él** y no abre ningún puerto. El portal solo puede pedir una lista cerrada de operaciones, nunca «ejecuta esto».

## Empezar (un equipo)

Necesitas Python 3.11+, `tmux`, `bubblewrap` y la IA que quieras usar (`claude`, o un servidor local).

```sh
git clone https://github.com/javilatte/ai-console.git && cd ai-console
python3 -I _tools/portal-user.py add <usuario>   # tecleas tú la contraseña y escaneas el TOTP
python3 -I _web/server.py                         # http://127.0.0.1:4747/
```

Para tener portal y ejecutor separados, con Cloudflare o Tailscale, sigue `_sync/despliegue.md`. El modelo de amenazas y lo que queda sin proteger están en `_web/CONTEXT.md` y `_meta/seguridad.md`.

## Dos carpetas

AI Console es el producto. **Lo tuyo** (memoria, proyectos, ajustes y secretos) va en otra carpeta que le indicas:

```sh
AICONSOLE_HOME=~/mi-carpeta python3 -I _web/server.py
```

Si tienes un archivo con el mismo nombre que uno de serie (un asistente, un agente, una skill, una plantilla), manda el tuyo. Dentro de una consola, tu carpeta es `/optimia` y el producto `/aiconsole`, los dos de solo lectura. Sin la variable, ambas son esta misma carpeta.

## Qué hay en el repo

| Carpeta | Qué contiene |
|---|---|
| `_web/` | La consola: servidor, enlace portal↔ejecutor, sandbox, consolas, interfaz y sus tests |
| `flujos/`, `agentes/`, `asistentes/` | Cómo se trabaja: el camino de una tarea, los roles, los guiones de las consolas |
| `skills/`, `comandos/` | Skills en formato Agent Skills y comandos (parte de terceros, con su licencia) |
| `aprendizaje/` | El protocolo de aprendizaje y la estructura del mapa de conceptos |
| `memoria/` | Valores de serie de cómo se trabaja; los tuyos van en tu carpeta |
| `_tools/` | Scripts sin dependencias: comprobaciones, sincronización, usuarios, escáner de secretos |
| `_sync/`, `_meta/` | Plantillas de despliegue y documentos de diseño, seguridad y sincronización |

## Desarrollo

```sh
python3 -I _tools/check.py                 # estructura, enlaces, skills, secretos y todos los tests
cd _web && python3 -m unittest discover    # solo los tests de la web
python3 -I _tools/scan-public.py .         # antes de publicar: ¿hay algo personal?
```

Reglas del repo: commits en inglés con el formato `tipo(ámbito): resumen`, sin atribución a ninguna IA; código, comentarios y tests en inglés, y texto de la interfaz en español; la interfaz sigue las Human Interface Guidelines de Apple; nada de dependencias de red en tiempo de ejecución (lo de terceros va dentro de `_web/static/vendor/` con su licencia y `SOURCE.md`).

## Licencia

[MIT](LICENSE). Las skills, agentes y recursos de terceros conservan sus licencias (ver cada `LICENSE` y `SOURCE.md`).
