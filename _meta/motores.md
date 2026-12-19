# Motores: Claude, otras IA y modelos locales

Optimia no depende de un proveedor. Todo lo que contiene son archivos de texto. Hace falta un **cliente** que pueda leer archivos y ejecutar comandos, y un **modelo** detrás.

## Qué se necesita del cliente
- Leer archivos y recorrer carpetas.
- Ejecutar comandos (`python3`, `git`).
- Cargar `AGENTS.md` al empezar (o que se lo pidas: «lee AGENTS.md»).

## Cómo se usa con cada uno
| Motor | Cómo |
|---|---|
| **Claude Code** | Entra en la carpeta y escribe. Lee `CLAUDE.md` (que importa `AGENTS.md`). Las skills se ven con `_tools/install.sh`. Los agentes se generan con `render-agents.py --target claude`. |
| **Gemini CLI** | Lee `GEMINI.md`, que importa `AGENTS.md`. Las skills van en `~/.agents/skills/`. |
| **Otro cliente de Agent Skills** (Codex, Cursor, Copilot…) | Lee `AGENTS.md` y las skills de `~/.agents/skills/`. |
| **Modelo local** | Un cliente que hable con un servidor compatible con la API de OpenAI (Ollama, llama.cpp, LM Studio) y tenga herramientas de archivos. Sin cliente, pega `AGENTS.md` y luego cada archivo que pida. |

No lo he probado con un modelo local; está diseñado para que quepa.

## Nivel de razonamiento por rol
Cada agente declara `razonamiento`, no un modelo.
| Nivel | Roles | Claude | Local |
|---|---|---|---|
| `alto` | planner, reviewer, debugger, auditor, corrector, tutor | `opus` | el modelo más capaz que tengas; revisa más tú |
| `medio` | implementer, test-writer, verifier, researcher, doc-writer, pr-writer, memoria-de-proyecto | `sonnet` | uno mediano |
| `bajo` | committer | `haiku` | uno pequeño |
La correspondencia está en `_tools/render-agents.py` y se puede cambiar por equipo en `_local/motores.toml` (ejemplo en `_sync/motores.example.toml`).

## Por qué cabe en un modelo pequeño
Una etapa carga solo su contrato, su rol y sus entradas, menos de unos 8.000 tokens. No hay que mantener en la cabeza todo el workspace.

## Reglas por clasificación
| Clasificación del proyecto | Motor permitido |
|---|---|
| `privado` (personal) | cualquiera |
| `confidencial` (empresa) | **solo local o el aprobado por la empresa** (`seguridad.md`) |

## Con un modelo local, conviene
- Planear (paso 2) y comprobar la comprensión (paso 5) con el modelo más capaz y con tu revisión.
- Pedir más pruebas al verificar (paso 4): un modelo pequeño se equivoca más en silencio.
