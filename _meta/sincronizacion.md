# Sincronización

Objetivo: el mismo Optimia en cada equipo del dueño, sin perder cambios y sin que un tercero lea nada.

## Opciones comparadas
| Opción | A favor | En contra |
|---|---|---|
| **Git con remoto en GitHub privado** (la actual) | cero montaje, historial, fusión de texto, revisión de cambios, offline | un tercero guarda tus preferencias y tu mapa de aprendizaje |
| Git con remoto propio en el servidor | sin terceros | hay que montar y respaldar el repo desnudo |
| Syncthing | cifrado extremo a extremo, sin servidor | sin historial; los conflictos crean copias `.sync-conflict` |
| Carpeta de Drive/Dropbox con la envoltura de Faradia (`scrypt` + AES-256-GCM) | ya existe en Faradia | un solo archivo cifrado: sin fusión por archivo ni historial legible |

**Elegido:** Git con un repo privado de GitHub. Cada ordenador tiene su copia; el servidor de la web también, con una clave de despliegue solo para ese repo (`_sync/despliegue.md`).

## Qué se sincroniza
| Se sincroniza | No se sincroniza |
|---|---|
| `AGENTS.md`, `CONTEXT.md`, `memoria/`, `skills/`, `agentes/`, `flujos/`, `_meta/`, `_tools/`, `_templates/`, `_sync/` | `_local/` (rutas del equipo, motores) |
| `aprendizaje/` (mapa de conceptos) | índices y colas **generados** (`_index.md`, `cola.md`, `deuda.md`) |
| `proyectos/<slug>/` (ficha y ADR) | `.claude/agents/` (se regenera) |
| | `proyectos/empresa/` (otro repo) |

## Cómo se evitan los conflictos
- Todo son archivos de texto: Git los fusiona por líneas.
- Los archivos que solo crecen (`aprendizaje/lagunas.md`) usan `merge=union` en `.gitattributes`.
- Lo generado no se versiona, así que no entra en conflicto.
- La ruta local no está en ningún archivo sincronizado.
- Si hay un conflicto de verdad, `sync.sh` se detiene, deja el repo como estaba y avisa. Nunca resuelve por ti.

## El script
`bash _tools/sync.sh` hace, en este orden:
1. Bloqueo para que no corran dos a la vez.
2. `scan-secrets.py`: si hay un secreto, **para**.
3. `git pull --rebase --autostash`.
4. Si hay cambios: `git add -A`, `git commit -m "chore(sync): <equipo> <fecha>"` y `git push`. El commit lleva solo tu autor, sin atribución a ninguna IA.
5. Si no hay red, termina sin error: trabaja sin conexión y se pone al día después.

`--dry-run` muestra qué haría sin hacerlo.

## Automatizarlo en este equipo
Unidades de usuario de systemd (el equipo tiene `linger`): `_sync/optimia-sync.service` y `_sync/optimia-sync.timer` (al arrancar y cada 15 minutos). Instala con:
```sh
mkdir -p ~/.config/systemd/user
cp _sync/optimia-sync.* ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now optimia-sync.timer
```

## Un equipo nuevo
Pega en una IA que ejecute comandos el prompt de «Set up another computer» del `README.md`: busca tu carpeta entre tus repos de `gh`, te pregunta cuál es, la clona junto al producto y deja la sincronización cada 15 minutos.


## Remoto actual
El remoto `origin` es un repositorio **privado** de GitHub (`youruser/your-workspace`). Se pone a mano (`git remote add origin …`); la web no lo cambia. No guarda credenciales: cada equipo usa las suyas (`gh` por https, o una clave de despliegue en el servidor). Un equipo nuevo hace `git clone` de esa dirección. La web del servidor hace commit y push de cada cambio al guardarlo; los demás equipos lo traen con `sync.sh`. `_local/`, los documentos de entrada y `proyectos/empresa/` no se suben nunca (están en `.gitignore`).
