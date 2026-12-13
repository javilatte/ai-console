# Sincronización

Objetivo: el mismo Optimia en cada equipo del dueño, sin perder cambios y sin que un tercero lea nada.

## Opciones comparadas
| Opción | A favor | En contra |
|---|---|---|
| **Git con remoto propio en `portal-host`** (recomendada) | historial, fusión de texto, revisión de cambios, offline, sin terceros, ya tienes el servidor | hay que montar el repo desnudo una vez |
| Git con remoto en GitHub privado | cero montaje | un tercero guarda tus preferencias y tu mapa de aprendizaje |
| Syncthing | cifrado extremo a extremo, sin servidor | sin historial; los conflictos crean copias `.sync-conflict` |
| Carpeta de Drive/Dropbox con la envoltura de Faradia (`scrypt` + AES-256-GCM) | ya existe en Faradia | un solo archivo cifrado: sin fusión por archivo ni historial legible |

**Recomendación:** Git con remoto en `portal-host`, por Tailscale. Si algún día quieres un espejo en un tercero, solo de lo no confidencial y cifrado con `age`.

## Qué se sincroniza
| Se sincroniza | No se sincroniza |
|---|---|
| `AGENTS.md`, `CONTEXT.md`, `memoria/`, `skills/`, `agentes/`, `flujos/`, `_meta/`, `_tools/`, `_templates/`, `_sync/` | `_local/` (rutas del equipo, motores) |
| `aprendizaje/` (notas, lagunas, deuda) | índices y colas **generados** (`_index.md`, `cola.md`, `deuda.md`) |
| `proyectos/<slug>/` (ficha, contexto, ADR, hitos) | `.claude/agents/` (se regenera) |
| | `proyectos/*/tareas/*/evidencia/` (pesada) |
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

## Montar el remoto en `portal-host` (una vez, lo haces tú)
Esto necesita tu cuenta en `portal-host`; yo no entro ahí. Lee `_sync/portal-host-remoto.md`.

## Un equipo nuevo
1. `git clone <remoto> ~/Documents/Optimia`
2. `bash _tools/install.sh` (muestra qué haría; `--apply` lo hace).
3. Crear `_local/rutas.toml` copiando `_sync/rutas.example.toml`.
4. `python3 -I _tools/check.py`.


## Remoto actual
El remoto `origin` es un repositorio **privado** de GitHub (`youruser/your-workspace`), puesto desde la web: «+ Nuevo → Remoto de Git». La web comprueba que la dirección responde, que no lleva contraseña dentro y que no hay secretos antes del primer envío; no guarda credenciales: el equipo usa las suyas (aquí, el acceso de `gh` por https). `_sync/portal-host-remoto.md` sigue valiendo si prefieres un remoto propio en portal-host. Un equipo nuevo hace `git clone` de esa dirección. `_local/`, los documentos de entrada y `proyectos/empresa/` no se suben nunca (están en `.gitignore`).
