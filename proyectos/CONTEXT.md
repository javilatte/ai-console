# Proyectos

Una carpeta por proyecto, personal o de empresa. **El código no está aquí**: vive en su repo. Aquí solo está lo que el repo no debe o no puede contener: la ficha y las decisiones. Lo demás (cómo se compila, se prueba y se despliega, qué hace cada pieza) lo dicen el código, los tests y el `CLAUDE.md` del repo.

## Qué hay en cada proyecto
| Archivo | Contiene |
|---|---|
| `PROYECTO.md` | ficha: qué es, tipo, clasificación, dónde está el repo, nivel de aprendizaje |
| `decisiones/` | ADR cortos: fecha, decisión y motivo, uno por archivo |
| `documentacion/` | solo si el proyecto tiene plantillas de documentos propias |

## La ruta del repo
Cada equipo guarda el repo en un sitio distinto, así que **la ruta local no está en la ficha**: está en `_local/rutas.toml`, que no se sincroniza. La ficha guarda el remoto (URL) y un identificador.

## Dar de alta
`bash _tools/nuevo-proyecto.sh <slug>` o pide «nuevo proyecto» (skill `nuevo-proyecto`).

## Proyectos de empresa
Los confidenciales viven en un repo aparte, montado en `proyectos/empresa/` (ignorado por este repo). Ver `_meta/seguridad.md`.
