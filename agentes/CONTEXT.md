# Agentes

Cada archivo es un **rol** definido sin atarlo a un proveedor. Una etapa de un flujo nombra el rol que la hace; el motor concreto (Claude, Gemini, un modelo local) se elige en `_meta/motores.md`.

## Formato
```
---
nombre: planner
titulo: Planificador
acceso: leer | editar
razonamiento: alto | medio | bajo
principios: [nombres de memoria/principios/]
skills: [nombres de skills/]
---
Texto del rol.
```
- `acceso: leer` no modifica nada. `editar` solo toca lo que su etapa le asigna.
- `razonamiento` es lo que hace falta, no un modelo: `alto` para planificar, depurar, revisar y auditar; `medio` para implementar, probar y documentar; `bajo` para tareas mecánicas.

## Generar los agentes de tu IA
`python3 -I _tools/render-agents.py --target claude` crea `.claude/agents/*.md` con los principios dentro (archivos generados: no se editan a mano). Con un modelo local, la etapa lee el rol y sus principios directamente.

## Roles
`planner`, `implementer`, `test-writer`, `verifier`, `reviewer`, `debugger`, `auditor`, `corrector`, `researcher`, `doc-writer`, `committer`, `pr-writer`, `tutor`, `memoria-de-proyecto`, y, en `_externos/`, `comment-sicko` (de pstack, MIT, copiado sin cambios).

## Agentes y comandos de ECC (72 y 98, copiados sin cambios)
`agentes/ecc/` y `comandos/ecc/`, de Affaan Mustafa (MIT), fijados por hash. Revisores por lenguaje, resolutores de errores de build, arquitectos, `silent-failure-hunter`, `/plan`, `/code-review`, etc. Son archivos de Claude Code; esto los hace invocables desde cualquier motor:

| Motor | Cómo |
|---|---|
| **Claude Code** | `python3 -I _tools/render-agents.py --target claude --install` (o `_tools/install.sh --apply`) escribe copias generadas en `~/.claude/agents` y `~/.claude/commands`. Los agentes conservan su nombre (excepto `planner` → `ecc-planner`, para no pisar tu rol); los comandos son `/ecc-<nombre>`. Nunca sobrescribe un archivo que no generó él. |
| **Modelo local u otra IA** | `python3 -I _tools/ia.py agente python-reviewer "revisa el último commit" --repo RUTA` o `ia.py comando plan "…"`. Habla con cualquier servidor compatible con la API de OpenAI (`_local/motores.toml`, ejemplo en `_sync/motores.example.toml`) y necesita un modelo con llamadas a herramientas. |

`ia.py` da al modelo solo cuatro herramientas, todas limitadas a `--repo`: leer archivo, listar carpeta, buscar y `git` de solo lectura. Con `--edit` añade escribir archivo y ejecutar comando, y **cada uno te pregunta**. Se niega a hablar con un servidor fuera de tu equipo o tu red salvo `allow_remote = true`. `ia.py list` enseña todo lo disponible.

Límites: los comandos de ECC que lanzan otros subagentes, hooks o `/comandos` de Claude funcionan peor con un modelo local (se salta el paso que necesita una herramienta que no tiene). Un modelo local pequeño se equivoca más: para revisar, mejor el más capaz que tengas.
